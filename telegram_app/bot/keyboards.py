# -*- coding: utf-8 -*-
"""Модуль клавиатур Telegram-бота компании БАРКОЛ (aiogram 3.31.0).

Предоставляет постоянные Reply-клавиатуры главного меню с разделением прав
(авторизованный сотрудник / гость), инлайн-клавиатуры для задач,
профиля, настройки персональных матриц уведомлений и справочной службы.
"""

from typing import Any, Dict, List, Optional

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)


def get_main_menu(is_authenticated: bool = True) -> ReplyKeyboardMarkup:
    """Формирует адаптивную постоянную Reply-клавиатуру главного меню.

    Args:
        is_authenticated: Флаг авторизации сотрудника в системе.

    Returns:
        ReplyKeyboardMarkup: Объект клавиатуры Telegram с флагом is_persistent=True.
    """
    if is_authenticated:
        keyboard = [
            [
                KeyboardButton(text="📋 Мои задачи"),
                KeyboardButton(text="📑 Служебные записки"),
            ],
            [
                KeyboardButton(text="👥 Справочник коллег"),
                KeyboardButton(text="✈️ Летный план / МПД"),
            ],
            [
                KeyboardButton(text="🎂 Дни рождения"),
                KeyboardButton(text="📂 СЭД"),
            ],
            [
                KeyboardButton(text="⚙️ Профиль"),
            ],
        ]
    else:
        keyboard = [
            [
                KeyboardButton(text="🔐 Привязать аккаунт"),
                KeyboardButton(text="ℹ️ Справка и помощь"),
            ],
        ]

    return ReplyKeyboardMarkup(
        keyboard=keyboard,
        resize_keyboard=True,
        is_persistent=True,
    )


# Постоянное главное меню по умолчанию (обратная совместимость)
main_menu = get_main_menu(is_authenticated=True)


