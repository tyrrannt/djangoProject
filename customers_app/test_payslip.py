import hashlib
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from customers_app.models import DataBaseUser, DataBaseUserWorkProfile, Division, Job
from customers_app.services_payslip import render_payslip_html


class Payslip1CTests(TestCase):
    def setUp(self):
        self.div = Division.objects.create(code="01", name="Информационно-аналитический отдел")
        self.job = Job.objects.create(name="Руководитель отдела")
        self.wp = DataBaseUserWorkProfile.objects.create(divisions=self.div, job=self.job)
        self.user = DataBaseUser.objects.create_user(
            username="shakirov_t",
            password="pass12345",
            first_name="Виталий",
            last_name="Шакиров",
            surname="Рустамович",
            service_number="184",
            person_ref_key="11111111-1111-1111-1111-111111111111",
            passphrase=hashlib.sha256(b"secret123").hexdigest(),
            user_work_profile=self.wp,
        )

    @patch("customers_app.services_payslip.get_worked_out_by_the_workers")
    @patch("customers_app.services_payslip.get_chart_of_calculation_types")
    @patch("customers_app.services_payslip._safe_odata_get")
    def test_payslip_renders_1c_layout_and_piecework_table(self, mock_odata, mock_calc, mock_wt):
        mock_calc.side_effect = lambda k: {
            "calc-oklad": "Оплата по окладу",
            "calc-sdel": "Сдельные наряды",
        }.get(k, "Начисление")
        mock_wt.return_value = (18, 143, 18.0)

        def odata_router(path):
            if "AccumulationRegister_НачисленияУдержанияПоСотрудникам_RecordType" in path and "Period eq" in path:
                return {
                    "value": [
                        {
                            "Active": True,
                            "Period": "2026-11-01T00:00:00",
                            "ДатаНачала": "2026-11-01T00:00:00",
                            "ДатаОкончания": "2026-11-30T00:00:00",
                            "ГруппаНачисленияУдержанияВыплаты": "Начислено",
                            "НачислениеУдержание": "calc-oklad",
                            "Сотрудник_Key": "emp-guid-1",
                            "Сумма": 180000,
                        },
                        {
                            "Active": True,
                            "Period": "2026-11-01T00:00:00",
                            "ГруппаНачисленияУдержанияВыплаты": "Начислено",
                            "НачислениеУдержание": "calc-sdel",
                            "Сотрудник_Key": "emp-guid-1",
                            "Сумма": 13300,
                        },
                        {
                            "Active": True,
                            "Period": "2026-11-01T00:00:00",
                            "ГруппаНачисленияУдержанияВыплаты": "Удержано",
                            "НачислениеУдержание": "НДФЛ",
                            "Сотрудник_Key": "emp-guid-1",
                            "Сумма": 25129,
                        },
                    ]
                }
            if "AccumulationRegister_ВзаиморасчетыССотрудниками_RecordType" in path and "Выплачено" in path:
                return {
                    "value": [
                        {
                            "Active": True,
                            "Period": "2026-11-01T00:00:00",
                            "Recorder": "doc-bank-1",
                            "Recorder_Type": "StandardODATA.Document_ВедомостьНаВыплатуЗарплатыВБанк",
                            "ВидВзаиморасчетов": "ЗаПервуюПоловинуМесяца",
                            "СуммаВзаиморасчетов": 78200,
                        },
                        {
                            "Active": True,
                            "Period": "2026-11-01T00:00:00",
                            "Recorder": "doc-bank-2",
                            "Recorder_Type": "StandardODATA.Document_ВедомостьНаВыплатуЗарплатыВБанк",
                            "ВидВзаиморасчетов": "ЗарплатаЗаМесяц",
                            "СуммаВзаиморасчетов": 89971,
                        },
                    ]
                }
            if "Document_ВедомостьНаВыплатуЗарплатыВБанк" in path:
                return {
                    "value": [
                        {"Ref_Key": "doc-bank-1", "Number": "000525", "Date": "2026-11-27T00:00:00"},
                        {"Ref_Key": "doc-bank-2", "Number": "000541", "Date": "2026-12-15T00:00:00"},
                    ]
                }
            if "InformationRegister_ПлановыйФОТ" in path:
                return {"value": [{"Period": "2026-01-01T00:00:00", "ВкладВФОТ": 200000, "Начисление_Key": "calc-oklad"}]}
            if "Document_ДанныеДляРасчетаЗарплаты" in path:
                return {
                    "value": [
                        {
                            "Ref_Key": "pw-doc-1",
                            "Сотрудник_Key": "00000000-0000-0000-0000-000000000000",
                            "ФизическиеЛица": [{"ФизическоеЛицо_Key": self.user.person_ref_key}],
                            "ВыполненныеРаботы": [
                                {
                                    "LineNumber": "1",
                                    "Сотрудник_Key": "00000000-0000-0000-0000-000000000000",
                                    "ВидРабот_Key": "work-1",
                                    "Расценка": 3325,
                                    "ОбъемВыполненныхРабот": 4,
                                    "Сумма": 13300,
                                }
                            ],
                        }
                    ]
                }
            if "Catalog_ВидыРаботСотрудников" in path:
                return {"value": [{"Ref_Key": "work-1", "Description": "ОДИН ДЕНЬ ФОРМЫ ПО КК"}]}
            if "Period ge" in path and "НачисленияУдержанияПоСотрудникам" in path:
                return {"value": [{"Active": True, "Сумма": 193300, "УчитыватьВРаспределенииНДФЛ": True}]}
            if "Period ge" in path and "ВзаиморасчетыССотрудниками" in path:
                return {"value": []}
            if "ВзаиморасчетыССотрудниками_RecordType" in path and "RecordType" in path:
                return {
                    "value": [
                        {"Active": True, "Period": "2026-11-01T00:00:00", "RecordType": "Receipt", "СуммаВзаиморасчетов": 193300},
                        {"Active": True, "Period": "2026-11-01T00:00:00", "RecordType": "Receipt", "СуммаВзаиморасчетов": -25129},
                        {"Active": True, "Period": "2026-11-01T00:00:00", "RecordType": "Expense", "СуммаВзаиморасчетов": 78200},
                        {"Active": True, "Period": "2026-11-01T00:00:00", "RecordType": "Expense", "СуммаВзаиморасчетов": 89971},
                    ]
                }
            return {"value": []}

        mock_odata.side_effect = odata_router

        html = render_payslip_html("11", "2026", self.user)
        self.assertIn("РАСЧЕТНЫЙ ЛИСТОК ЗА НОЯБРЬ 2026", html)
        self.assertIn("Шакиров Виталий Рустамович (184)", html)
        self.assertIn("200 000", html)
        self.assertIn("вед. № 525 от 27.11.26", html)
        self.assertIn("ОДИН ДЕНЬ ФОРМЫ ПО КК", html)
        self.assertIn("3 325,000", html)
        self.assertIn("13 300,00", html)

        self.client.force_login(self.user)
        resp = self.client.get(
            reverse("customers_app:profile", args=[self.user.pk]),
            {"CY": "2026", "CM": "11", "PX": "secret123"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertIn("ОДИН ДЕНЬ ФОРМЫ ПО КК", resp.json()["html"])
        self.assertIn("89 971,00", resp.json()["html"])

        # Проверка PDF
        pdf_resp = self.client.get(reverse("customers_app:payslip_pdf"), {"CY": "2026", "CM": "11"})
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp["Content-Type"], "application/pdf")
        self.assertTrue(pdf_resp.content.startswith(b"%PDF-"))
