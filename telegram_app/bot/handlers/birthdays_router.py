# -*- coding: utf-8 -*-
"""Обработчик команды /birthdays и раздела «Дни рождения» Telegram-бота (aiogram 3.31.0).

В соответствии с политикой приватности (Вариант 1) отображаются только день и месяц
рождения без года рождения и возраста.
"""

import datetime
import html
import logging
from typing import Any, Dict, List, Optional, Tuple

from aiogram import F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from asgiref.sync import sync_to_async
from django.db.models import Q
from django.utils import timezone

from customers_app.models import DataBaseUser
from ..keyboards import get_birthdays_keyboard, get_main_menu

logger = logging.getLogger(__name__)

router = Router(name="birthdays_router")

MONTH_NAMES_GEN = {
    1: "января",
    2: "февраля",
    3: "марта",
    4: "апреля",
    5: "мая",
    6: "июня",
    7: "июля",
    8: "августа",
    9: "сентября",
    10: "октября",
    11: "ноября",
    12: "декабря",
}

MONTH_NAMES_NOM = {
    1: "январь",
    2: "февраль",
    3: "март",
    4: "апрель",
    5: "май",
    6: "июнь",
    7: "июль",
    8: "август",
    9: "сентябрь",
    10: "октябрь",
    11: "ноябрь",
    12: "декабрь",
}


@sync_to_async
def get_viewer_by_chat_id(chat_id: int) -> Optional[DataBaseUser]:
    """Получает активного пользователя портала по Telegram chat_id."""
    return DataBaseUser.objects.filter(telegram_id=str(chat_id), is_active=True).first()


@sync_to_async
def fetch_birthdays_data(
    tab: str = "today",
    page: int = 1,
    per_page: int = 10,
    today: Optional[datetime.date] = None,
) -> Tuple[List[Dict[str, Any]], int, int, int]:
    """Возвращает страницу именинников без года рождения и возраста.

    Args:
        tab: Вкладка ('today', 'week', 'month').
        page: Номер страницы (1-based).
        per_page: Количество записей на страницу.
        today: Дата отсчёта (по умолчанию локальная текущая дата).

    Returns:
        Tuple[List[Dict[str, Any]], int, int, int]: (список, page, total_pages, total_count).
    """
    ref_date = today or timezone.localdate()
    norm_tab = tab if tab in ("today", "week", "month") else "today"

    base_qs = (
        DataBaseUser.objects.filter(is_active=True, is_ppa=False, birthday__isnull=False)
        .exclude(username="proxmox")
        .select_related("user_work_profile__job", "user_work_profile__divisions")
    )

    if norm_tab == "today":
        users = list(
            base_qs.filter(birthday__month=ref_date.month, birthday__day=ref_date.day).order_by("title")
        )
        ordered = [(0, u) for u in users]
    elif norm_tab == "week":
        day_order: Dict[Tuple[int, int], int] = {}
        cond = Q()
        for offset in range(7):
            d = ref_date + datetime.timedelta(days=offset)
            key = (d.month, d.day)
            day_order[key] = offset
            cond |= Q(birthday__month=d.month, birthday__day=d.day)
        users = list(base_qs.filter(cond))
        ordered = [
            (day_order.get((u.birthday.month, u.birthday.day), 99), u)
            for u in users
            if u.birthday
        ]
        ordered.sort(key=lambda pair: (pair[0], (pair[1].title or "").lower()))
    else:  # month
        users = list(base_qs.filter(birthday__month=ref_date.month).order_by("birthday__day", "title"))
        ordered = [(u.birthday.day if u.birthday else 99, u) for u in users]

    total_count = len(ordered)
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    safe_page = min(max(1, page), total_pages)
    start = (safe_page - 1) * per_page

    items: List[Dict[str, Any]] = []
    for _sort_key, u in ordered[start : start + per_page]:
        if not u.birthday:
            continue
        wp = getattr(u, "user_work_profile", None)
        b_day = u.birthday.day
        b_month = u.birthday.month
        items.append(
            {
                "id": u.id,
                "title": u.title or u.username,
                "day": b_day,
                "month": b_month,
                "date_label": f"{b_day} {MONTH_NAMES_GEN.get(b_month, '')}".strip(),
                "is_today": (b_day == ref_date.day and b_month == ref_date.month),
                "job": wp.job.name if (wp and wp.job) else "",
                "division": wp.divisions.name if (wp and wp.divisions) else "",
            }
        )

    return items, safe_page, total_pages, total_count