def get_tasks_filter_keyboard(
    active_tab: str = "assigned",
    page: int = 1,
    total_pages: int = 1,
    tasks_list: Optional[List[Dict[str, Any]]] = None,
) -> InlineKeyboardMarkup:
    """Формирует инлайн-клавиатуру реестра задач с вкладками и пагинацией.

    Args:
        active_tab: Активная вкладка ('assigned', 'authored', 'completed').
        page: Текущий номер страницы.
        total_pages: Общее количество страниц.
        tasks_list: Список словарей с краткими данными задач.

    Returns:
        InlineKeyboardMarkup: Инлайн-клавиатура с вкладками, списком и навигацией.
    """
    # 1. Верхний ряд: вкладки фильтрации
    tab_assigned_icon = "👉 " if active_tab == "assigned" else ""
    tab_authored_icon = "👉 " if active_tab == "authored" else ""
    tab_completed_icon = "👉 " if active_tab == "completed" else ""

    inline_keyboard: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text=f"{tab_assigned_icon}📥 Мне",
                callback_data="task_tab:assigned:1",
            ),
            InlineKeyboardButton(
                text=f"{tab_authored_icon}📤 От меня",
                callback_data="task_tab:authored:1",
            ),
            InlineKeyboardButton(
                text=f"{tab_completed_icon}✅ Завершенные",
                callback_data="task_tab:completed:1",
            ),
        ]
    ]

    # 2. Список задач (по 1 кнопке на строку)
    if tasks_list:
        for t in tasks_list:
            badge = t.get("badge", "🔹")
            task_id = t.get("id")
            title = t.get("title", f"Задача #{task_id}")
            # Ограничиваем длину текста кнопки
            truncated = (title[:32] + "…") if len(title) > 33 else title
            btn_text = f"{badge} #{task_id} {truncated}"
            inline_keyboard.append(
                [
                    InlineKeyboardButton(
                        text=btn_text,
                        callback_data=f"task_view:{task_id}:{active_tab}:{page}",
                    )
                ]
            )

    # 3. Ряд пагинации
    nav_row: List[InlineKeyboardButton] = []
    if page > 1:
        nav_row.append(
            InlineKeyboardButton(
                text="◀️ Назад",
                callback_data=f"task_tab:{active_tab}:{page - 1}",
            )
        )
    nav_row.append(
        InlineKeyboardButton(
            text=f"Стр. {page}/{max(1, total_pages)}",
            callback_data=f"task_tab:{active_tab}:{page}",
        )
    )
    if page < total_pages:
        nav_row.append(
            InlineKeyboardButton(
                text="Вперед ▶️",
                callback_data=f"task_tab:{active_tab}:{page + 1}",
            )
        )
    inline_keyboard.append(nav_row)

    # 4. Кнопка обновления
    inline_keyboard.append(
        [
            InlineKeyboardButton(
                text="🔄 Обновить список",
                callback_data=f"task_tab:{active_tab}:{page}",
            )
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_task_card_keyboard(
    task_id: int,
    can_accept: bool = False,
    can_complete: bool = False,
    absolute_url: str = "",
    back_tab: str = "assigned",
    back_page: int = 1,
) -> InlineKeyboardMarkup:
    """Формирует инлайн-клавиатуру для детальной карточки задачи.

    Args:
        task_id: Идентификатор задачи.
        can_accept: Разрешено ли действие «Принять в работу».
        can_complete: Разрешено ли действие «Завершить задачу».
        absolute_url: Относительный путь задачи на веб-портале.
        back_tab: Вкладка, из которой был совершен переход.
        back_page: Номер страницы списка для возврата.

    Returns:
        InlineKeyboardMarkup: Инлайн-клавиатура управления задачей.
    """
    keyboard: List[List[InlineKeyboardButton]] = []

    # Кнопки изменения статуса
    action_row: List[InlineKeyboardButton] = []
    if can_accept:
        action_row.append(
            InlineKeyboardButton(
                text="▶️ В работу",
                callback_data=f"task_act:in_progress:{task_id}:{back_tab}:{back_page}",
            )
        )
    if can_complete:
        action_row.append(
            InlineKeyboardButton(
                text="✅ Завершить",
                callback_data=f"task_act:completed:{task_id}:{back_tab}:{back_page}",
            )
        )
    if action_row:
        keyboard.append(action_row)

    # Ссылка на портал
    full_portal_url = f"https://corp.barkol.ru{absolute_url}" if absolute_url else "https://corp.barkol.ru/tasks/"
    keyboard.append(
        [
            InlineKeyboardButton(
                text="🔗 Открыть на портале",
                url=full_portal_url,
            )
        ]
    )

    # Возврат к списку
    keyboard.append(
        [
            InlineKeyboardButton(
                text="⬅️ Назад к списку задач",
                callback_data=f"task_back:{back_tab}:{back_page}",
            )
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def get_profile_keyboard(is_authenticated: bool = True) -> InlineKeyboardMarkup:
    """Формирует инлайн-клавиатуру личного кабинета сотрудника.

    Args:
        is_authenticated: Авторизован ли пользователь.

    Returns:
        InlineKeyboardMarkup: Инлайн-клавиатура профиля.
    """
    if is_authenticated:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="🔔 Настройка уведомлений",
                        callback_data="profile_notif",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="📢 Канал БАРКОЛ",
                        callback_data="profile_channel_invite",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="🔓 Отвязать аккаунт",
                        callback_data="profile_unlink_ask",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="🌐 Портал БАРКОЛ",
                        url="https://corp.barkol.ru",
                    )
                ],
            ]
        )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔑 Привязать аккаунт (УИН)",
                    callback_data="ПОДПИСАТЬСЯ",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🌐 Портал БАРКОЛ",
                    url="https://corp.barkol.ru",
                )
            ],
        ]
    )


