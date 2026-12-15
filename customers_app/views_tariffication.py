# -*- coding: utf-8 -*-
"""Контроллеры раздела 'Тарификация': формирование снимков на дату, история, отчёты и настройки."""

import datetime
import io
import json
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Tuple
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from customers_app.models import (
    TariffCalculationMapping,
    TariffSnapshot,
    TariffSnapshotLine,
)
from customers_app.services_tariffication import (
    build_tariff_analytics,
    ensure_default_tariff_mappings,
    export_tariff_snapshot_excel,
    generate_tariff_snapshot_from_1c,
    recalculate_tariff_snapshot_totals,
)


TARIFF_GROUP_FULL = "Тарификация (полный доступ)"
TARIFF_GROUP_READ = "Тарификация (чтение)"


def _can_view_tariff(user) -> bool:
    if not user or not user.is_authenticated:
        return False
    return (
        user.is_superuser
        or user.groups.filter(name__in=(TARIFF_GROUP_FULL, TARIFF_GROUP_READ)).exists()
        or user.has_perm("customers_app.view_tariffication")
        or user.has_perm("customers_app.manage_tariffication")
    )


def _can_manage_tariff(user) -> bool:
    if not user or not user.is_authenticated:
        return False
    return (
        user.is_superuser
        or user.groups.filter(name=TARIFF_GROUP_FULL).exists()
        or user.has_perm("customers_app.manage_tariffication")
    )


def _require_view_tariff(request: HttpRequest) -> None:
    if not _can_view_tariff(request.user):
        raise PermissionDenied(
            "Доступ к разделу «Тарификация» ограничен (требуются права просмотра тарификации)."
        )


def _require_manage_tariff(request: HttpRequest) -> None:
    if not _can_manage_tariff(request.user):
        raise PermissionDenied(
            "Формирование и настройка тарификации доступны только суперпользователю или пользователям с правом управления тарификацией."
        )


@login_required
def tariff_dashboard(request: HttpRequest) -> HttpResponse:
    """Главная страница тарификации: выбор даты, запуск формирования из 1С и история снимков."""
    _require_view_tariff(request)

    if request.method == "POST":
        _require_manage_tariff(request)
        raw_date = (request.POST.get("report_date") or "").strip()
        title = (request.POST.get("title") or "").strip()
        notes = (request.POST.get("notes") or "").strip()
        try:
            report_date = datetime.date.fromisoformat(raw_date)
        except ValueError:
            messages.error(request, "Укажите корректную дату тарификации.")
            return redirect("customers_app:tariff_dashboard")

        try:
            snap = generate_tariff_snapshot_from_1c(
                report_date=report_date,
                user=request.user,
                title=title,
                notes=notes,
            )
            messages.success(
                request,
                f"Снимок «{snap.title}» сформирован и сохранён в историю ({snap.employees_count} сотрудников, ФОТ {snap.total_accrued:,.2f} руб.).",
            )
            return redirect("customers_app:tariff_detail", pk=snap.pk)
        except Exception as exc:
            messages.error(
                request,
                f"Ошибка обращения к 1С ЗУП OData: {exc}",
            )
            return redirect("customers_app:tariff_dashboard")

    today = datetime.date.today()
    default_date = today.replace(day=1)
    snapshots = list(
        TariffSnapshot.objects.select_related("created_by").order_by(
            "-report_date", "-created_at"
        )
    )
    latest_snap = snapshots[0] if snapshots else None

    return render(
        request,
        "customers_app/tariff_dashboard.html",
        {
            "title": "Тарификация",
            "snapshots": snapshots,
            "latest_snap": latest_snap,
            "default_date": default_date.isoformat(),
            "can_manage": _can_manage_tariff(request.user),
        },
    )


@login_required
def tariff_detail(request: HttpRequest, pk: int) -> HttpResponse:
    """Просмотр сохранённого снимка тарификации на выбранную дату с группировкой по подразделениям."""
    _require_view_tariff(request)
    snapshot = get_object_or_404(TariffSnapshot.objects.select_related("created_by"), pk=pk)

    hide_vacant = request.GET.get("vacant") == "0"
    search_q = (request.GET.get("q") or "").strip().lower()

    lines_qs = snapshot.lines.order_by("sort_order", "id")
    if hide_vacant:
        lines_qs = lines_qs.filter(is_vacant=False)

    groups: List[Dict] = []
    group_map: Dict[Tuple[str, str], Dict] = {}

    for ln in lines_qs:
        if search_q:
            haystack = f"{ln.division_code} {ln.division_name} {ln.job_name} {ln.okpdr_code} {ln.employee_name}".lower()
            if search_q not in haystack:
                continue
        key = (ln.division_code or "", ln.division_name or "Без подразделения")
        if key not in group_map:
            grp = {
                "code": key[0],
                "name": key[1],
                "lines": [],
                "units": 0,
                "base_salary": 0,
                "harmful": 0,
                "volume": 0,
                "qualification": 0,
                "bonus": 0,
                "other": 0,
                "total": 0,
            }
            group_map[key] = grp
            groups.append(grp)
        grp = group_map[key]
        grp["lines"].append(ln)
        if not ln.is_vacant:
            grp["units"] += float(ln.staff_units)
            grp["base_salary"] += float(ln.base_salary)
            grp["harmful"] += float(ln.harmful_allowance)
            grp["volume"] += float(ln.volume_allowance)
            grp["qualification"] += float(ln.qualification_allowance)
            grp["bonus"] += float(ln.bonus_amount)
            grp["other"] += float(ln.other_amount)
            grp["total"] += float(ln.total_accrued)

    return render(
        request,
        "customers_app/tariff_detail.html",
        {
            "title": snapshot.title,
            "snapshot": snapshot,
            "groups": groups,
            "show_vacant": not hide_vacant,
            "search_q": request.GET.get("q", ""),
            "can_manage": _can_manage_tariff(request.user),
        },
    )


