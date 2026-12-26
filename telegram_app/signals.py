# -*- coding: utf-8 -*-
"""Сигналы приложения telegram_app для автоматического отключения доступа уволенных сотрудников."""

import logging

from django.db.models import Q
from django.db.models.signals import post_save
from django.dispatch import receiver

from customers_app.models import DataBaseUser
from telegram_app.models import ChatID

logger = logging.getLogger(__name__)


@receiver(post_save, sender=DataBaseUser)
def deactivate_telegram_on_user_deactivation(sender, instance: DataBaseUser, **kwargs) -> None:
    """Отключает подписки ChatID и очищает telegram_id при деактивации (увольнении) сотрудника."""
    if instance.is_active:
        return

    chat_id_val = (instance.telegram_id or "").strip()
    ref_keys = [k.strip() for k in (instance.ref_key, instance.person_ref_key) if k and k.strip()]

    q_filter = Q()
    if chat_id_val:
        q_filter |= Q(chat_id=chat_id_val)
    if ref_keys:
        q_filter |= Q(ref_key__in=ref_keys)

    if q_filter:
        updated_chats = ChatID.objects.filter(q_filter, is_active=True).update(is_active=False)
        if updated_chats:
            logger.info(
                "[TelegramSignals] Деактивировано %s подписок ChatID для сотрудника pk=%s",
                updated_chats,
                instance.pk,
            )

    if chat_id_val:
        # Используем update() вместо save(), чтобы исключить рекурсию сигнала
        DataBaseUser.objects.filter(pk=instance.pk).update(telegram_id="")
        instance.telegram_id = ""
        logger.info(
            "[TelegramSignals] Очищен telegram_id у деактивированного сотрудника pk=%s",
            instance.pk,
        )
