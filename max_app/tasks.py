# -*- coding: utf-8 -*-
"""Асинхронные задачи Celery для отправки уведомлений в MAX."""

import logging
from typing import Any, Dict, List, Optional, Union

import requests
from celery import shared_task

from max_app.services.max_service import UniversalMaxService

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=5,
    name="max_app.tasks.send_universal_max_task",
)
def send_universal_max_task(
    self,
    user_id: Optional[Union[str, int]] = None,
    chat_id: Optional[Union[str, int]] = None,
    text: str = "",
    buttons: Optional[List[List[Dict[str, Any]]]] = None,
    fmt: str = "html",
) -> bool:
    """Асинхронная отправка сообщения в MAX с автоматическим retry."""
    logger.info(
        "[Celery:MAX] Попытка %d/%d отправки сообщения (user_id=%s, chat_id=%s)",
        self.request.retries + 1,
        self.max_retries + 1,
        user_id,
        chat_id,
    )
    success, error_msg = UniversalMaxService.send_message_sync(
        user_id=user_id,
        chat_id=chat_id,
        text=text,
        buttons=buttons,
        fmt=fmt,
    )
    if not success:
        logger.warning("[Celery:MAX] Ошибка отправки: %s. Повтор...", error_msg)
        countdown = (2 ** self.request.retries) * 5
        raise self.retry(
            exc=requests.exceptions.RequestException(error_msg or "MAX send error"),
            countdown=countdown,
        )
    return True
