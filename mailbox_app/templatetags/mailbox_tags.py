# -*- coding: utf-8 -*-
"""Шаблонные фильтры почтового клиента."""

from django import template

from mailbox_app.services.html_sanitizer import sanitize_email_html, wrap_email_html_for_iframe

register = template.Library()


@register.filter(name="sanitize_email_html")
def sanitize_email_html_filter(value: str) -> str:
    """Очищает HTML письма от тегов ``<base>``, скриптов и опасных атрибутов."""
    return sanitize_email_html(value or "")


@register.filter(name="email_iframe_srcdoc")
def email_iframe_srcdoc_filter(value: str) -> str:
    """Готовит изолированный HTML-документ письма для вывода в ``iframe[srcdoc]``."""
    return wrap_email_html_for_iframe(value or "")


@register.filter(name="split_slash")
def split_slash_filter(value: str) -> list[str]:
    """Разбивает строку описания по ``/`` на непустые очищенные сегменты для переноса."""
    if not value:
        return []
    return [part.strip() for part in str(value).split("/") if part.strip()]
