# -*- coding: utf-8 -*-
"""Обработчик команды /contacts и раздела «Справочник коллег» Telegram-бота (aiogram 3.31.0).

Реализует двухуровневую модель доступа (Вариант 1):
- Все авторизованные сотрудники видят рабочие контакты: ФИО, должность, подразделение,
  корпоративный email и внутренний телефон.
- Сотрудники с правом `customers_app.change_databaseuser` (или `is_staff` / `is_superuser`)
  дополнительно видят личный мобильный телефон и ссылку на карточку сотрудника на портале.
- Поля даты рождения, адреса и табельного номера в справочнике не отображаются.
"""

import html
import logging
from typing import Any, Dict, List, Optional, Tuple, Union

from aiogram import F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from asgiref.sync import sync_to_async
from django.db.models import Count, Q

from customers_app.models import DataBaseUser, Division
from ..keyboards import (
    get_contact_card_keyboard,
    get_contacts_divisions_keyboard,
    get_contacts_list_keyboard,
    get_contacts_menu_keyboard,
    get_main_menu,
)

logger = logging.getLogger(__name__)

router = Router(name="contacts_router")

MAIN_MENU_TRIGGERS = {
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


class ContactsStates(StatesGroup):
    """Состояния FSM для текстового поиска в справочнике коллег."""

    waiting_query = State()


def can_view_personal_contacts(viewer: Optional[DataBaseUser]) -> bool:
    """Проверяет право на просмотр личных контактов и ссылки на карточку портала.

    Args:
        viewer: Авторизованный пользователь DataBaseUser.

    Returns:
        bool: True для superuser, is_staff или пользователей с `customers_app.change_databaseuser`.
    """
    return bool(
        viewer
        and (
            viewer.is_superuser
            or viewer.is_staff
            or viewer.has_perm("customers_app.change_databaseuser")
        )
    )


def _base_employees_qs():
    """Возвращает базовый QuerySet активных сотрудников (без терминалов МПД и proxmox)."""
    return (
        DataBaseUser.objects.filter(is_active=True, is_ppa=False)
        .exclude(username="proxmox")
        .select_related("user_work_profile__job", "user_work_profile__divisions")
    )


def format_short_fio(user_or_title: Any) -> str:
    """Форматирует ФИО в краткий вид: «Фамилия И.О.»."""
    if isinstance(user_or_title, str):
        parts = [p for p in user_or_title.strip().split() if p]
        if not parts:
            return ""
        last_name = parts[0]
        first_i = f"{parts[1][0].upper()}." if len(parts) > 1 else ""
        sur_i = f"{parts[2][0].upper()}." if len(parts) > 2 else ""
        initials = f"{first_i}{sur_i}"
        return f"{last_name} {initials}" if initials else last_name

    last_name = (getattr(user_or_title, "last_name", "") or "").strip()
    first_name = (getattr(user_or_title, "first_name", "") or "").strip()
    surname = (getattr(user_or_title, "surname", "") or "").strip()
    if last_name and first_name:
        initials = f"{first_name[0].upper()}."
        if surname:
            initials += f"{surname[0].upper()}."
        return f"{last_name} {initials}"

    title = (getattr(user_or_title, "title", "") or getattr(user_or_title, "username", "") or "").strip()
    return format_short_fio(title)


def _serialize_employee_brief(user: DataBaseUser) -> Dict[str, Any]:
    wp = getattr(user, "user_work_profile", None)
    return {
        "id": user.id,
        "title": user.title or user.username,
        "short_name": format_short_fio(user),
        "job": wp.job.name if (wp and wp.job) else "",
        "division": wp.divisions.name if (wp and wp.divisions) else "",
        "internal_phone": wp.internal_phone if (wp and wp.internal_phone) else "",
    }


@sync_to_async
def get_viewer_by_chat_id(chat_id: int) -> Optional[DataBaseUser]:
    """Получает активного пользователя портала по Telegram chat_id."""
    return (
        DataBaseUser.objects.filter(telegram_id=str(chat_id), is_active=True)
        .select_related("user_work_profile__job", "user_work_profile__divisions")
        .first()
    )


@sync_to_async
def fetch_divisions_page(page: int = 1, per_page: int = 8) -> Tuple[List[Dict[str, Any]], int, int, int]:
    """Возвращает страницу подразделений, в которых есть активные сотрудники."""
    active_counts = (
        _base_employees_qs()
        .filter(user_work_profile__divisions__isnull=False)
        .values("user_work_profile__divisions_id")
        .annotate(emp_count=Count("id"))
    )
    count_map = {row["user_work_profile__divisions_id"]: row["emp_count"] for row in active_counts}

    qs = Division.objects.filter(id__in=count_map.keys()).order_by("name")
    total_count = qs.count()
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    safe_page = min(max(1, page), total_pages)
    offset = (safe_page - 1) * per_page

    rows = [
        {"id": div.id, "name": div.name, "emp_count": count_map.get(div.id, 0)}
        for div in qs[offset : offset + per_page]
    ]
    return rows, safe_page, total_pages, total_count


@sync_to_async
def fetch_division_contacts_page(
    division_id: int,
    page: int = 1,
    per_page: int = 8,
) -> Tuple[str, List[Dict[str, Any]], int, int, int]:
    """Возвращает страницу сотрудников выбранного подразделения."""
    div = Division.objects.filter(id=division_id).first()
    div_name = div.name if div else "Подразделение"

    qs = _base_employees_qs().filter(user_work_profile__divisions_id=division_id).order_by("title")
    total_count = qs.count()
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    safe_page = min(max(1, page), total_pages)
    offset = (safe_page - 1) * per_page

    rows = [_serialize_employee_brief(u) for u in qs[offset : offset + per_page]]
    return div_name, rows, safe_page, total_pages, total_count


@sync_to_async
def search_contacts_data(
    query: str,
    page: int = 1,
    per_page: int = 8,
) -> Tuple[List[Dict[str, Any]], int, int, int]:
    """Выполняет поиск сотрудников по ФИО, email, внутреннему телефону, должности и подразделению."""
    q = (query or "").strip()
    if len(q) < 2:
        return [], 1, 1, 0

    qs = (
        _base_employees_qs()
        .filter(
            Q(title__icontains=q)
            | Q(last_name__icontains=q)
            | Q(first_name__icontains=q)
            | Q(surname__icontains=q)
            | Q(email__icontains=q)
            | Q(user_work_profile__internal_phone__icontains=q)
            | Q(user_work_profile__job__name__icontains=q)
            | Q(user_work_profile__divisions__name__icontains=q)
        )
        .distinct()
        .order_by("title")
    )
    total_count = qs.count()
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    safe_page = min(max(1, page), total_pages)
    offset = (safe_page - 1) * per_page

    rows = [_serialize_employee_brief(u) for u in qs[offset : offset + per_page]]
    return rows, safe_page, total_pages, total_count


@sync_to_async
def fetch_contact_card_data(target_user_id: int, viewer: DataBaseUser) -> Optional[Dict[str, Any]]:
    """Возвращает карточку контакта с учётом прав доступа viewer (Вариант 1)."""
    target = _base_employees_qs().filter(id=target_user_id).first()
    if not target:
        return None

    can_personal = can_view_personal_contacts(viewer)
    wp = getattr(target, "user_work_profile", None)

    return {
        "id": target.id,
        "title": target.title or target.username,
        "job": wp.job.name if (wp and wp.job) else "",
        "division": wp.divisions.name if (wp and wp.divisions) else "",
        "email": (target.email or "").strip(),
        "internal_phone": (wp.internal_phone or "").strip() if wp else "",
        "can_view_personal": can_personal,
        "personal_phone": (target.personal_phone or "").strip() if can_personal else "",
        "portal_url": f"https://corp.barkol.ru/users/staff/{target.pk}/" if can_personal else "",
    }


def format_contact_card_text(card: Dict[str, Any]) -> str:
    """Форматирует карточку сотрудника для вывода в Telegram (HTML)."""
    title = html.escape(card.get("title") or "Без имени")
    job = html.escape(card.get("job") or "Не указана")
    division = html.escape(card.get("division") or "Не указано")
    email = html.escape(card.get("email") or "")
    internal_phone = html.escape(card.get("internal_phone") or "")
    personal_phone = html.escape(card.get("personal_phone") or "") if card.get("can_view_personal") else ""

    lines = [
        f"👤 <b>{title}</b>",
        f"💼 {job}",
        f"🏢 {division}",
        "",
        f"☎️ Вн. телефон: <code>{internal_phone}</code>" if internal_phone else "☎️ Вн. телефон: не указан",
        f"📧 Email: <code>{email}</code>" if email else "📧 Email: не указан",
    ]

    if card.get("can_view_personal") and personal_phone:
        lines.append(f"📱 Личный тел.: <code>{personal_phone}</code>")

    return "\n".join(lines)


def _decode_back_token(token: str) -> str:
    if token.startswith("d") and "_" in token:
        parts = token[1:].split("_", 1)
        if parts[0].isdigit() and parts[1].isdigit():
            return f"contacts_div:{parts[0]}:{parts[1]}"
    if token.startswith("s") and token[1:].isdigit():
        return f"contacts_search_page:{token[1:]}"
    return "contacts_menu"


def _contacts_intro_text() -> str:
    return (
        "👥 <b>Справочник коллег</b>\n\n"
        "Введите <b>фамилию, имя, должность, подразделение, email</b> или <b>внутренний номер</b> "
        "(минимум 2 символа) либо выберите просмотр по подразделениям."
    )


async def _send_unauth_contacts(message_or_cb: Union[types.Message, types.CallbackQuery]) -> None:
    text = (
        "🔒 <b>Доступ ограничен</b>\n\n"
        "Справочник коллег доступен только привязанным сотрудникам компании.\n"
        "Нажмите «🔐 Привязать аккаунт» или отправьте ваш УИН из профиля портала."
    )
    if isinstance(message_or_cb, types.CallbackQuery):
        await message_or_cb.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
        if message_or_cb.message:
            await message_or_cb.message.answer(
                text,
                reply_markup=get_main_menu(is_authenticated=False),
                parse_mode="HTML",
            )
    else:
        await message_or_cb.answer(
            text,
            reply_markup=get_main_menu(is_authenticated=False),
            parse_mode="HTML",
        )


async def _render_search_results(
    message: types.Message,
    viewer: DataBaseUser,
    query: str,
    page: int = 1,
    edit: bool = False,
) -> None:
    rows, safe_page, total_pages, total_count = await search_contacts_data(query, page=page)
    safe_q = html.escape(query)

    if total_count == 0:
        text = (
            f"🔍 По запросу <b>«{safe_q}»</b> сотрудники не найдены.\n\n"
            "Попробуйте другой запрос или выберите подразделение."
        )
        kb = get_contacts_menu_keyboard()
        if edit:
            await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        else:
            await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return

    if total_count == 1 and page == 1 and not edit:
        card = await fetch_contact_card_data(rows[0]["id"], viewer)
        if card:
            await message.answer(
                format_contact_card_text(card),
                reply_markup=get_contact_card_keyboard(
                    user_id=card["id"],
                    can_view_portal=card["can_view_personal"],
                    portal_url=card["portal_url"],
                    back_callback="contacts_menu",
                ),
                parse_mode="HTML",
            )
            return

    text = f"🔍 Результаты поиска по запросу <b>«{safe_q}»</b> — найдено: <b>{total_count}</b>"
    kb = get_contacts_list_keyboard(
        users=rows,
        page=safe_page,
        total_pages=total_pages,
        page_prefix="contacts_search_page",
        back_callback="contacts_menu",
        back_token=f"s{safe_page}",
    )
    if edit:
        await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    else:
        await message.answer(text, reply_markup=kb, parse_mode="HTML")


async def handle_contacts_command(
    message: types.Message,
    state: FSMContext,
    initial_query: str = "",
) -> None:
    """Точка входа в справочник коллег (/contacts и кнопка меню)."""
    viewer = await get_viewer_by_chat_id(message.chat.id)
    if not viewer:
        await state.clear()
        await _send_unauth_contacts(message)
        return

    q = (initial_query or "").strip()
    if q:
        if len(q) < 2:
            await state.set_state(ContactsStates.waiting_query)
            await message.answer(
                "Введите минимум <b>2 символа</b> для поиска сотрудника.",
                reply_markup=get_contacts_menu_keyboard(),
                parse_mode="HTML",
            )
            return
        await state.update_data(contacts_query=q)
        await state.set_state(ContactsStates.waiting_query)
        await _render_search_results(message, viewer, q, page=1, edit=False)
        return

    await state.set_state(ContactsStates.waiting_query)
    await message.answer(
        _contacts_intro_text(),
        reply_markup=get_contacts_menu_keyboard(),
        parse_mode="HTML",
    )


@router.message(Command("contacts"))
async def cmd_contacts(message: types.Message, state: FSMContext) -> None:
    """Обрабатывает команду /contacts и /contacts <запрос>."""
    raw = (message.text or "").strip()
    parts = raw.split(maxsplit=1)
    query = parts[1].strip() if len(parts) > 1 else ""
    await handle_contacts_command(message, state, initial_query=query)


@router.callback_query(F.data == "contacts_menu")
async def cb_contacts_menu(callback: types.CallbackQuery, state: FSMContext) -> None:
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await state.clear()
        await _send_unauth_contacts(callback)
        return
    await state.set_state(ContactsStates.waiting_query)
    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            _contacts_intro_text(),
            reply_markup=get_contacts_menu_keyboard(),
            parse_mode="HTML",
        )


