from __future__ import annotations

import html
import mimetypes
import re

import requests
from django.conf import settings

ALLOWED_MAIL_ATT_EXTS = {".pdf", ".docx", ".doc"}

_STYLE_SCRIPT_RE = re.compile(r"<(?:style|script)\b[^>]*>.*?</(?:style|script)>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_INVISIBLE_CHARS_RE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u2000-\u200f\u202a-\u202f\u205f-\u206f\u3000\u3164\ufeff\uffa0]+"
)


def get_ai_base_url() -> str:
    return getattr(settings, "AI_DOCSEARCH_URL", "http://127.0.0.1:8765").rstrip("/")


def get_ai_timeout() -> int:
    try:
        return int(getattr(settings, "AI_DOCSEARCH_TIMEOUT", 180))
    except (TypeError, ValueError):
        return 180


def html_to_plain_text(raw: str) -> str:
    text = raw or ""
    text = _STYLE_SCRIPT_RE.sub(" ", text)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(?:p|div|li|tr|h[1-6])>", "\n", text, flags=re.IGNORECASE)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _INVISIBLE_CHARS_RE.sub(" ", text)
    lines = [re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def check_mail_ai_status() -> dict:
    base = get_ai_base_url()
    try:
        resp = requests.get(f"{base}/health", timeout=1.5)
        if resp.status_code != 200:
            return {"online": False}
        data = resp.json()
        llm = data.get("llm") or {}
        return {
            "online": True,
            "llm_available": bool(llm.get("available")),
            "queue": data.get("queue") or {},
        }
    except Exception:
        return {"online": False}


def call_mail_ai(endpoint: str, payload: dict) -> dict:
    base = get_ai_base_url()
    timeout = get_ai_timeout()
    resp = requests.post(
        f"{base}{endpoint}",
        json=payload,
        timeout=(5, timeout),
    )
    if resp.status_code >= 400:
        detail = f"Ошибка AI-сервера (HTTP {resp.status_code})"
        try:
            body = resp.json()
            if body.get("detail"):
                detail = str(body["detail"])
        except Exception:
            pass
        raise RuntimeError(detail)
    return resp.json()


def call_mail_ai_summarize_with_attachments(
    subject: str,
    body_text: str,
    sender: str,
    attachments: list[tuple[str, bytes]],
) -> dict:
    base = get_ai_base_url()
    timeout = get_ai_timeout()
    files = []
    for fname, raw_bytes in attachments:
        ctype = mimetypes.guess_type(fname)[0] or "application/octet-stream"
        files.append(("files", (fname, raw_bytes, ctype)))
    data = {
        "subject": subject,
        "body_text": body_text,
        "sender": sender,
    }
    resp = requests.post(
        f"{base}/api/mail/summarize-with-attachments",
        data=data,
        files=files,
        timeout=(5, timeout),
    )
    if resp.status_code >= 400:
        detail = f"Ошибка AI-сервера (HTTP {resp.status_code})"
        try:
            body = resp.json()
            if body.get("detail"):
                detail = str(body["detail"])
        except Exception:
            pass
        raise RuntimeError(detail)
    return resp.json()


def call_mail_ai_extract_task(
    subject: str,
    body_text: str,
    sender: str,
    today_iso: str,
    attachments: list[tuple[str, bytes]],
) -> dict:
    base = get_ai_base_url()
    timeout = get_ai_timeout()
    files = []
    for fname, raw_bytes in attachments:
        ctype = mimetypes.guess_type(fname)[0] or "application/octet-stream"
        files.append(("files", (fname, raw_bytes, ctype)))
    data = {
        "subject": subject,
        "body_text": body_text,
        "sender": sender,
        "today_iso": today_iso,
    }
    resp = requests.post(
        f"{base}/api/mail/extract-task",
        data=data,
        files=files if files else None,
        timeout=(5, timeout),
    )
    if resp.status_code >= 400:
        detail = f"Ошибка AI-сервера (HTTP {resp.status_code})"
        try:
            body = resp.json()
            if body.get("detail"):
                detail = str(body["detail"])
        except Exception:
            pass
        raise RuntimeError(detail)
    return resp.json()
