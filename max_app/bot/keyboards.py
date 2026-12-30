# -*- coding: utf-8 -*-
"""Клавиатуры (inline_keyboard) для корпоративного MAX-бота «БАРКОЛ»."""

from typing import Any, Dict, List, Optional

Btn = Dict[str, Any]
Rows = List[List[Btn]]


def _cb(text: str, payload: str) -> Btn:
    return {"text": text, "payload": payload}


def _url(text: str, url: str) -> Btn:
    return {"text": text, "url": url}


def _request_contact(text: str) -> Btn:
    return {"type": "request_contact", "text": text}


def unauth_bind_kb() -> Rows:
    return [
        [_request_contact("📱 Подтвердить по номеру телефона")],
        [_url("🌐 Открыть портал БАРКОЛ", "https://corp.barkol.ru")],
    ]


def main_menu_kb(channel_url: str = "") -> Rows:
    bottom_row: List[Btn] = (
        [_url("📢 Канал БАРКОЛ", channel_url), _url("🌐 Портал", "https://corp.barkol.ru")]
        if channel_url
        else [_url("🌐 Корпоративный портал", "https://corp.barkol.ru")]
    )
    return [
        [_cb("📋 Задачи", "tasks:tab:assigned:1"), _cb("📄 Записки (СЗ)", "memos:open")],
        [_cb("📂 СЭД", "docflow_list"), _cb("👥 Коллеги", "contacts:menu")],
        [_cb("✈ Лётный план", "flight:menu"), _cb("🎂 Дни рождения", "bday:today:1")],
        [_cb("⚙ Профиль", "profile:main")],
        bottom_row,
    ]


def back_to_menu_kb() -> Rows:
    return [[_cb("🏠 Главное меню", "menu")]]


# --- СЭД (электронный документооборот) ---
def docflow_list_kb(items: List[Dict[str, Any]], portal_url: str = "https://corp.barkol.ru") -> Rows:
    rows: Rows = []
    for item in items:
        prefix = "👁️ " if item.get("is_acquaintance") else "📂 "
        label = f"{prefix}{item['reg_number']} — {str(item.get('title') or '')[:28]}"
        rows.append([_cb(label, f"docflow_view:{item['id']}")])
    rows.append([_url("🌐 Открыть реестр СЭД", f"{portal_url.rstrip('/')}/logistics/docflow/")])
    rows.append([_cb("🏠 Главное меню", "menu")])
    return rows


def docflow_card_kb(card: Dict[str, Any]) -> Rows:
    rows: Rows = []
    if card.get("can_act"):
        if card.get("is_acquaintance"):
            rows.append([_cb("👁️ Ознакомлен (ПЭП)", f"docflow_ack:{card['id']}")])
        else:
            rows.append([
                _cb("✅ Согласовать (ПЭП)", f"docflow_ok:{card['id']}"),
                _cb("↩ На доработку", f"docflow_rw:{card['id']}"),
            ])
    rows.append([_url("🌐 Открыть на портале", card["url"])])
    rows.append([_cb("⬅ К списку СЭД", "docflow_list")])
    return rows


