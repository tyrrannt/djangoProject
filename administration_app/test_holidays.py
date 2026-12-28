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
        self.assertContains(resp, "Праздники и шаблоны писем")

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

    def test_email_templates_seeded_and_apis(self):
        import json
        from unittest.mock import patch
        from django.urls import reverse
        from administration_app.email_templates_service import build_birthday_email
        from administration_app.models import PortalEmailTemplate

        self.assertGreaterEqual(PortalEmailTemplate.objects.count(), 4)
        self.assertTrue(PortalEmailTemplate.objects.filter(slug="birthday_default", use_ai_greeting=True).exists())

        # Обычный пользователь получает 403
        self.client.force_login(self.regular)
        self.assertEqual(
            self.client.post(
                reverse("administration_app:email_templates_preview_api"),
                data="{}",
                content_type="application/json",
            ).status_code,
            403,
        )

        # Превью и сохранение от администратора
        self.client.force_login(self.admin)
        prev = self.client.post(
            reverse("administration_app:email_templates_preview_api"),
            data=json.dumps({
                "category": "general_holiday",
                "subject": "С праздником, {first_name}!",
                "headline": "Поздравляем!",
                "body_text": "Тёплые пожелания от БАРКОЛ",
            }),
            content_type="application/json",
        )
        self.assertEqual(prev.status_code, 200)
        self.assertIn("АВИАКОМПАНИЯ «БАРКОЛ»", prev.json()["html"])

        # Фоллбэк build_birthday_email при недоступном AI
        with patch("administration_app.email_templates_service.request_ai_greeting", return_value=None):
            subj, html_body = build_birthday_email(self.regular, age=35)
            self.assertIn("Иван", subj)
            self.assertIn("АВИАКОМПАНИЯ «БАРКОЛ»", html_body)

        # AI-генерация в build_birthday_email
        with patch(
            "administration_app.email_templates_service.request_ai_greeting",
            return_value={
                "subject": "Иван, с Днём рождения!",
                "headline": "Яркого дня!",
                "body_text": "Чистого неба и больших побед!",
            },
        ):
            subj_ai, html_ai = build_birthday_email(self.regular, age=35)
            self.assertEqual(subj_ai, "Иван, с Днём рождения!")
            self.assertIn("Чистого неба и больших побед!", html_ai)


