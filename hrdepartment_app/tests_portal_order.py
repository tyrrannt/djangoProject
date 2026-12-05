# -*- coding: utf-8 -*-
"""Тесты создания и редактирования приказов на портале (CKEditor5 -> DOCX)."""

import datetime
import io
import os

from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from docx import Document

from administration_app.models import TemplateDocument
from customers_app.models import AccessLevel, DataBaseUser
from hrdepartment_app.models import DocumentsOrder, OrderDescription


def _make_portal_template_docx() -> bytes:
    doc = Document()
    doc.add_paragraph("ПРИКАЗ № {{ номер_приказа }} от {{ дата_приказа }}")
    doc.add_paragraph("Тема: {{ наименование }}")
    doc.add_paragraph("{{p текст_приказа }}")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class PortalOrderCreationTests(TestCase):
    """Проверяет переключатель created_on_portal, вкладку CKEditor5 и генерацию .docx."""

    def setUp(self) -> None:
        self.access, _ = AccessLevel.objects.get_or_create(pk=4, defaults={"level": "4", "name": "Общий"})
        self.order_desc = OrderDescription.objects.create(name="О премировании")
        self.user = DataBaseUser.objects.create_user(
            username="portal_order_user",
            password="x",
            last_name="Тестов",
            first_name="Иван",
            user_access=self.access,
        )
        for codename in ("add_documentsorder", "change_documentsorder", "view_documentsorder"):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        self.client.force_login(self.user)

    def test_order_add_renders_tabs_and_generates_docx_when_enabled(self) -> None:
        """При включённом created_on_portal генерируется .docx из CKEditor5, а при выключенном — нет."""
        get_resp = self.client.get(reverse("hrdepartment_app:order_add"))
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, "id_created_on_portal")
        self.assertContains(get_resp, "tab-order-text")

        # 1. Выключенный переключатель — portal_order_service не вызывается
        with self.subTest("off"):
            from unittest.mock import patch
            with patch("hrdepartment_app.models.order_doc", return_value=None), patch(
                "hrdepartment_app.services.portal_order_service.generate_portal_order_docx"
            ) as mock_gen:
                resp_off = self.client.post(
                    reverse("hrdepartment_app:order_add"),
                    data={
                        "document_name": self.order_desc.pk,
                        "document_date": "2026-12-05",
                        "document_number": "101-п",
                        "access": self.access.pk,
                        "executor": self.user.pk,
                        "employee": [self.user.pk],
                        "document_order_type": "1",
                        "actuality": "true",
                        "description": "<p>Текст не должен вызывать portal_order_service</p>",
                    },
                )
                self.assertEqual(resp_off.status_code, 302)
                mock_gen.assert_not_called()
        order_off = DocumentsOrder.objects.get(document_number="101-п")
        self.assertFalse(order_off.created_on_portal)
        if order_off.doc_file:
            order_off.doc_file.close()
            order_off.doc_file.delete(save=False)

        # 2. Включённый переключатель + пользовательский шаблон portal_order
        tpl = TemplateDocument.objects.create(
            name="Шаблон приказа портала",
            unique_code="portal_order",
            template_type="word",
            start_date=datetime.datetime(2026, 1, 1, 0, 0),
            is_active=True,
            template_file=SimpleUploadedFile(
                "portal_order.docx",
                _make_portal_template_docx(),
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ),
        )

        from unittest.mock import patch
        with patch("msoffice2pdf.convert", return_value=None):
            resp_on = self.client.post(
                reverse("hrdepartment_app:order_add"),
                data={
                    "document_name": self.order_desc.pk,
                    "document_date": "2026-12-05",
                    "document_number": "102-п",
                    "access": self.access.pk,
                    "executor": self.user.pk,
                    "employee": [self.user.pk],
                    "document_order_type": "1",
                    "actuality": "true",
                    "created_on_portal": "true",
                    "description": "<p><strong>ПРИКАЗЫВАЮ:</strong></p><ul><li>Выполнить задачу</li></ul>",
                },
            )
        self.assertEqual(resp_on.status_code, 302)
        order_on = DocumentsOrder.objects.get(document_number="102-п")
        self.assertTrue(order_on.created_on_portal)
        self.assertTrue(bool(order_on.doc_file))

        doc = Document(order_on.doc_file.path)
        full_text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("102-п", full_text)
        self.assertIn("ПРИКАЗЫВАЮ:", full_text)
        self.assertIn("Выполнить задачу", full_text)

        # Очистка файлов
        order_on.doc_file.close()
        order_on.doc_file.delete(save=False)
        if tpl.template_file and os.path.exists(tpl.template_file.path):
            os.remove(tpl.template_file.path)