@login_required
def tariff_export_excel(request: HttpRequest, pk: int) -> HttpResponse:
    """Выгрузка сохранённого снимка тарификации в Excel (.xlsx)."""
    _require_view_tariff(request)
    snapshot = get_object_or_404(TariffSnapshot, pk=pk)

    wb = export_tariff_snapshot_excel(snapshot)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    filename = f"tariffication_{snapshot.report_date:%Y-%m-%d}.xlsx"
    response = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
@require_POST
def tariff_refresh(request: HttpRequest, pk: int) -> HttpResponse:
    """Переформирование существующего снимка тарификации из 1С на ту же дату с сохранением ID и заголовка."""
    _require_manage_tariff(request)
    snapshot = get_object_or_404(TariffSnapshot, pk=pk)
    try:
        generate_tariff_snapshot_from_1c(
            report_date=snapshot.report_date,
            user=request.user,
            title=snapshot.title,
            notes=snapshot.notes,
            snapshot=snapshot,
        )
        messages.success(
            request,
            f"Снимок «{snapshot.title}» обновлён из 1С ({snapshot.employees_count} сотрудников, ФОТ {snapshot.total_accrued:,.2f} руб.).",
        )
    except Exception as exc:
        messages.error(request, f"Ошибка обновления тарификации из 1С ЗУП OData: {exc}")
    return redirect("customers_app:tariff_detail", pk=snapshot.pk)


@login_required
@require_POST
def tariff_delete(request: HttpRequest, pk: int) -> HttpResponse:
    """Удаление снимка тарификации из истории."""
    _require_manage_tariff(request)
    snapshot = get_object_or_404(TariffSnapshot, pk=pk)
    title = snapshot.title
    snapshot.delete()
    messages.success(request, f"Снимок тарификации «{title}» удалён.")
    return redirect("customers_app:tariff_dashboard")


def _parse_decimal_input(raw: str, default: str = "0.00") -> Decimal:
    cleaned = (raw or "").strip().replace("\xa0", "").replace(" ", "").replace(",", ".")
    if not cleaned:
        return Decimal(default)
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return Decimal(default)
    return val if val >= 0 else Decimal("0.00")


def _redirect_tariff_detail(request: HttpRequest, pk: int) -> HttpResponse:
    url = reverse("customers_app:tariff_detail", kwargs={"pk": pk})
    params = {}
    q = (request.POST.get("next_q") or "").strip()
    vacant = (request.POST.get("next_vacant") or "").strip()
    if q:
        params["q"] = q
    if vacant == "0":
        params["vacant"] = "0"
    if params:
        url = f"{url}?{urlencode(params)}"
    return redirect(url)


@login_required
@require_POST
def tariff_line_update(request: HttpRequest, pk: int, line_id: int) -> HttpResponse:
    """Редактирование строки сохранённого снимка тарификации с пересчётом итогов."""
    _require_manage_tariff(request)
    snapshot = get_object_or_404(TariffSnapshot, pk=pk)
    line = get_object_or_404(TariffSnapshotLine, pk=line_id, snapshot=snapshot)

    job_name = (request.POST.get("job_name") or "").strip()
    if job_name:
        line.job_name = job_name[:255]
    line.okpdr_code = (request.POST.get("okpdr_code") or "").strip()[:32]
    line.is_vacant = request.POST.get("is_vacant") == "1"
    line.staff_units = _parse_decimal_input(request.POST.get("staff_units", ""), "0.00")

    if line.is_vacant:
        line.employee = None
        line.employee_name = ""
        line.is_combination = False
        line.hourly_rate = None
    else:
        line.employee_name = (request.POST.get("employee_name") or "").strip()[:255]
        line.is_combination = request.POST.get("is_combination") == "1"
        raw_hourly = (request.POST.get("hourly_rate") or "").strip()
        if raw_hourly:
            parsed_hourly = _parse_decimal_input(raw_hourly, "0.00")
            line.hourly_rate = parsed_hourly if parsed_hourly > Decimal("0.00") else None
        else:
            line.hourly_rate = None

    line.base_salary = _parse_decimal_input(request.POST.get("base_salary", ""))
    line.harmful_allowance = _parse_decimal_input(request.POST.get("harmful_allowance", ""))
    line.volume_allowance = _parse_decimal_input(request.POST.get("volume_allowance", ""))
    line.qualification_allowance = _parse_decimal_input(request.POST.get("qualification_allowance", ""))
    line.bonus_amount = _parse_decimal_input(request.POST.get("bonus_amount", ""))
    line.other_amount = _parse_decimal_input(request.POST.get("other_amount", ""))
    line.total_accrued = (
        line.base_salary
        + line.harmful_allowance
        + line.volume_allowance
        + line.qualification_allowance
        + line.bonus_amount
        + line.other_amount
    )
    line.save()
    recalculate_tariff_snapshot_totals(snapshot)

    messages.success(
        request,
        f"Запись «{line.job_name}{' — ' + line.employee_name if line.employee_name else ''}» обновлена.",
    )
    return _redirect_tariff_detail(request, snapshot.pk)


