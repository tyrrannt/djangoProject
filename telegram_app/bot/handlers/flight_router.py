# -*- coding: utf-8 -*-
"""Обработчик команды /flight и раздела «Летный план / МПД» Telegram-бота (aiogram 3.31.0).

Включает 4 подраздела:
1. «Мои назначения» — назначения сотрудника на ближайшие 14 дней (PilotAssignment + CrewMember);
2. «Метео (METAR / TAF)» — актуальная погода по МПД или произвольному коду ICAO;
3. «МПД и ВС» — сводка бортов и экипажей на МПД (только для пользователей с правами flight_planning / is_staff);
4. «Мои проверки» — личный статус сроков действия периодических проверок и допусков (PeriodicCheckRecord).
"""

import datetime
import html
import logging
from typing import Any, Dict, List, Optional, Tuple

from aiogram import F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from asgiref.sync import sync_to_async
from django.db.models import Q
from django.utils import timezone

from customers_app.models import DataBaseUser
from flight_planning.models import (
    AircraftMovement,
    AviationWeatherForecast,
    AviationWeatherObservation,
    AviationWeatherStation,
    CrewMember,
    FlightCrew,
    PeriodicCheckRecord,
    PilotAssignment,
)
from flight_planning.weather_services import AviationWeatherService, normalize_icao_code
from hrdepartment_app.models import PlaceProductionActivity
from ..keyboards import (
    get_flight_checks_keyboard,
    get_flight_menu_keyboard,
    get_flight_mpd_card_keyboard,
    get_flight_mpds_keyboard,
    get_flight_my_keyboard,
    get_flight_weather_card_keyboard,
    get_flight_weather_list_keyboard,
    get_main_menu,
)

logger = logging.getLogger(__name__)

router = Router(name="flight_router")

FLIGHT_MENU_TRIGGERS = {
    "📋 мои задачи",
    "мои задачи",
    "задачи",
    "поручения",
    "📑 служебные записки",
    "служебные записки",
    "👥 справочник коллег",
    "справочник коллег",
    "контакты",
    "✈️ летный план / мпд",
    "✈️ летный план",
    "летный план",
    "мпд",
    "🎂 дни рождения",
    "дни рождения",
    "⚙️ профиль",
    "⚙️ профиль и уведомления",
    "профиль",
    "настройки",
    "ℹ️ справка и помощь",
    "ℹ️ справка",
    "справка",
    "помощь",
    "🔐 привязать аккаунт",
    "привязать аккаунт",
}


class FlightStates(StatesGroup):
    """Состояния FSM для ввода кода ICAO при запросе метео."""

    waiting_icao = State()


def can_view_flight_mpd_overview(user: Optional[DataBaseUser]) -> bool:
    """Проверяет право доступа к разделу «МПД и ВС» (общая сводка по бортам и экипажам)."""
    if not user:
        return False
    return bool(
        user.is_superuser
        or user.is_staff
        or user.has_perm("flight_planning.can_view_flight_planning")
        or user.has_perm("flight_planning.can_manage_flight_planning")
        or user.has_perm("flight_planning.can_view_flight_reports")
        or user.has_perm("flight_planning.view_flightcrew")
    )


@sync_to_async
def get_viewer_by_chat_id(chat_id: int) -> Optional[DataBaseUser]:
    """Получает активного пользователя портала по Telegram chat_id."""
    return (
        DataBaseUser.objects.filter(telegram_id=str(chat_id), is_active=True)
        .select_related("user_work_profile__job", "user_work_profile__divisions")
        .first()
    )


def _cat_badge(category: str) -> str:
    cat = (category or "").upper()
    if cat == "VFR":
        return "🟢 VFR"
    if cat == "MVFR":
        return "🔵 MVFR"
    if cat == "IFR":
        return "🟡 IFR"
    if cat == "LIFR":
        return "🔴 LIFR"
    return cat or "—"


def _short_aircraft(aircraft) -> str:
    if not aircraft:
        return "без ВС"
    return getattr(aircraft, "registration_number", None) or str(aircraft)


# =====================================================================
# 1. Мои назначения (PilotAssignment + CrewMember на 14 дней)
# =====================================================================


