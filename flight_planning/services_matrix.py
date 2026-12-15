# -*- coding: utf-8 -*-
"""Сервисный слой матрицы планирования экипажей: пресеты, ПСР, синхронизация с /flight/ и импорт Excel."""

import calendar
import datetime
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from django.db import transaction
from django.db.models import Q

from customers_app.models import DataBaseUser
from flight_planning.models import (
    CrewMember,
    EmployeeStatusRecord,
    EmployeeStatusType,
    FlightCrew,
    MatrixPilotRow,
    PeriodicCheckRecord,
    PilotAssignment,
    PilotDayCell,
    PsrPoint,
    SchedulePreset,
    SchedulePresetStep,
)
from hrdepartment_app.models import PlaceProductionActivity, ReportCard


DEFAULT_MPD_COLOR_RULES: List[Tuple[str, str]] = [
    ("лопатино", "#E3D5FF"),
    ("самара", "#E3D5FF"),
    ("пенз", "#FFC1C1"),
    ("переслег", "#A9D08E"),
    ("луки", "#A9D08E"),
    ("левцово", "#FFFFAF"),
    ("ярослав", "#FFFFAF"),
    ("невск", "#8EA9DB"),
    ("волгоград", "#CCFFFF"),
    ("мячково", "#FFC000"),
]

ROLE_SHORT_LABELS: Dict[str, str] = {
    "commander": "КВС",
    "copilot": "ВП",
    "pilot_instructor": "ПИ",
    "flight_engineer": "БМ",
    "flight_engineer_instructor": "БМ-И",
}

ROLE_FROM_TEXT: Dict[str, str] = {
    "квс": "commander",
    "вп": "copilot",
    "пи": "pilot_instructor",
    "бм": "flight_engineer",
    "бм-и": "flight_engineer_instructor",
    "бми": "flight_engineer_instructor",
}


def add_calendar_month(d: datetime.date) -> datetime.date:
    """Возвращает дату ровно через 1 календарный месяц."""
    year = d.year + (1 if d.month == 12 else 0)
    month = 1 if d.month == 12 else d.month + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return datetime.date(year, month, day)


def parse_hhmm_to_minutes(val: Any) -> int:
    """Преобразует строку 'ЧЧ:ММ' или число часов в целое количество минут."""
    s = str(val or "").strip().replace(",", ".")
    if not s:
        return 0
    if ":" in s:
        parts = s.split(":", 1)
        try:
            hrs = int(parts[0])
            mins = int(parts[1])
            return max(0, hrs * 60 + mins)
        except ValueError:
            return 0
    try:
        hours_f = float(s)
        return max(0, int(round(hours_f * 60)))
    except ValueError:
        return 0


def format_minutes_to_hhmm(total_minutes: int) -> str:
    """Форматирует минуты в строку 'ЧЧ:ММ'."""
    mins = max(0, int(total_minutes or 0))
    return f"{mins // 60}:{mins % 60:02d}"


def infer_pilot_role(pilot: DataBaseUser) -> str:
    """Определяет роль в экипаже по должности сотрудника в профиле."""
    wp = getattr(pilot, "user_work_profile", None)
    job_name = (getattr(getattr(wp, "job", None), "name", "") or "").lower()
    if "инструктор" in job_name:
        if "мех" in job_name:
            return "flight_engineer_instructor"
        return "pilot_instructor"
    if "командир" in job_name or "квс" in job_name:
        return "commander"
    if "второй пилот" in job_name:
        return "copilot"
    if "бортмех" in job_name or "бортовой мех" in job_name:
        return "flight_engineer"
    return "commander"


