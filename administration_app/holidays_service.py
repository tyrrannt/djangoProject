# -*- coding: utf-8 -*-
"""Сервис корпоративных, авиационных и профессиональных праздников портала БАРКОЛ.

Автоматически определяет активный праздник по текущей дате и профилю сотрудника
(должность `job.name` и подразделение `divisions.name` из базы портала),
включая личный день рождения сотрудника и новогоднюю гирлянду со снегом.
"""

import calendar
import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple


def nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> datetime.date:
    """Возвращает n-й день недели в месяце (weekday: 0=Пн .. 6=Вс; n=-1 — последний)."""
    last_day = calendar.monthrange(year, month)[1]
    if n > 0:
        matches = [
            datetime.date(year, month, d)
            for d in range(1, last_day + 1)
            if datetime.date(year, month, d).weekday() == weekday
        ]
        return matches[n - 1]
    matches = [
        datetime.date(year, month, d)
        for d in range(last_day, 0, -1)
        if datetime.date(year, month, d).weekday() == weekday
    ]
    return matches[abs(n) - 1]


def day_of_year_date(year: int, day_num: int) -> datetime.date:
    """Возвращает дату по номеру дня в году (1..366), например 256 -> День программиста."""
    return datetime.date(year, 1, 1) + datetime.timedelta(days=day_num - 1)


def _is_new_year_period(today: datetime.date) -> bool:
    return (today.month == 12 and today.day >= 15) or (today.month == 1 and today.day <= 14)


def _make_holiday(
    key: str,
    title: str,
    badge_text: str,
    icon: str,
    effect: str = "none",
    accent: str = "sky",
    has_garland: bool = False,
    subtitle: str = "",
) -> Dict[str, Any]:
    return {
        "key": key,
        "title": title,
        "badge_text": badge_text,
        "icon": icon,
        "effect": effect,
        "accent": accent,
        "has_garland": has_garland,
        "subtitle": subtitle,
    }


