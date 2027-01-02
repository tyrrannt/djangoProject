# -*- coding: utf-8 -*-
"""API умного глобального поиска для Command Palette (Ctrl+K) и голосового поиска.

Ищет по всем основным разделам и типам документов портала, строго ограничивая
выдачу только теми записями, к которым у текущего пользователя реально есть доступ.
"""

import re
from typing import Any, Dict, List, Optional, Set

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpRequest, JsonResponse
from django.urls import reverse

from contracts_app.models import Contract
from customers_app.models import Counteragent, DataBaseUser
from hrdepartment_app.models import (
    Briefings,
    DocumentsJobDescription,
    DocumentsOrder,
    GuidanceDocuments,
    LaborProtection,
    LaborProtectionInstructions,
    OfficialMemo,
    Operational,
    Provisions,
)
from library_app.models import HelpTopic
from logistics_app.models import DocFlowDocument
from tasks_app.models import Task

_WORD_RE = re.compile(r"[а-яёa-z0-9-]+", re.IGNORECASE)

_STOP_WORDS: Set[str] = {
    "найди", "найти", "покажи", "показать", "открой", "открыть",
    "поиск", "ищи", "поищи", "мне", "пожалуйста", "нужна", "нужен",
    "нужно", "где", "про", "по", "в", "во", "на", "для", "о", "об",
    "с", "со", "и", "или", "из", "от", "к", "у", "как",
    "телефон", "номер", "почту", "почта", "email", "контакт", "контакты",
}

_RU_ENDINGS = (
    "иями", "ями", "ами", "ого", "его", "ому", "ему", "ыми", "ими",
    "ую", "юю", "ая", "яя", "ое", "ее", "ые", "ие", "ов", "ев",
    "ей", "ой", "ий", "ый", "ах", "ях", "ом", "ем", "ам", "ям",
    "ию", "ия", "ие", "ии", "ью", "а", "я", "о", "е", "ы", "и", "у", "ю",
)


def _ru_stem(word: str) -> str:
    """Лёгкий стемминг русских падежных окончаний для нечёткого icontains-поиска."""
    w = (word or "").lower().replace("ё", "е").strip("-")
    if len(w) <= 4:
        return w
    for end in _RU_ENDINGS:
        if w.endswith(end) and len(w) - len(end) >= 4:
            return w[: -len(end)]
    return w


def _get_user_access_level(user: Any) -> Optional[int]:
    """Возвращает числовой уровень допуска пользователя (меньше = строже) или None."""
    ua = getattr(user, "user_access", None)
    level = getattr(ua, "level", None) if ua is not None else None
    try:
        return int(level) if level is not None else None
    except (TypeError, ValueError):
        return None


def _apply_access_level(qs, user: Any, access_level: Optional[int]):
    """Фильтрует выборку документов по уровню допуска пользователя (access__level >= level)."""
    if user.is_superuser:
        return qs
    if access_level is None:
        return qs.filter(access__isnull=True)
    return qs.filter(Q(access__isnull=True) | Q(access__level__gte=access_level))