class UnifiedEmailTemplatesRenderTestCase(TestCase):
    """Проверяет, что все 7 корпоративных HTML-шаблонов рендерятся на едином каркасе без внешних CDN."""

    def _assert_unified_html(self, html, expected_tokens):
        self.assertIn("АВИАКОМПАНИЯ «БАРКОЛ»", html)
        self.assertNotIn("fonts.googleapis.com", html)
        self.assertNotIn("cdnjs.cloudflare.com", html)
        for token in expected_tokens:
            self.assertIn(token, html)

    def test_hr_email_templates_render(self):
        from django.template.loader import render_to_string

        html_trip = render_to_string(
            "hrdepartment_app/email_template.html",
            {
                "greetings": "Уважаемый",
                "person": "Иванов И.И.",
                "type_trip": "Командировка",
                "place": "г. Тюмень",
                "purpose_trip": "Техническое обслуживание",
                "type_trip_variant": "командировке",
                "order_number": "125-К",
                "order_date": "27.12.2026",
                "delta": "5 дней",
                "period_from": "10.01.2027",
                "period_for": "14.01.2027",
                "accommodation": "Гостиница Восток",
                "type_trip_variant_second": "командировку",
                "person_executor": "Петрова А.А.",
                "person_distributor": "Сидоров В.В.",
                "type_trip_extension": "Продление согласовано",
                "mail_to_copy": "hr@barkol.ru",
                "Year": 2026,
            },
        )
        self._assert_unified_html(
            html_trip,
            ["Иванов И.И.", "125-К", "г. Тюмень", "Гостиница Восток", "hr@barkol.ru", "Продление согласовано"],
        )

        html_cancel = render_to_string(
            "hrdepartment_app/email_cancel_bpmemo.html",
            {
                "title": "СЗ № 42",
                "order_number": "125-К",
                "order_date": "27.12.2026",
                "reason_cancellation": "Перенос сроков работ",
                "person_executor": "Петрова А.А.",
                "person_distributor": "Сидоров В.В.",
                "person_department_staff": "Кузнецова М.В.",
                "mail_to_copy": "hr@barkol.ru",
                "Year": 2026,
            },
        )
        self._assert_unified_html(
            html_cancel,
            ["СЗ № 42", "125-К", "Перенос сроков работ", "Кузнецова М.В.", "hr@barkol.ru"],
        )

        html_change = render_to_string(
            "hrdepartment_app/email_change_bpmemo.html",
            {
                "title": "СЗ № 43",
                "order_number": "126-К",
                "order_date": "28.12.2026",
                "message": "Изменена дата возвращения на <b>16.01.2027</b>",
                "person_distributor": "Сидоров В.В.",
                "person_department_staff": "Кузнецова М.В.",
                "person_executor": "Петрова А.А.",
                "mail_to_copy": "hr@barkol.ru",
                "Year": 2026,
            },
        )
        self._assert_unified_html(
            html_change,
            ["СЗ № 43", "126-К", "<b>16.01.2027</b>", "Сидоров В.В."],
        )

        html_team = render_to_string(
            "hrdepartment_app/creatingteam_email.html",
            {
                "name": "Алексей",
                "surname": "Морозов",
                "text": "Вы назначены старшим бригады на <b>ВС Ми-8</b>.",
                "sign": "С уважением, <i>ИАС</i>",
                "color": "#0284c7",
            },
        )
        self._assert_unified_html(
            html_team,
            ["Алексей", "Морозов", "<b>ВС Ми-8</b>", "Инженерно-авиационная служба"],
        )

        html_bday = render_to_string(
            "hrdepartment_app/happy_birthday.html",
            {
                "name": "Елена",
                "surname": "Соколова",
                "text": "Желаем здоровья и ясного неба!",
                "sign": "Команда БАРКОЛ",
            },
        )
        self._assert_unified_html(
            html_bday,
            ["Елена", "Соколова", "Желаем здоровья и ясного неба!", "Команда БАРКОЛ"],
        )

    def test_task_and_ticket_email_templates_render(self):
        from django.template.loader import render_to_string

        task_user = SimpleNamespace(first_name="Иван", username="ivanov", title="Иванов И.И.", get_full_name=lambda: "Иванов Иван")
        task_obj = SimpleNamespace(
            id=77,
            title="Проверить отчёт",
            description="Нужно сверить данные\nза декабрь",
            user=task_user,
            responsible=task_user,
            get_status_display=lambda: "В работе",
            get_priority_display=lambda: "Высокий",
            is_overdue=True,
            end_date=datetime.datetime(2026, 12, 30, 18, 0),
        )
        for ev_type, expected_bg in [
            ("assigned", "#002b49"),
            ("deadline_reminder_24h", "#854d0e"),
            ("overdue", "#991b1b"),
            ("completed", "#166534"),
        ]:
            html_task = render_to_string(
                "tasks_app/emails/task_notification.html",
                {
                    "event_type": ev_type,
                    "event_title": "Тест поручения",
                    "user": task_user,
                    "task": task_obj,
                    "comment": "Срочно",
                    "task_url": "https://corp.barkol.ru/tasks/77/",
                },
            )
            self._assert_unified_html(
                html_task,
                [expected_bg, "Проверить отчёт", "Срочно", "https://corp.barkol.ru/tasks/77/", "30.12.2026 18:00"],
            )

        for ev_type, expected_bg, expected_phrase in [
            ("new", "#002b49", "Новое обращение"),
            ("assigned", "#854d0e", "Назначен ответственный"),
            ("resolved", "#166534", "Обращение решено"),
            ("message", "#0369a1", "Новый комментарий"),
        ]:
            html_ticket = render_to_string(
                "tickets_app/email_notification.html",
                {
                    "event_type": ev_type,
                    "ticket_pk": 15,
                    "ticket_title": "Замечание по безопасности",
                    "author_name": "Петров П.П.",
                    "sender_name": "Сидоров С.С.",
                    "new_message_text": "Принято в работу",
                    "ticket_description": "Подробное описание обращения",
                    "ticket_url": "https://corp.barkol.ru/tickets/15/",
                    "year": 2026,
                },
            )
            self._assert_unified_html(
                html_ticket,
                [expected_bg, expected_phrase, "Замечание по безопасности", "Принято в работу", "https://corp.barkol.ru/tickets/15/"],
            )

    def test_system_email_templates_view_and_preview_api(self):
        import json
        from django.contrib.auth import get_user_model
        from django.urls import reverse

        User = get_user_model()
        admin = User.objects.create_user(
            username="sys_tpl_admin",
            password="pw",
            is_superuser=True,
            is_staff=True,
            first_name="Админ",
            last_name="Тестов",
            email="admin@barkol.ru",
        )
        regular = User.objects.create_user(
            username="sys_tpl_reg",
            password="pw",
            is_superuser=False,
            first_name="Иван",
            last_name="Иванов",
        )

        # Обычный пользователь получает 403
        self.client.force_login(regular)
        r_forbid = self.client.post(
            reverse("administration_app:system_email_preview_api"),
            data=json.dumps({"key": "hr_trip"}),
            content_type="application/json",
        )
        self.assertEqual(r_forbid.status_code, 403)

        # Суперпользователь видит все системные шаблоны и их пути на странице настроек
        self.client.force_login(admin)
        r_list = self.client.get(reverse("administration_app:holidays_list"))
        self.assertEqual(r_list.status_code, 200)
        self.assertContains(r_list, "hrdepartment_app/templates/hrdepartment_app/email_template.html")
        self.assertContains(r_list, "tasks_app/templates/tasks_app/emails/task_notification.html")
        self.assertContains(r_list, "tickets_app/templates/tickets_app/email_notification.html")

        # Превью tasks_notify с вариантом overdue
        r_task = self.client.post(
            reverse("administration_app:system_email_preview_api"),
            data=json.dumps({"key": "tasks_notify", "variant": "overdue"}),
            content_type="application/json",
        )
        self.assertEqual(r_task.status_code, 200)
        d_task = r_task.json()
        self.assertTrue(d_task["ok"])
        self.assertEqual(d_task["file_path"], "tasks_app/templates/tasks_app/emails/task_notification.html")
        self.assertIn("АВИАКОМПАНИЯ «БАРКОЛ»", d_task["html"])
        self.assertIn("#991b1b", d_task["html"])

        # Превью tickets_notify с вариантом resolved
        r_ticket = self.client.post(
            reverse("administration_app:system_email_preview_api"),
            data=json.dumps({"key": "tickets_notify", "variant": "resolved"}),
            content_type="application/json",
        )
        self.assertEqual(r_ticket.status_code, 200)
        d_ticket = r_ticket.json()
        self.assertTrue(d_ticket["ok"])
        self.assertIn("АВИАКОМПАНИЯ «БАРКОЛ»", d_ticket["html"])
        self.assertIn("#166534", d_ticket["html"])

    def test_festive_email_bold_and_signature_block(self):
        from administration_app.email_templates_service import render_corporate_email

        html_out = render_corporate_email(
            category="birthday",
            headline="С Днём рождения, Иван!",
            body_text="Желаем **крепкого здоровья** и <script>x</script>",
            signature="С уважением, коллектив авиакомпании «БАРКОЛ»",
        )
        self.assertIn('<strong style="color:#002b49; font-weight:700;">крепкого здоровья</strong>', html_out)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", html_out)
        self.assertNotIn("<script>x</script>", html_out)
        self.assertIn("text-align:center;", html_out)
        self.assertIn("Georgia", html_out)

    def test_multiple_birthdays_same_day_and_manual_api(self):
        """Проверяет отправку писем всем именинникам дня (включая женщин с прошлогодним постом) и API /portal/property/."""
        import datetime
        import json
        from unittest.mock import patch
        from django.contrib.auth import get_user_model
        from django.urls import reverse
        from customers_app.models import Posts
        from hrdepartment_app.tasks import _build_birthday_post_description, send_birthday_emails_for_date

        today = datetime.date.today()
        last_year = today.replace(year=today.year - 1) if not (today.month == 2 and today.day == 29) else datetime.date(today.year - 1, 2, 28)
        User = get_user_model()

        admin = User.objects.create_superuser(
            username="bday_api_admin",
            password="pw",
            email="admin_bday@barkol.ru",
            first_name="Админ",
            last_name="Тестов",
        )
        male_u = User.objects.create_user(
            username="bday_male",
            password="pw",
            email="male@barkol.ru",
            first_name="Иван",
            last_name="Иванов",
            title="Иванов Иван",
            gender="male",
            birthday=today.replace(year=1990),
            is_active=True,
        )
        female_u = User.objects.create_user(
            username="bday_female",
            password="pw",
            email="female@barkol.ru",
            first_name="Анна",
            last_name="Петрова",
            title="Петрова Анна",
            gender="female",
            birthday=today.replace(year=1992),
            is_active=True,
        )
        # Прошлогодний пост у женщины с таким же текстом «18-й» и email_send=True НЕ должен блокировать отправку сегодня
        Posts.objects.create(
            post_title="День рождения: Петрова А.",
            post_description=_build_birthday_post_description(female_u, today.year - 1992),
            post_date_start=last_year,
            post_date_end=last_year,
            email_send=True,
            allowed_placed=True,
            responsible=admin,
        )

        # Обычный пользователь получает 403
        self.client.force_login(male_u)
        self.assertEqual(self.client.get(reverse("administration_app:birthdays_today_api")).status_code, 403)
        self.assertEqual(
            self.client.post(
                reverse("administration_app:birthdays_send_api"),
                data=json.dumps({"user_ids": [male_u.pk]}),
                content_type="application/json",
            ).status_code,
            403,
        )

        # Массовая отправка обоим именинникам
        with patch("hrdepartment_app.tasks.mail.get_connection"), patch(
            "hrdepartment_app.tasks.mail.EmailMultiAlternatives.send", return_value=1
        ), patch("administration_app.email_templates_service.request_ai_greeting", return_value=None):
            res1 = send_birthday_emails_for_date(target_date=today)
            self.assertEqual(len(res1["sent"]), 2)
            self.assertEqual(len(res1["errors"]), 0)

            # Повторный запуск без force пропускает обоих
            res2 = send_birthday_emails_for_date(target_date=today)
            self.assertEqual(len(res2["sent"]), 0)
            self.assertEqual(len(res2["skipped"]), 2)

            # Проверка API списка и принудительной ручной отправки
            self.client.force_login(admin)
            r_list = self.client.get(reverse("administration_app:birthdays_today_api"))
            self.assertEqual(r_list.status_code, 200)
            self.assertEqual(len(r_list.json()["items"]), 2)
            self.assertTrue(all(it["already_sent"] for it in r_list.json()["items"]))

            r_send = self.client.post(
                reverse("administration_app:birthdays_send_api"),
                data=json.dumps({"user_ids": [female_u.pk], "force": True}),
                content_type="application/json",
            )
            self.assertEqual(r_send.status_code, 200)
            self.assertEqual(len(r_send.json()["result"]["sent"]), 1)



