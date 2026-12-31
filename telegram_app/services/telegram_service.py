# -*- coding: utf-8 -*-
"""Универсальный сервис взаимодействия с Telegram Bot API.

Предоставляет централизованный API для отправки сообщений, документов и интерактивных
кнопок (Inline Keyboards) с поддержкой локального туннеля wireproxy (TELEGRAM_PROXY),
а также асинхронной постановки задач в очередь Celery.
"""

import json
import logging
import mimetypes
import os
from typing import Any, Dict, List, Optional, Tuple, Union

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


class UniversalTelegramService:
    """Централизованный сервис отправки сообщений и документов в Telegram."""

    @classmethod
    def get_token(cls) -> str:
        """Возвращает актуальный токен бота из настроек Django.

        Returns:
            str: Токен Telegram-бота.
        """
        token = getattr(settings, "TELEGRAM_TOKEN", None) or getattr(settings, "API_TOKEN", None)
        return str(token).strip() if token else ""

    @classmethod
    def is_proxy_alive(cls, proxy_url: str) -> bool:
        """Проверяет доступность прокси-сервера (открыт ли сокет).

        Args:
            proxy_url: URL прокси-сервера.

        Returns:
            bool: True, если сокет успешно ответил, иначе False.
        """
        try:
            import socket
            from urllib.parse import urlparse
            parsed = urlparse(proxy_url)
            host = parsed.hostname or "127.0.0.1"
            port = parsed.port or (80 if parsed.scheme == "http" else 1080)
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1.0)
            res = sock.connect_ex((host, port))
            sock.close()
            return res == 0
        except Exception:
            return False

    @classmethod
    def get_proxies(cls) -> Optional[Dict[str, str]]:
        """Возвращает конфигурацию прокси для requests при наличии TELEGRAM_PROXY.

        Returns:
            Optional[Dict[str, str]]: Словарь настроек прокси для HTTP/HTTPS или None.
        """
        proxy_url = getattr(settings, "TELEGRAM_PROXY", None)
        if proxy_url and str(proxy_url).strip():
            proxy_clean = str(proxy_url).strip()
            if cls.is_proxy_alive(proxy_clean):
                return {"http": proxy_clean, "https": proxy_clean}
            logger.warning(
                "[UniversalTelegram] Настроенный TELEGRAM_PROXY=%s недоступен. Переключение на прямое подключение!",
                proxy_clean,
            )
        return None

    @classmethod
    def send_message_sync(
        cls,
        chat_id: Union[str, int],
        text: str,
        parse_mode: str = "HTML",
        reply_markup: Optional[Dict[str, Any]] = None,
        disable_web_page_preview: bool = False,
        timeout: int = 10,
    ) -> Tuple[bool, Optional[str]]:
        """Выполняет синхронную отправку текстового сообщения через Telegram Bot API.

        Args:
            chat_id: Идентификатор чата получателя (Telegram chat_id).
            text: Текст сообщения с разметкой HTML или Markdown.
            parse_mode: Режим парсинга разметки ('HTML', 'MarkdownV2', 'Markdown'). Defaults to 'HTML'.
            reply_markup: Опциональная разметка клавиатуры (inline_keyboard / reply_keyboard). Defaults to None.
            disable_web_page_preview: Отключить предпросмотр веб-ссылок. Defaults to False.
            timeout: Таймаут HTTP-запроса в секундах. Defaults to 10.

        Returns:
            Tuple[bool, Optional[str]]: Кортеж (успех_отправки, описание_ошибки_или_None).
        """
        token = cls.get_token()
        if not token:
            error_msg = "Telegram Bot Token не задан в настройках Django (TELEGRAM_TOKEN)."
            logger.error("[UniversalTelegram] %s", error_msg)
            return False, error_msg

        if not chat_id:
            error_msg = "Не указан chat_id получателя сообщения."
            logger.warning("[UniversalTelegram] %s", error_msg)
            return False, error_msg

        url = f"https://api.telegram.org/bot{token}/sendMessage"
        payload: Dict[str, Any] = {
            "chat_id": str(chat_id).strip(),
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }

        if reply_markup:
            payload["reply_markup"] = reply_markup

        proxies = cls.get_proxies()

        try:
            response = requests.post(url, json=payload, proxies=proxies, timeout=timeout)
            if response.status_code == 200:
                logger.info(
                    "[UniversalTelegram] Сообщение успешно отправлено в чат %s",
                    chat_id,
                )
                return True, None
            else:
                error_msg = f"HTTP {response.status_code}: {response.text}"
                logger.error(
                    "[UniversalTelegram] Ошибка отправки в чат %s: %s",
                    chat_id,
                    error_msg,
                )
                return False, error_msg
        except requests.exceptions.RequestException as exc:
            error_msg = f"Исключение сети при отправке в чат {chat_id}: {exc}"
            logger.error("[UniversalTelegram] %s", error_msg)
            return False, str(exc)

    @classmethod
    def send_document_sync(
        cls,
        chat_id: Union[str, int],
        document_path: str,
        caption: Optional[str] = None,
        parse_mode: str = "HTML",
        reply_markup: Optional[Dict[str, Any]] = None,
        timeout: int = 30,
    ) -> Tuple[bool, Optional[str]]:
        """Синхронно отправляет файл документа (PDF, XLSX, DOCX) в Telegram-чат.

        Args:
            chat_id: Идентификатор чата получателя.
            document_path: Абсолютный путь к файлу документа на диске.
            caption: Опциональная подпись к документу. Defaults to None.
            parse_mode: Режим разметки подписи ('HTML'). Defaults to 'HTML'.
            reply_markup: Опциональная inline-клавиатура. Defaults to None.
            timeout: Таймаут передачи файла в секундах. Defaults to 30.

        Returns:
            Tuple[bool, Optional[str]]: Кортеж (успех_отправки, описание_ошибки_или_None).
        """
        token = cls.get_token()
        if not token:
            error_msg = "Telegram Bot Token не задан в настройках Django."
            logger.error("[UniversalTelegram] %s", error_msg)
            return False, error_msg

        if not os.path.exists(document_path):
            error_msg = f"Файл документа не найден по пути: {document_path}"
            logger.error("[UniversalTelegram] %s", error_msg)
            return False, error_msg

        url = f"https://api.telegram.org/bot{token}/sendDocument"
        data: Dict[str, Any] = {
            "chat_id": str(chat_id).strip(),
            "parse_mode": parse_mode,
        }
        if caption:
            data["caption"] = caption

        if reply_markup:
            data["reply_markup"] = json.dumps(reply_markup)

        proxies = cls.get_proxies()

        try:
            with open(document_path, "rb") as doc_file:
                files = {"document": doc_file}
                response = requests.post(url, data=data, files=files, proxies=proxies, timeout=timeout)

            if response.status_code == 200:
                logger.info(
                    "[UniversalTelegram] Документ %s успешно отправлен в чат %s",
                    document_path,
                    chat_id,
                )
                return True, None
            else:
                error_msg = f"HTTP {response.status_code}: {response.text}"
                logger.error(
                    "[UniversalTelegram] Ошибка отправки документа в чат %s: %s",
                    chat_id,
                    error_msg,
                )
                return False, error_msg
        except requests.exceptions.RequestException as exc:
            error_msg = f"Сетевая ошибка при отправке документа в чат {chat_id}: {exc}"
            logger.error("[UniversalTelegram] %s", error_msg)
            return False, str(exc)

    @classmethod
    def send_photo_sync(
        cls,
        chat_id: Union[str, int],
        photo_bytes: bytes,
        filename: str = "card.png",
        caption: str = "",
        parse_mode: str = "HTML",
        reply_markup: Optional[Dict[str, Any]] = None,
        timeout: int = 30,
    ) -> Tuple[bool, Optional[str]]:
        """Синхронно отправляет изображение (открытку) в Telegram-чат.

        Если подпись длиннее лимита Telegram (1024 символа), отправляет сначала
        картинку без длинного текста, а следом — полное форматированное сообщение.
        """
        token = cls.get_token()
        if not token:
            error_msg = "Telegram Bot Token не задан в настройках Django."
            logger.error("[UniversalTelegram] %s", error_msg)
            return False, error_msg

        if not photo_bytes:
            return False, "Пустой файл изображения."

        url = f"https://api.telegram.org/bot{token}/sendPhoto"
        safe_name = os.path.basename(filename or "card.png")
        ctype = mimetypes.guess_type(safe_name)[0] or "image/png"
        clean_caption = caption or ""
        split_caption = len(clean_caption) > 1024

        data: Dict[str, Any] = {
            "chat_id": str(chat_id).strip(),
        }
        if not split_caption and clean_caption:
            data["caption"] = clean_caption
            data["parse_mode"] = parse_mode
        if reply_markup and not split_caption:
            data["reply_markup"] = json.dumps(reply_markup)

        proxies = cls.get_proxies()
        try:
            response = requests.post(
                url,
                data=data,
                files={"photo": (safe_name, photo_bytes, ctype)},
                proxies=proxies,
                timeout=timeout,
            )
            if response.status_code != 200:
                error_msg = f"HTTP {response.status_code}: {response.text}"
                logger.error("[UniversalTelegram] Ошибка отправки фото в чат %s: %s", chat_id, error_msg)
                return False, error_msg

            if split_caption:
                ok_txt, err_txt = cls.send_message_sync(
                    chat_id=chat_id,
                    text=clean_caption,
                    parse_mode=parse_mode,
                    reply_markup=reply_markup,
                    timeout=timeout,
                )
                if not ok_txt:
                    return False, f"Фото отправлено, но текст не доставлен: {err_txt}"

            logger.info("[UniversalTelegram] Фото %s успешно отправлено в чат %s", safe_name, chat_id)
            return True, None
        except requests.exceptions.RequestException as exc:
            error_msg = f"Сетевая ошибка при отправке фото в чат {chat_id}: {exc}"
            logger.error("[UniversalTelegram] %s", error_msg)
            return False, str(exc)

    @classmethod
    def send_message_async(
        cls,
        chat_id: Union[str, int],
        text: str,
        parse_mode: str = "HTML",
        reply_markup: Optional[Dict[str, Any]] = None,
        disable_web_page_preview: bool = False,
    ) -> bool:
        """Ставит задачу отправки текстового сообщения в фоновую очередь Celery.

        Args:
            chat_id: Идентификатор чата получателя.
            text: Текст сообщения.
            parse_mode: Формат разметки. Defaults to 'HTML'.
            reply_markup: Клавиатура или inline-кнопки. Defaults to None.
            disable_web_page_preview: Отключение превью ссылок. Defaults to False.

        Returns:
            bool: True, если задача успешно поставлена в очередь брокера, иначе False.
        """
        if not chat_id:
            logger.warning("[UniversalTelegram:Async] chat_id пуст, отправка пропущена.")
            return False

        try:
            from telegram_app.tasks import send_universal_telegram_task

            send_universal_telegram_task.delay(
                chat_id=str(chat_id).strip(),
                text=text,
                parse_mode=parse_mode,
                reply_markup=reply_markup,
                disable_web_page_preview=disable_web_page_preview,
            )
            logger.info(
                "[UniversalTelegram:Async] Задача отправки в чат %s поставлена в очередь Celery.",
                chat_id,
            )
            return True
        except Exception as exc:
            logger.warning(
                "[UniversalTelegram:Async] Брокер Celery недоступен при постановке задачи Telegram: %s. "
                "Пропуск фоновой отправки без падения веб-запроса.",
                exc,
            )
            return False

    @classmethod
    def send_document_async(
        cls,
        chat_id: Union[str, int],
        document_path: str,
        caption: Optional[str] = None,
        parse_mode: str = "HTML",
        reply_markup: Optional[Dict[str, Any]] = None,
        auto_cleanup: bool = False,
    ) -> bool:
        """Ставит задачу отправки документа в фоновую очередь Celery с опцией автоудаления.

        Args:
            chat_id: Идентификатор чата получателя.
            document_path: Абсолютный путь к файлу документа.
            caption: Подпись к документу. Defaults to None.
            parse_mode: Формат разметки подписи. Defaults to 'HTML'.
            reply_markup: Inline-клавиатура. Defaults to None.
            auto_cleanup: Удалить ли файл с диска после отправки. Defaults to False.

        Returns:
            bool: True при успешной постановке в очередь Celery, иначе False.
        """
        if not chat_id or not document_path:
            logger.warning("[UniversalTelegram:Async] chat_id или document_path пусты, отправка пропущена.")
            return False

        try:
            from telegram_app.tasks import send_universal_telegram_document_task

            send_universal_telegram_document_task.delay(
                chat_id=str(chat_id).strip(),
                document_path=document_path,
                caption=caption,
                parse_mode=parse_mode,
                reply_markup=reply_markup,
                auto_cleanup=auto_cleanup,
            )
            logger.info(
                "[UniversalTelegram:Async] Задача отправки документа %s в чат %s поставлена в Celery.",
                document_path,
                chat_id,
            )
            return True
        except Exception as exc:
            logger.warning(
                "[UniversalTelegram:Async] Ошибка постановки задачи отправки документа в Celery: %s",
                exc,
            )
            return False

    @classmethod
    def ban_chat_member_sync(
        cls,
        chat_id: Union[str, int],
        user_id: Union[str, int],
        timeout: int = 10,
    ) -> Tuple[bool, Optional[str]]:
        """Удаляет и блокирует пользователя в канале/группе Telegram (banChatMember)."""
        token = cls.get_token()
        if not token:
            return False, "Telegram Bot Token не задан."
        target_chat = str(chat_id or "").strip()
        uid_str = str(user_id or "").strip()
        if not target_chat or not uid_str.lstrip("-").isdigit():
            return False, "Некорректный chat_id или user_id."
        url = f"https://api.telegram.org/bot{token}/banChatMember"
        payload = {"chat_id": target_chat, "user_id": int(uid_str)}
        try:
            resp = requests.post(url, json=payload, proxies=cls.get_proxies(), timeout=timeout)
            if 200 <= resp.status_code < 300:
                return True, None
            err = f"HTTP {resp.status_code}: {resp.text[:250]}"
            logger.warning("[UniversalTelegram] banChatMember %s из %s не удался: %s", uid_str, target_chat, err)
            return False, err
        except Exception as exc:
            logger.warning("[UniversalTelegram] Сетевая ошибка banChatMember %s из %s: %s", uid_str, target_chat, exc)
            return False, str(exc)

    @staticmethod
    def build_inline_keyboard(rows: List[List[Dict[str, str]]]) -> Dict[str, Any]:
        """Универсальный строитель разметки InlineKeyboardMarkup для Telegram API.

        Args:
            rows: Список строк кнопок, где каждая кнопка — словарь:
                {"text": "Название", "url": "https://..."} или
                {"text": "Название", "callback_data": "data:123"}.

        Returns:
            Dict[str, Any]: Структура {"inline_keyboard": [...]}.

        Example:
            >>> UniversalTelegramService.build_inline_keyboard([
            ...     [{"text": "✅ Согласовать", "callback_data": "bpmemo_approve:42"},
            ...      {"text": "❌ Отклонить", "callback_data": "bpmemo_reject:42"}],
            ...     [{"text": "📄 Открыть СЗ", "url": "https://corp.barkol.ru/hr/bpmemo/42/update/"}]
            ... ])
        """
        return {"inline_keyboard": rows}
