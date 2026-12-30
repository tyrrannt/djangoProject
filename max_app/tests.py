# -*- coding: utf-8 -*-
"""Автотесты для корпоративного MAX-бота (max_app)."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from customers_app.models import DataBaseUser
from max_app.bot.dispatcher import (
    MaxBotDispatcher,
    bind_user_to_max,
    format_max_profile_text,
    get_user_by_max_id,
    toggle_max_notification,
    unlink_max_user,
)
from max_app.models import MaxChat
from max_app.services.binding_service import (
    build_binding_deep_link,
    generate_binding_token,
    verify_binding_token,
)
from max_app.services.max_service import UniversalMaxService


class UniversalMaxServiceTests(SimpleTestCase):
    """Проверка HTTP-клиента MAX без прокси и формата inline-клавиатуры."""

    def test_session_ignores_env_proxies(self):
        session = UniversalMaxService._new_session()
        try:
            self.assertFalse(session.trust_env)
        finally:
            session.close()

    def test_build_inline_keyboard_converts_callback_and_link(self):
        att = UniversalMaxService.build_inline_keyboard([
            [
                {"text": "Открыть", "callback_data": "tasks:tab:assigned:1"},
                {"text": "Портал", "url": "https://corp.barkol.ru"},
            ]
        ])
        self.assertEqual(att["type"], "inline_keyboard")
        row = att["payload"]["buttons"][0]
        self.assertEqual(row[0], {"type": "callback", "text": "Открыть", "payload": "tasks:tab:assigned:1"})
        self.assertEqual(row[1], {"type": "link", "text": "Портал", "url": "https://corp.barkol.ru"})

    @override_settings(MAX_BOT_TOKEN="secret-max-token", MAX_API_BASE_URL="https://platform-api.max.ru")
    @patch("max_app.services.max_service.UniversalMaxService._new_session")
    def test_send_message_sync_uses_authorization_header(self, mock_new_session):
        mock_resp = MagicMock(status_code=200, text="ok")
        mock_sess = MagicMock()
        mock_sess.__enter__.return_value = mock_sess
        mock_sess.post.return_value = mock_resp
        mock_new_session.return_value = mock_sess

        ok, err = UniversalMaxService.send_message_sync(
            user_id="12345",
            text="<b>Тест</b>",
            buttons=[[{"text": "OK", "payload": "ok"}]],
        )
        self.assertTrue(ok)
        self.assertIsNone(err)
        _, kwargs = mock_sess.post.call_args
        self.assertEqual(kwargs["headers"]["Authorization"], "secret-max-token")
        self.assertEqual(kwargs["params"], {"user_id": "12345"})
        self.assertEqual(kwargs["json"]["format"], "html")
        self.assertEqual(kwargs["json"]["attachments"][0]["type"], "inline_keyboard")


class MaxBindingAndSignalTests(TestCase):
    """Проверка токенов привязки, API, отвязки и сигнала деактивации сотрудника."""

    def setUp(self):
        cache.clear()
        self.user = DataBaseUser.objects.create_user(
            username="max_test_user",
            password="test-password-123",
            first_name="Иван",
            last_name="Иванов",
            ref_key="11111111-2222-3333-4444-555555555555",
            is_active=True,
        )

    def test_binding_token_one_time_use(self):
        token = generate_binding_token(self.user.pk)
        self.assertTrue(token.startswith("maxlink_"))
        self.assertEqual(verify_binding_token(token), self.user.pk)
        # Повторное использование должно быть запрещено
        self.assertIsNone(verify_binding_token(token))
        # Подделка подписи отклоняется
        self.assertIsNone(verify_binding_token(token[:-1] + ("0" if token[-1] != "0" else "1")))

    @override_settings(MAX_BOT_USERNAME="barkol_test_bot")
    def test_build_deep_link_and_api(self):
        url, username = build_binding_deep_link(self.user.pk)
        self.assertEqual(username, "barkol_test_bot")
        self.assertTrue(url.startswith("https://max.ru/barkol_test_bot?start=maxlink_"))

        client = Client()
        client.force_login(self.user)
        resp = client.post(reverse("max_app:max_binding_create_api"))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertIn("<svg", data["qr_svg"])

        bind_user_to_max(self.user, "998877", chat_id="554433")
        self.user.refresh_from_db()
        self.assertEqual(self.user.max_id, "998877")
        self.assertTrue(MaxChat.objects.filter(max_user_id="998877", is_active=True).exists())

        resp_unlink = client.post(reverse("max_app:max_binding_unlink_api"))
        self.assertEqual(resp_unlink.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.max_id, "")
        self.assertFalse(MaxChat.objects.get(max_user_id="998877").is_active)

    @override_settings(MAX_BOT_USERNAME="")
    def test_binding_api_requires_username(self):
        client = Client()
        client.force_login(self.user)
        resp = client.post(reverse("max_app:max_binding_create_api"))
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.json()["ok"])

    def test_deactivate_user_clears_max_id_and_chat(self):
        bind_user_to_max(self.user, "777001", chat_id="777002")
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        self.user.refresh_from_db()
        self.assertEqual(self.user.max_id, "")
        self.assertFalse(MaxChat.objects.get(max_user_id="777001").is_active)
        self.assertIsNone(get_user_by_max_id("777001"))

    @override_settings(MAX_BOT_TOKEN="test-token")
    def test_notification_toggles(self):
        bind_user_to_max(self.user, "333111", chat_id="333222")
        chat = toggle_max_notification("333111", "tasks")
        self.assertFalse(chat.notify_tasks)
        self.assertTrue(chat.notify_memos)
        ok, _, _ = UniversalMaxService.is_max_notifications_enabled(self.user, "tasks")
        self.assertFalse(ok)
        ok_memos, uid, cid = UniversalMaxService.is_max_notifications_enabled(self.user, "memos")
        self.assertTrue(ok_memos)
        self.assertEqual(uid, "333111")
        self.assertEqual(cid, "333222")


class MaxBotDispatcherTests(TransactionTestCase):
    """Проверка основных сценариев диспетчера Long Polling."""

    def setUp(self):
        cache.clear()
        self.user = DataBaseUser.objects.create_user(
            username="max_disp_user",
            password="test-password-123",
            first_name="Анна",
            last_name="Петрова",
            ref_key="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            is_active=True,
        )
        self.mock_client = AsyncMock()
        self.dispatcher = MaxBotDispatcher(self.mock_client)

    def test_bot_started_binds_via_deep_link(self):
        token = generate_binding_token(self.user.pk)
        asyncio.run(
            self.dispatcher.handle_update({
                "update_type": "bot_started",
                "chat_id": 100200,
                "user": {"user_id": 500600},
                "payload": token,
            })
        )
        self.user.refresh_from_db()
        self.assertEqual(self.user.max_id, "500600")
        self.mock_client.send_message.assert_awaited()
        call_kwargs = self.mock_client.send_message.call_args.kwargs
        self.assertIn("успешно привязан", call_kwargs["text"])

    def test_uin_fallback_binding(self):
        asyncio.run(
            self.dispatcher.handle_update({
                "update_type": "message_created",
                "message": {
                    "sender": {"user_id": 888999, "is_bot": False},
                    "recipient": {"chat_id": 111222},
                    "body": {"text": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"},
                },
            })
        )
        self.user.refresh_from_db()
        self.assertEqual(self.user.max_id, "888999")

    def test_profile_callback_and_ai_close(self):
        bind_user_to_max(self.user, "444555", chat_id="666777")
        text = format_max_profile_text(self.user, "444555")
        self.assertIn("444555", text)

        asyncio.run(
            self.dispatcher.handle_update({
                "update_type": "message_callback",
                "callback": {
                    "callback_id": "cb-1",
                    "payload": "profile:main",
                    "user": {"user_id": 444555},
                },
                "message": {
                    "recipient": {"chat_id": 666777},
                    "body": {"mid": "mid-1"},
                },
            })
        )
        self.mock_client.answer_callback.assert_awaited()
        self.assertIn("Профиль сотрудника", self.mock_client.answer_callback.call_args.kwargs["text"])

        asyncio.run(
            self.dispatcher.handle_update({
                "update_type": "message_callback",
                "callback": {
                    "callback_id": "cb-2",
                    "payload": "ai:close",
                    "user": {"user_id": 444555},
                },
                "message": {
                    "recipient": {"chat_id": 666777},
                    "body": {"mid": "mid-2"},
                },
            })
        )
        self.mock_client.delete_message.assert_awaited_once_with("mid-2")

    def test_unlink_max_user(self):
        bind_user_to_max(self.user, "121212", chat_id="343434")
        self.assertTrue(unlink_max_user("121212"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.max_id, "")

    def test_plain_maxlink_and_uppercase_uin_binding(self):
        token = generate_binding_token(self.user.pk)
        asyncio.run(
            self.dispatcher.handle_update({
                "update_type": "message_created",
                "message": {
                    "sender": {"user_id": 777111, "is_bot": False},
                    "recipient": {"chat_id": 777222},
                    "body": {"text": token},
                },
            })
        )
        self.user.refresh_from_db()
        self.assertEqual(self.user.max_id, "777111")

        # Сброс и проверка УИН в верхнем регистре
        unlink_max_user("777111")
        asyncio.run(
            self.dispatcher.handle_update({
                "update_type": "message_created",
                "message": {
                    "sender": {"user_id": 777333, "is_bot": False},
                    "recipient": {"chat_id": 777444},
                    "body": {"text": "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE"},
                },
            })
        )
        self.user.refresh_from_db()
        self.assertEqual(self.user.max_id, "777333")

    def test_set_my_commands_calls_patch_endpoint(self):
        from max_app.bot.client import MaxBotClient
        from max_app.bot.dispatcher import BOT_COMMANDS

        client = MaxBotClient(token="tok", base_url="https://platform-api.max.ru")
        client._request = AsyncMock(return_value={"success": True})
        res = asyncio.run(client.set_my_commands(BOT_COMMANDS))
        self.assertEqual(res, {"success": True})
        client._request.assert_awaited_once_with(
            "PATCH", "/me/commands", json_body={"commands": BOT_COMMANDS}, timeout=15
        )

    def test_all_sections_callbacks_and_contacts_search(self):
        bind_user_to_max(self.user, "555111", chat_id="555222")

        async def _run():
            # Поиск контактов (FSM -> ввод фамилии)
            await self.dispatcher.handle_update({
                "update_type": "message_callback",
                "callback": {"callback_id": "cb-s1", "payload": "contacts:search", "user": {"user_id": 555111}},
                "message": {"recipient": {"chat_id": 555222}, "body": {"mid": "m-s1"}},
            })
            await self.dispatcher.handle_update({
                "update_type": "message_created",
                "message": {
                    "sender": {"user_id": 555111, "is_bot": False},
                    "recipient": {"chat_id": 555222},
                    "body": {"text": "Петрова"},
                },
            })
            # Все основные разделы
            for idx, payload in enumerate([
                "tasks:tab:assigned:1",
                "memos:open",
                "memo_arch:years",
                "bday:today:1",
                "flight:menu",
                "flight:tab:assign:1",
            ], start=1):
                await self.dispatcher.handle_update({
                    "update_type": "message_callback",
                    "callback": {"callback_id": f"cb-sec-{idx}", "payload": payload, "user": {"user_id": 555111}},
                    "message": {"recipient": {"chat_id": 555222}, "body": {"mid": f"m-sec-{idx}"}},
                })

        asyncio.run(_run())
        self.assertTrue(self.mock_client.send_message.await_count >= 1)
        self.assertTrue(self.mock_client.answer_callback.await_count >= 7)
        # Убеждаемся, что ответ поиска контактов действительно отправлен
        search_texts = [
            str(c.kwargs.get("text") or "")
            for c in self.mock_client.send_message.await_args_list
        ]
        self.assertTrue(any("Поиск" in t for t in search_texts), search_texts)

    def test_keyboards_and_birthdays_pagination_counts(self):
        import datetime
        from max_app.bot import keyboards as kb

        div_rows = kb.contacts_divisions_kb(
            [{"id": 10, "name": "Бухгалтерия", "emp_count": 5}], 1, 1
        )
        self.assertEqual(div_rows[0][0]["text"], "Бухгалтерия (5)")

        emp_rows = kb.contacts_list_kb(
            [{"id": 20, "short_name": "Иванов И.И.", "internal_phone": "123"}],
            "div_10_1",
            "contacts:div:10",
            1,
            1,
        )
        self.assertEqual(emp_rows[0][0]["text"], "👤 Иванов И.И. - вн. 123")

        today = datetime.date.today()
        DataBaseUser.objects.create_user(
            username="bday_user_1", password="p", first_name="Олег", last_name="Один",
            birthday=datetime.date(1990, today.month, today.day), is_active=True,
        )
        DataBaseUser.objects.create_user(
            username="bday_user_2", password="p", first_name="Мария", last_name="Два",
            birthday=datetime.date(1992, today.month, today.day), is_active=True,
        )
        bind_user_to_max(self.user, "666111", chat_id="666222")
        asyncio.run(self.dispatcher.handle_update({
            "update_type": "message_callback",
            "callback": {"callback_id": "cb-bd", "payload": "bday:today:1", "user": {"user_id": 666111}},
            "message": {"recipient": {"chat_id": 666222}, "body": {"mid": "m-bd"}},
        }))
        bday_text = self.mock_client.answer_callback.call_args.kwargs["text"]
        self.assertIn("Всего: <b>2</b>", bday_text)

    @override_settings(
        MAX_BOT_TOKEN="tok-max",
        MAX_CHAT_ID="-700123",
        MAX_API_BASE_URL="https://platform-api.max.ru",
        MAX_CHANNEL_INVITE_URL="https://max.ru/join/test-channel",
    )
    def test_channel_buttons_and_invite_url(self):
        from max_app.bot import keyboards as kb

        self.assertEqual(
            UniversalMaxService.get_channel_invite_url_sync(),
            "https://max.ru/join/test-channel",
        )
        menu = kb.main_menu_kb("https://max.ru/join/test-channel")
        self.assertEqual(menu[-1][0]["text"], "📢 Канал БАРКОЛ")
        self.assertEqual(menu[-1][0]["url"], "https://max.ru/join/test-channel")

        prof = kb.profile_kb("https://max.ru/join/test-channel")
        self.assertEqual(prof[0][0]["text"], "📢 Канал БАРКОЛ")

    @override_settings(
        MAX_BOT_TOKEN="tok-max",
        MAX_CHAT_ID="-700123",
        MAX_API_BASE_URL="https://platform-api.max.ru",
        TELEGRAM_CHAT_ID="-100999888",
    )
    @patch("max_app.services.max_service.UniversalMaxService._new_session")
    @patch("telegram_app.services.telegram_service.UniversalTelegramService.ban_chat_member_sync", return_value=(True, None))
    def test_deactivation_bans_in_max_and_telegram_channels(self, mock_tg_ban, mock_new_session):
        mock_resp = MagicMock(status_code=200, text="ok")
        mock_sess = MagicMock()
        mock_sess.__enter__.return_value = mock_sess
        mock_sess.delete.return_value = mock_resp
        mock_new_session.return_value = mock_sess

        self.user.max_id = "445566"
        self.user.telegram_id = "998877"
        self.user.save(update_fields=["max_id", "telegram_id"])

        self.user.is_active = False
        self.user.save(update_fields=["is_active"])

        # Проверка вызова DELETE /chats/-700123/members?user_id=445566&block=true
        self.assertTrue(mock_sess.delete.called)
        args, kwargs = mock_sess.delete.call_args
        self.assertIn("/chats/-700123/members", args[0])
        self.assertEqual(kwargs["params"], {"user_id": "445566", "block": "true"})
        self.assertEqual(kwargs["headers"]["Authorization"], "tok-max")

        # Проверка вызова Telegram banChatMember
        mock_tg_ban.assert_called_once_with("-100999888", "998877")

    def test_call_maybe_async_recovers_from_mysql_lost_connection(self):
        from django.db import OperationalError
        from max_app.bot.dispatcher import _call_maybe_async

        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                raise OperationalError(2013, "Lost connection to MySQL server during query")
            return "ok"

        with patch("max_app.bot.dispatcher.connections.close_all") as mock_close_all:
            res = asyncio.run(_call_maybe_async(flaky))

        self.assertEqual(res, "ok")
        self.assertEqual(calls["n"], 2)
        mock_close_all.assert_called_once()

    def test_request_contact_keyboard_and_phone_helpers(self):
        from max_app.bot import keyboards as kb
        from max_app.bot.dispatcher import (
            extract_phone_from_contact_attachment,
            normalize_phone_10,
        )

        att = UniversalMaxService.build_inline_keyboard(kb.unauth_bind_kb())
        first_btn = att["payload"]["buttons"][0][0]
        self.assertEqual(first_btn["type"], "request_contact")
        self.assertIn("номеру телефона", first_btn["text"])

        self.assertEqual(normalize_phone_10("+7 (916) 123-45-67"), "9161234567")
        self.assertEqual(normalize_phone_10("89161234567"), "9161234567")
        self.assertEqual(normalize_phone_10("12345"), "")

        vcf = "BEGIN:VCARD\r\nVERSION:3.0\r\nTEL;TYPE=cell:79161234567\r\nFN:Иван\r\nEND:VCARD\r\n"
        self.assertEqual(extract_phone_from_contact_attachment({"vcf_info": vcf}), "79161234567")
        self.assertEqual(extract_phone_from_contact_attachment({"phone": "+79990001122"}), "+79990001122")

    def test_contact_binding_personal_foreign_ambiguous_not_found(self):
        self.user.personal_phone = "+7 (916) 123-45-67"
        self.user.save(update_fields=["personal_phone"])

        # 1. Чужой контакт отклоняется
        asyncio.run(self.dispatcher.handle_update({
            "update_type": "message_created",
            "message": {
                "sender": {"user_id": 900001, "is_bot": False},
                "recipient": {"chat_id": 900011},
                "body": {
                    "attachments": [{
                        "type": "contact",
                        "payload": {
                            "vcf_info": "BEGIN:VCARD\r\nTEL;TYPE=cell:89161234567\r\nEND:VCARD\r\n",
                            "max_info": {"user_id": 123456},
                        },
                    }]
                },
            },
        }))
        self.user.refresh_from_db()
        self.assertEqual(self.user.max_id, "")
        self.assertIn("чужой контакт", self.mock_client.send_message.call_args.kwargs["text"])

        # 2. Свой контакт привязывает по personal_phone (разные форматы)
        asyncio.run(self.dispatcher.handle_update({
            "update_type": "message_created",
            "message": {
                "sender": {"user_id": 900001, "is_bot": False},
                "recipient": {"chat_id": 900011},
                "body": {
                    "attachments": [{
                        "type": "contact",
                        "payload": {
                            "vcf_info": "BEGIN:VCARD\r\nTEL;TYPE=cell:89161234567\r\nEND:VCARD\r\n",
                            "max_info": {"user_id": 900001},
                        },
                    }]
                },
            },
        }))
        self.user.refresh_from_db()
        self.assertEqual(self.user.max_id, "900001")
        self.assertIn("личному номеру телефона", self.mock_client.send_message.call_args.kwargs["text"])

        # 3. Не найденный номер
        unlink_max_user("900001")
        asyncio.run(self.dispatcher.handle_update({
            "update_type": "message_created",
            "message": {
                "sender": {"user_id": 900002, "is_bot": False},
                "recipient": {"chat_id": 900022},
                "body": {
                    "attachments": [{
                        "type": "contact",
                        "payload": {"vcf_info": "BEGIN:VCARD\r\nTEL;TYPE=cell:+79000000000\r\nEND:VCARD\r\n"},
                    }]
                },
            },
        }))
        self.assertIn("не найден", self.mock_client.send_message.call_args.kwargs["text"])

        # 4. Дубликат номера у двух сотрудников
        DataBaseUser.objects.create_user(
            username="dup_phone_user", password="p", first_name="Дубль", last_name="Тестов",
            personal_phone="89161234567", is_active=True
        )
        asyncio.run(self.dispatcher.handle_update({
            "update_type": "message_created",
            "message": {
                "sender": {"user_id": 900003, "is_bot": False},
                "recipient": {"chat_id": 900033},
                "body": {
                    "attachments": [{
                        "type": "contact",
                        "payload": {"vcf_info": "BEGIN:VCARD\r\nTEL;TYPE=cell:+79161234567\r\nEND:VCARD\r\n"},
                    }]
                },
            },
        }))
        self.assertIn("нескольких сотрудников", self.mock_client.send_message.call_args.kwargs["text"])

    def test_find_active_user_by_phone_prefers_work_phone(self):
        from max_app.bot.dispatcher import find_active_user_by_phone

        u_personal = DataBaseUser.objects.create_user(
            username="u_personal_only", password="p", first_name="Личный", last_name="Тестов",
            personal_phone="89112223344", is_active=True
        )
        u_work = DataBaseUser.objects.create_user(
            username="u_work_priority", password="p", first_name="Рабочий", last_name="Тестов",
            personal_phone="89990000000", is_active=True
        )
        u_personal.work_phone = ""
        u_work.work_phone = "+7 (911) 222-33-44"

        with patch("max_app.bot.dispatcher.DataBaseUser.objects.filter") as mock_filter:
            mock_qs = MagicMock()
            mock_qs.select_related.return_value = [u_personal, u_work]
            mock_filter.return_value = mock_qs
            matched, status = find_active_user_by_phone("+79112223344")

        self.assertEqual(status, "ok_work")
        self.assertEqual(matched.pk, u_work.pk)