def parse_smart_query(raw_query: str) -> Dict[str, Any]:
    """Разбирает естественный (в т.ч. голосовой) запрос на смысловые стемы и намерения."""
    words = [w.lower().replace("ё", "е") for w in _WORD_RE.findall(raw_query or "")]
    intents: List[str] = []
    content_tokens: List[str] = []

    joined = " ".join(words)
    if any(k in joined for k in ("договор", "контракт", "соглашени")):
        intents.append("contract")
    if any(k in joined for k in ("контрагент", "инн")):
        intents.append("counteragent")
    if any(k in joined for k in ("задач", "поручени")):
        intents.append("task")
    if "командировк" in joined:
        intents.append("memo")
    if "положени" in joined:
        intents.append("provisions")
    if "руководящ" in joined or " рд " in f" {joined} ":
        intents.append("guidance")
    if "нормативн" in joined:
        intents.append("operational")
    if "инструктаж" in joined:
        intents.append("briefings")
    if "должностн" in joined:
        intents.append("jobdescription")
    if "охран" in joined and "труд" in joined:
        intents.extend(["labor_protection", "lpi"])
    elif "инструкц" in joined and "должностн" not in joined:
        intents.append("lpi")
    if "приказ" in joined:
        intents.append("order")
    if any(k in joined for k in ("справк", "помощ", "подключ", "как ")):
        intents.append("help")
    if any(k in joined for k in ("сэд", "служебн", "записк")):
        intents.append("docflow")

    skip_for_content: Set[str] = set(_STOP_WORDS)
    for w in words:
        if w in skip_for_content:
            continue
        if "contract" in intents and (w.startswith("договор") or w.startswith("контракт") or w.startswith("соглашени")):
            continue
        if "counteragent" in intents and (w.startswith("контрагент") or w == "инн"):
            continue
        if "task" in intents and (w.startswith("задач") or w.startswith("поручени")):
            continue
        if "memo" in intents and w.startswith("командировк"):
            continue
        if "provisions" in intents and w.startswith("положени"):
            continue
        if "guidance" in intents and (w.startswith("руководящ") or w in ("рд", "документ", "документы", "документов")):
            continue
        if "operational" in intents and (w.startswith("нормативн") or w.startswith("акт")):
            continue
        if "briefings" in intents and w.startswith("инструктаж"):
            continue
        if "jobdescription" in intents and (w.startswith("должностн") or w.startswith("инструкц")):
            continue
        if "order" in intents and w.startswith("приказ"):
            continue
        if ("lpi" in intents or "labor_protection" in intents) and (
            w.startswith("охран") or w.startswith("труд") or w.startswith("инструкц") or w.startswith("процедур")
        ):
            continue
        content_tokens.append(w)

    stems = [_ru_stem(w) for w in content_tokens if len(w) >= 2]
    all_stems = [_ru_stem(w) for w in words if w not in skip_for_content and len(w) >= 2]

    return {
        "raw": (raw_query or "").strip(),
        "stems": stems or all_stems,
        "all_stems": all_stems,
        "intents": intents,
    }


def _build_tokens_q(stems: List[str], fields: List[str]) -> Q:
    """Строит AND по всем стемам, где каждый стем ищется по OR всех полей."""
    q_all = Q()
    for stem in stems:
        if len(stem) < 2:
            continue
        q_stem = Q()
        for f in fields:
            q_stem |= Q(**{f"{f}__icontains": stem})
        q_all &= q_stem
    return q_all


def _extract_field_text(obj: Any, field_path: str) -> str:
    """Безопасно извлекает строковое значение поля или связанного объекта (fk__field)."""
    val = obj
    for part in field_path.split("__"):
        if val is None:
            return ""
        val = getattr(val, part, None)
    return str(val).lower().replace("ё", "е") if val is not None else ""


def _score_candidate(obj: Any, stems: List[str], fields: List[str]) -> tuple:
    """Оценивает релевантность записи: совпадения с начала слова сильно выше середины слова.

    Например, для стема «водител» слово «водителя» получает +100 (начало слова),
    а «руководитель» / «делопроизводитель» — лишь +5 (вхождение в середину слова).
    """
    texts = [_extract_field_text(obj, f) for f in fields]
    boundary_hits = 0
    score = 0

    for stem in stems:
        if len(stem) < 2:
            continue
        esc = re.escape(stem)
        start_re = re.compile(rf"(?:^|[^а-яёa-z0-9]){esc}")
        exact_re = re.compile(rf"(?:^|[^а-яёa-z0-9]){esc}(?:$|[^а-яёa-z0-9])")

        hit_boundary = False
        hit_mid = False
        best_stem_score = 0
        for idx, txt in enumerate(texts):
            if not txt:
                continue
            if exact_re.search(txt):
                cand_score = 120 + (30 if idx == 0 else 0)
                hit_boundary = True
                if cand_score > best_stem_score:
                    best_stem_score = cand_score
            elif start_re.search(txt):
                cand_score = 100 + (30 if idx == 0 else 0)
                hit_boundary = True
                if cand_score > best_stem_score:
                    best_stem_score = cand_score
            elif stem in txt:
                hit_mid = True
                if 5 > best_stem_score:
                    best_stem_score = 5

        if hit_boundary:
            boundary_hits += 1
        elif hit_mid:
            pass
        score += best_stem_score

    return (boundary_hits, score)