def get_notifications_keyboard(chat_obj: Any) -> InlineKeyboardMarkup:
    """Формирует интерактивную матрицу переключателей категорий уведомлений.

    Args:
        chat_obj: Экземпляр модели ChatID с булевыми полями notify_*.

    Returns:
        InlineKeyboardMarkup: Инлайн-клавиатура с toggle-кнопками.
    """
    def _status_icon(val: bool) -> str:
        return "🟢 Вкл" if val else "⚪ Откл"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"{_status_icon(getattr(chat_obj, 'notify_tasks', True))} 📋 Задачи",
                    callback_data="notif_toggle:tasks",
                ),
                InlineKeyboardButton(
                    text=f"{_status_icon(getattr(chat_obj, 'notify_memos', True))} 📑 СЗ",
                    callback_data="notif_toggle:memos",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"{_status_icon(getattr(chat_obj, 'notify_birthdays', True))} 🎂 Дни рождения",
                    callback_data="notif_toggle:birthdays",
                ),
                InlineKeyboardButton(
                    text=f"{_status_icon(getattr(chat_obj, 'notify_emails', True))} 📧 Почта",
                    callback_data="notif_toggle:emails",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"{_status_icon(getattr(chat_obj, 'notify_flights', True))} ✈️ Рейсы и экипажи",
                    callback_data="notif_toggle:flights",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Назад в профиль",
                    callback_data="profile_main",
                )
            ],
        ]
    )


def get_unlink_confirm_keyboard() -> InlineKeyboardMarkup:
    """Формирует клавиатуру подтверждения отвязки профиля.

    Returns:
        InlineKeyboardMarkup: Инлайн-клавиатура с кнопками подтверждения и отмены.
    """
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⚠️ Да, подтверждаю отвязку",
                    callback_data="profile_unlink_confirm",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data="profile_main",
                )
            ],
        ]
    )


def get_help_keyboard(is_authenticated: bool = False) -> InlineKeyboardMarkup:
    """Формирует клавиатуру справки и технической поддержки.

    Args:
        is_authenticated: Авторизован ли пользователь.

    Returns:
        InlineKeyboardMarkup: Инлайн-клавиатура раздела справки.
    """
    first_btn = (
        InlineKeyboardButton(text="📋 Мои задачи", callback_data="task_tab:assigned:1")
        if is_authenticated
        else InlineKeyboardButton(text="🔑 Привязать аккаунт", callback_data="ПОДПИСАТЬСЯ")
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [first_btn],
            [
                InlineKeyboardButton(
                    text="🌐 Корпоративный портал",
                    url="https://corp.barkol.ru",
                )
            ],
        ]
    )


