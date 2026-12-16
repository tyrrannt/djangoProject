# -*- coding: utf-8 -*-
"""Контроллеры матрицы планирования экипажей, справочника ПСР, пресетов и импорта Excel."""

import datetime
import json
from typing import Any, Dict, List, Tuple

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.html import escape
from django.views.decorators.http import require_POST

from customers_app.models import DataBaseUser
from flight_planning.models import (
    CREW_ROLES,
    CrewMember,
    EmployeeStatusRecord,
    EmployeeStatusType,
    MatrixPilotRow,
    PeriodicCheckRecord,
    PeriodicCheckType,
    PilotAssignment,
    PilotDayCell,
    PsrPoint,
    SchedulePreset,
    SchedulePresetStep,
)
from flight_planning.permissions import flight_crew_planner_required
from flight_planning.views import ALLOWED_JOBS
from flight_planning.services_matrix import (
    ROLE_SHORT_LABELS,
    add_calendar_month,
    apply_matrix_cells,
    apply_preset_batch,
    ensure_default_matrix_data,
    format_minutes_to_hhmm,
    import_matrix_from_excel,
    infer_pilot_role,
    parse_hhmm_to_minutes,
)
from hrdepartment_app.models import PlaceProductionActivity, ReportCard


ROLE_SORT_PRIORITY: Dict[str, int] = {
    "pilot_instructor": 1,           # ПИ
    "commander": 2,                  # КВС
    "copilot": 3,                    # ВП
    "flight_engineer_instructor": 4, # БМ-И
    "flight_engineer": 5,            # БМ
}


REPORT_CARD_TO_MATRIX: Dict[str, Tuple[str, str, str]] = {
    "18": ("ОТ", "#FEE2E2", "Табель: График отпусков"),
    "2": ("от", "#DCFCE7", "Табель: Ежегодный отпуск"),
    "3": ("от", "#DCFCE7", "Табель: Доп. ежегодный отпуск"),
    "10": ("от", "#DCFCE7", "Табель: Дополнительный отпуск"),
    "12": ("от", "#DCFCE7", "Табель: Основной отпуск"),
    "5": ("уо", "#E0E7FF", "Табель: Учебный отпуск"),
    "4": ("б/с", "#F1F5F9", "Табель: Отпуск за свой счёт"),
    "9": ("б/с", "#F1F5F9", "Табель: Отпуск без оплаты"),
    "16": ("Б", "#FECACA", "Табель: Больничный"),
    "17": ("ВЛ", "#FEF08A", "Табель: Медосмотр"),
    "20": ("в", "#E2E8F0", "Табель: Отгул"),
    "14": ("СП", "#DBEAFE", "Табель: Служебная поездка"),
    "15": ("К", "#DBEAFE", "Табель: Командировка"),
}


def _crew_num_sort_key(crew_num: str):
    s = (crew_num or "").strip()
    if not s:
        return (1, 999999, "")
    digits = "".join(ch for ch in s if ch.isdigit())
    return (0, int(digits) if digits else 999999, s)


def _parse_date(val: str, default: datetime.date) -> datetime.date:
    try:
        return datetime.date.fromisoformat((val or "").strip())
    except ValueError:
        return default


def _serialize_presets() -> List[Dict[str, Any]]:
    presets = SchedulePreset.objects.prefetch_related("steps").filter(is_active=True).order_by("id")
    out: List[Dict[str, Any]] = []
    for p in presets:
        steps = [
            {
                "id": s.pk,
                "order": s.order,
                "step_type": s.step_type,
                "step_label": s.get_step_type_display(),
                "duration_mode": s.duration_mode,
                "days_count": s.days_count,
            }
            for s in p.steps.order_by("order", "id")
        ]
        out.append(
            {
                "id": p.pk,
                "name": p.name,
                "description": p.description,
                "steps": steps,
            }
        )
    return out


