# -*- coding: utf-8 -*-
"""Обработчик локального AI-ассистента БАРКОЛ в Telegram-боте (aiogram 3.31.0).

Реализует 2 сценария:
1. Голосовое/аудио сообщение -> расшифровка через Whisper -> кнопка создания задачи в /tasks/.
2. Фото документа -> распознавание текста, таблиц или реквизитов через Qwen3.5-9B Vision.
"""

import asyncio
import datetime
import html
import io
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Set

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from asgiref.sync import sync_to_async
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from customers_app.models import DataBaseUser
from tasks_app.models import Task, TaskHistory, TaskStatus
from telegram_app.services.ai_bot_service import (
    check_ai_online,
    extract_task_from_transcript,
    recognize_image_bytes,
    transcribe_voice_bytes,
)
from ..keyboards import (
    get_ai_photo_mode_keyboard,
    get_ai_task_confirm_keyboard,
    get_ai_voice_result_keyboard,
)

logger = logging.getLogger(__name__)

router = Router(name="ai_router")

ACTIVE_AI_USERS: Set[int] = set()
MAX_VOICE_DURATION_SEC = 300
MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024
ALLOWED_PRIORITIES = {"primary", "warning", "info", "danger"}

PRIORITY_LABELS = {
    "primary": "Обычный",
    "warning": "Средний",
    "info": "Низкий",
    "danger": "Высокий (срочный)",
}

VISION_FIELD_LABELS = {
    "doc_type": "Тип документа",
    "counterparty": "Контрагент",
    "inn": "ИНН",
    "kpp": "КПП",
    "doc_number": "Номер",
    "doc_date": "Дата",
    "valid_until": "Действует до",
    "amount": "Сумма",
    "vat": "НДС",
    "subject": "Предмет",
    "payment_terms": "Условия оплаты",
    "notes": "Примечания",
    "series_number": "Серия и номер",
    "holder_name": "ФИО владельца",
    "organization": "Организация",
    "issued_by": "Кем выдан",
    "issue_date": "Дата выдачи",
    "details": "Дополнительно",
}


@sync_to_async
def get_viewer_by_chat_id(chat_id: int) -> Optional[DataBaseUser]:
    """Возвращает активного пользователя портала по Telegram chat_id."""
    return DataBaseUser.objects.filter(telegram_id=str(chat_id), is_active=True).first()


@sync_to_async
def create_task_from_ai_draft(user: DataBaseUser, draft: Dict[str, Any]) -> Task:
    """Создаёт задачу в tasks_app на основе подтверждённого черновика AI."""
    title = str(draft.get("title") or "").strip()[:200] or "Задача из голосового (Telegram)"
    description = str(draft.get("description") or "").strip()
    priority = str(draft.get("priority") or "primary").strip()
    if priority not in ALLOWED_PRIORITIES:
        priority = "primary"

    end_date = None
    raw_end = str(draft.get("deadline_iso") or "").strip()
    if raw_end:
        dt = parse_datetime(raw_end)
        if dt is None:
            d = parse_date(raw_end[:10])
            if d is not None:
                dt = datetime.datetime.combine(d, datetime.time(18, 0))
        if dt is not None:
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt, timezone.get_current_timezone())
            end_date = dt

    task = Task.objects.create(
        user=user,
        responsible=user,
        title=title,
        description=description,
        start_date=timezone.now(),
        end_date=end_date,
        priority=priority,
        status=TaskStatus.NEW,
    )
    TaskHistory.log(
        task=task,
        user=user,
        action=TaskHistory.ActionType.CREATED,
        comment="Создана из голосового сообщения в Telegram (AI)",
    )
    return task


