from __future__ import annotations

import hashlib
import json
import os
import shutil

import requests
from django.conf import settings
from django.core.files import File
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views import View

from contracts_app.models import Contract, TypeContract, TypeDocuments, contract_directory_path
from contracts_app.services.access import ContractAccessMixin, ContractAccessService
from customers_app.models import CounteragentDocuments
from contracts_app.services.ai_contracts import (
    call_ai_compare_contracts,
    call_ai_extract_contract,
    call_ai_summarize_field,
    check_ai_service_status,
    match_extracted_to_portal,
    parse_flexible_date,
)

MAX_AI_PDF_MB = 50
AI_EXTRACT_EXTS = {
    '.pdf', '.docx', '.doc', '.xls', '.xlsx',
    '.jpg', '.jpeg', '.png', '.tif', '.tiff', '.bmp', '.webp',
}


class ContractAIStatusView(ContractAccessMixin, View):
    """Быстрая проверка доступности локального GPU-сервера AI DocSearch."""

    contract_action = 'view'

    def get(self, request):
        return JsonResponse(check_ai_service_status())


class ContractAIExtractView(ContractAccessMixin, View):
    """Прокси-эндпоинт: извлекает реквизиты договора из PDF через AI-сервер и сопоставляет со справочниками."""

    contract_action = 'add'

    def post(self, request):
        upload = request.FILES.get('file')
        if not upload:
            return JsonResponse({'detail': 'Файл PDF не передан.'}, status=400)

        name = os.path.basename(upload.name or 'contract.pdf')
        ext = os.path.splitext(name)[1].lower()
        if ext not in AI_EXTRACT_EXTS:
            return JsonResponse(
                {'detail': f'Формат {ext or "(без расширения)"} не поддерживается AI.'},
                status=400,
            )

        if upload.size > MAX_AI_PDF_MB * 1024 * 1024:
            return JsonResponse(
                {'detail': f'Файл слишком большой (максимум {MAX_AI_PDF_MB} МБ).'},
                status=400,
            )

        contract_types = list(TypeContract.objects.values_list('type_contract', flat=True))
        doc_types = list(TypeDocuments.objects.values_list('type_document', flat=True))

        try:
            extracted = call_ai_extract_contract(
                upload,
                file_name=name,
                contract_types=contract_types,
                doc_types=doc_types,
            )
        except (requests.ConnectionError, requests.Timeout):
            return JsonResponse(
                {'detail': 'AI-сервер сейчас недоступен или не успел обработать документ.'},
                status=503,
            )
        except RuntimeError as exc:
            return JsonResponse({'detail': str(exc)}, status=503)

        enriched = match_extracted_to_portal(extracted)
        return JsonResponse(enriched)


def _sha256_file_path(path: str) -> str | None:
    try:
        if not path or not os.path.isfile(path):
            return None
        h = hashlib.sha256()
        with open(path, 'rb') as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b''):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _sha256_uploaded_file(f) -> str:
    h = hashlib.sha256()
    f.seek(0)
    for chunk in f.chunks():
        h.update(chunk)
    f.seek(0)
    return h.hexdigest()


