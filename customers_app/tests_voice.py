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

    def test_smart_command_search_finds_job_description_and_help(self):
        from hrdepartment_app.models import DocumentsJobDescription
        from customers_app.models import AccessLevel, Job
        from library_app.models import HelpTopic

        self.user.is_superuser = True
        self.user.is_staff = True
        self.user.save()

        acc, _ = AccessLevel.objects.get_or_create(id=5, defaults={"level": 5})
        job = Job.objects.create(name="Начальник отдела кадров")
        DocumentsJobDescription.objects.create(
            document_name="Должностная инструкция начальника отдела кадров",
            document_number="ДИ-01",
            document_job=job,
            access=acc,
            actuality=True,
        )
        HelpTopic.objects.create(title="Регистрация в мессенджерах", text="Подключение Telegram и MAX")

        self.client.force_login(self.user)
        search_url = reverse("customers_app:command_search_api")

        r_jd = self.client.get(search_url, {"q": "найди должностную инструкцию начальника отдела кадров"})
        self.assertEqual(r_jd.status_code, 200)
        jd_res = r_jd.json()["results"]
        self.assertTrue(any(item["type"] == "jobdescription" for item in jd_res), jd_res)
        self.assertEqual(jd_res[0]["type"], "jobdescription")

        r_help = self.client.get(search_url, {"q": "как подключить мессенджер"})
        self.assertEqual(r_help.status_code, 200)
        self.assertTrue(any(item["type"] == "help" for item in r_help.json()["results"]))

        # Проверяем парсер на склонения ("Тестова" -> "тестов")
        from customers_app.views_command_search import parse_smart_query
        self.assertEqual(parse_smart_query("найди телефон Тестова")["stems"], ["тестов"])
        self.assertEqual(
            parse_smart_query("найди должностную инструкцию начальника отдела кадров")["intents"],
            ["jobdescription"],
        )

    def test_smart_command_search_finds_provisions_and_respects_task_and_access_level(self):
        from django.contrib.auth.models import Permission
        from customers_app.models import AccessLevel
        from hrdepartment_app.models import Provisions
        from tasks_app.models import Task

        other = DataBaseUser.objects.create_user(
            username="other_task_user",
            password="pw",
            email="other@barkol.ru",
            first_name="Петр",
            last_name="Другой",
        )
        acc_secret, _ = AccessLevel.objects.get_or_create(id=1, defaults={"level": 1})
        acc_public, _ = AccessLevel.objects.get_or_create(id=5, defaults={"level": 5})

        self.user.user_access = acc_public
        self.user.user_permissions.add(Permission.objects.get(codename="view_provisions"))
        self.user.save()

        Provisions.objects.create(document_name="Положение о премировании", document_number="П-10", access=acc_public, actuality=True)
        Provisions.objects.create(document_name="Положение секретное о премировании", document_number="П-99", access=acc_secret, actuality=True)

        # Чужая задача не должна отображаться даже при совпадении
        Task.objects.create(user=other, responsible=other, title="Проверить премирование")
        Task.objects.create(user=self.user, responsible=self.user, title="Мое поручение премирование")

        self.client.force_login(self.user)
        resp = self.client.get(reverse("customers_app:command_search_api"), {"q": "найди положение о премировании"})
        self.assertEqual(resp.status_code, 200)
        results = resp.json()["results"]
        self.assertEqual(results[0]["type"], "provisions")
        titles = [r["title"] for r in results]
        self.assertIn("Положение о премировании", titles)
        self.assertNotIn("Положение секретное о премировании", titles)
        self.assertNotIn("Проверить премирование", titles)
        self.assertIn("Мое поручение премирование", titles)

    def test_smart_search_prefers_word_start_over_substring(self):
        from datetime import date
        from customers_app.models import AccessLevel, Job
        from hrdepartment_app.models import DocumentsJobDescription

        self.user.is_superuser = True
        self.user.is_staff = True
        self.user.save()

        acc, _ = AccessLevel.objects.get_or_create(id=5, defaults={"level": 5})
        job_driver = Job.objects.create(name="Водитель автомобиля")
        DocumentsJobDescription.objects.create(
            document_name="Должностная инструкция водителя автомобиля",
            document_number="ДИ-10",
            document_job=job_driver,
            document_date=date(2024, 1, 1),
            access=acc,
            actuality=True,
        )
        for i in range(6):
            job_other = Job.objects.create(name=f"Руководитель отдела {i}")
            DocumentsJobDescription.objects.create(
                document_name=f"Должностная инструкция руководителя отдела {i}",
                document_number=f"ДИ-{20 + i}",
                document_job=job_other,
                document_date=date(2026, 12, 1),
                access=acc,
                actuality=True,
            )
        job_clerk = Job.objects.create(name="Делопроизводитель")
        DocumentsJobDescription.objects.create(
            document_name="Должностная инструкция делопроизводителя",
            document_number="ДИ-30",
            document_job=job_clerk,
            document_date=date(2026, 12, 15),
            access=acc,
            actuality=True,
        )

        self.client.force_login(self.user)
        resp = self.client.get(
            reverse("customers_app:command_search_api"),
            {"q": "должностная инструкция водителя"},
        )
        self.assertEqual(resp.status_code, 200)
        results = resp.json()["results"]
        self.assertEqual(len(results), 1, results)
        self.assertEqual(results[0]["title"], "Должностная инструкция водителя автомобиля")

    def test_smart_command_search_finds_contracts_and_counteragent(self):
        from contracts_app.models import Contract
        from customers_app.models import AccessLevel, Counteragent

        self.user.is_superuser = True
        self.user.is_staff = True
        self.user.save()

        acc, _ = AccessLevel.objects.get_or_create(id=5, defaults={"level": 5})
        ca = Counteragent.objects.create(short_name="ПАО мегафон", full_name="Публичное акционерное общество мегафон", inn="7812014560")
        Contract.objects.create(
            contract_counteragent=ca,
            contract_number="МФ-2026/15",
            subject_contract="Услуги корпоративной связи",
            access=acc,
        )

        self.client.force_login(self.user)
        resp = self.client.get(
            reverse("customers_app:command_search_api"),
            {"q": "найти договора с контрагентом МегаФон"},
        )
        self.assertEqual(resp.status_code, 200)
        results = resp.json()["results"]
        self.assertTrue(any(r["type"] == "contract" for r in results), results)
        self.assertTrue(any(r["type"] == "counteragent" for r in results), results)
        self.assertEqual(results[0]["type"], "contract")
