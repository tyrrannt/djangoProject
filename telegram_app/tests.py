# -*- coding: utf-8 -*-
"""Модульные тесты для приложения telegram_app и сервиса UniversalTelegramService."""

from unittest.mock import MagicMock, patch
from django.test import SimpleTestCase, override_settings

from telegram_app.services.telegram_service import UniversalTelegramService
from telegram_app.tasks import send_universal_telegram_task, send_universal_telegram_document_task


class UniversalTelegramServiceTests(SimpleTestCase):
    """Набор тестов для проверки универсального сервиса Telegram."""

    def test_build_inline_keyboard(self):
        """Проверяет корректное формирование структуры InlineKeyboardMarkup."""
        rows = [
            [
                {"text": "✅ Согласовать", "callback_data": "bpmemo_approve:1"},
                {"text": "❌ Отклонить", "callback_data": "bpmemo_reject:1"},
            ],
            [
                {"text": "📄 Открыть", "url": "https://corp.barkol.ru/hr/bpmemo/1/update/"},
            ],
        ]
        result = UniversalTelegramService.build_inline_keyboard(rows)
        self.assertIn("inline_keyboard", result)
        self.assertEqual(len(result["inline_keyboard"]), 2)
        self.assertEqual(result["inline_keyboard"][0][0]["text"], "✅ Согласовать")
        self.assertEqual(result["inline_keyboard"][1][0]["url"], "https://corp.barkol.ru/hr/bpmemo/1/update/")

    @override_settings(TELEGRAM_PROXY="http://127.0.0.1:8118")
    @patch.object(UniversalTelegramService, "is_proxy_alive", return_value=True)
    def test_get_proxies_configured(self, mock_alive):
        """Проверяет получение конфигурации прокси при установленном и доступном TELEGRAM_PROXY."""
        proxies = UniversalTelegramService.get_proxies()
        self.assertIsNotNone(proxies)
        self.assertEqual(proxies.get("http"), "http://127.0.0.1:8118")
        self.assertEqual(proxies.get("https"), "http://127.0.0.1:8118")

    @override_settings(TELEGRAM_PROXY="http://127.0.0.1:8118")
    @patch.object(UniversalTelegramService, "is_proxy_alive", return_value=False)
    def test_get_proxies_unreachable_fallback(self, mock_alive):
        """Проверяет автоматический переход на прямое соединение (None), если прокси недоступен."""
        proxies = UniversalTelegramService.get_proxies()
        self.assertIsNone(proxies)

    @override_settings(TELEGRAM_PROXY="", WEATHER_PROXY="")
    def test_get_proxies_empty(self):
        """Проверяет возврат None при отсутствии настроек прокси."""
        proxies = UniversalTelegramService.get_proxies()
        self.assertIsNone(proxies)

    @override_settings(TELEGRAM_TOKEN="test_token_123")
    @patch("requests.post")
    def test_send_message_sync_success(self, mock_post):
        """Проверяет успешную синхронную отправку сообщения через Telegram API."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_post.return_value = mock_resp

        success, err = UniversalTelegramService.send_message_sync(
            chat_id="123456789",
            text="Тестовое уведомление",
        )
        self.assertTrue(success)
        self.assertIsNone(err)
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        self.assertEqual(kwargs["json"]["chat_id"], "123456789")
        self.assertEqual(kwargs["json"]["text"], "Тестовое уведомление")

    @override_settings(TELEGRAM_TOKEN="test_token_123")
    @patch("requests.post")
    def test_send_message_sync_api_error(self, mock_post):
        """Проверяет обработку ошибки API (HTTP 400)."""
        mock_resp = MagicMock()
        mock_resp.status_code = 400
        mock_resp.text = '{"error": "Chat not found"}'
        mock_post.return_value = mock_resp

        success, err = UniversalTelegramService.send_message_sync(
            chat_id="00000",
            text="Ошибка",
        )
        self.assertFalse(success)
        self.assertIn("HTTP 400", err)

    @patch("telegram_app.tasks.send_universal_telegram_task.delay")
    def test_send_message_async(self, mock_delay):
        """Проверяет асинхронную постановку задачи в очередь Celery."""
        result = UniversalTelegramService.send_message_async(
            chat_id="987654",
            text="Асинхронный тест",
        )
        self.assertTrue(result)
        mock_delay.assert_called_once_with(
            chat_id="987654",
            text="Асинхронный тест",
            parse_mode="HTML",
            reply_markup=None,
            disable_web_page_preview=False,
        )

    def test_send_message_async_empty_chat_id(self):
        """Проверяет возврат False при пустом chat_id."""
        result = UniversalTelegramService.send_message_async(
            chat_id="",
            text="Тест",
        )
        self.assertFalse(result)

    @override_settings(TELEGRAM_TOKEN="test_token_123")
    @patch("telegram_app.services.telegram_service.UniversalTelegramService.send_message_sync")
    def test_send_universal_telegram_task_execution(self, mock_send_sync):
        """Проверяет исполнение Celery-задачи отправки."""
        mock_send_sync.return_value = (True, None)

        res = send_universal_telegram_task(
            chat_id="112233",
            text="Тест через Celery задачу",
        )
        self.assertTrue(res)
        mock_send_sync.assert_called_once()


from django.contrib.auth.models import Permission
from django.test import TestCase
from customers_app.models import DataBaseUser, DataBaseUserWorkProfile, Division, Job
from tasks_app.models import Task, TaskStatus
from telegram_app.models import ChatID
from telegram_app.bot.keyboards import (
    get_main_menu,
    get_tasks_filter_keyboard,
    get_task_card_keyboard,
    get_profile_keyboard,
    get_notifications_keyboard,
    get_unlink_confirm_keyboard,
    get_help_keyboard,
    get_contacts_menu_keyboard,
    get_contact_card_keyboard,
    get_birthdays_keyboard,
    get_memos_list_keyboard,
    get_memo_card_keyboard,
    get_flight_menu_keyboard,
    get_flight_weather_card_keyboard,
    get_ai_voice_result_keyboard,
    get_ai_task_confirm_keyboard,
    get_ai_photo_mode_keyboard,
)
from telegram_app.bot.handlers.birthdays_router import (
    fetch_birthdays_data,
    format_birthdays_text,
)
from telegram_app.bot.handlers.contacts_router import (
    can_view_personal_contacts,
    fetch_contact_card_data,
    format_contact_card_text,
    search_contacts_data,
)
from telegram_app.bot.handlers.flight_router import (
    can_view_flight_mpd_overview,
    fetch_mpd_overview_data,
    fetch_mpds_overview_list,
    fetch_my_assignments_data,
    fetch_my_checks_data,
    fetch_weather_by_icao_data,
    format_mpd_overview_text,
    format_weather_text,
)
from telegram_app.bot.handlers.memos_router import (
    fetch_memo_card_data,
    fetch_memos_page_data,
    format_memo_card_text,
)
from telegram_app.bot.handlers.settings_router import (
    toggle_chat_notification,
    unlink_user_account,
    format_profile_text,
)
from telegram_app.bot.handlers.tasks_router import (
    fetch_tasks_page_data,
    fetch_task_details_data,
    execute_task_action,
)


class TelegramBotKeyboardsTestCase(SimpleTestCase):
    """Тестирование генерации клавиатур Telegram-бота."""

    def test_get_main_menu_authenticated(self):
        """Проверяет структуру рабочего меню для авторизованного сотрудника."""
        kb = get_main_menu(is_authenticated=True)
        self.assertTrue(kb.is_persistent)
        self.assertEqual(len(kb.keyboard), 3)
        self.assertEqual(kb.keyboard[0][0].text, "📋 Мои задачи")
        self.assertEqual(kb.keyboard[0][1].text, "📑 Служебные записки")
        self.assertEqual(kb.keyboard[2][1].text, "⚙️ Профиль")

    def test_get_main_menu_unauthenticated(self):
        """Проверяет структуру гостевого меню для неавторизованного пользователя."""
        kb = get_main_menu(is_authenticated=False)
        self.assertTrue(kb.is_persistent)
        self.assertEqual(len(kb.keyboard), 1)
        self.assertEqual(kb.keyboard[0][0].text, "🔐 Привязать аккаунт")
        self.assertEqual(kb.keyboard[0][1].text, "ℹ️ Справка и помощь")

    def test_get_tasks_filter_keyboard(self):
        """Проверяет генерацию инлайн-вкладок и кнопок задач."""
        tasks_list = [{"id": 101, "title": "Подготовить отчет", "badge": "🔵"}]
        kb = get_tasks_filter_keyboard(active_tab="assigned", page=1, total_pages=2, tasks_list=tasks_list)
        # Вкладки (1 ряд) + задачи (1 ряд) + пагинация (1 ряд) + обновить (1 ряд)
        self.assertEqual(len(kb.inline_keyboard), 4)
        self.assertIn("📥 Мне", kb.inline_keyboard[0][0].text)
        self.assertIn("#101", kb.inline_keyboard[1][0].text)
        self.assertEqual(kb.inline_keyboard[1][0].callback_data, "task_view:101:assigned:1")

    def test_get_task_card_keyboard(self):
        """Проверяет генерацию кнопок карточки задачи."""
        kb = get_task_card_keyboard(
            task_id=42,
            can_accept=True,
            can_complete=True,
            absolute_url="/tasks/42/",
            back_tab="assigned",
            back_page=1,
        )
        self.assertEqual(kb.inline_keyboard[0][0].text, "▶️ В работу")
        self.assertEqual(kb.inline_keyboard[0][1].text, "✅ Завершить")
        self.assertEqual(kb.inline_keyboard[1][0].text, "🔗 Открыть на портале")
        self.assertEqual(kb.inline_keyboard[2][0].text, "⬅️ Назад к списку задач")

    def test_get_profile_keyboard(self):
        """Проверяет генерацию кнопок личного кабинета."""
        kb_auth = get_profile_keyboard(is_authenticated=True)
        self.assertEqual(len(kb_auth.inline_keyboard), 4)
        self.assertEqual(kb_auth.inline_keyboard[0][0].text, "🔔 Настройка уведомлений")

        kb_guest = get_profile_keyboard(is_authenticated=False)
        self.assertEqual(len(kb_guest.inline_keyboard), 2)
        self.assertEqual(kb_guest.inline_keyboard[0][0].text, "🔑 Привязать аккаунт (УИН)")

    def test_get_notifications_keyboard(self):
        """Проверяет генерацию матрицы уведомлений."""
        class DummyChat:
            notify_tasks = True
            notify_memos = False
            notify_birthdays = True
            notify_emails = True
            notify_flights = False

        kb = get_notifications_keyboard(DummyChat())
        self.assertEqual(len(kb.inline_keyboard), 4)
        self.assertIn("🟢 Вкл", kb.inline_keyboard[0][0].text)
        self.assertIn("⚪ Откл", kb.inline_keyboard[0][1].text)

    def test_get_contacts_menu_keyboard(self):
        """Проверяет стартовую клавиатуру справочника коллег."""
        kb = get_contacts_menu_keyboard()
        self.assertEqual(len(kb.inline_keyboard), 1)
        self.assertEqual(kb.inline_keyboard[0][0].callback_data, "contacts_divs:1")
        self.assertEqual(kb.inline_keyboard[0][1].callback_data, "contacts_search_prompt")

    def test_get_contact_card_keyboard(self):
        """Проверяет отображение ссылки на портал в карточке контакта по правам."""
        kb_limited = get_contact_card_keyboard(user_id=5, can_view_portal=False, portal_url="")
        self.assertEqual(len(kb_limited.inline_keyboard), 1)

        kb_full = get_contact_card_keyboard(
            user_id=5,
            can_view_portal=True,
            portal_url="https://corp.barkol.ru/users/staff/5/",
            back_callback="contacts_div:2:1",
        )
        self.assertEqual(len(kb_full.inline_keyboard), 3)
        self.assertEqual(kb_full.inline_keyboard[0][0].url, "https://corp.barkol.ru/users/staff/5/")
        self.assertEqual(kb_full.inline_keyboard[2][0].callback_data, "contacts_div:2:1")

    def test_get_birthdays_keyboard(self):
        """Проверяет генерацию вкладок и пагинации календаря дней рождения."""
        kb = get_birthdays_keyboard(active_tab="week", page=2, total_pages=3)
        self.assertEqual(len(kb.inline_keyboard), 3)
        self.assertIn("👉", kb.inline_keyboard[0][1].text)
        self.assertEqual(kb.inline_keyboard[1][0].callback_data, "bday_tab:week:1")
        self.assertEqual(kb.inline_keyboard[1][2].callback_data, "bday_tab:week:3")

    def test_get_memos_list_keyboard(self):
        """Проверяет вкладки и список кнопок реестра служебных записок."""
        memos = [{"id": 77, "label": "Иванов (26.12)", "badge": "⏳"}]
        kb_emp = get_memos_list_keyboard(
            active_tab="mine", page=1, total_pages=1, memos_list=memos, show_approval_tab=False
        )
        self.assertEqual(len(kb_emp.inline_keyboard[0]), 2)
        self.assertEqual(kb_emp.inline_keyboard[1][0].callback_data, "memo_view:77:mine:1")

        kb_boss = get_memos_list_keyboard(
            active_tab="approval", page=1, total_pages=2, memos_list=memos, show_approval_tab=True
        )
        self.assertEqual(len(kb_boss.inline_keyboard[0]), 3)
        self.assertIn("👉", kb_boss.inline_keyboard[0][0].text)

    def test_get_memo_card_keyboard(self):
        """Проверяет отображение кнопок согласования в карточке СЗ."""
        kb_ro = get_memo_card_keyboard(
            process_id=12,
            can_approve=False,
            portal_url="https://corp.barkol.ru/hr/bpmemo/12/update/",
            back_tab="mine",
            back_page=1,
        )
        self.assertEqual(len(kb_ro.inline_keyboard), 2)
        self.assertEqual(kb_ro.inline_keyboard[0][0].url, "https://corp.barkol.ru/hr/bpmemo/12/update/")

        kb_appr = get_memo_card_keyboard(
            process_id=12,
            can_approve=True,
            portal_url="https://corp.barkol.ru/hr/bpmemo/12/update/",
            back_tab="approval",
            back_page=1,
        )
        self.assertEqual(kb_appr.inline_keyboard[0][0].callback_data, "bpmemo_approve:12")
        self.assertEqual(kb_appr.inline_keyboard[0][1].callback_data, "bpmemo_reject:12")

    def test_get_flight_menu_keyboard(self):
        """Проверяет скрытие кнопки «МПД и ВС» без прав доступа."""
        kb_no_perm = get_flight_menu_keyboard(can_view_mpd=False)
        self.assertEqual(len(kb_no_perm.inline_keyboard[1]), 1)
        self.assertEqual(kb_no_perm.inline_keyboard[1][0].callback_data, "flight_weather_menu:1")

        kb_with_perm = get_flight_menu_keyboard(can_view_mpd=True)
        self.assertEqual(len(kb_with_perm.inline_keyboard[1]), 2)
        self.assertEqual(kb_with_perm.inline_keyboard[1][1].callback_data, "flight_mpds:1")

    def test_get_flight_weather_card_keyboard(self):
        """Проверяет callback обновления погоды по МПД и по коду ICAO."""
        kb_mpd = get_flight_weather_card_keyboard(mpd_id=15, icao="UUMO")
        self.assertEqual(kb_mpd.inline_keyboard[0][0].callback_data, "flight_weather_mpd:15")

        kb_icao = get_flight_weather_card_keyboard(mpd_id=None, icao="ULAA")
        self.assertEqual(kb_icao.inline_keyboard[0][0].callback_data, "flight_weather_icao:ULAA")


class TelegramBotDatabaseTestCase(TestCase):
    """Интеграционное тестирование функций бота, взаимодействующих с БД."""

    def setUp(self):
        """Создает тестового пользователя, ChatID и задачи."""
        self.user = DataBaseUser.objects.create_user(
            username="testpilot",
            first_name="Иван",
            last_name="Иванов",
            title="Иванов Иван",
            telegram_id="99887766",
            person_ref_key="11111111-2222-3333-4444-555555555555",
            is_active=True,
        )
        self.other_user = DataBaseUser.objects.create_user(
            username="testmanager",
            first_name="Петр",
            last_name="Петров",
            title="Петров Петр",
            telegram_id="11223344",
            person_ref_key="66666666-7777-8888-9999-000000000000",
            is_active=True,
        )
        self.chat = ChatID.objects.create(
            chat_id="99887766",
            ref_key=self.user.person_ref_key,
            is_active=True,
            notify_tasks=True,
        )

        # Создаем тестовые задачи
        self.task1 = Task.objects.create(
            user=self.other_user,
            responsible=self.user,
            title="Провести предполетный брифинг",
            status=TaskStatus.NEW,
        )
        self.task2 = Task.objects.create(
            user=self.user,
            responsible=self.other_user,
            title="Подготовить отчет по налету",
            status=TaskStatus.IN_PROGRESS,
        )

    async def test_toggle_chat_notification(self):
        """Проверяет переключение настроек уведомлений в ChatID."""
        updated = await toggle_chat_notification(99887766, "tasks")
        self.assertFalse(updated.notify_tasks)
        updated2 = await toggle_chat_notification(99887766, "tasks")
        self.assertTrue(updated2.notify_tasks)

    def test_format_profile_text_tenure_and_clean_labels(self):
        """Профиль выводит подразделение и должность без подписей, а также стаж."""
        import datetime
        from types import SimpleNamespace
        from telegram_app.bot.handlers.settings_router import format_profile_text

        wp = SimpleNamespace(
            job=SimpleNamespace(name="Инженер"),
            divisions=SimpleNamespace(name="ИАС"),
            internal_phone="155",
            seniority_start_date=None,
            date_of_employment=datetime.date(2020, 1, 10),
        )
        fake_user = SimpleNamespace(
            pk=1,
            title="Иванов Иван Иванович",
            last_name="Иванов",
            first_name="Иван",
            surname="Иванович",
            email="ivanov@barkol.ru",
            personal_phone="+79990001122",
            service_number="001",
            user_work_profile=wp,
        )
        text = format_profile_text(fake_user, 123456)
        self.assertNotIn("Подразделение:", text)
        self.assertNotIn("Должность:", text)
        self.assertIn("🏢 ИАС", text)
        self.assertIn("💼 Инженер", text)
        self.assertIn("Стаж:", text)

    async def test_unlink_user_account(self):
        """Проверяет отвязку аккаунта сотрудника от Telegram."""
        success = await unlink_user_account(99887766)
        self.assertTrue(success)
        await self.user.arefresh_from_db()
        await self.chat.arefresh_from_db()
        self.assertEqual(self.user.telegram_id, "")
        self.assertFalse(self.chat.is_active)

    async def test_fetch_tasks_assigned(self):
        """Проверяет выборку задач, назначенных сотруднику."""
        tasks, page, total = await fetch_tasks_page_data(self.user, tab="assigned", page=1)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["id"], self.task1.id)
        self.assertEqual(tasks[0]["status"], TaskStatus.NEW)

    async def test_fetch_tasks_authored(self):
        """Проверяет выборку задач, созданных сотрудником."""
        tasks, page, total = await fetch_tasks_page_data(self.user, tab="authored", page=1)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["id"], self.task2.id)

    async def test_task_details_and_action(self):
        """Проверяет получение карточки задачи и смену статуса («В работу» и «Завершить»)."""
        details = await fetch_task_details_data(self.task1.id, self.user)
        self.assertIsNotNone(details)
        self.assertTrue(details["can_accept"])
        self.assertFalse(details["can_complete"])

        # Принимаем в работу
        success, msg = await execute_task_action(self.task1.id, self.user, "in_progress")
        self.assertTrue(success)
        await self.task1.arefresh_from_db()
        self.assertEqual(self.task1.status, TaskStatus.IN_PROGRESS)

        # Теперь можно завершить
        details_updated = await fetch_task_details_data(self.task1.id, self.user)
        self.assertTrue(details_updated["can_complete"])

        # Завершаем
        success_comp, msg_comp = await execute_task_action(self.task1.id, self.user, "completed")
        self.assertTrue(success_comp)
        await self.task1.arefresh_from_db()
        self.assertEqual(self.task1.status, TaskStatus.COMPLETED)
        self.assertTrue(self.task1.completed)


class TelegramContactsAndBirthdaysTestCase(TestCase):
    """Тестирование Этапа 3: Справочник коллег (Вариант 1) и Дни рождения."""

    def setUp(self):
        import datetime

        self.division = Division.objects.create(name="Инженерно-авиационная служба", code="IAS")
        self.job = Job.objects.create(name="Инженер")

        wp_target = DataBaseUserWorkProfile.objects.create(
            internal_phone="123",
            job=self.job,
            divisions=self.division,
        )
        self.regular_user = DataBaseUser.objects.create_user(
            username="regular_emp",
            first_name="Алексей",
            last_name="Сидоров",
            title="Сидоров Алексей",
            email="sidorov@barkol.ru",
            personal_phone="+79991112233",
            birthday=datetime.date(1990, 12, 30),
            user_work_profile=wp_target,
            is_active=True,
        )

        self.hr_user = DataBaseUser.objects.create_user(
            username="hr_emp",
            first_name="Мария",
            last_name="Смирнова",
            title="Смирнова Мария",
            birthday=datetime.date(1988, 1, 2),
            is_active=True,
        )
        view_perm = Permission.objects.get(
            content_type__app_label="customers_app",
            codename="view_databaseuser",
        )
        change_perm = Permission.objects.get(
            content_type__app_label="customers_app",
            codename="change_databaseuser",
        )
        # Обычный сотрудник имеет только view_databaseuser — НЕ должен видеть личные телефоны!
        self.regular_user.user_permissions.add(view_perm)
        self.hr_user.user_permissions.add(change_perm)

        self.staff_user = DataBaseUser.objects.create_user(
            username="staff_emp",
            first_name="Олег",
            last_name="Волков",
            title="Волков Олег",
            birthday=datetime.date(1985, 12, 15),
            is_staff=True,
            is_active=True,
        )
        self.super_user = DataBaseUser.objects.create_user(
            username="super_emp",
            first_name="Админ",
            last_name="Тестов",
            title="Тестов Админ",
            is_superuser=True,
            is_active=True,
        )

        # Исключаемые записи
        self.inactive_user = DataBaseUser.objects.create_user(
            username="dismissed_emp",
            first_name="Бывший",
            last_name="Сотрудник",
            title="Сотрудник Бывший",
            birthday=datetime.date(1991, 12, 30),
            is_active=False,
        )
        self.ppa_user = DataBaseUser.objects.create_user(
            username="ppa_terminal",
            first_name="Терминал",
            last_name="МПД",
            title="МПД Терминал",
            birthday=datetime.date(1992, 12, 30),
            is_ppa=True,
            is_active=True,
        )
        self.proxmox_user = DataBaseUser.objects.create_user(
            username="proxmox",
            first_name="Системный",
            last_name="Аккаунт",
            title="Аккаунт Системный",
            is_active=True,
        )

    def test_can_view_personal_contacts_permissions(self):
        """Проверяет матрицу прав доступа к личным контактам (строго is_staff / is_superuser)."""
        self.assertFalse(can_view_personal_contacts(self.regular_user))
        self.assertFalse(can_view_personal_contacts(self.hr_user))
        self.assertTrue(can_view_personal_contacts(self.staff_user))
        self.assertTrue(can_view_personal_contacts(self.super_user))

    async def test_search_contacts_filters_and_matching(self):
        """Проверяет исключение уволенных/МПД/proxmox и поиск по ФИО и внутреннему номеру."""
        rows_by_name, _, _, total = await search_contacts_data("Сидоров")
        self.assertEqual(total, 1)
        self.assertEqual(rows_by_name[0]["id"], self.regular_user.id)

        rows_by_ext, _, _, total_ext = await search_contacts_data("123")
        self.assertEqual(total_ext, 1)
        self.assertEqual(rows_by_ext[0]["id"], self.regular_user.id)

        for hidden_q in ("dismissed_emp", "Бывший", "МПД", "proxmox"):
            _, _, _, cnt = await search_contacts_data(hidden_q)
            self.assertEqual(cnt, 0, f"Не должен находиться скрытый аккаунт: {hidden_q}")

    async def test_contact_card_hides_personal_phone_for_regular_user(self):
        """Проверяет скрытие личного телефона и ссылки портала для обычного сотрудника."""
        card_reg = await fetch_contact_card_data(self.regular_user.id, self.regular_user)
        self.assertIsNotNone(card_reg)
        self.assertFalse(card_reg["can_view_personal"])
        self.assertEqual(card_reg["personal_phone"], "")
        self.assertEqual(card_reg["portal_url"], "")
        self.assertEqual(card_reg["internal_phone"], "123")
        html_reg = format_contact_card_text(card_reg)
        self.assertNotIn("+79991112233", html_reg)
        self.assertNotIn("Должность:", html_reg)
        self.assertNotIn("Подразделение:", html_reg)
        self.assertIn("123", html_reg)
        self.assertIn("sidorov@barkol.ru", html_reg)

        from telegram_app.bot.handlers.contacts_router import format_short_fio
        from telegram_app.bot.keyboards import get_contacts_list_keyboard

        self.assertEqual(format_short_fio("Сидоров Иван Петрович"), "Сидоров И.П.")
        kb = get_contacts_list_keyboard(
            [{"id": self.regular_user.id, "short_name": "Сидоров И.П.", "internal_phone": "123"}]
        )
        self.assertEqual(kb.inline_keyboard[0][0].text, "👤 Сидоров И.П. - вн. 123")

        # Даже при наличии change_databaseuser обычный сотрудник НЕ видит личный телефон
        card_hr = await fetch_contact_card_data(self.regular_user.id, self.hr_user)
        self.assertIsNotNone(card_hr)
        self.assertFalse(card_hr["can_view_personal"])
        self.assertEqual(card_hr["personal_phone"], "")
        self.assertEqual(card_hr["portal_url"], "")

        # Только is_staff / is_superuser видят личный телефон и ссылку на портал
        card_staff = await fetch_contact_card_data(self.regular_user.id, self.staff_user)
        self.assertIsNotNone(card_staff)
        self.assertTrue(card_staff["can_view_personal"])
        self.assertEqual(card_staff["personal_phone"], "+79991112233")
        self.assertIn(f"/users/staff/{self.regular_user.id}/", card_staff["portal_url"])
        html_staff = format_contact_card_text(card_staff)
        self.assertIn("+79991112233", html_staff)

    async def test_birthdays_today_week_month_and_privacy(self):
        """Проверяет вкладки сегодня/7 дней (переход года)/месяц и отсутствие года рождения."""
        import datetime

        ref_date = datetime.date(2026, 12, 30)

        today_items, _, _, today_cnt = await fetch_birthdays_data(tab="today", today=ref_date)
        self.assertEqual(today_cnt, 1)
        self.assertEqual(today_items[0]["id"], self.regular_user.id)
        self.assertTrue(today_items[0]["is_today"])
        today_html = format_birthdays_text(today_items, tab="today", total_count=today_cnt, today=ref_date)
        self.assertNotIn("1990", today_html)
        self.assertNotIn("36", today_html)
        self.assertIn("30 декабря", today_html)

        week_items, _, _, week_cnt = await fetch_birthdays_data(tab="week", today=ref_date)
        self.assertEqual(week_cnt, 2)
        self.assertEqual([it["id"] for it in week_items], [self.regular_user.id, self.hr_user.id])
        week_html = format_birthdays_text(week_items, tab="week", total_count=week_cnt, today=ref_date)
        self.assertNotIn("1990", week_html)
        self.assertNotIn("1988", week_html)
        self.assertIn("2 января", week_html)

        month_items, _, _, month_cnt = await fetch_birthdays_data(tab="month", today=ref_date)
        self.assertEqual(month_cnt, 2)
        self.assertEqual([it["id"] for it in month_items], [self.staff_user.id, self.regular_user.id])

        # Проверяем группировку двух именинников на одну дату внутри одного blockquote
        grouped_items = [
            {
                "id": 1,
                "title": "Иванов Иван",
                "day": 30,
                "month": 12,
                "date_label": "30 декабря",
                "is_today": True,
                "job": "Пилот",
                "division": "Лётная служба",
            },
            {
                "id": 2,
                "title": "Петрова Анна",
                "day": 30,
                "month": 12,
                "date_label": "30 декабря",
                "is_today": True,
                "job": "Инженер",
                "division": "ИАС",
            },
        ]
        grouped_html = format_birthdays_text(grouped_items, tab="today", total_count=2, today=ref_date)
        self.assertEqual(grouped_html.count("📅 <b>30 декабря</b>"), 1)
        self.assertEqual(grouped_html.count("<blockquote>"), 1)
        self.assertIn("👤 <b>Иванов Иван</b>\n💼 Пилот\n🏢 Лётная служба", grouped_html)
        self.assertIn("👤 <b>Петрова Анна</b>\n💼 Инженер\n🏢 ИАС", grouped_html)

    def test_dismissed_user_signal_deactivates_chat_and_clears_telegram_id(self):
        """Проверяет автоотключение ChatID и очистку telegram_id при деактивации сотрудника."""
        emp = DataBaseUser.objects.create_user(
            username="signal_emp",
            first_name="Тест",
            last_name="Уволенный",
            title="Уволенный Тест",
            telegram_id="55443322",
            person_ref_key="aaaa1111-2222-3333-4444-555566667777",
            is_active=True,
        )
        chat = ChatID.objects.create(
            chat_id="55443322",
            ref_key=emp.person_ref_key,
            is_active=True,
        )

        emp.is_active = False
        emp.save()

        emp.refresh_from_db()
        chat.refresh_from_db()
        self.assertEqual(emp.telegram_id, "")
        self.assertFalse(chat.is_active)

    async def test_inline_search_blocks_unlinked_and_dismissed_users(self):
        """Проверяет блокировку инлайн-поиска для непривязанных и уволенных сотрудников."""
        from unittest.mock import AsyncMock
        from telegram_app.bot.handlers.inline import inline_search

        for tg_id in (777000111, 888000222):
            mock_query = MagicMock()
            mock_query.from_user = MagicMock(id=tg_id)
            mock_query.query = "справка"
            mock_query.answer = AsyncMock()
            await inline_search(mock_query)
            mock_query.answer.assert_awaited_once_with([], cache_time=5, is_personal=True)


class TelegramMemosTestCase(TestCase):
    """Тестирование Этапа 2: Реестры и карточки служебных записок (/memos)."""

    def setUp(self):
        import datetime
        from hrdepartment_app.models import (
            ApprovalOficialMemoProcess,
            OfficialMemo,
            PlaceProductionActivity,
            Purpose,
        )

        self.emp = DataBaseUser.objects.create_user(
            username="memo_emp",
            first_name="Иван",
            last_name="Иванов",
            title="Иванов Иван",
            is_active=True,
        )
        self.approver = DataBaseUser.objects.create_user(
            username="memo_boss",
            first_name="Сергей",
            last_name="Петров",
            title="Петров Сергей",
            is_active=True,
        )
        self.stranger = DataBaseUser.objects.create_user(
            username="memo_stranger",
            first_name="Ольга",
            last_name="Сидорова",
            title="Сидорова Ольга",
            is_active=True,
        )
        self.purpose = Purpose.objects.create(title="Техническое обслуживание ВС")
        self.place = PlaceProductionActivity.objects.create(name="Остафьево")

        memo_active = OfficialMemo.objects.create(
            person=self.emp,
            purpose_trip=self.purpose,
            period_from=datetime.date(2026, 12, 26),
            period_for=datetime.date(2026, 12, 28),
            type_trip="2",
            accommodation="2",
            comments="Срочный вылет <тест>",
        )
        memo_active.place_production_activity.add(self.place)
        self.proc_active = ApprovalOficialMemoProcess.objects.create(
            document=memo_active,
            person_executor=self.emp,
            person_agreement=self.approver,
            submit_for_approval=True,
            document_not_agreed=False,
            cancellation=False,
        )

        memo_done = OfficialMemo.objects.create(
            person=self.emp,
            purpose_trip=self.purpose,
            period_from=datetime.date(2026, 11, 10),
            period_for=datetime.date(2026, 11, 12),
        )
        memo_done.place_production_activity.add(self.place)
        self.proc_done = ApprovalOficialMemoProcess.objects.create(
            document=memo_done,
            person_executor=self.emp,
            person_agreement=self.approver,
            submit_for_approval=True,
            document_not_agreed=True,
            accepted_accounting=True,
        )

    async def test_memos_tabs_approval_mine_archive(self):
        """Проверяет выборку вкладок «На визировании», «Мои СЗ» и «Архив»."""
        appr_items, _, _, appr_cnt, show_appr, resolved = await fetch_memos_page_data(
            self.approver, tab="approval"
        )
        self.assertTrue(show_appr)
        self.assertEqual(resolved, "approval")
        self.assertEqual(appr_cnt, 1)
        self.assertEqual(appr_items[0]["id"], self.proc_active.id)

        mine_items, _, _, mine_cnt, show_emp_appr, resolved_emp = await fetch_memos_page_data(
            self.emp, tab="approval"
        )
        self.assertFalse(show_emp_appr)
        self.assertEqual(resolved_emp, "mine")
        self.assertEqual(mine_cnt, 1)
        self.assertEqual(mine_items[0]["id"], self.proc_active.id)

        arch_items, _, _, arch_cnt, _, _ = await fetch_memos_page_data(self.emp, tab="archive")
        self.assertEqual(arch_cnt, 1)
        self.assertEqual(arch_items[0]["id"], self.proc_done.id)

    async def test_memo_card_blocks_unrelated_user(self):
        """Посторонний не видит чужую СЗ; автор видит без прав визирования; согласующий — с правами."""
        self.assertIsNone(await fetch_memo_card_data(self.proc_active.id, self.stranger))

        emp_card = await fetch_memo_card_data(self.proc_active.id, self.emp)
        self.assertIsNotNone(emp_card)
        self.assertFalse(emp_card["can_approve"])

        boss_card = await fetch_memo_card_data(self.proc_active.id, self.approver)
        self.assertIsNotNone(boss_card)
        self.assertTrue(boss_card["can_approve"])

    async def test_memo_stage_tracker_formatting(self):
        """Проверяет HTML-форматирование карточки СЗ, экранирование и трекер этапов."""
        card = await fetch_memo_card_data(self.proc_active.id, self.emp)
        card["comments"] = "Срочный вылет <тест>"
        text = format_memo_card_text(card)
        self.assertIn("26.12.2026 — 28.12.2026", text)
        self.assertIn("Остафьево", text)
        self.assertIn("&lt;тест&gt;", text)
        self.assertIn("<blockquote><b>Этапы процесса:</b>", text)
        self.assertIn("✅ Подана на согласование", text)
        self.assertIn("⏳ Согласована", text)
        from telegram_app.bot.handlers.contacts_router import format_short_fio
        self.assertEqual(card["person_name"], format_short_fio(self.emp))
        self.assertEqual(card["executor_name"], format_short_fio(self.emp))
        self.assertEqual(card["agreement_name"], format_short_fio(self.approver))

    async def test_non_superuser_approver_via_business_process_routes(self):
        """Обычный сотрудник-согласующий (is_superuser=False) видит СЗ через BusinessProcessRoutes без FieldError."""
        import datetime
        from asgiref.sync import sync_to_async
        from hrdepartment_app.models import ApprovalOficialMemoProcess, BusinessProcessRoutes, OfficialMemo
        from telegram_app.bot.handlers.memos_router import (
            can_user_approve_memo,
            fetch_default_memos_tab,
        )

        def _setup():
            route = BusinessProcessRoutes.objects.create(business_process_type="1")
            route.person_executor.add(self.emp)
            route.person_agreement.add(self.stranger)  # обычный сотрудник, не superuser
            doc = OfficialMemo.objects.create(
                person=self.emp,
                period_from=datetime.date(2026, 12, 29),
                period_for=datetime.date(2026, 12, 30),
                purpose_trip=self.purpose,
                type_trip="1",
            )
            proc = ApprovalOficialMemoProcess.objects.create(
                document=doc,
                person_executor=self.emp,
                person_agreement=None,
                submit_for_approval=True,
                document_not_agreed=False,
                cancellation=False,
            )
            return proc

        proc = await sync_to_async(_setup)()
        default_tab = await fetch_default_memos_tab(self.stranger)
        self.assertEqual(default_tab, "approval")

        items, _, _, cnt, show_appr, resolved = await fetch_memos_page_data(
            self.stranger, tab="approval"
        )
        self.assertTrue(show_appr)
        self.assertEqual(resolved, "approval")
        self.assertIn(proc.id, [item["id"] for item in items])
        self.assertGreaterEqual(cnt, 1)

        allowed = await sync_to_async(can_user_approve_memo)(proc, self.stranger)
        self.assertTrue(allowed)

    async def test_memo_archive_grouped_by_year_and_month(self):
        """Проверяет группировку архива СЗ по годам и месяцам и фильтр только по document.person."""
        from asgiref.sync import sync_to_async
        from django.contrib.auth import get_user_model
        from telegram_app.bot.handlers.memos_router import (
            fetch_archive_month_page,
            fetch_archive_months,
            fetch_archive_years,
        )

        # Даже суперпользователь, не указанный в document.person, не видит чужие архивные СЗ
        User = get_user_model()
        admin = await sync_to_async(User.objects.create_superuser)(
            username="arch_admin_check",
            password="pw",
            email="arch_admin@barkol.ru",
            first_name="Админ",
            last_name="Тестов",
        )
        admin_years, _ = await fetch_archive_years(admin)
        self.assertEqual(admin_years, [])

        # Согласующий (approver), не являющийся командируемым, также не видит чужие СЗ в архиве
        appr_years, _ = await fetch_archive_years(self.approver)
        self.assertEqual(appr_years, [])

        years, _ = await fetch_archive_years(self.emp)
        self.assertGreaterEqual(len(years), 1)
        year = years[0]["year"]
        self.assertGreaterEqual(years[0]["count"], 1)

        months, _ = await fetch_archive_months(self.emp, year)
        self.assertGreaterEqual(len(months), 1)
        month = months[0]["month"]

        items, safe_page, total_pages, total_count, _ = await fetch_archive_month_page(
            self.emp, year, month, page=1
        )
        self.assertEqual(safe_page, 1)
        self.assertGreaterEqual(total_pages, 1)
        self.assertGreaterEqual(total_count, 1)
        self.assertIn(self.proc_done.id, [i["id"] for i in items])


class TelegramFlightTestCase(TestCase):
    """Тестирование Этапа 4: Лётный план, МПД, метео и периодические проверки (/flight)."""

    def setUp(self):
        import datetime
        from django.utils import timezone
        from contracts_app.models import Estate
        from flight_planning.models import (
            AircraftMovement,
            AviationWeatherForecast,
            AviationWeatherObservation,
            CrewMember,
            FlightCrew,
            PeriodicCheckRecord,
            PeriodicCheckType,
            PilotAssignment,
        )
        from hrdepartment_app.models import PlaceProductionActivity

        self.today = timezone.localdate()
        self.pilot = DataBaseUser.objects.create_user(
            username="fl_pilot",
            first_name="Иван",
            last_name="Лётов",
            title="Лётов Иван",
            is_active=True,
        )
        self.other = DataBaseUser.objects.create_user(
            username="fl_other",
            first_name="Пётр",
            last_name="Крылов",
            title="Крылов Пётр",
            is_active=True,
        )
        self.planner = DataBaseUser.objects.create_user(
            username="fl_planner",
            first_name="Анна",
            last_name="Диспетчерова",
            title="Диспетчерова Анна",
            is_active=True,
        )
        perm = Permission.objects.get(
            content_type__app_label="flight_planning",
            codename="can_view_flight_planning",
        )
        self.planner.user_permissions.add(perm)

        self.staff_user = DataBaseUser.objects.create_user(
            username="fl_staff",
            first_name="Олег",
            last_name="Штабов",
            title="Штабов Олег",
            is_staff=True,
            is_active=True,
        )

        self.mpd = PlaceProductionActivity.objects.create(
            name="Остафьево", icao_code="UUMO", use_team_orders=True
        )
        self.mpd_hidden = PlaceProductionActivity.objects.create(
            name="Вспомогательная точка", icao_code="UUEE", use_team_orders=False
        )
        self.aircraft = Estate.objects.create(
            registration_number="RA-22999",
            release_date=datetime.date(2020, 1, 1),
        )
        AircraftMovement.objects.create(
            aircraft=self.aircraft,
            mpd=self.mpd,
            date=self.today,
        )
        self.crew = FlightCrew.objects.create(
            mpd=self.mpd,
            aircraft=self.aircraft,
            date=self.today,
            flight_type="standard",
        )
        CrewMember.objects.create(crew=self.crew, member=self.pilot, role="commander")
        PilotAssignment.objects.create(
            pilot=self.pilot,
            mpd=self.mpd,
            date=self.today,
            crew=self.crew,
            role_in_crew="commander",
        )

        check_vlek = PeriodicCheckType.objects.create(name="ВЛЭК", code="VLEK_T")
        check_kpk = PeriodicCheckType.objects.create(name="КПК", code="KPK_T")
        # Старая просроченная запись ВЛЭК и свежая действующая — должна остаться только свежая
        PeriodicCheckRecord.objects.create(
            employee=self.pilot,
            check_type=check_vlek,
            start_date=self.today - datetime.timedelta(days=400),
            end_date=self.today - datetime.timedelta(days=30),
        )
        PeriodicCheckRecord.objects.create(
            employee=self.pilot,
            check_type=check_vlek,
            start_date=self.today - datetime.timedelta(days=10),
            end_date=self.today + datetime.timedelta(days=120),
        )
        PeriodicCheckRecord.objects.create(
            employee=self.pilot,
            check_type=check_kpk,
            start_date=self.today - datetime.timedelta(days=100),
            end_date=self.today + datetime.timedelta(days=10),
        )
        PeriodicCheckRecord.objects.create(
            employee=self.other,
            check_type=check_kpk,
            start_date=self.today - datetime.timedelta(days=100),
            end_date=self.today - datetime.timedelta(days=5),
        )

        now_utc = timezone.now()
        AviationWeatherObservation.objects.create(
            icao_code="UUMO",
            observation_time=now_utc,
            report_type="METAR",
            raw_text="METAR UUMO 261200Z 27005MPS 9999 SCT030 M02/M05 Q1018",
            flight_category="VFR",
            wind_direction=270,
            wind_speed=5,
            visibility_meters=9999,
            cloud_coverage="SCT",
            cloud_base_meters=900,
            temperature=-2,
            dew_point=-5,
            pressure_hpa=1018,
            pressure_mmhg=764,
        )
        AviationWeatherForecast.objects.create(
            icao_code="UUMO",
            issued_at=now_utc,
            valid_from=now_utc,
            valid_to=now_utc + datetime.timedelta(hours=24),
            raw_text="TAF UUMO 261200Z 2612/2712 27005MPS 9999 SCT030",
        )

    def test_can_view_flight_mpd_overview_permissions(self):
        self.assertFalse(can_view_flight_mpd_overview(self.pilot))
        self.assertTrue(can_view_flight_mpd_overview(self.planner))
        self.assertTrue(can_view_flight_mpd_overview(self.staff_user))

    async def test_my_assignments_and_checks_privacy(self):
        asgn, _, _, cnt = await fetch_my_assignments_data(self.pilot, today=self.today)
        self.assertEqual(cnt, 1)
        self.assertEqual(asgn[0]["aircraft"], "RA-22999")

        asgn_other, _, _, cnt_other = await fetch_my_assignments_data(self.other, today=self.today)
        self.assertEqual(cnt_other, 0)
        self.assertEqual(asgn_other, [])

        checks, _, _, c_cnt = await fetch_my_checks_data(self.pilot, today=self.today)
        self.assertEqual(c_cnt, 2)
        self.assertEqual(checks[0]["name"], "КПК")
        self.assertEqual(checks[0]["badge"], "🟡")
        self.assertEqual(checks[1]["name"], "ВЛЭК")
        self.assertEqual(checks[1]["badge"], "🟢")

    async def test_weather_by_icao_and_formatting(self):
        data = await fetch_weather_by_icao_data("uumo")
        self.assertIsNotNone(data)
        self.assertTrue(data["has_weather"])
        text = format_weather_text(data)
        self.assertIn("UUMO", text)
        self.assertIn("🟢 VFR", text)
        self.assertIn("METAR UUMO", text)
        self.assertIn("TAF UUMO", text)

    async def test_mpd_overview_requires_permission(self):
        self.assertIsNone(await fetch_mpds_overview_list(self.pilot))
        self.assertIsNone(await fetch_mpd_overview_data(self.mpd.id, self.pilot, today=self.today))

        list_res = await fetch_mpds_overview_list(self.planner)
        self.assertIsNotNone(list_res)
        mpds, _, _, total_mpds = list_res
        self.assertEqual(total_mpds, 1)
        self.assertEqual(mpds[0]["id"], self.mpd.id)

        data = await fetch_mpd_overview_data(self.mpd.id, self.planner, today=self.today)
        self.assertIsNotNone(data)
        self.assertIn("RA-22999", data["aircraft_regs"])
        self.assertEqual(len(data["crews_today"]), 1)
        text = format_mpd_overview_text(data)
        self.assertIn("Остафьево", text)
        self.assertIn("RA-22999", text)


class TelegramBotAITestCase(TestCase):
    """Тестирование интеграции Telegram-бота с локальным БАРКОЛ AI."""

    def setUp(self):
        self.user = DataBaseUser.objects.create_user(
            username="ai_emp",
            first_name="Иван",
            last_name="Тестов",
            title="Тестов Иван",
            telegram_id="33445566",
            is_active=True,
        )

    def test_ai_keyboards(self):
        kb_voice = get_ai_voice_result_keyboard()
        self.assertEqual(kb_voice.inline_keyboard[0][0].callback_data, "ai_voice_to_task")

        kb_confirm = get_ai_task_confirm_keyboard()
        self.assertEqual(kb_confirm.inline_keyboard[0][0].callback_data, "ai_task_confirm")

        kb_photo = get_ai_photo_mode_keyboard()
        self.assertEqual(len(kb_photo.inline_keyboard), 3)
        self.assertEqual(kb_photo.inline_keyboard[0][0].callback_data, "ai_vision_run:text")
        self.assertEqual(kb_photo.inline_keyboard[1][0].callback_data, "ai_vision_run:contract")

    @patch("telegram_app.services.ai_bot_service.requests.get")
    def test_check_ai_online_and_offline(self, mock_get):
        from telegram_app.services.ai_bot_service import check_ai_online

        mock_resp = MagicMock(status_code=200)
        mock_get.return_value = mock_resp
        self.assertTrue(check_ai_online(force=True))

        mock_get.side_effect = ConnectionError("offline")
        self.assertFalse(check_ai_online(force=True))

    async def test_create_task_from_ai_draft(self):
        from tasks_app.models import TaskHistory
        from telegram_app.bot.handlers.ai_router import create_task_from_ai_draft

        draft = {
            "title": "Проверить счёт поставщика",
            "description": "Сверить сумму по договору",
            "deadline_iso": "2026-12-30",
            "priority": "warning",
        }
        task = await create_task_from_ai_draft(self.user, draft)
        self.assertEqual(task.title, "Проверить счёт поставщика")
        self.assertEqual(task.priority, "warning")
        self.assertIsNotNone(task.end_date)
        self.assertEqual(task.responsible_id, self.user.id)
        has_hist = await TaskHistory.objects.filter(task=task).aexists()
        self.assertTrue(has_hist)

    def test_format_vision_result_text_json_and_escape(self):
        from telegram_app.bot.handlers.ai_router import format_vision_result_text

        raw_json = (
            '```json\n'
            '{"doc_type": "Договор", "counterparty": "ООО <Тест>", "inn": "7701234567", "kpp": null}\n'
            '```'
        )
        text = format_vision_result_text(raw_json, mode="contract")
        self.assertIn("Тип документа:", text)
        self.assertIn("ООО &lt;Тест&gt;", text)
        self.assertIn("7701234567", text)
        self.assertNotIn("КПП:", text)


class TelegramBindingTestCase(TestCase):
    """Тесты одноразовой привязки Telegram в 1 клик (Deep Link + локальный SVG QR + отвязка)."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.core.cache import cache

        cache.clear()
        User = get_user_model()
        self.user = User.objects.create_user(
            username="tg_bind_user",
            password="pw",
            first_name="Олег",
            last_name="Смирнов",
            email="tg_bind@barkol.ru",
            telegram_id="",
        )

    def test_binding_token_one_time_and_security(self):
        from telegram_app.services.binding_service import generate_binding_token, verify_binding_token

        tok = generate_binding_token(self.user.pk, ttl_seconds=600)
        self.assertTrue(tok.startswith("link_"))
        self.assertLessEqual(len(tok), 64)

        # Первая проверка успешна
        self.assertEqual(verify_binding_token(tok), self.user.pk)
        # Повторное использование заблокировано
        self.assertIsNone(verify_binding_token(tok))

        # Подделанная подпись отклоняется
        self.assertIsNone(verify_binding_token(tok[:-1] + ("0" if tok[-1] != "0" else "1")))
        self.assertIsNone(verify_binding_token("link_bad_token"))

        # Истёкший токен отклоняется
        import time
        from telegram_app.services.binding_service import _sign_payload

        old_exp = int(time.time()) - 10
        payload = f"{self.user.pk}_{old_exp}"
        expired_tok = f"link_{payload}_{_sign_payload(payload)}"
        self.assertIsNone(verify_binding_token(expired_tok))

    def test_qr_svg_is_local_and_valid(self):
        from telegram_app.services.binding_service import build_qr_svg

        svg = build_qr_svg("https://t.me/corp_user_bot?start=link_1_9999999999_abcdef1234567890")
        self.assertIn("<svg", svg)
        self.assertNotIn("http://", svg.replace("http://www.w3.org/2000/svg", ""))
        self.assertNotIn("cdnjs", svg)

    def test_binding_api_create_and_unlink(self):
        from django.test import override_settings
        from django.urls import reverse
        from telegram_app.models import ChatID

        create_url = reverse("telegram_app:telegram_binding_create_api")
        unlink_url = reverse("telegram_app:telegram_binding_unlink_api")

        # Без авторизации — редирект на логин
        self.assertEqual(self.client.post(create_url).status_code, 302)

        self.client.force_login(self.user)
        with override_settings(TELEGRAM_BOT_USERNAME="corp_user_bot"):
            r = self.client.post(create_url)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d["ok"])
        self.assertTrue(d["deep_link"].startswith("https://t.me/corp_user_bot?start=link_"))
        self.assertIn("<svg", d["qr_svg"])

        # Отвязка очищает telegram_id и деактивирует ChatID
        self.user.telegram_id = "123456789"
        self.user.save(update_fields=["telegram_id"])
        chat = ChatID.objects.create(chat_id="123456789", is_active=True)

        r_un = self.client.post(unlink_url)
        self.assertEqual(r_un.status_code, 200)
        self.assertTrue(r_un.json()["ok"])
        self.user.refresh_from_db()
        chat.refresh_from_db()
        self.assertEqual(self.user.telegram_id, "")
        self.assertFalse(chat.is_active)

    async def test_channel_invite_fallback_get_chat_and_username(self):
        from types import SimpleNamespace
        from django.test import override_settings
        from telegram_app.bot.handlers.start import build_channel_invite_markup

        class FakeBotNoInvitePerm:
            async def create_chat_invite_link(self, **kwargs):
                raise RuntimeError("not enough rights to manage invite links")

            async def get_chat(self, chat_id):
                return SimpleNamespace(username="barkol_news", invite_link=None)

        with override_settings(TELEGRAM_CHAT_ID="-1001234567890", TELEGRAM_CHANNEL_INVITE_URL=""):
            kb = await build_channel_invite_markup(FakeBotNoInvitePerm(), "Иванов И.И.")
        self.assertIsNotNone(kb)
        self.assertEqual(kb.inline_keyboard[0][0].url, "https://t.me/barkol_news")

        class FakeBotFailAll:
            async def create_chat_invite_link(self, **kwargs):
                raise RuntimeError("fail")

            async def get_chat(self, chat_id):
                raise RuntimeError("fail")

        with override_settings(TELEGRAM_CHAT_ID="@barkol_channel", TELEGRAM_CHANNEL_INVITE_URL=""):
            kb2 = await build_channel_invite_markup(FakeBotFailAll(), "Иванов И.И.")
        self.assertIsNotNone(kb2)
        self.assertEqual(kb2.inline_keyboard[0][0].url, "https://t.me/barkol_channel")