def ensure_default_matrix_data() -> None:
    """Инициализирует стартовые цвета МПД, справочник ПСР, статус РЕЗЕРВ и 2 пресета по умолчанию."""
    mpds = list(PlaceProductionActivity.objects.filter(in_planning=True).order_by("name"))
    for mpd in mpds:
        if not mpd.color or mpd.color.lower() == "#3b82f6":
            nm = f"{mpd.name} {mpd.short_name}".lower()
            for kw, hex_col in DEFAULT_MPD_COLOR_RULES:
                if kw in nm:
                    mpd.color = hex_col
                    mpd.save(update_fields=["color"])
                    break
        if not PsrPoint.objects.filter(mpd=mpd).exists():
            label = mpd.short_name or mpd.name
            nm_low = f"{mpd.name} {mpd.short_name}".lower()
            psr_color = "#FF97F0" if "оренбург" in nm_low else "#00D1CC"
            PsrPoint.objects.create(
                mpd=mpd,
                name=f"ПСР — {label}",
                short_code="ПСР",
                color=psr_color,
                is_active=True,
            )

    if not EmployeeStatusType.objects.filter(code="RESERVE").exists():
        EmployeeStatusType.objects.create(
            name="Резерв",
            code="RESERVE",
            color="#94A3B8",
            is_blocking=True,
            is_active=True,
            order=50,
        )

    if not SchedulePreset.objects.exists():
        p1 = SchedulePreset.objects.create(
            name="Стандартный цикл (1+22+1+12+1+29)",
            description="1 дн. дорога → 22 дн. полёты → 1 дн. дорога → 12 дн. ПСР → 1 дн. дорога → 29 дн. резерв",
            is_active=True,
        )
        p1_steps = [
            ("travel", "fixed", 1),
            ("flight", "fixed", 22),
            ("travel", "fixed", 1),
            ("psr", "fixed", 12),
            ("travel", "fixed", 1),
            ("reserve", "fixed", 29),
        ]
        for idx, (st, dm, dc) in enumerate(p1_steps, start=1):
            SchedulePresetStep.objects.create(
                preset=p1, order=idx, step_type=st, duration_mode=dm, days_count=dc
            )

        p2 = SchedulePreset.objects.create(
            name="Месячный цикл (1 мес.+1+29+1)",
            description="1 календарный месяц полёты → 1 дн. дорога → 29 дн. резерв → 1 дн. дорога",
            is_active=True,
        )
        p2_steps = [
            ("flight", "calendar_month", 30),
            ("travel", "fixed", 1),
            ("reserve", "fixed", 29),
            ("travel", "fixed", 1),
        ]
        for idx, (st, dm, dc) in enumerate(p2_steps, start=1):
            SchedulePresetStep.objects.create(
                preset=p2, order=idx, step_type=st, duration_mode=dm, days_count=dc
            )


def compute_preset_segments(
    preset: SchedulePreset,
    start_date: datetime.date,
    cycles: int = 1,
) -> Tuple[List[Dict[str, Any]], datetime.date, int]:
    """Рассчитывает календарные интервалы этапов пресета на N циклов от start_date."""
    steps = list(preset.steps.order_by("order", "id"))
    if not steps or cycles < 1:
        return [], start_date, 0

    segments: List[Dict[str, Any]] = []
    cur = start_date
    for cycle_idx in range(1, cycles + 1):
        for step in steps:
            if step.duration_mode == "calendar_month":
                seg_end = add_calendar_month(cur) - datetime.timedelta(days=1)
            else:
                days = max(1, int(step.days_count or 1))
                seg_end = cur + datetime.timedelta(days=days - 1)
            segments.append(
                {
                    "cycle": cycle_idx,
                    "step_type": step.step_type,
                    "start_date": cur,
                    "end_date": seg_end,
                    "days": (seg_end - cur).days + 1,
                }
            )
            cur = seg_end + datetime.timedelta(days=1)

    final_end = cur - datetime.timedelta(days=1)
    total_days = (final_end - start_date).days + 1
    return segments, final_end, total_days


def _get_reserve_status_type() -> EmployeeStatusType:
    st = EmployeeStatusType.objects.filter(code="RESERVE", is_active=True).first()
    if st is None:
        st = EmployeeStatusType.objects.filter(name__icontains="резерв").first()
    if st is None:
        st = EmployeeStatusType.objects.create(
            name="Резерв",
            code="RESERVE",
            color="#94A3B8",
            is_blocking=True,
            is_active=True,
            order=50,
        )
    return st


def _remove_flight_for_pilot_date(pilot: DataBaseUser, target_date: datetime.date) -> None:
    """Удаляет назначение пилота из экипажей /flight/ на конкретную дату."""
    PilotAssignment.objects.filter(pilot=pilot, date=target_date).delete()
    memberships = list(
        CrewMember.objects.filter(member=pilot, crew__date=target_date).select_related("crew")
    )
    for cm in memberships:
        crew = cm.crew
        cm.delete()
        if crew.aircraft is None and not crew.members.exists() and not crew.assignments.exists():
            crew.delete()


