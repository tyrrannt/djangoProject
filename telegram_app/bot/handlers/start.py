# -*- coding: utf-8 -*-
"""Обработчик команды /start Telegram-бота компании БАРКОЛ (aiogram 3.31.0).

Реализует первичную авторизацию по одноразовому deep link (/start link_<token>)
и резервному UUID (/start <UUID>), предложение подписки на корпоративный канал,
вывод статуса учетной записи и переключение адаптивного Reply-меню (сотрудник / гость).
"""

import datetime
import html
import logging
import uuid
from typing import Optional

from aiogram import Router, types
from aiogram.filters import Command, CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from asgiref.sync import sync_to_async
from django.conf import settings
from django.db.models import Q

from customers_app.models import DataBaseUser
from telegram_app.models import ChatID
from telegram_app.services.binding_service import verify_binding_token
from ..keyboards import get_main_menu

logger = logging.getLogger(__name__)

router = Router(name="start_router")


async def build_channel_invite_markup(bot, user_title: str) -> Optional[InlineKeyboardMarkup]:
    """Создаёт inline-кнопку со ссылкой-приглашением на корпоративный канал БАРКОЛ (с фоллбэками)."""
    invite_url = ""
    raw_channel = str(getattr(settings, "TELEGRAM_CHAT_ID", "") or "").strip().strip('"').strip("'")
    channel_id = int(raw_channel) if raw_channel.lstrip("-").isdigit() else raw_channel

    if channel_id and bot is not None:
        # 1. Персональная одноразовая ссылка на 24 часа
        try:
            expire_dt = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=24)
            short_title = (user_title or "Сотрудник")[:22]
            invite = await bot.create_chat_invite_link(
                chat_id=channel_id,
                member_limit=1,
                expire_date=expire_dt,
                name=f"БАРКОЛ: {short_title}",
            )
            invite_url = invite.invite_link
        except Exception as exc:
            logger.warning("[TelegramBot:Start] create_chat_invite_link (1-use) не сработал для %s: %s", raw_channel, exc)

        # 2. Упрощённое создание ссылки без лимита/срока
        if not invite_url:
            try:
                invite = await bot.create_chat_invite_link(chat_id=channel_id)
                invite_url = invite.invite_link
            except Exception as exc:
                logger.warning("[TelegramBot:Start] create_chat_invite_link (default) не сработал для %s: %s", raw_channel, exc)

        # 3. Публичный @username или существующий invite_link из get_chat
        if not invite_url:
            try:
                chat_info = await bot.get_chat(chat_id=channel_id)
                if getattr(chat_info, "username", None):
                    invite_url = f"https://t.me/{chat_info.username}"
                elif getattr(chat_info, "invite_link", None):
                    invite_url = str(chat_info.invite_link)
            except Exception as exc:
                logger.warning("[TelegramBot:Start] get_chat не сработал для %s: %s", raw_channel, exc)

    # 4. Если TELEGRAM_CHAT_ID задан как @username
    if not invite_url and raw_channel.startswith("@") and len(raw_channel) > 1:
        invite_url = f"https://t.me/{raw_channel[1:]}"

    # 5. Резервная ссылка из .env (TELEGRAM_CHANNEL_INVITE_URL)
    if not invite_url:
        invite_url = (getattr(settings, "TELEGRAM_CHANNEL_INVITE_URL", "") or "").strip()

    if not invite_url:
        return None

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📢 Подписаться на канал БАРКОЛ",
                    url=invite_url,
                )
            ]
        ]
    )


async def _bind_user_and_greet(message: types.Message, user_match: DataBaseUser, method_label: str) -> None:
    chat_id = message.chat.id
    user_match.telegram_id = str(chat_id)
    await sync_to_async(user_match.save)(update_fields=["telegram_id"])

    await sync_to_async(ChatID.objects.update_or_create)(
        chat_id=str(chat_id),
        defaults={
            "ref_key": user_match.person_ref_key or user_match.ref_key,
            "is_active": True,
        },
    )
    logger.info(
        "[TelegramBot:Start] Пользователь %s успешно привязал аккаунт (%s, chat_id=%s)",
        user_match.title,
        method_label,
        chat_id,
    )
    safe_title = html.escape(user_match.title or user_match.username)
    success_msg = (
        f"✅ Здравствуйте, <b>{safe_title}</b>!\n\n"
        f"Ваш Telegram-аккаунт успешно привязан к профилю на корпоративном портале.\n"
        f"Уведомления активированы, меню переключено в рабочий режим!"
    )
    await message.answer(
        success_msg,
        reply_markup=get_main_menu(is_authenticated=True),
        parse_mode="HTML",
    )

    # Вторым сообщением отправляем кнопку подписки на канал (Telegram не совмещает Reply + Inline)
    channel_kb = await build_channel_invite_markup(message.bot, user_match.title or user_match.username)
    if channel_kb:
        await message.answer(
            "📢 <b>Корпоративный Telegram-канал авиакомпании «БАРКОЛ»</b>\n"
            "Новости компании, поздравления коллег и важные объявления.\n"
            "<i>Ссылка персональная и действует 24 часа.</i>",
            reply_markup=channel_kb,
            parse_mode="HTML",
        )


