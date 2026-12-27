# -*- coding: utf-8 -*-
"""Сервис корпоративных, авиационных и профессиональных праздников портала БАРКОЛ.

Читает настраиваемые праздники из модели `PortalHoliday` (кэш 300 с).
Если таблица ещё не мигрирована или пуста — безопасно использует встроенный список по умолчанию.
"""

import calendar
import datetime
from typing import Any, Dict, List, Optional

from django.core.cache import cache

CACHE_KEY = "portal_holidays_active_list_v1"
CACHE_TTL_SEC = 300

# Базовый набор праздников (используется в data-миграции и как fallback)
DEFAULT_HOLIDAYS_SEED: List[Dict[str, Any]] = [
    # --- Общие и авиационные праздники ---
    {
        "slug": "new_year",
        "name": "С Новым годом и Рождеством!",
        "badge_text": "С Новым годом!",
        "icon": "🎄",
        "date_rule": "range",
        "start_month": 12,
        "start_day": 15,
        "end_month": 1,
        "end_day": 14,
        "effect": "snowflakes",
        "intensity": "medium",
        "has_garland": True,
        "has_victory_ribbon": False,
        "accent": "new_year",
        "target_keywords": "",
        "priority": 50,
    },
    {
        "slug": "civil_aviation",
        "name": "С Днём работника гражданской авиации!",
        "badge_text": "День ГА",
        "icon": "✈️",
        "date_rule": "fixed",
        "start_month": 2,
        "start_day": 9,
        "effect": "stars",
        "intensity": "medium",
        "accent": "sky",
        "priority": 55,
    },
    {
        "slug": "defender_day",
        "name": "С Днём защитника Отечества!",
        "badge_text": "23 Февраля",
        "icon": "🛡",
        "date_rule": "fixed",
        "start_month": 2,
        "start_day": 23,
        "effect": "stars",
        "intensity": "medium",
        "accent": "navy",
        "priority": 55,
    },
    {
        "slug": "womens_day",
        "name": "С Международным женским днём 8 Марта!",
        "badge_text": "С 8 Марта!",
        "icon": "🌷",
        "date_rule": "fixed",
        "start_month": 3,
        "start_day": 8,
        "effect": "petals",
        "intensity": "medium",
        "accent": "rose",
        "priority": 55,
    },
    {
        "slug": "victory_day",
        "name": "С Днём Победы!",
        "badge_text": "9 Мая",
        "icon": "🎖",
        "date_rule": "range",
        "start_month": 5,
        "start_day": 8,
        "end_month": 5,
        "end_day": 10,
        "effect": "sparks",
        "intensity": "medium",
        "has_victory_ribbon": True,
        "accent": "victory",
        "priority": 60,
    },
    {
        "slug": "russia_day",
        "name": "С Днём России!",
        "badge_text": "День России",
        "icon": "🇷🇺",
        "date_rule": "fixed",
        "start_month": 6,
        "start_day": 12,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "sky",
        "priority": 55,
    },
    {
        "slug": "air_fleet_day",
        "name": "С Днём Воздушного Флота России!",
        "badge_text": "День ВФ",
        "icon": "✈️",
        "date_rule": "nth_weekday",
        "start_month": 8,
        "weekday": 6,
        "nth_week": 3,
        "effect": "stars",
        "intensity": "medium",
        "accent": "sky",
        "priority": 55,
    },
    {
        "slug": "unity_day",
        "name": "С Днём народного единства!",
        "badge_text": "4 Ноября",
        "icon": "🤝",
        "date_rule": "fixed",
        "start_month": 11,
        "start_day": 4,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "navy",
        "priority": 55,
    },
    {
        "slug": "icao_day",
        "name": "Международный день гражданской авиации (ICAO)",
        "badge_text": "День ICAO",
        "icon": "🚁",
        "date_rule": "fixed",
        "start_month": 12,
        "start_day": 7,
        "effect": "stars",
        "intensity": "medium",
        "accent": "sky",
        "priority": 55,
    },
    # --- Профессиональные праздники по должностям/подразделениям БАРКОЛ ---
    {
        "slug": "programmer",
        "name": "С Днём программиста!",
        "badge_text": "День программиста",
        "icon": "💻",
        "date_rule": "day_of_year",
        "day_of_year_num": 256,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "программист, информационн",
        "priority": 70,
    },
    {
        "slug": "sysadmin",
        "name": "С Днём системного администратора!",
        "badge_text": "День сисадмина",
        "icon": "🖥",
        "date_rule": "nth_weekday",
        "start_month": 7,
        "weekday": 4,
        "nth_week": -1,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "системный администратор, информационной безопасности, информационным технологиям, информационно-аналитический",
        "priority": 70,
    },
    {
        "slug": "hr",
        "name": "С Днём кадрового работника!",
        "badge_text": "День кадровика",
        "icon": "📋",
        "date_rule": "fixed",
        "start_month": 10,
        "start_day": 12,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "отдел кадров, по кадрам, компенсациям и льготам",
        "priority": 70,
    },
    {
        "slug": "hr_may",
        "name": "С Днём кадровика!",
        "badge_text": "День кадровика",
        "icon": "📋",
        "date_rule": "fixed",
        "start_month": 5,
        "start_day": 24,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "отдел кадров, по кадрам, компенсациям и льготам",
        "priority": 70,
    },
    {
        "slug": "accountant",
        "name": "С Днём бухгалтера!",
        "badge_text": "День бухгалтера",
        "icon": "🧮",
        "date_rule": "fixed",
        "start_month": 11,
        "start_day": 21,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "бухгалтер, бухгалтерия",
        "priority": 70,
    },
    {
        "slug": "economist",
        "name": "С Днём экономиста!",
        "badge_text": "День экономиста",
        "icon": "📊",
        "date_rule": "fixed",
        "start_month": 11,
        "start_day": 11,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "экономист, отдел планирования",
        "priority": 70,
    },
    {
        "slug": "lawyer",
        "name": "С Днём юриста!",
        "badge_text": "День юриста",
        "icon": "⚖️",
        "date_rule": "fixed",
        "start_month": 12,
        "start_day": 3,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "юрист, юридическ",
        "priority": 70,
    },
    {
        "slug": "medical",
        "name": "С Днём медицинского работника!",
        "badge_text": "День медика",
        "icon": "🩺",
        "date_rule": "nth_weekday",
        "start_month": 6,
        "weekday": 6,
        "nth_week": 3,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "врач",
        "priority": 70,
    },
    {
        "slug": "teacher",
        "name": "С Днём учителя и наставника!",
        "badge_text": "День учителя",
        "icon": "🎓",
        "date_rule": "fixed",
        "start_month": 10,
        "start_day": 5,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "учебный центр, инструктор",
        "priority": 70,
    },
    {
        "slug": "safety_labor",
        "name": "С Днём охраны труда!",
        "badge_text": "День охраны труда",
        "icon": "🦺",
        "date_rule": "fixed",
        "start_month": 4,
        "start_day": 28,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "охраны труда",
        "priority": 70,
    },
    {
        "slug": "fire_safety",
        "name": "С Днём пожарной охраны!",
        "badge_text": "Пожарная охрана",
        "icon": "🔥",
        "date_rule": "fixed",
        "start_month": 4,
        "start_day": 30,
        "effect": "sparks",
        "intensity": "medium",
        "accent": "victory",
        "target_keywords": "пожарной безопасности",
        "priority": 70,
    },
    {
        "slug": "driver",
        "name": "С Днём автомобилиста!",
        "badge_text": "День автомобилиста",
        "icon": "🚚",
        "date_rule": "nth_weekday",
        "start_month": 10,
        "weekday": 6,
        "nth_week": -1,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "водитель, транспортная группа, наземного транспорта, экспедитор",
        "priority": 70,
    },
    {
        "slug": "fuel_gsm",
        "name": "С Днём работников нефтяной и топливной промышленности!",
        "badge_text": "День ГСМ",
        "icon": "⛽",
        "date_rule": "nth_weekday",
        "start_month": 9,
        "weekday": 6,
        "nth_week": 1,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "горюче-смазочных, гсм",
        "priority": 70,
    },
    {
        "slug": "dispatcher",
        "name": "С Днём авиадиспетчера!",
        "badge_text": "День авиадиспетчера",
        "icon": "🗼",
        "date_rule": "fixed",
        "start_month": 10,
        "start_day": 20,
        "effect": "stars",
        "intensity": "medium",
        "accent": "sky",
        "target_keywords": "диспетчер, производственно-диспетчерский",
        "priority": 70,
    },
    {
        "slug": "engineer",
        "name": "С Днём машиностроителя и инженеров!",
        "badge_text": "День инженера",
        "icon": "🛠",
        "date_rule": "nth_weekday",
        "start_month": 9,
        "weekday": 6,
        "nth_week": -1,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "инженер по эксплуатации, техник авиационный, инженерно-авиационная, участок технического обслуживания, слесарь",
        "priority": 70,
    },
    {
        "slug": "quality",
        "name": "С Днём качества!",
        "badge_text": "День качества",
        "icon": "✅",
        "date_rule": "nth_weekday",
        "start_month": 11,
        "weekday": 3,
        "nth_week": 2,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "качества, сертификации, мониторинга и контроля, лабораторных проверок",
        "priority": 70,
    },
    {
        "slug": "secretary",
        "name": "С Днём секретаря и делопроизводителя!",
        "badge_text": "День секретаря",
        "icon": "📁",
        "date_rule": "nth_weekday",
        "start_month": 9,
        "weekday": 4,
        "nth_week": 3,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "секретарь, делопроизводитель",
        "priority": 70,
    },
    {
        "slug": "logistics",
        "name": "С Днём логиста и служб обеспечения!",
        "badge_text": "День логиста",
        "icon": "📦",
        "date_rule": "fixed",
        "start_month": 1,
        "start_day": 10,
        "effect": "sparkles",
        "intensity": "medium",
        "accent": "pro",
        "target_keywords": "кладовщик, авиационно-технического обеспечения",
        "priority": 70,
    },
    {
        "slug": "pilot",
        "name": "С Днём пилотов и лётного состава!",
        "badge_text": "День пилота",
        "icon": "🧑‍✈️",
        "date_rule": "fixed",
        "start_month": 4,
        "start_day": 26,
        "effect": "stars",
        "intensity": "medium",
        "accent": "sky",
        "target_keywords": "пилот, командир воздушного судна, летный отряд, летная служба, бортмеханик, бортовой механик",
        "priority": 70,
    },
]