def _assign_flight_for_pilot_date(
    pilot: DataBaseUser,
    target_date: datetime.date,
    mpd: PlaceProductionActivity,
    role: str,
    is_psr: bool,
    psr_point: Optional[PsrPoint],
    created_by: Optional[DataBaseUser],
) -> None:
    """Создаёт или обновляет назначение пилота на /flight/ (обычный полёт или ПСР)."""
    f_type = "psr" if is_psr else "standard"
    existing_pa = PilotAssignment.objects.filter(pilot=pilot, date=target_date).select_related("crew").first()
    if (
        existing_pa
        and existing_pa.mpd_id == mpd.pk
        and existing_pa.crew
        and existing_pa.crew.flight_type == f_type
        and (not is_psr or existing_pa.crew.psr_point_id == (psr_point.pk if psr_point else None))
    ):
        if existing_pa.role_in_crew != role:
            existing_pa.role_in_crew = role
            existing_pa.save(update_fields=["role_in_crew"])
        CrewMember.objects.update_or_create(
            crew=existing_pa.crew,
            member=pilot,
            defaults={"role": role},
        )
        return

    _remove_flight_for_pilot_date(pilot, target_date)

    crew_qs = FlightCrew.objects.filter(
        mpd=mpd,
        date=target_date,
        flight_type=f_type,
    )
    if is_psr and psr_point is not None:
        crew_qs = crew_qs.filter(psr_point=psr_point)
    crew = crew_qs.order_by("id").first()
    if crew is None:
        crew = FlightCrew.objects.create(
            mpd=mpd,
            date=target_date,
            flight_type=f_type,
            psr_point=psr_point if is_psr else None,
            name=(psr_point.name if (is_psr and psr_point) else ""),
            created_by=created_by,
        )

    CrewMember.objects.update_or_create(
        crew=crew,
        member=pilot,
        defaults={"role": role},
    )
    PilotAssignment.objects.update_or_create(
        pilot=pilot,
        date=target_date,
        defaults={
            "mpd": mpd,
            "crew": crew,
            "role_in_crew": role,
            "created_by": created_by,
        },
    )


def _step_to_code_and_color(
    step_type: str,
    mpd: Optional[PlaceProductionActivity],
    psr_point: Optional[PsrPoint],
) -> Tuple[str, str]:
    if step_type == "flight":
        return "1", (mpd.color if mpd and mpd.color else "#3b82f6")
    if step_type == "psr":
        code = (psr_point.short_code if psr_point and psr_point.short_code else "ПСР")
        col = (psr_point.color if psr_point and psr_point.color else "#00D1CC")
        return code, col
    if step_type == "travel":
        return "Х", "#FDE68A"
    if step_type == "reserve":
        return "РЕЗ", "#CBD5E1"
    if step_type == "day_off":
        return "в", "#E2E8F0"
    return "", ""


def _clear_status_records_for_dates(pilot: DataBaseUser, dates: List[datetime.date]) -> None:
    """Удаляет или разрезает записи EmployeeStatusRecord, пересекающиеся с указанными датами."""
    cleared_set = set(dates)
    if not cleared_set:
        return
    min_d = min(cleared_set)
    max_d = max(cleared_set)
    overlapping = list(
        EmployeeStatusRecord.objects.filter(
            employee=pilot,
            start_date__lte=max_d,
            end_date__gte=min_d,
        )
    )
    for sr in overlapping:
        remaining: List[datetime.date] = []
        cur = sr.start_date
        while cur <= sr.end_date:
            if cur not in cleared_set:
                remaining.append(cur)
            cur += datetime.timedelta(days=1)

        if not remaining:
            sr.delete()
            continue

        # Разбиваем оставшиеся даты на смежные интервалы
        ranges: List[Tuple[datetime.date, datetime.date]] = []
        r_start = remaining[0]
        r_prev = remaining[0]
        for d in remaining[1:]:
            if (d - r_prev).days == 1:
                r_prev = d
            else:
                ranges.append((r_start, r_prev))
                r_start = d
                r_prev = d
        ranges.append((r_start, r_prev))

        sr.start_date, sr.end_date = ranges[0]
        sr.save(update_fields=["start_date", "end_date", "updated_at"])
        for extra_start, extra_end in ranges[1:]:
            EmployeeStatusRecord.objects.create(
                employee=pilot,
                status_type=sr.status_type,
                start_date=extra_start,
                end_date=extra_end,
                document_number=sr.document_number,
                notes=sr.notes,
                created_by=sr.created_by,
            )


