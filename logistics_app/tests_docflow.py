# -*- coding: utf-8 -*-
"""Автотесты модернизированной подсистемы СЭД (logistics_app)."""

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from customers_app.models import DataBaseUser
from logistics_app.models import (
    DocFlowApprovalLog,
    DocFlowDocument,
    DocFlowDocumentType,
    DocFlowFile,
    DocFlowFileVersion,
    DocFlowRouteStep,
    DocFlowRouteStepTemplate,
    DocFlowRouteTemplate,
)
from logistics_app.services.docflow_routing_service import DocFlowRoutingService
from telegram_app.bot.handlers import docflow_router


class DocFlowModernizationTests(TestCase):
    def setUp(self):
        self.author = DataBaseUser.objects.create_user(
            username="df_author",
            password="pw",
            email="author@barkol.ru",
            first_name="Иван",
            last_name="Автор",
        )
        self.approver = DataBaseUser.objects.create_user(
            username="df_approver",
            password="pw",
            email="approver@barkol.ru",
            first_name="Петр",
            last_name="Согласующий",
        )
        self.delegate_user = DataBaseUser.objects.create_user(
            username="df_delegate",
            password="pw",
            email="delegate@barkol.ru",
            first_name="Анна",
            last_name="Заместитель",
        )
        self.stranger = DataBaseUser.objects.create_user(
            username="df_stranger",
            password="pw",
            email="stranger@barkol.ru",
            first_name="Сергей",
            last_name="Посторонний",
        )
        self.doc_type = DocFlowDocumentType.objects.create(
            name="Тестовый приказ",
            code="ТПР",
            category=DocFlowDocumentType.Category.INTERNAL,
            default_sla_hours=24,
        )
        self.doc = DocFlowDocument.objects.create(
            doc_type=self.doc_type,
            flow_type=DocFlowDocumentType.Category.INTERNAL,
            title="Приказ о проверке СЭД",
            initiator=self.author,
            responsible=self.author,
            status=DocFlowDocument.Status.DRAFT,
        )
        self.doc_file = DocFlowFile.objects.create(
            document=self.doc,
            title="order.pdf",
            is_main=True,
            current_version_number="1.0",
        )
        self.version = DocFlowFileVersion.objects.create(
            doc_file=self.doc_file,
            version_number="1.0",
            file=SimpleUploadedFile("order.pdf", b"%PDF-1.4 test", content_type="application/pdf"),
            uploaded_by=self.author,
            change_comment="v1",
        )

    def test_idor_protection_on_version_download_and_comment(self):
        dl_url = reverse("logistics_app:docflow_version_download", args=[self.version.id])
        comment_url = reverse("logistics_app:docflow_add_comment", args=[self.doc.pk])

        # Посторонний не может скачать файл или комментировать
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(dl_url).status_code, 403)
        self.assertEqual(self.client.post(comment_url, {"text": "test"}).status_code, 403)

        # Автор может скачать и открыть inline
        self.client.force_login(self.author)
        r_att = self.client.get(dl_url)
        self.assertEqual(r_att.status_code, 200)
        self.assertIn("attachment", r_att["Content-Disposition"])

        r_inline = self.client.get(dl_url + "?inline=1")
        self.assertEqual(r_inline.status_code, 200)
        self.assertIn("inline", r_inline["Content-Disposition"])
        self.assertEqual(r_inline["Content-Type"], "application/pdf")

    def test_pagination_preserves_filters(self):
        for i in range(25):
            DocFlowDocument.objects.create(
                doc_type=self.doc_type,
                flow_type=DocFlowDocumentType.Category.INTERNAL,
                title=f"Документ проверки #{i}",
                initiator=self.author,
                responsible=self.author,
                status=DocFlowDocument.Status.DRAFT,
            )
        self.client.force_login(self.author)
        resp = self.client.get(
            reverse("logistics_app:docflow_list"),
            {"tab": "my", "search": "Документ проверки", "flow_type": "INTERNAL"},
        )
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertIn("page=2", html)
        self.assertIn("flow_type=INTERNAL", html)
        self.assertIn("tab=my", html)

    @patch("logistics_app.services.docflow_notification_service.DocFlowNotificationService.send_html_notification_email", return_value=1)
    @patch("logistics_app.services.docflow_notification_service.DocFlowNotificationService._send_messenger_notifications", return_value=1)
    def test_acquaintance_step_flow_and_guards(self, mock_msg, mock_email):
        step = DocFlowRouteStep.objects.create(
            document=self.doc,
            step_order=1,
            step_name="Ознакомление",
            step_type=DocFlowRouteStepTemplate.StepType.ACQUAINTANCE,
            assigned_user=self.approver,
            sla_hours=24,
        )
        DocFlowRoutingService.start_approval_process(self.doc, self.author)
        step.refresh_from_db()
        self.assertTrue(step.is_acquaintance)

        # Возврат на доработку и отклонение запрещены на этапе ознакомления
        with self.assertRaises(ValueError):
            DocFlowRoutingService.process_rework_return(self.doc, step, self.approver, "замечание")
        with self.assertRaises(ValueError):
            DocFlowRoutingService.process_rejection(self.doc, step, self.approver, "отказ")

        # Подтверждение ознакомления через helper бота фиксирует ACQUAINTED + ПЭП
        ok, msg = docflow_router.execute_bot_docflow_approve(self.approver, str(self.doc.id), "MAX Bot")
        self.assertTrue(ok, msg)
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.status, DocFlowDocument.Status.APPROVED)
        self.assertTrue(
            DocFlowApprovalLog.objects.filter(
                document=self.doc,
                action=DocFlowApprovalLog.Action.ACQUAINTED,
            ).exists()
        )

    @patch("logistics_app.services.docflow_notification_service.DocFlowNotificationService.send_html_notification_email", return_value=1)
    @patch("logistics_app.services.docflow_notification_service.DocFlowNotificationService._send_messenger_notifications", return_value=1)
    def test_delegate_recall_and_mark_executed(self, mock_msg, mock_email):
        step = DocFlowRouteStep.objects.create(
            document=self.doc,
            step_order=1,
            step_name="Согласование",
            step_type=DocFlowRouteStepTemplate.StepType.SEQUENTIAL,
            assigned_user=self.approver,
            sla_hours=24,
        )
        DocFlowRoutingService.start_approval_process(self.doc, self.author)

        # Отзыв в черновик до виз работает
        DocFlowRoutingService.recall_to_draft(self.doc, self.author)
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.status, DocFlowDocument.Status.DRAFT)

        # Повторный запуск и делегирование
        DocFlowRoutingService.start_approval_process(self.doc, self.author)
        step.refresh_from_db()
        DocFlowRoutingService.delegate_step(step, self.approver, self.delegate_user, "В отпуске")
        step.refresh_from_db()
        self.assertEqual(step.assigned_user, self.delegate_user)

        # Делегированный сотрудник согласовывает
        ok, _ = docflow_router.execute_bot_docflow_approve(self.delegate_user, str(self.doc.id), "Telegram Bot")
        self.assertTrue(ok)
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.status, DocFlowDocument.Status.APPROVED)

        # Отметка об исполнении
        DocFlowRoutingService.mark_as_executed(self.doc, self.author)
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.status, DocFlowDocument.Status.EXECUTED)

    def test_seed_internal_docflow_is_idempotent(self):
        call_command("seed_internal_docflow")
        types_count_1 = DocFlowDocumentType.objects.filter(category=DocFlowDocumentType.Category.INTERNAL).count()
        tpl_count_1 = DocFlowRouteTemplate.objects.count()

        call_command("seed_internal_docflow")
        types_count_2 = DocFlowDocumentType.objects.filter(category=DocFlowDocumentType.Category.INTERNAL).count()
        tpl_count_2 = DocFlowRouteTemplate.objects.count()

        self.assertEqual(types_count_1, types_count_2)
        self.assertEqual(tpl_count_1, tpl_count_2)
        self.assertGreaterEqual(types_count_1, 6)

    def test_docflow_tables_render_ok(self):
        self.client.force_login(self.author)
        for name in ("docflow_list", "docflow_type_list", "docflow_template_list", "docflow_type_add", "docflow_create"):
            resp = self.client.get(reverse(f"logistics_app:{name}"))
            self.assertEqual(resp.status_code, 200, f"GET {name} failed")
        resp_upd = self.client.get(reverse("logistics_app:docflow_type_update", args=[self.doc_type.pk]))
        self.assertEqual(resp_upd.status_code, 200, "GET docflow_type_update failed")
        resp_doc_upd = self.client.get(reverse("logistics_app:docflow_update", args=[self.doc.pk]))
        self.assertEqual(resp_doc_upd.status_code, 200, "GET docflow_update failed")
