# -*- coding: utf-8 -*-
"""Автотесты отправки поздравлений от имени Гендиректора в Telegram и MAX."""

from unittest.mock import MagicMock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from customers_app.models import DataBaseUser
from telegram_app.services.telegram_service import UniversalTelegramService


@override_settings(TELEGRAM_CHAT_ID="-1001234567890", MAX_CHAT_ID="-777777")
class DirectorGreetingTests(TestCase):
    def setUp(self):
        self.admin = DataBaseUser.objects.create_superuser(
            username="dg_admin",
            password="pw",
            email="admin@barkol.ru",
            first_name="Админ",
            last_name="Тестов",
            telegram_id="111222333",
            max_id="444555",
        )
        self.user = DataBaseUser.objects.create_user(
            username="dg_user",
            password="pw",
            email="user@barkol.ru",
            first_name="Иван",
            last_name="Сотрудник",
        )
        self.send_url = reverse("administration_app:director_greeting_send_api")
        self.ai_url = reverse("administration_app:director_greeting_ai_draft_api")

    def test_requires_superuser(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(self.send_url, {"holiday_title": "Тест"}).status_code, 403)
        self.assertEqual(self.client.post(self.ai_url, content_type="application/json", data="{}").status_code, 403)

    @patch("max_app.services.max_service.UniversalMaxService.send_photo_sync", return_value=(True, None))
    @patch("telegram_app.services.telegram_service.UniversalTelegramService.send_photo_sync", return_value=(True, None))
    def test_publish_card_to_both_channels(self, mock_tg_photo, mock_max_photo):
        self.client.force_login(self.admin)
        img = SimpleUploadedFile("ny.png", b"\x89PNG\r\n\x1a\nfake", content_type="image/png")
        resp = self.client.post(
            self.send_url,
            {
                "holiday_title": "С наступающим Новым годом!",
                "body_text": "Уважаемые коллеги!",
                "signature": "В.С. Бархотов",
                "send_telegram": "1",
                "send_max": "1",
                "test_only": "0",
                "card_image": img,
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["telegram"]["sent"])
        self.assertTrue(data["max"]["sent"])
        mock_tg_photo.assert_called_once()
        self.assertEqual(mock_tg_photo.call_args.kwargs["chat_id"], "-1001234567890")
        mock_max_photo.assert_called_once()
        self.assertEqual(mock_max_photo.call_args.kwargs["chat_id"], "-777777")

    @patch("max_app.services.max_service.UniversalMaxService.send_message_sync", return_value=(True, None))
    @patch("telegram_app.services.telegram_service.UniversalTelegramService.send_message_sync", return_value=(True, None))
    def test_test_only_sends_to_admin_dm(self, mock_tg_msg, mock_max_msg):
        self.client.force_login(self.admin)
        resp = self.client.post(
            self.send_url,
            {
                "holiday_title": "Тестовое поздравление",
                "body_text": "Проверка форматирования",
                "send_telegram": "1",
                "send_max": "1",
                "test_only": "1",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(mock_tg_msg.call_args.kwargs["chat_id"], "111222333")
        self.assertEqual(mock_max_msg.call_args.kwargs["user_id"], "444555")
        self.assertIsNone(mock_max_msg.call_args.kwargs["chat_id"])

    @patch("telegram_app.services.telegram_service.UniversalTelegramService.send_message_sync", return_value=(True, None))
    @patch("telegram_app.services.telegram_service.requests.post")
    @patch("telegram_app.services.telegram_service.UniversalTelegramService.get_token", return_value="tok")
    def test_telegram_send_photo_splits_long_caption(self, _tok, mock_post, mock_send_msg):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_post.return_value = mock_resp

        long_caption = "А" * 1200
        ok, err = UniversalTelegramService.send_photo_sync(
            chat_id="-100",
            photo_bytes=b"img",
            filename="card.png",
            caption=long_caption,
        )
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertNotIn("caption", mock_post.call_args.kwargs["data"])
        mock_send_msg.assert_called_once()
        self.assertEqual(mock_send_msg.call_args.kwargs["text"], long_caption)

    def test_portal_property_page_renders(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("administration_app:property_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("directorGreetingModal", resp.content.decode("utf-8"))