@router.callback_query(F.data == "contacts_search_prompt")
async def cb_contacts_search_prompt(callback: types.CallbackQuery, state: FSMContext) -> None:
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await state.clear()
        await _send_unauth_contacts(callback)
        return
    await state.set_state(ContactsStates.waiting_query)
    await callback.answer("Введите запрос в чат")
    if callback.message:
        await callback.message.answer(
            "🔍 Введите <b>фамилию, имя, должность, подразделение, email</b> или <b>внутренний номер</b> "
            "(минимум 2 символа):",
            parse_mode="HTML",
        )


@router.callback_query(F.data.startswith("contacts_divs:"))
async def cb_contacts_divisions(callback: types.CallbackQuery, state: FSMContext) -> None:
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await state.clear()
        await _send_unauth_contacts(callback)
        return

    try:
        page = int((callback.data or "").split(":")[1])
    except (IndexError, ValueError):
        page = 1

    rows, safe_page, total_pages, total_count = await fetch_divisions_page(page=page)
    await callback.answer()
    if not callback.message:
        return

    if total_count == 0:
        await callback.message.edit_text(
            "🏢 Активные подразделения со списком сотрудников не найдены.",
            reply_markup=get_contacts_menu_keyboard(),
            parse_mode="HTML",
        )
        return

    await callback.message.edit_text(
        f"🏢 <b>Подразделения компании</b> (всего: <b>{total_count}</b>)\nВыберите подразделение:",
        reply_markup=get_contacts_divisions_keyboard(rows, safe_page, total_pages),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("contacts_div:"))
