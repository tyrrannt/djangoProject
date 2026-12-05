# -*- coding: utf-8 -*-
"""Модульные тесты API быстрого поиска Command Palette (/users/api/command-search/)."""

import datetime

from django.test import TestCase
from django.urls import reverse

from customers_app.models import AccessLevel, DataBaseUser
from hrdepartment_app.models import DocumentsOrder, OrderDescription


class CommandSearchApiTests(TestCase):
    """Проверяет эндпоинт command_search_api: доступ, короткий запрос, поиск сотрудников и приказов."""

    def setUp(self) -> None:
        self.access, _ = AccessLevel.objects.get_or_create(
            pk=5, defaults={"level": "5", "name": "Общий"}
        )
        self.url = reverse("customers_app:command_search_api")

        self.staff_user = DataBaseUser.objects.create_user(
            username="cmd_staff_user",
            password="x",
            last_name="Авиаторов",
            first_name="Алексей",
            surname="Сергеевич",
            service_number="9001",
            user_access=self.access,
            is_staff=True,
        )
        self.regular_user = DataBaseUser.objects.create_user(
            username="cmd_regular_user",
            password="x",
            last_name="Пилотов",
            first_name="Дмитрий",
            user_access=self.access,
            is_staff=False,
        )

        self.order_desc = OrderDescription.objects.create(
            name="О допуске Авиаторов к полётам"
        )
        self.order = DocumentsOrder.objects.create(
            document_number="777-К",
            document_date=datetime.date(2026, 12, 5),
            document_order_type="1",
            document_name=self.order_desc,
            access=self.access,
            executor=self.staff_user,
        )

    def test_anonymous_redirects_to_login(self) -> None:
        resp = self.client.get(self.url, {"q": "Авиа"})
        self.assertEqual(resp.status_code, 302)

    def test_short_query_returns_empty_results(self) -> None:
        self.client.force_login(self.staff_user)
        resp = self.client.get(self.url, {"q": "А"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"results": []})

    def test_staff_user_finds_staff_and_orders(self) -> None:
        self.client.force_login(self.staff_user)

        resp_staff = self.client.get(self.url, {"q": "Авиаторов"})
        self.assertEqual(resp_staff.status_code, 200)
        data = resp_staff.json()["results"]
        types = {item["type"] for item in data}
        self.assertIn("staff", types)
        self.assertIn("order", types)

        staff_item = next(item for item in data if item["type"] == "staff")
        self.assertIn("Авиаторов", staff_item["title"])
        self.assertEqual(staff_item["url"], reverse("customers_app:staff", args=[self.staff_user.pk]))

        order_item = next(item for item in data if item["type"] == "order")
        self.assertIn("777-К", order_item["title"])
        self.assertEqual(order_item["url"], reverse("hrdepartment_app:order", args=[self.order.pk]))

    def test_regular_user_without_order_perm_sees_only_staff(self) -> None:
        self.client.force_login(self.regular_user)
        resp = self.client.get(self.url, {"q": "Авиаторов"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["results"]
        types = {item["type"] for item in data}
        self.assertIn("staff", types)
        self.assertNotIn("order", types)
