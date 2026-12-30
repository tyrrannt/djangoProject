# -*- coding: utf-8 -*-
"""Диспетчер событий MAX-бота «БАРКОЛ» (Long Polling).

Переиспользует проверенную бизнес-логику из telegram_app.bot.handlers.*
и telegram_app.services.ai_bot_service для 100% паритета функций.
"""

import asyncio
import datetime
import html
import inspect
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from asgiref.sync import SyncToAsync, sync_to_async
from django.db import InterfaceError, OperationalError, close_old_connections, connections
from django.db.models import Q
from django.utils import timezone

from customers_app.models import DataBaseUser
from administration_app.utils import get_today_data_delta
from hrdepartment_app.models import ApprovalOficialMemoProcess
from max_app.bot import keyboards as kb
from max_app.bot.client import MaxBotClient
from max_app.models import MaxChat
from max_app.services.binding_service import verify_binding_token
from max_app.services.max_service import UniversalMaxService
from telegram_app.bot.handlers import (
    ai_router,
    birthdays_router,
    contacts_router,
    docflow_router,
    flight_router,
    memos_router,
    tasks_router,
)
from telegram_app.services import ai_bot_service

logger = logging.getLogger(__name__)


async def _call_maybe_async(fn, *args, **kwargs):
    """Вызывает синхронную/async функцию с защитой от протухших соединений MariaDB/MySQL."""
    is_async = inspect.iscoroutinefunction(fn) or isinstance(fn, SyncToAsync)

    def _run_sync():
        close_old_connections()
        return fn(*args, **kwargs)

    for attempt in (1, 2):
        try:
            if is_async:
                await sync_to_async(close_old_connections)()
                return await fn(*args, **kwargs)
            return await sync_to_async(_run_sync)()
        except (OperationalError, InterfaceError):
            if attempt == 2:
                raise
            logger.warning("[MaxBot] Потеряно соединение с БД, переподключаюсь и повторяю запрос...")
            await sync_to_async(connections.close_all)()

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_VCARD_TEL_RE = re.compile(r"TEL[^:\r\n]*:([^\r\n]+)", re.IGNORECASE)
_WORK_PHONE_FIELDS = ("work_phone", "work_mobile_phone", "corporate_phone", "mobile_work_phone")

BOT_COMMANDS: List[Dict[str, str]] = [
    {"name": "menu", "description": "Главное меню"},
    {"name": "tasks", "description": "Мои задачи и поручения"},
    {"name": "memos", "description": "Служебные записки и архив"},
    {"name": "docflow", "description": "СЭД: согласование и ознакомление"},
    {"name": "contacts", "description": "Справочник коллег"},
    {"name": "birthdays", "description": "Дни рождения сотрудников"},
    {"name": "flight", "description": "Лётный план, МПД и метео"},
    {"name": "profile", "description": "Профиль и настройки уведомлений"},
    {"name": "help", "description": "Справка по командам и AI"},
]


# ---------------------------------------------------------------------------
# Синхронные ORM-хелперы (выполняются через sync_to_async)
# ---------------------------------------------------------------------------

def get_user_by_max_id(max_user_id: str) -> Optional[DataBaseUser]:
    uid = str(max_user_id or "").strip()
    if not uid:
        return None
    return (
        DataBaseUser.objects.select_related(
            "user_work_profile",
            "user_work_profile__job",
            "user_work_profile__divisions",
        )
        .filter(max_id=uid, is_active=True)
        .first()
    )


def get_or_create_max_chat(user: DataBaseUser, max_user_id: str, chat_id: str = "") -> MaxChat:
    ref_val = (getattr(user, "person_ref_key", "") or getattr(user, "ref_key", "") or "").strip()
    chat_obj, created = MaxChat.objects.update_or_create(
        max_user_id=str(max_user_id).strip(),
        defaults={
            "chat_id": str(chat_id or "").strip(),
            "ref_key": ref_val,
            "is_active": True,
        },
    )
    return chat_obj


def bind_user_to_max(user: DataBaseUser, max_user_id: str, chat_id: str = "") -> DataBaseUser:
    uid_str = str(max_user_id).strip()
    # Освобождаем прежнюю привязку этого max_id у другого пользователя (если была)
    DataBaseUser.objects.filter(max_id=uid_str).exclude(pk=user.pk).update(max_id="")
    user.max_id = uid_str
    user.save(update_fields=["max_id"])
    get_or_create_max_chat(user, uid_str, chat_id=chat_id)
    return user


def find_active_user_by_uin(uin_text: str) -> Optional[DataBaseUser]:
    clean = str(uin_text or "").strip().strip("'\"`")
    if not clean:
        return None
    return (
        DataBaseUser.objects.filter(is_active=True)
        .filter(Q(ref_key__iexact=clean) | Q(person_ref_key__iexact=clean))
        .first()
    )


def normalize_phone_10(raw_phone: str) -> str:
    """Оставляет только цифры и возвращает последние 10 цифр (или '' если цифр < 10)."""
    digits = re.sub(r"\D", "", str(raw_phone or ""))
    if len(digits) < 10:
        return ""
    return digits[-10:]


def extract_phone_from_contact_attachment(att_payload: Dict[str, Any]) -> str:
    """Извлекает номер телефона из payload вложения contact (vcf_info или phone)."""
    if not isinstance(att_payload, dict):
        return ""
    vcf_info = str(att_payload.get("vcf_info") or "")
    if vcf_info:
        match = _VCARD_TEL_RE.search(vcf_info)
        if match:
            return match.group(1).strip()
    return str(att_payload.get("phone") or "").strip()


def find_active_user_by_phone(raw_phone: str) -> Tuple[Optional[DataBaseUser], str]:
    """Ищет активного сотрудника по последним 10 цифрам номера телефона.

    Приоритет:
    1) рабочий мобильный номер (если такое поле есть на DataBaseUser / DataBaseUserWorkProfile);
    2) личный номер `personal_phone`.

    Возвращает `(user, status)`, где status in ("ok_work", "ok_personal", "ambiguous", "not_found").
    """
    target = normalize_phone_10(raw_phone)
    if not target:
        return None, "not_found"

    users = list(
        DataBaseUser.objects.filter(is_active=True).select_related("user_work_profile")
    )

    work_matches: List[DataBaseUser] = []
    personal_matches: List[DataBaseUser] = []
    for u in users:
        wp = getattr(u, "user_work_profile", None)
        work_matched = False
        for field_name in _WORK_PHONE_FIELDS:
            val_user = getattr(u, field_name, "")
            if val_user and normalize_phone_10(str(val_user)) == target:
                work_matched = True
                break
            if wp is not None:
                val_wp = getattr(wp, field_name, "")
                if val_wp and normalize_phone_10(str(val_wp)) == target:
                    work_matched = True
                    break
        if work_matched:
            work_matches.append(u)
            continue

        personal_val = getattr(u, "personal_phone", "")
        if personal_val and normalize_phone_10(str(personal_val)) == target:
            personal_matches.append(u)

    if len(work_matches) == 1:
        return work_matches[0], "ok_work"
    if len(work_matches) > 1:
        return None, "ambiguous"
    if len(personal_matches) == 1:
        return personal_matches[0], "ok_personal"
    if len(personal_matches) > 1:
        return None, "ambiguous"
    return None, "not_found"