@sync_to_async
def fetch_my_assignments_data(
    user: DataBaseUser,
    page: int = 1,
    per_page: int = 6,
    today: Optional[datetime.date] = None,
) -> Tuple[List[Dict[str, Any]], int, int, int]:
    """Возвращает назначения сотрудника на сегодня и ближайшие 14 дней без дублей."""
    ref_date = today or timezone.localdate()
    end_date = ref_date + datetime.timedelta(days=14)

    entries_map: Dict[Tuple[datetime.date, int], Dict[str, Any]] = {}

    assignments = (
        PilotAssignment.objects.filter(pilot=user, date__gte=ref_date, date__lte=end_date)
        .select_related("mpd", "crew", "crew__aircraft")
        .prefetch_related("crew__members__member")
    )
    for a in assignments:
        key = (a.date, a.mpd_id)
        crew_obj = a.crew
        members_list: List[str] = []
        if crew_obj:
            for cm in crew_obj.members.all():
                role_label = cm.get_role_display() if cm.role else ""
                m_name = cm.member.title or cm.member.username
                members_list.append(f"{m_name} ({role_label})" if role_label else m_name)
        entries_map[key] = {
            "date": a.date,
            "date_label": a.date.strftime("%d.%m.%Y"),
            "is_today": a.date == ref_date,
            "mpd_name": a.mpd.name if a.mpd else "МПД",
            "aircraft": _short_aircraft(crew_obj.aircraft) if crew_obj else "",
            "flight_type": crew_obj.get_flight_type_display() if (crew_obj and crew_obj.flight_type) else "",
            "role": a.get_role_in_crew_display() if a.role_in_crew else "",
            "members": members_list,
        }

    crew_memberships = (
        CrewMember.objects.filter(member=user, crew__date__gte=ref_date, crew__date__lte=end_date)
        .select_related("crew", "crew__mpd", "crew__aircraft")
        .prefetch_related("crew__members__member")
    )
    for cm in crew_memberships:
        crew_obj = cm.crew
        if not crew_obj:
            continue
        key = (crew_obj.date, crew_obj.mpd_id)
        if key in entries_map:
            if not entries_map[key]["role"] and cm.role:
                entries_map[key]["role"] = cm.get_role_display()
            continue
        members_list = []
        for other in crew_obj.members.all():
            role_label = other.get_role_display() if other.role else ""
            m_name = other.member.title or other.member.username
            members_list.append(f"{m_name} ({role_label})" if role_label else m_name)
        entries_map[key] = {
            "date": crew_obj.date,
            "date_label": crew_obj.date.strftime("%d.%m.%Y"),
            "is_today": crew_obj.date == ref_date,
            "mpd_name": crew_obj.mpd.name if crew_obj.mpd else "МПД",
            "aircraft": _short_aircraft(crew_obj.aircraft),
            "flight_type": crew_obj.get_flight_type_display() if crew_obj.flight_type else "",
            "role": cm.get_role_display() if cm.role else "",
            "members": members_list,
        }

    ordered = sorted(entries_map.values(), key=lambda x: (x["date"], x["mpd_name"].lower()))
    total_count = len(ordered)
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    safe_page = min(max(1, page), total_pages)
    start = (safe_page - 1) * per_page
    return ordered[start : start + per_page], safe_page, total_pages, total_count


def format_my_assignments_text(
    items: List[Dict[str, Any]],
    page: int,
    total_pages: int,
    total_count: int,
) -> str:
    header = "📅 <b>Мои назначения (ближайшие 14 дней)</b>"
    if not items:
        return f"{header}\n\nНазначений на ближайшие 14 дней нет."

    grouped: Dict[str, Dict[str, Any]] = {}
    for it in items:
        dkey = it["date_label"]
        if dkey not in grouped:
            grouped[dkey] = {"is_today": it["is_today"], "rows": []}
        grouped[dkey]["rows"].append(it)

    lines = [header, f"Всего записей: <b>{total_count}</b>"]
    for dlabel, group in grouped.items():
        if group["is_today"]:
            lines.append(f"\n🗓 <b>{dlabel}</b> · <b>Сегодня</b>")
        else:
            lines.append(f"\n🗓 <b>{dlabel}</b>")

        blocks: List[str] = []
        for row in group["rows"]:
            b_lines = [f"📍 <b>{html.escape(row['mpd_name'])}</b>"]
            if row.get("aircraft"):
                b_lines.append(f"🛩 Борт: <code>{html.escape(row['aircraft'])}</code>")
            if row.get("flight_type"):
                b_lines.append(f"✈️ Тип: {html.escape(row['flight_type'])}")
            if row.get("role"):
                b_lines.append(f"👤 Роль: {html.escape(row['role'])}")
            if row.get("members"):
                m_str = ", ".join(html.escape(m) for m in row["members"][:6])
                b_lines.append(f"👥 Экипаж: {m_str}")
            blocks.append("\n".join(b_lines))

        joined_blocks = "\n\n".join(blocks)
        lines.append(f"<blockquote>{joined_blocks}</blockquote>")

    if total_pages > 1:
        lines.append("")
        lines.append(f"<i>Страница {page} из {total_pages}</i>")
    return "\n".join(lines)