async def cb_contacts_division_users(callback: types.CallbackQuery, state: FSMContext) -> None:
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await state.clear()
        await _send_unauth_contacts(callback)
        return

    parts = (callback.data or "").split(":")
    try:
        div_id = int(parts[1])
        page = int(parts[2]) if len(parts) > 2 else 1
    except (IndexError, ValueError):
        await callback.answer("Некорректный идентификатор подразделения.", show_alert=True)
        return

    div_name, rows, safe_page, total_pages, total_count = await fetch_division_contacts_page(
        division_id=div_id,
        page=page,
    )
    await callback.answer()
    if not callback.message:
        return

    safe_div = html.escape(div_name)
    if total_count == 0:
        await callback.message.edit_text(
            f"🏢 <b>{safe_div}</b>\n\nАктивные сотрудники не найдены.",
            reply_markup=get_contacts_menu_keyboard(),
            parse_mode="HTML",
        )
        return

    await callback.message.edit_text(
        f"🏢 <b>{safe_div}</b>\nСотрудников: <b>{total_count}</b>",
        reply_markup=get_contacts_list_keyboard(
            users=rows,
            page=safe_page,
            total_pages=total_pages,
            page_prefix=f"contacts_div:{div_id}",
            back_callback="contacts_divs:1",
            back_token=f"d{div_id}_{safe_page}",
        ),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("contacts_search_page:"))