# Профессиональные праздники, привязанные к реальным должностям и подразделениям БАРКОЛ.
# Каждая запись: (key, date_matcher, keywords_tuple, title, badge_text, icon)
_PROFESSIONAL_HOLIDAYS: List[Tuple[str, Callable[[datetime.date], bool], Tuple[str, ...], str, str, str]] = [
    (
        "programmer",
        lambda d: d == day_of_year_date(d.year, 256),
        ("программист", "информационн"),
        "С Днём программиста!",
        "День программиста",
        "💻",
    ),
    (
        "sysadmin",
        lambda d: d == nth_weekday_of_month(d.year, 7, 4, -1),
        (
            "системный администратор",
            "информационной безопасности",
            "информационным технологиям",
            "информационно-аналитический",
        ),
        "С Днём системного администратора!",
        "День сисадмина",
        "🖥",
    ),
    (
        "hr",
        lambda d: (d.month, d.day) in ((10, 12), (5, 24)),
        ("отдел кадров", "по кадрам", "компенсациям и льготам"),
        "С Днём кадрового работника!",
        "День кадровика",
        "📋",
    ),
    (
        "accountant",
        lambda d: (d.month, d.day) == (11, 21),
        ("бухгалтер", "бухгалтерия"),
        "С Днём бухгалтера!",
        "День бухгалтера",
        "🧮",
    ),
    (
        "economist",
        lambda d: (d.month, d.day) == (11, 11),
        ("экономист", "отдел планирования"),
        "С Днём экономиста!",
        "День экономиста",
        "📊",
    ),
    (
        "lawyer",
        lambda d: (d.month, d.day) == (12, 3),
        ("юрист", "юридическ"),
        "С Днём юриста!",
        "День юриста",
        "⚖️",
    ),
    (
        "medical",
        lambda d: d == nth_weekday_of_month(d.year, 6, 6, 3),
        ("врач",),
        "С Днём медицинского работника!",
        "День медика",
        "🩺",
    ),
    (
        "teacher",
        lambda d: (d.month, d.day) == (10, 5),
        ("учебный центр", "инструктор"),
        "С Днём учителя и наставника!",
        "День учителя",
        "🎓",
    ),
    (
        "safety_labor",
        lambda d: (d.month, d.day) == (4, 28),
        ("охраны труда",),
        "С Днём охраны труда!",
        "День охраны труда",
        "🦺",
    ),
    (
        "fire_safety",
        lambda d: (d.month, d.day) == (4, 30),
        ("пожарной безопасности",),
        "С Днём пожарной охраны!",
        "Пожарная охрана",
        "🔥",
    ),
    (
        "driver",
        lambda d: d == nth_weekday_of_month(d.year, 10, 6, -1),
        ("водитель", "транспортная группа", "наземного транспорта", "экспедитор"),
        "С Днём автомобилиста!",
        "День автомобилиста",
        "🚚",
    ),
    (
        "fuel_gsm",
        lambda d: d == nth_weekday_of_month(d.year, 9, 6, 1),
        ("горюче-смазочных", "гсм"),
        "С Днём работников нефтяной и топливной промышленности!",
        "День ГСМ",
        "⛽",
    ),
    (
        "dispatcher",
        lambda d: (d.month, d.day) == (10, 20),
        ("диспетчер", "производственно-диспетчерский"),
        "С Днём авиадиспетчера!",
        "День авиадиспетчера",
        "🗼",
    ),
    (
        "engineer",
        lambda d: d == nth_weekday_of_month(d.year, 9, 6, -1),
        (
            "инженер по эксплуатации",
            "техник авиационный",
            "инженерно-авиационная",
            "участок технического обслуживания",
            "слесарь",
        ),
        "С Днём машиностроителя и инженеров!",
        "День инженера",
        "🛠",
    ),
    (
        "quality",
        lambda d: d == nth_weekday_of_month(d.year, 11, 3, 2),
        ("качества", "сертификации", "мониторинга и контроля", "лабораторных проверок"),
        "С Днём качества!",
        "День качества",
        "✅",
    ),
    (
        "secretary",
        lambda d: d == nth_weekday_of_month(d.year, 9, 4, 3),
        ("секретарь", "делопроизводитель"),
        "С Днём секретаря и делопроизводителя!",
        "День секретаря",
        "📁",
    ),
    (
        "logistics",
        lambda d: (d.month, d.day) == (1, 10),
        ("кладовщик", "авиационно-технического обеспечения"),
        "С Днём логиста и служб обеспечения!",
        "День логиста",
        "📦",
    ),
    (
        "pilot",
        lambda d: (d.month, d.day) == (4, 26),
        (
            "пилот",
            "командир воздушного судна",
            "летный отряд",
            "летная служба",
            "бортмеханик",
            "бортовой механик",
        ),
        "С Днём пилотов и лётного состава!",
        "День пилота",
        "🧑‍✈️",
    ),
]


def _get_general_holiday(today: datetime.date) -> Optional[Dict[str, Any]]:
    md = (today.month, today.day)
    if _is_new_year_period(today):
        return _make_holiday(
            key="new_year",
            title="С Новым годом и Рождеством!",
            badge_text="С Новым годом!",
            icon="🎄",
            effect="new_year",
            accent="new_year",
            has_garland=True,
        )
    if md == (2, 9):
        return _make_holiday(
            key="civil_aviation",
            title="С Днём работника гражданской авиации!",
            badge_text="День ГА",
            icon="✈️",
            effect="none",
            accent="sky",
        )
    if md == (2, 23):
        return _make_holiday(
            key="defender_day",
            title="С Днём защитника Отечества!",
            badge_text="23 Февраля",
            icon="🛡",
            effect="none",
            accent="navy",
        )
    if md == (3, 8):
        return _make_holiday(
            key="womens_day",
            title="С Международным женским днём 8 Марта!",
            badge_text="С 8 Марта!",
            icon="🌷",
            effect="petals",
            accent="rose",
        )
    if md in ((5, 8), (5, 9), (5, 10)):
        return _make_holiday(
            key="victory_day",
            title="С Днём Победы!",
            badge_text="9 Мая",
            icon="🎖",
            effect="ribbon_victory",
            accent="victory",
        )
    if md == (6, 12):
        return _make_holiday(
            key="russia_day",
            title="С Днём России!",
            badge_text="День России",
            icon="🇷🇺",
            effect="none",
            accent="sky",
        )
    if today == nth_weekday_of_month(today.year, 8, 6, 3):
        return _make_holiday(
            key="air_fleet_day",
            title="С Днём Воздушного Флота России!",
            badge_text="День ВФ",
            icon="✈️",
            effect="none",
            accent="sky",
        )
    if md == (11, 4):
        return _make_holiday(
            key="unity_day",
            title="С Днём народного единства!",
            badge_text="4 Ноября",
            icon="🤝",
            effect="none",
            accent="navy",
        )
    if md == (12, 7):
        return _make_holiday(
            key="icao_day",
            title="Международный день гражданской авиации (ICAO)",
            badge_text="День ICAO",
            icon="🚁",
            effect="none",
            accent="sky",
        )
    return None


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