# =====================================================================
# 2. Метео (METAR / TAF / координатный прогноз)
# =====================================================================


def _serialize_weather_bundle(bundle: Dict[str, Any], title: str = "", icao_override: str = "") -> Dict[str, Any]:
    obs = bundle.get("latest_observation")
    fc = bundle.get("latest_forecast")
    coord = bundle.get("latest_coordinate_forecast")
    mpd = bundle.get("mpd")

    result: Dict[str, Any] = {
        "title": title or (mpd.name if mpd else icao_override or "Метеосводка"),
        "icao": icao_override or ((mpd.icao_code or "").strip().upper() if mpd else ""),
        "mpd_id": mpd.id if mpd else None,
        "has_weather": bool(obs or fc or coord),
        "obs": None,
        "taf": None,
        "coord": None,
    }

    if obs:
        obs_time = obs.observation_time.strftime("%d.%m %H:%M UTC") if obs.observation_time else ""
        if obs.wind_variable:
            wind_str = f"переменный {obs.wind_speed or 0:.0f} м/с"
        elif obs.wind_direction is not None:
            wind_str = f"{obs.wind_direction:03d}° / {obs.wind_speed or 0:.0f} м/с"
        else:
            wind_str = f"{obs.wind_speed or 0:.0f} м/с" if obs.wind_speed else "штиль"
        if obs.wind_gust:
            wind_str += f" (порывы {obs.wind_gust:.0f} м/с)"

        if obs.cavok:
            vis_str = "CAVOK (>10 км)"
        elif obs.visibility_meters is not None:
            vis_str = f"{obs.visibility_meters} м"
        else:
            vis_str = "—"

        cloud_parts = [p for p in (obs.cloud_coverage, f"{obs.cloud_base_meters} м" if obs.cloud_base_meters is not None else "") if p]
        cloud_str = " ".join(cloud_parts) if cloud_parts else "—"

        result["obs"] = {
            "time": obs_time,
            "report_type": obs.report_type or "METAR",
            "category": obs.flight_category or "",
            "wind": wind_str,
            "visibility": vis_str,
            "clouds": cloud_str,
            "phenomena": (obs.weather_phenomena or "").strip(),
            "temp": f"{obs.temperature:.0f}°C" if obs.temperature is not None else "—",
            "dew": f"{obs.dew_point:.0f}°C" if obs.dew_point is not None else "—",
            "qnh_hpa": f"{obs.pressure_hpa:.0f}" if obs.pressure_hpa is not None else "",
            "qnh_mm": f"{obs.pressure_mmhg:.0f}" if obs.pressure_mmhg is not None else "",
            "raw": (obs.raw_text or "").strip(),
        }

    if fc:
        issued = fc.issued_at.strftime("%d.%m %H:%M UTC") if fc.issued_at else ""
        result["taf"] = {
            "issued": issued,
            "raw": (fc.raw_text or "").strip(),
        }

    if coord:
        f_time = coord.forecast_for.strftime("%d.%m %H:%M UTC") if coord.forecast_for else ""
        result["coord"] = {
            "time": f_time,
            "category": coord.model_flight_category or "",
            "temp": f"{coord.temperature:.0f}°C" if coord.temperature is not None else "—",
            "wind": f"{coord.wind_speed:.0f} м/с" if coord.wind_speed is not None else "—",
            "vis": f"{coord.visibility_m:.0f} м" if coord.visibility_m is not None else "—",
            "cloud_base": f"{coord.cloud_base_agl_m:.0f} м" if coord.cloud_base_agl_m is not None else "—",
            "qnh_hpa": f"{coord.pressure_msl_hpa:.0f}" if coord.pressure_msl_hpa is not None else "",
        }

    return result