class ContractQuickAddDocsView(ContractAccessMixin, View):
    """Пакетное добавление дочерних документов к договору и/или в документы контрагента с защитой от дублей по SHA-256."""

    contract_action = 'add'

    def post(self, request, pk: int):
        parent = get_object_or_404(Contract, pk=pk)
        if not ContractAccessService.can_view_contract(request.user, parent):
            return JsonResponse({'detail': 'Недостаточно прав для этого договора.'}, status=403)

        files = request.FILES.getlist('files')
        if not files:
            return JsonResponse({'detail': 'Не выбрано ни одного файла.'}, status=400)

        raw_meta = request.POST.get('meta', '[]')
        try:
            items_meta = json.loads(raw_meta)
            if not isinstance(items_meta, list):
                items_meta = []
        except json.JSONDecodeError:
            items_meta = []

        default_doc_type = (
            TypeDocuments.objects.filter(type_document__icontains='Дополнительное').first()
            or TypeDocuments.objects.filter(type_document__icontains='Приложение').first()
            or TypeDocuments.objects.first()
        )

        # Кэш SHA-256 уже существующих документов контрагента для исключения дубликатов
        existing_ca_hashes: dict[str, dict] = {}
        if parent.contract_counteragent_id:
            for existing in CounteragentDocuments.objects.filter(package_id=parent.contract_counteragent_id):
                if not existing.document:
                    continue
                try:
                    digest = _sha256_file_path(existing.document.path)
                except Exception:
                    digest = None
                if digest:
                    existing_ca_hashes[digest] = {
                        'pk': existing.pk,
                        'description': existing.description or '',
                        'name': os.path.basename(existing.document.name),
                    }

        parent_divisions = list(parent.divisions.all())
        parent_property = list(parent.type_property.all())
        parent_employees = list(parent.employee.all())

        created = []
        created_counteragent = []
        skipped_duplicates = []

        for idx, f in enumerate(files):
            meta = items_meta[idx] if idx < len(items_meta) and isinstance(items_meta[idx], dict) else {}
            fname = os.path.basename(f.name or f'doc_{idx + 1}.pdf')
            comment = str(meta.get('comment') or '').strip() or fname
            to_counteragent = bool(meta.get('to_counteragent'))

            if to_counteragent:
                if not parent.contract_counteragent_id:
                    skipped_duplicates.append({
                        'name': fname,
                        'reason': 'no_counteragent',
                        'existing_description': 'У договора не указан контрагент',
                    })
                    continue

                file_hash = _sha256_uploaded_file(f)
                if file_hash in existing_ca_hashes:
                    existing_info = existing_ca_hashes[file_hash]
                    skipped_duplicates.append({
                        'name': fname,
                        'reason': 'duplicate',
                        'existing_description': existing_info['description'] or existing_info['name'],
                    })
                    continue

                ca_doc = CounteragentDocuments(
                    package=parent.contract_counteragent,
                    document=f,
                    description=comment[:400],
                )
                ca_doc.save()
                existing_ca_hashes[file_hash] = {
                    'pk': ca_doc.pk,
                    'description': ca_doc.description,
                    'name': fname,
                }
                created_counteragent.append({
                    'pk': ca_doc.pk,
                    'name': fname,
                    'description': ca_doc.description,
                })
                continue

            doc_type = None
            raw_dt = meta.get('type_of_document')
            if raw_dt and str(raw_dt).isdigit():
                doc_type = TypeDocuments.objects.filter(pk=int(raw_dt)).first()
            if doc_type is None:
                doc_type = default_doc_type

            doc_date = parse_flexible_date(meta.get('date_conclusion')) or parent.date_conclusion
            contract_number = str(meta.get('contract_number') or '').strip() or parent.contract_number

            cost_val = parent.cost
            raw_cost = str(meta.get('cost') or '').strip().replace(' ', '').replace(',', '.')
            if raw_cost:
                try:
                    cost_val = float(raw_cost)
                except ValueError:
                    cost_val = parent.cost

            child = Contract(
                parent_category=parent,
                contract_counteragent=parent.contract_counteragent,
                type_of_contract=parent.type_of_contract,
                type_of_document=doc_type,
                contract_number=contract_number,
                date_conclusion=doc_date,
                closing_date=parent.closing_date,
                subject_contract=parent.subject_contract,
                cost=cost_val,
                prolongation=parent.prolongation,
                access=parent.access,
                allowed_placed=parent.allowed_placed,
                executor=request.user,
                comment=comment,
                official_information=fname,
                doc_file=f,
            )
            child.save()
            if parent_divisions:
                child.divisions.set(parent_divisions)
            if parent_property:
                child.type_property.set(parent_property)
            if parent_employees:
                child.employee.set(parent_employees)

            created.append({
                'pk': child.pk,
                'name': fname,
                'type': str(doc_type) if doc_type else '',
                'date': doc_date.strftime('%d.%m.%Y') if doc_date else '',
                'comment': child.comment,
            })

        return JsonResponse({
            'created': created,
            'count': len(created),
            'created_counteragent': created_counteragent,
            'counteragent_count': len(created_counteragent),
            'skipped_duplicates': skipped_duplicates,
            'skipped_count': len(skipped_duplicates),
        })