@transaction.atomic
def apply_matrix_cells(
    pilot: DataBaseUser,
    dates: List[datetime.date],
    code: str,
    mpd: Optional[PlaceProductionActivity],
    psr_point: Optional[PsrPoint],
    role: str,
    comment: Optional[str],
    color: str,
    updated_by: Optional[DataBaseUser],
    flight_minutes: Optional[int] = None,
    status_type_id: Optional[int] = None,
) -> int:
    """Сохраняет ячейки матрицы (или состояние/КПК на интервал) и синхронизирует их с /flight/."""
    sorted_dates = sorted(set(dates))
    if not sorted_dates:
        return 0

    if status_type_id:
        st_obj = EmployeeStatusType.objects.filter(pk=int(status_type_id)).first()
        if st_obj is not None:
            _clear_status_records_for_dates(pilot, sorted_dates)
            # Группируем смежные даты в интервалы EmployeeStatusRecord
            range_start = sorted_dates[0]
            range_prev = sorted_dates[0]
            for cur in sorted_dates[1:]:
                if (cur - range_prev).days == 1:
                    range_prev = cur
                else:
                    EmployeeStatusRecord.objects.create(
                        employee=pilot,
                        status_type=st_obj,
                        start_date=range_start,
                        end_date=range_prev,
                        notes=(comment or "").strip() or "Из матрицы планирования",
                        created_by=updated_by,
                    )
                    range_start = cur
                    range_prev = cur
            EmployeeStatusRecord.objects.create(
                employee=pilot,
                status_type=st_obj,
                start_date=range_start,
                end_date=range_prev,
                notes=(comment or "").strip() or "Из матрицы планирования",
                created_by=updated_by,
            )
            PilotDayCell.objects.filter(pilot=pilot, date__in=sorted_dates).delete()
            if st_obj.is_blocking:
                for d in sorted_dates:
                    _remove_flight_for_pilot_date(pilot, d)
            return len(sorted_dates)

    clean_code = (code or "").strip()
    upper_code = clean_code.upper()
    is_psr = upper_code == "ПСР" or psr_point is not None
    is_flight = upper_code in ("1", "ПЛ", "ПЕРЕГ.ВС", "ОБЛЕТ")
    is_reserve = upper_code in ("РЕЗ", "РЕЗЕРВ", "РЗ")
    reserve_type = _get_reserve_status_type() if is_reserve else None

    updated = 0
    _clear_status_records_for_dates(pilot, sorted_dates)
    for d in sorted_dates:
        if not clean_code and (comment is None or comment.strip() == "") and not flight_minutes:
            PilotDayCell.objects.filter(pilot=pilot, date=d).delete()
            _remove_flight_for_pilot_date(pilot, d)
            updated += 1
            continue

        resolved_color = (color or "").strip()
        if not resolved_color:
            if is_psr and psr_point and psr_point.color:
                resolved_color = psr_point.color
            elif is_flight and mpd and mpd.color:
                resolved_color = mpd.color
            elif upper_code == "Х":
                resolved_color = "#FDE68A"
            elif is_reserve:
                resolved_color = "#CBD5E1"
            elif upper_code == "В":
                resolved_color = "#E2E8F0"

        defaults: Dict[str, Any] = {
            "code": clean_code,
            "mpd": mpd if (is_flight or is_psr) else None,
            "psr_point": psr_point if is_psr else None,
            "color": resolved_color,
            "updated_by": updated_by,
        }
        if comment is not None:
            defaults["comment"] = comment.strip()
        if flight_minutes is not None:
            defaults["flight_minutes"] = max(0, int(flight_minutes)) if (is_flight or is_psr) else 0

        PilotDayCell.objects.update_or_create(pilot=pilot, date=d, defaults=defaults)

        if (is_flight or is_psr) and mpd is not None:
            _assign_flight_for_pilot_date(
                pilot=pilot,
                target_date=d,
                mpd=mpd,
                role=role or infer_pilot_role(pilot),
                is_psr=is_psr,
                psr_point=psr_point,
                created_by=updated_by,
            )
        else:
            _remove_flight_for_pilot_date(pilot, d)

        updated += 1

    if is_reserve and reserve_type is not None and dates:
        # Группируем смежные даты в один EmployeeStatusRecord
        sorted_d = sorted(set(dates))
        range_start = sorted_d[0]
        range_prev = sorted_d[0]
        for cur in sorted_d[1:]:
            if (cur - range_prev).days == 1:
                range_prev = cur
            else:
                EmployeeStatusRecord.objects.create(
                    employee=pilot,
                    status_type=reserve_type,
                    start_date=range_start,
                    end_date=range_prev,
                    notes="Создано из матрицы планирования",
                    created_by=updated_by,
                )
                range_start = cur
                range_prev = cur
        EmployeeStatusRecord.objects.create(
            employee=pilot,
            status_type=reserve_type,
            start_date=range_start,
            end_date=range_prev,
            notes="Создано из матрицы планирования",
            created_by=updated_by,
        )

    return updated