def _is_new_year_period(today: datetime.date) -> bool:
    return (today.month == 12 and today.day >= 15) or (today.month == 1 and today.day <= 14)


def _dict_matches_date(item: Dict[str, Any], ref_date: datetime.date) -> bool:
    rule = item.get("date_rule")
    md = (ref_date.month, ref_date.day)
    sm = item.get("start_month")
    sd = item.get("start_day")

    if rule == "fixed":
        return bool(sm and sd and md == (sm, sd))

    if rule == "range":
        em = item.get("end_month")
        ed = item.get("end_day")
        if not (sm and sd and em and ed):
            return False
        start_md = (sm, sd)
        end_md = (em, ed)
        if start_md <= end_md:
            return start_md <= md <= end_md
        return md >= start_md or md <= end_md

    if rule == "nth_weekday":
        wd = item.get("weekday")
        nw = item.get("nth_week")
        if not (sm and wd is not None and nw):
            return False
        if ref_date.month != sm or ref_date.weekday() != wd:
            return False
        last_day = calendar.monthrange(ref_date.year, sm)[1]
        if nw > 0:
            matches = [
                d for d in range(1, last_day + 1)
                if datetime.date(ref_date.year, sm, d).weekday() == wd
            ]
            return 0 < nw <= len(matches) and ref_date.day == matches[nw - 1]
        matches_rev = [
            d for d in range(last_day, 0, -1)
            if datetime.date(ref_date.year, sm, d).weekday() == wd
        ]
        idx = abs(nw) - 1
        return idx < len(matches_rev) and ref_date.day == matches_rev[idx]

    if rule == "day_of_year":
        doy = item.get("day_of_year_num")
        if not doy:
            return False
        return ref_date == (datetime.date(ref_date.year, 1, 1) + datetime.timedelta(days=doy - 1))

    return False


