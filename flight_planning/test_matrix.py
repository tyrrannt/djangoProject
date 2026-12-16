import datetime
import io
import json

import openpyxl
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from customers_app.models import DataBaseUser, DataBaseUserWorkProfile, Job
from flight_planning.models import (
    CrewMember,
    EmployeeStatusRecord,
    EmployeeStatusType,
    FlightCrew,
    MatrixPilotRow,
    PeriodicCheckRecord,
    PeriodicCheckType,
    PilotAssignment,
    PilotDayCell,
    PsrPoint,
    SchedulePreset,
)
from flight_planning.services_matrix import (
    apply_preset_batch,
    compute_preset_segments,
    ensure_default_matrix_data,
    import_matrix_from_excel,
)
from hrdepartment_app.models import PlaceProductionActivity, ReportCard


class FlightPlanningMatrixTests(TestCase):
    def setUp(self):
        self.planner = DataBaseUser.objects.create_user(
            username="planner_u",
            password="pass12345",
            first_name="Иван",
            last_name="Планировщик",
        )
        perm = Permission.objects.get(
            codename="can_manage_flight_planning",
            content_type__app_label="flight_planning",
        )
        self.planner.user_permissions.add(perm)

        self.pilot1 = DataBaseUser.objects.create_user(
            username="pilot1_u",
            password="pass12345",
            first_name="Пётр",
            last_name="Иванов",
            birthday=datetime.date(1985, 1, 10),
        )
        self.pilot2 = DataBaseUser.objects.create_user(
            username="pilot2_u",
            password="pass12345",
            first_name="Сергей",
            last_name="Петров",
        )
        self.mpd = PlaceProductionActivity.objects.create(
            name='ОП МПД "Мячково"',
            short_name="Мяч",
            in_planning=True,
        )
        self.mpd2 = PlaceProductionActivity.objects.create(
            name='МПД "Пенза"',
            short_name="Пен",
            in_planning=True,
            color="#FFC1C1",
        )
        ensure_default_matrix_data()
        self.psr = PsrPoint.objects.filter(mpd=self.mpd).first()

    def test_default_presets_and_calendar_month_calculation(self):
        p_std = SchedulePreset.objects.get(name__startswith="Стандартный цикл")
        segs, end_d, total = compute_preset_segments(p_std, datetime.date(2026, 5, 1), cycles=1)
        self.assertEqual(total, 66)
        self.assertEqual(end_d, datetime.date(2026, 7, 5))

        p_mon = SchedulePreset.objects.get(name__startswith="Месячный цикл")
        # Май: 31 день полётов + 1 дорога + 29 резерв + 1 дорога = 62 дня
        segs_may, end_may, total_may = compute_preset_segments(p_mon, datetime.date(2026, 5, 1), cycles=1)
        self.assertEqual(segs_may[0]["days"], 31)
        self.assertEqual(total_may, 62)

        # Июнь: 30 дней полётов + 1 + 29 + 1 = 61 день
        segs_jun, end_jun, total_jun = compute_preset_segments(p_mon, datetime.date(2026, 6, 1), cycles=1)
        self.assertEqual(segs_jun[0]["days"], 30)
        self.assertEqual(total_jun, 61)

    def test_batch_preset_apply_syncs_to_flight_and_respects_vacations(self):
        vac_type = EmployeeStatusType.objects.create(
            name="Отпуск",
            code="VACATION",
            color="#f59e0b",
            is_blocking=True,
            is_active=True,
        )
        EmployeeStatusRecord.objects.create(
            employee=self.pilot1,
            status_type=vac_type,
            start_date=datetime.date(2026, 5, 5),
            end_date=datetime.date(2026, 5, 6),
        )
        p_std = SchedulePreset.objects.get(name__startswith="Стандартный цикл")
        res = apply_preset_batch(
            preset=p_std,
            mpd=self.mpd,
            psr_point=self.psr,
            items=[
                {"pilot": self.pilot1, "start_date": datetime.date(2026, 5, 1), "cycles": 1, "role": "commander"},
                {"pilot": self.pilot2, "start_date": datetime.date(2026, 5, 2), "cycles": 1, "role": "copilot"},
            ],
            skip_existing_statuses=True,
            created_by=self.planner,
        )
        self.assertEqual(res["pilots"], 2)
        self.assertEqual(res["skipped_conflicts"], 2)  # 5 и 6 мая для pilot1 пропущены

        # На 2 мая (2-й день цикла у pilot1 — полёты) должно появиться назначение в /flight/
        pa1 = PilotAssignment.objects.get(pilot=self.pilot1, date=datetime.date(2026, 5, 2))
        self.assertEqual(pa1.mpd, self.mpd)
        self.assertEqual(pa1.crew.flight_type, "standard")

        # На 24 мая (1 дорога + 22 полёта + 1 дорога = 24 -> 25 мая первый день ПСР)
        pa_psr = PilotAssignment.objects.get(pilot=self.pilot1, date=datetime.date(2026, 5, 25))
        self.assertEqual(pa_psr.crew.flight_type, "psr")
        self.assertEqual(pa_psr.crew.psr_point, self.psr)

        # На 5 мая отпуск не затёрт
        self.assertFalse(PilotDayCell.objects.filter(pilot=self.pilot1, date=datetime.date(2026, 5, 5)).exists())

    def test_excel_template_import_and_views(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.cell(5, 11, datetime.datetime(2026, 6, 1))
        ws.cell(5, 12, datetime.datetime(2026, 6, 2))
        ws.cell(6, 1, "1")
        ws.cell(6, 2, "Мяч")
        c_hdr = ws.cell(6, 3, 'ОП МПД "Мячково"')
        c_hdr.fill = openpyxl.styles.PatternFill(start_color="FFFFD966", end_color="FFFFD966", fill_type="solid")
        ws.cell(6, 4, "КВС")
        ws.cell(6, 5, "Иванов Пётр")
        ws.cell(6, 8, "Москва")
        ws.cell(6, 9, "100:00")
        ws.cell(6, 10, 14)
        c1 = ws.cell(6, 11, "1")
        c1.comment = openpyxl.comments.Comment("Вылет утром", "Planner")
        ws.cell(6, 12, "ПСР")
        # Ячейка 3 июня: сотрудник из Мячково, но ячейка окрашена в цвет МПД "Пенза" (#FFC1C1)
        ws.cell(5, 13, datetime.datetime(2026, 6, 3))
        c3 = ws.cell(6, 13, "1")
        c3.fill = openpyxl.styles.PatternFill(start_color="FFFFC1C1", end_color="FFFFC1C1", fill_type="solid")

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        res = import_matrix_from_excel(buf, created_by=self.planner)
        self.assertEqual(res["imported_pilots"], 1)
        self.assertEqual(res["imported_cells"], 3)
        self.assertEqual(res["imported_comments"], 1)
        self.assertTrue(MatrixPilotRow.objects.filter(pilot=self.pilot1, home_city="Москва").exists())
        self.assertTrue(FlightCrew.objects.filter(mpd=self.mpd, date=datetime.date(2026, 6, 2), flight_type="psr").exists())
        # На 3 июня пилот назначен на МПД "Пенза" по цвету ячейки
        pa_penza = PilotAssignment.objects.get(pilot=self.pilot1, date=datetime.date(2026, 6, 3))
        self.assertEqual(pa_penza.mpd, self.mpd2)
        self.assertTrue(any(d["mpd_id"] == self.mpd.pk and d["new_color"] == "#FFD966" for d in res["color_diffs"]))

        self.client.force_login(self.planner)
        self.assertEqual(self.client.get(reverse("flight_planning:matrix_planning")).status_code, 200)
        self.assertEqual(self.client.get(reverse("flight_planning:matrix_settings")).status_code, 200)
        resp = self.client.post(
            reverse("flight_planning:api_matrix_cell_save"),
            data=json.dumps(
                {
                    "pilot_id": self.pilot1.pk,
                    "dates": ["2026-06-03"],
                    "code": "Х",
                    "comment": "Дорога домой",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])

        # Деактивация ПСР: пропадает из списка выбора, но существующие движения в матрице остаются видимыми
        t_resp = self.client.post(
            reverse("flight_planning:api_matrix_psr_toggle"),
            data=json.dumps({"id": self.psr.pk}),
            content_type="application/json",
        )
        self.assertEqual(t_resp.status_code, 200)
        self.assertFalse(t_resp.json()["is_active"])

        mat_resp = self.client.get(reverse("flight_planning:matrix_planning") + "?start=2026-06-01&months=1")
        self.assertEqual(mat_resp.status_code, 200)
        self.assertNotIn(self.psr, mat_resp.context["psr_points"])
        row_days = mat_resp.context["matrix_rows"][0]["days"]
        self.assertEqual(row_days[1]["code"], "ПСР")

        # Проверка нарастающего налёта (100:00 старт + 2:30 полёт = 102:30) и произвольного интервала КПК
        f_resp = self.client.post(
            reverse("flight_planning:api_matrix_cell_save"),
            data=json.dumps(
                {
                    "pilot_id": self.pilot1.pk,
                    "date_from": "2026-06-04",
                    "date_to": "2026-06-05",
                    "code": "1",
                    "mpd_id": self.mpd.pk,
                    "flight_time": "1:15",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(f_resp.status_code, 200)

        kpk_type = EmployeeStatusType.objects.create(name="КПК", code="KPK", color="#fde047", is_blocking=True)
        k_resp = self.client.post(
            reverse("flight_planning:api_matrix_cell_save"),
            data=json.dumps(
                {
                    "pilot_id": self.pilot1.pk,
                    "date_from": "2026-06-10",
                    "date_to": "2026-06-12",
                    "status_type_id": kpk_type.pk,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(k_resp.status_code, 200)

        mat_resp2 = self.client.get(reverse("flight_planning:matrix_planning") + "?start=2026-06-01&months=1")
        row0 = mat_resp2.context["matrix_rows"][0]
        self.assertEqual(row0["total_hours_str"], "102:30")
        self.assertEqual(row0["days"][9]["code"], "КПК")
        today_d = datetime.date.today()
        expected_age = str(today_d.year - 1985 - ((today_d.month, today_d.day) < (1, 10)))
        self.assertEqual(row0["age"], expected_age)

        # Очистка назначенного мероприятия (КПК 11 июня) и резерва
        clr_resp = self.client.post(
            reverse("flight_planning:api_matrix_cell_save"),
            data=json.dumps(
                {
                    "pilot_id": self.pilot1.pk,
                    "date_from": "2026-06-11",
                    "date_to": "2026-06-11",
                    "code": "",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(clr_resp.status_code, 200)
        mat_resp3 = self.client.get(reverse("flight_planning:matrix_planning") + "?start=2026-06-01&months=1")
        row0_after = mat_resp3.context["matrix_rows"][0]
        self.assertEqual(row0_after["days"][9]["code"], "КПК")   # 10 июня осталось
        self.assertEqual(row0_after["days"][10]["code"], "")     # 11 июня очищено
        self.assertEqual(row0_after["days"][11]["code"], "КПК")  # 12 июня осталось

        # Проверка обратной синхронизации: экипаж, созданный в /flight/ (бортмеханик pilot2), появляется в матрице
        crew_direct = FlightCrew.objects.create(mpd=self.mpd, date=datetime.date(2026, 6, 15), flight_type="standard")
        CrewMember.objects.create(crew=crew_direct, member=self.pilot2, role="flight_engineer")
        mat_resp4 = self.client.get(reverse("flight_planning:matrix_planning") + "?start=2026-06-01&months=1")
        rows_by_pid = {r["pilot"].pk: r for r in mat_resp4.context["matrix_rows"]}
        self.assertIn(self.pilot2.pk, rows_by_pid)
        self.assertEqual(rows_by_pid[self.pilot2.pk]["days"][14]["code"], "1")

        # Проверка фильтрации только членов лётных экипажей в pilots_catalog и сортировки ПИ -> КВС -> ВП -> БМ-И -> БМ
        job_pi = Job.objects.create(name="Пилот-инструктор")
        job_buh = Job.objects.create(name="Бухгалтер")
        wp_pi = DataBaseUserWorkProfile.objects.create(job=job_pi)
        wp_buh = DataBaseUserWorkProfile.objects.create(job=job_buh)
        u_pi = DataBaseUser.objects.create_user(
            username="pi_u", password="p1", first_name="Алексей", last_name="Яковлев", user_work_profile=wp_pi
        )
        u_buh = DataBaseUser.objects.create_user(
            username="buh_u", password="p1", first_name="Ольга", last_name="Бухгалтер", user_work_profile=wp_buh
        )
        MatrixPilotRow.objects.create(pilot=u_pi, mpd=self.mpd, crew_number="1", role="pilot_instructor")
        MatrixPilotRow.objects.filter(pilot=self.pilot1).update(crew_number="1", role="commander")
        MatrixPilotRow.objects.filter(pilot=self.pilot2).update(crew_number="1", role="flight_engineer")

        mat_resp5 = self.client.get(reverse("flight_planning:matrix_planning") + "?start=2026-06-01&months=1")
        cat_ids = {p["id"] for p in mat_resp5.context["pilots_catalog"]}
        self.assertIn(u_pi.pk, cat_ids)
        self.assertNotIn(u_buh.pk, cat_ids)
        ordered_roles = [r["role_code"] for r in mat_resp5.context["matrix_rows"]]
        self.assertEqual(ordered_roles, ["pilot_instructor", "commander", "flight_engineer"])

        # Проверка интеграции с Табелем (ReportCard) и Периодическими проверками (PeriodicCheckRecord)
        ReportCard.objects.create(employee=self.pilot1, report_card_day=datetime.date(2026, 6, 20), record_type="18")
        ReportCard.objects.create(employee=self.pilot1, report_card_day=datetime.date(2026, 6, 21), record_type="12")
        ReportCard.objects.create(employee=self.pilot1, report_card_day=datetime.date(2026, 6, 22), record_type="16")
        ReportCard.objects.create(employee=self.pilot1, report_card_day=datetime.date(2026, 6, 23), record_type="5")
        ReportCard.objects.create(employee=self.pilot1, report_card_day=datetime.date(2026, 6, 28), record_type="14")
        ReportCard.objects.create(employee=self.pilot1, report_card_day=datetime.date(2026, 6, 29), record_type="15")
        ct_vl = PeriodicCheckType.objects.create(name="ВЛЭК", code="ВЛ", validity_months=12)
        ct_pl = PeriodicCheckType.objects.create(name="Полугодовая", code="ПЛ", validity_months=6)
        PeriodicCheckRecord.objects.create(
            employee=self.pilot1,
            check_type=ct_vl,
            start_date=datetime.date(2026, 6, 24),
            end_date=datetime.date(2027, 6, 24),
        )
        PeriodicCheckRecord.objects.create(
            employee=self.pilot1,
            check_type=ct_pl,
            start_date=datetime.date(2025, 12, 26),
            end_date=datetime.date(2026, 6, 26),
        )

        mat_resp6 = self.client.get(reverse("flight_planning:matrix_planning") + "?start=2026-06-01&months=1")
        p1_row = {r["pilot"].pk: r for r in mat_resp6.context["matrix_rows"]}[self.pilot1.pk]
        p1_days = p1_row["days"]
        self.assertEqual(p1_days[19]["code"], "ОТ")
        self.assertEqual(p1_days[20]["code"], "от")
        self.assertEqual(p1_days[21]["code"], "Б")
        self.assertEqual(p1_days[22]["code"], "уо")
        self.assertEqual(p1_days[23]["code"], "ВЛ")
        self.assertEqual(p1_days[27]["code"], "СП")
        self.assertEqual(p1_days[28]["code"], "К")
        self.assertEqual({c["code"] for c in p1_row["checks_summary"]}, {"ВЛ", "ПЛ"})
        self.assertTrue(p1_days[25]["expiring_status"])
        self.assertIn("ПЛ", p1_days[25]["expiring_title"])
        self.assertContains(mat_resp6, "checks-indicator")
        self.assertContains(mat_resp6, "cell-expire-")
        self.assertContains(mat_resp6, "btnToggleRadar")
        self.assertContains(mat_resp6, "matrixRadarPanel")
        self.assertContains(mat_resp6, "matrixLayerSwitcher")
        self.assertContains(mat_resp6, 'data-layer="flight"')
        self.assertContains(mat_resp6, 'data-layer="checks"')
        self.assertContains(mat_resp6, 'data-layer="hr"')
        self.assertGreater(mat_resp6.context["layer_counts"]["hr"], 0)
        self.assertGreater(mat_resp6.context["layer_counts"]["checks"], 0)
        self.assertGreater(mat_resp6.context["layer_counts"]["flight"], 0)

        # Проверка наложения слоёв на один день: полёт (flight) поверх табеля (hr)
        PilotDayCell.objects.create(pilot=self.pilot1, date=datetime.date(2026, 6, 20), code="1", mpd=self.mpd)
        mat_resp7 = self.client.get(reverse("flight_planning:matrix_planning") + "?start=2026-06-01&months=1")
        p1_day20 = {r["pilot"].pk: r["days"] for r in mat_resp7.context["matrix_rows"]}[self.pilot1.pk][19]
        self.assertEqual(p1_day20["code"], "1")
        self.assertTrue(p1_day20["has_multi_layers"])
        layers_20 = json.loads(p1_day20["layers_json"])
        self.assertEqual(layers_20["flight"]["code"], "1")
        self.assertEqual(layers_20["hr"]["code"], "ОТ")

        # Проверка дочерних МПД у ПСР и обязательности psr_id при сохранении кода ПСР
        psr_save_resp = self.client.post(
            reverse("flight_planning:api_matrix_psr_save"),
            data=json.dumps(
                {
                    "id": self.psr.pk,
                    "mpd_id": self.mpd.pk,
                    "child_mpd_ids": [self.mpd2.pk],
                    "name": self.psr.name,
                    "short_code": self.psr.short_code,
                    "color": self.psr.color,
                    "is_active": True,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(psr_save_resp.status_code, 200)
        self.assertIn(self.mpd2.pk, list(self.psr.child_mpds.values_list("pk", flat=True)))

        psr_err_resp = self.client.post(
            reverse("flight_planning:api_matrix_cell_save"),
            data=json.dumps({"pilot_id": self.pilot1.pk, "dates": ["2026-06-27"], "code": "ПСР"}),
            content_type="application/json",
        )
        self.assertEqual(psr_err_resp.status_code, 400)

    def test_lpk_access_levels_and_my_schedule_tabs(self):
        from flight_planning.permissions import can_view_flight_planning, can_view_my_schedule

        other_u = DataBaseUser.objects.create_user(username="other_u", password="p1", first_name="Иван", last_name="Прочий")
        self.assertFalse(can_view_flight_planning(other_u))
        self.assertFalse(can_view_my_schedule(other_u))

        self.client.force_login(other_u)
        self.assertEqual(self.client.get(reverse("flight_planning:my_schedule")).status_code, 403)
        self.assertEqual(self.client.get(reverse("flight_planning:planning_table")).status_code, 403)
        self.assertEqual(self.client.get(reverse("flight_planning:weather_hub")).status_code, 403)

        # Сотрудник, включённый в активную матрицу планирования, видит только «Мой график»
        MatrixPilotRow.objects.create(pilot=self.pilot1, mpd=self.mpd, role="commander", is_active=True)
        self.assertFalse(can_view_flight_planning(self.pilot1))
        self.assertTrue(can_view_my_schedule(self.pilot1))

        ct_vl = PeriodicCheckType.objects.create(name="ВЛЭК", code="ВЛ", validity_months=12)
        PeriodicCheckRecord.objects.create(
            employee=self.pilot1,
            check_type=ct_vl,
            start_date=datetime.date(2026, 6, 1),
            end_date=datetime.date(2027, 6, 1),
        )
        ReportCard.objects.create(employee=self.pilot1, report_card_day=datetime.date(2026, 6, 10), record_type="14")

        self.client.force_login(self.pilot1)
        self.assertEqual(self.client.get(reverse("flight_planning:planning_table")).status_code, 403)
        self.assertEqual(self.client.get(reverse("flight_planning:employee_status_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("flight_planning:periodic_check_list")).status_code, 403)

        my_resp = self.client.get(reverse("flight_planning:my_schedule") + "?year=2026&month=6")
        self.assertEqual(my_resp.status_code, 200)
        self.assertContains(my_resp, "Периодические мероприятия")
        self.assertContains(my_resp, "Мои состояния")
        self.assertContains(my_resp, "Мой график")
        self.assertNotContains(my_resp, "График экипажей")
        self.assertContains(my_resp, "Служебная поездка")
        self.assertContains(my_resp, "Июнь 2026")

        # Утверждённый документ: сотрудник из матрицы может открыть печатную форму А4, а черновик — нет (403)
        from flight_planning.models import FlightPlanningDocument
        doc_approved = FlightPlanningDocument.objects.create(
            number="12-01/2026", year=2026, month=6, status="approved", author=self.planner, snapshot_data={"rows": []}
        )
        doc_draft = FlightPlanningDocument.objects.create(
            number="12-02/2026", year=2026, month=6, status="draft", author=self.planner, snapshot_data={"rows": []}
        )
        self.assertEqual(self.client.get(reverse("flight_planning:document_print", args=[doc_approved.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("flight_planning:document_print", args=[doc_draft.pk])).status_code, 403)

    def test_document_draft_save_rollback_and_compare(self):
        from flight_planning.models import FlightPlanningDocument
        from flight_planning.services import approve_planning_document, create_planning_document
        from flight_planning.services_matrix import apply_matrix_cells

        self.client.force_login(self.planner)
        d1 = datetime.date(2026, 7, 10)
        apply_matrix_cells(
            pilot=self.pilot1, dates=[d1], code="1", mpd=self.mpd, psr_point=None,
            role="commander", comment="План v1", color="", updated_by=self.planner,
        )
        doc_v1 = create_planning_document(2026, 7, self.planner, reason="План на июль")
        approve_planning_document(doc_v1, self.planner)

        # Вариант 2 (черновик через endpoint)
        apply_matrix_cells(
            pilot=self.pilot1, dates=[d1], code="1", mpd=self.mpd2, psr_point=None,
            role="commander", comment="Вариант 2", color="", updated_by=self.planner,
        )
        r_draft = self.client.post(
            reverse("flight_planning:document_create"),
            {"year": 2026, "month": 7, "reason": "Вариант 2", "status": "draft"},
        )
        self.assertEqual(r_draft.status_code, 200)
        doc_v2 = FlightPlanningDocument.objects.get(pk=r_draft.json()["document_id"])
        self.assertEqual(doc_v2.status, "draft")

        # Сравнение двух версий
        cmp_resp = self.client.get(
            reverse("flight_planning:document_compare") + f"?year=2026&month=7&doc_a={doc_v1.pk}&doc_b={doc_v2.pk}"
        )
        self.assertEqual(cmp_resp.status_code, 200)
        self.assertGreater(len(cmp_resp.context["diff_items"]), 0)
        first_diff = cmp_resp.context["diff_items"][0]
        self.assertIn("old_value", first_diff)
        self.assertIn("new_value", first_diff)
        self.assertTrue(first_diff.get("actor_display"))
        self.assertTrue(cmp_resp.context["meta_b"].get("author_name"))

        # Откат к утверждённой версии v1 (должна создаться автоматическая резервная копия)
        rb_resp = self.client.post(reverse("flight_planning:document_rollback", args=[doc_v1.pk]))
        self.assertEqual(rb_resp.status_code, 302)
        cell_after = PilotDayCell.objects.get(pilot=self.pilot1, date=d1)
        self.assertEqual(cell_after.mpd_id, self.mpd.pk)
        pa_after = PilotAssignment.objects.get(pilot=self.pilot1, date=d1)
        self.assertEqual(pa_after.mpd_id, self.mpd.pk)
        self.assertGreaterEqual(FlightPlanningDocument.objects.filter(year=2026, month=7, status="draft").count(), 2)