@login_required
@flight_crew_planner_required
def matrix_planning_view(request: HttpRequest) -> HttpResponse:
    """Рабочее место специалиста по планированию: матрица в стиле Excel + генератор пресетов."""
    ensure_default_matrix_data()

    today = timezone.localdate()
    default_start = today.replace(day=1)
    start_date = _parse_date(request.GET.get("start", ""), default_start)
    try:
        months_count = max(1, min(12, int(request.GET.get("months", 3))))
    except (TypeError, ValueError):
        months_count = 3

    end_cursor = start_date
    for _ in range(months_count):
        end_cursor = add_calendar_month(end_cursor)
    end_date = end_cursor - datetime.timedelta(days=1)

    dates_list: List[datetime.date] = []
    cur = start_date
    while cur <= end_date:
        dates_list.append(cur)
        cur += datetime.timedelta(days=1)

    # Группировка шапки по месяцам
    month_names_ru = [
        "", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
        "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
    ]
    month_spans: List[Dict[str, Any]] = []
    for d in dates_list:
        key = (d.year, d.month)
        if not month_spans or month_spans[-1]["key"] != key:
            month_spans.append(
                {
                    "key": key,
                    "label": f"{month_names_ru[d.month]} {d.year}",
                    "count": 1,
                }
            )
        else:
            month_spans[-1]["count"] += 1

    # Автоматически добавляем в матрицу сотрудников, назначенных в экипажи на /flight/ в выбранном периоде
    existing_row_pilots = set(MatrixPilotRow.objects.values_list("pilot_id", flat=True))
    cm_in_range = list(
        CrewMember.objects.select_related("crew", "crew__mpd", "crew__psr_point", "crew__aircraft", "member")
        .filter(crew__date__gte=start_date, crew__date__lte=end_date)
    )
    pa_in_range = list(
        PilotAssignment.objects.select_related("mpd", "crew", "crew__psr_point", "crew__aircraft", "pilot")
        .filter(date__gte=start_date, date__lte=end_date)
    )
    for cm in cm_in_range:
        if cm.member_id not in existing_row_pilots:
            MatrixPilotRow.objects.create(
                pilot=cm.member,
                mpd=cm.crew.mpd,
                role=cm.role or infer_pilot_role(cm.member),
                is_active=True,
            )
            existing_row_pilots.add(cm.member_id)
    for pa in pa_in_range:
        if pa.pilot_id not in existing_row_pilots:
            MatrixPilotRow.objects.create(
                pilot=pa.pilot,
                mpd=pa.mpd,
                role=pa.role_in_crew or infer_pilot_role(pa.pilot),
                is_active=True,
            )
            existing_row_pilots.add(pa.pilot_id)

    rows = list(
        MatrixPilotRow.objects.select_related(
            "pilot", "pilot__user_profile", "pilot__user_work_profile__job", "mpd"
        )
        .filter(is_active=True)
        .order_by("mpd__name", "sort_order", "crew_number", "pilot__last_name", "pilot__first_name")
    )
    pilot_ids = [r.pilot_id for r in rows]

    cells_map: Dict[int, Dict[datetime.date, Dict[str, Any]]] = {pid: {} for pid in pilot_ids}
    layers_map: Dict[int, Dict[datetime.date, Dict[str, Dict[str, Any]]]] = {pid: {} for pid in pilot_ids}

    def _put_layer(pid: int, dt: datetime.date, layer_key: str, payload: Dict[str, Any]) -> None:
        layers_map.setdefault(pid, {}).setdefault(dt, {})[layer_key] = payload
        cells_map.setdefault(pid, {})[dt] = payload

    # 0. Табель учёта рабочего времени (отпуска по графику, проведённые отпуска, больничные, медосмотр)
    rc_qs = (
        ReportCard.objects.filter(
            employee_id__in=pilot_ids,
            report_card_day__gte=start_date,
            report_card_day__lte=end_date,
            record_type__in=list(REPORT_CARD_TO_MATRIX.keys()),
        )
    )
    for rc in rc_qs:
        m_code, m_col, m_label = REPORT_CARD_TO_MATRIX[rc.record_type]
        _put_layer(
            rc.employee_id,
            rc.report_card_day,
            "hr",
            {
                "code": m_code,
                "color": m_col,
                "comment": rc.reason_adjustment or m_label,
                "mpd_id": None,
                "psr_id": None,
                "flight_minutes": 0,
                "flight_hhmm": "",
                "source": "report_card",
            },
        )

    # 1. Статусы сотрудников (ОТ, Б, РЕЗ и т.д.)
    status_qs = (
        EmployeeStatusRecord.objects.select_related("status_type")
        .filter(employee_id__in=pilot_ids, start_date__lte=end_date, end_date__gte=start_date)
    )
    for sr in status_qs:
        d = max(sr.start_date, start_date)
        d_end = min(sr.end_date, end_date)
        st_name = sr.status_type.name
        st_low = st_name.lower()
        st_code = (getattr(sr.status_type, "matrix_code", "") or "").strip() or (
            "ОТ"
            if "отпуск" in st_low
            else ("Б" if "больнич" in st_low else ("РЕЗ" if "резерв" in st_low else ("СП" if "служебн" in st_low else ("К" if "командиров" in st_low else st_name[:8]))))
        )
        while d <= d_end:
            _put_layer(
                sr.employee_id,
                d,
                "hr",
                {
                    "code": st_code,
                    "color": sr.status_type.color or "#E2E8F0",
                    "comment": sr.notes or f"Состояние: {st_name}",
                    "mpd_id": None,
                    "psr_id": None,
                    "flight_minutes": 0,
                    "flight_hhmm": "",
                    "source": "status",
                },
            )
            d += datetime.timedelta(days=1)

    # 2. Периодические проверки (ВЛ, ПЛ, КВ, ТПЛ, ППР, ТРН, НАС, УЧ и др.)
    check_qs = (
        PeriodicCheckRecord.objects.select_related("check_type")
        .filter(employee_id__in=pilot_ids, start_date__gte=start_date, start_date__lte=end_date)
    )
    for cr in check_qs:
        ct_code = (getattr(cr.check_type, "code", "") or cr.check_type.name[:6]).strip()
        _put_layer(
            cr.employee_id,
            cr.start_date,
            "checks",
            {
                "code": ct_code,
                "color": "#FEF08A",
                "comment": getattr(cr, "notes", "") or f"Проверка: {cr.check_type.name}",
                "mpd_id": None,
                "psr_id": None,
                "flight_minutes": 0,
                "flight_hhmm": "",
                "source": "check",
            },
        )

    # 2.1. Актуальные сроки действия («Действует до») периодических мероприятий
    latest_checks_by_key: Dict[Tuple[int, int, int], PeriodicCheckRecord] = {}
    all_checks = (
        PeriodicCheckRecord.objects.select_related("check_type", "aircraft_type")
        .filter(employee_id__in=pilot_ids)
        .order_by("employee_id", "check_type_id", "aircraft_type_id", "-end_date", "-start_date")
    )
    for rec in all_checks:
        key = (rec.employee_id, rec.check_type_id, rec.aircraft_type_id or 0)
        if key not in latest_checks_by_key:
            latest_checks_by_key[key] = rec

    checks_summary_by_pilot: Dict[int, List[Dict[str, Any]]] = {}
    expiring_map: Dict[int, Dict[datetime.date, List[Dict[str, Any]]]] = {}
    for rec in latest_checks_by_key.values():
        ct_code = (getattr(rec.check_type, "code", "") or rec.check_type.name[:6]).strip()
        ct_name = rec.check_type.name
        ac_suffix = f" ({rec.aircraft_type})" if rec.aircraft_type else ""
        days_left = (rec.end_date - today).days
        if days_left < 0:
            st = "expired"
            left_text = f"просрочено {abs(days_left)} дн."
        elif days_left <= 30:
            st = "warning"
            left_text = f"ост. {days_left} дн."
        else:
            st = "ok"
            left_text = f"ост. {days_left} дн."
        item_info = {
            "code": ct_code,
            "name": f"{ct_name}{ac_suffix}",
            "end_date": rec.end_date,
            "end_date_str": rec.end_date.strftime("%d.%m.%Y"),
            "days_left": days_left,
            "status": st,
            "left_text": left_text,
        }
        checks_summary_by_pilot.setdefault(rec.employee_id, []).append(item_info)
        if start_date <= rec.end_date <= end_date:
            expiring_map.setdefault(rec.employee_id, {}).setdefault(rec.end_date, []).append(item_info)

    # 2.5. Экипажи и назначения, созданные напрямую в /flight/
    pilot_id_set = set(pilot_ids)
    for cm in cm_in_range:
        if cm.member_id not in pilot_id_set:
            continue
        crew = cm.crew
        is_psr = crew.flight_type == "psr"
        code = (crew.psr_point.short_code if (is_psr and crew.psr_point) else ("ПСР" if is_psr else "1"))
        col = (crew.psr_point.color if (is_psr and crew.psr_point and crew.psr_point.color) else (crew.mpd.color if crew.mpd and crew.mpd.color else "#3b82f6"))
        ac_note = f"ВС: {crew.aircraft.registration_number}" if crew.aircraft else ""
        _put_layer(
            cm.member_id,
            crew.date,
            "flight",
            {
                "code": code,
                "color": col,
                "comment": ac_note or crew.comment or "",
                "mpd_id": crew.mpd_id,
                "psr_id": crew.psr_point_id,
                "flight_minutes": 0,
                "flight_hhmm": "",
                "source": "flight_crew",
            },
        )
    for pa in pa_in_range:
        if pa.pilot_id not in pilot_id_set or "flight" in layers_map.get(pa.pilot_id, {}).get(pa.date, {}):
            continue
        is_psr = bool(pa.crew and pa.crew.flight_type == "psr")
        psr_pt = pa.crew.psr_point if pa.crew else None
        code = (psr_pt.short_code if (is_psr and psr_pt) else ("ПСР" if is_psr else "1"))
        col = (psr_pt.color if (is_psr and psr_pt and psr_pt.color) else (pa.mpd.color if pa.mpd and pa.mpd.color else "#3b82f6"))
        _put_layer(
            pa.pilot_id,
            pa.date,
            "flight",
            {
                "code": code,
                "color": col,
                "comment": "",
                "mpd_id": pa.mpd_id,
                "psr_id": psr_pt.pk if psr_pt else None,
                "flight_minutes": 0,
                "flight_hhmm": "",
                "source": "flight_crew",
            },
        )

    # 3. Оперативные ячейки матрицы (наивысший приоритет)
    periodic_check_types = list(PeriodicCheckType.objects.all().order_by("name"))
    periodic_check_codes = {ct.code.strip().upper() for ct in periodic_check_types if ct.code}
    day_cells = (
        PilotDayCell.objects.select_related("mpd", "psr_point")
        .filter(pilot_id__in=pilot_ids, date__gte=start_date, date__lte=end_date)
    )
    for dc in day_cells:
        col = dc.color
        if not col:
            if dc.psr_point and dc.psr_point.color:
                col = dc.psr_point.color
            elif dc.mpd and dc.mpd.color:
                col = dc.mpd.color
        is_planned_check = (
            not dc.mpd_id
            and not dc.psr_point_id
            and (dc.code or "").strip().upper() in periodic_check_codes
        )
        _put_layer(
            dc.pilot_id,
            dc.date,
            "checks" if is_planned_check else "flight",
            {
                "code": dc.code,
                "color": col or ("#FEF08A" if is_planned_check else ""),
                "comment": dc.comment or "",
                "mpd_id": dc.mpd_id,
                "psr_id": dc.psr_point_id,
                "flight_minutes": dc.flight_minutes or 0,
                "flight_hhmm": format_minutes_to_hhmm(dc.flight_minutes) if dc.flight_minutes else "",
                "source": "matrix",
            },
        )

    flight_mins_by_pilot = {
        item["pilot_id"]: (item["total_mins"] or 0)
        for item in PilotDayCell.objects.filter(pilot_id__in=pilot_ids)
        .values("pilot_id")
        .annotate(total_mins=Sum("flight_minutes"))
    }

    layer_counts = {"flight": 0, "checks": 0, "hr": 0}
    matrix_rows: List[Dict[str, Any]] = []
    for row in rows:
        p = row.pilot
        role_code = row.role or infer_pilot_role(p)
        role_short = ROLE_SHORT_LABELS.get(role_code, role_code)
        age = ""
        prof = getattr(p, "user_profile", None)
        dob = getattr(p, "birthday", None) or (getattr(prof, "date_of_birth", None) if prof else None)
        if dob:
            age = str(today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day)))
        start_mins = parse_hhmm_to_minutes(row.flight_hours)
        added_mins = flight_mins_by_pilot.get(p.pk, 0)
        total_hours_str = format_minutes_to_hhmm(start_mins + added_mins) if (start_mins or added_mins) else ""
        p_cells = cells_map.get(p.pk, {})
        p_layers = layers_map.get(p.pk, {})
        p_expiring = expiring_map.get(p.pk, {})
        day_items = []
        for d in dates_list:
            d_layers = p_layers.get(d, {})
            for lk in ("flight", "checks", "hr"):
                if lk in d_layers:
                    layer_counts[lk] += 1
            base_cell = p_cells.get(d) or {
                "code": "",
                "color": "",
                "comment": "",
                "mpd_id": None,
                "psr_id": None,
                "flight_minutes": 0,
                "flight_hhmm": "",
                "source": "",
            }
            exp_list = p_expiring.get(d) or []
            exp_status = ""
            exp_title = ""
            exp_code = ""
            exp_items_json = ""
            if exp_list:
                layer_counts["checks"] += 1
                if any(x["status"] == "expired" for x in exp_list):
                    exp_status = "expired"
                elif any(x["status"] == "warning" for x in exp_list):
                    exp_status = "warning"
                else:
                    exp_status = "ok"
                exp_code = exp_list[0]["code"] if len(exp_list) == 1 else f"{exp_list[0]['code']}+{len(exp_list) - 1}"
                exp_items_json = json.dumps(
                    [
                        {
                            "code": x["code"],
                            "name": x["name"],
                            "end_date_str": x["end_date_str"],
                            "status": x["status"],
                            "left_text": x["left_text"],
                        }
                        for x in exp_list
                    ],
                    ensure_ascii=False,
                )
                exp_parts = []
                for x in exp_list:
                    if x["days_left"] < 0:
                        exp_parts.append(
                            f"Истёк срок: {x['code']} ({x['name']}, действовал до {x['end_date_str']}, {x['left_text']})"
                        )
                    elif x["days_left"] == 0:
                        exp_parts.append(
                            f"Истекает сегодня: {x['code']} ({x['name']}, до {x['end_date_str']})"
                        )
                    else:
                        exp_parts.append(
                            f"Истекает срок: {x['code']} ({x['name']}, до {x['end_date_str']}, {x['left_text']})"
                        )
                exp_title = "; ".join(exp_parts)
            compact_layers = {
                lk: {
                    "code": lv.get("code", ""),
                    "color": lv.get("color", ""),
                    "comment": lv.get("comment", ""),
                    "mpd_id": lv.get("mpd_id") or "",
                    "psr_id": lv.get("psr_id") or "",
                    "flight_hhmm": lv.get("flight_hhmm", ""),
                    "source": lv.get("source", ""),
                }
                for lk, lv in d_layers.items()
            }
            day_items.append(
                {
                    "date_iso": d.isoformat(),
                    "is_weekend": d.weekday() >= 5,
                    "is_today": d == today,
                    "expiring_status": exp_status,
                    "expiring_title": exp_title,
                    "expiring_code": exp_code,
                    "expiring_json": exp_items_json,
                    "layers_json": json.dumps(compact_layers, ensure_ascii=False) if compact_layers else "",
                    "has_multi_layers": len(compact_layers) > 1,
                    **base_cell,
                }
            )

        p_checks = sorted(checks_summary_by_pilot.get(p.pk, []), key=lambda x: x["end_date"])
        exp_cnt = sum(1 for x in p_checks if x["status"] == "expired")
        warn_cnt = sum(1 for x in p_checks if x["status"] == "warning")
        if exp_cnt:
            checks_badge_status = "expired"
            checks_badge_count = exp_cnt
        elif warn_cnt:
            checks_badge_status = "warning"
            checks_badge_count = warn_cnt
        elif p_checks:
            checks_badge_status = "ok"
            checks_badge_count = len(p_checks)
        else:
            checks_badge_status = ""
            checks_badge_count = 0

        checks_tooltip = "\n".join(
            f"{c['code']} ({c['name']}): до {c['end_date_str']} ({c['left_text']})"
            for c in p_checks
        )
        checks_popover_rows = []
        for c in p_checks:
            cls = (
                "is-expired"
                if c["status"] == "expired"
                else ("is-warning" if c["status"] == "warning" else "is-ok")
            )
            checks_popover_rows.append(
                f"<div class='checks-pop-item'>"
                f"<div class='checks-pop-top'>"
                f"<span class='checks-pop-title'><span class='checks-pop-code {cls}'>{escape(c['code'])}</span>{escape(c['name'])}</span>"
                f"<span class='checks-pop-date'>до {escape(c['end_date_str'])}</span>"
                f"</div>"
                f"<div class='checks-pop-sub {cls}'>{escape(c['left_text'])}</div>"
                f"</div>"
            )
        checks_popover_html = f"<div class='checks-pop-list'>{''.join(checks_popover_rows)}</div>"

        mi_raw = (getattr(p, "surname", "") or getattr(p, "middle_name", "") or "").strip()
        fio_full = " ".join(part for part in (p.last_name, p.first_name, mi_raw) if part) or getattr(p, "title", "") or p.username
        fi = f"{p.first_name[0]}." if p.first_name else ""
        mi = f"{mi_raw[0]}." if mi_raw else ""
        fio_short = " ".join(part for part in (p.last_name, fi, mi) if part) or fio_full

        matrix_rows.append(
            {
                "row": row,
                "pilot": p,
                "fio_full": fio_full,
                "fio_short": fio_short,
                "role_code": role_code,
                "role_short": role_short,
                "age": age,
                "mpd_short": (row.mpd.short_name or row.mpd.name) if row.mpd else "—",
                "mpd_color": (row.mpd.color or "#3b82f6") if row.mpd else "",
                "total_hours_str": total_hours_str,
                "start_hours_str": row.flight_hours or "0:00",
                "added_hours_str": format_minutes_to_hhmm(added_mins),
                "checks_summary": p_checks,
                "checks_badge_status": checks_badge_status,
                "checks_badge_count": checks_badge_count,
                "checks_tooltip": checks_tooltip,
                "checks_popover_html": checks_popover_html,
                "days": day_items,
            }
        )

    # Сортировка: МПД -> № экипажа -> главенство должности (ПИ -> КВС -> ВП -> БМ-И -> БМ) -> ФИО
    matrix_rows.sort(
        key=lambda it: (
            (it["row"].mpd.name.lower() if it["row"].mpd else "яяя"),
            _crew_num_sort_key(it["row"].crew_number),
            ROLE_SORT_PRIORITY.get(it["role_code"], 99),
            it["row"].sort_order,
            it["fio_full"].lower(),
        )
    )

    radar_items: List[Dict[str, Any]] = []
    for mr in matrix_rows:
        for chk in mr["checks_summary"]:
            if chk["status"] in ("expired", "warning"):
                radar_items.append(
                    {
                        "pilot_id": mr["pilot"].pk,
                        "fio_short": mr["fio_short"],
                        "code": chk["code"],
                        "name": chk["name"],
                        "end_date": chk["end_date"],
                        "end_date_iso": chk["end_date"].isoformat(),
                        "end_date_str": chk["end_date_str"],
                        "days_left": chk["days_left"],
                        "status": chk["status"],
                        "left_text": chk["left_text"],
                    }
                )
    radar_items.sort(key=lambda x: (x["end_date"], x["fio_short"].lower()))
    radar_expired_count = sum(1 for x in radar_items if x["status"] == "expired")
    radar_warning_count = sum(1 for x in radar_items if x["status"] == "warning")

    mpds = list(PlaceProductionActivity.objects.filter(in_planning=True).order_by("name"))
    psr_points = list(
        PsrPoint.objects.select_related("mpd")
        .prefetch_related("child_mpds")
        .filter(is_active=True)
        .order_by("mpd__name", "name")
    )
    status_types = list(EmployeeStatusType.objects.filter(is_active=True).order_by("order", "name"))
    presets_data = _serialize_presets()

    # Только члены лётных экипажей (как на /flight/)
    q_crew = Q()
    for kw in ALLOWED_JOBS:
        q_crew |= Q(user_work_profile__job__name__icontains=kw)
    all_pilots = list(
        DataBaseUser.objects.select_related("user_work_profile__job")
        .filter(is_active=True, user_work_profile__isnull=False)
        .filter(q_crew)
        .order_by("last_name", "first_name")
        .distinct()
    )
    pilots_catalog = [
        {
            "id": u.pk,
            "name": " ".join(
                part
                for part in (
                    u.last_name,
                    u.first_name,
                    (getattr(u, "surname", "") or getattr(u, "middle_name", "") or "").strip(),
                )
                if part
            ) or getattr(u, "title", "") or u.username,
            "role": infer_pilot_role(u),
            "job": getattr(getattr(getattr(u, "user_work_profile", None), "job", None), "name", "") or "",
        }
        for u in all_pilots
    ]
    pilots_catalog.sort(key=lambda item: (ROLE_SORT_PRIORITY.get(item["role"], 99), item["name"].lower()))

    return render(
        request,
        "flight_planning/matrix_planning.html",
        {
            "title": "Матрица планирования экипажей",
            "start_date": start_date,
            "end_date": end_date,
            "months_count": months_count,
            "dates_list": dates_list,
            "month_spans": month_spans,
            "today": today,
            "matrix_rows": matrix_rows,
            "layer_counts": layer_counts,
            "radar_items": radar_items,
            "radar_expired_count": radar_expired_count,
            "radar_warning_count": radar_warning_count,
            "mpds": mpds,
            "psr_points": psr_points,
            "status_types": status_types,
            "periodic_check_types": periodic_check_types,
            "crew_roles": CREW_ROLES,
            "role_short_labels_json": json.dumps(ROLE_SHORT_LABELS, ensure_ascii=False),
            "presets_json": json.dumps(presets_data, ensure_ascii=False),
            "pilots_catalog_json": json.dumps(pilots_catalog, ensure_ascii=False),
            "pilots_catalog": pilots_catalog,
            "psr_json": json.dumps(
                [
                    {
                        "id": p.pk,
                        "mpd_id": p.mpd_id,
                        "mpd_name": p.mpd.short_name or p.mpd.name,
                        "child_mpd_ids": [c.pk for c in p.child_mpds.all()],
                        "child_mpd_names": [c.short_name or c.name for c in p.child_mpds.all()],
                        "name": p.name,
                        "short_code": p.short_code,
                        "color": p.color,
                    }
                    for p in psr_points
                ],
                ensure_ascii=False,
            ),
        },
    )


