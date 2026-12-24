from __future__ import annotations

import json
import mimetypes
import os
import re

import requests
from django.conf import settings
from django.db.models import Q

from contracts_app.models import TypeContract, TypeDocuments
from customers_app.models import Counteragent


def get_ai_base_url() -> str:
    return getattr(settings, 'AI_DOCSEARCH_URL', 'http://127.0.0.1:8765').rstrip('/')


def get_ai_timeout() -> int:
    try:
        return int(getattr(settings, 'AI_DOCSEARCH_TIMEOUT', 180))
    except (TypeError, ValueError):
        return 180


def check_ai_service_status() -> dict:
    base = get_ai_base_url()
    try:
        resp = requests.get(f'{base}/health', timeout=1.5)
        if resp.status_code != 200:
            return {'online': False, 'detail': f'HTTP {resp.status_code}'}
        data = resp.json()
        llm = data.get('llm') or {}
        return {
            'online': True,
            'gpu': data.get('gpu'),
            'cuda': bool(data.get('cuda')),
            'llm_available': bool(llm.get('available')),
            'llm_model': llm.get('model'),
        }
    except Exception:
        return {'online': False}


def call_ai_extract_contract(
    file_obj,
    file_name: str,
    contract_types: list[str] | None = None,
    doc_types: list[str] | None = None,
) -> dict:
    base = get_ai_base_url()
    timeout = get_ai_timeout()
    file_obj.seek(0)
    content_type = mimetypes.guess_type(file_name)[0] or 'application/octet-stream'
    files = {'file': (file_name, file_obj.read(), content_type)}
    data = {
        'contract_types': json.dumps(contract_types or [], ensure_ascii=False),
        'doc_types': json.dumps(doc_types or [], ensure_ascii=False),
    }
    resp = requests.post(
        f'{base}/api/extract-contract',
        files=files,
        data=data,
        timeout=(5, timeout),
    )
    if resp.status_code >= 400:
        detail = f'Ошибка AI-сервера (HTTP {resp.status_code})'
        try:
            payload = resp.json()
            if payload.get('detail'):
                detail = str(payload['detail'])
        except Exception:
            pass
        raise RuntimeError(detail)
    return resp.json()


def call_ai_compare_contracts(
    base_path: str,
    base_name: str,
    addendum_path: str,
    addendum_name: str,
) -> dict:
    base_url = get_ai_base_url()
    timeout = get_ai_timeout()
    with open(base_path, 'rb') as bf, open(addendum_path, 'rb') as af:
        files = {
            'base_file': (base_name, bf, 'application/pdf'),
            'addendum_file': (addendum_name, af, 'application/pdf'),
        }
        resp = requests.post(
            f'{base_url}/api/compare-contracts',
            files=files,
            timeout=(5, timeout),
        )
    if resp.status_code >= 400:
        detail = f'Ошибка AI-сервера (HTTP {resp.status_code})'
        try:
            payload = resp.json()
            if payload.get('detail'):
                detail = str(payload['detail'])
        except Exception:
            pass
        raise RuntimeError(detail)
    return resp.json()


def _format_counteragent_label(ca: Counteragent) -> str:
    label = ca.short_name or ca.full_name or f'Контрагент #{ca.pk}'
    if ca.inn:
        label = f'{label} (ИНН {ca.inn})'
    return label


def _match_by_name(items: list[tuple[int, str]], guess: str | None) -> int | None:
    if not guess:
        return None
    target = guess.strip().lower()
    if not target:
        return None
    # Exact match
    for pk, name in items:
        if name.strip().lower() == target:
            return pk
    # Substring match (prefer longest matching name)
    candidates = []
    for pk, name in items:
        low = name.strip().lower()
        if not low:
            continue
        if low in target or target in low:
            candidates.append((len(low), pk))
    if candidates:
        candidates.sort(reverse=True)
        return candidates[0][1]
    return None


def match_extracted_to_portal(extracted: dict) -> dict:
    fields = dict(extracted.get('fields') or {})

    # 1. Counteragent matching (INN first, then name)
    matched_ca = None
    inn_digits = re.sub(r'\D+', '', str(fields.get('counterparty_inn') or ''))
    kpp_digits = re.sub(r'\D+', '', str(fields.get('counterparty_kpp') or ''))

    if inn_digits:
        ca_qs = Counteragent.objects.filter(inn=inn_digits)
        if kpp_digits:
            ca_exact = ca_qs.filter(kpp=kpp_digits).first()
            ca_obj = ca_exact or ca_qs.first()
        else:
            ca_obj = ca_qs.first()
        if ca_obj:
            matched_ca = {
                'id': ca_obj.pk,
                'text': _format_counteragent_label(ca_obj),
                'inn': ca_obj.inn or '',
                'kpp': ca_obj.kpp or '',
            }

    if not matched_ca and fields.get('counterparty_name'):
        raw_name = str(fields['counterparty_name']).strip()
        # Strip legal form quotes for softer match
        core = re.sub(r'[«»"\']', '', raw_name).strip()
        ca_obj = (
            Counteragent.objects.filter(
                Q(short_name__icontains=raw_name)
                | Q(full_name__icontains=raw_name)
                | Q(short_name__icontains=core)
            )
            .first()
        )
        if ca_obj:
            matched_ca = {
                'id': ca_obj.pk,
                'text': _format_counteragent_label(ca_obj),
                'inn': ca_obj.inn or '',
                'kpp': ca_obj.kpp or '',
            }

    # 2. TypeDocuments matching
    doc_types_rows = [(td.pk, td.type_document or '') for td in TypeDocuments.objects.all()]
    matched_doc_type_id = _match_by_name(doc_types_rows, fields.get('doc_type_guess'))

    # 3. TypeContract matching (+ default access)
    contract_types_qs = list(TypeContract.objects.all().select_related('default_access'))
    ct_rows = [(tc.pk, tc.type_contract or '') for tc in contract_types_qs]
    matched_contract_type_id = _match_by_name(ct_rows, fields.get('contract_type_guess'))
    matched_default_access_id = None
    if matched_contract_type_id:
        for tc in contract_types_qs:
            if tc.pk == matched_contract_type_id:
                matched_default_access_id = tc.default_access_id
                break

    return {
        'fields': fields,
        'matched_counteragent': matched_ca,
        'matched_doc_type_id': matched_doc_type_id,
        'matched_contract_type_id': matched_contract_type_id,
        'matched_default_access_id': matched_default_access_id,
        'pages': extracted.get('pages', 0),
        'engine': extracted.get('engine', ''),
        'elapsed_s': extracted.get('elapsed_s', 0.0),
    }


def call_ai_summarize_field(file_bytes: bytes, file_name: str, field: str) -> dict:
    base_url = get_ai_base_url()
    timeout = get_ai_timeout()
    files = {'file': (file_name, file_bytes, 'application/pdf')}
    data = {'field': field}
    resp = requests.post(
        f'{base_url}/api/summarize-contract-field',
        files=files,
        data=data,
        timeout=(5, timeout),
    )
    if resp.status_code >= 400:
        detail = f'Ошибка AI-сервера (HTTP {resp.status_code})'
        try:
            payload = resp.json()
            if payload.get('detail'):
                detail = str(payload['detail'])
        except Exception:
            pass
        raise RuntimeError(detail)
    return resp.json()


def parse_flexible_date(raw: str | None):
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    from datetime import datetime
    for fmt in ('%d.%m.%Y', '%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None
