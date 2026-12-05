# -*- coding: utf-8 -*-
"""Сервис расчёта и формирования приказа о ежеквартальной премии за выслугу лет."""

import datetime
import io
import logging
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlencode

import openpyxl
import requests
from dateutil.relativedelta import relativedelta
from decouple import config
from django.db import transaction
from django.db.models import Q
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

from customers_app.models import AccessLevel, DataBaseUser, DocumentSigner, StaffCategory
from hrdepartment_app.hrdepartment_util import number_to_words_rub
from hrdepartment_app.models import (
    DocumentsOrder,
    OrderDescription,
    QuarterlyBonusOrder,
    QuarterlyBonusOrderItem,
)

logger = logging.getLogger(__name__)

ODATA_1C_ZUP_BASE = "http://{host}/72095052-970f-11e3-84fb-00e05301b4e4/odata/standard.odata"

QUARTER_META: Dict[int, Tuple[str, int, int, str]] = {
    1: ("I", 3, 31, "март"),
    2: ("II", 6, 30, "июнь"),
    3: ("III", 9, 30, "сентябрь"),
    4: ("IV", 12, 31, "декабрь"),
}


def get_quarter_info(year: int, quarter: int) -> Tuple[str, datetime.date, str]:
    """Возвращает римский номер квартала, дату окончания и текст месяца выплаты."""
    roman, month, day, month_name = QUARTER_META.get(int(quarter), QUARTER_META[3])
    return roman, datetime.date(year, month, day), f"{month_name} {year} г."