@login_required
@flight_crew_planner_required
def matrix_settings_view(request: HttpRequest) -> HttpResponse:
    """Страница настроек матрицы: цвета МПД, справочник ПСР и конструктор пресетов."""
    ensure_default_matrix_data()
    mpds = list(PlaceProductionActivity.objects.filter(in_planning=True).order_by("name"))
    psr_points = list(PsrPoint.objects.select_related("mpd").prefetch_related("child_mpds").order_by("mpd__name", "name"))
    presets_data = _serialize_presets()

    return render(
        request,
        "flight_planning/matrix_settings.html",
        {
            "title": "Настройки матрицы: МПД, ПСР и пресеты",
            "mpds": mpds,
            "psr_points": psr_points,
            "presets_json": json.dumps(presets_data, ensure_ascii=False),
            "step_types": SchedulePresetStep.STEP_TYPES,
            "duration_modes": SchedulePresetStep.DURATION_MODES,
        },
    )


@login_required
@flight_crew_planner_required
@require_POST
def api_matrix_cell_save(request: HttpRequest) -> JsonResponse:
    """Сохраняет одну ячейку, диапазон дат или состояние (КПК/отпуск и др.) и синхронизирует с /flight/."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
        pilot = get_object_or_404(DataBaseUser, pk=int(payload["pilot_id"]))
        raw_dates = payload.get("dates") or []
        if payload.get("date_from") and payload.get("date_to"):
            d_from = datetime.date.fromisoformat(str(payload["date_from"]))
            d_to = datetime.date.fromisoformat(str(payload["date_to"]))
            if d_to < d_from:
                d_from, d_to = d_to, d_from
            dates = []
            cur = d_from
            while cur <= d_to:
                dates.append(cur)
                cur += datetime.timedelta(days=1)
        else:
            dates = [datetime.date.fromisoformat(str(d)) for d in raw_dates]
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "Некорректные параметры запроса."}, status=400)

    mpd = None
    if payload.get("mpd_id"):
        mpd = PlaceProductionActivity.objects.filter(pk=int(payload["mpd_id"])).first()
    psr_point = None
    if payload.get("psr_id"):
        psr_point = PsrPoint.objects.filter(pk=int(payload["psr_id"])).first()
        if psr_point and mpd is None:
            mpd = psr_point.mpd

    code_val = str(payload.get("code") or "").strip()
    if code_val.upper() == "ПСР" and psr_point is None:
        return JsonResponse({"ok": False, "error": "Для ПСР обязательно выберите объект ПСР."}, status=400)

    row = MatrixPilotRow.objects.filter(pilot=pilot).first()
    role = (payload.get("role") or (row.role if row else "") or infer_pilot_role(pilot))

    flight_mins = None
    if "flight_time" in payload and payload.get("flight_time") is not None:
        flight_mins = parse_hhmm_to_minutes(payload.get("flight_time"))

    status_type_id = int(payload["status_type_id"]) if payload.get("status_type_id") else None

    updated = apply_matrix_cells(
        pilot=pilot,
        dates=dates,
        code=str(payload.get("code") or ""),
        mpd=mpd,
        psr_point=psr_point,
        role=role,
        comment=payload.get("comment"),
        color=str(payload.get("color") or ""),
        updated_by=request.user,
        flight_minutes=flight_mins,
        status_type_id=status_type_id,
    )
    return JsonResponse({"ok": True, "updated": updated})


@login_required
@flight_crew_planner_required
@require_POST
def api_matrix_preset_apply(request: HttpRequest) -> JsonResponse:
    """Применяет пресет сразу на список сотрудников с индивидуальными датами старта."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
        preset = get_object_or_404(SchedulePreset, pk=int(payload["preset_id"]))
        mpd = get_object_or_404(PlaceProductionActivity, pk=int(payload["mpd_id"]))
        psr_point = None
        if payload.get("psr_id"):
            psr_point = get_object_or_404(PsrPoint, pk=int(payload["psr_id"]))
        raw_items = payload.get("items") or []
        if not raw_items:
            return JsonResponse({"ok": False, "error": "Добавьте хотя бы одного сотрудника."}, status=400)
        items = []
        for it in raw_items:
            pilot = get_object_or_404(DataBaseUser, pk=int(it["pilot_id"]))
            start_d = datetime.date.fromisoformat(str(it["start_date"]))
            cycles = max(1, min(24, int(it.get("cycles") or 1)))
            role = str(it.get("role") or infer_pilot_role(pilot))
            items.append({"pilot": pilot, "start_date": start_d, "cycles": cycles, "role": role})
    except (ValueError, KeyError, TypeError) as exc:
        return JsonResponse({"ok": False, "error": f"Некорректные данные: {exc}"}, status=400)

    res = apply_preset_batch(
        preset=preset,
        mpd=mpd,
        psr_point=psr_point,
        items=items,
        skip_existing_statuses=bool(payload.get("skip_existing", True)),
        created_by=request.user,
    )
    return JsonResponse({"ok": True, **res})


