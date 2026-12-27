# -*- coding: utf-8 -*-
"""Тесты сервиса праздничных украшений портала БАРКОЛ."""

import datetime
from types import SimpleNamespace

from django.test import SimpleTestCase

from administration_app.holidays_service import get_active_holiday_for_user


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


class PortalHolidaysServiceTestCase(SimpleTestCase):
    """Проверки общих, авиационных, профессиональных праздников и личного ДР."""

    def test_new_year_period(self):
        user = _make_user()
        h_dec = get_active_holiday_for_user(user, today=datetime.date(2026, 12, 27))
        self.assertIsNotNone(h_dec)
        self.assertEqual(h_dec["key"], "new_year")
        self.assertTrue(h_dec["has_garland"])
        self.assertEqual(h_dec["effect"], "new_year")

        h_jan = get_active_holiday_for_user(user, today=datetime.date(2027, 1, 5))
        self.assertIsNotNone(h_jan)
        self.assertEqual(h_jan["key"], "new_year")

    def test_general_holidays(self):
        user = _make_user()
        self.assertEqual(get_active_holiday_for_user(user, datetime.date(2026, 2, 9))["key"], "civil_aviation")
        self.assertEqual(get_active_holiday_for_user(user, datetime.date(2026, 2, 23))["key"], "defender_day")
        h_8m = get_active_holiday_for_user(user, datetime.date(2026, 3, 8))
        self.assertEqual(h_8m["key"], "womens_day")
        self.assertEqual(h_8m["effect"], "petals")
        h_9m = get_active_holiday_for_user(user, datetime.date(2026, 5, 9))
        self.assertEqual(h_9m["key"], "victory_day")
        self.assertEqual(h_9m["effect"], "ribbon_victory")
        # 3-е воскресенье августа 2026 — 16 августа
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

        law = _make_user(job_name="Юрист")
        self.assertEqual(get_active_holiday_for_user(law, datetime.date(2026, 12, 3))["key"], "lawyer")

        pilot = _make_user(job_name="Командир воздушного судна Ми-8")
        self.assertEqual(get_active_holiday_for_user(pilot, datetime.date(2026, 4, 26))["key"], "pilot")

        disp = _make_user(job_name="Диспетчер")
        self.assertEqual(get_active_holiday_for_user(disp, datetime.date(2026, 10, 20))["key"], "dispatcher")

        med = _make_user(job_name="Врач летного отряда")
        self.assertEqual(get_active_holiday_for_user(med, datetime.date(2026, 6, 21))["key"], "medical")

    def test_birthday_and_regular_day(self):
        user = _make_user(birthday=datetime.date(1990, 4, 15))
        bday = get_active_holiday_for_user(user, datetime.date(2026, 4, 15))
        self.assertIsNotNone(bday)
        self.assertEqual(bday["key"], "birthday")
        self.assertEqual(bday["effect"], "confetti")

        self.assertIsNone(get_active_holiday_for_user(user, datetime.date(2026, 4, 16)))

    def test_preview_only_for_superuser(self):
        reg = _make_user(is_superuser=False)
        sup = _make_user(is_superuser=True)
        self.assertIsNone(get_active_holiday_for_user(reg, datetime.date(2026, 4, 16), preview_key="victory_day"))
        h = get_active_holiday_for_user(sup, datetime.date(2026, 4, 16), preview_key="victory_day")
        self.assertIsNotNone(h)
        self.assertEqual(h["key"], "victory_day")