def _dict_matches_role(item: Dict[str, Any], role_blob: str) -> bool:
    raw = (item.get("target_keywords") or "").strip()
    if not raw:
        return True
    if not role_blob:
        return False
    return any(kw.strip().lower() in role_blob for kw in raw.split(",") if kw.strip())


def _item_to_context(item: Dict[str, Any], *, is_preview: bool = False, force_garland: bool = False) -> Dict[str, Any]:
    return {
        "key": item.get("slug") or item.get("key") or "holiday",
        "title": item.get("name") or item.get("title") or "С праздником!",
        "badge_text": item.get("badge_text") or "Праздник",
        "icon": item.get("icon") or "🎉",
        "effect": item.get("effect") or "sparkles",
        "intensity": item.get("intensity") or "medium",
        "accent": item.get("accent") or "sky",
        "has_garland": bool(item.get("has_garland") or force_garland),
        "has_victory_ribbon": bool(item.get("has_victory_ribbon")),
        "is_preview": is_preview,
    }


def _load_active_holidays() -> List[Dict[str, Any]]:
    cached = cache.get(CACHE_KEY)
    if isinstance(cached, list) and cached:
        return cached
    try:
        from administration_app.models import PortalHoliday

        rows = list(
            PortalHoliday.objects.filter(is_active=True)
            .order_by("-priority", "id")
            .values(
                "slug",
                "name",
                "badge_text",
                "icon",
                "date_rule",
                "start_month",
                "start_day",
                "end_month",
                "end_day",
                "weekday",
                "nth_week",
                "day_of_year_num",
                "effect",
                "intensity",
                "has_garland",
                "has_victory_ribbon",
                "accent",
                "target_keywords",
                "priority",
            )
        )
        if rows:
            cache.set(CACHE_KEY, rows, CACHE_TTL_SEC)
            return rows
    except Exception:
        pass
    return DEFAULT_HOLIDAYS_SEED


