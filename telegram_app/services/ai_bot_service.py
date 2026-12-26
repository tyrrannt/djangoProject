# -*- coding: utf-8 -*-
"""Клиент локального GPU-сервера БАРКОЛ AI для Telegram-бота.

Поддерживает:
- проверку доступности узла (/health) с кэшем в памяти (15 с);
- транскрибацию голосовых/аудио (/api/transcribe);
- извлечение черновика задачи из текста (/api/mail/extract-task);
- Vision-распознавание фото документов (/api/vision-extract).
"""

import logging
import mimetypes
import time
from typing import Any, Dict

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

_HEALTH_CACHE: Dict[str, Any] = {"ts": 0.0, "online": False}
_HEALTH_TTL_SEC = 15.0


def get_ai_base_url() -> str:
    """Возвращает базовый URL локального AI-сервера."""
    return getattr(settings, "AI_DOCSEARCH_URL", "http://127.0.0.1:8765").rstrip("/")


def get_ai_timeout() -> int:
    """Возвращает таймаут чтения ответа AI-сервера (сек)."""
    try:
        return int(getattr(settings, "AI_DOCSEARCH_TIMEOUT", 180))
    except (TypeError, ValueError):
        return 180


def _raise_for_ai_error(resp: requests.Response) -> None:
    detail = f"Ошибка AI-сервера (HTTP {resp.status_code})"
    try:
        body = resp.json()
        if isinstance(body, dict) and body.get("detail"):
            detail = str(body["detail"])
    except Exception:
        pass
    raise RuntimeError(detail)


def check_ai_online(force: bool = False) -> bool:
    """Проверяет доступность локального AI-сервера с коротким кэшем."""
    now = time.monotonic()
    if not force and (now - _HEALTH_CACHE["ts"]) < _HEALTH_TTL_SEC:
        return bool(_HEALTH_CACHE["online"])

    online = False
    try:
        resp = requests.get(f"{get_ai_base_url()}/health", timeout=1.5)
        online = resp.status_code == 200
    except Exception:
        online = False

    _HEALTH_CACHE["ts"] = now
    _HEALTH_CACHE["online"] = online
    return online


def transcribe_voice_bytes(audio_bytes: bytes, filename: str = "voice.ogg") -> Dict[str, Any]:
    """Отправляет голосовое/аудио на локальный Whisper для быстрой расшифровки."""
    if not audio_bytes:
        raise ValueError("Пустой аудиофайл.")

    ctype = mimetypes.guess_type(filename)[0] or "audio/ogg"
    resp = requests.post(
        f"{get_ai_base_url()}/api/transcribe",
        files={"file": (filename, audio_bytes, ctype)},
        data={
            "summarize": "false",
            "diarize": "false",
            "language": "auto",
        },
        timeout=(5, get_ai_timeout()),
    )
    if resp.status_code >= 400:
        _raise_for_ai_error(resp)

    data = resp.json() if resp.content else {}
    text = str(data.get("text") or data.get("transcript") or "").strip()
    if not text and isinstance(data.get("segments"), list):
        parts = [str(seg.get("text") or "").strip() for seg in data["segments"] if isinstance(seg, dict)]
        text = " ".join(p for p in parts if p).strip()

    return {
        "text": text,
        "language": str(data.get("language") or "").strip(),
        "elapsed_s": data.get("elapsed_s") or data.get("duration_s"),
    }


def extract_task_from_transcript(
    transcript_text: str,
    sender_name: str,
    today_iso: str,
) -> Dict[str, Any]:
    """Извлекает черновик задачи (название, описание, дедлайн, важность) из текста."""
    clean = (transcript_text or "").strip()
    if not clean:
        raise ValueError("Пустой текст для формирования задачи.")

    resp = requests.post(
        f"{get_ai_base_url()}/api/mail/extract-task",
        data={
            "subject": "Голосовое поручение из Telegram",
            "body_text": clean,
            "sender": sender_name or "",
            "today_iso": today_iso or "",
        },
        timeout=(5, get_ai_timeout()),
    )
    if resp.status_code >= 400:
        _raise_for_ai_error(resp)

    data = resp.json() if resp.content else {}
    return {
        "title": str(data.get("title") or "").strip()[:200],
        "description": str(data.get("description") or clean).strip(),
        "deadline_iso": str(data.get("deadline_iso") or "").strip(),
        "priority": str(data.get("priority") or "primary").strip(),
    }


def recognize_image_bytes(
    image_bytes: bytes,
    filename: str = "photo.jpg",
    mode: str = "table",
    prompt: str = "",
) -> Dict[str, Any]:
    """Отправляет изображение документа на локальную Vision-модель Qwen3.5-9B."""
    if not image_bytes:
        raise ValueError("Пустой файл изображения.")

    ctype = mimetypes.guess_type(filename)[0] or "image/jpeg"
    resp = requests.post(
        f"{get_ai_base_url()}/api/vision-extract",
        files={"file": (filename, image_bytes, ctype)},
        data={
            "mode": mode,
            "prompt": prompt or "",
        },
        timeout=(5, get_ai_timeout()),
    )
    if resp.status_code >= 400:
        _raise_for_ai_error(resp)

    data = resp.json() if resp.content else {}
    answer = str(data.get("result") or data.get("text") or data.get("content") or "").strip()
    return {
        "text": answer,
        "elapsed_s": data.get("elapsed_s"),
    }