class ContractAICompareView(ContractAccessMixin, View):
    """Сравнение PDF главного договора и выбранного ДС / приложения через AI-сервер."""

    contract_action = 'view'

    def post(self, request, pk: int, slave_pk: int):
        parent = get_object_or_404(Contract, pk=pk)
        slave = get_object_or_404(Contract, pk=slave_pk, parent_category=parent)

        if not (
            ContractAccessService.can_view_contract(request.user, parent)
            and ContractAccessService.can_view_contract(request.user, slave)
        ):
            return JsonResponse({'detail': 'Недостаточно прав для просмотра документов.'}, status=403)

        if not parent.doc_file or not slave.doc_file:
            return JsonResponse({'detail': 'Для сравнения у обоих документов должны быть загружены PDF-файлы.'}, status=400)

        try:
            base_path = parent.doc_file.path
            add_path = slave.doc_file.path
        except Exception:
            return JsonResponse({'detail': 'Не удалось получить путь к файлам.'}, status=400)

        if not os.path.isfile(base_path) or not os.path.isfile(add_path):
            return JsonResponse({'detail': 'Один из PDF-файлов отсутствует на диске.'}, status=404)

        try:
            result = call_ai_compare_contracts(
                base_path,
                os.path.basename(base_path),
                add_path,
                os.path.basename(add_path),
            )
        except (requests.ConnectionError, requests.Timeout):
            return JsonResponse(
                {'detail': 'AI-сервер сейчас недоступен или не успел выполнить сравнение.'},
                status=503,
            )
        except RuntimeError as exc:
            return JsonResponse({'detail': str(exc)}, status=503)

        return JsonResponse(result)


def _safe_rename_contract_file(
    child: Contract,
    new_doc_type,
    new_date,
    new_comment: str,
) -> tuple[bool, str | None]:
    """Безопасное переименование файла дочернего документа по формуле contract_directory_path.

    Порядок (без риска потери файла):
    1. Копируем старый файл на новое уникальное имя (shutil.copy2).
    2. Проверяем, что копия существует и размер байт-в-байт совпадает.
    3. В атомарной транзакции обновляем БД (минуя pre_save сигнал delete_old_file_on_change).
    4. ТОЛЬКО после успешного коммита и повторной проверки удаляем старый файл.
    """
    child.type_of_document = new_doc_type
    child.date_conclusion = new_date
    child.comment = new_comment

    old_path = None
    if child.doc_file:
        try:
            candidate = child.doc_file.path
            if candidate and os.path.isfile(candidate):
                old_path = candidate
        except Exception:
            old_path = None

    if not old_path:
        Contract.objects.filter(pk=child.pk).update(
            type_of_document=new_doc_type,
            date_conclusion=new_date,
            comment=new_comment,
            updated_at=timezone.now(),
        )
        return False, None

    new_rel = contract_directory_path(child, os.path.basename(old_path))
    new_abs = os.path.join(settings.MEDIA_ROOT, new_rel)

    if os.path.normpath(new_abs) == os.path.normpath(old_path):
        Contract.objects.filter(pk=child.pk).update(
            type_of_document=new_doc_type,
            date_conclusion=new_date,
            comment=new_comment,
            updated_at=timezone.now(),
        )
        return False, None

    if os.path.exists(new_abs):
        # Не перезаписываем существующий файл ни при каких условиях
        Contract.objects.filter(pk=child.pk).update(
            type_of_document=new_doc_type,
            date_conclusion=new_date,
            comment=new_comment,
            updated_at=timezone.now(),
        )
        return False, None

    old_size = os.path.getsize(old_path)
    os.makedirs(os.path.dirname(new_abs), exist_ok=True)
    shutil.copy2(old_path, new_abs)
    try:
        if not os.path.isfile(new_abs) or os.path.getsize(new_abs) != old_size:
            raise OSError('Ошибка проверки скопированного файла (несовпадение размера).')
        with transaction.atomic():
            Contract.objects.filter(pk=child.pk).update(
                type_of_document=new_doc_type,
                date_conclusion=new_date,
                comment=new_comment,
                doc_file=new_rel,
                official_information=new_rel,
                updated_at=timezone.now(),
            )
    except Exception:
        if os.path.exists(new_abs):
            try:
                os.remove(new_abs)
            except OSError:
                pass
        raise

    if os.path.isfile(new_abs) and os.path.normpath(old_path) != os.path.normpath(new_abs):
        try:
            os.remove(old_path)
        except OSError:
            pass
    return True, new_rel


