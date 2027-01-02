# -*- coding: utf-8 -*-
"""API мгновенного перехода с мобильного на ПК (Portal Handoff) + отправка ссылки в TG/MAX."""

import html
import json
import logging
import time
import uuid

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST

logger = logging.getLogger(__name__)

HANDOFF_TTL_SECONDS = 180  # 3 минуты


def _cache_key(user_id: int) -> str:
    return f"portal_handoff_u{user_id}"


def _sanitize_relative_path(raw_path: str) -> str:
    """Разрешает строго относительный путь внутри портала (защита от Open Redirect)."""
    path = (raw_path or "").strip()
    if not path:
        return ""
    if any(ch in path for ch in ("\r", "\n", "\x00", "\\")):
        return ""
    if not path.startswith("/") or path.startswith("//"):
        return ""
    low = path.lower()
    if low.startswith("/javascript:") or low.startswith("/data:"):
        return ""
    return path[:500]


def _parse_json(request) -> dict:
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


@login_required
@require_POST
def handoff_push_api(request):
    """Сохраняет текущий открытый документ/страницу телефона в кеше для подхвата на ПК."""
    payload = _parse_json(request)
    path = _sanitize_relative_path(payload.get("path", ""))
    if not path:
        return JsonResponse({"ok": False, "error": "Некорректный адрес страницы."}, status=400)

    title = (str(payload.get("title") or "").strip() or "Страница портала")[:160]
    item = {
        "id": uuid.uuid4().hex,
        "path": path,
        "title": title,
        "created_at": int(time.time()),
    }
    cache.set(_cache_key(request.user.pk), item, timeout=HANDOFF_TTL_SECONDS)
    return JsonResponse({"ok": True, "item": item})


@login_required
@require_GET
def handoff_poll_api(request):
    """Проверяет, есть ли ожидающая ссылка Handoff с телефона для текущего пользователя."""
    item = cache.get(_cache_key(request.user.pk))
    return JsonResponse({"ok": True, "item": item if isinstance(item, dict) else None})


@login_required
@require_POST
def handoff_ack_api(request):
    """Подтверждает получение/закрытие Handoff-уведомления на ПК."""
    payload = _parse_json(request)
    ack_id = str(payload.get("id") or "").strip()
    key = _cache_key(request.user.pk)
    cur = cache.get(key)
    if not ack_id or (isinstance(cur, dict) and cur.get("id") == ack_id):
        cache.delete(key)
    return JsonResponse({"ok": True})


@login_required
@require_POST
def handoff_send_messenger_api(request):
    """Отправляет ссылку на текущую страницу лично пользователю в Telegram и/или MAX."""
    payload = _parse_json(request)
    path = _sanitize_relative_path(payload.get("path", ""))
    if not path:
        return JsonResponse({"ok": False, "error": "Некорректный адрес страницы."}, status=400)

    title = (str(payload.get("title") or "").strip() or "Документ портала БАРКОЛ")[:160]
    portal_url = (getattr(settings, "PORTAL_URL", "https://corp.barkol.ru") or "https://corp.barkol.ru").rstrip("/")
    full_url = f"{portal_url}{path}"
    safe_title = html.escape(title)

    tg_res = {"sent": False, "error": None}
    max_res = {"sent": False, "error": None}

    tg_id = getattr(request.user, "telegram_id", None)
    if tg_id:
        try:
            from telegram_app.services.telegram_service import UniversalTelegramService
            ok, err = UniversalTelegramService.send_message_sync(
                chat_id=tg_id,
                text=f"💻 <b>Открыть на ПК</b>\n{safe_title}",
                parse_mode="HTML",
                reply_markup={"inline_keyboard": [[{"text": "🌐 Открыть документ", "url": full_url}]]},
            )
            tg_res["sent"] = bool(ok)
            tg_res["error"] = err
        except Exception as exc:
            logger.warning("[Handoff] Ошибка отправки в Telegram: %s", exc)
            tg_res["error"] = str(exc)
    else:
        tg_res["error"] = "Telegram не привязан"

    max_id = (getattr(request.user, "max_id", "") or "").strip()
    if max_id:
        try:
            from max_app.services.max_service import UniversalMaxService
            ok, err = UniversalMaxService.send_to_user_sync(
                user_id=max_id,
                text=f"💻 <b>Открыть на ПК</b>\n{safe_title}",
                attachments=[{"type": "inline_keyboard", "payload": {"buttons": [[{"type": "link", "text": "🌐 Открыть документ", "url": full_url}]]}}],
                fmt="html",
            )
            max_res["sent"] = bool(ok)
            max_res["error"] = err
        except Exception as exc:
            logger.warning("[Handoff] Ошибка отправки в MAX: %s", exc)
            max_res["error"] = str(exc)
    else:
        max_res["error"] = "MAX не привязан"

    any_sent = tg_res["sent"] or max_res["sent"]
    return JsonResponse({
        "ok": any_sent,
        "telegram": tg_res,
        "max": max_res,
        "error": None if any_sent else "Не привязан ни Telegram, ни MAX (или ошибка отправки).",
    })