def unlink_max_user(max_user_id: str) -> bool:
    uid_str = str(max_user_id).strip()
    user = DataBaseUser.objects.filter(max_id=uid_str).first()
    if user:
        user.max_id = ""
        user.save(update_fields=["max_id"])
    MaxChat.objects.filter(max_user_id=uid_str).update(is_active=False)
    return bool(user)


def toggle_max_notification(max_user_id: str, category: str) -> Optional[MaxChat]:
    field_map = {
        "tasks": "notify_tasks",
        "memos": "notify_memos",
        "birthdays": "notify_birthdays",
    }
    field = field_map.get(category)
    if not field:
        return None
    chat_obj = MaxChat.objects.filter(max_user_id=str(max_user_id).strip()).first()
    if not chat_obj:
        user = get_user_by_max_id(max_user_id)
        if not user:
            return None
        chat_obj = get_or_create_max_chat(user, max_user_id)
    new_val = not bool(getattr(chat_obj, field, True))
    setattr(chat_obj, field, new_val)
    chat_obj.save(update_fields=[field, "updated_at"])
    return chat_obj


def get_max_profile_data(max_user_id: str) -> Tuple[Optional[DataBaseUser], Optional[MaxChat]]:
    user = get_user_by_max_id(max_user_id)
    chat_obj = MaxChat.objects.filter(max_user_id=str(max_user_id).strip()).first()
    return user, chat_obj


def format_max_profile_text(user: DataBaseUser, max_user_id: str) -> str:
    fio = html.escape(user.title or f"{user.last_name} {user.first_name} {user.surname}".strip())
    job_name = "Не указана"
    div_name = "Не указано"
    int_phone = "-"
    experience_line = ""

    wp = getattr(user, "user_work_profile", None)
    if wp:
        if wp.job:
            job_name = wp.job.name
        if wp.divisions:
            div_name = wp.divisions.name
        if wp.internal_phone:
            int_phone = wp.internal_phone
        start_date = getattr(wp, "seniority_start_date", None) or getattr(wp, "date_of_employment", None)
        if start_date and getattr(start_date, "year", 0) > 1901:
            try:
                exp_str = get_today_data_delta(start_date, 0)
                if exp_str:
                    experience_line = f"⏳ <b>Стаж:</b> {html.escape(str(exp_str))}\n"
            except Exception as exp_err:
                logger.warning("[MaxBot:Profile] Ошибка расчёта стажа для user_id=%s: %s", user.pk, exp_err)

    job_safe = html.escape(str(job_name))
    div_safe = html.escape(str(div_name))
    email = html.escape(str(user.email or "Не указан"))
    personal_phone = html.escape(str(user.personal_phone or "-"))
    service_num = html.escape(str(user.service_number or "-"))
    int_phone_safe = html.escape(str(int_phone))

    return (
        f"⚙️ <b>Профиль сотрудника: {fio}</b>\n\n"
        f"🏢 {div_safe}\n"
        f"💼 {job_safe}\n"
        f"{experience_line}"
        f"🔢 <b>Табельный номер:</b> <code>{service_num}</code>\n\n"
        f"📧 <b>Корп. почта:</b> <code>{email}</code>\n"
        f"📞 <b>Телефоны:</b> вн. <code>{int_phone_safe}</code> | моб. <code>{personal_phone}</code>\n\n"
        f"🆔 <b>MAX ID:</b> <code>{html.escape(str(max_user_id))}</code>\n"
        f"Статус: 🟢 <b>Подключен к порталу БАРКОЛ</b>"
    )


def execute_memo_approval(process_id: int, user: DataBaseUser, approve: bool) -> Tuple[bool, str]:
    """Согласовывает или отклоняет служебную записку в рамках прав сотрудника."""
    process = (
        ApprovalOficialMemoProcess.objects.select_related("document", "document__person")
        .filter(pk=process_id)
        .first()
    )
    if not process:
        return False, "Служебная записка не найдена."
    if not memos_router.can_user_approve_memo(process, user):
        return False, "У Вас нет прав на согласование этой СЗ на текущем этапе."

    process.process_accepted = bool(approve)
    process.accepted_date = timezone.now()
    if approve:
        process.save(update_fields=["process_accepted", "accepted_date"])
        try:
            from hrdepartment_app.services.memo_notification_service import MemoNotificationService
            MemoNotificationService.dispatch_event(process.pk, "APPROVED", actor_id=user.pk)
        except Exception as exc:
            logger.warning("[MaxBot] Ошибка dispatch APPROVED для СЗ %s: %s", process_id, exc)
        return True, f"✅ Служебная записка #{process_id} согласована."
    else:
        process.cancellation = True
        process.save(update_fields=["process_accepted", "accepted_date", "cancellation"])
        try:
            from hrdepartment_app.services.memo_notification_service import MemoNotificationService
            MemoNotificationService.dispatch_event(process.pk, "REJECTED", actor_id=user.pk)
        except Exception as exc:
            logger.warning("[MaxBot] Ошибка dispatch REJECTED для СЗ %s: %s", process_id, exc)
        return True, f"❌ Служебная записка #{process_id} отклонена."


# ---------------------------------------------------------------------------
# Асинхронный диспетчер
# ---------------------------------------------------------------------------

