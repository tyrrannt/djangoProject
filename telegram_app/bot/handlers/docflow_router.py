# -*- coding: utf-8 -*-
"""Обработчик раздела СЭД (электронный документооборот) для Telegram и MAX ботов.

Предоставляет общие синхронные helper-функции (переиспользуемые `max_app`)
и aiogram 3 роутер для просмотра, согласования (ПЭП), ознакомления (ПЭП)
и возврата документов СЭД на доработку прямо из мессенджера.
"""

import html
import logging
from typing import Any, Dict, List, Optional, Tuple

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from asgiref.sync import sync_to_async
from django.conf import settings
from django.db.models import Q

from customers_app.models import DataBaseUser
from logistics_app.models import DocFlowDocument, DocFlowRouteStep
from logistics_app.services.docflow_routing_service import DocFlowRoutingService

logger = logging.getLogger(__name__)
router = Router(name="docflow_router")


class DocFlowReworkState(StatesGroup):
    """FSM-состояние ожидания комментария для возврата документа на доработку."""

    waiting_comment = State()


# ==============================================================================
# ОБЩИЕ СИНХРОННЫЕ ХЕЛПЕРЫ (ПЕРЕИСПОЛЬЗУЮТСЯ TELEGRAM И MAX БОТАМИ)
# ==============================================================================

def _get_user_by_tg_id_sync(telegram_id: int) -> Optional[DataBaseUser]:
    return DataBaseUser.objects.filter(telegram_id=telegram_id, is_active=True).first()


def _get_active_step_for_user(doc: DocFlowDocument, user: DataBaseUser) -> Optional[DocFlowRouteStep]:
    """Возвращает активный шаг маршрута, если пользователь уполномочен по нему действовать."""
    step = doc.route_steps.filter(status=DocFlowRouteStep.Status.IN_PROGRESS).order_by("step_order").first()
    if not step or doc.status != DocFlowDocument.Status.ON_APPROVAL:
        return None
    if user.is_superuser:
        return step
    if step.assigned_user_id == user.id:
        return step
    if step.assigned_users.filter(id=user.id).exists():
        return step
    profile = getattr(user, "user_work_profile", None)
    division_id = getattr(profile, "divisions_id", None) if profile else None
    if division_id and step.assigned_division_id == division_id:
        return step
    return None


def get_pending_docflow_for_user(user: DataBaseUser, limit: int = 10) -> List[Dict[str, Any]]:
    """Возвращает список документов СЭД, ожидающих согласования или ознакомления пользователем."""
    profile = getattr(user, "user_work_profile", None)
    division = getattr(profile, "divisions", None) if profile else None

    step_q = (
        Q(route_steps__status=DocFlowRouteStep.Status.IN_PROGRESS)
        & (
            Q(route_steps__assigned_user=user)
            | Q(route_steps__assigned_users=user)
            | (Q(route_steps__assigned_division=division) if division else Q())
        )
    )
    docs = (
        DocFlowDocument.objects.filter(status=DocFlowDocument.Status.ON_APPROVAL)
        .filter(step_q)
        .select_related("doc_type", "initiator")
        .prefetch_related("route_steps")
        .distinct()
        .order_by("-created_at")[:limit]
    )

    result: List[Dict[str, Any]] = []
    for doc in docs:
        step = doc.route_steps.filter(status=DocFlowRouteStep.Status.IN_PROGRESS).order_by("step_order").first()
        if not step:
            continue
        result.append({
            "id": str(doc.id),
            "reg_number": doc.reg_number or "Черновик",
            "title": doc.title,
            "doc_type": doc.doc_type.name if doc.doc_type else "",
            "step_name": step.step_name,
            "step_order": step.step_order,
            "is_acquaintance": step.is_acquaintance,
            "due_date": step.due_date.strftime("%d.%m.%Y %H:%M") if step.due_date else "—",
            "initiator": doc.initiator.title or doc.initiator.get_full_name() or doc.initiator.username,
        })
    return result


def get_docflow_card_data(user: DataBaseUser, doc_uuid: str) -> Optional[Dict[str, Any]]:
    """Возвращает данные карточки документа СЭД и доступного действия пользователя."""
    try:
        doc = (
            DocFlowDocument.objects.select_related("doc_type", "initiator", "responsible")
            .prefetch_related("route_steps")
            .get(id=doc_uuid)
        )
    except Exception:
        return None

    step = _get_active_step_for_user(doc, user)
    if not step and not (user.is_superuser or user.is_staff or user == doc.initiator or user == doc.responsible):
        return None

    portal_url = getattr(settings, "PORTAL_URL", "https://corp.barkol.ru").rstrip("/")
    return {
        "id": str(doc.id),
        "reg_number": doc.reg_number or "Черновик",
        "title": doc.title,
        "status_display": doc.get_status_display(),
        "doc_type": doc.doc_type.name if doc.doc_type else "",
        "initiator": doc.initiator.title or doc.initiator.get_full_name() or doc.initiator.username,
        "description": (doc.description or "").strip()[:500],
        "step_name": step.step_name if step else "",
        "step_order": step.step_order if step else 0,
        "is_acquaintance": step.is_acquaintance if step else False,
        "can_act": step is not None,
        "due_date": step.due_date.strftime("%d.%m.%Y %H:%M") if (step and step.due_date) else "—",
        "url": f"{portal_url}/logistics/docflow/{doc.id}/",
    }