@transaction.atomic
def apply_preset_batch(
    preset: SchedulePreset,
    mpd: PlaceProductionActivity,
    psr_point: Optional[PsrPoint],
    items: List[Dict[str, Any]],
    skip_existing_statuses: bool = True,
    created_by: Optional[DataBaseUser] = None,
) -> Dict[str, Any]:
    """Раскатывает пресет сразу на список сотрудников с индивидуальными датами старта и циклами."""
    reserve_type = _get_reserve_status_type()
    total_cells = 0
    skipped_conflicts = 0
    processed_pilots = 0

    for item in items:
        pilot: DataBaseUser = item["pilot"]
        start_date: datetime.date = item["start_date"]
        cycles: int = max(1, int(item.get("cycles") or 1))
        role: str = item.get("role") or infer_pilot_role(pilot)

        MatrixPilotRow.objects.get_or_create(
            pilot=pilot,
            defaults={"mpd": mpd, "role": role, "is_active": True},
        )

        segments, final_end, _ = compute_preset_segments(preset, start_date, cycles)
        if not segments:
            continue

        blocked_dates = set()
        if skip_existing_statuses:
            status_qs = EmployeeStatusRecord.objects.filter(
                employee=pilot,
                start_date__lte=final_end,
                end_date__gte=start_date,
            ).exclude(status_type=reserve_type)
            for sr in status_qs:
                cur = max(sr.start_date, start_date)
                end_b = min(sr.end_date, final_end)
                while cur <= end_b:
                    blocked_dates.add(cur)
                    cur += datetime.timedelta(days=1)

            check_qs = PeriodicCheckRecord.objects.filter(
                employee=pilot,
                start_date__gte=start_date,
                start_date__lte=final_end,
            )
            for cr in check_qs:
                blocked_dates.add(cr.start_date)

            rc_blocked_qs = ReportCard.objects.filter(
                employee=pilot,
                report_card_day__gte=start_date,
                report_card_day__lte=final_end,
                record_type__in=("2", "3", "4", "5", "6", "8", "9", "10", "11", "12", "16", "17", "18", "19"),
            )
            for rc in rc_blocked_qs:
                blocked_dates.add(rc.report_card_day)

        for seg in segments:
            st = seg["step_type"]
            code, color = _step_to_code_and_color(st, mpd, psr_point)
            cur = seg["start_date"]
            seg_end = seg["end_date"]

            if st == "reserve":
                # Сохраняем диапазон резерва единой записью EmployeeStatusRecord (если не заблокировано)
                res_dates: List[datetime.date] = []
                while cur <= seg_end:
                    if cur in blocked_dates:
                        skipped_conflicts += 1
                    else:
                        res_dates.append(cur)
                        PilotDayCell.objects.update_or_create(
                            pilot=pilot,
                            date=cur,
                            defaults={
                                "code": code,
                                "mpd": None,
                                "psr_point": None,
                                "color": color,
                                "updated_by": created_by,
                            },
                        )
                        _remove_flight_for_pilot_date(pilot, cur)
                        total_cells += 1
                    cur += datetime.timedelta(days=1)
                if res_dates:
                    EmployeeStatusRecord.objects.create(
                        employee=pilot,
                        status_type=reserve_type,
                        start_date=res_dates[0],
                        end_date=res_dates[-1],
                        notes=f"Пресет: {preset.name}",
                        created_by=created_by,
                    )
                continue

            while cur <= seg_end:
                if cur in blocked_dates:
                    skipped_conflicts += 1
                    cur += datetime.timedelta(days=1)
                    continue

                is_psr = st == "psr"
                is_flight = st == "flight"
                PilotDayCell.objects.update_or_create(
                    pilot=pilot,
                    date=cur,
                    defaults={
                        "code": code,
                        "mpd": mpd if (is_flight or is_psr) else None,
                        "psr_point": psr_point if is_psr else None,
                        "color": color,
                        "updated_by": created_by,
                    },
                )
                if is_flight or is_psr:
                    _assign_flight_for_pilot_date(
                        pilot=pilot,
                        target_date=cur,
                        mpd=mpd,
                        role=role,
                        is_psr=is_psr,
                        psr_point=psr_point,
                        created_by=created_by,
                    )
                else:
                    _remove_flight_for_pilot_date(pilot, cur)
                total_cells += 1
                cur += datetime.timedelta(days=1)

        processed_pilots += 1

    return {
        "pilots": processed_pilots,
        "cells": total_cells,
        "skipped_conflicts": skipped_conflicts,
    }


