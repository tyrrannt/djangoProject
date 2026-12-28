# -*- coding: utf-8 -*-
from django.contrib import admin

from max_app.models import MaxChat


@admin.register(MaxChat)
class MaxChatAdmin(admin.ModelAdmin):
    list_display = (
        "max_user_id",
        "chat_id",
        "ref_key",
        "is_active",
        "notify_memos",
        "notify_tasks",
        "notify_birthdays",
        "updated_at",
    )
    list_filter = (
        "is_active",
        "notify_memos",
        "notify_tasks",
        "notify_birthdays",
        "notify_emails",
        "notify_flights",
    )
    search_fields = ("max_user_id", "chat_id", "ref_key")
    readonly_fields = ("created_at", "updated_at")
