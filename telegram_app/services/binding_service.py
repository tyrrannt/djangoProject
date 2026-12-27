# -*- coding: utf-8 -*-
"""Сервис одноразовых подписанных токенов привязки Telegram-бота и локальных SVG QR-кодов."""

import hashlib
import hmac
import io
import time
from typing import Optional, Tuple

import qrcode
import qrcode.image.svg
from django.conf import settings
from django.core.cache import cache

BINDING_TTL_SECONDS = 600  # 10 минут
_CACHE_PREFIX = "tg_bind_used:"


def _sign_payload(payload: str) -> str:
    secret = str(settings.SECRET_KEY).encode("utf-8")
    msg = f"tg_bind:{payload}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()[:16]


def generate_binding_token(user_id: int, ttl_seconds: int = BINDING_TTL_SECONDS) -> str:
    """Генерирует одноразовый подписанный deep-link токен формата link_<uid>_<exp>_<sig>."""
    exp_ts = int(time.time()) + max(60, int(ttl_seconds))
    payload = f"{int(user_id)}_{exp_ts}"
    sig = _sign_payload(payload)
    return f"link_{payload}_{sig}"


def verify_binding_token(token: str) -> Optional[int]:
    """Проверяет подпись, срок действия и одноразовость токена. Возвращает user_id или None."""
    clean = str(token or "").strip()
    if not clean.startswith("link_"):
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
    """Формирует одноразовую ссылку t.me/<bot>?start=link_... и возвращает (deep_link, bot_username)."""
    bot_username = (getattr(settings, "TELEGRAM_BOT_USERNAME", "corp_user_bot") or "corp_user_bot").strip().lstrip("@")
    token = generate_binding_token(user_id, ttl_seconds=ttl_seconds)
    return f"https://t.me/{bot_username}?start={token}", bot_username


def build_qr_svg(data: str) -> str:
    """Генерирует автономный SVG QR-код без внешних CDN."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(str(data))
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    svg_text = buf.getvalue().decode("utf-8", errors="replace")
    # Убираем XML-заголовок, чтобы SVG безопасно встраивался в HTML
    if svg_text.startswith("<?xml"):
        idx = svg_text.find("<svg")
        if idx != -1:
            svg_text = svg_text[idx:]
    return svg_text
