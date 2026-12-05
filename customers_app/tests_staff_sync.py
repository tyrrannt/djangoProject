# -*- coding: utf-8 -*-
"""Тесты пакетной синхронизации договоров и увольнений из 1С (включая отмену увольнения)."""

import datetime
import io
from unittest.mock import patch

import openpyxl
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from customers_app.models import (
    DataBaseUser,
    DataBaseUserProfile,
    DataBaseUserWorkProfile,
    Division,
    HarmfulWorkingConditions,
    Job,
)
from hrdepartment_app.models import MedicalOrganisation
from hrdepartment_app.services.celery_services import (
    process_sync_database_users,
    run_full_staff_sync,
    sync_all_hr_directories,
)


class StaffSyncTests(TestCase):
    """Проверяет загрузку трудовых договоров, отложенные увольнения и реактивацию при отмене."""

    def setUp(self) -> None:
        self.wp_existing = DataBaseUserWorkProfile.objects.create(
            ref_key="emp-existing-1",
            date_of_employment=datetime.date(2020, 1, 10),
        )
        self.prof_existing = DataBaseUserProfile.objects.create(ref_key="emp-existing-1")
        self.user_existing = DataBaseUser.objects.create_user(
            username="sync_emp_1",
            password="x",
            last_name="Иванов",
            first_name="Иван",
            ref_key="emp-existing-1",
            person_ref_key="pers-1",
            user_work_profile=self.wp_existing,
            user_profile=self.prof_existing,
            is_active=True,
        )

    @patch("hrdepartment_app.services.celery_services._fetch_active_dismissals_map")
    @patch("hrdepartment_app.services.celery_services._fetch_hiring_contracts_map")
    @patch("hrdepartment_app.services.celery_services.get_jsons_data")
    @patch("hrdepartment_app.services.celery_services.get_jsons_data_filter")
    def test_sync_contracts_future_dismissal_and_reactivation(
        self,
        mock_filter,
        mock_get_jsons,
        mock_hiring,
        mock_dismissals,
    ) -> None:
        today = datetime.date.today()
        future_date = today + datetime.timedelta(days=10)
        past_date = today - datetime.timedelta(days=2)

        mock_filter.return_value = {
            "value": [
                {
                    "Ref_Key": "emp-existing-1",
                    "Description": "Иванов Иван",
                    "ФизическоеЛицо_Key": "pers-1",
                    "Code": "001",
                },
                {
                    "Ref_Key": "emp-new-2",
                    "Description": "Петров Пётр",
                    "ФизическоеЛицо_Key": "pers-2",
                    "Code": "002",
                },
            ]
        }
        mock_get_jsons.side_effect = [
            {
                "value": [
                    {
                        "Ref_Key": "pers-1",
                        "Имя": "Иван",
                        "Фамилия": "Иванов",
                        "Отчество": "Иванович",
                        "Пол": "Мужской",
                        "ДатаРождения": "1990-01-01T00:00:00",
                        "КонтактнаяИнформация": [],
                        "ИНН": "123",
                        "СтраховойНомерПФР": "456",
                    },
                    {
                        "Ref_Key": "pers-2",
                        "Имя": "Пётр",
                        "Фамилия": "Петров",
                        "Отчество": "Петрович",
                        "Пол": "Мужской",
                        "ДатаРождения": "1992-05-05T00:00:00",
                        "КонтактнаяИнформация": [],
                        "ИНН": "789",
                        "СтраховойНомерПФР": "012",
                    },
                ]
            },
            {"value": []},
        ]
        mock_hiring.return_value = {
            "emp-existing-1": {
                "has_valid_employment": True,
                "contract_number": "ТД-10/20",
                "contract_date": datetime.date(2020, 1, 10),
            },
            "emp-new-2": {
                "has_valid_employment": True,
                "contract_number": "ТД-55/26",
                "contract_date": datetime.date(2026, 2, 1),
            },
        }

        # 1. Будущее увольнение: пользователь остаётся активным, договоры заполняются
        mock_dismissals.return_value = {"emp-existing-1": future_date}
        res1 = process_sync_database_users()
        self.assertEqual(res1["created_users"], 1)
        self.user_existing.refresh_from_db()
        self.wp_existing.refresh_from_db()
        self.assertTrue(self.user_existing.is_active)
        self.assertIsNone(self.wp_existing.date_of_dismissal)
        self.assertEqual(self.user_existing.employment_contract, "ТД-10/20")
        self.assertEqual(self.user_existing.employment_contract_date, datetime.date(2020, 1, 10))

        new_user = DataBaseUser.objects.get(ref_key="emp-new-2")
        self.assertEqual(new_user.employment_contract, "ТД-55/26")
        self.assertEqual(new_user.employment_contract_date, datetime.date(2026, 2, 1))

        # 2. Наступившее увольнение: пользователь деактивируется и сохраняется дата увольнения
        mock_get_jsons.side_effect = [
            {
                "value": [
                    {
                        "Ref_Key": "pers-1",
                        "Имя": "Иван",
                        "Фамилия": "Иванов",
                        "Отчество": "Иванович",
                        "Пол": "Мужской",
                        "ДатаРождения": "1990-01-01T00:00:00",
                        "КонтактнаяИнформация": [],
                        "ИНН": "123",
                        "СтраховойНомерПФР": "456",
                    },
                    {
                        "Ref_Key": "pers-2",
                        "Имя": "Пётр",
                        "Фамилия": "Петров",
                        "Отчество": "Петрович",
                        "Пол": "Мужской",
                        "ДатаРождения": "1992-05-05T00:00:00",
                        "КонтактнаяИнформация": [],
                        "ИНН": "789",
                        "СтраховойНомерПФР": "012",
                    },
                ]
            },
            {"value": []},
        ]
        mock_dismissals.return_value = {"emp-existing-1": past_date}
        process_sync_database_users()
        self.user_existing.refresh_from_db()
        self.wp_existing.refresh_from_db()
        self.assertFalse(self.user_existing.is_active)
        self.assertEqual(self.wp_existing.date_of_dismissal, past_date)

        # 3. Увольнение отменено в 1С: пользователь снова активируется, дата увольнения очищается
        mock_get_jsons.side_effect = [
            {
                "value": [
                    {
                        "Ref_Key": "pers-1",
                        "Имя": "Иван",
                        "Фамилия": "Иванов",
                        "Отчество": "Иванович",
                        "Пол": "Мужской",
                        "ДатаРождения": "1990-01-01T00:00:00",
                        "КонтактнаяИнформация": [],
                        "ИНН": "123",
                        "СтраховойНомерПФР": "456",
                    },
                    {
                        "Ref_Key": "pers-2",
                        "Имя": "Пётр",
                        "Фамилия": "Петров",
                        "Отчество": "Петрович",
                        "Пол": "Мужской",
                        "ДатаРождения": "1992-05-05T00:00:00",
                        "КонтактнаяИнформация": [],
                        "ИНН": "789",
                        "СтраховойНомерПФР": "012",
                    },
                ]
            },
            {"value": []},
        ]
        mock_dismissals.return_value = {}
        process_sync_database_users()
        self.user_existing.refresh_from_db()
        self.wp_existing.refresh_from_db()
        self.assertTrue(self.user_existing.is_active)
        self.assertIsNone(self.wp_existing.date_of_dismissal)

    @patch("hrdepartment_app.services.celery_services.sync_identity_documents_with_diff")
    @patch("hrdepartment_app.services.celery_services.sync_work_profiles_with_diff")
    @patch("hrdepartment_app.services.celery_services.process_sync_database_users")
    def test_full_sync_report_status_and_excel_export(
        self,
        mock_users_sync,
        mock_wp_sync,
        mock_docs_sync,
    ) -> None:
        """Полная синхронизация сохраняет diff-отчёт в кэш, отдаёт статус и выгружает .xlsx."""
        mock_users_sync.return_value = {
            "status": "success",
            "created_users": 1,
            "reactivated": 0,
            "deactivated": 0,
            "created_list": [{"full_name": "Новиков Н.Н.", "username": "0003_novikov_nn", "service_number": "003", "contract": "ТД-99"}],
            "updated_list": [{"full_name": "Иванов И.И.", "fields": [{"label": "Телефон", "old": "—", "new": "+7999"}]}],
            "deactivated_list": [],
            "reactivated_list": [],
        }
        mock_wp_sync.return_value = {
            "status": "success",
            "updated": 1,
            "created": 0,
            "changes": [{"full_name": "Иванов И.И.", "fields": [{"label": "Должность", "old": "Инженер", "new": "Ведущий инженер"}]}],
        }
        mock_docs_sync.return_value = {"status": "success", "updated": 0, "changes": []}

        cache.clear()
        state = run_full_staff_sync("rep123")
        self.assertEqual(state["status"], "finished")
        self.assertEqual(state["summary"]["created"], 1)
        self.assertEqual(state["summary"]["updated_work_profiles"], 1)

        # Обычный пользователь (не is_staff) не имеет доступа к API синхронизации
        self.client.force_login(self.user_existing)
        self.assertEqual(
            self.client.get(reverse("customers_app:staff_sync_status"), {"report_id": "rep123"}).status_code,
            403,
        )

        # Сотрудник ОК (is_staff + view_databaseuser) видит кнопку, статус и скачивает .xlsx
        self.user_existing.is_staff = True
        self.user_existing.save(update_fields=["is_staff"])
        self.user_existing.user_permissions.add(Permission.objects.get(codename="view_databaseuser"))
        self.client.force_login(self.user_existing)

        list_resp = self.client.get(reverse("customers_app:staff_list"))
        self.assertEqual(list_resp.status_code, 200)
        self.assertContains(list_resp, "btn-start-staff-sync")
        self.assertNotContains(list_resp, "Скрыть уволенных")

        status_resp = self.client.get(reverse("customers_app:staff_sync_status"), {"report_id": "rep123"})
        self.assertEqual(status_resp.status_code, 200)
        self.assertEqual(status_resp.json()["summary"]["created"], 1)

        export_resp = self.client.get(reverse("customers_app:staff_sync_export"), {"report_id": "rep123"})
        self.assertEqual(export_resp.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(export_resp.content))
        self.assertIn("Сводка", wb.sheetnames)
        self.assertIn("Изменения", wb.sheetnames)
        self.assertEqual(wb["Изменения"].cell(row=2, column=1).value, "Создан")

    def test_staff_list_dismissed_toggle_and_staff_detail_card(self) -> None:
        """Переключатель уволенных работает только с правом change_databaseuser, а карточка показывает новые поля."""
        wp_dism = DataBaseUserWorkProfile.objects.create(
            ref_key="emp-dism-toggle",
            date_of_employment=datetime.date(2015, 3, 1),
            date_of_dismissal=datetime.date(2026, 10, 15),
            seniority_start_date=datetime.date(2012, 1, 10),
        )
        dism_user = DataBaseUser.objects.create_user(
            username="dism_toggle_u",
            password="x",
            last_name="Уволенов",
            first_name="Тест",
            ref_key="emp-dism-toggle",
            user_work_profile=wp_dism,
            employment_contract="ТД-777",
            employment_contract_date=datetime.date(2015, 3, 1),
            is_active=False,
        )

        self.user_existing.is_staff = True
        self.user_existing.save(update_fields=["is_staff"])
        self.user_existing.user_permissions.add(Permission.objects.get(codename="view_databaseuser"))
        self.client.force_login(self.user_existing)

        # Без change_databaseuser: тумблера нет, ?show_dismissed=1 игнорируется
        html_no_perm = self.client.get(reverse("customers_app:staff_list"))
        self.assertNotContains(html_no_perm, "Показывать уволенных")
        ajax_no_perm = self.client.get(
            reverse("customers_app:staff_list"),
            {"show_dismissed": "1"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        pks_no_perm = {r["pk"] for r in ajax_no_perm.json()["data"]}
        self.assertNotIn(dism_user.pk, pks_no_perm)

        # С change_databaseuser: тумблер есть, по умолчанию уволенный скрыт, с show_dismissed=1 виден
        self.user_existing.user_permissions.add(Permission.objects.get(codename="change_databaseuser"))
        self.client.force_login(self.user_existing)

        html_with_perm = self.client.get(reverse("customers_app:staff_list"))
        self.assertContains(html_with_perm, "toggle-show-dismissed")

        ajax_default = self.client.get(
            reverse("customers_app:staff_list"),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertNotIn(dism_user.pk, {r["pk"] for r in ajax_default.json()["data"]})

        ajax_shown = self.client.get(
            reverse("customers_app:staff_list"),
            {"show_dismissed": "1"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        by_pk = {r["pk"]: r for r in ajax_shown.json()["data"]}
        self.assertIn(dism_user.pk, by_pk)
        self.assertFalse(by_pk[dism_user.pk]["is_active"])
        self.assertEqual(by_pk[dism_user.pk]["date_of_dismissal"], "15.10.2026")

        # Карточка сотрудника отображает новые поля и скрывает пароли без группы password
        detail_resp = self.client.get(reverse("customers_app:staff", kwargs={"pk": dism_user.pk}))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, "15.10.2026")
        self.assertContains(detail_resp, "ТД-777")
        self.assertContains(detail_resp, "10.01.2012")
        self.assertNotContains(detail_resp, "id_work_email_password")

        # Карточка редактирования открывается и сохраняет новые поля
        edit_url = reverse("customers_app:staff_update", kwargs={"pk": dism_user.pk})
        edit_get = self.client.get(edit_url)
        self.assertEqual(edit_get.status_code, 200)
        self.assertContains(edit_get, "id_date_of_dismissal")
        self.assertContains(edit_get, "id_employment_contract")

        edit_post = self.client.post(
            edit_url,
            data={
                "last_name": "Уволенов",
                "first_name": "Тест",
                "surname": "",
                "gender": "none",
                "type_users": "none",
                "email": "",
                "personal_phone": "",
                "internal_phone": "101",
                "address": "",
                "divisions": "none",
                "job": "none",
                "date_of_employment": "2015-03-01",
                "seniority_start_date": "2011-05-20",
                "date_of_dismissal": "2026-10-20",
                "employment_contract": "ТД-888",
                "employment_contract_date": "2015-03-01",
                "citizenship": "none",
                "series": "",
                "number": "",
                "issued_by_whom": "",
                "date_of_issue": "",
                "division_code": "",
                "snils": "",
                "oms": "",
                "inn": "",
            },
        )
        self.assertEqual(edit_post.status_code, 302)
        dism_user.refresh_from_db()
        wp_dism.refresh_from_db()
        self.assertEqual(dism_user.employment_contract, "ТД-888")
        self.assertEqual(wp_dism.date_of_dismissal, datetime.date(2026, 10, 20))
        self.assertEqual(wp_dism.seniority_start_date, datetime.date(2011, 5, 20))

    @patch("hrdepartment_app.services.celery_services._odata_fetch_all")
    def test_sync_all_hr_directories_preserves_disbanded_and_excluded(self, mock_fetch) -> None:
        """Синхронизация справочников сохраняет расформированные подразделения и исключённые должности."""
        mock_fetch.side_effect = [
            [
                {
                    "Ref_Key": "div-old-1",
                    "Parent_Key": "00000000-0000-0000-0000-000000000000",
                    "Code": "099",
                    "Description": "Старый отдел",
                    "ДатаСоздания": "2010-01-01T00:00:00",
                    "КодОКВЭД2": "51.10",
                    "Расформировано": True,
                }
            ],
            [
                {
                    "Ref_Key": "job-old-1",
                    "Description": "Старший техник (архив)",
                    "ДатаВвода": "2010-01-01T00:00:00",
                    "ДатаИсключения": "2024-05-01T00:00:00",
                    "ТрудоваяФункция_Key": "tf-1",
                    "ВведенаВШтатноеРасписание": False,
                    "ИсключенаИзШтатногоРасписания": True,
                }
            ],
            [{"Ref_Key": "tf-1", "ОКПДТРКод": "24901"}],
            [
                {
                    "Ref_Key": "harm-1",
                    "IsFolder": False,
                    "Code": "1.1",
                    "Description": "Шум",
                    "ПериодичностьОсмотра": 12,
                    "КратностьОсмотра": 1,
                }
            ],
            [
                {
                    "Ref_Key": "med-1",
                    "Description": "ООО Медцентр",
                    "ОГРН": "1234567890123",
                    "Адрес": "Москва",
                }
            ],
        ]

        res = sync_all_hr_directories()
        self.assertEqual(res["divisions"]["synced"], 1)
        self.assertEqual(res["jobs"]["synced"], 1)
        self.assertEqual(res["harmful"]["synced"], 1)
        self.assertEqual(res["medical_orgs"]["synced"], 1)

        div = Division.objects.get(ref_key="div-old-1")
        self.assertFalse(div.active)
        self.assertIn("расформировано", str(div))

        job = Job.objects.get(ref_key="job-old-1")
        self.assertTrue(job.excluded_standard_spelling)
        self.assertEqual(job.code, "24901")
        self.assertTrue(HarmfulWorkingConditions.objects.filter(ref_key="harm-1").exists())
        self.assertTrue(MedicalOrganisation.objects.filter(ref_key="med-1").exists())
