# -*- coding: utf-8 -*-
"""Тесты прикрепления архива МЧД к доверенности (PowerOfAttorney)."""

import os
from datetime import date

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
