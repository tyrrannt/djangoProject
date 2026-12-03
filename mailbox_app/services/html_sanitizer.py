# -*- coding: utf-8 -*-
"""Санитизация и безопасная обёртка HTML-содержимого входящих писем."""

import re
from typing import Tuple

from bs4 import BeautifulSoup, Comment

# Теги, которые безусловно удаляются из HTML-тела письма
_FORBIDDEN_TAGS: Tuple[str, ...] = (
    "base",
    "script",
    "object",
    "embed",
    "applet",
    "iframe",
    "frame",
    "frameset",
    "link",
)

# Опасные схемы в URL-атрибутах
_DANGEROUS_URL_RE = re.compile(r"^\s*(?:javascript|vbscript|data\s*:\s*text/html)\s*:", re.IGNORECASE)
_META_REFRESH_RE = re.compile(r"refresh", re.IGNORECASE)
_URL_ATTRS = ("href", "src", "action", "formaction", "xlink:href")


def sanitize_email_html(raw_html: str) -> str:
    """Очищает HTML-тело письма от тегов ``<base>``, скриптов и опасных атрибутов.

    Сохраняет визуальное оформление (в том числе ``<style>`` из ``<head>``),
    удаляя обёртки ``<html>``, ``<head>``, ``<body>`` и тег ``<base>``, который
    при вставке в DOM ломает относительные ссылки портала (включая вложения).

    Args:
        raw_html: Исходный HTML письма.

    Returns:
        Очищенный HTML-фрагмент, безопасный для отображения и печати.
    """
    if not raw_html:
        return ""

    soup = BeautifulSoup(raw_html, "lxml")

    # Удаляем HTML-комментарии (в т.ч. условные MSO/IE-комментарии)
    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()

    # Удаляем опасные теги и <base>
    for tag in soup.find_all(_FORBIDDEN_TAGS):
        tag.decompose()

    # Удаляем <meta http-equiv="refresh"> и прочие meta-теги
    for meta in soup.find_all("meta"):
        http_equiv = str(meta.get("http-equiv") or "")
        if _META_REFRESH_RE.search(http_equiv) or not meta.get("charset"):
            meta.decompose()

    # Очищаем обработчики событий on* и опасные схемы в URL-атрибутах
    for tag in soup.find_all(True):
        attrs_to_remove = []
        for attr_name, attr_val in list(tag.attrs.items()):
            lower_name = attr_name.lower()
            if lower_name.startswith("on"):
                attrs_to_remove.append(attr_name)
                continue
            if lower_name in _URL_ATTRS:
                val_str = " ".join(attr_val) if isinstance(attr_val, list) else str(attr_val)
                if _DANGEROUS_URL_RE.match(val_str):
                    attrs_to_remove.append(attr_name)
        for attr_name in attrs_to_remove:
            del tag.attrs[attr_name]

    # Собираем <style> из <head> (если письмо содержало полноценный HTML-документ)
    head_styles = []
    if soup.head:
        for style_tag in soup.head.find_all("style"):
            head_styles.append(str(style_tag))

    if soup.body:
        body_inner = "".join(str(child) for child in soup.body.contents)
        return "".join(head_styles) + body_inner

    # Если <body> не было, разворачиваем возможный <html>/<head>
    for wrapper_tag in ("html", "head"):
        for node in soup.find_all(wrapper_tag):
            node.unwrap()

    return "".join(head_styles) + str(soup)


def wrap_email_html_for_iframe(raw_html: str) -> str:
    """Очищает HTML письма и оборачивает его в изолированный документ для ``iframe[srcdoc]``.

    Устанавливает ``<base target="_blank">`` (без ``href``), чтобы все ссылки внутри
    письма открывались в новой вкладке, и задаёт базовую типографику и адаптивность
    изображений без влияния на стили родительского портала.

    Args:
        raw_html: Исходный или уже очищенный HTML письма.

    Returns:
        Полный HTML-документ для атрибута ``srcdoc`` изолированного ``iframe``.
    """
    cleaned = sanitize_email_html(raw_html)
    return (
        "<!DOCTYPE html>"
        "<html lang=\"ru\">"
        "<head>"
        "<meta charset=\"utf-8\">"
        "<base target=\"_blank\">"
        "<style>"
        "html, body {"
        "  margin: 0;"
        "  padding: 0;"
        "  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;"
        "  font-size: 14px;"
        "  line-height: 1.5;"
        "  color: #212529;"
        "  background: transparent;"
        "  word-wrap: break-word;"
        "  overflow-wrap: break-word;"
        "  overflow-x: auto;"
        "}"
        "img { max-width: 100%; height: auto; }"
        "pre { white-space: pre-wrap; word-break: break-word; }"
        "blockquote { border-left: 3px solid #cbd5e1; margin: 0.5rem 0; padding-left: 0.75rem; color: #475569; }"
        "</style>"
        "</head>"
        f"<body>{cleaned}</body>"
        "</html>"
    )