@login_required
@flight_crew_planner_required
@require_POST
def api_matrix_row_save(request: HttpRequest) -> JsonResponse:
    """Добавляет или обновляет строку сотрудника в матрице планирования."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
        pilot = get_object_or_404(DataBaseUser, pk=int(payload["pilot_id"]))
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "Укажите сотрудника."}, status=400)

    mpd = None
    if payload.get("mpd_id"):
        mpd = PlaceProductionActivity.objects.filter(pk=int(payload["mpd_id"])).first()

    row, _ = MatrixPilotRow.objects.update_or_create(
        pilot=pilot,
        defaults={
            "mpd": mpd,
            "crew_number": str(payload.get("crew_number") or "")[:20],
            "role": str(payload.get("role") or infer_pilot_role(pilot)),
            "home_city": str(payload.get("home_city") or "")[:100],
            "flight_hours": str(payload.get("flight_hours") or "")[:20],
            "vacation_days": int(payload.get("vacation_days") or 0),
            "is_active": True,
        },
    )
    return JsonResponse({"ok": True, "id": row.pk})


@login_required
@flight_crew_planner_required
@require_POST
def api_matrix_row_delete(request: HttpRequest) -> JsonResponse:
    """Скрывает строку сотрудника из матрицы (без удаления истории)."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
        row = get_object_or_404(MatrixPilotRow, pk=int(payload["row_id"]))
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "Некорректный ID строки."}, status=400)
    row.is_active = False
    row.save(update_fields=["is_active"])
    return JsonResponse({"ok": True})