def _get_user_role_blob(user: Any) -> str:
    if not user or not getattr(user, "is_authenticated", False):
        return ""
    parts: List[str] = []
    try:
        wp = getattr(user, "user_work_profile", None)
        if wp:
            job = getattr(wp, "job", None)
            if job and getattr(job, "name", None):
                parts.append(str(job.name).lower())
            division = getattr(wp, "divisions", None)
            if division and getattr(division, "name", None):
                parts.append(str(division.name).lower())
    except Exception:
        return ""
    return " | ".join(parts)


def _birthday_context(*, is_preview: bool = False, force_garland: bool = False) -> Dict[str, Any]:
    return {
        "key": "birthday",
        "title": "С Днём рождения! Авиакомпания БАРКОЛ поздравляет вас!",
        "badge_text": "С Днём рождения!",
        "icon": "🎂",
        "effect": "confetti",
        "intensity": "medium",
        "accent": "birthday",
        "has_garland": force_garland,
        "has_victory_ribbon": False,
        "is_preview": is_preview,
    }


def _find_preview_holiday(preview_key: str) -> Optional[Dict[str, Any]]:
    pk = (preview_key or "").strip().lower()
    if not pk:
        return None
    if pk == "birthday":
        return _birthday_context(is_preview=True)
    try:
        from administration_app.models import PortalHoliday

        obj = PortalHoliday.objects.filter(slug=pk).first()
        if obj:
            return obj.to_context_dict(is_preview=True)
    except Exception:
        pass
    for item in DEFAULT_HOLIDAYS_SEED:
        if item.get("slug") == pk:
            return _item_to_context(item, is_preview=True)
    return None


def get_active_holiday_for_user(
    user: Any,
    today: Optional[datetime.date] = None,
    preview_key: str = "",
) -> Optional[Dict[str, Any]]:
    """Возвращает словарь активного праздника для пользователя или None в обычный день."""
    ref_date = today or datetime.date.today()

    if preview_key and user and getattr(user, "is_superuser", False):
        preview = _find_preview_holiday(preview_key)
        if preview:
            return preview

    holidays = _load_active_holidays()
    ny_garland = any(
        h.get("has_garland") and _dict_matches_date(h, ref_date)
        for h in holidays
    ) or _is_new_year_period(ref_date)

    # 1. Личный день рождения сотрудника — высший приоритет
    if user and getattr(user, "is_authenticated", False):
        bday = getattr(user, "birthday", None)
        if bday and getattr(bday, "month", None) == ref_date.month and getattr(bday, "day", None) == ref_date.day:
            return _birthday_context(is_preview=False, force_garland=ny_garland)

    # 2. Праздники из БД (или fallback) с учётом priority и должностей
    role_blob = _get_user_role_blob(user)
    matched: List[Dict[str, Any]] = [
        h for h in holidays
        if _dict_matches_date(h, ref_date) and _dict_matches_role(h, role_blob)
    ]
    if matched:
        matched.sort(key=lambda h: int(h.get("priority") or 0), reverse=True)
        top = matched[0]
        return _item_to_context(top, is_preview=False, force_garland=ny_garland)

    return None