def format_birthdays_text(
    items: List[Dict[str, Any]],
    tab: str = "today",
    page: int = 1,
    total_pages: int = 1,
    total_count: int = 0,
    today: Optional[datetime.date] = None,
) -> str:
    """Форматирует список дней рождения в HTML с группировкой по дате (без года и возраста)."""
    ref_date = today or timezone.localdate()
    norm_tab = tab if tab in ("today", "week", "month") else "today"

    if norm_tab == "today":
        header = f"🎂 <b>Дни рождения сегодня ({ref_date.day} {MONTH_NAMES_GEN[ref_date.month]})</b>"
        empty_text = "Сегодня именинников нет."
    elif norm_tab == "week":
        header = "🎂 <b>Дни рождения в ближайшие 7 дней</b>"
        empty_text = "В ближайшие 7 дней именинников нет."
    else:
        header = f"🎂 <b>Дни рождения в месяце: {MONTH_NAMES_NOM[ref_date.month]}</b>"
        empty_text = "В этом месяце именинников нет."

    if not items:
        return f"{header}\n\n{empty_text}"

    # Группируем именинников по дате (месяц, день) с сохранением порядка
    grouped: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for item in items:
        key = (int(item.get("month") or 0), int(item.get("day") or 0))
        if key not in grouped:
            grouped[key] = {
                "date_label": item.get("date_label") or "",
                "is_today": bool(item.get("is_today")),
                "people": [],
            }
        grouped[key]["people"].append(item)

    lines = [header, f"Всего: <b>{total_count}</b>"]
    for group in grouped.values():
        date_label = html.escape(group["date_label"])
        if group["is_today"]:
            date_header = f"\n📅 <b>{date_label}</b> · 🎉 <b>Сегодня!</b>"
        else:
            date_header = f"\n📅 <b>{date_label}</b>"
        lines.append(date_header)

        person_blocks: List[str] = []
        for person in group["people"]:
            title = html.escape(person.get("title") or "")
            p_lines = [f"👤 <b>{title}</b>"]
            if person.get("job"):
                p_lines.append(f"💼 {html.escape(person['job'])}")
            if person.get("division"):
                p_lines.append(f"🏢 {html.escape(person['division'])}")
            person_blocks.append("\n".join(p_lines))

        joined_blocks = "\n\n".join(person_blocks)
        lines.append(f"<blockquote>{joined_blocks}</blockquote>")

    if total_pages > 1:
        lines.append("")
        lines.append(f"<i>Страница {page} из {total_pages}</i>")

    return "\n".join(lines)


async def handle_birthdays_command(
    message: types.Message,
    state: Optional[FSMContext] = None,
) -> None:
    """Точка входа в раздел дней рождения (/birthdays и кнопка меню)."""
    if state is not None:
        await state.clear()

    viewer = await get_viewer_by_chat_id(message.chat.id)
    if not viewer:
        await message.answer(
            "🔒 <b>Доступ ограничен</b>\n\n"
            "Календарь дней рождения доступен только привязанным сотрудникам компании.",
            reply_markup=get_main_menu(is_authenticated=False),
            parse_mode="HTML",
        )
        return

    today = timezone.localdate()
    items, safe_page, total_pages, total_count = await fetch_birthdays_data(
        tab="today",
        page=1,
        today=today,
    )
    await message.answer(
        format_birthdays_text(items, tab="today", page=safe_page, total_pages=total_pages, total_count=total_count, today=today),
        reply_markup=get_birthdays_keyboard(active_tab="today", page=safe_page, total_pages=total_pages),
        parse_mode="HTML",
    )


@router.message(Command("birthdays"))
async def cmd_birthdays(message: types.Message, state: FSMContext) -> None:
    """Обрабатывает команду /birthdays."""
    await handle_birthdays_command(message, state=state)


@router.callback_query(F.data.startswith("bday_tab:"))
async def cb_birthdays_tab(callback: types.CallbackQuery, state: FSMContext) -> None:
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await state.clear()
        await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
        return

    parts = (callback.data or "").split(":")
    tab = parts[1] if len(parts) > 1 else "today"
    try:
        page = int(parts[2]) if len(parts) > 2 else 1
    except ValueError:
        page = 1

    today = timezone.localdate()
    items, safe_page, total_pages, total_count = await fetch_birthdays_data(
        tab=tab,
        page=page,
        today=today,
    )
    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            format_birthdays_text(items, tab=tab, page=safe_page, total_pages=total_pages, total_count=total_count, today=today),
            reply_markup=get_birthdays_keyboard(active_tab=tab, page=safe_page, total_pages=total_pages),
            parse_mode="HTML",
        )
