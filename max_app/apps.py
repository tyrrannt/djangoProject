# -*- coding: utf-8 -*-
from django.apps import AppConfig


class MaxAppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "max_app"
    verbose_name = "MAX Бот"

    def ready(self):
        import max_app.signals  # noqa: F401