def _try_parse_json_dict(raw: str) -> Optional[Dict[str, Any]]:
    cleaned = re.sub(r"^```(?:json)?\s*\n?", "", (raw or "").strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\n?```\s*$", "", cleaned).strip()
    if not cleaned.startswith("{"):
        m = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not m:
            return None
        cleaned = m.group(0)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def format_vision_result_text(raw_answer: str, mode: str) -> str:
    """Форматирует ответ Qwen3.5-9B Vision для Telegram HTML."""
    mode_titles = {
        "text": "📄 Распознанный текст (AI)",
        "table": "📊 Извлечённая таблица и данные (AI)",
        "contract": "📑 Реквизиты документа (AI)",
        "document": "🪪 Данные документа / справки (AI)",
        "free": "🤖 Результат анализа фото (AI)",
    }
    header = f"<b>{mode_titles.get(mode, '🤖 Результат анализа (AI)')}</b>"
    clean = (raw_answer or "").strip()
    if not clean:
        return f"{header}\n\nНе удалось распознать текст на изображении."

    if mode in ("contract", "document"):
        parsed = _try_parse_json_dict(clean)
        if parsed:
            rows: List[str] = []
            for key, val in parsed.items():
                if val is None or str(val).strip() == "" or str(val).strip().lower() == "null":
                    continue
                label = VISION_FIELD_LABELS.get(key, key)
                rows.append(f"• <b>{html.escape(str(label))}:</b> {html.escape(str(val).strip())}")
            if rows:
                body = "\n".join(rows)
                if len(body) > 3700:
                    body = body[:3700].rstrip() + "\n[…]"
                return f"{header}\n\n<blockquote>{body}</blockquote>"

    safe_text = html.escape(clean)
    if len(safe_text) > 3700:
        safe_text = safe_text[:3700].rstrip() + "\n\n<i>[текст сокращён по лимиту Telegram]</i>"
    return f"{header}\n\n<blockquote>{safe_text}</blockquote>"


def _format_task_draft_text(draft: Dict[str, Any]) -> str:
    title = html.escape(str(draft.get("title") or "Без названия"))
    desc = html.escape(str(draft.get("description") or "—"))
    prio = PRIORITY_LABELS.get(str(draft.get("priority") or "primary"), "Обычный")
    deadline = str(draft.get("deadline_iso") or "").strip() or "не указан"
    return (
        "📋 <b>Черновик задачи из голосового (AI)</b>\n\n"
        f"<blockquote><b>Название:</b> {title}\n"
        f"<b>Срок:</b> {html.escape(deadline)}\n"
        f"<b>Важность:</b> {html.escape(prio)}\n\n"
        f"{desc}</blockquote>\n\n"
        "Создать эту задачу в разделе «Задачи»?"
    )


async def _download_telegram_file_bytes(bot, file_id: str) -> bytes:
    buf = io.BytesIO()
    await bot.download(file_id, destination=buf)
    return buf.getvalue()


@router.message(F.voice | F.audio)
async def handle_voice_or_audio(message: types.Message, state: FSMContext) -> None:
    """Расшифровывает голосовое/аудио сообщение и предлагает создать задачу в /tasks/."""
    user = await get_viewer_by_chat_id(message.chat.id)
    if not user:
        await message.answer(
            "🔒 <b>Доступ ограничен</b>\n\n"
            "AI-расшифровка голосовых доступна только привязанным сотрудникам компании.",
            parse_mode="HTML",
        )
        return

    media = message.voice or message.audio
    if not media:
        return

    duration = getattr(media, "duration", 0) or 0
    file_size = getattr(media, "file_size", 0) or 0
    if duration > MAX_VOICE_DURATION_SEC:
        await message.answer(
            f"⚠️ Голосовое слишком длинное ({duration} сек). Максимум — {MAX_VOICE_DURATION_SEC // 60} минут.",
            parse_mode="HTML",
        )
        return
    if file_size > MAX_FILE_SIZE_BYTES:
        await message.answer("⚠️ Файл превышает лимит 15 МБ.", parse_mode="HTML")
        return

    if user.pk in ACTIVE_AI_USERS:
        await message.answer("⏳ Ваш предыдущий AI-запрос ещё обрабатывается. Подождите немного.")
        return

    online = await asyncio.to_thread(check_ai_online)
    if not online:
        await message.answer(
            "⚠️ <b>Локальный AI-сервер временно недоступен.</b>\n"
            "Остальные разделы бота (/tasks, /memos, /contacts, /flight) работают в штатном режиме.",
            parse_mode="HTML",
        )
        return

    orig_name = getattr(media, "file_name", None) or ("voice.ogg" if message.voice else "audio.mp3")
    if not os.path.splitext(orig_name)[1]:
        orig_name += ".ogg"

    status_msg = await message.answer("🎙 Расшифровываю сообщение локальным Whisper…")
    ACTIVE_AI_USERS.add(user.pk)
    try:
        audio_bytes = await _download_telegram_file_bytes(message.bot, media.file_id)
        result = await asyncio.to_thread(transcribe_voice_bytes, audio_bytes, orig_name)
        transcript = (result.get("text") or "").strip()
        if not transcript:
            await status_msg.edit_text("Не удалось распознать речь в сообщении.")
            return

        await state.update_data(ai_last_transcript=transcript)
        safe_tr = html.escape(transcript)
        if len(safe_tr) > 3600:
            safe_tr = safe_tr[:3600].rstrip() + "\n[…]"

        await status_msg.edit_text(
            f"🎙 <b>Расшифровка сообщения (AI)</b>\n\n<blockquote>{safe_tr}</blockquote>",
            reply_markup=get_ai_voice_result_keyboard(),
            parse_mode="HTML",
        )
    except Exception as exc:
        logger.warning("[TelegramAI:Voice] Ошибка обработки для user=%s: %s", user.pk, exc)
        await status_msg.edit_text(f"❌ Не удалось расшифровать сообщение: {html.escape(str(exc))}", parse_mode="HTML")
    finally:
        ACTIVE_AI_USERS.discard(user.pk)


@router.callback_query(F.data == "ai_voice_to_task")
async def cb_ai_voice_to_task(callback: types.CallbackQuery, state: FSMContext) -> None:
    user = await get_viewer_by_chat_id(callback.from_user.id)
    if not user:
        await callback.answer("Доступ ограничен.", show_alert=True)
        return

    data = await state.get_data()
    transcript = str(data.get("ai_last_transcript") or "").strip()
    if not transcript:
        await callback.answer("Текст расшифровки не найден. Отправьте голосовое заново.", show_alert=True)
        return

    if user.pk in ACTIVE_AI_USERS:
        await callback.answer("Дождитесь завершения предыдущего запроса.", show_alert=True)
        return

    online = await asyncio.to_thread(check_ai_online)
    if not online:
        await callback.answer("Локальный AI-сервер временно недоступен.", show_alert=True)
        return

    await callback.answer("Формирую черновик задачи…")
    ACTIVE_AI_USERS.add(user.pk)
    try:
        today_iso = timezone.localdate().isoformat()
        draft = await asyncio.to_thread(
            extract_task_from_transcript,
            transcript,
            user.title or user.username,
            today_iso,
        )
        await state.update_data(ai_task_draft=draft)
        if callback.message:
            await callback.message.answer(
                _format_task_draft_text(draft),
                reply_markup=get_ai_task_confirm_keyboard(),
                parse_mode="HTML",
            )
    except Exception as exc:
        logger.warning("[TelegramAI:VoiceTask] Ошибка извлечения задачи user=%s: %s", user.pk, exc)
        if callback.message:
            await callback.message.answer(f"❌ Ошибка формирования задачи: {html.escape(str(exc))}", parse_mode="HTML")
    finally:
        ACTIVE_AI_USERS.discard(user.pk)


@router.callback_query(F.data == "ai_task_confirm")
async def cb_ai_task_confirm(callback: types.CallbackQuery, state: FSMContext) -> None:
    user = await get_viewer_by_chat_id(callback.from_user.id)
    if not user:
        await callback.answer("Доступ ограничен.", show_alert=True)
        return

    data = await state.get_data()
    draft = data.get("ai_task_draft")
    if not isinstance(draft, dict):
        await callback.answer("Черновик задачи устарел.", show_alert=True)
        return

    try:
        task = await create_task_from_ai_draft(user, draft)
        await state.update_data(ai_task_draft=None)
        await callback.answer("Задача создана!")
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔗 Открыть задачу", url=f"https://corp.barkol.ru/tasks/{task.pk}/")]
            ]
        )
        if callback.message:
            await callback.message.edit_text(
                f"✅ <b>Задача #{task.pk} создана!</b>\n\n<b>{html.escape(task.title)}</b>",
                reply_markup=kb,
                parse_mode="HTML",
            )
    except Exception as exc:
        logger.exception("[TelegramAI:TaskCreate] Ошибка создания задачи: %s", exc)
        await callback.answer("Не удалось создать задачу.", show_alert=True)


async def _run_vision_for_file(
    target_msg: types.Message,
    bot,
    user: DataBaseUser,
    file_id: str,
    mode: str,
    prompt: str = "",
) -> None:
    if user.pk in ACTIVE_AI_USERS:
        await target_msg.answer("⏳ Ваш предыдущий AI-запрос ещё обрабатывается. Подождите немного.")
        return

    online = await asyncio.to_thread(check_ai_online)
    if not online:
        await target_msg.answer(
            "⚠️ <b>Локальный AI-сервер временно недоступен.</b>\n"
            "Остальные разделы бота работают в штатном режиме.",
            parse_mode="HTML",
        )
        return

    status_msg = await target_msg.answer("📸 Распознаю изображение через Qwen3.5-9B Vision…")
    ACTIVE_AI_USERS.add(user.pk)
    try:
        image_bytes = await _download_telegram_file_bytes(bot, file_id)
        if len(image_bytes) > MAX_FILE_SIZE_BYTES:
            await status_msg.edit_text("⚠️ Изображение превышает лимит 15 МБ.")
            return

        api_mode = mode
        api_prompt = prompt
        if mode == "text":
            api_mode = "free"
            api_prompt = (
                "Аккуратно перепиши весь текст с этого изображения с сохранением структуры, "
                "цифр, дат, ФИО и номеров. Ничего не выдумывай."
            )

        res = await asyncio.to_thread(
            recognize_image_bytes,
            image_bytes,
            "photo.jpg",
            api_mode,
            api_prompt,
        )
        formatted = format_vision_result_text(res.get("text") or "", mode=mode)
        await status_msg.edit_text(formatted, parse_mode="HTML")
    except Exception as exc:
        logger.warning("[TelegramAI:Vision] Ошибка распознавания user=%s: %s", user.pk, exc)
        await status_msg.edit_text(
            f"❌ Не удалось распознать изображение: {html.escape(str(exc))}",
            parse_mode="HTML",
        )
    finally:
        ACTIVE_AI_USERS.discard(user.pk)


@router.message(F.photo)
async def handle_photo_vision(message: types.Message, state: FSMContext) -> None:
    """Обрабатывает фото документа: с подписью — сразу анализирует, без подписи — предлагает режим."""
    user = await get_viewer_by_chat_id(message.chat.id)
    if not user:
        await message.answer(
            "🔒 <b>Доступ ограничен</b>\n\n"
            "Распознавание документов по фото доступно только привязанным сотрудникам компании.",
            parse_mode="HTML",
        )
        return

    if not message.photo:
        return
    best_photo = message.photo[-1]
    caption = (message.caption or "").strip()

    if caption:
        await _run_vision_for_file(message, message.bot, user, best_photo.file_id, mode="free", prompt=caption)
        return

    await state.update_data(ai_photo_file_id=best_photo.file_id)
    await message.answer(
        "📸 <b>Фото получено!</b>\nВыберите, что извлечь с изображения:",
        reply_markup=get_ai_photo_mode_keyboard(),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("ai_vision_run:"))
async def cb_ai_vision_run(callback: types.CallbackQuery, state: FSMContext) -> None:
    user = await get_viewer_by_chat_id(callback.from_user.id)
    if not user:
        await callback.answer("Доступ ограничен.", show_alert=True)
        return

    mode = (callback.data or "").split(":", 1)[1].strip()
    if mode not in ("text", "table", "contract", "document"):
        await callback.answer("Неизвестный режим.", show_alert=True)
        return

    data = await state.get_data()
    file_id = str(data.get("ai_photo_file_id") or "").strip()
    if not file_id:
        await callback.answer("Фото не найдено. Отправьте изображение заново.", show_alert=True)
        return

    await callback.answer("Запускаю распознавание…")
    if callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await _run_vision_for_file(callback.message, callback.bot, user, file_id, mode=mode)


@router.callback_query(F.data == "ai_dismiss")
async def cb_ai_dismiss(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