@login_required
@require_POST
def tariff_line_delete(request: HttpRequest, pk: int, line_id: int) -> HttpResponse:
    """Удаление строки из сохранённого снимка тарификации с пересчётом итогов."""
    _require_manage_tariff(request)
    snapshot = get_object_or_404(TariffSnapshot, pk=pk)
    line = get_object_or_404(TariffSnapshotLine, pk=line_id, snapshot=snapshot)
    label = f"{line.job_name}{' — ' + line.employee_name if line.employee_name else ' (вакантная)'}"
    line.delete()
    recalculate_tariff_snapshot_totals(snapshot)
    messages.success(request, f"Строка «{label}» удалена из отчёта.")
    return _redirect_tariff_detail(request, snapshot.pk)


@login_required
def tariff_analytics(request: HttpRequest) -> HttpResponse:
    """Исторические отчёты по тарификации для руководства и HR."""
    _require_view_tariff(request)

    def _to_int(val):
        try:
            return int(val) if val else None
        except ValueError:
            return None

    from_id = _to_int(request.GET.get("from_id"))
    to_id = _to_int(request.GET.get("to_id"))
    analytics = build_tariff_analytics(compare_from_id=from_id, compare_to_id=to_id)

    chart_payload = {
        "timeline": analytics["timeline"],
        "division_stats": analytics["division_stats"],
        "structure_breakdown": analytics["structure_breakdown"],
    }

    return render(
        request,
        "customers_app/tariff_analytics.html",
        {
            "title": "Аналитика и история тарификаций",
            "analytics": analytics,
            "chart_payload_json": json.dumps(chart_payload, ensure_ascii=False),
            "can_manage": _can_manage_tariff(request.user),
        },
    )


@login_required
def tariff_settings(request: HttpRequest) -> HttpResponse:
    """Таблица настройки привязки видов начислений 1С к колонкам тарификации."""
    _require_manage_tariff(request)

    if request.method == "POST":
        action = request.POST.get("action", "save")
        if action == "refresh_1c":
            try:
                added = ensure_default_tariff_mappings(refresh_from_1c=True)
                messages.success(
                    request,
                    f"Справочник видов расчётов из 1С обновлён. Новых позиций добавлено: {added}.",
                )
            except Exception as exc:
                messages.error(request, f"Ошибка загрузки видов расчётов из 1С: {exc}")
            return redirect("customers_app:tariff_settings")

        valid_cols = {c[0] for c in TariffCalculationMapping.COLUMN_CHOICES}
        with transaction.atomic():
            for mapping in TariffCalculationMapping.objects.all():
                new_col = request.POST.get(f"col_{mapping.pk}")
                new_active = request.POST.get(f"active_{mapping.pk}") == "on"
                changed = False
                if new_col in valid_cols and mapping.column_code != new_col:
                    mapping.column_code = new_col
                    changed = True
                if mapping.is_active != new_active:
                    mapping.is_active = new_active
                    changed = True
                if changed:
                    mapping.save(update_fields=["column_code", "is_active", "updated_at"])
        messages.success(
            request,
            "Настройки соответствия видов начислений сохранены. Чтобы пересчитать существующий отчёт по новым правилам, откройте его и нажмите «Обновить из 1С».",
        )
        return redirect("customers_app:tariff_settings")

    ensure_default_tariff_mappings(refresh_from_1c=False)
    mappings = list(
        TariffCalculationMapping.objects.order_by("column_code", "calculation_type_name")
    )

    return render(
        request,
        "customers_app/tariff_settings.html",
        {
            "title": "Настройка начислений тарификации",
            "mappings": mappings,
            "column_choices": TariffCalculationMapping.COLUMN_CHOICES,
        },
    )
