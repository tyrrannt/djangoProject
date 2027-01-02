# -*- coding: utf-8 -*-
"""Автотесты локального голосового ввода (Whisper через БАРКОЛ AI)."""

from unittest.mock import MagicMock, patch

import requests
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from customers_app.models import DataBaseUser


class VoiceTranscribeApiTests(TestCase):
    def setUp(self):
        self.user = DataBaseUser.objects.create_user(
            username="voice_user",
            password="pw",
            email="voice@barkol.ru",
            first_name="Иван",
            last_name="Тестов",
        )
        self.url = reverse("customers_app:voice_transcribe_api")

    def test_requires_login(self):
        resp = self.client.post(self.url)
        self.assertIn(resp.status_code, (302, 403))

    def test_missing_audio_returns_400(self):
        self.client.force_login(self.user)
        resp = self.client.post(self.url, {"mode": "search"})
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.json()["ok"])

    def test_unsupported_format_returns_400(self):
        self.client.force_login(self.user)
        bad = SimpleUploadedFile("virus.exe", b"MZ", content_type="application/octet-stream")
        resp = self.client.post(self.url, {"audio": bad, "mode": "search"})
        self.assertEqual(resp.status_code, 400)

    @patch("customers_app.views_voice.requests.post")
    def test_search_mode_strips_trailing_punctuation(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"text": "Шакиров Виталий."}
        mock_post.return_value = mock_resp

        self.client.force_login(self.user)
        audio = SimpleUploadedFile("voice.webm", b"fake-webm-audio", content_type="audio/webm")
        resp = self.client.post(self.url, {"audio": audio, "mode": "search"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["text"], "Шакиров Виталий")
        self.assertEqual(mock_post.call_args.kwargs["data"]["language"], "ru")
        self.assertEqual(mock_post.call_args.kwargs["data"]["summarize"], "false")
        self.assertEqual(mock_post.call_args.kwargs["data"]["diarize"], "false")

    @patch("customers_app.views_voice.requests.post")
    def test_email_mode_keeps_punctuation(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"text": "Добрый день! Прошу подтвердить заявку."}
        mock_post.return_value = mock_resp

        self.client.force_login(self.user)
        audio = SimpleUploadedFile("voice.ogg", b"fake-ogg-audio", content_type="audio/ogg")
        resp = self.client.post(self.url, {"audio": audio, "mode": "email"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["text"], "Добрый день! Прошу подтвердить заявку.")

    @patch("customers_app.views_voice.requests.post", side_effect=requests.ConnectionError("down"))
    def test_ai_offline_returns_503(self, _mock_post):
        self.client.force_login(self.user)
        audio = SimpleUploadedFile("voice.webm", b"fake", content_type="audio/webm")
        resp = self.client.post(self.url, {"audio": audio, "mode": "search"})
        self.assertEqual(resp.status_code, 503)
        self.assertFalse(resp.json()["ok"])

    def test_command_palette_renders_voice_controls(self):
        self.client.force_login(self.user)
        resp = self.client.get(reverse("logistics_app:docflow_list"))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertIn("btn-cmd-voice", html)
        self.assertIn("cmd-voice-auto-search", html)
        self.assertIn("voice_input.js", html)
        self.assertIn("/users/api/voice/transcribe/", html)