@router.message(CommandStart())
@router.message(Command("start", ignore_case=True))
async def start_command(message: types.Message) -> None:
    """Обрабатывает команду /start, регистрирует пользователя по deep-link и отправляет главное меню."""
    chat_id = message.chat.id
    first_name = message.from_user.first_name if message.from_user else "пользователь"
    logger.info("[TelegramBot:Start] Команда /start от чата %s (%s)", chat_id, first_name)

    # 1. Проверка deep link: /start link_<token> или резервный /start <UUID>
    text_parts = (message.text or "").strip().split()
    if len(text_parts) > 1:
        param = text_parts[1].strip()
        if param.startswith("link_"):
            user_id = await sync_to_async(verify_binding_token)(param)
            if not user_id:
                await message.answer(
                    "⏳ <b>Ссылка привязки устарела или уже использована.</b>\n\n"
                    "Откройте ваш профиль на корпоративном портале и нажмите "
                    "<b>«Подключить в 1 клик»</b> (или отсканируйте новый QR-код).",
                    reply_markup=get_main_menu(is_authenticated=False),
                    parse_mode="HTML",
                )
                return
            user_match = await sync_to_async(
                DataBaseUser.objects.filter(pk=user_id, is_active=True).first
            )()
            if user_match:
                await _bind_user_and_greet(message, user_match, "deep-link token")
                return
            await message.answer(
                "❌ Аккаунт сотрудника не найден или деактивирован.",
                reply_markup=get_main_menu(is_authenticated=False),
                parse_mode="HTML",
            )
            return

        if len(param) == 36:
            try:
                uuid.UUID(param)
                user_match = await sync_to_async(
                    DataBaseUser.objects.filter(
                        Q(person_ref_key=param) | Q(ref_key=param),
                        is_active=True,
                    ).first
                )()
                if user_match:
                    await _bind_user_and_greet(message, user_match, "legacy uuid")
                    return
            except ValueError:
                pass

    # 2. Проверка текущего статуса привязки
    user_linked: Optional[DataBaseUser] = await sync_to_async(
        DataBaseUser.objects.filter(telegram_id=str(chat_id), is_active=True)
        .select_related("user_work_profile__job", "user_work_profile__divisions")
        .first
    )()

    if user_linked:
        job_title = ""
        if hasattr(user_linked, "user_work_profile") and user_linked.user_work_profile and user_linked.user_work_profile.job:
            job_title = f"\n💼 {html.escape(user_linked.user_work_profile.job.name)}"

        greeting_text = (
            f"Здравствуйте, <b>{html.escape(user_linked.title)}</b>!{job_title}\n\n"
            f"🆔 Ваш Telegram ID: <code>{chat_id}</code>\n"
            f"Статус: 🟢 <b>Подключен к порталу БАРКОЛ</b>\n\n"
            f"Используйте кнопки меню ниже или быстрые команды:\n"
            f"• <b>/tasks</b> — Мои задачи и поручения\n"
            f"• <b>/profile</b> — Профиль и настройка уведомлений\n"
            f"• <b>/help</b> — Инструкция и справка"
        )
        menu_markup = get_main_menu(is_authenticated=True)
    else:
        greeting_text = (
            f"Здравствуйте, <b>{html.escape(first_name)}</b>!\n\n"
            f"🆔 Ваш Telegram ID: <code>{chat_id}</code>\n"
            f"Статус: ⚠️ <b>Аккаунт не привязан к профилю</b>\n\n"
            f"Откройте ваш профиль на корпоративном портале и нажмите <b>«Подключить в 1 клик»</b> "
            f"(или отправьте сюда свой резервный <b>УИН</b>)."
        )
        menu_markup = get_main_menu(is_authenticated=False)

    await message.answer(
        greeting_text,
        reply_markup=menu_markup,
        parse_mode="HTML",
    )
