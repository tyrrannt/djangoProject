# -*- coding: utf-8 -*-
"""Универсальный сервис взаимодействия с MAX Bot API (прямое подключение без прокси)."""

import logging
import mimetypes
import os
import time
from typing import Any, Dict, List, Optional, Tuple, Union

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


class UniversalMaxService:
    """Централизованный сервис отправки сообщений и файлов в MAX."""

    @classmethod
    def get_token(cls) -> str:
        token = getattr(settings, "MAX_BOT_TOKEN", "")
        return str(token).strip() if token else ""

    @classmethod
    def get_base_url(cls) -> str:
        base = getattr(settings, "MAX_API_BASE_URL", "https://platform-api.max.ru")
        return str(base).strip().rstrip("/")

    @classmethod
    def _new_session(cls) -> requests.Session:
        """Создаёт HTTP-сессию, полностью игнорирующую системные прокси и WireGuard."""
        session = requests.Session()
        session.trust_env = False
        return session

    @classmethod
    def _auth_headers(cls, token: str) -> Dict[str, str]:
        return {
            "Authorization": token,
            "Content-Type": "application/json",
        }

    @classmethod
    def build_inline_keyboard(cls, rows: List[List[Dict[str, Any]]]) -> Dict[str, Any]:
        """Преобразует строки кнопок в формат attachment `inline_keyboard` MAX Bot API."""
        normalized_rows: List[List[Dict[str, Any]]] = []
        for row in rows:
            norm_row: List[Dict[str, Any]] = []
            for btn in row:
                if not isinstance(btn, dict):
                    continue
                text = str(btn.get("text") or "").strip()
                if not text:
                    continue
                if btn.get("type") == "request_contact":
                    norm_row.append({
                        "type": "request_contact",
                        "text": text,
                    })
                elif btn.get("url"):
                    norm_row.append({
                        "type": "link",
                        "text": text,
                        "url": str(btn["url"]),
                    })
                else:
                    payload = btn.get("payload")
                    if payload is None:
                        payload = btn.get("callback_data", "")
                    norm_row.append({
                        "type": "callback",
                        "text": text,
                        "payload": str(payload),
                    })
            if norm_row:
                normalized_rows.append(norm_row)
        return {
            "type": "inline_keyboard",
            "payload": {"buttons": normalized_rows},
        }

    @classmethod
    def send_message_sync(
        cls,
        user_id: Optional[Union[str, int]] = None,
        chat_id: Optional[Union[str, int]] = None,
        text: str = "",
        buttons: Optional[List[List[Dict[str, Any]]]] = None,
        fmt: str = "html",
        timeout: int = 10,
    ) -> Tuple[bool, Optional[str]]:
        """Отправляет текстовое сообщение в MAX напрямую (trust_env=False)."""
        token = cls.get_token()
        if not token:
            msg = "MAX Bot Token не задан в настройках Django (MAX_BOT_TOKEN)."
            logger.debug("[UniversalMax] %s", msg)
            return False, msg

        params: Dict[str, str] = {}
        if chat_id is not None and str(chat_id).strip():
            params["chat_id"] = str(chat_id).strip()
        elif user_id is not None and str(user_id).strip():
            params["user_id"] = str(user_id).strip()
        else:
            return False, "Не указан chat_id или user_id получателя."

        body: Dict[str, Any] = {
            "text": text,
        }
        if fmt:
            body["format"] = fmt
        if buttons:
            body["attachments"] = [cls.build_inline_keyboard(buttons)]

        url = f"{cls.get_base_url()}/messages"
        try:
            with cls._new_session() as session:
                resp = session.post(
                    url,
                    params=params,
                    json=body,
                    headers=cls._auth_headers(token),
                    timeout=timeout,
                )
            if 200 <= resp.status_code < 300:
                return True, None
            err = f"HTTP {resp.status_code}: {resp.text[:300]}"
            logger.warning("[UniversalMax] Ошибка отправки сообщения: %s", err)
            return False, err
        except Exception as exc:
            logger.warning("[UniversalMax] Сетевая ошибка отправки: %s", exc)
            return False, str(exc)

    @classmethod
    def send_document_sync(
        cls,
        user_id: Optional[Union[str, int]] = None,
        chat_id: Optional[Union[str, int]] = None,
        document_path: str = "",
        caption: str = "",
        buttons: Optional[List[List[Dict[str, Any]]]] = None,
        fmt: str = "html",
        timeout: int = 30,
    ) -> Tuple[bool, Optional[str]]:
        """Загружает файл в MAX и отправляет сообщение с вложением."""
        token = cls.get_token()
        if not token:
            return False, "MAX Bot Token не задан в настройках Django (MAX_BOT_TOKEN)."
        if not document_path or not os.path.isfile(document_path):
            return False, f"Файл не найден: {document_path}"

        params: Dict[str, str] = {}
        if chat_id is not None and str(chat_id).strip():
            params["chat_id"] = str(chat_id).strip()
        elif user_id is not None and str(user_id).strip():
            params["user_id"] = str(user_id).strip()
        else:
            return False, "Не указан chat_id или user_id получателя."

        filename = os.path.basename(document_path)
        ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        base = cls.get_base_url()
        try:
            with cls._new_session() as session:
                up_resp = session.post(
                    f"{base}/uploads",
                    params={"type": "file"},
                    headers={"Authorization": token},
                    timeout=timeout,
                )
                if not (200 <= up_resp.status_code < 300):
                    return False, f"uploads HTTP {up_resp.status_code}: {up_resp.text[:250]}"
                upload_url = (up_resp.json() or {}).get("url")
                if not upload_url:
                    return False, "MAX API не вернул URL для загрузки файла."

                with open(document_path, "rb") as fh:
                    file_resp = session.post(
                        upload_url,
                        files={"data": (filename, fh, ctype)},
                        timeout=timeout,
                    )
                if not (200 <= file_resp.status_code < 300):
                    return False, f"file upload HTTP {file_resp.status_code}: {file_resp.text[:250]}"
                file_payload = file_resp.json() if file_resp.content else {}

                attachments: List[Dict[str, Any]] = [
                    {"type": "file", "payload": file_payload}
                ]
                if buttons:
                    attachments.append(cls.build_inline_keyboard(buttons))

                body: Dict[str, Any] = {
                    "text": caption or filename,
                    "attachments": attachments,
                }
                if fmt:
                    body["format"] = fmt

                msg_resp = session.post(
                    f"{base}/messages",
                    params=params,
                    json=body,
                    headers=cls._auth_headers(token),
                    timeout=timeout,
                )
                if 200 <= msg_resp.status_code < 300:
                    return True, None
                return False, f"HTTP {msg_resp.status_code}: {msg_resp.text[:250]}"
        except Exception as exc:
            logger.warning("[UniversalMax] Ошибка отправки документа: %s", exc)
            return False, str(exc)

    @classmethod
    def send_photo_sync(
        cls,
        user_id: Optional[Union[str, int]] = None,
        chat_id: Optional[Union[str, int]] = None,
        photo_bytes: bytes = b"",
        filename: str = "card.png",
        caption: str = "",
        buttons: Optional[List[List[Dict[str, Any]]]] = None,
        fmt: str = "html",
        timeout: int = 30,
    ) -> Tuple[bool, Optional[str]]:
        """Загружает изображение (открытку) в MAX и отправляет сообщение с вложением."""
        token = cls.get_token()
        if not token:
            return False, "MAX Bot Token не задан в настройках Django (MAX_BOT_TOKEN)."
        if not photo_bytes:
            return False, "Пустой файл изображения."

        params: Dict[str, str] = {}
        if chat_id is not None and str(chat_id).strip():
            params["chat_id"] = str(chat_id).strip()
        elif user_id is not None and str(user_id).strip():
            params["user_id"] = str(user_id).strip()
        else:
            return False, "Не указан chat_id или user_id получателя."

        safe_name = os.path.basename(filename or "card.png")
        ctype = mimetypes.guess_type(safe_name)[0] or "image/png"
        base = cls.get_base_url()
        try:
            with cls._new_session() as session:
                up_resp = session.post(
                    f"{base}/uploads",
                    params={"type": "image"},
                    headers={"Authorization": token},
                    timeout=timeout,
                )
                if not (200 <= up_resp.status_code < 300):
                    return False, f"uploads HTTP {up_resp.status_code}: {up_resp.text[:250]}"
                upload_url = (up_resp.json() or {}).get("url")
                if not upload_url:
                    return False, "MAX API не вернул URL для загрузки изображения."

                img_resp = session.post(
                    upload_url,
                    files={"data": (safe_name, photo_bytes, ctype)},
                    timeout=timeout,
                )
                if not (200 <= img_resp.status_code < 300):
                    return False, f"image upload HTTP {img_resp.status_code}: {img_resp.text[:250]}"
                image_payload = img_resp.json() if img_resp.content else {}

                attachments: List[Dict[str, Any]] = [
                    {"type": "image", "payload": image_payload}
                ]
                if buttons:
                    attachments.append(cls.build_inline_keyboard(buttons))

                body: Dict[str, Any] = {
                    "text": caption or "",
                    "attachments": attachments,
                }
                if fmt:
                    body["format"] = fmt

                for attempt in (1, 2):
                    msg_resp = session.post(
                        f"{base}/messages",
                        params=params,
                        json=body,
                        headers=cls._auth_headers(token),
                        timeout=timeout,
                    )
                    if 200 <= msg_resp.status_code < 300:
                        return True, None
                    if msg_resp.status_code == 400 and "attachment.not.ready" in (msg_resp.text or "") and attempt == 1:
                        time.sleep(1.5)
                        continue
                    return False, f"HTTP {msg_resp.status_code}: {msg_resp.text[:250]}"
        except Exception as exc:
            logger.warning("[UniversalMax] Ошибка отправки изображения: %s", exc)
            return False, str(exc)

    @classmethod
    def is_max_notifications_enabled(
        cls,
        user: Any,
        category: str = "memos",
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """Проверяет, активен ли сотрудник и включена ли категория уведомлений в MAX."""
        if not user or not getattr(user, "is_active", False):
            return False, None, None
        if not cls.get_token():
            return False, None, None
        raw_max_id = getattr(user, "max_id", "")
        if not isinstance(raw_max_id, str):
            return False, None, None
        max_id = raw_max_id.strip()
        if not max_id:
            return False, None, None

        field_map = {
            "memos": "notify_memos",
            "tasks": "notify_tasks",
            "birthdays": "notify_birthdays",
            "emails": "notify_emails",
            "flights": "notify_flights",
        }
        field_name = field_map.get(category, "notify_memos")
        chat_id = None
        try:
            from max_app.models import MaxChat
            chat_obj = MaxChat.objects.filter(max_user_id=max_id).first()
            if chat_obj:
                if not chat_obj.is_active:
                    return False, None, None
                if not bool(getattr(chat_obj, field_name, True)):
                    return False, None, None
                chat_id = (chat_obj.chat_id or "").strip() or None
        except Exception as exc:
            logger.warning("[UniversalMax] Ошибка проверки подписки MAX для %s: %s", max_id, exc)
        return True, max_id, chat_id

    @classmethod
    def send_to_user_sync(
        cls,
        user: Any,
        text: str,
        category: str = "memos",
        buttons: Optional[List[List[Dict[str, Any]]]] = None,
        fmt: str = "html",
    ) -> Tuple[bool, Optional[str]]:
        """Отправляет уведомление сотруднику с проверкой активности и тумблеров MAX."""
        if not cls.get_token():
            return False, "MAX_BOT_TOKEN не задан."
        enabled, max_user_id, chat_id = cls.is_max_notifications_enabled(user, category=category)
        if not enabled:
            return False, "Уведомления MAX отключены или не привязаны."
        return cls.send_message_sync(
            user_id=max_user_id,
            chat_id=chat_id,
            text=text,
            buttons=buttons,
            fmt=fmt,
        )

    @classmethod
    def get_channel_invite_url_sync(cls) -> str:
        """Возвращает ссылку на корпоративный канал MAX (из .env или GET /chats/{id})."""
        direct_url = (getattr(settings, "MAX_CHANNEL_INVITE_URL", "") or "").strip()
        if direct_url:
            return direct_url

        token = cls.get_token()
        chat_id = (getattr(settings, "MAX_CHAT_ID", "") or "").strip()
        if not token or not chat_id:
            return ""

        from django.core.cache import cache
        cache_key = "max_channel_invite_url"
        cached = cache.get(cache_key)
        if cached is not None:
            return str(cached)

        link = ""
        try:
            with cls._new_session() as session:
                resp = session.get(
                    f"{cls.get_base_url()}/chats/{chat_id}",
                    headers={"Authorization": token},
                    timeout=10,
                )
            if 200 <= resp.status_code < 300:
                data = resp.json() if resp.content else {}
                raw_link = str(data.get("link") or "").strip()
                if raw_link.startswith("http"):
                    link = raw_link
        except Exception as exc:
            logger.debug("[UniversalMax] Не удалось получить ссылку на канал %s: %s", chat_id, exc)

        cache.set(cache_key, link, timeout=600)
        return link

    @classmethod
    def remove_member_from_channel_sync(
        cls,
        max_user_id: Union[str, int],
        block: bool = True,
        chat_id: Optional[Union[str, int]] = None,
        timeout: int = 10,
    ) -> Tuple[bool, Optional[str]]:
        """Удаляет (и опционально блокирует) участника из канала/чата MAX."""
        token = cls.get_token()
        if not token:
            return False, "MAX_BOT_TOKEN не задан."
        target_chat = str(chat_id or getattr(settings, "MAX_CHAT_ID", "") or "").strip()
        if not target_chat:
            return False, "MAX_CHAT_ID не задан."
        uid = str(max_user_id or "").strip()
        if not uid:
            return False, "Не указан max_user_id."

        params = {
            "user_id": uid,
            "block": "true" if block else "false",
        }
        url = f"{cls.get_base_url()}/chats/{target_chat}/members"
        try:
            with cls._new_session() as session:
                resp = session.delete(
                    url,
                    params=params,
                    headers={"Authorization": token},
                    timeout=timeout,
                )
            if 200 <= resp.status_code < 300:
                return True, None
            err = f"HTTP {resp.status_code}: {resp.text[:300]}"
            logger.warning("[UniversalMax] Не удалось удалить %s из канала %s: %s", uid, target_chat, err)
            return False, err
        except Exception as exc:
            logger.warning("[UniversalMax] Сетевая ошибка удаления %s из канала %s: %s", uid, target_chat, exc)
            return False, str(exc)

    @classmethod
    def send_message_async(
        cls,
        user_id: Optional[Union[str, int]] = None,
        chat_id: Optional[Union[str, int]] = None,
        text: str = "",
        buttons: Optional[List[List[Dict[str, Any]]]] = None,
        fmt: str = "html",
    ) -> None:
        """Ставит отправку сообщения в очередь Celery."""
        from max_app.tasks import send_universal_max_task
        send_universal_max_task.delay(
            user_id=user_id,
            chat_id=chat_id,
            text=text,
            buttons=buttons,
            fmt=fmt,
        )
