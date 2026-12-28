# -*- coding: utf-8 -*-
"""Сигналы приложения max_app для автоматического отключения доступа уволенных сотрудников."""

import logging

from django.db.models import Q
from django.db.models.signals import post_save
from django.dispatch import receiver

from customers_app.models import DataBaseUser
from max_app.models import MaxChat

logger = logging.getLogger(__name__)


@receiver(post_save, sender=DataBaseUser)
def deactivate_max_on_user_deactivation(sender, instance: DataBaseUser, **kwargs) -> None:
    """Отключает подписки MaxChat и очищает max_id при деактивации (увольнении) сотрудника."""
    if instance.is_active:
        return

    max_id_val = (getattr(instance, "max_id", "") or "").strip()
    ref_keys = [
        k.strip()
        for k in (getattr(instance, "ref_key", ""), getattr(instance, "person_ref_key", ""))
        if k and k.strip()
    ]

    q_filter = Q()
    if max_id_val:
        q_filter |= Q(max_user_id=max_id_val)
    if ref_keys:
        q_filter |= Q(ref_key__in=ref_keys)

    if q_filter:
        updated_chats = MaxChat.objects.filter(q_filter, is_active=True).update(is_active=False)
        if updated_chats:
            logger.info(
                "[MaxSignals] Деактивировано %s подписок MaxChat для сотрудника pk=%s",
                updated_chats,
                instance.pk,
            )

    if max_id_val:
        DataBaseUser.objects.filter(pk=instance.pk).update(max_id="")
        instance.max_id = ""
        logger.info(
            "[MaxSignals] Очищен max_id у деактивированного сотрудника pk=%s",
            instance.pk,
        )