def _filter_with_fallback(qs, stems: List[str], fields: List[str], limit: int = 5):
    """Выбирает пул кандидатов, ранжирует по началу слова и отсеивает ложные подстроки."""
    if not stems:
        return []
    pool_limit = max(limit * 10, 50)
    candidates = list(qs.filter(_build_tokens_q(stems, fields))[:pool_limit])
    if not candidates and len(stems) > 1:
        q_any = Q()
        for stem in sorted(stems, key=len, reverse=True)[:3]:
            for f in fields:
                q_any |= Q(**{f"{f}__icontains": stem})
        candidates = list(qs.filter(q_any)[:pool_limit])

    if not candidates:
        return []

    scored = [(_score_candidate(obj, stems, fields), idx, obj) for idx, obj in enumerate(candidates)]
    has_boundary = any(sc[0][0] > 0 for sc in scored)
    if has_boundary:
        # Если есть настоящие совпадения с начала слова — убираем «руководитель»/«делопроизводитель»
        scored = [sc for sc in scored if sc[0][0] > 0]

    scored.sort(key=lambda item: (-item[0][0], -item[0][1], item[1]))
    return [item[2] for item in scored[:limit]]


# Декларативный список типовых моделей документов HR-контура
_HR_DOC_SOURCES = (
    ("provisions", Provisions, "hrdepartment_app.view_provisions", "Положения", "hrdepartment_app:provisions", "bx-book-bookmark", True),
    ("guidance", GuidanceDocuments, "hrdepartment_app.view_guidancedocuments", "Руководящие документы", "hrdepartment_app:guidance_documents", "bx-book-open", True),
    ("operational", Operational, "hrdepartment_app.view_operational", "Нормативные акты", "hrdepartment_app:operational", "bx-certification", False),
    ("briefings", Briefings, "hrdepartment_app.view_briefings", "Инструктажи", "hrdepartment_app:briefings", "bx-chalkboard", True),
    ("labor_protection", LaborProtection, "hrdepartment_app.view_laborprotection", "Охрана труда", "hrdepartment_app:labor_protection", "bx-shield-alt-2", True),
    ("lpi", LaborProtectionInstructions, "hrdepartment_app.view_laborprotectioninstructions", "Инструкции по ТО ВС", "hrdepartment_app:lpi", "bx-shield-quarter", True),
)