@login_required
@flight_crew_planner_required
@require_POST
def api_matrix_mpd_colors_save(request: HttpRequest) -> JsonResponse:
    """Сохраняет цвета МПД (PlaceProductionActivity.color)."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
        colors = payload.get("colors") or []
    except (ValueError, TypeError):
        return JsonResponse({"ok": False, "error": "Некорректный JSON."}, status=400)

    for item in colors:
        mpd_id = int(item.get("id"))
        col = str(item.get("color") or "#3b82f6")[:7]
        PlaceProductionActivity.objects.filter(pk=mpd_id).update(color=col)
    return JsonResponse({"ok": True})


@login_required
@flight_crew_planner_required
@require_POST
def api_matrix_psr_save(request: HttpRequest) -> JsonResponse:
    """Создаёт или обновляет запись в справочнике ПСР."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
        mpd = get_object_or_404(PlaceProductionActivity, pk=int(payload["mpd_id"]))
        name = str(payload.get("name") or "").strip()
        if not name:
            return JsonResponse({"ok": False, "error": "Укажите наименование ПСР."}, status=400)
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "Некорректные данные ПСР."}, status=400)

    psr_id = payload.get("id")
    defaults = {
        "mpd": mpd,
        "name": name[:150],
        "short_code": (str(payload.get("short_code") or "ПСР").strip() or "ПСР")[:20],
        "color": (str(payload.get("color") or "#00D1CC").strip() or "#00D1CC")[:7],
        "is_active": bool(payload.get("is_active", True)),
    }
    if psr_id:
        psr = get_object_or_404(PsrPoint, pk=int(psr_id))
        for k, v in defaults.items():
            setattr(psr, k, v)
        psr.save()
    else:
        psr = PsrPoint.objects.create(**defaults)

    raw_child_ids = payload.get("child_mpd_ids") or []
    child_ids = []
    for cid in raw_child_ids:
        try:
            val = int(cid)
            if val != mpd.pk:
                child_ids.append(val)
        except (ValueError, TypeError):
            continue
    psr.child_mpds.set(PlaceProductionActivity.objects.filter(pk__in=child_ids))
    return JsonResponse({"ok": True, "id": psr.pk})