class ContractSlaveAIExtractView(ContractAccessMixin, View):
    """Перераспознаёт уже загруженный дочерний документ через AI и проверяет дубликат в документах контрагента."""

    contract_action = 'edit'

    def post(self, request, pk: int, slave_pk: int):
        parent = get_object_or_404(Contract, pk=pk)
        slave = get_object_or_404(Contract, pk=slave_pk, parent_category=parent)
        if not (
            ContractAccessService.can_edit_contract(request.user, parent)
            and ContractAccessService.can_edit_contract(request.user, slave)
        ):
            return JsonResponse({'detail': 'Недостаточно прав для редактирования документа.'}, status=403)

        if not slave.doc_file:
            return JsonResponse({'detail': 'У этого документа нет загруженного файла.'}, status=400)

        try:
            file_path = slave.doc_file.path
        except Exception:
            return JsonResponse({'detail': 'Не удалось получить путь к файлу.'}, status=400)
        if not os.path.isfile(file_path):
            return JsonResponse({'detail': 'Файл отсутствует на диске.'}, status=404)

        file_name = os.path.basename(file_path)
        ext = os.path.splitext(file_name)[1].lower()
        if ext not in AI_EXTRACT_EXTS:
            return JsonResponse({'detail': f'Формат {ext} не поддерживается AI.'}, status=400)

        contract_types = list(TypeContract.objects.values_list('type_contract', flat=True))
        doc_types = list(TypeDocuments.objects.values_list('type_document', flat=True))

        try:
            with open(file_path, 'rb') as fh:
                extracted = call_ai_extract_contract(
                    fh,
                    file_name=file_name,
                    contract_types=contract_types,
                    doc_types=doc_types,
                )
        except (requests.ConnectionError, requests.Timeout):
            return JsonResponse(
                {'detail': 'AI-сервер сейчас недоступен или не успел обработать документ.'},
                status=503,
            )
        except RuntimeError as exc:
            return JsonResponse({'detail': str(exc)}, status=503)

        enriched = match_extracted_to_portal(extracted)

        already_in_ca = False
        existing_ca_desc = ''
        if parent.contract_counteragent_id:
            slave_hash = _sha256_file_path(file_path)
            if slave_hash:
                for doc in CounteragentDocuments.objects.filter(package_id=parent.contract_counteragent_id):
                    if not doc.document:
                        continue
                    try:
                        dh = _sha256_file_path(doc.document.path)
                    except Exception:
                        dh = None
                    if dh == slave_hash:
                        already_in_ca = True
                        existing_ca_desc = doc.description or os.path.basename(doc.document.name)
                        break

        enriched['already_in_counteragent'] = already_in_ca
        enriched['existing_ca_desc'] = existing_ca_desc
        return JsonResponse(enriched)


