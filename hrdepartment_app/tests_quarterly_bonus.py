# -*- coding: utf-8 -*-
"""Тесты приказа о ежеквартальной премии за выслугу лет (1С OData, стаж, DOCX и XLSX)."""

import io
import json
import os
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

import openpyxl
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse
from docx import Document

from customers_app.models import AccessLevel, DataBaseUser, DataBaseUserWorkProfile, DocumentSigner, Job, StaffCategory
from hrdepartment_app.services.quarterly_bonus_service import (
    calculate_seniority,
    create_quarterly_bonus_order,
    fetch_planned_salaries_from_1c,
    update_quarterly_bonus_order,
)


class QuarterlyBonusOrderTests(TestCase):
    """Проверяет расчёт стажа, фильтрацию будущих записей 1С и генерацию .docx/.xlsx."""

    def setUp(self) -> None:
        AccessLevel.objects.get_or_create(pk=5, defaults={"level": "5"})
        self.cat_flight, _ = StaffCategory.objects.get_or_create(
            short_name="ЧЛЭ", defaults={"name": "Члены летного экипажа", "sort_order": 10}
        )
        self.cat_itp, _ = StaffCategory.objects.get_or_create(
            short_name="ИТП", defaults={"name": "Инженерно-технический персонал", "sort_order": 20}
        )
        self.job_pilot = Job.objects.create(name="Командир ВС", staff_category=self.cat_flight)
        self.job_eng = Job.objects.create(name="Бортмеханик-инструктор", staff_category=self.cat_itp)

        self.wp1 = DataBaseUserWorkProfile.objects.create(
            job=self.job_eng,
            date_of_employment=date(2022, 1, 10),
        )
        self.wp2 = DataBaseUserWorkProfile.objects.create(
            job=self.job_pilot,
            date_of_employment=date(2020, 5, 1),
        )

        self.emp1 = DataBaseUser.objects.create_user(
            username="bonus_emp1",
            password="x",
            last_name="Азаркин",
            first_name="Алексей",
            surname="Юрьевич",
            ref_key="11111111-1111-1111-1111-111111111111",
            user_work_profile=self.wp1,
        )
        self.emp2 = DataBaseUser.objects.create_user(
            username="bonus_emp2",
            password="x",
            last_name="Абраменко",
            first_name="Николай",
            surname="Федорович",
            ref_key="22222222-2222-2222-2222-222222222222",
            user_work_profile=self.wp2,
        )
        self.signer = DocumentSigner.objects.create(
            full_name_genitive="Д.А. Шмакова",
            short_name="Д.А. Шмаков",
            position_genitive="первого заместителя генерального директора",
            acts_by_charter=False,
        )

    def test_calculate_seniority_thresholds(self) -> None:
        """Проверяет пороги стажа 10/15/20 лет на 30.09.2026."""
        end_dt = date(2026, 9, 30)
        self.assertEqual(calculate_seniority(date(2016, 9, 29), end_dt)[1], 10)
        self.assertEqual(calculate_seniority(date(2010, 12, 7), end_dt)[1], 15)
        self.assertEqual(calculate_seniority(date(2006, 3, 20), end_dt)[1], 20)
        self.assertEqual(calculate_seniority(date(2019, 7, 23), end_dt)[1], 0)

    @patch("hrdepartment_app.services.quarterly_bonus_service.requests.get")
    @patch("hrdepartment_app.services.quarterly_bonus_service.config")
    def test_fetch_1c_planned_salaries_picks_latest_active_before_quarter_end(self, mock_cfg, mock_get) -> None:
        """Из 1С выбирается актуальная СовокупнаяТарифнаяСтавка на конец квартала (игнорируя будущие и истёкшие)."""
        mock_cfg.side_effect = lambda key, default="": {
            "ODATA_1C_HOST": "192.168.10.11",
            "HRM_LOGIN": "user",
            "HRM_PASS": "pass",
        }.get(key, default)

        resp = MagicMock()
        resp.json.return_value = {
            "value": [
                {
                    "Period": "2026-01-01T00:00:00",
                    "ДатаОкончания": "2026-06-30T23:59:59",  # истекла до 30.09.2026
                    "Сотрудник_Key": self.emp1.ref_key,
                    "ФизическоеЛицо_Key": "",
                    "СовокупнаяТарифнаяСтавка": 90000,
                    "Используется": True,
                },
                {
                    "Period": "2026-07-01T00:00:00",
                    "ДатаОкончания": "0001-01-01T00:00:00",
                    "Сотрудник_Key": self.emp1.ref_key,
                    "ФизическоеЛицо_Key": "",
                    "ВидТарифнойСтавки": "МесячнаяТарифнаяСтавка",
                    "СовокупнаяТарифнаяСтавка": 133360,
                    "ФОТ": 159498.56,
                    "Используется": True,
                },
                {
                    "Period": "2026-08-01T00:00:00",
                    "ДатаОкончания": "0001-01-01T00:00:00",
                    "Сотрудник_Key": self.emp2.ref_key,
                    "ФизическоеЛицо_Key": "",
                    "ВидТарифнойСтавки": "ЧасоваяТарифнаяСтавка",
                    "СовокупнаяТарифнаяСтавка": 220,
                    "ФОТ": 36850,
                    "Используется": True,
                },
            ]
        }
        mock_get.return_value = resp

        salaries, warn = fetch_planned_salaries_from_1c(date(2026, 9, 30))
        self.assertIsNone(warn)
        self.assertEqual(salaries["by_emp"][self.emp1.ref_key], Decimal("133360.00"))
        self.assertEqual(salaries["by_emp"][self.emp2.ref_key], Decimal("36850.00"))

    def test_create_order_saves_seniority_date_and_generates_docx_and_two_sheet_xlsx(self) -> None:
        """Создание приказа сохраняет ручную дату стажа и формирует .docx + 2-листовый .xlsx."""
        bonus_order = create_quarterly_bonus_order(
            executor=self.emp1,
            year=2026,
            quarter=3,
            document_number="1271-лс",
            document_date=date(2026, 10, 1),
            payment_period_text="сентябрь 2026 г.",
            signer=self.signer,
            chief_accountant="Щеголевой А.В.",
            control_person="Заместителя генерального директора Бархотову Н.В.",
            items_payload=[
                {
                    "employee_id": self.emp1.pk,
                    "full_name": self.emp1.get_title(),
                    "position": "Бортмеханик-инструктор",
                    "staff_category_name": "ИТП",
                    "hire_date": "2016-09-29",  # ручная дата вместо 2022-01-10
                    "salary": "100000.00",
                    "is_included": True,
                    "comment": "",
                },
                {
                    "employee_id": self.emp2.pk,
                    "full_name": self.emp2.get_title(),
                    "position": "Командир ВС",
                    "staff_category_name": "ЧЛЭ",
                    "hire_date": "2020-05-01",  # < 10 лет -> 0%
                    "salary": "150000.00",
                    "is_included": False,
                    "comment": "Стаж менее 10 лет",
                },
            ],
        )

        # Проверяем, что ручная дата сохранилась в seniority_start_date, а date_of_employment не изменилась
        self.wp1.refresh_from_db()
        self.assertEqual(self.wp1.seniority_start_date, date(2016, 9, 29))
        self.assertEqual(self.wp1.date_of_employment, date(2022, 1, 10))
        self.assertEqual(bonus_order.total_amount, Decimal("10000.00"))

        # Проверяем .docx
        self.assertTrue(bonus_order.order.doc_file.name.endswith(".docx"))
        with open(bonus_order.order.doc_file.path, "rb") as f:
            doc = Document(io.BytesIO(f.read()))
        full_doc_text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("1271-лс", full_doc_text)
        self.assertIn("10 000,00 (Десять тысяч) рублей 00 копеек", full_doc_text)
        self.assertIn("сентябрь 2026 г.", full_doc_text)
        self.assertNotIn("((", full_doc_text)
        self.assertNotIn("..", full_doc_text)

        # Проверяем .xlsx (2 листа, все сотрудники в Листе 1, итоги по группам в Листе 2)
        self.assertTrue(bonus_order.calculation_file.name.endswith(".xlsx"))
        with open(bonus_order.calculation_file.path, "rb") as xf:
            wb = openpyxl.load_workbook(io.BytesIO(xf.read()))
        self.assertEqual(wb.sheetnames, ["Расчет", "Итоги по группам"])
        ws1 = wb["Расчет"]
        sheet1_names = [ws1.cell(row=4, column=2).value, ws1.cell(row=5, column=2).value]
        wb.close()
        self.assertIn("Абраменко Николай Федорович", sheet1_names)
        self.assertIn("Азаркин Алексей Юрьевич", sheet1_names)

        # Очистка тестовых файлов
        bonus_order.order.doc_file.close()
        bonus_order.calculation_file.close()
        bonus_order.order.doc_file.delete(save=False)
        bonus_order.calculation_file.delete(save=False)

    def test_ajax_save_seniority_date_persists_in_work_profile(self) -> None:
        """AJAX-сохранение даты приёма из модального окна сразу записывает её в seniority_start_date."""
        self.emp1.user_permissions.add(Permission.objects.get(codename="add_documentsorder"))
        self.client.force_login(self.emp1)

        url = reverse("hrdepartment_app:quarterly_bonus_save_seniority_date")
        forbidden_resp = self.client.post(
            url,
            data=json.dumps({"employee_id": self.emp1.pk, "hire_date": "2014-05-15"}),
            content_type="application/json",
        )
        self.assertEqual(forbidden_resp.status_code, 403)

        self.emp1.user_permissions.add(Permission.objects.get(codename="add_quarterlybonusorder"))
        self.client.force_login(self.emp1)

        resp = self.client.post(
            url,
            data=json.dumps({"employee_id": self.emp1.pk, "hire_date": "2014-05-15"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["hire_date"], "2014-05-15")
        self.assertTrue(data["has_custom_date"])

        self.wp1.refresh_from_db()
        self.assertEqual(self.wp1.seniority_start_date, date(2014, 5, 15))
        self.assertEqual(self.wp1.date_of_employment, date(2022, 1, 10))

    def test_update_quarterly_bonus_order_and_detail_buttons(self) -> None:
        """Редактирование приказа о премии обновляет сумму и файлы, а в карточке приказа есть кнопка редактирования."""
        bonus_order = create_quarterly_bonus_order(
            executor=self.emp1,
            year=2026,
            quarter=3,
            document_number="1271-лс",
            document_date=date(2026, 10, 1),
            payment_period_text="сентябрь 2026 г.",
            signer=self.signer,
            chief_accountant="Щеголевой А.В.",
            control_person="Заместителя генерального директора Бархотову Н.В.",
            items_payload=[
                {
                    "employee_id": self.emp1.pk,
                    "full_name": self.emp1.get_title(),
                    "position": "Бортмеханик-инструктор",
                    "staff_category_name": "ИТП",
                    "hire_date": "2016-09-29",
                    "salary": "100000.00",
                    "is_included": True,
                    "comment": "",
                }
            ],
        )

        # Проверяем права: с одними только правами на DocumentsOrder доступ к квартальной премии закрыт
        self.emp1.user_access = bonus_order.order.access
        self.emp1.save(update_fields=["user_access"])
        for codename in ("view_documentsorder", "change_documentsorder"):
            self.emp1.user_permissions.add(Permission.objects.get(codename=codename))
        self.client.force_login(self.emp1)

        order_resp_no_perm = self.client.get(reverse("hrdepartment_app:order", kwargs={"pk": bonus_order.order.pk}))
        self.assertEqual(order_resp_no_perm.status_code, 200)
        self.assertNotContains(order_resp_no_perm, "Редактировать расчёт премии")
        self.assertNotContains(order_resp_no_perm, "Скачать расчёт (.xlsx)")
        self.assertEqual(self.client.get(reverse("hrdepartment_app:quarterly_bonus_create")).status_code, 403)
        self.assertEqual(
            self.client.get(reverse("hrdepartment_app:quarterly_bonus_edit", kwargs={"pk": bonus_order.pk})).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(reverse("hrdepartment_app:quarterly_bonus_detail", kwargs={"pk": bonus_order.pk})).status_code,
            403,
        )

        # Выдаём персональные права на QuarterlyBonusOrder (создание, изменение, просмотр)
        for codename in ("add_quarterlybonusorder", "change_quarterlybonusorder", "view_quarterlybonusorder"):
            self.emp1.user_permissions.add(Permission.objects.get(codename=codename))
        self.client.force_login(self.emp1)

        order_resp = self.client.get(reverse("hrdepartment_app:order", kwargs={"pk": bonus_order.order.pk}))
        self.assertEqual(order_resp.status_code, 200)
        self.assertContains(order_resp, "Редактировать расчёт премии")
        self.assertContains(order_resp, "Скачать расчёт (.xlsx)")
        self.assertEqual(
            self.client.get(reverse("hrdepartment_app:quarterly_bonus_detail", kwargs={"pk": bonus_order.pk})).status_code,
            200,
        )

        # Проверяем GET формы редактирования
        edit_url = reverse("hrdepartment_app:quarterly_bonus_edit", kwargs={"pk": bonus_order.pk})
        edit_get = self.client.get(edit_url)
        self.assertEqual(edit_get.status_code, 200)
        self.assertContains(edit_get, "Сохранить изменения и переформировать")

        # Обновляем оклад и номер приказа
        updated = update_quarterly_bonus_order(
            bonus_order,
            year=2026,
            quarter=3,
            document_number="1272-лс",
            document_date=date(2026, 10, 2),
            payment_period_text="сентябрь 2026 г.",
            signer=self.signer,
            chief_accountant="Щеголевой А.В.",
            control_person="Заместителя генерального директора Бархотову Н.В.",
            items_payload=[
                {
                    "employee_id": self.emp1.pk,
                    "full_name": self.emp1.get_title(),
                    "position": "Бортмеханик-инструктор",
                    "staff_category_name": "ИТП",
                    "hire_date": "2016-09-29",
                    "salary": "200000.00",
                    "is_included": True,
                    "comment": "Исправлено",
                }
            ],
        )
        self.assertEqual(updated.order.document_number, "1272-лс")
        self.assertEqual(updated.total_amount, Decimal("20000.00"))

        updated.order.doc_file.close()
        updated.calculation_file.close()
        updated.order.doc_file.delete(save=False)
        updated.calculation_file.delete(save=False)

    def test_quarterly_bonus_permission_groups_exist(self) -> None:
        """Миграция создаёт группы «просмотр» и «полный доступ» с нужными правами."""
        view_group = Group.objects.get(name="Приказы о квартальной премии (просмотр)")
        full_group = Group.objects.get(name="Приказы о квартальной премии (полный доступ)")

        self.assertEqual(
            set(view_group.permissions.values_list("codename", flat=True)),
            {"view_quarterlybonusorder"},
        )
        self.assertEqual(
            set(full_group.permissions.values_list("codename", flat=True)),
            {
                "add_quarterlybonusorder",
                "change_quarterlybonusorder",
                "view_quarterlybonusorder",
                "delete_quarterlybonusorder",
            },
        )

    @patch("hrdepartment_app.services.quarterly_bonus_service.fetch_planned_salaries_from_1c")
    def test_dismissed_employee_with_fot_on_quarter_end_is_included(self, mock_fot: MagicMock) -> None:
        """Уволенный после/в день окончания квартала сотрудник с ФОТ в 1С попадает в предпросмотр с флагом is_dismissed."""
        from hrdepartment_app.services.quarterly_bonus_service import build_quarterly_bonus_preview

        wp_dism_in = DataBaseUserWorkProfile.objects.create(
            job=self.job_eng,
            date_of_employment=date(2014, 1, 1),
        )
        emp_dism_in = DataBaseUser.objects.create_user(
            username="dism_in",
            password="x",
            last_name="Уволенный",
            first_name="Всрок",
            ref_key="33333333-3333-3333-3333-333333333333",
            user_work_profile=wp_dism_in,
            is_active=False,
        )
        wp_dism_out = DataBaseUserWorkProfile.objects.create(
            job=self.job_eng,
            date_of_employment=date(2014, 1, 1),
        )
        emp_dism_out = DataBaseUser.objects.create_user(
            username="dism_out",
            password="x",
            last_name="Уволенный",
            first_name="Давно",
            ref_key="44444444-4444-4444-4444-444444444444",
            user_work_profile=wp_dism_out,
            is_active=False,
        )

        mock_fot.return_value = (
            {
                "by_emp": {emp_dism_in.ref_key: Decimal("100000.00")},
                "by_person": {},
            },
            None,
        )
        preview = build_quarterly_bonus_preview(2026, 3)
        by_id = {r["employee_id"]: r for r in preview["rows"]}
        self.assertIn(emp_dism_in.pk, by_id)
        self.assertTrue(by_id[emp_dism_in.pk]["is_dismissed"])
        self.assertTrue(by_id[emp_dism_in.pk]["is_included"])
        self.assertNotIn(emp_dism_out.pk, by_id)
