# -*- coding: utf-8 -*-
"""API умного глобального поиска для Command Palette (Ctrl+K) и голосового поиска."""

import re
from typing import Any, Dict, List, Set

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpRequest, JsonResponse
from django.urls import reverse

from customers_app.models import DataBaseUser
from hrdepartment_app.models import (
    DocumentsJobDescription,
    DocumentsOrder,
    LaborProtectionInstructions,
)
from library_app.models import HelpTopic
from logistics_app.models import DocFlowDocument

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


def parse_smart_query(raw_query: str) -> Dict[str, Any]:
    """Разбирает естественный (в т.ч. голосовой) запрос на смысловые стемы и намерение."""
    words = [w.lower().replace("ё", "е") for w in _WORD_RE.findall(raw_query or "")]
    intents: List[str] = []
    content_tokens: List[str] = []

    joined = " ".join(words)
    if "должностн" in joined:
        intents.append("jobdescription")
    if "охран" in joined and "труд" in joined:
        intents.append("lpi")
    if "приказ" in joined:
        intents.append("order")
    if any(k in joined for k in ("справк", "помощ", "подключ", "как ")):
        intents.append("help")
    if any(k in joined for k in ("сэд", "служебн", "записк", "документ")):
        intents.append("docflow")

    skip_for_content: Set[str] = set(_STOP_WORDS)
    for w in words:
        if w in skip_for_content:
            continue
        if "jobdescription" in intents and (w.startswith("должностн") or w.startswith("инструкц")):
            continue
        if "order" in intents and w.startswith("приказ"):
            continue
        if "lpi" in intents and (w.startswith("охран") or w.startswith("труд") or w.startswith("инструкц")):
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


def _filter_with_fallback(qs, stems: List[str], fields: List[str], limit: int = 6):
    """Сначала строгий AND по всем словам, затем (если пусто) — хотя бы по 2/1 длинному стему."""
    if not stems:
        return []
    strict_qs = qs.filter(_build_tokens_q(stems, fields))[:limit]
    res = list(strict_qs)
    if res or len(stems) == 1:
        return res
    # Мягкий фоллбэк: OR по самым длинным стемам (игнорируем возможные оговорки)
    q_any = Q()
    for stem in sorted(stems, key=len, reverse=True)[:3]:
        for f in fields:
            q_any |= Q(**{f"{f}__icontains": stem})
    return list(qs.filter(q_any)[:limit])


@login_required
def command_search_api(request: HttpRequest) -> JsonResponse:
    """Возвращает JSON-результаты умного поиска по порталу."""
    if request.method != "GET":
        return JsonResponse({"results": []}, status=405)

    query = (request.GET.get("q") or "").strip()
    if len(query) < 2:
        return JsonResponse({"results": []})

    parsed = parse_smart_query(query)
    stems = parsed["stems"]
    all_stems = parsed["all_stems"]
    intents = parsed["intents"]
    is_privileged = bool(request.user.is_superuser or request.user.is_staff)

    groups: Dict[str, List[Dict[str, Any]]] = {
        "jobdescription": [],
        "staff": [],
        "order": [],
        "lpi": [],
        "docflow": [],
        "help": [],
    }

    # 1. Должностные инструкции
    jd_stems = stems if "jobdescription" in intents else all_stems
    if jd_stems:
        jd_base = (
            DocumentsJobDescription.objects.filter(actuality=True)
            .select_related("document_job", "document_division")
            .order_by("-document_date", "-pk")
        )
        jd_fields = ["document_name", "document_number", "document_job__name", "document_division__name"]
        jd_items = _filter_with_fallback(jd_base, jd_stems, jd_fields, limit=6)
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

    # 2. Сотрудники (поиск по личному телефону — только staff/superuser!)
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
    for person in _filter_with_fallback(staff_base, staff_stems, staff_fields, limit=6):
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

    # 3. Приказы
    can_view_orders = is_privileged or request.user.has_perm("hrdepartment_app.view_documentsorder")
    if can_view_orders and (stems or all_stems):
        orders_base = DocumentsOrder.objects.select_related("document_name").order_by("-document_date", "-pk")
        order_stems = stems if "order" in intents else all_stems
        order_fields = ["document_number", "document_name__name", "description"]
        for order in _filter_with_fallback(orders_base, order_stems, order_fields, limit=6):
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

    # 4. Инструкции по охране труда
    if stems or all_stems:
        lpi_base = LaborProtectionInstructions.objects.filter(actuality=True).order_by("-document_date", "-pk")
        lpi_stems = stems if "lpi" in intents else all_stems
        for lpi in _filter_with_fallback(lpi_base, lpi_stems, ["document_name", "document_number"], limit=4):
            groups["lpi"].append({
                "type": "lpi",
                "group": "Охрана труда",
                "title": (lpi.document_name or f"ИОТ #{lpi.pk}").strip(),
                "subtitle": f"№ {lpi.document_number}" if lpi.document_number else "Инструкция по охране труда",
                "url": reverse("hrdepartment_app:lpi", args=[lpi.pk]),
                "icon": "bx-shield-quarter",
            })

    # 5. Документы СЭД (с учётом прав доступа)
    if stems or all_stems:
        df_base = DocFlowDocument.objects.select_related("doc_type").order_by("-created_at")
        if not is_privileged:
            user = request.user
            df_base = df_base.filter(
                Q(initiator=user)
                | Q(responsible=user)
                | Q(route_steps__assigned_user=user)
                | Q(route_steps__assigned_users=user)
            ).distinct()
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

    # 6. Справка портала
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

    # Порядок вывода: сначала группы из распознанного intent, затем остальные
    default_order = ["staff", "jobdescription", "order", "lpi", "docflow", "help"]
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

    return JsonResponse({"results": results[:16]})