class MaxBotDispatcher:
    """Обработчик обновлений Long Polling для MAX-бота «БАРКОЛ»."""

    def __init__(self, client: MaxBotClient) -> None:
        self.client = client
        # Простое состояние FSM в памяти: max_user_id -> {"mode": ..., ...}
        self._states: Dict[str, Dict[str, Any]] = {}

    def _get_state(self, uid: str) -> Dict[str, Any]:
        return self._states.get(uid) or {}

    def _set_state(self, uid: str, data: Dict[str, Any]) -> None:
        self._states[uid] = data

    def _clear_state(self, uid: str) -> None:
        self._states.pop(uid, None)

    async def _get_channel_url(self) -> str:
        return await _call_maybe_async(UniversalMaxService.get_channel_invite_url_sync)

    async def _send_unauth(self, chat_id: str, user_id: str) -> None:
        text = (
            "<b>🔒 Аккаунт не привязан</b>\n\n"
            "Нажмите кнопку <b>«📱 Подтвердить по номеру телефона»</b> ниже — "
            "бот автоматически найдёт ваш профиль сотрудника.\n\n"
            "Или привяжите аккаунт на портале "
            "<a href=\"https://corp.barkol.ru\">corp.barkol.ru</a> "
            "(<i>Профиль → Боты и статистика</i>: в 1 клик, по QR-коду или отправив сюда резервный УИН)."
        )
        await self.client.send_message(
            chat_id=chat_id or None,
            user_id=user_id,
            text=text,
            buttons=kb.unauth_bind_kb(),
        )

    async def _respond(
        self,
        callback_id: Optional[str],
        chat_id: str,
        user_id: str,
        text: str,
        buttons: Optional[List[List[Dict[str, Any]]]] = None,
        notification: Optional[str] = None,
    ) -> None:
        if callback_id:
            await self.client.answer_callback(
                callback_id=callback_id,
                text=text,
                buttons=buttons,
                notification=notification,
            )
        else:
            await self.client.send_message(
                chat_id=chat_id or None,
                user_id=user_id,
                text=text,
                buttons=buttons,
            )

    # --- Главная точка входа ---
    async def handle_update(self, update: Dict[str, Any]) -> None:
        upd_type = str(update.get("update_type") or "").strip()
        logger.info("[MaxBot] Входящее событие: update_type=%s", upd_type)
        print(f"[MaxBot] Входящее событие: {upd_type}", flush=True)
        try:
            if upd_type == "bot_started":
                await self._on_bot_started(update)
            elif upd_type == "message_created":
                await self._on_message_created(update)
            elif upd_type == "message_callback":
                await self._on_message_callback(update)
        except Exception as exc:
            logger.exception("[MaxBot] Ошибка обработки update_type=%s: %s", upd_type, exc)
            print(f"[MaxBot] ОШИБКА обработки {upd_type}: {exc}", flush=True)

    # --- bot_started (включая deep-link ?start=maxlink_...) ---
    async def _on_bot_started(self, update: Dict[str, Any]) -> None:
        user_obj = update.get("user") or {}
        max_user_id = str(user_obj.get("user_id") or "").strip()
        chat_id = str(update.get("chat_id") or "").strip()
        payload = str(update.get("payload") or "").strip()

        if not max_user_id:
            return

        if payload.startswith("maxlink_"):
            portal_uid = await _call_maybe_async(verify_binding_token, payload)
            if portal_uid is None:
                await self.client.send_message(
                    chat_id=chat_id or None,
                    user_id=max_user_id,
                    text=(
                        "<b>⚠️ Ссылка привязки недействительна или устарела.</b>\n"
                        "Сформируйте новую ссылку в профиле на портале corp.barkol.ru."
                    ),
                )
                return
            portal_user = await _call_maybe_async(
                lambda: DataBaseUser.objects.filter(pk=portal_uid, is_active=True).first()
            )
            if not portal_user:
                await self.client.send_message(
                    chat_id=chat_id or None,
                    user_id=max_user_id,
                    text="<b>🔒 Учётная запись сотрудника не активна.</b>",
                )
                return
            await _call_maybe_async(bind_user_to_max, portal_user, max_user_id, chat_id)
            fio = getattr(portal_user, "title", "") or portal_user.get_full_name()
            ch_url = await self._get_channel_url()
            await self.client.send_message(
                chat_id=chat_id or None,
                user_id=max_user_id,
                text=(
                    f"<b>✅ Аккаунт успешно привязан!</b>\n\n"
                    f"Добро пожаловать, <b>{html.escape(str(fio))}</b>.\n"
                    "Выберите нужный раздел:"
                ),
                buttons=kb.main_menu_kb(ch_url),
            )
            return

        user = await _call_maybe_async(get_user_by_max_id, max_user_id)
        if user:
            await self._send_main_menu(chat_id, max_user_id, user)
        else:
            await self._send_unauth(chat_id, max_user_id)

    async def _send_main_menu(
        self,
        chat_id: str,
        user_id: str,
        user: DataBaseUser,
        callback_id: Optional[str] = None,
    ) -> None:
        fio = getattr(user, "title", "") or user.get_full_name() or user.username
        text = (
            f"<b>✈ Корпоративный бот «БАРКОЛ»</b>\n"
            f"Здравствуйте, <b>{html.escape(str(fio))}</b>!\n\n"
            "Выберите раздел или отправьте голосовое сообщение (для задачи) / фото документа:"
        )
        ch_url = await self._get_channel_url()
        await self._respond(callback_id, chat_id, user_id, text, buttons=kb.main_menu_kb(ch_url))

    # --- message_created ---
    async def _on_message_created(self, update: Dict[str, Any]) -> None:
        message = update.get("message") or {}
        sender = message.get("sender") or {}
        if sender.get("is_bot"):
            return
        max_user_id = str(sender.get("user_id") or "").strip()
        recipient = message.get("recipient") or {}
        chat_id = str(recipient.get("chat_id") or "").strip()
        body = message.get("body") or {}
        text = str(body.get("text") or "").strip()
        attachments = body.get("attachments") or []

        if not max_user_id:
            return

        # Обработка команды /start с аргументом или прямого токена maxlink_...
        if text.startswith("/start "):
            arg = text.split(None, 1)[1].strip()
            await self._on_bot_started(
                {"user": {"user_id": max_user_id}, "chat_id": chat_id, "payload": arg}
            )
            return
        if text.startswith("maxlink_"):
            await self._on_bot_started(
                {"user": {"user_id": max_user_id}, "chat_id": chat_id, "payload": text}
            )
            return

        user = await _call_maybe_async(get_user_by_max_id, max_user_id)
        if not user:
            # Привязка по подтверждённому контакту (кнопка request_contact)
            if attachments:
                for att in attachments:
                    if not isinstance(att, dict):
                        continue
                    if str(att.get("type") or "").lower() != "contact":
                        continue
                    att_payload = att.get("payload") or {}
                    max_info = att_payload.get("max_info") if isinstance(att_payload, dict) else None
                    if isinstance(max_info, dict) and max_info.get("user_id") is not None:
                        if str(max_info.get("user_id")).strip() != max_user_id:
                            await self.client.send_message(
                                chat_id=chat_id or None,
                                user_id=max_user_id,
                                text=(
                                    "<b>⚠ Передан чужой контакт.</b>\n"
                                    "Нажмите кнопку <b>«📱 Подтвердить по номеру телефона»</b> ниже."
                                ),
                                buttons=kb.unauth_bind_kb(),
                            )
                            return
                    phone_raw = extract_phone_from_contact_attachment(att_payload)
                    matched, status = await _call_maybe_async(find_active_user_by_phone, phone_raw)
                    if matched and status in ("ok_work", "ok_personal"):
                        await _call_maybe_async(bind_user_to_max, matched, max_user_id, chat_id)
                        fio = getattr(matched, "title", "") or matched.get_full_name()
                        ch_url = await self._get_channel_url()
                        src_label = "рабочему" if status == "ok_work" else "личному"
                        await self.client.send_message(
                            chat_id=chat_id or None,
                            user_id=max_user_id,
                            text=(
                                f"<b>✅ Аккаунт привязан по {src_label} номеру телефона!</b>\n\n"
                                f"Добро пожаловать, <b>{html.escape(str(fio))}</b>.\n"
                                "Выберите нужный раздел:"
                            ),
                            buttons=kb.main_menu_kb(ch_url),
                        )
                        return
                    if status == "ambiguous":
                        await self.client.send_message(
                            chat_id=chat_id or None,
                            user_id=max_user_id,
                            text=(
                                "<b>⚠ Этот номер указан у нескольких сотрудников.</b>\n"
                                "Для безопасности подключитесь через портал "
                                "<a href=\"https://corp.barkol.ru\">corp.barkol.ru</a> "
                                "(в 1 клик / QR / УИН) или обратитесь в ИА отдел."
                            ),
                            buttons=kb.unauth_bind_kb(),
                        )
                        return
                    await self.client.send_message(
                        chat_id=chat_id or None,
                        user_id=max_user_id,
                        text=(
                            "<b>❌ Номер телефона не найден среди активных сотрудников.</b>\n"
                            "Проверьте номер в профиле на <a href=\"https://corp.barkol.ru\">corp.barkol.ru</a> "
                            "и подключитесь в 1 клик, по QR-коду или по УИН."
                        ),
                        buttons=kb.unauth_bind_kb(),
                    )
                    return

            # Резервная привязка по УИН
            if _UUID_RE.match(text):
                matched = await _call_maybe_async(find_active_user_by_uin, text)
                if matched:
                    await _call_maybe_async(bind_user_to_max, matched, max_user_id, chat_id)
                    fio = getattr(matched, "title", "") or matched.get_full_name()
                    ch_url = await self._get_channel_url()
                    await self.client.send_message(
                        chat_id=chat_id or None,
                        user_id=max_user_id,
                        text=f"<b>✅ Аккаунт привязан по УИН!</b>\nДобро пожаловать, <b>{html.escape(str(fio))}</b>.",
                        buttons=kb.main_menu_kb(ch_url),
                    )
                    return
                await self.client.send_message(
                    chat_id=chat_id or None,
                    user_id=max_user_id,
                    text="<b>❌ Активный сотрудник с таким УИН не найден.</b>",
                )
                return
            await self._send_unauth(chat_id, max_user_id)
            return

        # Обновляем chat_id при необходимости
        await _call_maybe_async(get_or_create_max_chat, user, max_user_id, chat_id)

        # Команды
        cmd = text.split()[0].lower() if text.startswith("/") else ""
        if cmd in ("/start", "/menu"):
            self._clear_state(max_user_id)
            await self._send_main_menu(chat_id, max_user_id, user)
            return
        if cmd == "/tasks":
            self._clear_state(max_user_id)
            await self._show_tasks(user, chat_id, max_user_id, "assigned", 1)
            return
        if cmd == "/memos":
            self._clear_state(max_user_id)
            default_tab = await _call_maybe_async(memos_router.fetch_default_memos_tab, user)
            await self._show_memos(user, chat_id, max_user_id, default_tab, 1)
            return
        if cmd == "/docflow":
            self._clear_state(max_user_id)
            await self._show_docflow_list(user, chat_id, max_user_id)
            return
        if cmd == "/contacts":
            self._clear_state(max_user_id)
            await self._respond(
                None, chat_id, max_user_id,
                "<b>👥 Справочник коллег</b>\nВыберите способ поиска:",
                buttons=kb.contacts_menu_kb(),
            )
            return
        if cmd == "/birthdays":
            self._clear_state(max_user_id)
            await self._show_birthdays(chat_id, max_user_id, "today", 1)
            return
        if cmd == "/flight":
            self._clear_state(max_user_id)
            can_ov = await _call_maybe_async(flight_router.can_view_flight_mpd_overview, user)
            await self._respond(
                None, chat_id, max_user_id,
                "<b>✈ Лётный план / МПД / Метео</b>\nВыберите раздел:",
                buttons=kb.flight_menu_kb(can_ov),
            )
            return
        if cmd == "/profile":
            self._clear_state(max_user_id)
            prof_text = await _call_maybe_async(format_max_profile_text, user, max_user_id)
            ch_url = await self._get_channel_url()
            await self._respond(None, chat_id, max_user_id, prof_text, buttons=kb.profile_kb(ch_url))
            return
        if cmd == "/help":
            ch_url = await self._get_channel_url()
            await self._respond(
                None, chat_id, max_user_id,
                (
                    "<b>ℹ Помощь — бот «БАРКОЛ»</b>\n\n"
                    "/menu — главное меню\n"
                    "/tasks — мои задачи\n"
                    "/memos — служебные записки и архив\n"
                    "/contacts — справочник коллег\n"
                    "/birthdays — дни рождения\n"
                    "/flight — лётный план, МПД и метео\n"
                    "/profile — профиль и настройки уведомлений\n\n"
                    "🎙 Отправьте голосовое — распознаю в текст и создам задачу (БАРКОЛ AI).\n"
                    "📷 Отправьте фото документа — распознаю таблицу или текст."
                ),
                buttons=kb.main_menu_kb(ch_url),
            )
            return

        # Проверка вложений (аудио/голос и фото)
        if attachments:
            for att in attachments:
                if not isinstance(att, dict):
                    continue
                att_type = str(att.get("type") or "").lower()
                att_payload = att.get("payload") or {}
                att_url = str(att_payload.get("url") or "").strip()
                if att_type in ("audio", "voice") and att_url:
                    await self._handle_voice_attachment(user, chat_id, max_user_id, att_url)
                    return
                if att_type == "image" and att_url:
                    self._set_state(max_user_id, {"mode": "vision", "url": att_url})
                    await self.client.send_message(
                        chat_id=chat_id or None,
                        user_id=max_user_id,
                        text="<b>📷 Фото получено!</b>\nВыберите режим распознавания (БАРКОЛ AI):",
                        buttons=kb.ai_vision_kb(),
                    )
                    return

        # FSM текстовый ввод
        st = self._get_state(max_user_id)
        mode = st.get("mode")
        if mode == "contacts_search" and text:
            self._clear_state(max_user_id)
            await self._show_contacts_search(user, chat_id, max_user_id, text, 1)
            return
        if mode == "weather_icao" and text:
            self._clear_state(max_user_id)
            await self._show_weather_icao(chat_id, max_user_id, text)
            return
        if mode == "docflow_rework" and text:
            doc_uuid = st.get("doc_uuid")
            self._clear_state(max_user_id)
            if doc_uuid:
                ok, msg = await _call_maybe_async(docflow_router.execute_bot_docflow_rework, user, doc_uuid, text, "MAX Bot")
                prefix = "✅" if ok else "⚠️"
                await self._respond(None, chat_id, max_user_id, f"{prefix} {msg}", buttons=kb.back_to_menu_kb())
                await self._show_docflow_list(user, chat_id, max_user_id)
            return

        # По умолчанию — главное меню
        await self._send_main_menu(chat_id, max_user_id, user)

    # --- message_callback ---
    async def _on_message_callback(self, update: Dict[str, Any]) -> None:
        callback = update.get("callback") or {}
        callback_id = str(callback.get("callback_id") or "").strip()
        payload = str(callback.get("payload") or "").strip()
        user_obj = callback.get("user") or {}
        max_user_id = str(user_obj.get("user_id") or "").strip()
        message = update.get("message") or {}
        message_id = str((message.get("body") or {}).get("mid") or "").strip()
        recipient = message.get("recipient") or {}
        chat_id = str(recipient.get("chat_id") or "").strip()

        if not max_user_id or not callback_id:
            return

        if payload == "ai:close":
            if message_id:
                try:
                    await self.client.delete_message(message_id)
                except Exception:
                    pass
            await self.client.answer_callback(callback_id=callback_id, notification="Закрыто")
            return

        user = await _call_maybe_async(get_user_by_max_id, max_user_id)
        if not user:
            await self.client.answer_callback(
                callback_id=callback_id,
                notification="Сначала привяжите аккаунт в профиле на портале corp.barkol.ru",
            )
            return

        if payload == "menu":
            self._clear_state(max_user_id)
            await self._send_main_menu(chat_id, max_user_id, user, callback_id=callback_id)
            return

        # --- ЗАДАЧИ ---
        if payload.startswith("tasks:tab:"):
            parts = payload.split(":")
            tab = parts[2] if len(parts) > 2 else "assigned"
            page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 1
            await self._show_tasks(user, chat_id, max_user_id, tab, page, callback_id=callback_id)
            return

        if payload.startswith("tasks:view:"):
            parts = payload.split(":")
            tid = int(parts[2])
            tab = parts[3] if len(parts) > 3 else "assigned"
            page = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 1
            details = await _call_maybe_async(tasks_router.fetch_task_details_data, tid, user)
            if not details:
                await self.client.answer_callback(callback_id=callback_id, notification="Задача недоступна")
                return
            text = tasks_router.format_task_card_text(details)
            await self._respond(
                callback_id, chat_id, max_user_id, text,
                buttons=kb.task_card_kb(details, tab, page),
            )
            return

        if payload.startswith("tasks:act:"):
            parts = payload.split(":")
            tid = int(parts[2])
            action = parts[3]
            tab = parts[4] if len(parts) > 4 else "assigned"
            page = int(parts[5]) if len(parts) > 5 and parts[5].isdigit() else 1
            ok, msg = await _call_maybe_async(tasks_router.execute_task_action, tid, user, action)
            details = await _call_maybe_async(tasks_router.fetch_task_details_data, tid, user)
            if details:
                text = tasks_router.format_task_card_text(details)
                await self._respond(
                    callback_id, chat_id, max_user_id, text,
                    buttons=kb.task_card_kb(details, tab, page),
                    notification=msg,
                )
            else:
                await self.client.answer_callback(callback_id=callback_id, notification=msg)
            return

        # --- СЭД (ЭЛЕКТРОННЫЙ ДОКУМЕНТООБОРОТ) ---
        if payload == "docflow_list":
            self._clear_state(max_user_id)
            await self._show_docflow_list(user, chat_id, max_user_id, callback_id=callback_id)
            return

        if payload.startswith("docflow_view:"):
            doc_uuid = payload.split(":", 1)[1]
            card = await _call_maybe_async(docflow_router.get_docflow_card_data, user, doc_uuid)
            if not card:
                await self.client.answer_callback(callback_id=callback_id, notification="Документ недоступен или уже обработан")
                return
            await self._respond(
                callback_id, chat_id, max_user_id,
                docflow_router.format_docflow_card_text(card, fmt="html"),
                buttons=kb.docflow_card_kb(card),
            )
            return

        if payload.startswith("docflow_ok:") or payload.startswith("docflow_ack:"):
            doc_uuid = payload.split(":", 1)[1]
            ok, msg = await _call_maybe_async(docflow_router.execute_bot_docflow_approve, user, doc_uuid, "MAX Bot")
            await self.client.answer_callback(callback_id=callback_id, notification=msg[:190])
            if ok:
                await self._show_docflow_list(user, chat_id, max_user_id)
            return

        if payload.startswith("docflow_rw:"):
            doc_uuid = payload.split(":", 1)[1]
            self._set_state(max_user_id, {"mode": "docflow_rework", "doc_uuid": doc_uuid})
            await self._respond(
                callback_id, chat_id, max_user_id,
                "↩ <b>Возврат на доработку</b>\n\nНапишите текстом замечания для автора документа:",
                buttons=[[{"text": "❌ Отмена", "payload": f"docflow_view:{doc_uuid}"}]],
            )
            return

        # --- СЛУЖЕБНЫЕ ЗАПИСКИ ---
        if payload == "memos:open":
            tab = await _call_maybe_async(memos_router.fetch_default_memos_tab, user)
            await self._show_memos(user, chat_id, max_user_id, tab, 1, callback_id=callback_id)
            return

        if payload.startswith("memos:tab:"):
            parts = payload.split(":")
            tab = parts[2] if len(parts) > 2 else "mine"
            page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 1
            await self._show_memos(user, chat_id, max_user_id, tab, page, callback_id=callback_id)
            return

        if payload == "memo_arch:years":
            years, can_app = await _call_maybe_async(memos_router.fetch_archive_years, user)
            text = memos_router.format_archive_years_text(years)
            await self._respond(
                callback_id, chat_id, max_user_id, text,
                buttons=kb.memo_archive_years_kb(years, can_app),
            )
            return

        if payload.startswith("memo_arch:y:"):
            year = int(payload.split(":")[2])
            months, _ = await _call_maybe_async(memos_router.fetch_archive_months, user, year)
            text = memos_router.format_archive_months_text(year, months)
            await self._respond(
                callback_id, chat_id, max_user_id, text,
                buttons=kb.memo_archive_months_kb(year, months),
            )
            return

        if payload.startswith("memo_arch:m:"):
            parts = payload.split(":")
            year = int(parts[2])
            month = int(parts[3])
            page = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 1
            items, cur_page, total_pages, total, _ = await _call_maybe_async(memos_router.fetch_archive_month_page, user, year, month, page, 5)
            text = memos_router.format_archive_month_list_text(year, month, items, cur_page, total_pages, total)
            await self._respond(
                callback_id, chat_id, max_user_id, text,
                buttons=kb.memo_archive_list_kb(items, year, month, cur_page, total_pages),
            )
            return

        if payload.startswith("memos:view:"):
            parts = payload.split(":")
            pid = int(parts[2])
            tab = parts[3] if len(parts) > 3 else "mine"
            page = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 1
            card = await _call_maybe_async(memos_router.fetch_memo_card_data, pid, user)
            if not card:
                await self.client.answer_callback(callback_id=callback_id, notification="СЗ не найдена или нет доступа")
                return
            if tab.startswith("arch_"):
                _, ys, ms = tab.split("_")
                back_p = f"memo_arch:m:{ys}:{ms}:{page}"
            else:
                back_p = f"memos:tab:{tab}:{page}"
            text = memos_router.format_memo_card_text(card)
            await self._respond(
                callback_id, chat_id, max_user_id, text,
                buttons=kb.memo_card_kb(card, back_p),
            )
            return

        if payload.startswith("memo_act:"):
            parts = payload.split(":", 3)
            act = parts[1]
            pid = int(parts[2])
            back_p = parts[3] if len(parts) > 3 else "memos:open"
            ok, msg = await _call_maybe_async(execute_memo_approval, pid, user, approve=(act == "ok"))
            card = await _call_maybe_async(memos_router.fetch_memo_card_data, pid, user)
            if card:
                text = memos_router.format_memo_card_text(card)
                await self._respond(
                    callback_id, chat_id, max_user_id, text,
                    buttons=kb.memo_card_kb(card, back_p),
                    notification=msg,
                )
            else:
                await self.client.answer_callback(callback_id=callback_id, notification=msg)
            return

        # --- СПРАВОЧНИК ---
        if payload == "contacts:menu":
            self._clear_state(max_user_id)
            await self._respond(
                callback_id, chat_id, max_user_id,
                "<b>👥 Справочник коллег</b>\nВыберите способ поиска:",
                buttons=kb.contacts_menu_kb(),
            )
            return

        if payload == "contacts:search":
            self._set_state(max_user_id, {"mode": "contacts_search"})
            await self._respond(
                callback_id, chat_id, max_user_id,
                "🔍 Введите фамилию, имя, должность или телефон сотрудника:",
                buttons=[[kb._cb("⬅ Назад", "contacts:menu")]],
            )
            return

        if payload.startswith("contacts:divs:"):
            page = int(payload.split(":")[2])
            divs, cur_page, total_pages, total = await _call_maybe_async(contacts_router.fetch_divisions_page, page, 8)
            await self._respond(
                callback_id, chat_id, max_user_id,
                f"<b>🏢 Подразделения</b> (всего: {total})",
                buttons=kb.contacts_divisions_kb(divs, cur_page, total_pages),
            )
            return

        if payload.startswith("contacts:div:"):
            parts = payload.split(":")
            div_id = int(parts[2])
            page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 1
            div_name, items, cur_page, total_pages, total = await _call_maybe_async(contacts_router.fetch_division_contacts_page, div_id, page, 8)
            await self._respond(
                callback_id, chat_id, max_user_id,
                f"<b>🏢 {html.escape(str(div_name))}</b> ({total} чел.)",
                buttons=kb.contacts_list_kb(
                    items, f"div_{div_id}_{cur_page}", f"contacts:div:{div_id}", cur_page, total_pages
                ),
            )
            return

        if payload.startswith("contacts:spage:"):
            parts = payload.split(":", 3)
            page = int(parts[2])
            query = self._get_state(max_user_id).get("last_query", "")
            await self._show_contacts_search(user, chat_id, max_user_id, query, page, callback_id=callback_id)
            return

        if payload.startswith("contacts:view:"):
            parts = payload.split(":", 3)
            target_id = int(parts[2])
            back_tok = parts[3] if len(parts) > 3 else "menu"
            card = await _call_maybe_async(contacts_router.fetch_contact_card_data, target_id, user)
            if not card:
                await self.client.answer_callback(callback_id=callback_id, notification="Сотрудник не найден")
                return
            if back_tok.startswith("div_"):
                _, did, pg = back_tok.split("_")
                back_p = f"contacts:div:{did}:{pg}"
            elif back_tok.startswith("s_"):
                pg = back_tok.split("_")[1]
                back_p = f"contacts:spage:{pg}"
            else:
                back_p = "contacts:menu"
            text = contacts_router.format_contact_card_text(card)
            await self._respond(
                callback_id, chat_id, max_user_id, text,
                buttons=kb.contact_card_kb(back_p),
            )
            return

        # --- ДНИ РОЖДЕНИЯ ---
        if payload.startswith("bday:"):
            parts = payload.split(":")
            tab = parts[1] if len(parts) > 1 else "today"
            page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 1
            await self._show_birthdays(chat_id, max_user_id, tab, page, callback_id=callback_id)
            return

        # --- ЛЁТНЫЙ ПЛАН / МПД / МЕТЕО ---
        if payload == "flight:menu":
            self._clear_state(max_user_id)
            can_ov = await _call_maybe_async(flight_router.can_view_flight_mpd_overview, user)
            await self._respond(
                callback_id, chat_id, max_user_id,
                "<b>✈ Лётный план / МПД / Метео</b>\nВыберите раздел:",
                buttons=kb.flight_menu_kb(can_ov),
            )
            return

        if payload.startswith("flight:tab:assign:"):
            page = int(payload.split(":")[3])
            items, cur_page, total_pages, total = await _call_maybe_async(flight_router.fetch_my_assignments_data, user, page, 6)
            text = flight_router.format_my_assignments_text(items, cur_page, total_pages, total)
            await self._respond(
                callback_id, chat_id, max_user_id, text,
                buttons=kb.flight_paged_back_kb("flight:tab:assign", cur_page, total_pages),
            )
            return

        if payload.startswith("flight:tab:checks:"):
            page = int(payload.split(":")[3])
            items, cur_page, total_pages, total = await _call_maybe_async(flight_router.fetch_my_checks_data, user, page, 8)
            text = flight_router.format_my_checks_text(items, cur_page, total_pages, total)
            await self._respond(
                callback_id, chat_id, max_user_id, text,
                buttons=kb.flight_paged_back_kb("flight:tab:checks", cur_page, total_pages),
            )
            return

        if payload.startswith("flight:weather:"):
            page = int(payload.split(":")[2])
            mpds, cur_page, total_pages, total = await _call_maybe_async(flight_router.fetch_weather_mpds_page, page, 8)
            await self._respond(
                callback_id, chat_id, max_user_id,
                "<b>🌤 Метео / Погода</b>\nВыберите МПД или введите код ICAO:",
                buttons=kb.flight_weather_mpds_kb(mpds, cur_page, total_pages),
            )
            return

        if payload == "flight:w_icao":
            self._set_state(max_user_id, {"mode": "weather_icao"})
            await self._respond(
                callback_id, chat_id, max_user_id,
                "⌨ Введите 4-буквенный код ICAO аэродрома (например, <code>UUDD</code>, <code>URWW</code>):",
                buttons=[[kb._cb("⬅ Назад", "flight:weather:1")]],
            )
            return

        if payload.startswith("flight:w_mpd:"):
            mpd_id = int(payload.split(":")[2])
            data = await _call_maybe_async(flight_router.fetch_weather_by_mpd_data, mpd_id)
            if not data:
                await self.client.answer_callback(callback_id=callback_id, notification="Данные погоды недоступны")
                return
            text = flight_router.format_weather_text(data)
            await self._respond(
                callback_id, chat_id, max_user_id, text,
                buttons=[[kb._cb("⬅ К списку МПД", "flight:weather:1"), kb._cb("🏠 Меню", "menu")]],
            )
            return

        if payload.startswith("flight:mpds:"):
            page = int(payload.split(":")[2])
            res = await _call_maybe_async(flight_router.fetch_mpds_overview_list, user, page, 8)
            if res is None:
                await self.client.answer_callback(callback_id=callback_id, notification="Недостаточно прав для обзора МПД")
                return
            mpds, cur_page, total_pages, total = res
            await self._respond(
                callback_id, chat_id, max_user_id,
                f"<b>📍 Обзор МПД</b> (всего: {total})",
                buttons=kb.flight_mpds_overview_kb(mpds, cur_page, total_pages),
            )
            return

        if payload.startswith("flight:mpd_view:"):
            mpd_id = int(payload.split(":")[2])
            data = await _call_maybe_async(flight_router.fetch_mpd_overview_data, mpd_id, user)
            if not data:
                await self.client.answer_callback(callback_id=callback_id, notification="Нет данных или недостаточно прав")
                return
            text = flight_router.format_mpd_overview_text(data)
            await self._respond(
                callback_id, chat_id, max_user_id, text,
                buttons=[[kb._cb("⬅ К МПД", "flight:mpds:1"), kb._cb("🏠 Меню", "menu")]],
            )
            return

        # --- ПРОФИЛЬ ---
        if payload == "profile:main":
            prof_text = await _call_maybe_async(format_max_profile_text, user, max_user_id)
            ch_url = await self._get_channel_url()
            await self._respond(callback_id, chat_id, max_user_id, prof_text, buttons=kb.profile_kb(ch_url))
            return

        if payload == "profile:notifs":
            _, chat_obj = await _call_maybe_async(get_max_profile_data, max_user_id)
            await self._respond(
                callback_id, chat_id, max_user_id,
                "<b>🔔 Уведомления MAX</b>\nВключите или отключите нужные категории:",
                buttons=kb.profile_notifs_kb(chat_obj),
            )
            return

        if payload.startswith("profile:toggle:"):
            cat = payload.split(":")[2]
            chat_obj = await _call_maybe_async(toggle_max_notification, max_user_id, cat)
            await self._respond(
                callback_id, chat_id, max_user_id,
                "<b>🔔 Уведомления MAX</b>\nНастройка обновлена:",
                buttons=kb.profile_notifs_kb(chat_obj),
                notification="Обновлено",
            )
            return

        if payload == "profile:unlink_ask":
            await self._respond(
                callback_id, chat_id, max_user_id,
                "<b>🔓 Отвязать аккаунт MAX?</b>\nУведомления перестанут приходить до повторной привязки.",
                buttons=kb.profile_unlink_kb(),
            )
            return

        if payload == "profile:unlink_ok":
            await _call_maybe_async(unlink_max_user, max_user_id)
            await self._respond(
                callback_id, chat_id, max_user_id,
                "<b>✅ Аккаунт MAX отвязан.</b>\nПри необходимости подключите его снова в профиле на портале.",
            )
            return

        # --- AI (Голос -> Задача, Vision) ---
        if payload == "ai:voice_task":
            transcript = self._get_state(max_user_id).get("transcript", "")
            if not transcript:
                await self.client.answer_callback(callback_id=callback_id, notification="Расшифровка не найдена")
                return
            await self.client.answer_callback(callback_id=callback_id, notification="Формирую задачу (AI)...")
            sender_name = getattr(user, "title", "") or user.username
            today_iso = datetime.date.today().isoformat()
            try:
                draft = await _call_maybe_async(ai_bot_service.extract_task_from_transcript, 
                    transcript, sender_name, today_iso
                )
            except Exception as exc:
                await self.client.send_message(
                    chat_id=chat_id or None, user_id=max_user_id,
                    text=f"❌ Не удалось сформировать задачу: {html.escape(str(exc))}",
                )
                return
            self._set_state(max_user_id, {"mode": "ai_draft", "draft": draft})
            await self.client.send_message(
                chat_id=chat_id or None, user_id=max_user_id,
                text=ai_router._format_task_draft_text(draft),
                buttons=kb.ai_task_confirm_kb(),
            )
            return

        if payload == "ai:task_confirm":
            draft = self._get_state(max_user_id).get("draft")
            if not draft:
                await self.client.answer_callback(callback_id=callback_id, notification="Черновик задачи устарел")
                return
            task = await _call_maybe_async(ai_router.create_task_from_ai_draft, user, draft)
            self._clear_state(max_user_id)
            await self._respond(
                callback_id, chat_id, max_user_id,
                f"<b>✅ Задача создана!</b>\n#{task.pk}: {html.escape(str(task.title))}",
                buttons=[
                    [kb._url("🌐 Открыть задачу", f"https://corp.barkol.ru/tasks/{task.pk}/")],
                    [kb._cb("🏠 Главное меню", "menu")],
                ],
                notification="Задача создана",
            )
            return

        if payload.startswith("ai:vis:"):
            vis_mode = payload.split(":")[2]
            img_url = self._get_state(max_user_id).get("url", "")
            if not img_url:
                await self.client.answer_callback(callback_id=callback_id, notification="Изображение не найдено")
                return
            await self.client.answer_callback(callback_id=callback_id, notification="Распознаю изображение (AI)...")
            try:
                img_bytes = await self.client.download_file(img_url)
                res = await _call_maybe_async(ai_bot_service.recognize_image_bytes, img_bytes, "photo.jpg", mode=vis_mode)
                formatted = ai_router.format_vision_result_text(res.get("text", ""), vis_mode)
            except Exception as exc:
                formatted = f"❌ Ошибка распознавания: {html.escape(str(exc))}"
            await self.client.send_message(
                chat_id=chat_id or None, user_id=max_user_id,
                text=formatted,
                buttons=[[kb._cb("❌ Закрыть", "ai:close")]],
            )
            return

        await self.client.answer_callback(callback_id=callback_id, notification="")

    # --- Вспомогательные методы отображения ---
    async def _show_tasks(
        self,
        user: DataBaseUser,
        chat_id: str,
        user_id: str,
        tab: str,
        page: int,
        callback_id: Optional[str] = None,
    ) -> None:
        items, cur_page, total_pages = await _call_maybe_async(tasks_router.fetch_tasks_page_data, user, tab, page, 5)
        text = tasks_router.format_task_list_text(tab, len(items))
        await self._respond(
            callback_id, chat_id, user_id, text,
            buttons=kb.tasks_list_kb(items, tab, cur_page, total_pages),
        )

    async def _show_docflow_list(
        self,
        user: DataBaseUser,
        chat_id: str,
        max_user_id: str,
        callback_id: Optional[str] = None,
    ) -> None:
        from django.conf import settings
        items = await _call_maybe_async(docflow_router.get_pending_docflow_for_user, user)
        if not items:
            text = "📂 <b>СЭД — На согласовании</b>\n\nДокументов, требующих вашего согласования или ознакомления, сейчас нет."
        else:
            text = f"📂 <b>СЭД — Требуют вашего решения ({len(items)})</b>\n\nВыберите документ:"
        portal_url = getattr(settings, "PORTAL_URL", "https://corp.barkol.ru")
        await self._respond(callback_id, chat_id, max_user_id, text, buttons=kb.docflow_list_kb(items, portal_url))

    async def _show_memos(
        self,
        user: DataBaseUser,
        chat_id: str,
        user_id: str,
        tab: str,
        page: int,
        callback_id: Optional[str] = None,
    ) -> None:
        items, cur_page, total_pages, total, can_app, resolved_tab = await _call_maybe_async(memos_router.fetch_memos_page_data, user, tab, page, 5)
        text = memos_router.format_memos_list_text(items, resolved_tab, cur_page, total_pages, total)
        await self._respond(
            callback_id, chat_id, user_id, text,
            buttons=kb.memos_list_kb(items, resolved_tab, cur_page, total_pages, can_app),
        )

    async def _show_contacts_search(
        self,
        user: DataBaseUser,
        chat_id: str,
        user_id: str,
        query: str,
        page: int,
        callback_id: Optional[str] = None,
    ) -> None:
        st = self._get_state(user_id)
        st["last_query"] = query
        self._set_state(user_id, st)
        items, cur_page, total_pages, total = await _call_maybe_async(contacts_router.search_contacts_data, query, page, 8)
        text = f"<b>🔍 Поиск: «{html.escape(query)}»</b>\nНайдено: {total}"
        await self._respond(
            callback_id, chat_id, user_id, text,
            buttons=kb.contacts_list_kb(items, f"s_{cur_page}", "contacts:spage", cur_page, total_pages),
        )

    async def _show_birthdays(
        self,
        chat_id: str,
        user_id: str,
        tab: str,
        page: int,
        callback_id: Optional[str] = None,
    ) -> None:
        items, cur_page, total_pages, total = await _call_maybe_async(birthdays_router.fetch_birthdays_data, tab, page, 10)
        text = birthdays_router.format_birthdays_text(items, tab, cur_page, total_pages, total)
        await self._respond(
            callback_id, chat_id, user_id, text,
            buttons=kb.birthdays_kb(tab, cur_page, total_pages),
        )

    async def _show_weather_icao(self, chat_id: str, user_id: str, icao: str) -> None:
        data = await _call_maybe_async(flight_router.fetch_weather_by_icao_data, icao)
        if not data:
            await self.client.send_message(
                chat_id=chat_id or None, user_id=user_id,
                text=f"❌ Не удалось получить погоду для <code>{html.escape(icao.upper())}</code>.",
                buttons=[[kb._cb("⬅ К погоде", "flight:weather:1")]],
            )
            return
        text = flight_router.format_weather_text(data)
        await self.client.send_message(
            chat_id=chat_id or None, user_id=user_id,
            text=text,
            buttons=[[kb._cb("⬅ К погоде", "flight:weather:1"), kb._cb("🏠 Меню", "menu")]],
        )

    async def _handle_voice_attachment(
        self,
        user: DataBaseUser,
        chat_id: str,
        user_id: str,
        audio_url: str,
    ) -> None:
        online = await _call_maybe_async(ai_bot_service.check_ai_online)
        if not online:
            await self.client.send_message(
                chat_id=chat_id or None, user_id=user_id,
                text="⚠ Локальный сервер БАРКОЛ AI сейчас недоступен.",
            )
            return
        try:
            audio_bytes = await self.client.download_file(audio_url)
            res = await _call_maybe_async(ai_bot_service.transcribe_voice_bytes, audio_bytes, "voice.ogg")
            transcript = str(res.get("text") or "").strip()
        except Exception as exc:
            await self.client.send_message(
                chat_id=chat_id or None, user_id=user_id,
                text=f"❌ Не удалось расшифровать сообщение: {html.escape(str(exc))}",
            )
            return
        if not transcript:
            await self.client.send_message(
                chat_id=chat_id or None, user_id=user_id,
                text="⚠ Не удалось распознать речь в сообщении.",
            )
            return
        self._set_state(user_id, {"mode": "voice", "transcript": transcript})
        await self.client.send_message(
            chat_id=chat_id or None, user_id=user_id,
            text=f"<b>🎙 Расшифровка сообщения (AI)</b>\n\n<blockquote>{html.escape(transcript)}</blockquote>",
            buttons=kb.ai_voice_kb(),
        )
