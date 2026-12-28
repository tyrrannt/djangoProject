# -*- coding: utf-8 -*-
"""Сервис одноразовых подписанных токенов привязки MAX-бота и локальных SVG QR-кодов."""

import hashlib
import hmac
import time
from typing import Optional, Tuple

from django.conf import settings
from django.core.cache import cache

from telegram_app.services.binding_service import build_qr_svg  # noqa: F401

BINDING_TTL_SECONDS = 600  # 10 минут
_CACHE_PREFIX = "max_bind_used:"


def _sign_payload(payload: str) -> str:
    secret = str(settings.SECRET_KEY).encode("utf-8")
    msg = f"max_bind:{payload}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()[:16]


def generate_binding_token(user_id: int, ttl_seconds: int = BINDING_TTL_SECONDS) -> str:
    """Генерирует одноразовый подписанный deep-link токен формата maxlink_<uid>_<exp>_<sig>."""
    exp_ts = int(time.time()) + max(60, int(ttl_seconds))
    payload = f"{int(user_id)}_{exp_ts}"
    sig = _sign_payload(payload)
    return f"maxlink_{payload}_{sig}"


def verify_binding_token(token: str) -> Optional[int]:
    """Проверяет подпись, срок действия и одноразовость токена. Возвращает user_id или None."""
    clean = str(token or "").strip()
    if not clean.startswith("maxlink_"):
        return None
    parts = clean.split("_")
    if len(parts) != 4:
        return None
    _, uid_str, exp_str, provided_sig = parts
    if not uid_str.isdigit() or not exp_str.isdigit() or not provided_sig:
        return None

    payload = f"{uid_str}_{exp_str}"
    expected_sig = _sign_payload(payload)
    if not hmac.compare_digest(provided_sig, expected_sig):
        return None

    exp_ts = int(exp_str)
    if exp_ts < int(time.time()):
        return None

    used_key = f"{_CACHE_PREFIX}{clean}"
    if cache.get(used_key):
        return None

    cache.set(used_key, 1, timeout=BINDING_TTL_SECONDS)
    return int(uid_str)


def build_binding_deep_link(user_id: int, ttl_seconds: int = BINDING_TTL_SECONDS) -> Tuple[str, str]:
    """Формирует одноразовую ссылку https://max.ru/<bot>?start=maxlink_... и возвращает (url, username)."""
    bot_username = (getattr(settings, "MAX_BOT_USERNAME", "") or "").strip().lstrip("@")
    if not bot_username:
        return "", ""
    token = generate_binding_token(user_id, ttl_seconds=ttl_seconds)
    return f"https://max.ru/{bot_username}?start={token}", bot_username