def format_rub_spaced(value: Decimal) -> str:
    """Форматирует денежную сумму в виде '1 122 894,67'."""
    q = Decimal(value or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    formatted = f"{q:,.2f}".replace(",", " ").replace(".", ",")
    return formatted


def calculate_seniority(hire_date: Optional[datetime.date], end_date: datetime.date) -> Tuple[Decimal, int]:
    """Вычисляет стаж (лет) на дату окончания квартала и процент премии (0, 10, 15, 20)."""
    if not hire_date or hire_date > end_date:
        return Decimal("0.00"), 0

    rd = relativedelta(end_date, hire_date)
    full_years = max(0, rd.years)

    if full_years >= 20:
        percent = 20
    elif full_years >= 15:
        percent = 15
    elif full_years >= 10:
        percent = 10
    else:
        percent = 0

    anniversary = hire_date + relativedelta(years=full_years)
    extra_days = max(0, (end_date - anniversary).days)
    years_dec = (Decimal(full_years) + Decimal(extra_days) / Decimal("365")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return years_dec, percent


def fetch_planned_salaries_from_1c(target_date: datetime.date) -> Tuple[Dict[str, Dict[str, Decimal]], Optional[str]]:
    """Загружает актуальную СовокупнуюТарифнуюСтавку из 1С (InformationRegister_ПлановыйФОТИтоги) на дату.

    Исключает записи с Period > target_date (будущие приказы) и истёкшей ДатаОкончания.
    """
    result: Dict[str, Dict[str, Decimal]] = {"by_emp": {}, "by_person": {}}
    host = config("ODATA_1C_HOST", default="192.168.10.11").strip()
    login = config("HRM_LOGIN", default="")
    password = config("HRM_PASS", default="")
    if not login or not password:
        return result, "Не заданы учётные данные 1С (HRM_LOGIN/HRM_PASS) — оклады заполнены нулями."

    base_url = ODATA_1C_ZUP_BASE.format(host=host)
    target_dt_str = f"{target_date:%Y-%m-%d}T23:59:59"
    target_date_str = f"{target_date:%Y-%m-%d}"

    latest_emp: Dict[str, Tuple[str, Decimal]] = {}
    latest_person: Dict[str, Tuple[str, Decimal]] = {}

    skip = 0
    page_size = 2000
    try:
        while True:
            params = {
                "$filter": f"Period le datetime'{target_dt_str}'",
                "$select": "Period,ДатаОкончания,Сотрудник_Key,ФизическоеЛицо_Key,ВидТарифнойСтавки,СовокупнаяТарифнаяСтавка,ФОТ,Используется",
                "$top": str(page_size),
                "$skip": str(skip),
                "$format": "application/json;odata=nometadata",
            }
            query = urlencode(params, quote_via=quote)
            resp = requests.get(
                f"{base_url}/InformationRegister_ПлановыйФОТИтоги?{query}",
                auth=(login, password),
                timeout=20,
            )
            resp.raise_for_status()
            batch = resp.json().get("value", [])
            if not batch:
                break

            for row in batch:
                if row.get("Используется") is False:
                    continue
                end_dt = str(row.get("ДатаОкончания") or "").strip()
                if end_dt and not end_dt.startswith("0001-01-01") and end_dt[:10] < target_date_str:
                    continue

                period_val = str(row.get("Period") or "")
                rate_kind = str(row.get("ВидТарифнойСтавки") or "").strip().lower()
                raw_combined = row.get("СовокупнаяТарифнаяСтавка") or 0
                raw_fot = row.get("ФОТ") or 0
                raw_rate = raw_fot if ("часов" in rate_kind or (not raw_combined and raw_fot)) else raw_combined
                try:
                    rate = Decimal(str(raw_rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                except Exception:
                    continue

                emp_key = (row.get("Сотрудник_Key") or "").strip()
                person_key = (row.get("ФизическоеЛицо_Key") or "").strip()

                if emp_key and emp_key != "00000000-0000-0000-0000-000000000000":
                    prev = latest_emp.get(emp_key)
                    if not prev or period_val >= prev[0]:
                        latest_emp[emp_key] = (period_val, rate)

                if person_key and person_key != "00000000-0000-0000-0000-000000000000":
                    prev = latest_person.get(person_key)
                    if not prev or period_val >= prev[0]:
                        latest_person[person_key] = (period_val, rate)

            if len(batch) < page_size:
                break
            skip += page_size

        result["by_emp"] = {k: v[1] for k, v in latest_emp.items()}
        result["by_person"] = {k: v[1] for k, v in latest_person.items()}
        return result, None
    except Exception as exc:
        logger.warning("[QuarterlyBonus] Не удалось получить ФОТ из 1С OData: %s", exc)
        return result, f"Не удалось получить оклады из 1С ({exc}). Можно ввести или скорректировать суммы вручную."


def build_quarterly_bonus_preview(year: int, quarter: int) -> Dict[str, Any]:
    """Собирает предварительный расчёт премии по активным сотрудникам и работавшим на конец квартала."""
    roman, quarter_end, payment_period_text = get_quarter_info(year, quarter)
    salaries_map, warning_1c = fetch_planned_salaries_from_1c(quarter_end)

    active_1c_emp_keys = [k for k in salaries_map["by_emp"].keys() if k]
    emp_filter = Q(is_active=True) | Q(is_active=False, user_work_profile__date_of_dismissal__gte=quarter_end)
    if active_1c_emp_keys:
        emp_filter = emp_filter | Q(
            is_active=False,
            user_work_profile__date_of_dismissal__isnull=True,
            ref_key__in=active_1c_emp_keys,
        )

    employees = (
        DataBaseUser.objects.filter(emp_filter, user_work_profile__isnull=False, is_ppa=False)
        .select_related(
            "user_work_profile",
            "user_work_profile__job",
            "user_work_profile__staff_category",
            "user_work_profile__job__staff_category",
        )
        .order_by("last_name", "first_name", "surname")
    )

    rows: List[Dict[str, Any]] = []
    total_amount = Decimal("0.00")

    for emp in employees:
        wp = emp.user_work_profile
        hire_date = wp.seniority_start_date or wp.date_of_employment
        has_custom_date = bool(wp.seniority_start_date)
        years_dec, percent = calculate_seniority(hire_date, quarter_end)

        salary = (
            salaries_map["by_emp"].get(emp.ref_key)
            or salaries_map["by_person"].get(emp.person_ref_key)
            or Decimal("0.00")
        )
        bonus_amount = (salary * Decimal(percent) / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        is_included = percent > 0
        if is_included:
            total_amount += bonus_amount

        cat = emp.get_staff_category()
        cat_name = cat.short_name if cat else "Прочий персонал"

        rows.append({
            "employee_id": emp.pk,
            "full_name": emp.get_title(),
            "position": str(wp.job) if wp.job else "",
            "staff_category_name": cat_name,
            "hire_date": hire_date.strftime("%Y-%m-%d") if hire_date else "",
            "has_custom_date": has_custom_date,
            "seniority_years": f"{years_dec:.2f}",
            "salary": f"{salary:.2f}",
            "bonus_percent": percent,
            "bonus_amount": f"{bonus_amount:.2f}",
            "is_included": is_included,
            "is_dismissed": not emp.is_active,
            "comment": "",
        })

    return {
        "roman_quarter": roman,
        "quarter_end_date": quarter_end,
        "payment_period_text": payment_period_text,
        "rows": rows,
        "total_amount": total_amount,
        "warning_1c": warning_1c,
    }


def _tax_rate_for_category(category_name: str) -> Decimal:
    """Возвращает ставку налогов от ФОТ (0.5 для ЧЛЭ/Пилотов, 0.3 для остальных)."""
    norm = (category_name or "").strip().lower()
    if "члэ" in norm or "пилот" in norm or "летн" in norm or "лётн" in norm:
        return Decimal("0.5")
    return Decimal("0.3")


def generate_quarterly_bonus_xlsx(bonus_order: QuarterlyBonusOrder) -> io.BytesIO:
    """Генерирует Excel-файл расчёта с двумя листами: 'Расчет' и 'Итоги по группам'."""
    wb = openpyxl.Workbook()

    # --- Лист 1: Расчет ---
    ws1 = wb.active
    ws1.title = "Расчет"

    roman, _, _ = get_quarter_info(bonus_order.year, bonus_order.quarter)
    end_str = bonus_order.quarter_end_date.strftime("%d.%m.%Y")
    order_num = bonus_order.order.document_number or "б/н"
    order_date_str = bonus_order.order.document_date.strftime("%d.%m.%Y")

    ws1.append([f"Расчет ежеквартальной премии за выслугу лет за {roman} квартал {bonus_order.year} г. (Приказ № {order_num} от {order_date_str} г.)"])
    ws1.append([])
    headers1 = [
        "№ пп",
        "ФИО",
        "Должность",
        "Категория персонала",
        "Дата приема",
        f"Дата расчета ({end_str})",
        f"Стаж работы на {end_str}",
        "Оклад",
        "Премия %",
        "Премия к выплате сумма",
        "Включен в приказ",
        "Комментарий",
    ]
    ws1.append(headers1)

    bold_font = openpyxl.styles.Font(bold=True)
    header_fill = openpyxl.styles.PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    ws1["A1"].font = openpyxl.styles.Font(bold=True, size=12)
    for col_idx in range(1, len(headers1) + 1):
        cell = ws1.cell(row=3, column=col_idx)
        cell.font = bold_font
        cell.fill = header_fill

    items = list(bonus_order.items.all().order_by("employee_full_name"))
    start_row = 4
    category_stats: Dict[str, Dict[str, Any]] = {}

    for idx, item in enumerate(items, start=1):
        r = start_row + idx - 1
        eff_percent = item.bonus_percent if item.is_included else 0
        ws1.append([
            idx,
            item.employee_full_name,
            item.employee_position,
            item.staff_category_name or "Прочий персонал",
            item.hire_date.strftime("%d.%m.%Y") if item.hire_date else "",
            end_str,
            float(item.seniority_years),
            float(item.salary),
            eff_percent,
            f"=ROUND(H{r}*I{r}/100, 2)",
            "Да" if item.is_included and eff_percent > 0 else "Нет",
            item.comment or "",
        ])
        ws1.cell(row=r, column=7).number_format = "0.00"
        ws1.cell(row=r, column=8).number_format = "#,##0.00"
        ws1.cell(row=r, column=10).number_format = "#,##0.00"

        cat_key = item.staff_category_name or "Прочий персонал"
        stat = category_stats.setdefault(cat_key, {"total_emp": 0, "bonus_emp": 0, "bonus_sum": Decimal("0.00")})
        stat["total_emp"] += 1
        if item.is_included and eff_percent > 0:
            stat["bonus_emp"] += 1
            stat["bonus_sum"] += Decimal(item.bonus_amount or 0)

    end_data_row = start_row + len(items) - 1
    total_row = end_data_row + 1 if items else start_row
    ws1.cell(row=total_row, column=2, value="ИТОГО:").font = bold_font
    if items:
        sum_cell = ws1.cell(row=total_row, column=10, value=f"=SUM(J{start_row}:J{end_data_row})")
    else:
        sum_cell = ws1.cell(row=total_row, column=10, value=0)
    sum_cell.font = bold_font
    sum_cell.number_format = "#,##0.00"

    col_widths1 = [8, 34, 38, 20, 14, 18, 18, 16, 12, 22, 16, 28]
    for i, w in enumerate(col_widths1, start=1):
        ws1.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

    # --- Лист 2: Итоги по группам ---
    ws2 = wb.create_sheet(title="Итоги по группам")
    ws2.append([f"Сводные итоги по категориям персонала за {roman} квартал {bonus_order.year} г."])
    ws2["A1"].font = openpyxl.styles.Font(bold=True, size=12)
    ws2.append([])
    headers2 = [
        "Категория персонала",
        "Сотрудников всего",
        "Сотрудников с премией",
        "Сумма премии",
        "Налоги от ФОТ (коэф.)",
        "Сумма налогов от ФОТ",
        "ИТОГО вместе с налогами",
    ]
    ws2.append(headers2)
    for col_idx in range(1, len(headers2) + 1):
        cell = ws2.cell(row=3, column=col_idx)
        cell.font = bold_font
        cell.fill = header_fill

    # Сохраняем порядок категорий из справочника StaffCategory
    ordered_cat_names = list(StaffCategory.objects.filter(is_active=True).order_by("sort_order", "name").values_list("short_name", flat=True))
    for k in category_stats.keys():
        if k not in ordered_cat_names:
            ordered_cat_names.append(k)

    r2 = 4
    for cat_name in ordered_cat_names:
        stat = category_stats.get(cat_name)
        if not stat:
            continue
        tax_rate = _tax_rate_for_category(cat_name)
        ws2.append([
            cat_name,
            stat["total_emp"],
            stat["bonus_emp"],
            float(stat["bonus_sum"]),
            float(tax_rate),
            f"=ROUND(D{r2}*E{r2}, 2)",
            f"=D{r2}+F{r2}",
        ])
        ws2.cell(row=r2, column=4).number_format = "#,##0.00"
        ws2.cell(row=r2, column=5).number_format = "0.00"
        ws2.cell(row=r2, column=6).number_format = "#,##0.00"
        ws2.cell(row=r2, column=7).number_format = "#,##0.00"
        r2 += 1

    if r2 > 4:
        ws2.cell(row=r2, column=1, value="ИТОГО вместе с налогами:").font = bold_font
        for col_idx in (2, 3, 4, 6, 7):
            col_letter = openpyxl.utils.get_column_letter(col_idx)
            c = ws2.cell(row=r2, column=col_idx, value=f"=SUM({col_letter}4:{col_letter}{r2 - 1})")
            c.font = bold_font
            if col_idx in (4, 6, 7):
                c.number_format = "#,##0.00"

    col_widths2 = [28, 18, 22, 18, 20, 22, 24]
    for i, w in enumerate(col_widths2, start=1):
        ws2.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _format_amount_words_rub(total_dec: Decimal) -> str:
    """Форматирует сумму прописью вида '(Один миллион ...) рубля 85 копеек'."""
    rub_words, rub_suffix, kop_val, kop_suffix = number_to_words_rub(total_dec)
    rub_words_cap = (rub_words[:1].upper() + rub_words[1:]) if rub_words else ""
    return f"({rub_words_cap}) {rub_suffix} {int(kop_val):02d} {kop_suffix}"


def generate_quarterly_bonus_docx(bonus_order: QuarterlyBonusOrder) -> io.BytesIO:
    """Генерирует Word-документ приказа с Приложением № 1 (списки 10%, 15%, 20%)."""
    roman, _, _ = get_quarter_info(bonus_order.year, bonus_order.quarter)
    order_num = bonus_order.order.document_number or "б/н"
    order_date_str = bonus_order.order.document_date.strftime("%d.%m.%Y")
    end_str = bonus_order.quarter_end_date.strftime("%d.%m.%Y")
    total_dec = Decimal(bonus_order.total_amount or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_str = format_rub_spaced(total_dec)
    total_words = _format_amount_words_rub(total_dec)
    payment_str = (bonus_order.payment_period_text or "").strip().rstrip(".")
    control_str = (bonus_order.control_person or "").strip().rstrip(".")

    signer_pos = "Первый заместитель генерального директора – исполнительный директор"
    signer_name = "Д.А. Шмаков"
    if bonus_order.signer:
        signer_name = bonus_order.signer.short_name or signer_name
        if bonus_order.signer.acts_by_charter:
            signer_pos = "Генеральный директор"

    included_items = list(
        bonus_order.items.filter(is_included=True, bonus_percent__gt=0).order_by("employee_full_name")
    )
    group_10 = [i for i in included_items if i.bonus_percent == 10]
    group_15 = [i for i in included_items if i.bonus_percent == 15]
    group_20 = [i for i in included_items if i.bonus_percent == 20]

    # Если в TemplateDocument загружен пользовательский шаблон quarterly_bonus_order — используем его
    try:
        from administration_app.models import TemplateDocument
        from administration_app.services import TemplateService

        tpl = TemplateDocument.get_active_template("quarterly_bonus_order")
        if tpl and tpl.template_type == "word":
            def _pack_rows(rows_list):
                return [
                    {
                        "num": idx,
                        "fio": it.employee_full_name,
                        "position": it.employee_position,
                        "hire_date": it.hire_date.strftime("%d.%m.%Y") if it.hire_date else "",
                        "seniority": f"{Decimal(it.seniority_years):.2f}".replace(".", ","),
                        "percent": it.bonus_percent,
                        "amount": format_rub_spaced(it.bonus_amount),
                    }
                    for idx, it in enumerate(rows_list, start=1)
                ]

            ctx = {
                "номер_приказа": order_num,
                "дата_приказа": f"{order_date_str}г.",
                "квартал": roman,
                "год": str(bonus_order.year),
                "дата_окончания_квартала": end_str,
                "месяц_выплаты": bonus_order.payment_period_text,
                "сумма_итого": total_str,
                "сумма_прописью": total_words,
                "главный_бухгалтер": bonus_order.chief_accountant,
                "контроль": bonus_order.control_person,
                "подписант_должность": signer_pos,
                "подписант_фио": signer_name,
                "группа_10": _pack_rows(group_10),
                "группа_15": _pack_rows(group_15),
                "группа_20": _pack_rows(group_20),
            }
            return TemplateService.render_word_template("quarterly_bonus_order", ctx)
    except Exception as exc:
        logger.warning("[QuarterlyBonus] Пользовательский шаблон quarterly_bonus_order не применен: %s", exc)
        bonus_order._template_render_error = str(exc)

    # Встроенный генератор по эталону приказа
    doc = Document()
    for section in doc.sections:
        section.top_margin = Cm(2)
        section.bottom_margin = Cm(2)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(1.5)

    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(12)

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run_title = p_title.add_run("ПРИКАЗ")
    run_title.bold = True
    run_title.font.size = Pt(14)

    p_meta = doc.add_paragraph()
    p_meta.add_run(f"{order_date_str}г.\t\t\t\t\t\t№ {order_num}\nМосква")

    p_subj = doc.add_paragraph()
    p_subj.add_run(
        f"О выплате ежеквартальной премии за выслугу лет и безупречный труд\n"
        f"по итогам {roman} квартала {bonus_order.year} года"
    ).bold = True

    doc.add_paragraph(
        "В целях совершенствования системы мотивации персонала, поощрения работников за многолетний "
        "добросовестный труд и в соответствии с Положением о премировании ООО Авиакомпания «БАРКОЛ»,"
    )

    p_cmd = doc.add_paragraph()
    p_cmd.add_run("ПРИКАЗЫВАЮ:").bold = True

    doc.add_paragraph(
        f"1. Выплатить премию работникам ООО Авиакомпания «БАРКОЛ» по итогам работы за {roman} квартал "
        f"{bonus_order.year} года в общей сумме {total_str} {total_words} согласно Списку сотрудников "
        f"и расчету сумм (Приложение № 1)."
    )
    doc.add_paragraph(
        f"2. Главному бухгалтеру {bonus_order.chief_accountant} произвести начисление и выплату премии "
        f"в день выплаты заработной платы за {payment_str}."
    )
    doc.add_paragraph(
        f"3. Контроль за исполнением настоящего приказа возложить на {control_str}."
    )

    doc.add_paragraph()
    sig_table = doc.add_table(rows=1, cols=2)
    sig_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    sig_table.cell(0, 0).text = signer_pos
    p_sig = sig_table.cell(0, 1).paragraphs[0]
    p_sig.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_sig.add_run(signer_name)

    # Приложение № 1
    doc.add_page_break()
    p_app = doc.add_paragraph()
    p_app.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_app.add_run(f"Приложение № 1\nк Приказу № {order_num} от {order_date_str}г.")

    p_app_title = doc.add_paragraph()
    p_app_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_app_title.add_run(
        "Списки работников на премию\n«Ежеквартальная премия за выслугу лет и безупречный труд»"
    ).bold = True

    def _add_group_table(heading: str, group_items: List[QuarterlyBonusOrderItem]) -> None:
        p_h = doc.add_paragraph()
        p_h.paragraph_format.space_before = Pt(10)
        p_h.add_run(heading).bold = True

        if not group_items:
            doc.add_paragraph("Сотрудники отсутствуют.").italic = True
            return

        tbl = doc.add_table(rows=1, cols=5)
        tbl.style = "Table Grid"
        hdr_cells = tbl.rows[0].cells
        hdr_titles = [
            "№ пп",
            "ФИО",
            "Должность",
            "Дата (приема на работу)",
            f"Стаж работы на {end_str}",
        ]
        for idx_c, title in enumerate(hdr_titles):
            hdr_cells[idx_c].paragraphs[0].add_run(title).bold = True

        for idx_r, item in enumerate(group_items, start=1):
            row_cells = tbl.add_row().cells
            row_cells[0].text = str(idx_r)
            row_cells[1].text = item.employee_full_name
            row_cells[2].text = item.employee_position
            row_cells[3].text = item.hire_date.strftime("%d.%m.%Y") if item.hire_date else ""
            row_cells[4].text = f"{Decimal(item.seniority_years):.2f}".replace(".", ",")

    _add_group_table("Список работников со стажем работы от 10 до 15 лет — 10 % от оклада.", group_10)
    _add_group_table("Список работников со стажем работы от 15 до 20 лет — 15 % от оклада.", group_15)
    _add_group_table("Список работников со стажем работы от 20 лет — 20 % от оклада.", group_20)

    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


def _save_bonus_order_items_and_files(
    bonus_order: QuarterlyBonusOrder,
    items_payload: List[Dict[str, Any]],
) -> QuarterlyBonusOrder:
    """Сохраняет строки расчёта премии, обновляет итоги и перегенерирует .docx и .xlsx."""
    from django.core.files.base import ContentFile

    quarter_end = bonus_order.quarter_end_date
    emp_ids = [int(x["employee_id"]) for x in items_payload if x.get("employee_id")]
    users_map = {
        u.pk: u
        for u in DataBaseUser.objects.filter(pk__in=emp_ids).select_related("user_work_profile")
    }

    bonus_order.items.all().delete()
    total_amount = Decimal("0.00")
    item_objs: List[QuarterlyBonusOrderItem] = []

    for row in items_payload:
        emp = users_map.get(int(row["employee_id"])) if row.get("employee_id") else None
        raw_hire = (row.get("hire_date") or "").strip()
        hire_date: Optional[datetime.date] = None
        if raw_hire:
            try:
                hire_date = datetime.datetime.strptime(raw_hire, "%Y-%m-%d").date()
            except ValueError:
                hire_date = None

        # Если дата приёма отличается от date_of_employment (или уже была задана вручную) — сохраняем в seniority_start_date
        if emp and emp.user_work_profile and hire_date:
            wp = emp.user_work_profile
            if hire_date != wp.date_of_employment or wp.seniority_start_date:
                if wp.seniority_start_date != hire_date:
                    wp.seniority_start_date = hire_date
                    wp.save(update_fields=["seniority_start_date"])

        years_dec, percent = calculate_seniority(hire_date, quarter_end)
        try:
            salary = Decimal(str(row.get("salary") or "0").replace(",", ".")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        except Exception:
            salary = Decimal("0.00")

        is_included = bool(row.get("is_included")) and percent > 0
        bonus_amt = (
            (salary * Decimal(percent) / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if is_included
            else Decimal("0.00")
        )
        if is_included:
            total_amount += bonus_amt

        item_objs.append(
            QuarterlyBonusOrderItem(
                bonus_order=bonus_order,
                employee=emp,
                employee_full_name=row.get("full_name") or (emp.get_title() if emp else ""),
                employee_position=row.get("position") or "",
                staff_category_name=row.get("staff_category_name") or "Прочий персонал",
                hire_date=hire_date,
                seniority_years=years_dec,
                salary=salary,
                bonus_percent=percent,
                bonus_amount=bonus_amt,
                is_included=is_included,
                comment=(row.get("comment") or "")[:255],
            )
        )

    QuarterlyBonusOrderItem.objects.bulk_create(item_objs)
    bonus_order.total_amount = total_amount
    bonus_order.save(update_fields=["total_amount"])

    # Генерация и сохранение .docx и .xlsx
    docx_buf = generate_quarterly_bonus_docx(bonus_order)
    xlsx_buf = generate_quarterly_bonus_xlsx(bonus_order)

    doc_order = bonus_order.order
    safe_num = (doc_order.document_number or str(doc_order.pk)).replace("/", "_").replace(" ", "_")
    if doc_order.doc_file:
        doc_order.doc_file.delete(save=False)
    if bonus_order.calculation_file:
        bonus_order.calculation_file.delete(save=False)

    doc_order.doc_file.save(
        f"Prikaz_premiya_{bonus_order.year}_Q{bonus_order.quarter}_{safe_num}.docx",
        ContentFile(docx_buf.getvalue()),
        save=True,
    )
    bonus_order.calculation_file.save(
        f"Raschet_premiya_{bonus_order.year}_Q{bonus_order.quarter}_{safe_num}.xlsx",
        ContentFile(xlsx_buf.getvalue()),
        save=True,
    )
    return bonus_order


@transaction.atomic
def create_quarterly_bonus_order(
    *,
    executor: DataBaseUser,
    year: int,
    quarter: int,
    document_number: str,
    document_date: datetime.date,
    payment_period_text: str,
    signer: Optional[DocumentSigner],
    chief_accountant: str,
    control_person: str,
    items_payload: List[Dict[str, Any]],
) -> QuarterlyBonusOrder:
    """Создаёт приказ DocumentsOrder, записи расчёта и генерирует файлы .docx и .xlsx."""
    roman, quarter_end, default_pay = get_quarter_info(year, quarter)
    order_desc, _ = OrderDescription.objects.get_or_create(
        name="О выплате ежеквартальной премии за выслугу лет и безупречный труд"
    )

    access_obj = (
        AccessLevel.objects.filter(pk=5).first()
        or AccessLevel.objects.order_by("-level").first()
        or AccessLevel.objects.first()
    )

    doc_order = DocumentsOrder.objects.create(
        document_name=order_desc,
        document_number=document_number,
        document_date=document_date,
        document_order_type="2",
        executor=executor,
        access=access_obj,
        custom_file=True,
        description=f"О выплате ежеквартальной премии за выслугу лет и безупречный труд по итогам {roman} квартала {year} года",
    )

    bonus_order = QuarterlyBonusOrder.objects.create(
        order=doc_order,
        year=year,
        quarter=quarter,
        quarter_end_date=quarter_end,
        payment_period_text=(payment_period_text or default_pay).strip(),
        signer=signer,
        chief_accountant=chief_accountant.strip(),
        control_person=control_person.strip(),
    )
    return _save_bonus_order_items_and_files(bonus_order, items_payload)


@transaction.atomic
def update_quarterly_bonus_order(
    bonus_order: QuarterlyBonusOrder,
    *,
    year: int,
    quarter: int,
    document_number: str,
    document_date: datetime.date,
    payment_period_text: str,
    signer: Optional[DocumentSigner],
    chief_accountant: str,
    control_person: str,
    items_payload: List[Dict[str, Any]],
) -> QuarterlyBonusOrder:
    """Обновляет существующий приказ о квартальной премии и перегенерирует .docx и .xlsx."""
    roman, quarter_end, default_pay = get_quarter_info(year, quarter)

    doc_order = bonus_order.order
    doc_order.document_number = document_number
    doc_order.document_date = document_date
    doc_order.custom_file = True
    doc_order.description = (
        f"О выплате ежеквартальной премии за выслугу лет и безупречный труд по итогам {roman} квартала {year} года"
    )
    doc_order.save()

    bonus_order.year = year
    bonus_order.quarter = quarter
    bonus_order.quarter_end_date = quarter_end
    bonus_order.payment_period_text = (payment_period_text or default_pay).strip()
    bonus_order.signer = signer
    bonus_order.chief_accountant = chief_accountant.strip()
    bonus_order.control_person = control_person.strip()
    bonus_order.save()

    return _save_bonus_order_items_and_files(bonus_order, items_payload)