async def cb_contacts_search_page(callback: types.CallbackQuery, state: FSMContext) -> None:
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await state.clear()
        await _send_unauth_contacts(callback)
        return

    try:
        page = int((callback.data or "").split(":")[1])
    except (IndexError, ValueError):
        page = 1

    data = await state.get_data()
    query = str(data.get("contacts_query") or "").strip()
    await callback.answer()
    if not callback.message:
        return

    if not query:
        await callback.message.edit_text(
            _contacts_intro_text(),
            reply_markup=get_contacts_menu_keyboard(),
            parse_mode="HTML",
        )
        return

    await _render_search_results(callback.message, viewer, query, page=page, edit=True)


@router.callback_query(F.data.startswith("contacts_view:"))
async def cb_contacts_view(callback: types.CallbackQuery, state: FSMContext) -> None:
    viewer = await get_viewer_by_chat_id(callback.from_user.id)
    if not viewer:
        await state.clear()
        await _send_unauth_contacts(callback)
        return

    parts = (callback.data or "").split(":")
    try:
        target_id = int(parts[1])
    except (IndexError, ValueError):
        await callback.answer("Некорректный идентификатор сотрудника.", show_alert=True)
        return

    back_token = parts[2] if len(parts) > 2 else "m"
    back_callback = _decode_back_token(back_token)

    card = await fetch_contact_card_data(target_id, viewer)
    if not card:
        await callback.answer("Сотрудник не найден или неактивен.", show_alert=True)
        return

    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            format_contact_card_text(card),
            reply_markup=get_contact_card_keyboard(
                user_id=card["id"],
                can_view_portal=card["can_view_personal"],
                portal_url=card["portal_url"],
                back_callback=back_callback,
            ),
            parse_mode="HTML",
        )


@router.message(ContactsStates.waiting_query, F.text)
async def handle_contacts_search_input(message: types.Message, state: FSMContext) -> None:
    """Обрабатывает текстовый запрос поиска, если пользователь находится в режиме справочника."""
    text = (message.text or "").strip()
    clean_lower = text.lower()

    # Выход из режима поиска при командах или нажатии кнопок главного меню
    if text.startswith("/") or clean_lower in MAIN_MENU_TRIGGERS:
        await state.clear()
        from .text import handle_text

        await handle_text(message, state)
        return

    viewer = await get_viewer_by_chat_id(message.chat.id)
    if not viewer:
        await state.clear()
        await _send_unauth_contacts(message)
        return

    if len(text) < 2:
        await message.answer(
            "Введите минимум <b>2 символа</b> для поиска сотрудника.",
            reply_markup=get_contacts_menu_keyboard(),
            parse_mode="HTML",
        )
        return

    await state.update_data(contacts_query=text)
    await _render_search_results(message, viewer, text, page=1, edit=False)
