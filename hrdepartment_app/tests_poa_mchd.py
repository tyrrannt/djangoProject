# -*- coding: utf-8 -*-
"""Тесты прикрепления архива МЧД к доверенности (PowerOfAttorney)."""

import os
from datetime import date
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from customers_app.models import DataBaseUser
from hrdepartment_app.forms import PowerOfAttorneyForm
from hrdepartment_app.models import BusinessProcessRoutes, PowerOfAttorney


class PowerOfAttorneyMchdTests(TestCase):
    """Проверяет валидацию и сохранение поля mchd_file в форме и модели PowerOfAttorney."""

    def setUp(self) -> None:
        self.user = DataBaseUser.objects.create_user(
            username="poa_tester",
            password="x",
            last_name="Тестов",
            first_name="Иван",
        )
        route = BusinessProcessRoutes.objects.create(business_process_type="3")
        route.person_clerk.add(self.user)
        route.person_executor.add(self.user)

    def test_form_accepts_zip_mchd_and_rejects_exe(self) -> None:
        """Форма принимает .zip/.xml для mchd_file и отклоняет недопустимые расширения."""
        valid_form = PowerOfAttorneyForm(
            data={
                "number": "77 АЕ 999001",
                "issue_date": "2026-12-01",
                "expiry_date": "2027-12-01",
                "initiator_name_user": self.user.pk,
                "grantee_name_user": self.user.pk,
            },
            files={
                "mchd_file": SimpleUploadedFile("mchd.zip", b"PK\x03\x04test", content_type="application/zip"),
            },
        )
        self.assertTrue(valid_form.is_valid(), valid_form.errors)
        poa = valid_form.save()
        self.assertTrue(poa.mchd_file.name.endswith(".zip"))
        self.assertTrue(poa.get_data()["has_mchd"])
        if poa.mchd_file and os.path.exists(poa.mchd_file.path):
            os.remove(poa.mchd_file.path)

        invalid_form = PowerOfAttorneyForm(
            data={
                "number": "77 АЕ 999002",
                "issue_date": "2026-12-01",
                "expiry_date": "2027-12-01",
                "initiator_name_user": self.user.pk,
                "grantee_name_user": self.user.pk,
            },
            files={
                "mchd_file": SimpleUploadedFile("bad.exe", b"MZ", content_type="application/octet-stream"),
            },
        )
        self.assertFalse(invalid_form.is_valid())
        self.assertIn("mchd_file", invalid_form.errors)

    @patch("hrdepartment_app.services.poa_notification_service.UniversalEmailService.send_async_email", return_value=True)
    def test_poa_create_sends_email_notification_and_mark_received_does_not(self, mock_send_email) -> None:
        """При выдаче доверенности отправляется письмо поверенному, а при подтверждении получения — нет."""
        self.user.email = "ivan.testov@barkol.ru"
        self.user.save(update_fields=["email"])

        with self.captureOnCommitCallbacks(execute=True):
            poa = PowerOfAttorney.objects.create(
                number="77 АЕ 888001",
                issue_date=date(2026, 12, 3),
                expiry_date=date(2027, 12, 3),
                initiator_name_user=self.user,
                grantee_name_user=self.user,
            )

        self.assertEqual(mock_send_email.call_count, 1)
        kwargs = mock_send_email.call_args.kwargs
        self.assertEqual(kwargs["recipient_list"], ["ivan.testov@barkol.ru"])
        self.assertIn("77 АЕ 888001", kwargs["subject"])
        self.assertIn(f"/hr/poa/{poa.pk}/", kwargs["html_message"])

        # Повторное сохранение (например, подтверждение получения) не должно слать письмо заново
        mock_send_email.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            poa.is_received = True
            poa.save()
        self.assertEqual(mock_send_email.call_count, 0)