@sync_to_async
def fetch_weather_mpds_page(page: int = 1, per_page: int = 8) -> Tuple[List[Dict[str, Any]], int, int, int]:
    """Возвращает МПД с кодом ICAO или координатами для запроса погоды."""
    qs = (
        PlaceProductionActivity.objects.filter(
            (Q(icao_code__isnull=False) & ~Q(icao_code=""))
            | (Q(latitude__isnull=False) & Q(longitude__isnull=False))
        )
        .order_by("name")
    )
    total_count = qs.count()
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    safe_page = min(max(1, page), total_pages)
    offset = (safe_page - 1) * per_page

    rows = [
        {
            "id": m.id,
            "name": m.name,
            "icao": (m.icao_code or "").strip().upper(),
        }
        for m in qs[offset : offset + per_page]
    ]
    return rows, safe_page, total_pages, total_count


@sync_to_async
def fetch_weather_by_mpd_data(mpd_id: int) -> Optional[Dict[str, Any]]:
    mpd = PlaceProductionActivity.objects.filter(pk=mpd_id).first()
    if not mpd:
        return None
    bundle = AviationWeatherService.get_mpd_current_weather(mpd)
    return _serialize_weather_bundle(bundle)


@sync_to_async
def fetch_weather_by_icao_data(icao_raw: str) -> Optional[Dict[str, Any]]:
    icao = normalize_icao_code(icao_raw)
    if not icao or len(icao) != 4:
        return None

    station = AviationWeatherStation.objects.filter(icao_code=icao).first()
    obs = AviationWeatherObservation.objects.filter(icao_code=icao).order_by("-observation_time").first()
    fc = AviationWeatherForecast.objects.filter(icao_code=icao).order_by("-issued_at").first()
    mpd = PlaceProductionActivity.objects.filter(icao_code__iexact=icao).first()

    if not station and not obs and not fc and not mpd:
        return {
            "title": icao,
            "icao": icao,
            "mpd_id": None,
            "has_weather": False,
            "obs": None,
            "taf": None,
            "coord": None,
        }

    title = (station.name_ru or station.name) if station else (mpd.name if mpd else icao)
    bundle = {
        "mpd": mpd,
        "latest_observation": obs,
        "latest_forecast": fc,
        "latest_coordinate_forecast": None,
    }
    return _serialize_weather_bundle(bundle, title=title, icao_override=icao)


def format_weather_text(data: Dict[str, Any]) -> str:
    title = html.escape(data.get("title") or "Метеосводка")
    icao = html.escape(data.get("icao") or "")
    header = f"🌤 <b>Метео: {title}</b>" + (f" (<code>{icao}</code>)" if icao else "")

    if not data.get("has_weather"):
        return (
            f"{header}\n\n"
            "В базе портала пока нет актуальных сводок METAR/TAF или прогноза для этой точки."
        )

    lines = [header]
    obs = data.get("obs")
    if obs:
        obs_lines = [
            f"<b>{_cat_badge(obs['category'])}</b> · {html.escape(obs['report_type'])} ({html.escape(obs['time'])})",
            f"💨 Ветер: {html.escape(obs['wind'])}",
            f"👁 Видимость: {html.escape(obs['visibility'])}",
            f"☁️ Облачность: {html.escape(obs['clouds'])}",
        ]
        if obs.get("phenomena"):
            obs_lines.append(f"🌧 Явления: {html.escape(obs['phenomena'])}")
        obs_lines.append(f"🌡 T / Td: {html.escape(obs['temp'])} / {html.escape(obs['dew'])}")
        if obs.get("qnh_hpa") or obs.get("qnh_mm"):
            qnh_parts = []
            if obs.get("qnh_hpa"):
                qnh_parts.append(f"{obs['qnh_hpa']} гПа")
            if obs.get("qnh_mm"):
                qnh_parts.append(f"{obs['qnh_mm']} мм рт. ст.")
            obs_lines.append(f"🧭 QNH: {' / '.join(qnh_parts)}")
        lines.append("")
        lines.append("<blockquote>" + "\n".join(obs_lines) + "</blockquote>")
        if obs.get("raw"):
            lines.append(f"<code>{html.escape(obs['raw'])}</code>")

    taf = data.get("taf")
    if taf and taf.get("raw"):
        lines.append("")
        issued = f" ({html.escape(taf['issued'])})" if taf.get("issued") else ""
        lines.append(f"📋 <b>TAF{issued}:</b>")
        lines.append(f"<code>{html.escape(taf['raw'])}</code>")

    coord = data.get("coord")
    if not obs and coord:
        c_lines = [
            f"<b>{_cat_badge(coord['category'])}</b> · Прогноз ({html.escape(coord['time'])})",
            f"🌡 Температура: {html.escape(coord['temp'])}",
            f"💨 Ветер: {html.escape(coord['wind'])}",
            f"👁 Видимость: {html.escape(coord['vis'])}",
            f"☁️ НГО: {html.escape(coord['cloud_base'])}",
        ]
        if coord.get("qnh_hpa"):
            c_lines.append(f"🧭 Давление: {coord['qnh_hpa']} гПа")
        lines.append("")
        lines.append("<blockquote>" + "\n".join(c_lines) + "</blockquote>")

    return "\n".join(lines)


