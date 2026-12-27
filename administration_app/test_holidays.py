# -*- coding: utf-8 -*-
"""Тесты модели PortalHoliday и сервиса праздничных украшений портала БАРКОЛ."""

import datetime
from types import SimpleNamespace

from django.core.cache import cache
from django.test import TestCase

from administration_app.holidays_service import CACHE_KEY, get_active_holiday_for_user
from administration_app.models import PortalHoliday


def _make_user(job_name="", division_name="", birthday=None, is_superuser=False, is_authenticated=True):
    job = SimpleNamespace(name=job_name) if job_name else None
    division = SimpleNamespace(name=division_name) if division_name else None
    wp = SimpleNamespace(job=job, divisions=division)
    return SimpleNamespace(
        is_authenticated=is_authenticated,
        is_superuser=is_superuser,
        birthday=birthday,
        user_work_profile=wp,
    )


class PortalHolidaysServiceTestCase(TestCase):
    """Проверки БД-модели, общих/проф. праздников, личного ДР и предпросмотра."""

    def setUp(self):
        cache.delete(CACHE_KEY)

    def test_seeded_holidays_present(self):
        self.assertGreaterEqual(PortalHoliday.objects.count(), 25)
        ny = PortalHoliday.objects.get(slug="new_year")
        self.assertEqual(ny.effect, "snowflakes")
        self.assertTrue(ny.has_garland)

    def test_new_year_period(self):
        user = _make_user()
        h_dec = get_active_holiday_for_user(user, today=datetime.date(2026, 12, 27))
        self.assertIsNotNone(h_dec)
        self.assertEqual(h_dec["key"], "new_year")
        self.assertTrue(h_dec["has_garland"])
        self.assertEqual(h_dec["effect"], "snowflakes")

        h_jan = get_active_holiday_for_user(user, today=datetime.date(2027, 1, 5))
        self.assertIsNotNone(h_jan)
        self.assertEqual(h_jan["key"], "new_year")

    def test_general_holidays_effects(self):
        user = _make_user()
        h_ga = get_active_holiday_for_user(user, datetime.date(2026, 2, 9))
        self.assertEqual(h_ga["key"], "civil_aviation")
        self.assertEqual(h_ga["effect"], "stars")

        h_23 = get_active_holiday_for_user(user, datetime.date(2026, 2, 23))
        self.assertEqual(h_23["key"], "defender_day")
        self.assertEqual(h_23["effect"], "stars")

        h_8m = get_active_holiday_for_user(user, datetime.date(2026, 3, 8))
        self.assertEqual(h_8m["key"], "womens_day")
        self.assertEqual(h_8m["effect"], "petals")

        h_9m = get_active_holiday_for_user(user, datetime.date(2026, 5, 9))
        self.assertEqual(h_9m["key"], "victory_day")
        self.assertEqual(h_9m["effect"], "sparks")
        self.assertTrue(h_9m["has_victory_ribbon"])

        self.assertEqual(get_active_holiday_for_user(user, datetime.date(2026, 8, 16))["key"], "air_fleet_day")

    def test_professional_holidays_by_job_and_division(self):
        prog = _make_user(job_name="Руководитель информационно-аналитического отдела – инженер программист")
        self.assertEqual(get_active_holiday_for_user(prog, datetime.date(2026, 9, 13))["key"], "programmer")
        self.assertEqual(get_active_holiday_for_user(prog, datetime.date(2024, 9, 12))["key"], "programmer")

        sysadm = _make_user(job_name="Аналитик информационной безопасности – системный администратор")
        self.assertEqual(get_active_holiday_for_user(sysadm, datetime.date(2026, 7, 31))["key"], "sysadmin")

        hr = _make_user(job_name="Старший инспектор по кадрам", division_name="Отдел кадров")
        self.assertEqual(get_active_holiday_for_user(hr, datetime.date(2026, 10, 12))["key"], "hr")

        acc = _make_user(job_name="Главный бухгалтер")
        self.assertEqual(get_active_holiday_for_user(acc, datetime.date(2026, 11, 21))["key"], "accountant")

        pilot = _make_user(job_name="Командир воздушного судна Ми-8")
        self.assertEqual(get_active_holiday_for_user(pilot, datetime.date(2026, 4, 26))["key"], "pilot")

        disp = _make_user(job_name="Диспетчер")
        self.assertEqual(get_active_holiday_for_user(disp, datetime.date(2026, 10, 20))["key"], "dispatcher")

    def test_birthday_and_admin_custom_holiday(self):
        user = _make_user(birthday=datetime.date(1990, 4, 15))
        bday = get_active_holiday_for_user(user, datetime.date(2026, 4, 15))
        self.assertIsNotNone(bday)
        self.assertEqual(bday["key"], "birthday")
        self.assertEqual(bday["effect"], "confetti")

        self.assertIsNone(get_active_holiday_for_user(user, datetime.date(2026, 4, 16)))

        # Админ добавляет новый праздник через модель — кэш сбрасывается автоматически
        PortalHoliday.objects.create(
            slug="barkol_day",
            name="С Днём авиакомпании БАРКОЛ!",
            badge_text="День БАРКОЛ",
            icon="🚁",
            date_rule="fixed",
            start_month=4,
            start_day=16,
            effect="confetti",
            intensity="high",
            accent="sky",
            priority=90,
        )
        custom = get_active_holiday_for_user(user, datetime.date(2026, 4, 16))
        self.assertIsNotNone(custom)
        self.assertEqual(custom["key"], "barkol_day")
        self.assertEqual(custom["intensity"], "high")

    def test_preview_only_for_superuser(self):
        reg = _make_user(is_superuser=False)
        sup = _make_user(is_superuser=True)
        self.assertIsNone(get_active_holiday_for_user(reg, datetime.date(2026, 4, 16), preview_key="victory_day"))
        h = get_active_holiday_for_user(sup, datetime.date(2026, 4, 16), preview_key="victory_day")
        self.assertIsNotNone(h)
        self.assertEqual(h["key"], "victory_day")
        self.assertTrue(h["is_preview"])


