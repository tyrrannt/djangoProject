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
        try:
            from django.conf import settings
            from telegram_app.services.telegram_service import UniversalTelegramService

            tg_channel_id = (getattr(settings, "TELEGRAM_CHAT_ID", "") or "").strip()
            if tg_channel_id and chat_id_val.lstrip("-").isdigit():
                banned, err = UniversalTelegramService.ban_chat_member_sync(tg_channel_id, chat_id_val)
                if banned:
                    logger.info(
                        "[TelegramSignals] Уволенный сотрудник pk=%s (tg=%s) заблокирован в канале Telegram",
                        instance.pk,
                        chat_id_val,
                    )
                elif err:
                    logger.warning(
                        "[TelegramSignals] Не удалось заблокировать pk=%s (tg=%s) в канале Telegram: %s",
                        instance.pk,
                        chat_id_val,
                        err,
                    )
        except Exception as exc:
            logger.warning("[TelegramSignals] Ошибка при блокировке pk=%s в канале Telegram: %s", instance.pk, exc)

        # Используем update() вместо save(), чтобы исключить рекурсию сигнала
        DataBaseUser.objects.filter(pk=instance.pk).update(telegram_id="")
        instance.telegram_id = ""
        logger.info(
            "[TelegramSignals] Очищен telegram_id у деактивированного сотрудника pk=%s",
            instance.pk,
        )