# =====================================================================
# 3. Сводка по МПД и ВС (только по правам доступа)
# =====================================================================


@sync_to_async
def fetch_mpds_overview_list(
    user: DataBaseUser,
    page: int = 1,
    per_page: int = 8,
) -> Optional[Tuple[List[Dict[str, Any]], int, int, int]]:
    """Возвращает список МПД (только для пользователей с правами flight_planning / is_staff)."""
    if not can_view_flight_mpd_overview(user):
        return None

    qs = PlaceProductionActivity.objects.filter(use_team_orders=True).order_by("name")
    total_count = qs.count()
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    safe_page = min(max(1, page), total_pages)
    offset = (safe_page - 1) * per_page

    rows = [
        {"id": m.id, "name": m.name, "icao": (m.icao_code or "").strip().upper()}
        for m in qs[offset : offset + per_page]
    ]
    return rows, safe_page, total_pages, total_count


@sync_to_async
def fetch_mpd_overview_data(
    mpd_id: int,
    user: DataBaseUser,
    today: Optional[datetime.date] = None,
) -> Optional[Dict[str, Any]]:
    """Возвращает сводку по МПД: ВС, экипажи на сегодня/завтра и погоду (по правам доступа)."""
    if not can_view_flight_mpd_overview(user):
        return None

    mpd = PlaceProductionActivity.objects.filter(pk=mpd_id).first()
    if not mpd:
        return None

    ref_date = today or timezone.localdate()
    tomorrow = ref_date + datetime.timedelta(days=1)

    # Определяем актуальные ВС на МПД по последнему перемещению <= ref_date
    latest_by_aircraft: Dict[int, AircraftMovement] = {}
    movements = (
        AircraftMovement.objects.filter(date__lte=ref_date)
        .select_related("aircraft", "mpd")
        .order_by("aircraft_id", "-date", "-created_at")
    )
    for mv in movements:
        if mv.aircraft_id not in latest_by_aircraft:
            latest_by_aircraft[mv.aircraft_id] = mv

    aircraft_regs = sorted(
        {
            _short_aircraft(mv.aircraft)
            for mv in latest_by_aircraft.values()
            if mv.mpd_id == mpd.id and mv.aircraft
        }
    )

    crews_qs = (
        FlightCrew.objects.filter(mpd=mpd, date__in=[ref_date, tomorrow])
        .select_related("aircraft")
        .prefetch_related("members__member")
        .order_by("date", "id")
    )
    crews_today: List[Dict[str, Any]] = []
    crews_tomorrow: List[Dict[str, Any]] = []
    for c in crews_qs:
        reg = _short_aircraft(c.aircraft)
        if c.date == ref_date and c.aircraft and reg not in aircraft_regs:
            aircraft_regs.append(reg)
        members = [
            f"{cm.member.title or cm.member.username}" + (f" ({cm.get_role_display()})" if cm.role else "")
            for cm in c.members.all()
        ]
        info = {
            "aircraft": reg,
            "flight_type": c.get_flight_type_display() if c.flight_type else "",
            "members": members,
        }
        if c.date == ref_date:
            crews_today.append(info)
        else:
            crews_tomorrow.append(info)

    weather_bundle = AviationWeatherService.get_mpd_current_weather(mpd)
    weather_brief = _serialize_weather_bundle(weather_bundle)

    return {
        "id": mpd.id,
        "name": mpd.name,
        "icao": (mpd.icao_code or "").strip().upper(),
        "aircraft_regs": sorted(set(aircraft_regs)),
        "crews_today": crews_today,
        "crews_tomorrow": crews_tomorrow,
        "weather": weather_brief,
    }