@login_required
@flight_crew_planner_required
@require_POST
def api_matrix_psr_delete(request: HttpRequest) -> JsonResponse:
    try:
        payload = json.loads(request.body.decode("utf-8"))
        psr = get_object_or_404(PsrPoint, pk=int(payload["id"]))
        psr.delete()
        return JsonResponse({"ok": True})
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "Некорректный ID."}, status=400)


@login_required
@flight_crew_planner_required
@require_POST
def api_matrix_psr_toggle(request: HttpRequest) -> JsonResponse:
    """Переключает активность объекта ПСР (влияет только на выбор в списках)."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
        psr = get_object_or_404(PsrPoint, pk=int(payload["id"]))
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "Некорректный ID."}, status=400)
    psr.is_active = not psr.is_active
    psr.save(update_fields=["is_active", "updated_at"])
    return JsonResponse({"ok": True, "is_active": psr.is_active})


@login_required
@flight_crew_planner_required
@require_POST
def api_matrix_preset_save(request: HttpRequest) -> JsonResponse:
    """Создаёт или обновляет пресет и его этапы."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
        name = str(payload.get("name") or "").strip()
        steps = payload.get("steps") or []
        if not name or not steps:
            return JsonResponse({"ok": False, "error": "Укажите название пресета и хотя бы 1 этап."}, status=400)
    except (ValueError, TypeError):
        return JsonResponse({"ok": False, "error": "Некорректный JSON."}, status=400)

    valid_types = {t[0] for t in SchedulePresetStep.STEP_TYPES}
    valid_modes = {m[0] for m in SchedulePresetStep.DURATION_MODES}

    with transaction.atomic():
        preset_id = payload.get("id")
        if preset_id:
            preset = get_object_or_404(SchedulePreset, pk=int(preset_id))
            preset.name = name[:150]
            preset.description = str(payload.get("description") or "")
            preset.save(update_fields=["name", "description", "updated_at"])
            preset.steps.all().delete()
        else:
            preset = SchedulePreset.objects.create(
                name=name[:150],
                description=str(payload.get("description") or ""),
                created_by=request.user,
            )
        for idx, st in enumerate(steps, start=1):
            st_type = str(st.get("step_type") or "flight")
            dur_mode = str(st.get("duration_mode") or "fixed")
            if st_type not in valid_types or dur_mode not in valid_modes:
                continue
            SchedulePresetStep.objects.create(
                preset=preset,
                order=idx,
                step_type=st_type,
                duration_mode=dur_mode,
                days_count=max(1, int(st.get("days_count") or 1)),
            )

    return JsonResponse({"ok": True, "id": preset.pk})


@login_required
@flight_crew_planner_required
@require_POST
def api_matrix_preset_delete(request: HttpRequest) -> JsonResponse:
    try:
        payload = json.loads(request.body.decode("utf-8"))
        preset = get_object_or_404(SchedulePreset, pk=int(payload["id"]))
        preset.delete()
        return JsonResponse({"ok": True})
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "Некорректный ID."}, status=400)


@login_required
@flight_crew_planner_required
@require_POST
def api_matrix_import_excel(request: HttpRequest) -> JsonResponse:
    """Импортирует данные планирования из загруженного Excel-файла по шаблону."""
    excel_file = request.FILES.get("file")
    if not excel_file:
        return JsonResponse({"ok": False, "error": "Выберите .xlsx файл для загрузки."}, status=400)
    try:
        res = import_matrix_from_excel(excel_file, created_by=request.user)
        return JsonResponse({"ok": True, **res})
    except Exception as exc:
        return JsonResponse({"ok": False, "error": f"Ошибка разбора файла: {exc}"}, status=400)
