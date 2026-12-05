# -*- coding: utf-8 -*-
"""API быстрого поиска для Command Palette (Ctrl+K)."""

from typing import Any, Dict, List

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpRequest, JsonResponse
from django.urls import reverse

from customers_app.models import DataBaseUser
from hrdepartment_app.models import DocumentsOrder


@login_required
def command_search_api(request: HttpRequest) -> JsonResponse:
    """Возвращает JSON-результаты быстрого поиска сотрудников и приказов.

    Args:
        request: Входящий HTTP-запрос с параметром строки запроса ``q``.

    Returns:
        JsonResponse: Словарь вида ``{"results": [...]}``.
    """
    if request.method != "GET":
        return JsonResponse({"results": []}, status=405)

    query = (request.GET.get("q") or "").strip()
    if len(query) < 2:
        return JsonResponse({"results": []})

    results: List[Dict[str, Any]] = []

    staff_qs = (
        DataBaseUser.objects.filter(is_active=True)
        .select_related("user_work_profile__job", "user_work_profile__divisions")
        .filter(
            Q(last_name__icontains=query)
            | Q(first_name__icontains=query)
            | Q(surname__icontains=query)
            | Q(title__icontains=query)
            | Q(email__icontains=query)
            | Q(service_number__icontains=query)
            | Q(personal_phone__icontains=query)
        )
        .order_by("last_name", "first_name", "pk")[:6]
    )

    for person in staff_qs:
        parts = [person.last_name, person.first_name, person.surname]
        full_name = " ".join(p for p in parts if p).strip()
        if not full_name:
            full_name = person.title or person.username

        subtitle_parts: List[str] = []
        work_profile = getattr(person, "user_work_profile", None)
        if work_profile:
            if work_profile.job:
                subtitle_parts.append(str(work_profile.job))
            if work_profile.divisions:
                subtitle_parts.append(str(work_profile.divisions))

        results.append(
            {
                "type": "staff",
                "group": "Сотрудники",
                "title": full_name,
                "subtitle": " • ".join(subtitle_parts),
                "url": reverse("customers_app:staff", args=[person.pk]),
                "icon": "bx-user",
            }
        )

    can_view_orders = (
        request.user.is_superuser
        or request.user.is_staff
        or request.user.has_perm("hrdepartment_app.view_documentsorder")
    )
    if can_view_orders:
        orders_qs = (
            DocumentsOrder.objects.select_related("document_name")
            .filter(
                Q(document_number__icontains=query)
                | Q(document_name__name__icontains=query)
                | Q(description__icontains=query)
            )
            .order_by("-document_date", "-pk")[:6]
        )

        for order in orders_qs:
            date_str = order.document_date.strftime("%d.%m.%Y") if order.document_date else ""
            num_str = order.document_number or f"#{order.pk}"
            title = f"Приказ № {num_str}" + (f" от {date_str}" if date_str else "")
            subtitle = (
                str(order.document_name.name)
                if order.document_name and order.document_name.name
                else order.get_document_order_type_display()
            )
            results.append(
                {
                    "type": "order",
                    "group": "Приказы",
                    "title": title,
                    "subtitle": subtitle,
                    "url": reverse("hrdepartment_app:order", args=[order.pk]),
                    "icon": "bx-file",
                }
            )

    return JsonResponse({"results": results})