@login_required
def command_search_api(request: HttpRequest) -> JsonResponse:
    """Возвращает JSON-результаты умного поиска строго по доступным пользователю записям."""
    if request.method != "GET":
        return JsonResponse({"results": []}, status=405)

    query = (request.GET.get("q") or "").strip()
    if len(query) < 2:
        return JsonResponse({"results": []})

    user = request.user
    is_privileged = bool(user.is_superuser or user.is_staff)
    access_level = _get_user_access_level(user)

    parsed = parse_smart_query(query)
    stems = parsed["stems"]
    all_stems = parsed["all_stems"]
    intents = parsed["intents"]

    groups: Dict[str, List[Dict[str, Any]]] = {
        "staff": [],
        "contract": [],
        "counteragent": [],
        "provisions": [],
        "guidance": [],
        "operational": [],
        "briefings": [],
        "labor_protection": [],
        "lpi": [],
        "jobdescription": [],
        "order": [],
        "task": [],
        "memo": [],
        "docflow": [],
        "help": [],
    }

    # 1. Типовые документы HR (Положения, Руководящие, Нормативные акты, Инструктажи, ОТ, ИОТ/ТО ВС)
    for key, model, perm, group_label, url_name, icon, has_access_fk in _HR_DOC_SOURCES:
        if not (user.is_superuser or user.has_perm(perm)):
            continue
        doc_stems = stems if key in intents else all_stems
        base_qs = model.objects.filter(actuality=True).order_by("-document_date", "-pk")
        if has_access_fk:
            base_qs = _apply_access_level(base_qs, user, access_level)

        # Если пользователь прямо назвал категорию без уточнения — показываем свежие документы этой категории
        if key in intents and not doc_stems:
            items = list(base_qs[:5])
        else:
            items = _filter_with_fallback(base_qs, doc_stems, ["document_name", "document_number"], limit=5)

        for obj in items:
            num_str = f"№ {obj.document_number}" if obj.document_number else ""
            date_str = obj.document_date.strftime("%d.%m.%Y") if obj.document_date else ""
            sub = " • ".join(p for p in (num_str, f"от {date_str}" if date_str else "") if p) or group_label
            groups[key].append({
                "type": key,
                "group": group_label,
                "title": (obj.document_name or f"{group_label} #{obj.pk}").strip(),
                "subtitle": sub,
                "url": reverse(url_name, args=[obj.pk]),
                "icon": icon,
            })

    # 2. Должностные инструкции
    if user.is_superuser or user.has_perm("hrdepartment_app.view_documentsjobdescription"):
        jd_base = _apply_access_level(
            DocumentsJobDescription.objects.filter(actuality=True)
            .select_related("document_job", "document_division")
            .order_by("-document_date", "-pk"),
            user,
            access_level,
        )
        jd_stems = stems if "jobdescription" in intents else all_stems
        jd_fields = ["document_name", "document_number", "document_job__name", "document_division__name"]
        jd_items = (
            list(jd_base[:5])
            if ("jobdescription" in intents and not jd_stems)
            else _filter_with_fallback(jd_base, jd_stems, jd_fields, limit=5)
        )
        for jd in jd_items:
            job_str = str(jd.document_job.name) if jd.document_job and jd.document_job.name else ""
            div_str = str(jd.document_division.name) if jd.document_division and jd.document_division.name else ""
            title = (jd.document_name or "").strip() or (f"ДИ: {job_str}" if job_str else f"ДИ #{jd.pk}")
            sub_parts = [p for p in (job_str, div_str, f"№ {jd.document_number}" if jd.document_number else "") if p]
            groups["jobdescription"].append({
                "type": "jobdescription",
                "group": "Должностные инструкции",
                "title": title,
                "subtitle": " • ".join(sub_parts),
                "url": reverse("hrdepartment_app:jobdescription", args=[jd.pk]),
                "icon": "bx-book-content",
            })

    # 3. Приказы
    if user.is_superuser or user.has_perm("hrdepartment_app.view_documentsorder"):
        orders_base = _apply_access_level(
            DocumentsOrder.objects.select_related("document_name").order_by("-document_date", "-pk"),
            user,
            access_level,
        )
        order_stems = stems if "order" in intents else all_stems
        order_fields = ["document_number", "document_name__name", "description"]
        for order in _filter_with_fallback(orders_base, order_stems, order_fields, limit=5):
            date_str = order.document_date.strftime("%d.%m.%Y") if order.document_date else ""
            num_str = order.document_number or f"#{order.pk}"
            title = f"Приказ № {num_str}" + (f" от {date_str}" if date_str else "")
            subtitle = (
                str(order.document_name.name)
                if order.document_name and order.document_name.name
                else order.get_document_order_type_display()
            )
            groups["order"].append({
                "type": "order",
                "group": "Приказы",
                "title": title,
                "subtitle": subtitle,
                "url": reverse("hrdepartment_app:order", args=[order.pk]),
                "icon": "bx-file",
            })

    # 4. Договоры
    if user.is_superuser or user.has_perm("contracts_app.view_contract"):
        c_base = _apply_access_level(
            Contract.objects.select_related("contract_counteragent").order_by("-date_conclusion", "-pk"),
            user,
            access_level,
        )
        c_fields = [
            "contract_number", "subject_contract", "comment",
            "contract_counteragent__short_name", "contract_counteragent__full_name",
            "contract_counteragent__inn",
        ]
        c_stems = stems if ("contract" in intents or "counteragent" in intents) else all_stems
        for c in _filter_with_fallback(c_base, c_stems, c_fields, limit=5):
            ca_name = (
                (c.contract_counteragent.short_name or c.contract_counteragent.full_name)
                if c.contract_counteragent
                else ""
            )
            num_str = c.contract_number or f"#{c.pk}"
            date_str = c.date_conclusion.strftime("%d.%m.%Y") if c.date_conclusion else ""
            title = f"Договор № {num_str}" + (f" от {date_str}" if date_str else "")
            sub = " • ".join(p for p in (ca_name, (c.subject_contract or "")[:70]) if p)
            groups["contract"].append({
                "type": "contract",
                "group": "Договоры",
                "title": title,
                "subtitle": sub,
                "url": reverse("contracts_app:detail", args=[c.pk]),
                "icon": "bx-file-find",
            })

    # 5. Контрагенты
    if user.is_superuser or user.has_perm("customers_app.view_counteragent") or user.has_perm("contracts_app.view_contract"):
        ca_base = Counteragent.objects.all().order_by("short_name", "pk")
        ca_stems = stems if ("counteragent" in intents or "contract" in intents) else all_stems
        for ca in _filter_with_fallback(ca_base, ca_stems, ["short_name", "full_name", "inn", "ogrn"], limit=5):
            groups["counteragent"].append({
                "type": "counteragent",
                "group": "Контрагенты",
                "title": ca.short_name or ca.full_name or f"Контрагент #{ca.pk}",
                "subtitle": f"ИНН: {ca.inn}" if ca.inn else (ca.full_name or "")[:70],
                "url": reverse("customers_app:counteragent", args=[ca.pk]),
                "icon": "bx-buildings",
            })

    # 6. Сотрудники (поиск по личному телефону — только staff/superuser)
    staff_fields = [
        "last_name", "first_name", "surname", "title", "email",
        "service_number", "user_work_profile__job__name", "user_work_profile__divisions__name",
    ]
    if is_privileged:
        staff_fields.append("personal_phone")
    staff_base = (
        DataBaseUser.objects.filter(is_active=True)
        .select_related("user_work_profile__job", "user_work_profile__divisions")
        .order_by("last_name", "first_name", "pk")
    )
    staff_stems = all_stems if all_stems else [query]
    for person in _filter_with_fallback(staff_base, staff_stems, staff_fields, limit=5):
        parts = [person.last_name, person.first_name, person.surname]
        full_name = " ".join(p for p in parts if p).strip() or person.title or person.username
        subtitle_parts: List[str] = []
        wp = getattr(person, "user_work_profile", None)
        if wp:
            if wp.job:
                subtitle_parts.append(str(wp.job))
            if wp.divisions:
                subtitle_parts.append(str(wp.divisions))
        groups["staff"].append({
            "type": "staff",
            "group": "Сотрудники",
            "title": full_name,
            "subtitle": " • ".join(subtitle_parts),
            "url": reverse("customers_app:staff", args=[person.pk]),
            "icon": "bx-user",
        })

    # 7. Поручения (СТРОГО только те, что реально открываются в TaskDetailView — даже для superuser!)
    if stems or all_stems:
        t_base = Task.objects.filter(
            Q(user=user)
            | Q(responsible=user)
            | Q(assignees=user)
            | Q(observers=user)
            | Q(shared_with=user)
        ).distinct().order_by("-created_at")
        t_stems = stems if "task" in intents else all_stems
        for t in _filter_with_fallback(t_base, t_stems, ["title", "description"], limit=4):
            groups["task"].append({
                "type": "task",
                "group": "Поручения",
                "title": t.title or f"Поручение #{t.pk}",
                "subtitle": t.get_status_display() if hasattr(t, "get_status_display") else "",
                "url": reverse("tasks_app:task-detail", args=[t.pk]),
                "icon": "bx-task",
            })

    # 8. Служебные записки (OfficialMemo)
    if stems or all_stems:
        m_base = OfficialMemo.objects.select_related("person").order_by("-date_of_creation", "-pk")
        if not (user.is_superuser or user.has_perm("hrdepartment_app.view_officialmemo")):
            m_base = m_base.filter(Q(person=user) | Q(responsible=user)).distinct()
        m_stems = stems if "memo" in intents else all_stems
        for m in _filter_with_fallback(m_base, m_stems, ["title", "comments", "person__last_name"], limit=4):
            person_str = (m.person.title or m.person.last_name) if m.person else ""
            groups["memo"].append({
                "type": "memo",
                "group": "Служебные записки",
                "title": m.title or f"СЗ #{m.pk}",
                "subtitle": person_str,
                "url": reverse("hrdepartment_app:memo", args=[m.pk]),
                "icon": "bx-note",
            })

    # 9. Документы СЭД (с иерархической проверкой подразделений)
    if stems or all_stems:
        df_base = DocFlowDocument.objects.select_related("doc_type").order_by("-created_at")
        if not is_privileged:
            from customers_app.services.org_structure_service import OrgStructureService
            accessible_div_ids = OrgStructureService.get_user_accessible_division_ids(user)
            personal_q = (
                Q(initiator=user)
                | Q(responsible=user)
                | Q(route_steps__assigned_user=user)
                | Q(route_steps__assigned_users=user)
                | Q(route_steps__approved_users=user)
                | Q(approval_logs__user=user)
            )
            hierarchy_q = (
                Q(initiator__user_work_profile__divisions__in=accessible_div_ids)
                | Q(responsible__user_work_profile__divisions__in=accessible_div_ids)
                | Q(route_steps__assigned_division__in=accessible_div_ids)
            ) if accessible_div_ids else Q()
            df_base = df_base.filter(personal_q | hierarchy_q).distinct()
        df_stems = stems if "docflow" in intents else all_stems
        for doc in _filter_with_fallback(df_base, df_stems, ["reg_number", "title", "description"], limit=4):
            groups["docflow"].append({
                "type": "docflow",
                "group": "СЭД",
                "title": f"{doc.reg_number or 'Черновик'} — {doc.title}",
                "subtitle": doc.doc_type.name if doc.doc_type else "",
                "url": reverse("logistics_app:docflow_detail", args=[doc.pk]),
                "icon": "bx-file-blank",
            })

    # 10. Справка портала
    if stems or all_stems:
        help_base = HelpTopic.objects.all().order_by("pk")
        help_stems = stems if "help" in intents else all_stems
        for topic in _filter_with_fallback(help_base, help_stems, ["title", "text"], limit=4):
            groups["help"].append({
                "type": "help",
                "group": "Справка",
                "title": topic.title,
                "subtitle": "Справочное руководство портала",
                "url": reverse("library_app:help", args=[topic.pk]),
                "icon": "bx-help-circle",
            })

    default_order = [
        "staff", "contract", "counteragent", "provisions", "guidance",
        "operational", "jobdescription", "order", "briefings",
        "labor_protection", "lpi", "task", "memo", "docflow", "help",
    ]
    order: List[str] = []
    for k in intents:
        if k in groups and k not in order:
            order.append(k)
    for k in default_order:
        if k not in order:
            order.append(k)

    results: List[Dict[str, Any]] = []
    for key in order:
        results.extend(groups[key])

    return JsonResponse({"results": results[:18]})