def format_mpd_overview_text(data: Dict[str, Any]) -> str:
    name = html.escape(data.get("name") or "МПД")
    icao = html.escape(data.get("icao") or "")
    header = f"📍 <b>МПД: {name}</b>" + (f" (<code>{icao}</code>)" if icao else "")
    lines = [header]

    weather = data.get("weather") or {}
    if weather.get("obs"):
        obs = weather["obs"]
        lines.append(
            f"🌤 Погода: <b>{_cat_badge(obs['category'])}</b> · {html.escape(obs['temp'])} · {html.escape(obs['wind'])}"
        )
    elif weather.get("coord"):
        coord = weather["coord"]
        lines.append(
            f"🌤 Прогноз: <b>{_cat_badge(coord['category'])}</b> · {html.escape(coord['temp'])} · {html.escape(coord['wind'])}"
        )

    ac_list = data.get("aircraft_regs") or []
    lines.append("")
    if ac_list:
        ac_str = ", ".join(f"<code>{html.escape(r)}</code>" for r in ac_list)
        lines.append(f"🛩 <b>ВС на МПД ({len(ac_list)}):</b> {ac_str}")
    else:
        lines.append("🛩 <b>ВС на МПД:</b> данных нет")

    for section_title, crews in (
        ("Экипажи на сегодня", data.get("crews_today") or []),
        ("Экипажи на завтра", data.get("crews_tomorrow") or []),
    ):
        lines.append("")
        lines.append(f"👥 <b>{section_title}:</b>")
        if not crews:
            lines.append("<i>Нет назначенных экипажей</i>")
            continue
        blocks: List[str] = []
        for c in crews:
            c_lines = [f"🛩 <b>{html.escape(c['aircraft'])}</b>" + (f" · {html.escape(c['flight_type'])}" if c.get("flight_type") else "")]
            if c.get("members"):
                c_lines.append(", ".join(html.escape(m) for m in c["members"][:6]))
            blocks.append("\n".join(c_lines))
        joined = "\n\n".join(blocks)
        lines.append(f"<blockquote>{joined}</blockquote>")

    return "\n".join(lines)


# =====================================================================
# 4. Мои проверки и допуски (PeriodicCheckRecord)
# =====================================================================


@sync_to_async
def fetch_my_checks_data(
    user: DataBaseUser,
    page: int = 1,
    per_page: int = 8,
    today: Optional[datetime.date] = None,
) -> Tuple[List[Dict[str, Any]], int, int, int]:
    """Возвращает актуальные проверки сотрудника (самая свежая запись по каждому виду и типу ВС)."""
    ref_date = today or timezone.localdate()
    records = (
        PeriodicCheckRecord.objects.filter(employee=user)
        .select_related("check_type", "aircraft_type")
        .order_by("-end_date", "-start_date")
    )

    latest_map: Dict[Tuple[int, Optional[int]], PeriodicCheckRecord] = {}
    for rec in records:
        key = (rec.check_type_id, rec.aircraft_type_id)
        if key not in latest_map:
            latest_map[key] = rec

    ordered_recs = sorted(latest_map.values(), key=lambda r: r.end_date)
    total_count = len(ordered_recs)
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    safe_page = min(max(1, page), total_pages)
    start = (safe_page - 1) * per_page

    items: List[Dict[str, Any]] = []
    for rec in ordered_recs[start : start + per_page]:
        days_left = (rec.end_date - ref_date).days
        if days_left < 0:
            badge = "🔴"
            status_label = f"просрочено ({abs(days_left)} дн.)"
        elif days_left <= 30:
            badge = "🟡"
            status_label = f"осталось {days_left} дн."
        else:
            badge = "🟢"
            status_label = f"осталось {days_left} дн."

        items.append(
            {
                "name": rec.check_type.name if rec.check_type else "Проверка",
                "aircraft_type": str(rec.aircraft_type) if rec.aircraft_type else "",
                "end_date": rec.end_date.strftime("%d.%m.%Y"),
                "badge": badge,
                "status_label": status_label,
            }
        )

    return items, safe_page, total_pages, total_count