def format_docflow_card_text(card: Dict[str, Any], fmt: str = "html") -> str:
    """Форматирует карточку документа для Telegram (html) или MAX (markdown)."""
    if fmt == "markdown":
        lines = [
            f"📂 **Документ СЭД {card['reg_number']}**",
            f"**Тема:** {card['title']}",
            f"**Вид:** {card['doc_type']}",
            f"**Статус:** {card['status_display']}",
            f"**Инициатор:** {card['initiator']}",
        ]
        if card.get("step_name"):
            kind = "Ознакомление" if card.get("is_acquaintance") else "Согласование"
            lines.append(f"**Этап ({kind}):** {card['step_order']}. {card['step_name']}")
            lines.append(f"**Срок SLA:** до {card['due_date']}")
        if card.get("description"):
            lines.append(f"\n_{card['description']}_")
        return "\n".join(lines)

    lines = [
        f"📂 <b>Документ СЭД {html.escape(card['reg_number'])}</b>",
        f"<b>Тема:</b> {html.escape(card['title'])}",
        f"<b>Вид:</b> {html.escape(card['doc_type'])}",
        f"<b>Статус:</b> {html.escape(card['status_display'])}",
        f"<b>Инициатор:</b> {html.escape(card['initiator'])}",
    ]
    if card.get("step_name"):
        kind = "Ознакомление" if card.get("is_acquaintance") else "Согласование"
        lines.append(f"<b>Этап ({kind}):</b> {card['step_order']}. {html.escape(card['step_name'])}")
        lines.append(f"<b>Срок SLA:</b> до {html.escape(card['due_date'])}")
    if card.get("description"):
        lines.append(f"\n<i>{html.escape(card['description'])}</i>")
    return "\n".join(lines)


def execute_bot_docflow_approve(
    user: DataBaseUser,
    doc_uuid: str,
    source: str = "Telegram Bot",
) -> Tuple[bool, str]:
    """Выполняет согласование или подтверждение ознакомления (ПЭП) из мессенджера."""
    try:
        doc = DocFlowDocument.objects.get(id=doc_uuid)
    except Exception:
        return False, "Документ не найден."

    step = _get_active_step_for_user(doc, user)
    if not step:
        return False, "Нет активного этапа для вашего согласования/ознакомления по этому документу."

    try:
        res = DocFlowRoutingService.process_approval(
            document=doc,
            step=step,
            user=user,
            comment=f"Подтверждено через {source}",
            user_agent=source,
        )
        if step.is_acquaintance:
            return True, f"Ознакомление с документом {doc.reg_number or doc.title} зафиксировано (ПЭП)."
        if res.get("status") == "completed":
            return True, f"Документ {doc.reg_number or doc.title} полностью согласован (ПЭП)!"
        return True, f"Ваша виза ПЭП по документу {doc.reg_number or doc.title} успешно наложена."
    except Exception as exc:
        logger.warning("DocFlow bot approve error (%s): %s", doc_uuid, exc)
        return False, f"Ошибка выполнения действия: {exc}"


def execute_bot_docflow_rework(
    user: DataBaseUser,
    doc_uuid: str,
    comment: str,
    source: str = "Telegram Bot",
) -> Tuple[bool, str]:
    """Возвращает документ СЭД на доработку автору с указанным комментарием."""
    comment = (comment or "").strip()
    if not comment:
        return False, "Необходимо указать текст замечаний."

    try:
        doc = DocFlowDocument.objects.get(id=doc_uuid)
    except Exception:
        return False, "Документ не найден."

    step = _get_active_step_for_user(doc, user)
    if not step:
        return False, "Нет активного этапа для возврата на доработку."
    if step.is_acquaintance:
        return False, "Этап ознакомления не предполагает возврат на доработку. Нажмите «Ознакомлен (ПЭП)»."

    try:
        DocFlowRoutingService.process_rework_return(
            document=doc,
            step=step,
            user=user,
            comment=comment,
            user_agent=source,
        )
        return True, f"Документ {doc.reg_number or doc.title} возвращён автору на доработку."
    except Exception as exc:
        logger.warning("DocFlow bot rework error (%s): %s", doc_uuid, exc)
        return False, f"Ошибка возврата на доработку: {exc}"


# ==============================================================================
# TELEGRAM AIOGRAM 3 ОБРАБОТЧИКИ
# ==============================================================================

