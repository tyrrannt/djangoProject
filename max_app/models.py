# -*- coding: utf-8 -*-
from django.db import models


class MaxChat(models.Model):
    """Подписка сотрудника на уведомления и работу корпоративного MAX-бота."""

    class Meta:
        verbose_name = "Идентификатор чата MAX"
        verbose_name_plural = "Идентификаторы чатов MAX"

    ref_key = models.CharField(
        verbose_name="Уникальный номер", max_length=37, default="", blank=True
    )
    max_user_id = models.CharField(
        verbose_name="MAX User ID", max_length=32, db_index=True
    )
    chat_id = models.CharField(
        verbose_name="MAX Chat ID", max_length=32, default="", blank=True
    )
    is_active = models.BooleanField(
        verbose_name="Активна ли подписка", default=True
    )

    # Матрица персональных уведомлений
    notify_memos = models.BooleanField(
        verbose_name="Уведомления о служебных записках", default=True
    )
    notify_tasks = models.BooleanField(
        verbose_name="Уведомления о задачах", default=True
    )
    notify_birthdays = models.BooleanField(
        verbose_name="Уведомления о днях рождения", default=True
    )
    notify_emails = models.BooleanField(
        verbose_name="Уведомления о корпоративной почте", default=True
    )
    notify_flights = models.BooleanField(
        verbose_name="Уведомления о рейсах и экипажах", default=True
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        status = "активен" if self.is_active else "отключен"
        return f"MAX {self.max_user_id} ({status})"