_THEME_HEX_FALLBACK: Dict[Tuple[int, float], str] = {
    (4, 0.6): "#8EA9DB",
    (9, 0.6): "#A9D08E",
    (0, -0.15): "#D9D9D9",
    (0, -0.05): "#F2F2F2",
    (0, 0.0): "#FFFFFF",
    (1, 0.5): "#808080",
}


def _fill_signature(cell: Any) -> Optional[Tuple[Any, ...]]:
    try:
        if cell.fill and cell.fill.fill_type == "solid" and cell.fill.fgColor:
            fg = cell.fill.fgColor
            if fg.type == "rgb" and fg.rgb and len(fg.rgb) >= 6:
                rgb = fg.rgb[-6:].upper()
                if rgb != "000000" or fg.rgb.upper() == "FF000000":
                    return ("rgb", rgb)
            elif fg.type == "theme":
                return ("theme", int(fg.theme or 0), round(float(fg.tint or 0.0), 2))
    except Exception:
        pass
    return None


def _sig_to_hex(sig: Optional[Tuple[Any, ...]]) -> str:
    if not sig:
        return ""
    if sig[0] == "rgb":
        return f"#{sig[1]}"
    if sig[0] == "theme":
        return _THEME_HEX_FALLBACK.get((sig[1], sig[2]), "")
    return ""


def _extract_cell_hex(cell: Any) -> str:
    return _sig_to_hex(_fill_signature(cell))


_RU_MONTHS = {
    "январ": 1,
    "феврал": 2,
    "март": 3,
    "апрел": 4,
    "май": 5,
    "мая": 5,
    "июн": 6,
    "июл": 7,
    "август": 8,
    "сентябр": 9,
    "октябр": 10,
    "ноябр": 11,
    "декабр": 12,
}
_RU_WEEKDAYS = {
    "пн": 0,
    "вт": 1,
    "ср": 2,
    "чт": 3,
    "пт": 4,
    "сб": 5,
    "вс": 6,
}


def _parse_excel_date_headers(ws: Any) -> Dict[int, datetime.date]:
    """Извлекает соответствие {номер_колонки: date} из строки 5 (или 3-4-5 шаблона 'ПЛАН-копия.xlsx')."""
    col_dates: Dict[int, datetime.date] = {}
    for col in range(11, ws.max_column + 1):
        val = ws.cell(5, col).value
        if isinstance(val, datetime.datetime):
            col_dates[col] = val.date()
        elif isinstance(val, datetime.date):
            col_dates[col] = val
    if col_dates:
        return col_dates

    # Формат 'ПЛАН-копия.xlsx': строка 3 — месяц, строка 4 — день недели, строка 5 — число месяца
    import re
    current_month: Optional[int] = None
    current_year: Optional[int] = None
    prev_month: Optional[int] = None

    for col in range(11, ws.max_column + 1):
        m_raw = str(ws.cell(3, col).value or "").strip().lower()
        if m_raw:
            found_m = None
            for kw, m_num in _RU_MONTHS.items():
                if kw in m_raw:
                    found_m = m_num
                    break
            if found_m is not None:
                yr_match = re.search(r"(20\d{2})", m_raw)
                if yr_match:
                    current_year = int(yr_match.group(1))
                elif prev_month is not None and found_m < prev_month and current_year is not None:
                    current_year += 1
                current_month = found_m
                prev_month = found_m

        if current_month is None:
            continue

        day_raw = ws.cell(5, col).value
        try:
            day_num = int(str(day_raw).strip())
        except (TypeError, ValueError):
            continue
        if not (1 <= day_num <= 31):
            continue

        if current_year is None:
            # Определяем стартовый год по дню недели в строке 4 (например, 1 мая пт -> 2026)
            wd_raw = str(ws.cell(4, col).value or "").strip().lower()
            wd_target = _RU_WEEKDAYS.get(wd_raw[:2]) if wd_raw else None
            base_y = datetime.date.today().year
            if wd_target is not None:
                for cand_y in range(base_y - 1, base_y + 3):
                    try:
                        if datetime.date(cand_y, current_month, day_num).weekday() == wd_target:
                            current_year = cand_y
                            break
                    except ValueError:
                        continue
            if current_year is None:
                current_year = base_y

        try:
            col_dates[col] = datetime.date(current_year, current_month, day_num)
        except ValueError:
            continue

    return col_dates


