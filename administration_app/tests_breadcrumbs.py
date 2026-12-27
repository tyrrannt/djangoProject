# -*- coding: utf-8 -*-
"""Тесты перевода хлебных крошек и подстановки названий сущностей вместо числовых ID."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, TestCase

from administration_app.context_processors import breadcrumbs
from surveys_app.models import Survey


class BreadcrumbsContextProcessorTestCase(TestCase):
    def setUp(self):
        self.rf = RequestFactory()
        User = get_user_model()
        self.user = User.objects.create_user(
            username="bc_test_user",
            password="pw",
            first_name="Иван",
            last_name="Петров",
            email="bc_test@barkol.ru",
        )

    def _get_names(self, path, user=None):
        req = self.rf.get(path)
        req.user = user if user is not None else self.user
        return [str(item["name"]) for item in breadcrumbs(req)["breadcrumbs"]]

    def test_russian_translation_of_key_routes(self):
        self.assertEqual(self._get_names("/flight/matrix/"), ["Лётное производство", "Матрица планирования"])
        self.assertEqual(self._get_names("/portal/holidays/"), ["Администрирование", "Праздники и шаблоны писем"])
        self.assertEqual(self._get_names("/contracts/admin/"), ["Договоры", "Управление договорами"])
        self.assertEqual(self._get_names("/mail/compose/"), ["Корпоративная почта", "Новое письмо"])
        self.assertEqual(self._get_names("/tickets/"), ["Добровольные сообщения (СДС)"])
        self.assertEqual(self._get_names("/surveys/"), ["Опросы"])
        self.assertEqual(self._get_names("/hr/dashboard/"), ["Кадры и документация", "Дашборд руководителя"])
        self.assertEqual(self._get_names("/finance/overdrafts/"), ["Финансы", "Овердрафты"])

    def test_id_resolution_for_authenticated_and_anonymous_users(self):
        # Пользователь: /users/profile/<pk>/
        names_auth = self._get_names(f"/users/profile/{self.user.pk}/", user=self.user)
        self.assertEqual(names_auth[0], "Пользователи")
        self.assertEqual(names_auth[1], "Профиль")
        self.assertIn("Петров", names_auth[2])

        # Анонимный пользователь не вызывает запрос в БД и видит № <id>
        names_anon = self._get_names(f"/users/profile/{self.user.pk}/", user=AnonymousUser())
        self.assertEqual(names_anon[2], f"№ {self.user.pk}")

        # Несуществующий ID безопасно откатывается к № <id>
        names_missing = self._get_names("/contracts/99999999/update/", user=self.user)
        self.assertEqual(names_missing, ["Договоры", "№ 99999999", "Редактирование"])

        # Опрос: /surveys/<pk>/
        import datetime
        from django.utils import timezone

        now = timezone.now()
        survey = Survey.objects.create(
            title="Оценка условий труда",
            initiator=self.user,
            starts_at=now,
            ends_at=now + datetime.timedelta(days=7),
        )
        names_survey = self._get_names(f"/surveys/{survey.pk}/", user=self.user)
        self.assertEqual(names_survey, ["Опросы", "Оценка условий труда"])