class PortalHolidaysViewsTestCase(TestCase):
    """Тесты веб-раздела управления праздничным оформлением в меню «Настройки»."""

    def setUp(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        self.regular = User.objects.create_user(
            username="hol_reg", password="pw", first_name="Иван", last_name="Иванов", is_active=True
        )
        self.admin = User.objects.create_superuser(
            username="hol_admin", password="pw", first_name="Админ", last_name="Портала", email="a@b.c"
        )

    def test_access_restricted_to_superuser(self):
        from django.urls import reverse

        self.client.force_login(self.regular)
        self.assertEqual(self.client.get(reverse("administration_app:holidays_list")).status_code, 403)
        self.assertEqual(
            self.client.post(
                reverse("administration_app:holidays_save_api"),
                data="{}",
                content_type="application/json",
            ).status_code,
            403,
        )

    def test_superuser_crud_holidays(self):
        import json
        from django.urls import reverse

        self.client.force_login(self.admin)
        resp = self.client.get(reverse("administration_app:holidays_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Праздничное оформление портала")

        save_resp = self.client.post(
            reverse("administration_app:holidays_save_api"),
            data=json.dumps({
                "name": "Тестовый праздник",
                "badge_text": "Тест",
                "slug": "test-holiday-ui",
                "icon": "✨",
                "date_rule": "fixed",
                "start_month": 4,
                "start_day": 1,
                "effect": "confetti",
                "intensity": "high",
                "accent": "sky",
                "priority": 80,
                "is_active": True,
            }),
            content_type="application/json",
        )
        self.assertEqual(save_resp.status_code, 200)
        hid = save_resp.json()["holiday"]["id"]

        toggle_resp = self.client.post(reverse("administration_app:holidays_toggle_api", args=[hid]))
        self.assertEqual(toggle_resp.status_code, 200)
        self.assertFalse(toggle_resp.json()["is_active"])

        del_resp = self.client.post(reverse("administration_app:holidays_delete_api", args=[hid]))
        self.assertEqual(del_resp.status_code, 200)
        self.assertFalse(PortalHoliday.objects.filter(pk=hid).exists())
