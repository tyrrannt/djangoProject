# -*- coding: utf-8 -*-
"""Тесты веб-управления шаблонами документов и валидации Jinja2 в .docx."""

import io
import os

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from docx import Document

from administration_app.models import TemplateDocument
from customers_app.models import DataBaseUser


def _make_docx(text: str) -> bytes:
    doc = Document()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class TemplateDocumentUiTests(TestCase):
    """Проверяет список, создание, редактирование шаблонов из меню Настройки и проверку тегов."""

    def setUp(self) -> None:
        self.admin_user = DataBaseUser.objects.create_superuser(
            username="tpl_admin",
            password="x",
            last_name="Админов",
            first_name="Иван",
        )
        self.client.force_login(self.admin_user)

    def test_template_list_and_create_with_syntax_warning(self) -> None:
        """Список открывается, а при загрузке .docx с битым тегом выводится предупреждение."""
        list_resp = self.client.get(reverse("administration_app:template_list"))
        self.assertEqual(list_resp.status_code, 200)

        bad_docx = _make_docx("{% endfor %}")
        create_resp = self.client.post(
            reverse("administration_app:template_add"),
            data={
                "name": "Битый шаблон",
                "unique_code": "bad_tpl_test",
                "template_type": "word",
                "start_date": "2026-01-01T00:00",
                "is_active": "on",
                "template_file": SimpleUploadedFile(
                    "bad.docx",
                    bad_docx,
                    content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            },
            follow=True,
        )
        self.assertEqual(create_resp.status_code, 200)
        self.assertContains(create_resp, "синтаксическая ошибка Jinja2")

        tpl = TemplateDocument.objects.get(unique_code="bad_tpl_test")
        if tpl.template_file and os.path.exists(tpl.template_file.path):
            os.remove(tpl.template_file.path)
