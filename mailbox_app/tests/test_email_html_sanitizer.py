# -*- coding: utf-8 -*-
"""Тесты санитизации HTML-писем и изоляции тега <base> при отображении вложений."""

from types import SimpleNamespace

from django.template.loader import render_to_string
from django.test import SimpleTestCase

from mailbox_app.services.html_sanitizer import sanitize_email_html, wrap_email_html_for_iframe


class EmailHtmlSanitizerTests(SimpleTestCase):
    """Проверяет удаление <base>, XSS-векторов и корректную изоляцию тела письма."""

    def test_strips_base_tag_from_mailru_forwarded_html(self) -> None:
        """Тег <base href="https://e.mail.ru/"> из письма Mail.ru полностью вырезается."""
        raw_html = (
            '<HTML><BODY>'
            '<div id="composeWebView_editable_content">'
            '<base target="_self" href="https://e.mail.ru/">'
            '<p>Отправлено из мобильной Почты Mail</p>'
            '</div>'
            '</BODY></HTML>'
        )
        cleaned = sanitize_email_html(raw_html)
        self.assertNotIn("<base", cleaned.lower())
        self.assertNotIn("e.mail.ru", cleaned)
        self.assertIn("Отправлено из мобильной Почты Mail", cleaned)
        self.assertNotIn("<html", cleaned.lower())
        self.assertNotIn("<body", cleaned.lower())

    def test_strips_scripts_events_and_javascript_urls_but_keeps_styles(self) -> None:
        """Опасные теги и атрибуты удаляются, а <style> и безопасный контент сохраняются."""
        raw_html = (
            '<html><head>'
            '<style>.sig { color: #333; }</style>'
            '<meta http-equiv="refresh" content="0;url=https://evil.example">'
            '</head><body>'
            '<script>alert(1)</script>'
            '<p class="sig" onclick="alert(2)">Текст письма</p>'
            '<a href="javascript:alert(3)">Плохая ссылка</a>'
            '<a href="https://barkol.ru/docs">Хорошая ссылка</a>'
            '</body></html>'
        )
        cleaned = sanitize_email_html(raw_html)
        self.assertIn("<style>.sig { color: #333; }</style>", cleaned)
        self.assertIn("Текст письма", cleaned)
        self.assertIn('href="https://barkol.ru/docs"', cleaned)
        self.assertNotIn("<script", cleaned.lower())
        self.assertNotIn("onclick", cleaned.lower())
        self.assertNotIn("javascript:", cleaned.lower())
        self.assertNotIn("http-equiv", cleaned.lower())

    def test_wrap_email_html_for_iframe_sets_blank_target_without_external_href(self) -> None:
        """Обёртка iframe содержит <base target="_blank"> без стороннего href."""
        raw_html = '<base target="_self" href="https://e.mail.ru/"><p>Привет</p>'
        srcdoc = wrap_email_html_for_iframe(raw_html)
        self.assertIn('<base target="_blank">', srcdoc)
        self.assertNotIn("e.mail.ru", srcdoc)
        self.assertIn("<p>Привет</p>", srcdoc)

    def test_email_detail_template_isolates_body_and_preserves_attachment_links(self) -> None:
        """В шаблоне письма тело выводится в sandbox-iframe, а ссылки вложений остаются локальными."""
        fake_email = SimpleNamespace(
            uid=40088,
            subject="Трудовая Русанов",
            from_name="Александр Русанов",
            from_email="airwolf_05@mail.ru",
            to_raw="ok@barkol.ru",
            cc_raw="",
            date=None,
            date_raw="",
            body_html='<HTML><BODY><base target="_self" href="https://e.mail.ru/"><p>Тест</p></BODY></HTML>',
            body_text="",
            attachments=[
                {
                    "part_index": 4,
                    "filename": "document_1.pdf",
                    "ext": ".pdf",
                    "ext_label": "PDF",
                    "file_icon": "bx bxs-file-pdf text-danger",
                    "preview_type": "pdf",
                    "risk_level": "low",
                    "risk_tooltip": "Безопасный формат",
                    "size_human": "67.5 КБ",
                }
            ],
        )
        html = render_to_string(
            "mailbox_app/partials/_email_detail_content.html",
            {
                "email": fake_email,
                "current_folder": "INBOX",
                "active_account": None,
                "mail_accounts": [],
                "is_in_contacts": False,
                "is_htmx": False,
            },
        )
        self.assertIn('id="emailBodyFrame"', html)
        self.assertIn('sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox"', html)
        self.assertNotIn("https://e.mail.ru/", html)
        self.assertIn("/attachment/4/", html)
        self.assertIn("/attachments/zip/", html)