class ContractSlavesBulkUpdateView(ContractAccessMixin, View):
    """Пакетно обновляет уже существующие доп. документы (с безопасным переименованием файла) и/или переносит их в CounteragentDocuments."""

    contract_action = 'edit'

    def post(self, request, pk: int):
        parent = get_object_or_404(Contract, pk=pk)
        if not ContractAccessService.can_edit_contract(request.user, parent):
            return JsonResponse({'detail': 'Недостаточно прав для редактирования договора.'}, status=403)

        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
        except json.JSONDecodeError:
            return JsonResponse({'detail': 'Некорректный JSON.'}, status=400)

        items = payload.get('items')
        if not isinstance(items, list) or not items:
            return JsonResponse({'detail': 'Не выбрано ни одного документа.'}, status=400)

        existing_ca_hashes: dict[str, dict] = {}
        if parent.contract_counteragent_id:
            for existing in CounteragentDocuments.objects.filter(package_id=parent.contract_counteragent_id):
                if not existing.document:
                    continue
                try:
                    ep = existing.document.path
                except Exception:
                    continue
                digest = _sha256_file_path(ep)
                if digest:
                    existing_ca_hashes[digest] = {
                        'pk': existing.pk,
                        'path': ep,
                        'description': existing.description or '',
                    }

        updated = 0
        renamed = 0
        moved_to_ca = 0
        deduplicated = 0
        errors = []

        for entry in items:
            if not isinstance(entry, dict):
                continue
            raw_pk = entry.get('pk')
            if not raw_pk or not str(raw_pk).isdigit():
                continue
            slave = Contract.objects.filter(pk=int(raw_pk), parent_category=parent).first()
            if not slave:
                continue
            if not ContractAccessService.can_edit_contract(request.user, slave):
                errors.append(f'#{slave.pk}: недостаточно прав')
                continue

            comment = str(entry.get('comment') or '').strip()
            move_to_ca = bool(entry.get('move_to_counteragent'))

            if move_to_ca:
                if not parent.contract_counteragent_id:
                    errors.append(f'#{slave.pk}: у договора не указан контрагент')
                    continue
                if not slave.doc_file:
                    errors.append(f'#{slave.pk}: нет файла для переноса')
                    continue
                try:
                    old_path = slave.doc_file.path
                except Exception:
                    errors.append(f'#{slave.pk}: недоступен путь к файлу')
                    continue
                if not os.path.isfile(old_path):
                    errors.append(f'#{slave.pk}: файл отсутствует на диске')
                    continue

                file_hash = _sha256_file_path(old_path)
                if file_hash and file_hash in existing_ca_hashes and os.path.isfile(existing_ca_hashes[file_hash]['path']):
                    dup_path = existing_ca_hashes[file_hash]['path']
                    with transaction.atomic():
                        slave.delete()
                    if os.path.normpath(old_path) != os.path.normpath(dup_path):
                        try:
                            os.remove(old_path)
                        except OSError:
                            pass
                    deduplicated += 1
                    continue

                old_size = os.path.getsize(old_path)
                new_ca_path = None
                try:
                    with transaction.atomic():
                        ca_doc = CounteragentDocuments(
                            package=parent.contract_counteragent,
                            description=(comment or os.path.basename(old_path))[:400],
                        )
                        with open(old_path, 'rb') as fh:
                            ca_doc.document.save(os.path.basename(old_path), File(fh), save=True)
                        new_ca_path = ca_doc.document.path
                        if not os.path.isfile(new_ca_path) or os.path.getsize(new_ca_path) != old_size:
                            raise OSError('Ошибка проверки перенесённого файла контрагента.')
                        slave.delete()
                except Exception as exc:
                    if new_ca_path and os.path.isfile(new_ca_path) and os.path.normpath(new_ca_path) != os.path.normpath(old_path):
                        try:
                            os.remove(new_ca_path)
                        except OSError:
                            pass
                    errors.append(f'#{slave.pk}: {exc}')
                    continue

                if file_hash:
                    existing_ca_hashes[file_hash] = {
                        'pk': ca_doc.pk,
                        'path': new_ca_path,
                        'description': ca_doc.description,
                    }
                if new_ca_path and os.path.normpath(old_path) != os.path.normpath(new_ca_path):
                    try:
                        os.remove(old_path)
                    except OSError:
                        pass
                moved_to_ca += 1
                continue

            new_doc_type = slave.type_of_document
            raw_dt = entry.get('type_of_document')
            if raw_dt and str(raw_dt).isdigit():
                found_dt = TypeDocuments.objects.filter(pk=int(raw_dt)).first()
                if found_dt:
                    new_doc_type = found_dt

            raw_date = entry.get('date_conclusion')
            new_date = parse_flexible_date(raw_date) if raw_date else slave.date_conclusion

            try:
                did_rename, _new_rel = _safe_rename_contract_file(
                    slave,
                    new_doc_type=new_doc_type,
                    new_date=new_date,
                    new_comment=comment or slave.comment,
                )
                updated += 1
                if did_rename:
                    renamed += 1
            except Exception as exc:
                errors.append(f'#{slave.pk}: {exc}')

        return JsonResponse({
            'updated': updated,
            'renamed': renamed,
            'moved_to_counteragent': moved_to_ca,
            'deduplicated': deduplicated,
            'errors': errors,
        })


