# -*- coding: utf-8 -*-
"""Единый API-эндпоинт локального голосового ввода (faster-whisper через БАРКОЛ AI)."""

import logging
import os

import requests
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

logger = logging.getLogger(__name__)

ALLOWED_VOICE_EXTS = {
    ".webm", ".ogg", ".opus", ".wav", ".mp3", ".m4a", ".mp4", ".flac", ".aac",
}
MIME_TO_EXT = {
    "audio/webm": ".webm",
    "video/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/opus": ".opus",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".aac",
    "audio/flac": ".flac",
}
MAX_VOICE_BYTES = 15 * 1024 * 1024  # 15 МБ


def _resolve_ext(filename: str, content_type: str) -> str:
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in ALLOWED_VOICE_EXTS:
        return ext
    base_ct = (content_type or "").split(";", 1)[0].strip().lower()
    return MIME_TO_EXT.get(base_ct, "")


@login_required
@require_POST
def voice_transcribe_api(request):
    """Распознаёт короткую голосовую запись локальным БАРКОЛ AI (faster-whisper).

    POST multipart/form-data:
        audio: аудиофайл (webm/ogg/opus/wav/mp3/m4a/mp4, <= 15 МБ)
        mode: 'search' | 'email' | 'thesis'
    """
    audio = request.FILES.get("audio")
    if not audio:
        return JsonResponse({"ok": False, "error": "Аудиофайл не получен."}, status=400)
    if audio.size > MAX_VOICE_BYTES:
        return JsonResponse(
            {"ok": False, "error": "Размер аудиозаписи превышает 15 МБ."},
            status=400,
        )

    ext = _resolve_ext(audio.name or "", getattr(audio, "content_type", ""))
    if not ext:
        return JsonResponse(
            {"ok": False, "error": "Неподдерживаемый формат аудиозаписи."},
            status=400,
        )

    mode = (request.POST.get("mode") or "email").strip().lower()
    ai_url = (getattr(settings, "AI_DOCSEARCH_URL", "http://127.0.0.1:8765") or "").rstrip("/")
    upload_name = f"voice{ext}"
    content_type = getattr(audio, "content_type", "") or "application/octet-stream"

    try:
        audio_bytes = audio.read()
        resp = requests.post(
            f"{ai_url}/api/transcribe",
            data={
                "language": "ru",
                "summarize": "false",
                "diarize": "false",
            },
            files={"file": (upload_name, audio_bytes, content_type)},
            timeout=45,
        )
    except requests.RequestException as exc:
        logger.warning("[VoiceAPI] БАРКОЛ AI недоступен: %s", exc)
        return JsonResponse(
            {"ok": False, "error": "Локальный сервер БАРКОЛ AI сейчас недоступен."},
            status=503,
        )

    if resp.status_code != 200:
        logger.warning("[VoiceAPI] HTTP %s от БАРКОЛ AI: %s", resp.status_code, (resp.text or "")[:300])
        return JsonResponse(
            {"ok": False, "error": "Не удалось распознать речь. Попробуйте ещё раз."},
            status=503,
        )

    try:
        data = resp.json() or {}
    except ValueError:
        return JsonResponse(
            {"ok": False, "error": "Некорректный ответ от сервера распознавания."},
            status=503,
        )

    text = str(data.get("text") or data.get("transcript") or "").strip()
    if mode == "search":
        text = text.rstrip(" .!?…").strip()

    if not text:
        return JsonResponse(
            {"ok": False, "error": "Речь не распознана. Попробуйте говорить ближе к микрофону."},
            status=200,
        )

    return JsonResponse({
        "ok": True,
        "text": text,
        "mode": mode,
    })
