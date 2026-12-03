# -*- coding: utf-8 -*-
"""Тесты отчёта сезонности отпусков с разбивкой по категориям персонала."""

from datetime import date

from django.test import TestCase
from django.urls import reverse

from customers_app.models import DataBaseUser, DataBaseUserWorkProfile, Job, StaffCategory
from hrdepartment_app.models import ReportCard


class SeasonalityReportTests(TestCase):
    """Проверяет общий отчёт и вкладку по категориям персонала."""

    def setUp(self) -> None:
        self.cat_flight, _ = StaffCategory.objects.get_or_create(
            short_name="ЧЛЭ",
            defaults={
                "name": "Члены летного экипажа",
                "sort_order": 10,
                "is_active": True,
            },
        )
        self.cat_itp, _ = StaffCategory.objects.get_or_create(
            short_name="ИТП",
            defaults={
                "name": "Инженерно-технический персонал",
                "sort_order": 20,
                "is_active": True,
            },
        )
        self.cat_other, _ = StaffCategory.objects.get_or_create(
            short_name="Прочий персонал",
            defaults={
                "name": "Прочий персонал",
                "sort_order": 90,
                "is_active": True,
            },
        )

        self.job_pilot = Job.objects.create(name="Командир ВС", staff_category=self.cat_flight)
        self.job_plain = Job.objects.create(name="Специалист", staff_category=None)

        self.wp_pilot = DataBaseUserWorkProfile.objects.create(job=self.job_pilot)
        self.wp_override = DataBaseUserWorkProfile.objects.create(job=self.job_plain, staff_category=self.cat_itp)
        self.wp_none = DataBaseUserWorkProfile.objects.create(job=self.job_plain)

        self.user_pilot = DataBaseUser.objects.create_user(
            username="pilot_test", password="x", last_name="Пилотов", first_name="Иван", user_work_profile=self.wp_pilot
        )
        self.user_itp = DataBaseUser.objects.create_user(
            username="itp_test", password="x", last_name="Инженеров", first_name="Петр", user_work_profile=self.wp_override
        )
        self.user_other = DataBaseUser.objects.create_user(
            username="other_test", password="x", last_name="Прочев", first_name="Сергей", user_work_profile=self.wp_none
        )

        # Создаём записи табеля за 2026 год
        ReportCard.objects.create(
            employee=self.user_pilot,
            report_card_day=date(2026, 6, 10),
            record_type="2",  # Основной отпуск
        )
        ReportCard.objects.create(
            employee=self.user_pilot,
            report_card_day=date(2026, 6, 11),
            record_type="18",  # План
        )
        ReportCard.objects.create(
            employee=self.user_itp,
            report_card_day=date(2026, 7, 5),
            record_type="4",  # Прочий отпуск
        )
        ReportCard.objects.create(
            employee=self.user_other,
            report_card_day=date(2026, 8, 1),
            record_type="2",  # Основной отпуск (попадёт в Прочий персонал)
        )

    def test_seasonality_report_renders_two_tabs_and_category_counts(self) -> None:
        """Отчёт содержит две вкладки и корректно распределяет отпуска по категориям."""
        self.client.force_login(self.user_pilot)
        url = reverse("hrdepartment_app:seasonality-report") + "?year=2026"
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Общий отчёт")
        self.assertContains(response, "По категориям персонала")

        # Общие суммы
        self.assertEqual(response.context["total_main"], 2)
        self.assertEqual(response.context["total_other"], 1)
        self.assertEqual(response.context["total_planned"], 1)

        # Разбивка по категориям
        by_short = {c["short_name"]: c for c in response.context["category_reports"]}
        self.assertEqual(by_short["ЧЛЭ"]["total_main"], 1)
        self.assertEqual(by_short["ЧЛЭ"]["total_planned"], 1)
        self.assertEqual(by_short["ИТП"]["total_other"], 1)
        self.assertEqual(by_short["Прочий персонал"]["total_main"], 1)