class ContractApplyAIUpdatesView(ContractAccessMixin, View):
    """Применяет предложенные AI-сравнением изменения (дата закрытия, стоимость, пролонгация) к главному договору."""

    contract_action = 'edit'

    def post(self, request, pk: int):
        contract = get_object_or_404(Contract, pk=pk)
        if not ContractAccessService.can_edit_contract(request.user, contract):
            return JsonResponse({'detail': 'Недостаточно прав для редактирования договора.'}, status=403)

        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
        except json.JSONDecodeError:
            return JsonResponse({'detail': 'Некорректный JSON.'}, status=400)

        updated_fields = []
        if payload.get('closing_date'):
            dt = parse_flexible_date(payload.get('closing_date'))
            if dt:
                contract.closing_date = dt
                updated_fields.append('closing_date')

        if payload.get('cost') is not None and payload.get('cost') != '':
            try:
                val = float(str(payload.get('cost')).replace(' ', '').replace(',', '.'))
                if val >= 0:
                    contract.cost = round(val, 2)
                    updated_fields.append('cost')
            except ValueError:
                pass

        prol = str(payload.get('prolongation') or '').strip()
        if prol in ('auto', 'ag'):
            contract.prolongation = prol
            updated_fields.append('prolongation')

        if 'comment' in payload:
            contract.comment = str(payload.get('comment') or '').strip()
            updated_fields.append('comment')

        if not updated_fields:
            return JsonResponse({'detail': 'Нет данных для обновления.'}, status=400)

        contract.save()
        return JsonResponse({
            'updated_fields': updated_fields,
            'closing_date_ru': contract.closing_date.strftime('%d.%m.%Y') if contract.closing_date else '',
            'cost': contract.cost,
            'prolongation': contract.get_prolongation_display() if contract.prolongation else '',
            'comment': contract.comment,
        })


class ContractAISummarizeFieldView(ContractAccessMixin, View):
    """Заполняет одно поле (Предмет договора или Примечание) строго по PDF через AI-сервер."""

    contract_action = 'edit'

    def post(self, request, pk: int):
        contract = get_object_or_404(Contract, pk=pk)
        if not ContractAccessService.can_edit_contract(request.user, contract):
            return JsonResponse({'detail': 'Недостаточно прав для редактирования договора.'}, status=403)

        field = (request.POST.get('field') or '').strip().lower()
        if field not in ('subject', 'comment'):
            return JsonResponse({'detail': 'Некорректное поле (допустимы subject или comment).'}, status=400)

        upload = request.FILES.get('file')
        if upload:
            file_name = os.path.basename(upload.name or 'contract.pdf')
            if not file_name.lower().endswith('.pdf'):
                return JsonResponse({'detail': 'Поддерживаются только PDF-файлы.'}, status=400)
            if upload.size > MAX_AI_PDF_MB * 1024 * 1024:
                return JsonResponse(
                    {'detail': f'Файл слишком большой (максимум {MAX_AI_PDF_MB} МБ).'},
                    status=400,
                )
            file_bytes = upload.read()
        else:
            if not contract.doc_file:
                return JsonResponse({'detail': 'У договора не загружен PDF-файл.'}, status=400)
            try:
                path = contract.doc_file.path
            except Exception:
                return JsonResponse({'detail': 'Не удалось получить путь к PDF-файлу.'}, status=400)
            if not os.path.isfile(path):
                return JsonResponse({'detail': 'PDF-файл отсутствует на диске.'}, status=404)
            file_name = os.path.basename(path)
            with open(path, 'rb') as f:
                file_bytes = f.read()

        if not file_bytes:
            return JsonResponse({'detail': 'PDF-файл пуст.'}, status=400)

        try:
            result = call_ai_summarize_field(file_bytes, file_name=file_name, field=field)
        except (requests.ConnectionError, requests.Timeout):
            return JsonResponse(
                {'detail': 'AI-сервер сейчас недоступен или не успел обработать документ.'},
                status=503,
            )
        except RuntimeError as exc:
            return JsonResponse({'detail': str(exc)}, status=503)

        return JsonResponse(result)