def get_contacts_menu_keyboard() -> InlineKeyboardMarkup:
    """Формирует стартовую инлайн-клавиатуру справочника коллег."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🏢 По подразделениям",
                    callback_data="contacts_divs:1",
                ),
                InlineKeyboardButton(
                    text="🔍 Найти коллегу",
                    callback_data="contacts_search_prompt",
                ),
            ]
        ]
    )


def get_contacts_divisions_keyboard(
    divisions: List[Dict[str, Any]],
    page: int = 1,
    total_pages: int = 1,
) -> InlineKeyboardMarkup:
    """Формирует инлайн-клавиатуру списка подразделений с пагинацией."""
    inline_keyboard: List[List[InlineKeyboardButton]] = []

    for div in divisions:
        div_id = div.get("id")
        name = str(div.get("name") or f"Подразделение #{div_id}")
        count = div.get("emp_count", 0)
        suffix = f" ({count})" if count else ""
        max_name = max(12, 38 - len(suffix))
        short_name = (name[: max_name - 1] + "…") if len(name) > max_name else name
        inline_keyboard.append(
            [
                InlineKeyboardButton(
                    text=f"🏢 {short_name}{suffix}",
                    callback_data=f"contacts_div:{div_id}:1",
                )
            ]
        )

    nav_row: List[InlineKeyboardButton] = []
    if page > 1:
        nav_row.append(
            InlineKeyboardButton(text="◀️ Назад", callback_data=f"contacts_divs:{page - 1}")
        )
    nav_row.append(
        InlineKeyboardButton(
            text=f"Стр. {page}/{max(1, total_pages)}",
            callback_data=f"contacts_divs:{page}",
        )
    )
    if page < total_pages:
        nav_row.append(
            InlineKeyboardButton(text="Вперед ▶️", callback_data=f"contacts_divs:{page + 1}")
        )
    if total_pages > 1:
        inline_keyboard.append(nav_row)

    inline_keyboard.append(
        [
            InlineKeyboardButton(
                text="🔍 Поиск по тексту",
                callback_data="contacts_search_prompt",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_contacts_list_keyboard(
    users: List[Dict[str, Any]],
    page: int = 1,
    total_pages: int = 1,
    page_prefix: str = "contacts_search_page",
    back_callback: str = "contacts_menu",
    back_token: str = "m",
) -> InlineKeyboardMarkup:
    """Формирует инлайн-список найденных сотрудников с пагинацией."""
    inline_keyboard: List[List[InlineKeyboardButton]] = []

    for u in users:
        uid = u.get("id")
        short_name = str(u.get("short_name") or u.get("title") or f"Сотрудник #{uid}").strip()
        ext = str(u.get("internal_phone") or "").strip()
        suffix = f" - вн. {ext}" if ext else ""
        max_len = max(12, 42 - len(suffix))
        disp_name = (short_name[: max_len - 1] + "…") if len(short_name) > max_len else short_name
        cb_data = f"contacts_view:{uid}:{back_token}"
        if len(cb_data.encode("utf-8")) > 64:
            cb_data = f"contacts_view:{uid}"
        inline_keyboard.append(
            [
                InlineKeyboardButton(
                    text=f"👤 {disp_name}{suffix}",
                    callback_data=cb_data,
                )
            ]
        )

    if total_pages > 1:
        nav_row: List[InlineKeyboardButton] = []
        if page > 1:
            nav_row.append(
                InlineKeyboardButton(text="◀️ Назад", callback_data=f"{page_prefix}:{page - 1}")
            )
        nav_row.append(
            InlineKeyboardButton(
                text=f"Стр. {page}/{max(1, total_pages)}",
                callback_data=f"{page_prefix}:{page}",
            )
        )
        if page < total_pages:
            nav_row.append(
                InlineKeyboardButton(text="Вперед ▶️", callback_data=f"{page_prefix}:{page + 1}")
            )
        inline_keyboard.append(nav_row)

    inline_keyboard.append(
        [
            InlineKeyboardButton(text="🔍 Новый поиск", callback_data="contacts_search_prompt"),
            InlineKeyboardButton(
                text="⬅️ Назад" if back_callback != "contacts_menu" else "🏢 Подразделения",
                callback_data=back_callback if back_callback != "contacts_menu" else "contacts_divs:1",
            ),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_contact_card_keyboard(
    user_id: int,
    can_view_portal: bool = False,
    portal_url: str = "",
    back_callback: str = "contacts_menu",
) -> InlineKeyboardMarkup:
    """Формирует клавиатуру карточки контакта сотрудника."""
    inline_keyboard: List[List[InlineKeyboardButton]] = []

    if can_view_portal and portal_url:
        inline_keyboard.append(
            [
                InlineKeyboardButton(
                    text="🌐 Карточка на портале",
                    url=portal_url,
                )
            ]
        )

    inline_keyboard.append(
        [
            InlineKeyboardButton(text="🔍 Новый поиск", callback_data="contacts_search_prompt"),
            InlineKeyboardButton(text="🏢 Подразделения", callback_data="contacts_divs:1"),
        ]
    )

    if back_callback and back_callback != "contacts_menu":
        inline_keyboard.append(
            [
                InlineKeyboardButton(
                    text="⬅️ Назад к списку",
                    callback_data=back_callback,
                )
            ]
        )

    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_birthdays_keyboard(
    active_tab: str = "today",
    page: int = 1,
    total_pages: int = 1,
) -> InlineKeyboardMarkup:
    """Формирует инлайн-клавиатуру календаря дней рождения."""
    tab_today = "👉 🎉 Сегодня" if active_tab == "today" else "🎉 Сегодня"
    tab_week = "👉 📅 7 дней" if active_tab == "week" else "📅 7 дней"
    tab_month = "👉 🗓 Месяц" if active_tab == "month" else "🗓 Месяц"

    inline_keyboard: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text=tab_today, callback_data="bday_tab:today:1"),
            InlineKeyboardButton(text=tab_week, callback_data="bday_tab:week:1"),
            InlineKeyboardButton(text=tab_month, callback_data="bday_tab:month:1"),
        ]
    ]

    if total_pages > 1:
        nav_row: List[InlineKeyboardButton] = []
        if page > 1:
            nav_row.append(
                InlineKeyboardButton(text="◀️ Назад", callback_data=f"bday_tab:{active_tab}:{page - 1}")
            )
        nav_row.append(
            InlineKeyboardButton(
                text=f"Стр. {page}/{max(1, total_pages)}",
                callback_data=f"bday_tab:{active_tab}:{page}",
            )
        )
        if page < total_pages:
            nav_row.append(
                InlineKeyboardButton(text="Вперед ▶️", callback_data=f"bday_tab:{active_tab}:{page + 1}")
            )
        inline_keyboard.append(nav_row)

    inline_keyboard.append(
        [
            InlineKeyboardButton(
                text="🔄 Обновить",
                callback_data=f"bday_tab:{active_tab}:{page}",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_memos_list_keyboard(
    active_tab: str = "mine",
    page: int = 1,
    total_pages: int = 1,
    memos_list: Optional[List[Dict[str, Any]]] = None,
    show_approval_tab: bool = False,
) -> InlineKeyboardMarkup:
    """Формирует инлайн-клавиатуру реестра служебных записок с вкладками и пагинацией."""
    tabs_row: List[InlineKeyboardButton] = []
    if show_approval_tab:
        appr_prefix = "👉 " if active_tab == "approval" else ""
        tabs_row.append(
            InlineKeyboardButton(
                text=f"{appr_prefix}✍️ На визировании",
                callback_data="memo_tab:approval:1",
            )
        )
    mine_prefix = "👉 " if active_tab == "mine" else ""
    arch_prefix = "👉 " if active_tab == "archive" else ""
    tabs_row.append(
        InlineKeyboardButton(
            text=f"{mine_prefix}📤 Мои СЗ",
            callback_data="memo_tab:mine:1",
        )
    )
    tabs_row.append(
        InlineKeyboardButton(
            text=f"{arch_prefix}✅ Архив",
            callback_data="memo_tab:archive:1",
        )
    )

    inline_keyboard: List[List[InlineKeyboardButton]] = [tabs_row]

    if memos_list:
        for m in memos_list:
            badge = m.get("badge", "📑")
            memo_id = m.get("id")
            label = str(m.get("label") or f"СЗ #{memo_id}")
            short_label = (label[:28] + "…") if len(label) > 29 else label
            inline_keyboard.append(
                [
                    InlineKeyboardButton(
                        text=f"{badge} #{memo_id} {short_label}",
                        callback_data=f"memo_view:{memo_id}:{active_tab}:{page}",
                    )
                ]
            )

    if total_pages > 1:
        nav_row: List[InlineKeyboardButton] = []
        if page > 1:
            nav_row.append(
                InlineKeyboardButton(
                    text="◀️ Назад",
                    callback_data=f"memo_tab:{active_tab}:{page - 1}",
                )
            )
        nav_row.append(
            InlineKeyboardButton(
                text=f"Стр. {page}/{max(1, total_pages)}",
                callback_data=f"memo_tab:{active_tab}:{page}",
            )
        )
        if page < total_pages:
            nav_row.append(
                InlineKeyboardButton(
                    text="Вперед ▶️",
                    callback_data=f"memo_tab:{active_tab}:{page + 1}",
                )
            )
        inline_keyboard.append(nav_row)

    inline_keyboard.append(
        [
            InlineKeyboardButton(
                text="🔄 Обновить список",
                callback_data=f"memo_tab:{active_tab}:{page}",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def _build_memo_tabs_row(active_tab: str, show_approval_tab: bool = False) -> List[InlineKeyboardButton]:
    tabs_row: List[InlineKeyboardButton] = []
    if show_approval_tab:
        appr_prefix = "👉 " if active_tab == "approval" else ""
        tabs_row.append(
            InlineKeyboardButton(
                text=f"{appr_prefix}✍️ На визировании",
                callback_data="memo_tab:approval:1",
            )
        )
    mine_prefix = "👉 " if active_tab == "mine" else ""
    arch_prefix = "👉 " if active_tab == "archive" else ""
    tabs_row.append(
        InlineKeyboardButton(
            text=f"{mine_prefix}📤 Мои СЗ",
            callback_data="memo_tab:mine:1",
        )
    )
    tabs_row.append(
        InlineKeyboardButton(
            text=f"{arch_prefix}✅ Архив",
            callback_data="memo_tab:archive:1",
        )
    )
    return tabs_row


def get_memo_archive_years_keyboard(
    years: List[Dict[str, int]],
    show_approval_tab: bool = False,
) -> InlineKeyboardMarkup:
    """Клавиатура выбора года в разделе «Архив СЗ»."""
    inline_keyboard: List[List[InlineKeyboardButton]] = [
        _build_memo_tabs_row("archive", show_approval_tab=show_approval_tab)
    ]
    row: List[InlineKeyboardButton] = []
    for item in years:
        y = item["year"]
        cnt = item["count"]
        row.append(InlineKeyboardButton(text=f"📅 {y} ({cnt})", callback_data=f"memo_arch_y:{y}"))
        if len(row) == 2:
            inline_keyboard.append(row)
            row = []
    if row:
        inline_keyboard.append(row)
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_memo_archive_months_keyboard(
    year: int,
    months: List[Dict[str, Any]],
    show_approval_tab: bool = False,
) -> InlineKeyboardMarkup:
    """Клавиатура выбора месяца выбранного года в разделе «Архив СЗ»."""
    inline_keyboard: List[List[InlineKeyboardButton]] = [
        _build_memo_tabs_row("archive", show_approval_tab=show_approval_tab)
    ]
    row: List[InlineKeyboardButton] = []
    for item in months:
        m = item["month"]
        lbl = item["label"]
        cnt = item["count"]
        row.append(
            InlineKeyboardButton(text=f"{lbl} ({cnt})", callback_data=f"memo_arch_m:{year}:{m}:1")
        )
        if len(row) == 2:
            inline_keyboard.append(row)
            row = []
    if row:
        inline_keyboard.append(row)
    inline_keyboard.append(
        [InlineKeyboardButton(text="◀️ К выбору года", callback_data="memo_tab:archive:1")]
    )
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_memo_archive_list_keyboard(
    year: int,
    month: int,
    page: int = 1,
    total_pages: int = 1,
    memos_list: Optional[List[Dict[str, Any]]] = None,
    show_approval_tab: bool = False,
) -> InlineKeyboardMarkup:
    """Клавиатура списка архивных СЗ за выбранные год и месяц."""
    inline_keyboard: List[List[InlineKeyboardButton]] = [
        _build_memo_tabs_row("archive", show_approval_tab=show_approval_tab)
    ]
    back_token = f"arch_{year}_{month}"
    if memos_list:
        for m in memos_list:
            badge = m.get("badge", "📑")
            memo_id = m.get("id")
            label = str(m.get("label") or f"СЗ #{memo_id}")
            short_label = (label[:28] + "…") if len(label) > 29 else label
            inline_keyboard.append(
                [
                    InlineKeyboardButton(
                        text=f"{badge} #{memo_id} {short_label}",
                        callback_data=f"memo_view:{memo_id}:{back_token}:{page}",
                    )
                ]
            )
    if total_pages > 1:
        nav_row: List[InlineKeyboardButton] = []
        if page > 1:
            nav_row.append(
                InlineKeyboardButton(text="◀️ Назад", callback_data=f"memo_arch_m:{year}:{month}:{page - 1}")
            )
        nav_row.append(
            InlineKeyboardButton(
                text=f"Стр. {page}/{max(1, total_pages)}",
                callback_data=f"memo_arch_m:{year}:{month}:{page}",
            )
        )
        if page < total_pages:
            nav_row.append(
                InlineKeyboardButton(text="Вперед ▶️", callback_data=f"memo_arch_m:{year}:{month}:{page + 1}")
            )
        inline_keyboard.append(nav_row)
    inline_keyboard.append(
        [InlineKeyboardButton(text=f"◀️ К месяцам {year}", callback_data=f"memo_arch_y:{year}")]
    )
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_memo_card_keyboard(
    process_id: int,
    can_approve: bool = False,
    portal_url: str = "",
    back_tab: str = "mine",
    back_page: int = 1,
) -> InlineKeyboardMarkup:
    """Формирует инлайн-клавиатуру карточки служебной записки."""
    inline_keyboard: List[List[InlineKeyboardButton]] = []

    if can_approve:
        inline_keyboard.append(
            [
                InlineKeyboardButton(
                    text="✅ Согласовать",
                    callback_data=f"bpmemo_approve:{process_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Отклонить",
                    callback_data=f"bpmemo_reject:{process_id}",
                ),
            ]
        )

    if portal_url:
        inline_keyboard.append(
            [
                InlineKeyboardButton(
                    text="📄 Открыть на портале",
                    url=portal_url,
                )
            ]
        )

    if back_tab.startswith("arch_"):
        parts = back_tab.split("_")
        if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
            back_cb = f"memo_arch_m:{parts[1]}:{parts[2]}:{back_page}"
        else:
            back_cb = "memo_tab:archive:1"
    else:
        back_cb = f"memo_tab:{back_tab}:{back_page}"

    inline_keyboard.append(
        [
            InlineKeyboardButton(
                text="⬅️ Назад к списку СЗ",
                callback_data=back_cb,
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_flight_menu_keyboard(can_view_mpd: bool = False) -> InlineKeyboardMarkup:
    """Формирует стартовое меню раздела «Летный план / МПД»."""
    row2: List[InlineKeyboardButton] = [
        InlineKeyboardButton(text="🌤 Метео (METAR/TAF)", callback_data="flight_weather_menu:1"),
    ]
    if can_view_mpd:
        row2.append(
            InlineKeyboardButton(text="📍 МПД и ВС", callback_data="flight_mpds:1")
        )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📅 Мои назначения", callback_data="flight_tab:my:1"),
                InlineKeyboardButton(text="🩺 Мои проверки", callback_data="flight_tab:checks:1"),
            ],
            row2,
        ]
    )


def _flight_pager_row(prefix: str, page: int, total_pages: int) -> Optional[List[InlineKeyboardButton]]:
    if total_pages <= 1:
        return None
    row: List[InlineKeyboardButton] = []
    if page > 1:
        row.append(InlineKeyboardButton(text="◀️ Назад", callback_data=f"{prefix}:{page - 1}"))
    row.append(InlineKeyboardButton(text=f"Стр. {page}/{max(1, total_pages)}", callback_data=f"{prefix}:{page}"))
    if page < total_pages:
        row.append(InlineKeyboardButton(text="Вперед ▶️", callback_data=f"{prefix}:{page + 1}"))
    return row


def get_flight_my_keyboard(page: int = 1, total_pages: int = 1) -> InlineKeyboardMarkup:
    inline_keyboard: List[List[InlineKeyboardButton]] = []
    pager = _flight_pager_row("flight_tab:my", page, total_pages)
    if pager:
        inline_keyboard.append(pager)
    inline_keyboard.append(
        [
            InlineKeyboardButton(text="🔄 Обновить", callback_data=f"flight_tab:my:{page}"),
            InlineKeyboardButton(text="⬅️ Меню", callback_data="flight_menu"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_flight_checks_keyboard(page: int = 1, total_pages: int = 1) -> InlineKeyboardMarkup:
    inline_keyboard: List[List[InlineKeyboardButton]] = []
    pager = _flight_pager_row("flight_tab:checks", page, total_pages)
    if pager:
        inline_keyboard.append(pager)
    inline_keyboard.append(
        [
            InlineKeyboardButton(text="🔄 Обновить", callback_data=f"flight_tab:checks:{page}"),
            InlineKeyboardButton(text="⬅️ Меню", callback_data="flight_menu"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_flight_weather_list_keyboard(
    mpds: List[Dict[str, Any]],
    page: int = 1,
    total_pages: int = 1,
) -> InlineKeyboardMarkup:
    inline_keyboard: List[List[InlineKeyboardButton]] = []
    for m in mpds:
        mid = m.get("id")
        name = str(m.get("name") or f"МПД #{mid}")
        icao = str(m.get("icao") or "").strip()
        suffix = f" ({icao})" if icao else ""
        max_len = max(12, 38 - len(suffix))
        short_name = (name[: max_len - 1] + "…") if len(name) > max_len else name
        inline_keyboard.append(
            [InlineKeyboardButton(text=f"🌤 {short_name}{suffix}", callback_data=f"flight_weather_mpd:{mid}")]
        )
    pager = _flight_pager_row("flight_weather_menu", page, total_pages)
    if pager:
        inline_keyboard.append(pager)
    inline_keyboard.append(
        [
            InlineKeyboardButton(text="🔎 Ввести код ICAO", callback_data="flight_weather_icao_prompt"),
            InlineKeyboardButton(text="⬅️ Меню", callback_data="flight_menu"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_flight_weather_card_keyboard(
    mpd_id: Optional[int] = None,
    icao: str = "",
) -> InlineKeyboardMarkup:
    refresh_cb = f"flight_weather_mpd:{mpd_id}" if mpd_id else f"flight_weather_icao:{icao}"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 Обновить", callback_data=refresh_cb),
                InlineKeyboardButton(text="🔎 Другой ICAO", callback_data="flight_weather_icao_prompt"),
            ],
            [
                InlineKeyboardButton(text="⬅️ К списку МПД", callback_data="flight_weather_menu:1"),
            ],
        ]
    )


def get_flight_mpds_keyboard(
    mpds: List[Dict[str, Any]],
    page: int = 1,
    total_pages: int = 1,
) -> InlineKeyboardMarkup:
    inline_keyboard: List[List[InlineKeyboardButton]] = []
    for m in mpds:
        mid = m.get("id")
        name = str(m.get("name") or f"МПД #{mid}")
        icao = str(m.get("icao") or "").strip()
        suffix = f" ({icao})" if icao else ""
        max_len = max(12, 38 - len(suffix))
        short_name = (name[: max_len - 1] + "…") if len(name) > max_len else name
        inline_keyboard.append(
            [InlineKeyboardButton(text=f"📍 {short_name}{suffix}", callback_data=f"flight_mpd_view:{mid}")]
        )
    pager = _flight_pager_row("flight_mpds", page, total_pages)
    if pager:
        inline_keyboard.append(pager)
    inline_keyboard.append([InlineKeyboardButton(text="⬅️ Меню", callback_data="flight_menu")])
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_flight_mpd_card_keyboard(mpd_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🌤 Погода на МПД", callback_data=f"flight_weather_mpd:{mpd_id}"),
                InlineKeyboardButton(text="🔄 Обновить", callback_data=f"flight_mpd_view:{mpd_id}"),
            ],
            [
                InlineKeyboardButton(text="⬅️ К списку МПД", callback_data="flight_mpds:1"),
            ],
        ]
    )


def get_ai_voice_result_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура под расшифровкой голосового сообщения."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ В задачу", callback_data="ai_voice_to_task"),
                InlineKeyboardButton(text="❌ Закрыть", callback_data="ai_dismiss"),
            ]
        ]
    )


def get_ai_task_confirm_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура подтверждения создания задачи из голосового."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💾 Создать задачу в /tasks/", callback_data="ai_task_confirm"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="ai_dismiss"),
            ]
        ]
    )


def get_ai_photo_mode_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора режима Vision-распознавания фото документа."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📄 Извлечь текст", callback_data="ai_vision_run:text"),
                InlineKeyboardButton(text="📊 Таблица", callback_data="ai_vision_run:table"),
            ],
            [
                InlineKeyboardButton(text="📑 Реквизиты договора", callback_data="ai_vision_run:contract"),
                InlineKeyboardButton(text="🪪 Документ / справка", callback_data="ai_vision_run:document"),
            ],
            [
                InlineKeyboardButton(text="❌ Отмена", callback_data="ai_dismiss"),
            ],
        ]
    )


# Устаревшие клавиатуры для сохранения полной обратной совместимости
subscribe_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🔑 Привязать аккаунт (УИН)", callback_data="ПОДПИСАТЬСЯ")],
        [InlineKeyboardButton(text="🔍 Проверить статус подписки", callback_data="ПРОВЕРИТЬ")],
    ]
)

author_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="📊 Количество подключенных", callback_data="Количество")]
    ]
)

article_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🌐 Корпоративный портал", url="https://corp.barkol.ru")]
    ]
)
