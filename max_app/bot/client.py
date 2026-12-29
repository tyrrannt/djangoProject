# -*- coding: utf-8 -*-
"""Асинхронный клиент MAX Bot API (прямое подключение без прокси и WireGuard)."""

import logging
from typing import Any, Dict, List, Optional, Union

import aiohttp
from django.conf import settings

from max_app.services.max_service import UniversalMaxService

logger = logging.getLogger(__name__)

MAX_MESSAGE_LEN = 3900


def _split_text(text: str, max_len: int = MAX_MESSAGE_LEN) -> List[str]:
    clean = str(text or "")
    if len(clean) <= max_len:
        return [clean]
    parts: List[str] = []
    remaining = clean
    while remaining:
        if len(remaining) <= max_len:
            parts.append(remaining)
            break
        split_at = remaining.rfind("\n", 0, max_len)
        if split_at <= 0:
            split_at = max_len
        parts.append(remaining[:split_at])
        remaining = remaining[split_at:].lstrip("\n")
    return parts


class MaxBotClient:
    """Асинхронная обёртка над REST API мессенджера MAX."""

    def __init__(self, token: Optional[str] = None, base_url: Optional[str] = None) -> None:
        self.token = (token or getattr(settings, "MAX_BOT_TOKEN", "") or "").strip()
        base = base_url or getattr(settings, "MAX_API_BASE_URL", "https://platform-api.max.ru")
        self.base_url = str(base).strip().rstrip("/")
        self._session: Optional[aiohttp.ClientSession] = None

    async def get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            # СТРОГО прямое подключение без системных прокси/WireGuard
            self._session = aiohttp.ClientSession(
                trust_env=False,
                headers={"Authorization": self.token},
                timeout=aiohttp.ClientTimeout(total=45, sock_connect=10, sock_read=40),
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        timeout: Optional[int] = None,
    ) -> Any:
        session = await self.get_session()
        url = f"{self.base_url}{path}"
        req_timeout = aiohttp.ClientTimeout(total=timeout) if timeout else None
        async with session.request(method, url, params=params, json=json_body, timeout=req_timeout) as resp:
            if resp.status >= 400:
                body_text = await resp.text()
                raise RuntimeError(f"MAX API {method} {path} -> HTTP {resp.status}: {body_text[:400]}")
            if resp.content_type == "application/json":
                return await resp.json()
            return await resp.text()

    async def get_me(self) -> Dict[str, Any]:
        data = await self._request("GET", "/me", timeout=15)
        return data if isinstance(data, dict) else {}

    async def set_my_commands(self, commands: List[Dict[str, str]]) -> Any:
        """Регистрирует список команд бота (подсказки при вводе '/' в MAX)."""
        body = {"commands": commands}
        try:
            return await self._request("PATCH", "/me/commands", json_body=body, timeout=15)
        except Exception as exc:
            err_s = str(exc)
            if "HTTP 404" in err_s or "HTTP 405" in err_s:
                return await self._request("PATCH", "/me", json_body=body, timeout=15)
            raise

    async def clear_subscriptions(self) -> None:
        """Удаляет активные webhook-подписки перед запуском Long Polling."""
        try:
            subs = await self._request("GET", "/subscriptions", timeout=10)
            items = subs.get("subscriptions", []) if isinstance(subs, dict) else []
            for item in items:
                sub_url = item.get("url") if isinstance(item, dict) else None
                if sub_url:
                    await self._request("DELETE", "/subscriptions", params={"url": sub_url}, timeout=10)
                    logger.info("[MaxBot] Удалена старая webhook-подписка: %s", sub_url)
        except Exception as exc:
            logger.debug("[MaxBot] Не удалось очистить подписки webhook: %s", exc)

    async def get_updates(
        self,
        marker: Optional[int] = None,
        timeout: int = 30,
        limit: int = 100,
    ) -> Dict[str, Any]:
        params: Dict[str, Any] = {"timeout": timeout, "limit": limit}
        if marker is not None:
            params["marker"] = marker
        data = await self._request("GET", "/updates", params=params, timeout=timeout + 15)
        return data if isinstance(data, dict) else {}

    async def send_message(
        self,
        chat_id: Optional[Union[str, int]] = None,
        user_id: Optional[Union[str, int]] = None,
        text: str = "",
        buttons: Optional[List[List[Dict[str, Any]]]] = None,
        fmt: str = "html",
    ) -> Any:
        params: Dict[str, Any] = {}
        if chat_id is not None and str(chat_id).strip():
            params["chat_id"] = str(chat_id).strip()
        elif user_id is not None and str(user_id).strip():
            params["user_id"] = str(user_id).strip()
        else:
            raise ValueError("Не указан chat_id или user_id.")

        chunks = _split_text(text)
        last_res = None
        for idx, chunk in enumerate(chunks):
            body: Dict[str, Any] = {"text": chunk}
            if fmt:
                body["format"] = fmt
            if buttons and idx == len(chunks) - 1:
                body["attachments"] = [UniversalMaxService.build_inline_keyboard(buttons)]
            try:
                last_res = await self._request("POST", "/messages", params=params, json_body=body, timeout=20)
            except Exception as exc:
                if (
                    "chat_id" in params
                    and user_id is not None
                    and str(user_id).strip()
                ):
                    logger.warning("[MaxBot] Ошибка отправки по chat_id=%s (%s), пробую user_id=%s", params["chat_id"], exc, user_id)
                    fallback_params = {"user_id": str(user_id).strip()}
                    last_res = await self._request("POST", "/messages", params=fallback_params, json_body=body, timeout=20)
                else:
                    raise
        return last_res

    async def edit_message(
        self,
        message_id: str,
        text: str,
        buttons: Optional[List[List[Dict[str, Any]]]] = None,
        fmt: str = "html",
    ) -> Any:
        body: Dict[str, Any] = {"text": str(text or "")[:MAX_MESSAGE_LEN]}
        if fmt:
            body["format"] = fmt
        if buttons is not None:
            body["attachments"] = [UniversalMaxService.build_inline_keyboard(buttons)] if buttons else []
        return await self._request(
            "PUT",
            "/messages",
            params={"message_id": str(message_id)},
            json_body=body,
            timeout=20,
        )

    async def delete_message(self, message_id: str) -> Any:
        return await self._request(
            "DELETE",
            "/messages",
            params={"message_id": str(message_id)},
            timeout=15,
        )

    async def answer_callback(
        self,
        callback_id: str,
        text: Optional[str] = None,
        buttons: Optional[List[List[Dict[str, Any]]]] = None,
        notification: Optional[str] = None,
        fmt: str = "html",
    ) -> Any:
        body: Dict[str, Any] = {}
        if notification:
            body["notification"] = str(notification)[:200]
        if text is not None:
            msg_obj: Dict[str, Any] = {"text": str(text)[:MAX_MESSAGE_LEN]}
            if fmt:
                msg_obj["format"] = fmt
            if buttons is not None:
                msg_obj["attachments"] = [UniversalMaxService.build_inline_keyboard(buttons)] if buttons else []
            body["message"] = msg_obj
        if not body:
            body["notification"] = ""
        return await self._request(
            "POST",
            "/answers",
            params={"callback_id": str(callback_id)},
            json_body=body,
            timeout=15,
        )

    async def download_file(self, url: str) -> bytes:
        session = await self.get_session()
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=45)) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Ошибка загрузки файла из MAX: HTTP {resp.status}")
            return await resp.read()
