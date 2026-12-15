import datetime
import json
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from customers_app.models import (
    DataBaseUser,
    Division,
    TariffSnapshot,
    TariffSnapshotLine,
)
from customers_app.services_tariffication import (
    build_tariff_division_tree,
    export_tariff_snapshot_excel,
)


class DivisionManualStructureTests(TestCase):
    def setUp(self):
        self.user_no_perm = DataBaseUser.objects.create_user(
            username="no_perm_user",
            password="pass12345",
            first_name="Без",
            last_name="Прав",
        )
        self.user_editor = DataBaseUser.objects.create_user(
            username="div_editor",
            password="pass12345",
            first_name="Редактор",
            last_name="Структуры",
        )
        perm = Permission.objects.get(
            codename="change_division",
            content_type__app_label="customers_app",
        )
        self.user_editor.user_permissions.add(perm)

        self.div_mgmt = Division.objects.create(
            ref_key="ref-mgmt",
            code="00-001",
            name="Управление",
            tariff_group_code="1.00.00.00",
            is_manual_group_code=True,
            active=True,
        )
        self.div_acc = Division.objects.create(
            ref_key="ref-acc",
            code="00-010",
            name="Бухгалтерия",
            tariff_group_code="1.01.00.00",
            is_manual_group_code=True,
            active=True,
        )
        self.div_flight = Division.objects.create(
            ref_key="ref-flt",
            code="00-005",
            name="Летная служба",
            tariff_group_code="2.00.00.00",
            is_manual_group_code=True,
            active=True,
        )
        self.div_squad = Division.objects.create(
            ref_key="ref-sq",
            code="00-006",
            name="Летный отряд",
            tariff_group_code="2.01.00.00",
            is_manual_group_code=True,
            active=True,
        )
        self.div_hq = Division.objects.create(
            ref_key="ref-hq",
            code="00-007",
            name="Штаб",
            tariff_group_code="2.01.01.00",
            is_manual_group_code=True,
            active=True,
        )
        self.div_group4 = Division.objects.create(
            ref_key="ref-g4",
            code="00-008",
            name="Сектор 4 уровня",
            tariff_group_code="2.01.01.01",
            is_manual_group_code=True,
            active=True,
        )
        self.div_unassigned = Division.objects.create(
            ref_key="ref-new",
            code="00-002",
            name="Новое подразделение из 1С",
            tariff_group_code="00-002",
            is_manual_group_code=False,
            active=True,
        )

    def test_tree_and_excel_follow_manual_hierarchy_and_keep_1c_codes(self):
        snap = TariffSnapshot.objects.create(
            title="Тест",
            report_date=datetime.date(2026, 12, 1),
            created_by=self.user_editor,
        )
        # Создаём строки без прямых сотрудников на "Управление" (1.00.00.00), чтобы проверить авто-агрегацию родителя
        TariffSnapshotLine.objects.create(
            snapshot=snap,
            division=self.div_unassigned,
            division_code=self.div_unassigned.code,
            division_name=self.div_unassigned.name,
            job_name="Специалист",
            staff_units=Decimal("1.00"),
            base_salary=Decimal("50000.00"),
            total_accrued=Decimal("50000.00"),
        )
        TariffSnapshotLine.objects.create(
            snapshot=snap,
            division=self.div_group4,
            division_code=self.div_group4.code,
            division_name=self.div_group4.name,
            job_name="Инженер",
            staff_units=Decimal("1.00"),
            base_salary=Decimal("80000.00"),
            total_accrued=Decimal("80000.00"),
        )
        TariffSnapshotLine.objects.create(
            snapshot=snap,
            division=self.div_acc,
            division_code=self.div_acc.code,
            division_name=self.div_acc.name,
            job_name="Бухгалтер",
            staff_units=Decimal("1.00"),
            base_salary=Decimal("70000.00"),
            total_accrued=Decimal("70000.00"),
        )
        TariffSnapshotLine.objects.create(
            snapshot=snap,
            division=self.div_flight,
            division_code=self.div_flight.code,
            division_name=self.div_flight.name,
            job_name="Зам летного директора",
            staff_units=Decimal("1.00"),
            base_salary=Decimal("120000.00"),
            total_accrued=Decimal("120000.00"),
        )

        lines = list(snap.lines.select_related("division").order_by("id"))
        tree = build_tariff_division_tree(lines)

        names = [n["name"] for n in tree]
        codes = [n["code"] for n in tree]
        levels = [n["level"] for n in tree]

        self.assertEqual(
            names,
            [
                "Управление",
                "Бухгалтерия",
                "Летная служба",
                "Летный отряд",
                "Штаб",
                "Сектор 4 уровня",
                "Новое подразделение из 1С",
            ],
        )
        # Везде отображаются именно коды 1С, а не 1.01.00.00
        self.assertEqual(
            codes,
            ["00-001", "00-010", "00-005", "00-006", "00-007", "00-008", "00-002"],
        )
        self.assertEqual(levels, [0, 1, 0, 1, 2, 3, 0])

        wb = export_tariff_snapshot_excel(snap)
        ws = wb["Тарификация"]
        col_a_and_b = [
            (ws.cell(row=r, column=1).value, (ws.cell(row=r, column=2).value or "").strip())
            for r in range(5, ws.max_row + 1)
            if ws.cell(row=r, column=1).value
        ]
        self.assertEqual(
            col_a_and_b,
            [
                ("00-001", "Управление"),
                ("00-010", "Бухгалтерия"),
                ("00-005", "Летная служба"),
                ("00-006", "Летный отряд"),
                ("00-007", "Штаб"),
                ("00-008", "Сектор 4 уровня"),
                ("00-002", "Новое подразделение из 1С"),
            ],
        )
        # Сотрудник верхнего подразделения "Летная служба" должен идти ДО дочернего "Летный отряд"
        rows_labels = [
            (ws.cell(row=r, column=2).value or "").strip() or (ws.cell(row=r, column=3).value or "").strip()
            for r in range(5, ws.max_row + 1)
        ]
        self.assertLess(
            rows_labels.index("Зам летного директора"),
            rows_labels.index("Летный отряд"),
        )

    def test_editor_permissions_and_save(self):
        url_ed = reverse("customers_app:division_structure_editor")
        url_save = reverse("customers_app:division_structure_save")

        self.client.force_login(self.user_no_perm)
        self.assertEqual(self.client.get(url_ed).status_code, 403)
        self.assertEqual(
            self.client.post(
                url_save,
                data=json.dumps({"items": [], "unassigned_ids": []}),
                content_type="application/json",
            ).status_code,
            403,
        )

        self.client.force_login(self.user_editor)
        self.assertEqual(self.client.get(url_ed).status_code, 200)

        resp = self.client.post(
            url_save,
            data=json.dumps(
                {
                    "items": [
                        {"id": self.div_mgmt.pk, "group_code": "1.00.00.00"},
                        {"id": self.div_unassigned.pk, "group_code": "1.01.00.00"},
                    ],
                    "unassigned_ids": [self.div_acc.pk],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])

        self.div_unassigned.refresh_from_db()
        self.div_acc.refresh_from_db()
        self.assertTrue(self.div_unassigned.is_manual_group_code)
        self.assertEqual(self.div_unassigned.tariff_group_code, "1.01.00.00")
        self.assertFalse(self.div_acc.is_manual_group_code)
        self.assertEqual(self.div_acc.tariff_group_code, "00-010")

    @patch("hrdepartment_app.services.celery_services._odata_fetch_all")
    def test_1c_sync_preserves_manual_group_code(self, mock_odata):
        from hrdepartment_app.services.celery_services import sync_divisions_from_1c

        mock_odata.return_value = [
            {
                "Ref_Key": "ref-mgmt",
                "Code": "99-999",
                "Description": "Управление",
                "Parent_Key": "00000000-0000-0000-0000-000000000000",
                "Расформировано": False,
            },
            {
                "Ref_Key": "ref-new",
                "Code": "88-888",
                "Description": "Новое подразделение из 1С",
                "Parent_Key": "00000000-0000-0000-0000-000000000000",
                "Расформировано": False,
            },
        ]
        res = sync_divisions_from_1c()
        self.assertEqual(res["status"], "success")

        self.div_mgmt.refresh_from_db()
        self.div_unassigned.refresh_from_db()
        # Ручной код сохранён, несмотря на изменение Code в 1С
        self.assertEqual(self.div_mgmt.code, "99-999")
        self.assertTrue(self.div_mgmt.is_manual_group_code)
        self.assertEqual(self.div_mgmt.tariff_group_code, "1.00.00.00")
        # Неразмещённое подразделение получило новый код 1С по умолчанию
        self.assertEqual(self.div_unassigned.code, "88-888")
        self.assertFalse(self.div_unassigned.is_manual_group_code)
        self.assertEqual(self.div_unassigned.tariff_group_code, "88-888")
