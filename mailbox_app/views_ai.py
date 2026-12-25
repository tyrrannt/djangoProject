from __future__ import annotations

import json
import os

import requests
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse
from django.views import View

from mailbox_app.services.ai_mail_service import (
    ALLOWED_MAIL_ATT_EXTS,
    call_mail_ai,
    call_mail_ai_summarize_with_attachments,
    check_mail_ai_status,
    html_to_plain_text,
)
from mailbox_app.views import MailboxBaseMixin


def _parse_json_body(request) -> dict:
    try:
        data = json.loads((request.body or b"{}").decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}


class MailboxAIStatusAPIView(LoginRequiredMixin, View):
    """Быстрая проверка доступности локального AI-сервера для /mail/."""

    def get(self, request):
        return JsonResponse(check_mail_ai_status())


class MailboxAISummarizeAPIView(MailboxBaseMixin, View):
    """Краткая суть переписки, поручения, сроки и PDF/Word-вложения (строго по тексту)."""

    def post(self, request):
        data = _parse_json_body(request)
        body_text = html_to_plain_text(str(data.get("body") or ""))
        subject = str(data.get("subject") or "").strip()
        sender = str(data.get("sender") or "").strip()
        folder = str(data.get("folder") or "").strip()
        uid_raw = data.get("uid")
        att_parts = data.get("attachment_parts") or []

        if not body_text and not subject and not att_parts:
            return JsonResponse({"detail": "Письмо не содержит текста для анализа."}, status=400)

        fetched_attachments: list[tuple[str, bytes]] = []
        if folder and uid_raw and isinstance(att_parts, list) and att_parts:
            try:
                uid_int = int(uid_raw)
                account = self.get_account()
                with self.get_imap_service(account) as imap_svc:
                    for p_idx in att_parts[:5]:
                        if not str(p_idx).isdigit():
                            continue
                        res_att = imap_svc.download_attachment(folder, uid_int, int(p_idx))
                        if not res_att:
                            continue
                        fname, _ctype, raw_bytes = res_att
                        ext = os.path.splitext(fname or "")[1].lower()
                        if ext in ALLOWED_MAIL_ATT_EXTS and raw_bytes and len(raw_bytes) <= 20 * 1024 * 1024:
                            fetched_attachments.append((os.path.basename(fname), raw_bytes))
            except Exception:
                fetched_attachments = []

        try:
            if fetched_attachments:
                res = call_mail_ai_summarize_with_attachments(
                    subject=subject,
                    body_text=body_text,
                    sender=sender,
                    attachments=fetched_attachments,
                )
            else:
                res = call_mail_ai(
                    "/api/mail/summarize",
                    {"subject": subject, "body_text": body_text, "sender": sender},
                )
            return JsonResponse(res)
        except (requests.ConnectionError, requests.Timeout):
            return JsonResponse({"detail": "AI-сервер недоступен или превышен таймаут."}, status=503)
        except RuntimeError as exc:
            return JsonResponse({"detail": str(exc)}, status=503)


class MailboxAITranslateAPIView(LoginRequiredMixin, View):
    """Локальный перевод письма (EN ↔ RU и другие языки)."""

    def post(self, request):
        data = _parse_json_body(request)
        body_text = html_to_plain_text(str(data.get("body") or ""))
        subject = str(data.get("subject") or "").strip()
        target_lang = str(data.get("target_lang") or "ru").strip().lower()
        if not body_text and not subject:
            return JsonResponse({"detail": "Письмо не содержит текста для перевода."}, status=400)
        try:
            res = call_mail_ai(
                "/api/mail/translate",
                {"subject": subject, "body_text": body_text, "target_lang": target_lang},
            )
            return JsonResponse(res)
        except (requests.ConnectionError, requests.Timeout):
            return JsonResponse({"detail": "AI-сервер недоступен или превышен таймаут."}, status=503)
        except RuntimeError as exc:
            return JsonResponse({"detail": str(exc)}, status=503)


class MailboxAIDraftAPIView(LoginRequiredMixin, View):
    """Генерация делового ответа по тезису или улучшение черновика."""

    def post(self, request):
        data = _parse_json_body(request)
        mode = "improve" if data.get("mode") == "improve" else "reply"
        thesis = str(data.get("thesis") or "").strip()
        tone = str(data.get("tone") or "official").strip()
        language = str(data.get("language") or "ru").strip().lower()
        subject = str(data.get("subject") or "").strip()
        context_text = html_to_plain_text(str(data.get("context_text") or ""))
        draft_text = html_to_plain_text(str(data.get("draft_text") or ""))

        if mode == "reply" and not thesis:
            return JsonResponse({"detail": "Введите краткий тезис ответа."}, status=400)
        if mode == "improve" and not draft_text:
            return JsonResponse({"detail": "Сначала напишите черновик в редакторе."}, status=400)

        sender_name = ""
        try:
            sender_name = request.user.get_full_name() or ""
        except Exception:
            sender_name = ""

        try:
            res = call_mail_ai(
                "/api/mail/draft",
                {
                    "thesis": thesis,
                    "mode": mode,
                    "tone": tone,
                    "language": language,
                    "subject": subject,
                    "context_text": context_text,
                    "draft_text": draft_text,
                    "sender_name": sender_name,
                },
            )
            return JsonResponse(res)
        except (requests.ConnectionError, requests.Timeout):
            return JsonResponse({"detail": "AI-сервер недоступен или превышен таймаут."}, status=503)
        except RuntimeError as exc:
            return JsonResponse({"detail": str(exc)}, status=503)


class MailboxAICheckAPIView(LoginRequiredMixin, View):
    """Проверка письма перед отправкой: ошибки, тон, забытые вложения."""

    def post(self, request):
        data = _parse_json_body(request)
        body_text = html_to_plain_text(str(data.get("body_text") or ""))
        subject = str(data.get("subject") or "").strip()
        has_attachments = bool(data.get("has_attachments"))
        if not body_text:
            return JsonResponse({"detail": "Текст письма пуст."}, status=400)
        try:
            res = call_mail_ai(
                "/api/mail/check",
                {"subject": subject, "body_text": body_text, "has_attachments": has_attachments},
            )
            return JsonResponse(res)
        except (requests.ConnectionError, requests.Timeout):
            return JsonResponse({"detail": "AI-сервер недоступен или превышен таймаут."}, status=503)
        except RuntimeError as exc:
            return JsonResponse({"detail": str(exc)}, status=503)