def _build_tg_list_kb(items: List[Dict[str, Any]]) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    for item in items:
        prefix = "👁️" if item["is_acquaintance"] else "📑"
        label = f"{prefix} {item['reg_number']} — {item['title'][:28]}"
        rows.append([InlineKeyboardButton(text=label, callback_data=f"docflow_view:{item['id']}")])
    portal_url = getattr(settings, "PORTAL_URL", "https://corp.barkol.ru").rstrip("/")
    rows.append([InlineKeyboardButton(text="🌐 Открыть реестр СЭД", url=f"{portal_url}/logistics/docflow/")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _build_tg_card_kb(card: Dict[str, Any]) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    if card.get("can_act"):
        if card.get("is_acquaintance"):
            rows.append([InlineKeyboardButton(text="👁️ Ознакомлен (ПЭП)", callback_data=f"docflow_ack:{card['id']}")])
        else:
            rows.append([
                InlineKeyboardButton(text="✅ Согласовать (ПЭП)", callback_data=f"docflow_ok:{card['id']}"),
                InlineKeyboardButton(text="↩️ На доработку", callback_data=f"docflow_rw:{card['id']}"),
            ])
    rows.append([InlineKeyboardButton(text="🌐 Открыть на портале", url=card["url"])])
    rows.append([InlineKeyboardButton(text="⬅️ К списку СЭД", callback_data="docflow_list")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _send_docflow_list(target_msg: Message, tg_id: int, edit: bool = False) -> None:
    user = await sync_to_async(_get_user_by_tg_id_sync)(tg_id)
    if not user:
        await target_msg.answer("Аккаунт не привязан. Используйте /start для привязки.")
        return
    items = await sync_to_async(get_pending_docflow_for_user)(user)
    if not items:
        text = "📂 <b>СЭД — На согласовании</b>\n\nДокументов, требующих вашего согласования или ознакомления, сейчас нет."
    else:
        text = f"📂 <b>СЭД — Требуют вашего решения ({len(items)})</b>\n\nВыберите документ:"
    kb = _build_tg_list_kb(items)
    if edit:
        await target_msg.edit_text(text, reply_markup=kb, parse_mode="HTML")
    else:
        await target_msg.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(Command("docflow"))
@router.message(F.text == "📂 СЭД")
async def cmd_docflow(message: Message, state: FSMContext) -> None:
    await state.clear()
    await _send_docflow_list(message, message.from_user.id, edit=False)


@router.callback_query(F.data == "docflow_list")
async def cb_docflow_list(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    await _send_docflow_list(callback.message, callback.from_user.id, edit=True)


@router.callback_query(F.data.startswith("docflow_view:"))
async def cb_docflow_view(callback: CallbackQuery) -> None:
    doc_uuid = callback.data.split(":", 1)[1]
    user = await sync_to_async(_get_user_by_tg_id_sync)(callback.from_user.id)
    if not user:
        await callback.answer("Аккаунт не привязан.", show_alert=True)
        return
    card = await sync_to_async(get_docflow_card_data)(user, doc_uuid)
    if not card:
        await callback.answer("Документ недоступен или уже обработан.", show_alert=True)
        return
    await callback.answer()
    await callback.message.edit_text(
        format_docflow_card_text(card, fmt="html"),
        reply_markup=_build_tg_card_kb(card),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("docflow_ok:") | F.data.startswith("docflow_ack:"))
async def cb_docflow_approve(callback: CallbackQuery) -> None:
    doc_uuid = callback.data.split(":", 1)[1]
    user = await sync_to_async(_get_user_by_tg_id_sync)(callback.from_user.id)
    if not user:
        await callback.answer("Аккаунт не привязан.", show_alert=True)
        return
    ok, msg = await sync_to_async(execute_bot_docflow_approve)(user, doc_uuid, "Telegram Bot")
    await callback.answer(msg[:190], show_alert=not ok)
    if ok:
        await _send_docflow_list(callback.message, callback.from_user.id, edit=True)


@router.callback_query(F.data.startswith("docflow_rw:"))
async def cb_docflow_rework_start(callback: CallbackQuery, state: FSMContext) -> None:
    doc_uuid = callback.data.split(":", 1)[1]
    await state.set_state(DocFlowReworkState.waiting_comment)
    await state.update_data(doc_uuid=doc_uuid)
    await callback.answer()
    cancel_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"docflow_view:{doc_uuid}")]
    ])
    await callback.message.answer(
        "↩️ <b>Возврат на доработку</b>\n\nНапишите текстом замечания для автора документа:",
        reply_markup=cancel_kb,
        parse_mode="HTML",
    )


@router.message(DocFlowReworkState.waiting_comment)
async def msg_docflow_rework_comment(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    doc_uuid = data.get("doc_uuid")
    await state.clear()
    if not doc_uuid:
        return
    user = await sync_to_async(_get_user_by_tg_id_sync)(message.from_user.id)
    if not user:
        await message.answer("Аккаунт не привязан.")
        return
    ok, msg = await sync_to_async(execute_bot_docflow_rework)(user, doc_uuid, message.text or "", "Telegram Bot")
    prefix = "✅" if ok else "⚠️"
    await message.answer(f"{prefix} {msg}")
    await _send_docflow_list(message, message.from_user.id, edit=False)