def format_my_checks_text(
    items: List[Dict[str, Any]],
    page: int,
    total_pages: int,
    total_count: int,
) -> str:
    header = "🩺 <b>Мои проверки и допуски</b>"
    if not items:
        return f"{header}\n\nЗаписи о периодических проверках отсутствуют."

    blocks: List[str] = []
    for it in items:
        ac = f" ({html.escape(it['aircraft_type'])})" if it.get("aircraft_type") else ""
        blocks.append(
            f"{it['badge']} <b>{html.escape(it['name'])}{ac}</b>\n"
            f"До: <b>{it['end_date']}</b> · <i>{html.escape(it['status_label'])}</i>"
        )
    joined = "\n\n".join(blocks)
    lines = [header, f"Всего видов проверок: <b>{total_count}</b>", "", f"<blockquote>{joined}</blockquote>"]
    if total_pages > 1:
        lines.append("")
        lines.append(f"<i>Страница {page} из {total_pages}</i>")
    return "\n".join(lines)


# =====================================================================
# Хендлеры команд и коллбэков
# =====================================================================


def _flight_intro_text() -> str:
    return (
        "✈️ <b>Летный план / МПД</b>\n\n"
        "Выберите нужный раздел:"
    )


async def _send_unauth_flight(target: types.Message) -> None:
    await target.answer(
        "🔒 <b>Доступ ограничен</b>\n\n"
        "Раздел «Летный план / МПД» доступен только привязанным сотрудникам компании.",
        reply_markup=get_main_menu(is_authenticated=False),
        parse_mode="HTML",
    )


async def handle_flight_command(
    message: types.Message,
    state: Optional[FSMContext] = None,
) -> None:
    """Точка входа в раздел «Летный план / МПД» (/flight и кнопка меню)."""
    if state is not None:
        await state.clear()

    viewer = await get_viewer_by_chat_id(message.chat.id)
    if not viewer:
        await _send_unauth_flight(message)
        return

    can_mpd = can_view_flight_mpd_overview(viewer)
    await message.answer(
        _flight_intro_text(),
        reply_markup=get_flight_menu_keyboard(can_view_mpd=can_mpd),
        parse_mode="HTML",
    )


@router.message(Command("flight"))
async def cmd_flight(message: types.Message, state: FSMContext) -> None:
    await handle_flight_command(message, state=state)


@router.callback_query(F.data == "flight_menu")
async def cb_flight_menu(callback: types.CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
        return
    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            _flight_intro_text(),
            reply_markup=get_flight_menu_keyboard(can_view_mpd=can_view_flight_mpd_overview(viewer)),
            parse_mode="HTML",
        )