def _get_professional_holiday(user: Any, today: datetime.date) -> Optional[Dict[str, Any]]:
    role_blob = _get_user_role_blob(user)
    if not role_blob:
        return None
    ny = _is_new_year_period(today)
    for key, date_matcher, keywords, title, badge_text, icon in _PROFESSIONAL_HOLIDAYS:
        if date_matcher(today) and any(kw in role_blob for kw in keywords):
            return _make_holiday(
                key=key,
                title=title,
                badge_text=badge_text,
                icon=icon,
                effect="new_year" if ny else "none",
                accent="pro",
                has_garland=ny,
            )
    return None


def _get_preview_holiday(preview_key: str) -> Optional[Dict[str, Any]]:
    pk = (preview_key or "").strip().lower()
    if not pk:
        return None
    if pk == "new_year":
        return _make_holiday(
            "new_year", "С Новым годом и Рождеством!", "С Новым годом!", "🎄",
            effect="new_year", accent="new_year", has_garland=True,
        )
    if pk == "birthday":
        return _make_holiday(
            "birthday", "С Днём рождения!", "С Днём рождения!", "🎂",
            effect="confetti", accent="birthday", has_garland=False,
            subtitle="Авиакомпания БАРКОЛ поздравляет вас!",
        )
    if pk == "civil_aviation":
        return _make_holiday(
            "civil_aviation", "С Днём работника гражданской авиации!", "День ГА", "✈️",
            effect="none", accent="sky",
        )
    if pk == "womens_day":
        return _make_holiday(
            "womens_day", "С Международным женским днём 8 Марта!", "С 8 Марта!", "🌷",
            effect="petals", accent="rose",
        )
    if pk == "victory_day":
        return _make_holiday(
            "victory_day", "С Днём Победы!", "9 Мая", "🎖",
            effect="ribbon_victory", accent="victory",
        )
    if pk == "defender_day":
        return _make_holiday(
            "defender_day", "С Днём защитника Отечества!", "23 Февраля", "🛡",
            effect="none", accent="navy",
        )
    for key, _matcher, _kws, title, badge_text, icon in _PROFESSIONAL_HOLIDAYS:
        if pk == key:
            return _make_holiday(key, title, badge_text, icon, effect="none", accent="pro")
    return None


def get_active_holiday_for_user(
    user: Any,
    today: Optional[datetime.date] = None,
    preview_key: str = "",
) -> Optional[Dict[str, Any]]:
    """Возвращает словарь активного праздника для пользователя или None в обычный день."""
    ref_date = today or datetime.date.today()

    if preview_key and user and getattr(user, "is_superuser", False):
        preview = _get_preview_holiday(preview_key)
        if preview:
            return preview

    ny = _is_new_year_period(ref_date)

    # 1. Личный день рождения сотрудника
    if user and getattr(user, "is_authenticated", False):
        bday = getattr(user, "birthday", None)
        if bday and getattr(bday, "month", None) == ref_date.month and getattr(bday, "day", None) == ref_date.day:
            return _make_holiday(
                key="birthday",
                title="С Днём рождения! Авиакомпания БАРКОЛ поздравляет вас!",
                badge_text="С Днём рождения!",
                icon="🎂",
                effect="confetti",
                accent="birthday",
                has_garland=ny,
                subtitle="Авиакомпания БАРКОЛ поздравляет вас!",
            )

    # 2. Профессиональный праздник по должности/подразделению
    pro = _get_professional_holiday(user, ref_date)
    if pro:
        return pro

    # 3. Общий праздник портала
    return _get_general_holiday(ref_date)
