# -*- coding: utf-8 -*-
"""Обработчик команды /memos и раздела «Служебные записки» Telegram-бота (aiogram 3.31.0).

Предоставляет реестры служебных записок с вкладками и пагинацией:
- «На визировании» (для руководителей/согласующих по BusinessProcessRoutes и фоллбэку);
- «Мои СЗ» (командируемый или инициатор);
- «Архив» (принятые в бухгалтерии или аннулированные) с группировкой Год → Месяц → Список.

Из карточки СЗ доступны статус-трекер этапов процесса, ссылка на портал
и (при наличии прав) кнопки «Согласовать» / «Отклонить» через `bpmemo.py`.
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
from hrdepartment_app.models import (
    ApprovalOficialMemoProcess,
    BusinessProcessDirection,
    BusinessProcessRoutes,
)
from hrdepartment_app.services.memo_notification_service import MemoNotificationService
from ..keyboards import (
    get_main_menu,
    get_memo_archive_list_keyboard,
    get_memo_archive_months_keyboard,
    get_memo_archive_years_keyboard,
    get_memo_card_keyboard,
    get_memos_list_keyboard,
)

logger = logging.getLogger(__name__)

router = Router(name="memos_router")

MONTH_NAMES_RU: Dict[int, str] = {
    1: "Январь",
    2: "Февраль",
    3: "Март",
    4: "Апрель",
    5: "Май",
    6: "Июнь",
    7: "Июль",
    8: "Август",
    9: "Сентябрь",
    10: "Октябрь",
    11: "Ноябрь",
    12: "Декабрь",
}


def _get_user_job(user: Optional[DataBaseUser]):
    wp = getattr(user, "user_work_profile", None) if user else None
    return getattr(wp, "job", None) if wp else None


def _get_approvable_executor_user_ids(user: DataBaseUser) -> List[int]:
    """Возвращает ID сотрудников-исполнителей из актуальной таблицы BusinessProcessRoutes."""
    raw_ids = (
        BusinessProcessRoutes.objects.filter(
            business_process_type="1",
            person_agreement=user,
        )
        .values_list("person_executor__pk", flat=True)
        .distinct()
    )
    return [uid for uid in raw_ids if uid is not None]


def _get_approvable_executor_job_ids(user: DataBaseUser) -> List[int]:
    """Резервный фоллбэк: ID должностей исполнителей из BusinessProcessDirection (ManyToMany)."""
    job = _get_user_job(user)
    if not job:
        return []
    raw_ids = (
        BusinessProcessDirection.objects.filter(person_agreement=job)
        .values_list("person_executor__id", flat=True)
        .distinct()
    )
    return [jid for jid in raw_ids if jid is not None]


def can_user_see_approval_tab(user: Optional[DataBaseUser]) -> bool:
    """Определяет, показывать ли пользователю вкладку «На визировании»."""
    if not user:
        return False
    if user.is_superuser:
        return True
    job = _get_user_job(user)
    if job and getattr(job, "right_to_approval", False):
        return True
    if BusinessProcessRoutes.objects.filter(
        business_process_type="1",
        person_agreement=user,
    ).exists():
        return True
    if job and BusinessProcessDirection.objects.filter(person_agreement=job).exists():
        return True
    return ApprovalOficialMemoProcess.objects.filter(person_agreement=user).exists()


def _base_memos_qs():
    return ApprovalOficialMemoProcess.objects.filter(document__isnull=False).select_related(
        "document",
        "document__person",
        "document__purpose_trip",
        "person_executor",
        "person_agreement",
    ).prefetch_related("document__place_production_activity")


def _build_approval_queryset(user: DataBaseUser):
    qs = _base_memos_qs().filter(
        submit_for_approval=True,
        document_not_agreed=False,
        cancellation=False,
    )
    if user.is_superuser:
        return qs

    cond = Q(person_agreement=user)
    approvable_user_ids = _get_approvable_executor_user_ids(user)
    if approvable_user_ids:
        cond |= Q(
            person_agreement__isnull=True,
            person_executor_id__in=approvable_user_ids,
        )
    approvable_job_ids = _get_approvable_executor_job_ids(user)
    if approvable_job_ids:
        cond |= Q(
            person_agreement__isnull=True,
            person_executor__user_work_profile__job_id__in=approvable_job_ids,
        )
    return qs.filter(cond).distinct()


def _to_local_dt(dt: datetime.datetime) -> datetime.datetime:
    if timezone.is_aware(dt):
        return timezone.localtime(dt)
    return dt


def _year_bounds(year: int) -> Tuple[datetime.datetime, datetime.datetime]:
    start = datetime.datetime(year, 1, 1, 0, 0, 0)
    end = datetime.datetime(year + 1, 1, 1, 0, 0, 0)
    if timezone.is_naive(start):
        start = timezone.make_aware(start, timezone.get_current_timezone())
        end = timezone.make_aware(end, timezone.get_current_timezone())
    return start, end


def _month_bounds(year: int, month: int) -> Tuple[datetime.datetime, datetime.datetime]:
    start = datetime.datetime(year, month, 1, 0, 0, 0)
    if month == 12:
        end = datetime.datetime(year + 1, 1, 1, 0, 0, 0)
    else:
        end = datetime.datetime(year, month + 1, 1, 0, 0, 0)
    if timezone.is_naive(start):
        start = timezone.make_aware(start, timezone.get_current_timezone())
        end = timezone.make_aware(end, timezone.get_current_timezone())
    return start, end


def _build_archive_queryset(user: DataBaseUser):
    """Архив содержит только те СЗ/К, в которых сам сотрудник направлялся (document__person=user)."""
    return (
        _base_memos_qs()
        .filter(document__person=user)
        .filter(Q(accepted_accounting=True) | Q(cancellation=True))
        .distinct()
    )


def can_user_approve_memo(process: ApprovalOficialMemoProcess, user: Optional[DataBaseUser]) -> bool:
    """Проверяет, имеет ли пользователь право согласовать/отклонить конкретную СЗ."""
    if not user or not process:
        return False
    if process.document_not_agreed or process.cancellation or not process.submit_for_approval:
        return False
    if user.is_superuser or process.person_agreement_id == user.pk:
        return True
    job = _get_user_job(user)
    if job and getattr(job, "right_to_approval", False):
        return True
    if process.person_agreement_id is None and process.person_executor_id:
        if BusinessProcessRoutes.objects.filter(
            business_process_type="1",
            person_agreement=user,
            person_executor=process.person_executor_id,
        ).exists():
            return True
    if process.person_agreement_id is None and job:
        exec_job = _get_user_job(process.person_executor)
        if exec_job and BusinessProcessDirection.objects.filter(
            person_agreement=job,
            person_executor=exec_job,
        ).exists():
            return True
    return False


def can_user_view_memo(process: ApprovalOficialMemoProcess, user: Optional[DataBaseUser]) -> bool:
    """Проверяет право на просмотр карточки СЗ (защита от доступа к чужим документам)."""
    if not user or not process:
        return False
    if user.is_superuser:
        return True
    if process.person_executor_id == user.pk:
        return True
    if process.person_agreement_id == user.pk:
        return True
    if process.document and process.document.person_id == user.pk:
        return True
    return can_user_approve_memo(process, user)


def get_memo_stage_info(process: ApprovalOficialMemoProcess) -> Tuple[str, str]:
    """Возвращает кортеж (эмодзи-бейдж, текстовый статус) текущего этапа СЗ."""
    if process.cancellation:
        return "🚫", "Аннулирована"
    if process.accepted_accounting:
        return "✅", "Принята в бухгалтерии"
    if process.hr_accepted:
        return "✔️", "Проверена ОК"
    if process.originals_received:
        return "📎", "Оригиналы получены"
    if process.process_accepted:
        return "📜", "Издан приказ"
    if process.location_selected:
        return "🏠", "Проживание выбрано"
    if process.document_not_agreed:
        return "🟢", "Согласована"
    if process.submit_for_approval:
        return "⏳", "На согласовании"
    return "📝", "Черновик"


def _format_period(doc) -> str:
    if not doc:
        return "не указан"
    d_from = doc.period_from.strftime("%d.%m.%Y") if doc.period_from else "?"
    d_for = doc.period_for.strftime("%d.%m.%Y") if doc.period_for else "?"
    return f"{d_from} — {d_for}"


def _serialize_memo_brief(proc: ApprovalOficialMemoProcess) -> Dict[str, Any]:
    doc = proc.document
    badge, stage_text = get_memo_stage_info(proc)
    person_name = doc.person.title if (doc and doc.person and doc.person.title) else "Сотрудник"
    short_person = person_name.split()[0] if person_name else "Сотрудник"
    d_from = doc.period_from.strftime("%d.%m") if (doc and doc.period_from) else ""
    label = f"{short_person} ({d_from})" if d_from else short_person
    return {
        "id": proc.pk,
        "label": label,
        "person_name": person_name,
        "period_str": _format_period(doc),
        "badge": badge,
        "stage_text": stage_text,
    }


def _build_stages_tracker(process: ApprovalOficialMemoProcess) -> List[str]:
    if process.cancellation:
        return ["🚫 Документ аннулирован"]

    steps = [
        ("Подана на согласование", bool(process.submit_for_approval)),
        ("Согласована", bool(process.document_not_agreed)),
        ("Проживание выбрано", bool(process.location_selected)),
        ("Издан приказ", bool(process.process_accepted)),
        ("Оригиналы получены", bool(process.originals_received)),
        ("Проверена ОК", bool(process.hr_accepted)),
        ("Принята в бухгалтерии", bool(process.accepted_accounting)),
    ]

    lines: List[str] = []
    current_marked = False
    for label, done in steps:
        if done:
            lines.append(f"✅ {label}")
        elif not current_marked:
            lines.append(f"⏳ {label}")
            current_marked = True
        else:
            lines.append(f"⚪ {label}")
    return lines


@sync_to_async
def get_viewer_by_chat_id(chat_id: int) -> Optional[DataBaseUser]:
    """Получает активного пользователя портала по Telegram chat_id."""
    return (
        DataBaseUser.objects.filter(telegram_id=str(chat_id), is_active=True)
        .select_related("user_work_profile__job", "user_work_profile__divisions")
        .first()
    )


@sync_to_async
def fetch_memos_page_data(
    user: DataBaseUser,
    tab: str = "mine",
    page: int = 1,
    per_page: int = 5,
) -> Tuple[List[Dict[str, Any]], int, int, int, bool, str]:
    """Возвращает страницу служебных записок пользователя по вкладке.

    Returns:
        Tuple: (список, safe_page, total_pages, total_count, show_approval_tab, resolved_tab).
    """
    show_approval = can_user_see_approval_tab(user)
    resolved_tab = tab if tab in ("approval", "mine", "archive") else "mine"
    if resolved_tab == "approval" and not show_approval:
        resolved_tab = "mine"

    if resolved_tab == "approval":
        qs = _build_approval_queryset(user).order_by("-date_of_creation")
    elif resolved_tab == "archive":
        qs = _build_archive_queryset(user).order_by("-date_of_creation")
    else:  # mine
        qs = (
            _base_memos_qs()
            .filter(Q(document__person=user) | Q(person_executor=user))
            .filter(cancellation=False, accepted_accounting=False)
            .distinct()
            .order_by("-date_of_creation")
        )

    total_count = qs.count()
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    safe_page = min(max(1, page), total_pages)
    offset = (safe_page - 1) * per_page

    items = [_serialize_memo_brief(proc) for proc in qs[offset : offset + per_page]]
    return items, safe_page, total_pages, total_count, show_approval, resolved_tab


@sync_to_async
def fetch_archive_years(user: DataBaseUser) -> Tuple[List[Dict[str, int]], bool]:
    """Возвращает список лет архива СЗ с количеством записей (по убыванию года)."""
    show_approval = can_user_see_approval_tab(user)
    dates = _build_archive_queryset(user).values_list("date_of_creation", flat=True)
    counts: Dict[int, int] = {}
    for dt in dates:
        if dt is None:
            continue
        y = _to_local_dt(dt).year
        counts[y] = counts.get(y, 0) + 1
    years_list = [{"year": y, "count": counts[y]} for y in sorted(counts.keys(), reverse=True)]
    return years_list, show_approval


@sync_to_async
def fetch_archive_months(user: DataBaseUser, year: int) -> Tuple[List[Dict[str, Any]], bool]:
    """Возвращает список месяцев выбранного года архива СЗ (по убыванию месяца)."""
    show_approval = can_user_see_approval_tab(user)
    y_start, y_end = _year_bounds(year)
    dates = (
        _build_archive_queryset(user)
        .filter(date_of_creation__gte=y_start, date_of_creation__lt=y_end)
        .values_list("date_of_creation", flat=True)
    )
    counts: Dict[int, int] = {}
    for dt in dates:
        if dt is None:
            continue
        m = _to_local_dt(dt).month
        counts[m] = counts.get(m, 0) + 1
    months_list = [
        {"month": m, "label": MONTH_NAMES_RU.get(m, str(m)), "count": counts[m]}
        for m in sorted(counts.keys(), reverse=True)
    ]
    return months_list, show_approval


@sync_to_async
def fetch_archive_month_page(
    user: DataBaseUser,
    year: int,
    month: int,
    page: int = 1,
    per_page: int = 5,
) -> Tuple[List[Dict[str, Any]], int, int, int, bool]:
    """Возвращает страницу архивных СЗ за выбранные год и месяц."""
    show_approval = can_user_see_approval_tab(user)
    m_start, m_end = _month_bounds(year, month)
    qs = (
        _build_archive_queryset(user)
        .filter(date_of_creation__gte=m_start, date_of_creation__lt=m_end)
        .order_by("-date_of_creation")
    )
    total_count = qs.count()
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    safe_page = min(max(1, page), total_pages)
    offset = (safe_page - 1) * per_page

    items = [_serialize_memo_brief(proc) for proc in qs[offset : offset + per_page]]
    return items, safe_page, total_pages, total_count, show_approval


@sync_to_async
def fetch_default_memos_tab(user: DataBaseUser) -> str:
    """Выбирает вкладку по умолчанию: «approval», если есть СЗ на визировании, иначе «mine»."""
    if can_user_see_approval_tab(user) and _build_approval_queryset(user).exists():
        return "approval"
    return "mine"


@sync_to_async
def fetch_memo_card_data(process_id: int, user: DataBaseUser) -> Optional[Dict[str, Any]]:
    """Возвращает детальную карточку СЗ с проверкой прав доступа."""
    proc = _base_memos_qs().filter(pk=process_id).first()
    if not proc or not can_user_view_memo(proc, user):
        return None

    doc = proc.document
    badge, stage_text = get_memo_stage_info(proc)
    places = [p.name for p in doc.place_production_activity.all()] if doc else []
    places_str = ", ".join(places) if places else "не указано"
    purpose_str = str(doc.purpose_trip) if (doc and doc.purpose_trip) else "не указана"
    trip_type = doc.get_type_trip_display() if (doc and doc.type_trip) else ""
    accommodation = ""
    if proc.accommodation:
        accommodation = proc.get_accommodation_display()
    elif doc and doc.accommodation:
        accommodation = doc.get_accommodation_display()

    comments = (doc.comments or "").strip() if doc else ""
    if not comments:
        comments = (proc.comments_for_approval or "").strip()

    try:
        portal_url = MemoNotificationService.get_process_url(proc.pk)
    except Exception:
        portal_url = f"https://corp.barkol.ru/hr/bpmemo/{proc.pk}/update/"

    return {
        "id": proc.pk,
        "person_name": doc.person.title if (doc and doc.person and doc.person.title) else "Не указан",
        "executor_name": proc.person_executor.title if (proc.person_executor and proc.person_executor.title) else "Не указан",
        "agreement_name": proc.person_agreement.title if (proc.person_agreement and proc.person_agreement.title) else "Не назначен",
        "period_str": _format_period(doc),
        "places_str": places_str,
        "purpose_str": purpose_str,
        "trip_type": trip_type,
        "accommodation": accommodation,
        "comments": comments,
        "badge": badge,
        "stage_text": stage_text,
        "stages_tracker": _build_stages_tracker(proc),
        "can_approve": can_user_approve_memo(proc, user),
        "portal_url": portal_url,
    }


def format_memos_list_text(
    items: List[Dict[str, Any]],
    tab: str,
    page: int,
    total_pages: int,
    total_count: int,
) -> str:
    """Форматирует заголовок списка служебных записок в HTML."""
    if tab == "approval":
        title = "✍️ <b>Служебные записки на визировании</b>"
        empty = "Нет служебных записок, ожидающих вашего согласования."
    elif tab == "archive":
        title = "✅ <b>Архив служебных записок</b>"
        empty = "В архиве пока нет завершённых или аннулированных СЗ."
    else:
        title = "📤 <b>Мои служебные записки</b>"
        empty = "У вас нет активных служебных записок."

    if not items:
        return f"{title}\n\n{empty}"

    lines = [title, f"Всего: <b>{total_count}</b>"]
    if total_pages > 1:
        lines.append(f"<i>Страница {page} из {total_pages}</i>")
    lines.append("")
    lines.append("Выберите запись ниже для просмотра деталей и статуса:")
    return "\n".join(lines)


def format_archive_years_text(years: List[Dict[str, int]]) -> str:
    """Форматирует экран выбора года архива СЗ."""
    title = "✅ <b>Архив служебных записок</b>"
    if not years:
        return f"{title}\n\nВ архиве пока нет завершённых или аннулированных СЗ."
    return f"{title}\n\nВыберите год:"


def format_archive_months_text(year: int, months: List[Dict[str, Any]]) -> str:
    """Форматирует экран выбора месяца выбранного года архива СЗ."""
    title = f"✅ <b>Архив СЗ · {year} год</b>"
    if not months:
        return f"{title}\n\nЗа {year} год архивных записей не найдено."
    return f"{title}\n\nВыберите месяц:"


def format_archive_month_list_text(
    year: int,
    month: int,
    items: List[Dict[str, Any]],
    page: int,
    total_pages: int,
    total_count: int,
) -> str:
    """Форматирует список архивных СЗ за выбранные год и месяц."""
    month_label = MONTH_NAMES_RU.get(month, str(month))
    title = f"✅ <b>Архив СЗ · {month_label} {year}</b>"
    if not items:
        return f"{title}\n\nЗа этот месяц архивных записей не найдено."
    lines = [title, f"Всего: <b>{total_count}</b>"]
    if total_pages > 1:
        lines.append(f"<i>Страница {page} из {total_pages}</i>")
    lines.append("")
    lines.append("Выберите запись ниже для просмотра деталей и статуса:")
    return "\n".join(lines)


def format_memo_card_text(card: Dict[str, Any]) -> str:
    """Форматирует карточку служебной записки со статус-трекером этапов (HTML)."""
    person_name = html.escape(card.get("person_name") or "Не указан")
    executor_name = html.escape(card.get("executor_name") or "Не указан")
    agreement_name = html.escape(card.get("agreement_name") or "Не назначен")
    period_str = html.escape(card.get("period_str") or "не указан")
    places_str = html.escape(card.get("places_str") or "не указано")
    purpose_str = html.escape(card.get("purpose_str") or "не указана")
    stage_text = html.escape(card.get("stage_text") or "")
    badge = card.get("badge") or "📑"
    memo_id = card.get("id")

    lines = [
        f"📑 <b>Служебная записка #{memo_id}</b>",
        f"{badge} Статус: <b>{stage_text}</b>",
        "",
        f"👤 Сотрудник: <b>{person_name}</b>",
        f"📅 Период: <b>{period_str}</b>",
        f"📍 МПД: {places_str}",
        f"🎯 Цель: {purpose_str}",
    ]

    if card.get("trip_type"):
        lines.append(f"🗂 Тип: {html.escape(card['trip_type'])}")
    if card.get("accommodation"):
        lines.append(f"🏨 Проживание: {html.escape(card['accommodation'])}")
    lines.append(f"🧑‍💻 Инициатор: {executor_name}")
    lines.append(f"✍️ Согласующий: {agreement_name}")

    if card.get("comments"):
        lines.append(f"💬 Примечание: {html.escape(card['comments'])}")

    tracker = card.get("stages_tracker") or []
    if tracker:
        tracker_body = "\n".join(html.escape(line) for line in tracker)
        lines.append("")
        lines.append(f"<blockquote><b>Этапы процесса:</b>\n{tracker_body}</blockquote>")

    return "\n".join(lines)


async def handle_memos_command(
    message: types.Message,
    state: Optional[FSMContext] = None,
) -> None:
    """Точка входа в раздел служебных записок (/memos и кнопка меню)."""
    if state is not None:
        await state.clear()

    try:
        viewer = await get_viewer_by_chat_id(message.chat.id)
        if not viewer:
            await message.answer(
                "🔒 <b>Доступ ограничен</b>\n\n"
                "Раздел служебных записок доступен только привязанным сотрудникам компании.",
                reply_markup=get_main_menu(is_authenticated=False),
                parse_mode="HTML",
            )
            return

        default_tab = await fetch_default_memos_tab(viewer)
        items, safe_page, total_pages, total_count, show_approval, resolved_tab = (
            await fetch_memos_page_data(viewer, tab=default_tab, page=1)
        )
        await message.answer(
            format_memos_list_text(items, resolved_tab, safe_page, total_pages, total_count),
            reply_markup=get_memos_list_keyboard(
                active_tab=resolved_tab,
                page=safe_page,
                total_pages=total_pages,
                memos_list=items,
                show_approval_tab=show_approval,
            ),
            parse_mode="HTML",
        )
    except Exception:
        logger.exception("[TelegramBot:Memos] Ошибка открытия раздела СЗ для chat_id=%s", message.chat.id)
        await message.answer(
            "⚠️ Не удалось загрузить раздел служебных записок. Попробуйте позже или обратитесь к администратору.",
            parse_mode="HTML",
        )


@router.message(Command("memos"))
async def cmd_memos(message: types.Message, state: FSMContext) -> None:
    """Обрабатывает команду /memos."""
    await handle_memos_command(message, state=state)


@router.callback_query(F.data.startswith("memo_tab:"))
async def cb_memos_tab(callback: types.CallbackQuery, state: FSMContext) -> None:
    try:
        viewer = await get_viewer_by_chat_id(callback.from_user.id)
        if not viewer:
            await state.clear()
            await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
            return

        parts = (callback.data or "").split(":")
        tab = parts[1] if len(parts) > 1 else "mine"
        try:
            page = int(parts[2]) if len(parts) > 2 else 1
        except ValueError:
            page = 1

        if tab == "archive":
            years, show_approval = await fetch_archive_years(viewer)
            await callback.answer()
            if callback.message:
                await callback.message.edit_text(
                    format_archive_years_text(years),
                    reply_markup=get_memo_archive_years_keyboard(
                        years=years,
                        show_approval_tab=show_approval,
                    ),
                    parse_mode="HTML",
                )
            return

        items, safe_page, total_pages, total_count, show_approval, resolved_tab = (
            await fetch_memos_page_data(viewer, tab=tab, page=page)
        )
        await callback.answer()
        if callback.message:
            await callback.message.edit_text(
                format_memos_list_text(items, resolved_tab, safe_page, total_pages, total_count),
                reply_markup=get_memos_list_keyboard(
                    active_tab=resolved_tab,
                    page=safe_page,
                    total_pages=total_pages,
                    memos_list=items,
                    show_approval_tab=show_approval,
                ),
                parse_mode="HTML",
            )
    except Exception:
        logger.exception("[TelegramBot:Memos] Ошибка в cb_memos_tab data=%s user=%s", callback.data, callback.from_user.id)
        await callback.answer("Ошибка загрузки списка СЗ. Попробуйте позже.", show_alert=True)


@router.callback_query(F.data.startswith("memo_arch_y:"))
async def cb_memo_archive_year(callback: types.CallbackQuery, state: FSMContext) -> None:
    try:
        viewer = await get_viewer_by_chat_id(callback.from_user.id)
        if not viewer:
            await state.clear()
            await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
            return

        parts = (callback.data or "").split(":")
        try:
            year = int(parts[1])
        except (IndexError, ValueError):
            await callback.answer("Некорректный год.", show_alert=True)
            return

        months, show_approval = await fetch_archive_months(viewer, year=year)
        await callback.answer()
        if callback.message:
            await callback.message.edit_text(
                format_archive_months_text(year, months),
                reply_markup=get_memo_archive_months_keyboard(
                    year=year,
                    months=months,
                    show_approval_tab=show_approval,
                ),
                parse_mode="HTML",
            )
    except Exception:
        logger.exception("[TelegramBot:Memos] Ошибка в cb_memo_archive_year data=%s", callback.data)
        await callback.answer("Ошибка загрузки архива СЗ.", show_alert=True)


@router.callback_query(F.data.startswith("memo_arch_m:"))
async def cb_memo_archive_month(callback: types.CallbackQuery, state: FSMContext) -> None:
    try:
        viewer = await get_viewer_by_chat_id(callback.from_user.id)
        if not viewer:
            await state.clear()
            await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
            return

        parts = (callback.data or "").split(":")
        try:
            year = int(parts[1])
            month = int(parts[2])
        except (IndexError, ValueError):
            await callback.answer("Некорректная дата.", show_alert=True)
            return
        try:
            page = int(parts[3]) if len(parts) > 3 else 1
        except ValueError:
            page = 1

        items, safe_page, total_pages, total_count, show_approval = await fetch_archive_month_page(
            viewer, year=year, month=month, page=page
        )
        await callback.answer()
        if callback.message:
            await callback.message.edit_text(
                format_archive_month_list_text(year, month, items, safe_page, total_pages, total_count),
                reply_markup=get_memo_archive_list_keyboard(
                    year=year,
                    month=month,
                    page=safe_page,
                    total_pages=total_pages,
                    memos_list=items,
                    show_approval_tab=show_approval,
                ),
                parse_mode="HTML",
            )
    except Exception:
        logger.exception("[TelegramBot:Memos] Ошибка в cb_memo_archive_month data=%s", callback.data)
        await callback.answer("Ошибка загрузки архива СЗ.", show_alert=True)


@router.callback_query(F.data.startswith("memo_view:"))
async def cb_memo_view(callback: types.CallbackQuery, state: FSMContext) -> None:
    try:
        viewer = await get_viewer_by_chat_id(callback.from_user.id)
        if not viewer:
            await state.clear()
            await callback.answer("Сначала привяжите аккаунт сотрудника.", show_alert=True)
            return

        parts = (callback.data or "").split(":")
        try:
            process_id = int(parts[1])
        except (IndexError, ValueError):
            await callback.answer("Некорректный идентификатор СЗ.", show_alert=True)
            return

        back_tab = parts[2] if len(parts) > 2 else "mine"
        try:
            back_page = int(parts[3]) if len(parts) > 3 else 1
        except ValueError:
            back_page = 1

        card = await fetch_memo_card_data(process_id, viewer)
        if not card:
            await callback.answer("Служебная записка не найдена или доступ запрещён.", show_alert=True)
            return

        await callback.answer()
        if callback.message:
            await callback.message.edit_text(
                format_memo_card_text(card),
                reply_markup=get_memo_card_keyboard(
                    process_id=card["id"],
                    can_approve=card["can_approve"],
                    portal_url=card["portal_url"],
                    back_tab=back_tab,
                    back_page=back_page,
                ),
                parse_mode="HTML",
            )
    except Exception:
        logger.exception("[TelegramBot:Memos] Ошибка в cb_memo_view data=%s", callback.data)
        await callback.answer("Ошибка загрузки карточки СЗ.", show_alert=True)