@router.callback_query(F.data.startswith("flight_tab:"))
async def cb_flight_tab(callback: types.CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
        return

    parts = (callback.data or "").split(":")
    tab = parts[1] if len(parts) > 1 else "my"
    try:
        page = int(parts[2]) if len(parts) > 2 else 1
    except ValueError:
        page = 1

    await callback.answer()
    if not callback.message:
        return

    if tab == "checks":
        items, safe_page, total_pages, total_count = await fetch_my_checks_data(viewer, page=page)
        await callback.message.edit_text(
            format_my_checks_text(items, safe_page, total_pages, total_count),
            reply_markup=get_flight_checks_keyboard(safe_page, total_pages),
            parse_mode="HTML",
        )
    else:
        items, safe_page, total_pages, total_count = await fetch_my_assignments_data(viewer, page=page)
        await callback.message.edit_text(
            format_my_assignments_text(items, safe_page, total_pages, total_count),
            reply_markup=get_flight_my_keyboard(safe_page, total_pages),
            parse_mode="HTML",
        )


@router.callback_query(F.data.startswith("flight_weather_menu:"))
async def cb_flight_weather_menu(callback: types.CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
        return

    try:
        page = int((callback.data or "").split(":")[1])
    except (IndexError, ValueError):
        page = 1

    mpds, safe_page, total_pages, total_count = await fetch_weather_mpds_page(page=page)
    await callback.answer()
    if not callback.message:
        return

    text = (
        f"🌤 <b>Метео (METAR / TAF)</b>\n"
        f"Выберите МПД (всего: <b>{total_count}</b>) или введите 4-буквенный код ICAO:"
    )
    await callback.message.edit_text(
        text,
        reply_markup=get_flight_weather_list_keyboard(mpds, safe_page, total_pages),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("flight_weather_mpd:"))
async def cb_flight_weather_mpd(callback: types.CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
        return

    try:
        mpd_id = int((callback.data or "").split(":")[1])
    except (IndexError, ValueError):
        await callback.answer("Некорректный МПД.", show_alert=True)
        return

    data = await fetch_weather_by_mpd_data(mpd_id)
    if not data:
        await callback.answer("МПД не найден.", show_alert=True)
        return

    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            format_weather_text(data),
            reply_markup=get_flight_weather_card_keyboard(mpd_id=mpd_id, icao=data.get("icao") or ""),
            parse_mode="HTML",
        )


@router.callback_query(F.data.startswith("flight_weather_icao:"))
async def cb_flight_weather_icao(callback: types.CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
        return

    icao = (callback.data or "").split(":", 1)[1].strip().upper()
    data = await fetch_weather_by_icao_data(icao)
    if not data:
        await callback.answer("Некорректный код ICAO.", show_alert=True)
        return

    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            format_weather_text(data),
            reply_markup=get_flight_weather_card_keyboard(mpd_id=data.get("mpd_id"), icao=data.get("icao") or icao),
            parse_mode="HTML",
        )


@router.callback_query(F.data == "flight_weather_icao_prompt")
async def cb_flight_weather_icao_prompt(callback: types.CallbackQuery, state: FSMContext) -> None:
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await state.clear()
        await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
        return

    await state.set_state(FlightStates.waiting_icao)
    await callback.answer("Введите код ICAO")
    if callback.message:
        await callback.message.answer(
            "🌤 Введите 4-буквенный код аэродрома <b>ICAO</b> (например: <code>UUMO</code>, <code>ULAA</code>, <code>USRR</code>):",
            parse_mode="HTML",
        )


@router.message(FlightStates.waiting_icao, F.text)
async def handle_flight_icao_input(message: types.Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if text.startswith("/") or text.lower() in FLIGHT_MENU_TRIGGERS:
        await state.clear()
        from .text import handle_text

        await handle_text(message, state)
        return

    viewer = await get_viewer_by_chat_id(message.chat.id)
    if not viewer:
        await state.clear()
        await _send_unauth_flight(message)
        return

    data = await fetch_weather_by_icao_data(text)
    if not data:
        await message.answer(
            "Введите корректный 4-буквенный код <b>ICAO</b> (например: <code>UUMO</code>).",
            parse_mode="HTML",
        )
        return

    await state.clear()
    await message.answer(
        format_weather_text(data),
        reply_markup=get_flight_weather_card_keyboard(mpd_id=data.get("mpd_id"), icao=data.get("icao") or ""),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("flight_mpds:"))
async def cb_flight_mpds(callback: types.CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
        return
    if not can_view_flight_mpd_overview(viewer):
        await callback.answer("Недостаточно прав для просмотра сводки по МПД и ВС.", show_alert=True)
        return

    try:
        page = int((callback.data or "").split(":")[1])
    except (IndexError, ValueError):
        page = 1

    res = await fetch_mpds_overview_list(viewer, page=page)
    if not res:
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    mpds, safe_page, total_pages, total_count = res
    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            f"📍 <b>МПД и ВС</b> (всего: <b>{total_count}</b>)\nВыберите МПД для просмотра бортов и экипажей:",
            reply_markup=get_flight_mpds_keyboard(mpds, safe_page, total_pages),
            parse_mode="HTML",
        )


@router.callback_query(F.data.startswith("flight_mpd_view:"))
async def cb_flight_mpd_view(callback: types.CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
        return
    if not can_view_flight_mpd_overview(viewer):
        await callback.answer("Недостаточно прав для просмотра сводки по МПД и ВС.", show_alert=True)
        return

    try:
        mpd_id = int((callback.data or "").split(":")[1])
    except (IndexError, ValueError):
        await callback.answer("Некорректный МПД.", show_alert=True)
        return

    data = await fetch_mpd_overview_data(mpd_id, viewer)
    if not data:
        await callback.answer("МПД не найден или недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            format_mpd_overview_text(data),
            reply_markup=get_flight_mpd_card_keyboard(mpd_id),
            parse_mode="HTML",
        )