@transaction.atomic
def import_matrix_from_excel(
    file_obj: Any,
    created_by: Optional[DataBaseUser] = None,
) -> Dict[str, Any]:
    """Импортирует матрицу планирования из Excel-файла по шаблону 'ПЛАН-копия.xlsx'."""
    ensure_default_matrix_data()
    wb = openpyxl.load_workbook(file_obj, data_only=True)
    ws = wb.active

    col_dates = _parse_excel_date_headers(ws)
    if not col_dates:
        raise ValueError("В файле не найдены даты в строке 5 (колонки K и правее).")

    # Индекс сотрудников по ФИО
    users_by_fio: Dict[str, DataBaseUser] = {}
    for u in DataBaseUser.objects.select_related("user_work_profile__job").filter(is_active=True):
        fio_full = f"{u.last_name} {u.first_name} {getattr(u, 'middle_name', '')}".strip().lower()
        fio_short = f"{u.last_name} {u.first_name}".strip().lower()
        if fio_full:
            users_by_fio[fio_full] = u
        if fio_short and fio_short not in users_by_fio:
            users_by_fio[fio_short] = u
        if u.title:
            users_by_fio.setdefault(u.title.strip().lower(), u)

    mpds = list(PlaceProductionActivity.objects.filter(in_planning=True))
    active_psrs = list(PsrPoint.objects.select_related("mpd").filter(is_active=True))
    psr_by_mpd = {p.mpd_id: p for p in active_psrs}
    psr_by_hex: Dict[str, PsrPoint] = {
        (p.color or "").strip().upper(): p for p in active_psrs if (p.color or "").strip()
    }
    mpd_by_hex: Dict[str, PlaceProductionActivity] = {
        (m.color or "").strip().upper(): m for m in mpds if (m.color or "").strip()
    }

    def _match_mpd(short_txt: str, full_txt: str) -> Optional[PlaceProductionActivity]:
        txt = f"{short_txt} {full_txt}".lower()
        for m in mpds:
            if m.short_name and m.short_name.lower() in txt:
                return m
            if m.name and m.name.lower() in txt:
                return m
        # Частичное сопоставление по ключевым словам
        for kw, _ in DEFAULT_MPD_COLOR_RULES:
            if kw in txt:
                for m in mpds:
                    if kw in f"{m.name} {m.short_name}".lower():
                        return m
        return None

    # Предпроход: собираем карту {сигнатура_цвета: МПД} из заголовков МПД в файле
    sig_to_mpd: Dict[Tuple[Any, ...], PlaceProductionActivity] = {}
    excel_mpd_hex: Dict[int, Tuple[PlaceProductionActivity, str]] = {}
    for r in range(6, ws.max_row + 1):
        b_val = str(ws.cell(r, 2).value or "").strip()
        c_val = str(ws.cell(r, 3).value or "").strip()
        if not b_val and not c_val:
            continue
        m_found = _match_mpd(b_val, c_val if c_val not in ("*", "-") else "")
        if m_found is None:
            continue
        for col_hdr in (3, 2):
            sig = _fill_signature(ws.cell(r, col_hdr))
            if sig and sig not in sig_to_mpd:
                sig_to_mpd[sig] = m_found
            h_col = _sig_to_hex(sig)
            if h_col and h_col != "#FFFF00" and m_found.pk not in excel_mpd_hex:
                excel_mpd_hex[m_found.pk] = (m_found, h_col)

    color_diffs: List[Dict[str, Any]] = []
    for m_obj, new_hex in excel_mpd_hex.values():
        old_hex = (m_obj.color or "").strip().upper()
        if new_hex.upper() != old_hex:
            color_diffs.append(
                {
                    "mpd_id": m_obj.pk,
                    "mpd_name": m_obj.short_name or m_obj.name,
                    "old_color": old_hex or "#3B82F6",
                    "new_color": new_hex.upper(),
                }
            )

    imported_pilots = 0
    imported_cells = 0
    imported_comments = 0
    unmatched_names: List[str] = []

    current_mpd: Optional[PlaceProductionActivity] = None
    sort_idx = 0

    for r in range(6, ws.max_row + 1):
        b_val = str(ws.cell(r, 2).value or "").strip()
        c_val = str(ws.cell(r, 3).value or "").strip()
        if c_val in ("*", "-"):
            m_cand = _match_mpd(b_val, "")
            if m_cand:
                current_mpd = m_cand
            continue
        if b_val or c_val:
            m_cand = _match_mpd(b_val, c_val)
            if m_cand:
                current_mpd = m_cand

        fio_val = str(ws.cell(r, 5).value or "").strip()
        if not fio_val:
            continue

        pilot = users_by_fio.get(fio_val.lower())
        if pilot is None:
            parts = fio_val.split()
            if len(parts) >= 2:
                pilot = users_by_fio.get(f"{parts[0]} {parts[1]}".lower())
        if pilot is None:
            if fio_val not in unmatched_names:
                unmatched_names.append(fio_val)
            continue

        sort_idx += 1
        crew_num = str(ws.cell(r, 1).value or "").strip()
        role_raw = str(ws.cell(r, 4).value or "").strip().lower()
        role = ROLE_FROM_TEXT.get(role_raw) or infer_pilot_role(pilot)
        city = str(ws.cell(r, 8).value or "").strip()
        hours = str(ws.cell(r, 9).value or "").strip()
        try:
            vac_days = int(ws.cell(r, 10).value or 0)
        except (TypeError, ValueError):
            vac_days = 0

        MatrixPilotRow.objects.update_or_create(
            pilot=pilot,
            defaults={
                "mpd": current_mpd,
                "crew_number": crew_num[:20],
                "role": role,
                "home_city": city[:100],
                "flight_hours": hours[:20],
                "vacation_days": vac_days,
                "sort_order": sort_idx,
                "is_active": True,
            },
        )
        imported_pilots += 1

        for col, target_date in col_dates.items():
            cell = ws.cell(r, col)
            val_str = str(cell.value or "").strip()
            comment_str = (cell.comment.text or "").strip() if cell.comment else ""
            if not val_str and not comment_str:
                continue

            sig = _fill_signature(cell)
            hex_col = _sig_to_hex(sig)
            upper_v = val_str.upper()
            is_psr = "ПСР" in upper_v or "ПРС" in upper_v
            is_flight = upper_v in ("1", "ПЕРЕГ.ВС", "ОБЛЕТ")

            psr_pt = None
            cell_mpd = current_mpd
            if is_psr and hex_col and hex_col.upper() in psr_by_hex:
                psr_pt = psr_by_hex[hex_col.upper()]
                cell_mpd = psr_pt.mpd
            elif (is_flight or is_psr) and sig and sig in sig_to_mpd:
                cell_mpd = sig_to_mpd[sig]
            elif (is_flight or is_psr) and hex_col and hex_col.upper() in mpd_by_hex:
                cell_mpd = mpd_by_hex[hex_col.upper()]
            if not hex_col and is_flight and cell_mpd and cell_mpd.color:
                hex_col = cell_mpd.color

            if is_psr and psr_pt is None and cell_mpd is not None:
                psr_pt = psr_by_mpd.get(cell_mpd.pk)

            PilotDayCell.objects.update_or_create(
                pilot=pilot,
                date=target_date,
                defaults={
                    "code": val_str[:32],
                    "mpd": cell_mpd if (is_flight or is_psr) else None,
                    "psr_point": psr_pt,
                    "color": hex_col,
                    "comment": comment_str,
                    "updated_by": created_by,
                },
            )
            imported_cells += 1
            if comment_str:
                imported_comments += 1

            if (is_flight or is_psr) and cell_mpd is not None:
                _assign_flight_for_pilot_date(
                    pilot=pilot,
                    target_date=target_date,
                    mpd=cell_mpd,
                    role=role,
                    is_psr=is_psr,
                    psr_point=psr_pt,
                    created_by=created_by,
                )

    return {
        "imported_pilots": imported_pilots,
        "imported_cells": imported_cells,
        "imported_comments": imported_comments,
        "unmatched_names": unmatched_names,
        "color_diffs": color_diffs,
    }
