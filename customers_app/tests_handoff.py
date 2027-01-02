# -*- coding: utf-8 -*-
"""Автотесты мгновенного перехода с мобильного на ПК (Portal Handoff)."""

import json
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from customers_app.models import DataBaseUser


class PortalHandoffTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user_a = DataBaseUser.objects.create_user(
            username="ho_a",
            password="pw",
            email="a@barkol.ru",
            first_name="Анна",
            last_name="Первая",
            telegram_id="100100",
            max_id="200200",
        )
        self.user_b = DataBaseUser.objects.create_user(
            username="ho_b",
            password="pw",
            email="b@barkol.ru",
            first_name="Борис",
            last_name="Второй",
        )
        self.push_url = reverse("customers_app:handoff_push_api")
        self.poll_url = reverse("customers_app:handoff_poll_api")
        self.ack_url = reverse("customers_app:handoff_ack_api")
        self.msg_url = reverse("customers_app:handoff_send_messenger_api")

    def test_push_poll_ack_and_user_isolation(self):
        self.client.force_login(self.user_a)
        r = self.client.post(
            self.push_url,
            data=json.dumps({"path": "/hrdepartment/provisions/10/", "title": "Положение о премировании"}),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        item_id = r.json()["item"]["id"]

        # Другой пользователь не видит чужой Handoff
        self.client.force_login(self.user_b)
        self.assertIsNone(self.client.get(self.poll_url).json()["item"])

        # Владелец видит и подтверждает
        self.client.force_login(self.user_a)
        poll_item = self.client.get(self.poll_url).json()["item"]
        self.assertEqual(poll_item["path"], "/hrdepartment/provisions/10/")
        self.assertEqual(poll_item["id"], item_id)

        self.client.post(self.ack_url, data=json.dumps({"id": item_id}), content_type="application/json")
        self.assertIsNone(self.client.get(self.poll_url).json()["item"])

    def test_blocks_open_redirect_paths(self):
        self.client.force_login(self.user_a)
        for bad in ("https://evil.com/phish", "//evil.com/x", "javascript:alert(1)", "/\r\nfoo"):
            r = self.client.post(
                self.push_url,
                data=json.dumps({"path": bad, "title": "bad"}),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 400, f"Path should be rejected: {bad!r}")

    @patch("max_app.services.max_service.UniversalMaxService.send_to_user_sync", return_value=(True, None))
    @patch("telegram_app.services.telegram_service.UniversalTelegramService.send_message_sync", return_value=(True, None))
    def test_send_messenger_fallback(self, mock_tg, mock_max):
        self.client.force_login(self.user_a)
        r = self.client.post(
            self.msg_url,
            data=json.dumps({"path": "/hrdepartment/provisions/10/", "title": "Положение о премировании"}),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d["ok"])
        self.assertTrue(d["telegram"]["sent"])
        self.assertTrue(d["max"]["sent"])
        self.assertEqual(mock_tg.call_args.kwargs["chat_id"], "100100")
        self.assertEqual(mock_max.call_args.kwargs["user_id"], "200200")

    def test_mobile_header_renders_handoff_button_and_script(self):
        self.client.force_login(self.user_a)
        resp = self.client.get(reverse("logistics_app:docflow_list"))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertIn("data-portal-handoff-push", html)
        self.assertIn("portal_handoff.js", html)
        self.assertIn("portalHandoffMobileModal", html)