# --- Задачи ---
def tasks_list_kb(items: List[Dict[str, Any]], tab: str, page: int, total_pages: int) -> Rows:
    rows: Rows = [
        [
            _cb("● Мои" if tab == "assigned" else "Мои", "tasks:tab:assigned:1"),
            _cb("● Я поставил" if tab == "created" else "Я поставил", "tasks:tab:created:1"),
        ]
    ]
    for t in items:
        mark = "⚠️ " if t.get("is_overdue") else "▫️ "
        title = str(t.get("title") or "Задача")[:36]
        rows.append([_cb(f"{mark}{title}", f"tasks:view:{t['id']}:{tab}:{page}")])

    nav: List[Btn] = []
    if page > 1:
        nav.append(_cb("⬅ Пред.", f"tasks:tab:{tab}:{page - 1}"))
    if total_pages > 1:
        nav.append(_cb(f"{page}/{total_pages}", f"tasks:tab:{tab}:{page}"))
    if page < total_pages:
        nav.append(_cb("След. ➡", f"tasks:tab:{tab}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([_cb("🏠 Главное меню", "menu")])
    return rows


def task_card_kb(details: Dict[str, Any], tab: str, page: int) -> Rows:
    rows: Rows = []
    tid = details["id"]
    actions = details.get("allowed_actions") or []
    action_row: List[Btn] = []
    if "take" in actions:
        action_row.append(_cb("▶ В работу", f"tasks:act:{tid}:take:{tab}:{page}"))
    if "review" in actions:
        action_row.append(_cb("📤 На проверку", f"tasks:act:{tid}:review:{tab}:{page}"))
    if "complete" in actions:
        action_row.append(_cb("✅ Завершить", f"tasks:act:{tid}:complete:{tab}:{page}"))
    if "return" in actions:
        action_row.append(_cb("↩ Вернуть", f"tasks:act:{tid}:return:{tab}:{page}"))
    if action_row:
        rows.append(action_row[:2])
        if len(action_row) > 2:
            rows.append(action_row[2:])
    rows.append([_url("🌐 Открыть на портале", f"https://corp.barkol.ru/tasks/{tid}/")])
    rows.append([_cb("⬅ К списку задач", f"tasks:tab:{tab}:{page}"), _cb("🏠 Меню", "menu")])
    return rows


# --- Служебные записки ---
def memos_list_kb(
    items: List[Dict[str, Any]],
    tab: str,
    page: int,
    total_pages: int,
    can_approve_tab: bool,
) -> Rows:
    tabs_row: List[Btn] = []
    if can_approve_tab:
        tabs_row.append(_cb("● На соглас." if tab == "approval" else "На соглас.", "memos:tab:approval:1"))
    tabs_row.append(_cb("● Мои СЗ" if tab == "mine" else "Мои СЗ", "memos:tab:mine:1"))
    tabs_row.append(_cb("Архив", "memo_arch:years"))
    rows: Rows = [tabs_row]

    for m in items:
        label = str(m.get("button_label") or m.get("title") or f"СЗ #{m.get('id')}")[:42]
        rows.append([_cb(label, f"memos:view:{m['id']}:{tab}:{page}")])

    nav: List[Btn] = []
    if page > 1:
        nav.append(_cb("⬅ Пред.", f"memos:tab:{tab}:{page - 1}"))
    if total_pages > 1:
        nav.append(_cb(f"{page}/{total_pages}", f"memos:tab:{tab}:{page}"))
    if page < total_pages:
        nav.append(_cb("След. ➡", f"memos:tab:{tab}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([_cb("🏠 Главное меню", "menu")])
    return rows


def memo_archive_years_kb(years: List[Dict[str, int]], can_approve_tab: bool) -> Rows:
    tabs_row: List[Btn] = []
    if can_approve_tab:
        tabs_row.append(_cb("На соглас.", "memos:tab:approval:1"))
    tabs_row.append(_cb("Мои СЗ", "memos:tab:mine:1"))
    tabs_row.append(_cb("● Архив", "memo_arch:years"))
    rows: Rows = [tabs_row]
    row: List[Btn] = []
    for y in years:
        row.append(_cb(f"{y['year']} ({y['count']})", f"memo_arch:y:{y['year']}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_cb("🏠 Главное меню", "menu")])
    return rows


def memo_archive_months_kb(year: int, months: List[Dict[str, Any]]) -> Rows:
    rows: Rows = []
    row: List[Btn] = []
    for m in months:
        row.append(_cb(f"{m['label']} ({m['count']})", f"memo_arch:m:{year}:{m['month']}:1"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_cb("⬅ К годам", "memo_arch:years"), _cb("🏠 Меню", "menu")])
    return rows


def memo_archive_list_kb(items: List[Dict[str, Any]], year: int, month: int, page: int, total_pages: int) -> Rows:
    rows: Rows = []
    for m in items:
        label = str(m.get("button_label") or f"СЗ #{m.get('id')}")[:42]
        rows.append([_cb(label, f"memos:view:{m['id']}:arch_{year}_{month}:{page}")])
    nav: List[Btn] = []
    if page > 1:
        nav.append(_cb("⬅ Пред.", f"memo_arch:m:{year}:{month}:{page - 1}"))
    if total_pages > 1:
        nav.append(_cb(f"{page}/{total_pages}", f"memo_arch:m:{year}:{month}:{page}"))
    if page < total_pages:
        nav.append(_cb("След. ➡", f"memo_arch:m:{year}:{month}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([_cb(f"⬅ {year}", f"memo_arch:y:{year}"), _cb("🏠 Меню", "menu")])
    return rows


def memo_card_kb(card: Dict[str, Any], back_payload: str) -> Rows:
    rows: Rows = []
    pid = card["id"]
    if card.get("can_approve"):
        rows.append([
            _cb("✅ Согласовать", f"memo_act:ok:{pid}:{back_payload}"),
            _cb("❌ Отклонить", f"memo_act:no:{pid}:{back_payload}"),
        ])
    rows.append([_url("🌐 Открыть на портале", f"https://corp.barkol.ru/hr/bpmemo/{pid}/update/")])
    rows.append([_cb("⬅ Назад", back_payload), _cb("🏠 Меню", "menu")])
    return rows


# --- Справочник коллег ---
def contacts_menu_kb() -> Rows:
    return [
        [_cb("🔍 Поиск сотрудника", "contacts:search")],
        [_cb("🏢 По подразделениям", "contacts:divs:1")],
        [_cb("🏠 Главное меню", "menu")],
    ]


def contacts_divisions_kb(divs: List[Dict[str, Any]], page: int, total_pages: int) -> Rows:
    rows: Rows = []
    for d in divs:
        name = str(d.get("name") or "")[:36]
        cnt = d.get("emp_count", d.get("count", 0))
        rows.append([_cb(f"{name} ({cnt})", f"contacts:div:{d['id']}:1")])
    nav: List[Btn] = []
    if page > 1:
        nav.append(_cb("⬅ Пред.", f"contacts:divs:{page - 1}"))
    if total_pages > 1:
        nav.append(_cb(f"{page}/{total_pages}", f"contacts:divs:{page}"))
    if page < total_pages:
        nav.append(_cb("След. ➡", f"contacts:divs:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([_cb("⬅ Справочник", "contacts:menu"), _cb("🏠 Меню", "menu")])
    return rows


def contacts_list_kb(items: List[Dict[str, Any]], back_token: str, nav_prefix: str, page: int, total_pages: int) -> Rows:
    rows: Rows = []
    for emp in items:
        short_fio = emp.get("short_name") or emp.get("short_fio") or emp.get("title") or "Сотрудник"
        ext = emp.get("internal_phone") or emp.get("ext_phone") or ""
        label = f"👤 {short_fio} - вн. {ext}" if ext else f"👤 {short_fio}"
        rows.append([_cb(label[:44], f"contacts:view:{emp['id']}:{back_token}")])
    nav: List[Btn] = []
    if page > 1:
        nav.append(_cb("⬅ Пред.", f"{nav_prefix}:{page - 1}"))
    if total_pages > 1:
        nav.append(_cb(f"{page}/{total_pages}", f"{nav_prefix}:{page}"))
    if page < total_pages:
        nav.append(_cb("След. ➡", f"{nav_prefix}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([_cb("⬅ Справочник", "contacts:menu"), _cb("🏠 Меню", "menu")])
    return rows


def contact_card_kb(back_payload: str) -> Rows:
    return [
        [_cb("⬅ Назад", back_payload), _cb("🔍 Новый поиск", "contacts:search")],
        [_cb("🏠 Главное меню", "menu")],
    ]


# --- Дни рождения ---
def birthdays_kb(tab: str, page: int, total_pages: int) -> Rows:
    rows: Rows = [
        [
            _cb("● Сегодня" if tab == "today" else "Сегодня", "bday:today:1"),
            _cb("● 7 дней" if tab == "week" else "7 дней", "bday:week:1"),
            _cb("● Месяц" if tab == "month" else "Месяц", "bday:month:1"),
        ]
    ]
    nav: List[Btn] = []
    if page > 1:
        nav.append(_cb("⬅ Пред.", f"bday:{tab}:{page - 1}"))
    if total_pages > 1:
        nav.append(_cb(f"{page}/{total_pages}", f"bday:{tab}:{page}"))
    if page < total_pages:
        nav.append(_cb("След. ➡", f"bday:{tab}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([_cb("🏠 Главное меню", "menu")])
    return rows


# --- Лётный план / МПД / Метео ---
def flight_menu_kb(can_overview: bool) -> Rows:
    rows: Rows = [
        [_cb("🗓 Мои назначения", "flight:tab:assign:1")],
        [_cb("🌤 Метео / Погода", "flight:weather:1")],
        [_cb("🩺 Мои проверки / ЛПК", "flight:tab:checks:1")],
    ]
    if can_overview:
        rows.append([_cb("📍 Обзор МПД", "flight:mpds:1")])
    rows.append([_cb("🏠 Главное меню", "menu")])
    return rows


def flight_paged_back_kb(prefix: str, page: int, total_pages: int) -> Rows:
    rows: Rows = []
    nav: List[Btn] = []
    if page > 1:
        nav.append(_cb("⬅ Пред.", f"{prefix}:{page - 1}"))
    if total_pages > 1:
        nav.append(_cb(f"{page}/{total_pages}", f"{prefix}:{page}"))
    if page < total_pages:
        nav.append(_cb("След. ➡", f"{prefix}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([_cb("⬅ Лётный план", "flight:menu"), _cb("🏠 Меню", "menu")])
    return rows


def flight_weather_mpds_kb(mpds: List[Dict[str, Any]], page: int, total_pages: int) -> Rows:
    rows: Rows = [[_cb("⌨ Ввести код ICAO", "flight:w_icao")]]
    for m in mpds:
        label = str(m.get("label") or m.get("name") or f"МПД #{m['id']}")[:40]
        rows.append([_cb(label, f"flight:w_mpd:{m['id']}")])
    nav: List[Btn] = []
    if page > 1:
        nav.append(_cb("⬅ Пред.", f"flight:weather:{page - 1}"))
    if total_pages > 1:
        nav.append(_cb(f"{page}/{total_pages}", f"flight:weather:{page}"))
    if page < total_pages:
        nav.append(_cb("След. ➡", f"flight:weather:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([_cb("⬅ Лётный план", "flight:menu"), _cb("🏠 Меню", "menu")])
    return rows


def flight_mpds_overview_kb(mpds: List[Dict[str, Any]], page: int, total_pages: int) -> Rows:
    rows: Rows = []
    for m in mpds:
        label = str(m.get("label") or m.get("name") or f"МПД #{m['id']}")[:40]
        rows.append([_cb(label, f"flight:mpd_view:{m['id']}")])
    nav: List[Btn] = []
    if page > 1:
        nav.append(_cb("⬅ Пред.", f"flight:mpds:{page - 1}"))
    if total_pages > 1:
        nav.append(_cb(f"{page}/{total_pages}", f"flight:mpds:{page}"))
    if page < total_pages:
        nav.append(_cb("След. ➡", f"flight:mpds:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([_cb("⬅ Лётный план", "flight:menu"), _cb("🏠 Меню", "menu")])
    return rows


# --- Профиль ---
def profile_kb(channel_url: str = "") -> Rows:
    rows: Rows = []
    if channel_url:
        rows.append([_url("📢 Канал БАРКОЛ", channel_url)])
    rows.extend([
        [_cb("🔔 Настройки уведомлений", "profile:notifs")],
        [_cb("🔓 Отвязать аккаунт MAX", "profile:unlink_ask")],
        [_cb("🏠 Главное меню", "menu")],
    ])
    return rows


def profile_notifs_kb(chat_obj: Any) -> Rows:
    def _lbl(title: str, active: bool) -> str:
        return f"{'✅' if active else '❌'} {title}"

    n_tasks = bool(getattr(chat_obj, "notify_tasks", True)) if chat_obj else True
    n_memos = bool(getattr(chat_obj, "notify_memos", True)) if chat_obj else True
    n_bdays = bool(getattr(chat_obj, "notify_birthdays", True)) if chat_obj else True
    return [
        [_cb(_lbl("Задачи и поручения", n_tasks), "profile:toggle:tasks")],
        [_cb(_lbl("Служебные записки", n_memos), "profile:toggle:memos")],
        [_cb(_lbl("Дни рождения", n_bdays), "profile:toggle:birthdays")],
        [_cb("⬅ Назад в профиль", "profile:main")],
    ]


def profile_unlink_kb() -> Rows:
    return [
        [_cb("❗ Да, отвязать", "profile:unlink_ok"), _cb("Отмена", "profile:main")],
    ]


# --- AI ---
def ai_voice_kb() -> Rows:
    return [
        [_cb("✅ Сформировать задачу", "ai:voice_task"), _cb("❌ Закрыть", "ai:close")],
    ]


def ai_task_confirm_kb() -> Rows:
    return [
        [_cb("🚀 Создать задачу", "ai:task_confirm"), _cb("❌ Закрыть", "ai:close")],
    ]


def ai_vision_kb() -> Rows:
    return [
        [_cb("📊 Таблица", "ai:vis:table"), _cb("📝 Текст", "ai:vis:ocr")],
        [_cb("📌 Кратко", "ai:vis:summary"), _cb("❌ Закрыть", "ai:close")],
    ]
