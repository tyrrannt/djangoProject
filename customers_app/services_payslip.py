# -*- coding: utf-8 -*-
"""Сервис формирования расчётного листка в формате 1С ЗУП с расшифровкой сдельных нарядов."""

import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import quote

from django.template.loader import render_to_string

from customers_app.customers_util import (
    camel_case_to_text,
    get_chart_of_calculation_types,
    get_jsons,
    get_worked_out_by_the_workers,
)

ODATA_BASE = "http://192.168.10.11/72095052-970f-11e3-84fb-00e05301b4e4/odata/standard.odata"
EMPTY_GUID = "00000000-0000-0000-0000-000000000000"

RU_MONTHS_NOM = {
    "01": "ЯНВАРЬ",
    "02": "ФЕВРАЛЬ",
    "03": "МАРТ",
    "04": "АПРЕЛЬ",
    "05": "МАЙ",
    "06": "ИЮНЬ",
    "07": "ИЮЛЬ",
    "08": "АВГУСТ",
    "09": "СЕНТЯБРЬ",
    "10": "ОКТЯБРЬ",
    "11": "НОЯБРЬ",
    "12": "ДЕКАБРЬ",
}

RU_MONTHS_SHORT = {
    1: "янв.",
    2: "февр.",
    3: "март",
    4: "апр.",
    5: "май",
    6: "июнь",
    7: "июль",
    8: "авг.",
    9: "сент.",
    10: "окт.",
    11: "нояб.",
    12: "дек.",
}


def _fmt_money(val: Any, decimals: int = 2) -> str:
    try:
        q = Decimal("0." + "0" * decimals) if decimals > 0 else Decimal("1")
        d = Decimal(str(val or 0)).quantize(q, rounding=ROUND_HALF_UP)
    except Exception:
        return "0,00" if decimals == 2 else "0"
    s = f"{d:,.{decimals}f}".replace(",", " ").replace(".", ",")
    return s


def _fmt_short_month(iso_str: str, fallback_month: str, fallback_year: str) -> str:
    try:
        dt = datetime.date.fromisoformat(str(iso_str)[:10])
        if dt.year > 1900:
            return f"{RU_MONTHS_SHORT.get(dt.month, '')} {dt.year}".strip()
    except Exception:
        pass
    m_int = int(fallback_month)
    return f"{RU_MONTHS_SHORT.get(m_int, '')} {fallback_year}".strip()


def _fmt_accrual_period(item: Dict[str, Any], month: str, year: str) -> str:
    d_start_raw = str(item.get("ДатаНачала") or "")[:10]
    d_end_raw = str(item.get("ДатаОкончания") or "")[:10]
    act_raw = str(item.get("ПериодДействия") or item.get("Period") or "")[:10]
    try:
        ds = datetime.date.fromisoformat(d_start_raw)
        de = datetime.date.fromisoformat(d_end_raw)
        # Если указан подпериод внутри месяца (например, отпуск 19.11-20.11)
        if ds.year > 1900 and de.year > 1900 and (ds.day != 1 or (de - ds).days < 25):
            if ds != de:
                return f"{ds:%d.%m}-{de:%d.%m}"
            return f"{ds:%d.%m.%Y}"
    except Exception:
        pass
    return _fmt_short_month(act_raw, month, year)


def _fmt_doc_date(iso_str: str) -> str:
    try:
        dt = datetime.date.fromisoformat(str(iso_str)[:10])
        if dt.year > 1900:
            return dt.strftime("%d.%m.%y")
    except Exception:
        pass
    return ""


def _safe_odata_get(path_and_query: str) -> Dict[str, Any]:
    try:
        res = get_jsons(f"{ODATA_BASE}/{path_and_query}", 0)
        return res if isinstance(res, dict) else {}
    except Exception:
        return {}


def _resolve_deduction_name(raw_val: str) -> str:
    s = (raw_val or "").strip()
    if not s:
        return "Удержание"
    # Если это GUID (36 символов с дефисами)
    if len(s) == 36 and s.count("-") == 4:
        name = get_chart_of_calculation_types(s)
        if name and name != s:
            return name
        d_res = _safe_odata_get(
            f"ChartOfCalculationTypes_Удержания?$filter=Ref_Key eq guid'{s}'&$select=Description&$format=json"
        )
        vals = d_res.get("value") or []
        if vals and vals[0].get("Description"):
            return vals[0]["Description"]
        return "Удержание"
    if s == "НДФЛ":
        return "НДФЛ"
    if "превыш" in s.lower() and "ндфл" in s.lower():
        return "НДФЛ с превышения по ставке 15%"
    return camel_case_to_text(s) or s


def _fetch_employee_keys(person_uuid: str, acc_rows: List[Dict[str, Any]]) -> Set[str]:
    keys: Set[str] = set()
    for it in acc_rows:
        ek = (it.get("Сотрудник_Key") or "").strip()
        if ek and ek != EMPTY_GUID:
            keys.add(ek)
    if not keys and person_uuid:
        res = _safe_odata_get(
            f"Catalog_Сотрудники?$filter=ФизическоеЛицо_Key eq guid'{person_uuid}'&$select=Ref_Key&$format=json"
        )
        for row in res.get("value") or []:
            rk = (row.get("Ref_Key") or "").strip()
            if rk and rk != EMPTY_GUID:
                keys.add(rk)
    return keys


def _fetch_base_salary(employee_keys: Set[str], month: str, year: str) -> str:
    if not employee_keys:
        return ""
    emp_filter = " or ".join(f"Сотрудник_Key eq guid'{k}'" for k in sorted(employee_keys))
    res = _safe_odata_get(
        f"InformationRegister_ПлановыйФОТ?$filter=({emp_filter}) and Используется eq true&$select=Period,ВкладВФОТ,Начисление_Key&$format=json"
    )
    rows = res.get("value") or []
    period_limit = f"{year}-{month}-28T23:59:59"
    candidates = [r for r in rows if str(r.get("Period") or "") <= period_limit and float(r.get("ВкладВФОТ") or 0) > 0]
    if not candidates:
        return ""
    candidates.sort(key=lambda r: str(r.get("Period") or ""), reverse=True)
    # Ищем оклад по названию начисления
    for r in candidates:
        calc_name = (get_chart_of_calculation_types(r.get("Начисление_Key") or "") or "").lower()
        if "оклад" in calc_name or "тариф" in calc_name:
            return _fmt_money(r["ВкладВФОТ"], decimals=0)
    return ""


def _fetch_piecework_rows(
    employee_keys: Set[str], person_uuid: str, month: str, year: str
) -> Tuple[List[Dict[str, Any]], Decimal]:
    import calendar
    if not employee_keys and not person_uuid:
        return [], Decimal("0.00")

    last_day = calendar.monthrange(int(year), int(month))[1]
    p_start = f"{year}-{month}-01T00:00:00"
    p_end = f"{year}-{month}-{last_day:02d}T23:59:59"
    docs_res = _safe_odata_get(
        f"Document_ДанныеДляРасчетаЗарплаты?$filter=Posted eq true and DeletionMark eq false and Период ge datetime'{p_start}' and Период le datetime'{p_end}'&$select=Ref_Key,Number,Date,Период,Сотрудник_Key,ВыполненныеРаботы,ФизическиеЛица&$format=json"
    )
    docs = docs_res.get("value") or []
    if not docs:
        return [], Decimal("0.00")

    matched_raw: List[Dict[str, Any]] = []
    work_keys: Set[str] = set()
    for doc in docs:
        doc_emp = (doc.get("Сотрудник_Key") or "").strip()
        doc_persons = {
            (fl.get("ФизическоеЛицо_Key") or "").strip()
            for fl in (doc.get("ФизическиеЛица") or [])
            if fl.get("ФизическоеЛицо_Key")
        }
        for row in doc.get("ВыполненныеРаботы") or []:
            row_emp = (row.get("Сотрудник_Key") or "").strip()
            if row_emp and row_emp != EMPTY_GUID:
                is_match = row_emp in employee_keys
            elif doc_emp and doc_emp != EMPTY_GUID:
                is_match = doc_emp in employee_keys
            else:
                is_match = bool(person_uuid and person_uuid in doc_persons)

            if is_match:
                wk = (row.get("ВидРабот_Key") or "").strip()
                if wk and wk != EMPTY_GUID:
                    work_keys.add(wk)
                matched_raw.append(
                    {
                        "work_key": wk,
                        "rate": Decimal(str(row.get("Расценка") or 0)),
                        "volume": Decimal(str(row.get("ОбъемВыполненныхРабот") or 0)),
                        "amount": Decimal(str(row.get("Сумма") or 0)),
                    }
                )

    if not matched_raw:
        return [], Decimal("0.00")

    work_names: Dict[str, str] = {}
    if work_keys:
        wk_filter = " or ".join(f"Ref_Key eq guid'{k}'" for k in sorted(work_keys))
        wk_res = _safe_odata_get(
            f"Catalog_ВидыРаботСотрудников?$filter={wk_filter}&$select=Ref_Key,Description&$format=json"
        )
        for item in wk_res.get("value") or []:
            work_names[item["Ref_Key"]] = item.get("Description") or ""

    rows_out: List[Dict[str, Any]] = []
    total = Decimal("0.00")
    for idx, r in enumerate(matched_raw, start=1):
        amt = r["amount"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        total += amt
        rows_out.append(
            {
                "num": idx,
                "work_name": work_names.get(r["work_key"], "Сдельная работа"),
                "rate_fmt": _fmt_money(r["rate"], decimals=3),
                "volume_fmt": _fmt_money(r["volume"], decimals=3),
                "amount_fmt": _fmt_money(amt, decimals=2),
            }
        )
    return rows_out, total


def _fetch_ytd_taxable_and_debt(
    person_uuid: str, month: str, year: str
) -> Tuple[Decimal, Decimal, Decimal]:
    """Возвращает (общий_облагаемый_доход_с_начала_года, долг_на_начало, долг_на_конец)."""
    import calendar
    last_day = calendar.monthrange(int(year), int(month))[1]
    start_ytd = f"{year}-01-01T00:00:00"
    end_cur = f"{year}-{month}-01T00:00:00"
    end_cur_full = f"{year}-{month}-{last_day:02d}T23:59:59"

    # Общий облагаемый доход с начала налогового года (из регистра СведенияОДоходахНДФЛ, с фоллбэком на НачисленияУдержания)
    ndfl_res = _safe_odata_get(
        f"AccumulationRegister_СведенияОДоходахНДФЛ_RecordType?$filter=ФизическоеЛицо_Key eq guid'{person_uuid}' and ДатаПолученияДохода ge datetime'{start_ytd}' and ДатаПолученияДохода le datetime'{end_cur_full}'&$select=Active,СуммаДохода&$format=json"
    )
    taxable_ytd = Decimal("0.00")
    ndfl_rows = [it for it in (ndfl_res.get("value") or []) if it.get("Active")]
    if ndfl_rows:
        for item in ndfl_rows:
            taxable_ytd += Decimal(str(item.get("СуммаДохода") or 0))
    else:
        tax_res = _safe_odata_get(
            f"AccumulationRegister_НачисленияУдержанияПоСотрудникам_RecordType?$filter=ФизическоеЛицо_Key eq guid'{person_uuid}' and Period ge datetime'{start_ytd}' and Period le datetime'{end_cur_full}' and ГруппаНачисленияУдержанияВыплаты eq 'Начислено'&$select=Active,Сумма&$format=json"
        )
        for item in tax_res.get("value") or []:
            if item.get("Active"):
                taxable_ytd += Decimal(str(item.get("Сумма") or 0))

    # Сальдо взаиморасчётов до начала месяца и на конец месяца (RecordType: Receipt = +, Expense = -)
    set_res = _safe_odata_get(
        f"AccumulationRegister_ВзаиморасчетыССотрудниками_RecordType?$filter=ФизическоеЛицо_Key eq guid'{person_uuid}' and Period le datetime'{end_cur}'&$select=Active,Period,RecordType,СуммаВзаиморасчетов&$format=json"
    )
    debt_start = Decimal("0.00")
    debt_end = Decimal("0.00")
    for item in set_res.get("value") or []:
        if not item.get("Active"):
            continue
        amt = Decimal(str(item.get("СуммаВзаиморасчетов") or 0))
        rec_type = item.get("RecordType") or ""
        signed = amt if rec_type == "Receipt" else -amt
        p_str = str(item.get("Period") or "")[:19]
        if p_str < end_cur:
            debt_start += signed
        debt_end += signed

    return (
        taxable_ytd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        debt_start.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        debt_end.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
    )


def build_payslip_context(selected_month: str, selected_year: str, user_obj: Any) -> Dict[str, Any]:
    """Собирает структурированный контекст расчётного листка в формате 1С ЗУП."""
    month = f"{int(selected_month):02d}"
    year = str(selected_year)
    person_uuid = str(getattr(user_obj, "person_ref_key", "") or "").strip()
    period_iso = f"{year}-{month}-01T00:00:00"

    acc_res = _safe_odata_get(
        f"AccumulationRegister_НачисленияУдержанияПоСотрудникам_RecordType?$format=application/json;odata=nometadata&$filter=ФизическоеЛицо_Key eq guid'{person_uuid}' and Period eq datetime'{period_iso}'"
    )
    acc_rows = acc_res.get("value") or []

    set_res = _safe_odata_get(
        f"AccumulationRegister_ВзаиморасчетыССотрудниками_RecordType?$format=application/json;odata=nometadata&$filter=ФизическоеЛицо_Key eq guid'{person_uuid}' and Period eq datetime'{period_iso}' and ГруппаНачисленияУдержанияВыплаты eq 'Выплачено'"
    )
    paid_raw = set_res.get("value") or []

    doc_meta: Dict[str, Dict[str, Any]] = {}
    bank_keys = [it["Recorder"] for it in paid_raw if it.get("Recorder") and "Кассу" not in str(it.get("Recorder_Type") or "")]
    cash_keys = [it["Recorder"] for it in paid_raw if it.get("Recorder") and "Кассу" in str(it.get("Recorder_Type") or "")]
    if bank_keys:
        flt = " or ".join(f"Ref_Key eq guid'{k}'" for k in bank_keys)
        b_res = _safe_odata_get(f"Document_ВедомостьНаВыплатуЗарплатыВБанк?$filter={flt}&$select=Ref_Key,Number,Date,Основания&$format=json")
        for d in b_res.get("value") or []:
            doc_meta[d["Ref_Key"]] = {"kind": "Банк", "number": d.get("Number", ""), "date": d.get("Date", "")}
    if cash_keys:
        flt = " or ".join(f"Ref_Key eq guid'{k}'" for k in cash_keys)
        c_res = _safe_odata_get(f"Document_ВедомостьНаВыплатуЗарплатыВКассу?$filter={flt}&$select=Ref_Key,Number,Date&$format=json")
        for d in c_res.get("value") or []:
            doc_meta[d["Ref_Key"]] = {"kind": "Касса", "number": d.get("Number", ""), "date": d.get("Date", "")}

    accrued_rows: List[Dict[str, Any]] = []
    withheld_rows: List[Dict[str, Any]] = []
    accrued_total = Decimal("0.00")
    withheld_total = Decimal("0.00")

    for items in acc_rows:
        if not items.get("Active") or str(items.get("Period") or "")[:10] != f"{year}-{month}-01":
            continue
        amt = Decimal(str(items.get("Сумма") or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        work_time = get_worked_out_by_the_workers(month, year, person_uuid, items.get("НачислениеУдержание"))
        days_w = work_time[0] if work_time[0] not in (0, None, "") else ""
        hours_w = work_time[1] if work_time[1] not in (0, None, "") else ""
        paid_d = f"{float(work_time[2]):.2f} дн.".replace(".", ",") if work_time[2] not in (0, None, "") else ""

        if items.get("ГруппаНачисленияУдержанияВыплаты") == "Начислено":
            if amt == Decimal("0.00") and not days_w and not hours_w:
                continue
            accrued_total += amt
            accrued_rows.append(
                {
                    "name": get_chart_of_calculation_types(items.get("НачислениеУдержание")),
                    "period": _fmt_accrual_period(items, month, year),
                    "days": days_w,
                    "hours": hours_w,
                    "paid": paid_d,
                    "amount": amt,
                    "amount_fmt": _fmt_money(amt, 2),
                }
            )
        else:
            if amt == Decimal("0.00"):
                continue
            withheld_total += amt
            withheld_rows.append(
                {
                    "name": _resolve_deduction_name(items.get("НачислениеУдержание")),
                    "period": _fmt_short_month(str(items.get("Period") or ""), month, year),
                    "amount": amt,
                    "amount_fmt": _fmt_money(amt, 2),
                }
            )

    paid_rows: List[Dict[str, Any]] = []
    paid_total = Decimal("0.00")
    salary_paid_amount: Optional[Decimal] = None
    for items in paid_raw:
        if not items.get("Active", True):
            continue
        amt = Decimal(str(items.get("СуммаВзаиморасчетов") or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        paid_total += amt
        doc_title = camel_case_to_text(items.get("ВидВзаиморасчетов") or "") or "Выплата"
        meta = doc_meta.get(items.get("Recorder") or "", {})
        if meta.get("number"):
            num_clean = str(meta["number"]).lstrip("0") or str(meta["number"])
            dt_clean = _fmt_doc_date(meta.get("date", ""))
            doc_title = f"{doc_title} ({meta.get('kind', 'Банк')}, вед. № {num_clean} от {dt_clean})"
        if "зарплат" in (items.get("ВидВзаиморасчетов") or "").lower():
            salary_paid_amount = (salary_paid_amount or Decimal("0.00")) + amt
        paid_rows.append(
            {
                "name": doc_title,
                "period": _fmt_short_month(str(items.get("Period") or ""), month, year),
                "amount": amt,
                "amount_fmt": _fmt_money(amt, 2),
            }
        )

    employee_keys = _fetch_employee_keys(person_uuid, acc_rows)
    base_salary_fmt = _fetch_base_salary(employee_keys, month, year)
    piecework_rows, piecework_total = _fetch_piecework_rows(employee_keys, person_uuid, month, year)
    taxable_ytd, debt_start, debt_end = _fetch_ytd_taxable_and_debt(person_uuid, month, year)

    # К выплате: если есть непогашенный долг на конец месяца — его, иначе сумму ведомости по зарплате за месяц
    to_pay = debt_end if debt_end > Decimal("0.00") else (salary_paid_amount if salary_paid_amount is not None else Decimal("0.00"))

    wp = getattr(user_obj, "user_work_profile", None)
    job_name = getattr(getattr(wp, "job", None), "name", "") or ""
    division_name = getattr(getattr(wp, "divisions", None), "name", "") or ""
    fio_full = f"{getattr(user_obj, 'last_name', '')} {getattr(user_obj, 'first_name', '')} {getattr(user_obj, 'surname', '')}".strip() or getattr(user_obj, "title", "") or str(user_obj)
    tab_num = getattr(user_obj, "service_number", "") or ""

    right_rows: List[Dict[str, Any]] = []
    for w in withheld_rows:
        right_rows.append({"kind": "item", **w})
    right_rows.append({"kind": "section", "name": "Выплачено:", "amount_fmt": _fmt_money(paid_total, 2)})
    for p_item in paid_rows:
        right_rows.append({"kind": "item", **p_item})

    max_len = max(len(accrued_rows), len(right_rows))
    paired_rows: List[Dict[str, Any]] = []
    for idx in range(max_len):
        paired_rows.append(
            {
                "left": accrued_rows[idx] if idx < len(accrued_rows) else None,
                "right": right_rows[idx] if idx < len(right_rows) else None,
            }
        )

    return {
        "has_data": bool(accrued_rows or withheld_rows or paid_rows or piecework_rows),
        "organization": 'ООО Авиакомпания "БАРКОЛ"',
        "month_year_upper": f"{RU_MONTHS_NOM.get(month, month)} {year}",
        "fio": fio_full,
        "service_number": tab_num,
        "job_name": job_name,
        "division_name": division_name,
        "base_salary_fmt": base_salary_fmt,
        "to_pay_fmt": _fmt_money(to_pay, 2),
        "accrued_rows": accrued_rows,
        "accrued_total_fmt": _fmt_money(accrued_total, 2),
        "withheld_rows": withheld_rows,
        "withheld_total_fmt": _fmt_money(withheld_total, 2),
        "paid_rows": paid_rows,
        "paid_total_fmt": _fmt_money(paid_total, 2),
        "paired_rows": paired_rows,
        "debt_start_fmt": _fmt_money(debt_start, 2),
        "debt_end_fmt": _fmt_money(debt_end, 2),
        "taxable_ytd_fmt": _fmt_money(taxable_ytd, 2),
        "piecework_rows": piecework_rows,
        "piecework_total_fmt": _fmt_money(piecework_total, 2),
    }


def render_payslip_html(selected_month: str, selected_year: str, user_obj: Any) -> str:
    """Рендерит HTML расчётного листка в формате 1С ЗУП с расшифровкой сдельных работ."""
    ctx = build_payslip_context(selected_month, selected_year, user_obj)
    return render_to_string(
        "customers_app/partials/payslip_1c.html",
        {"ps": ctx, "selected_month": f"{int(selected_month):02d}", "selected_year": str(selected_year)},
    )


def _ensure_pdf_fonts() -> Tuple[str, str]:
    import os
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = [
        ("DejaVuSans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans-Bold", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("ArialCyr", r"C:\Windows\Fonts\arial.ttf", "ArialCyr-Bold", r"C:\Windows\Fonts\arialbd.ttf"),
    ]
    registered = pdfmetrics.getRegisteredFontNames()
    for reg_name, reg_path, bold_name, bold_path in candidates:
        if os.path.exists(reg_path):
            if reg_name not in registered:
                pdfmetrics.registerFont(TTFont(reg_name, reg_path))
            if os.path.exists(bold_path) and bold_name not in registered:
                pdfmetrics.registerFont(TTFont(bold_name, bold_path))
            return reg_name, (bold_name if os.path.exists(bold_path) else reg_name)
    return "Helvetica", "Helvetica-Bold"


def build_payslip_pdf_bytes(selected_month: str, selected_year: str, user_obj: Any) -> bytes:
    """Генерирует PDF-файл расчётного листка (формат 1С А4) с расшифровкой сдельных нарядов."""
    import io
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ps = build_payslip_context(selected_month, selected_year, user_obj)
    font_reg, font_bold = _ensure_pdf_fonts()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
    )

    st_org = ParagraphStyle("ps_org", fontName=font_bold, fontSize=11, leading=13)
    st_title = ParagraphStyle("ps_title", fontName=font_bold, fontSize=9.5, leading=12)
    st_bold = ParagraphStyle("ps_bold", fontName=font_bold, fontSize=8, leading=10)
    st_bold_r = ParagraphStyle("ps_bold_r", fontName=font_bold, fontSize=8, leading=10, alignment=TA_RIGHT)
    st_reg = ParagraphStyle("ps_reg", fontName=font_reg, fontSize=7.5, leading=9.5)
    st_reg_c = ParagraphStyle("ps_reg_c", fontName=font_reg, fontSize=7.5, leading=9.5, alignment=TA_CENTER)
    st_reg_r = ParagraphStyle("ps_reg_r", fontName=font_reg, fontSize=7.5, leading=9.5, alignment=TA_RIGHT)

    story: List[Any] = [
        Paragraph(f"Организация: {ps['organization']}", st_org),
        Spacer(1, 3 * mm),
        Paragraph(f"РАСЧЕТНЫЙ ЛИСТОК ЗА {ps['month_year_upper']}", st_title),
        Spacer(1, 1.5 * mm),
    ]

    fio_tab = f"{ps['fio']} ({ps['service_number']})" if ps["service_number"] else ps["fio"]
    hdr_table = Table(
        [
            [Paragraph(fio_tab, st_bold), Paragraph("К выплате:", st_bold), Paragraph(ps["to_pay_fmt"], st_bold_r)],
            [Paragraph(f"Организация: &nbsp; {ps['organization']}", st_reg), Paragraph("Должность:", st_reg), Paragraph(ps["job_name"] or "—", st_reg)],
            [Paragraph(f"Подразделение: {ps['division_name'] or '—'}", st_reg), Paragraph("Оклад (тариф):", st_reg), Paragraph(ps["base_salary_fmt"], st_reg)],
        ],
        colWidths=[108 * mm, 30 * mm, 52 * mm],
    )
    hdr_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 1),
                ("RIGHTPADDING", (0, 0), (-1, -1), 1),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ]
        )
    )
    story.append(hdr_table)
    story.append(Spacer(1, 2 * mm))

    # Главная таблица (9 колонок = 190 мм)
    col_w = [40 * mm, 18 * mm, 10 * mm, 10 * mm, 15 * mm, 19 * mm, 42 * mm, 18 * mm, 18 * mm]
    tbl_data: List[List[Any]] = [
        [
            Paragraph("Вид", st_reg_c),
            Paragraph("Период", st_reg_c),
            Paragraph("Рабочие", st_reg_c),
            "",
            Paragraph("Оплачено", st_reg_c),
            Paragraph("Сумма", st_reg_c),
            Paragraph("Вид", st_reg_c),
            Paragraph("Период", st_reg_c),
            Paragraph("Сумма", st_reg_c),
        ],
        ["", "", Paragraph("Дни", st_reg_c), Paragraph("Часы", st_reg_c), "", "", "", "", ""],
        [
            Paragraph("Начислено:", st_bold),
            "", "", "", "",
            Paragraph(ps["accrued_total_fmt"], st_bold_r),
            Paragraph("Удержано:", st_bold),
            "",
            Paragraph(ps["withheld_total_fmt"], st_bold_r),
        ],
    ]

    style_cmds: List[Any] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        # Объединения шапки
        ("SPAN", (0, 0), (0, 1)),
        ("SPAN", (1, 0), (1, 1)),
        ("SPAN", (2, 0), (3, 0)),
        ("SPAN", (4, 0), (4, 1)),
        ("SPAN", (5, 0), (5, 1)),
        ("SPAN", (6, 0), (6, 1)),
        ("SPAN", (7, 0), (7, 1)),
        ("SPAN", (8, 0), (8, 1)),
        ("SPAN", (0, 2), (4, 2)),
        ("SPAN", (6, 2), (7, 2)),
        # Линии шапки
        ("LINEABOVE", (0, 0), (-1, 0), 1.0, colors.black),
        ("LINEBELOW", (0, 1), (-1, 1), 0.8, colors.black),
        ("LINEBELOW", (0, 2), (-1, 2), 0.8, colors.black),
        ("GRID", (0, 0), (-1, 1), 0.5, colors.black),
        ("LINEAFTER", (5, 0), (5, -1), 1.0, colors.black),
        ("LINEBELOW", (0, -1), (-1, -1), 1.0, colors.black),
    ]

    for idx, pair in enumerate(ps["paired_rows"], start=3):
        left = pair["left"]
        right = pair["right"]
        row_cells: List[Any] = []
        if left:
            row_cells.extend(
                [
                    Paragraph(str(left["name"]), st_reg),
                    Paragraph(str(left["period"]), st_reg_c),
                    Paragraph(str(left["days"]), st_reg_r),
                    Paragraph(str(left["hours"]), st_reg_r),
                    Paragraph(str(left["paid"]), st_reg_r),
                    Paragraph(str(left["amount_fmt"]), st_reg_r),
                ]
            )
        else:
            row_cells.extend(["", "", "", "", "", ""])

        if right:
            if right["kind"] == "section":
                row_cells.extend(
                    [
                        Paragraph(str(right["name"]), st_bold),
                        "",
                        Paragraph(str(right["amount_fmt"]), st_bold_r),
                    ]
                )
                style_cmds.append(("SPAN", (6, idx), (7, idx)))
                style_cmds.append(("LINEABOVE", (6, idx), (8, idx), 0.7, colors.black))
                style_cmds.append(("LINEBELOW", (6, idx), (8, idx), 0.7, colors.black))
            else:
                row_cells.extend(
                    [
                        Paragraph(str(right["name"]), st_reg),
                        Paragraph(str(right["period"]), st_reg_c),
                        Paragraph(str(right["amount_fmt"]), st_reg_r),
                    ]
                )
        else:
            row_cells.extend(["", "", ""])

        tbl_data.append(row_cells)
        style_cmds.append(("LINEBELOW", (0, idx), (-1, idx), 0.3, colors.grey, 1, (1, 2)))

    main_tbl = Table(tbl_data, colWidths=col_w, repeatRows=2)
    main_tbl.setStyle(TableStyle(style_cmds))
    story.append(main_tbl)
    story.append(Spacer(1, 1.5 * mm))

    ftr_tbl = Table(
        [
            [
                Paragraph("Долг предприятия на начало", st_reg),
                Paragraph(ps["debt_start_fmt"], st_reg_r),
                Paragraph("Долг предприятия на конец", st_reg),
                Paragraph(ps["debt_end_fmt"], st_reg_r),
            ],
            [Paragraph(f"Общий облагаемый доход: &nbsp; {ps['taxable_ytd_fmt']}", st_reg), "", "", ""],
        ],
        colWidths=[78 * mm, 34 * mm, 52 * mm, 26 * mm],
    )
    ftr_tbl.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 1), (3, 1)),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
            ]
        )
    )
    story.append(ftr_tbl)

    if ps["piecework_rows"]:
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Расшифровка сдельных нарядов за {ps['month_year_upper'].lower()}", st_title))
        story.append(Spacer(1, 1.5 * mm))
        pw_data: List[List[Any]] = [
            [
                Paragraph("№", st_bold),
                Paragraph("Вид работ", st_bold),
                Paragraph("Расценка", st_bold_r),
                Paragraph("Объём выполненных работ", st_bold_r),
                Paragraph("Сумма", st_bold_r),
            ]
        ]
        for pw in ps["piecework_rows"]:
            pw_data.append(
                [
                    Paragraph(str(pw["num"]), st_reg_c),
                    Paragraph(str(pw["work_name"]), st_reg),
                    Paragraph(str(pw["rate_fmt"]), st_reg_r),
                    Paragraph(str(pw["volume_fmt"]), st_reg_r),
                    Paragraph(str(pw["amount_fmt"]), st_reg_r),
                ]
            )
        pw_data.append(
            [
                Paragraph("Итого по сдельным нарядам:", st_bold_r),
                "", "", "",
                Paragraph(ps["piecework_total_fmt"], st_bold_r),
            ]
        )
        pw_tbl = Table(pw_data, colWidths=[12 * mm, 92 * mm, 28 * mm, 30 * mm, 28 * mm])
        pw_tbl.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                    ("SPAN", (0, -1), (3, -1)),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]
            )
        )
        story.append(pw_tbl)

    doc.build(story)
    return buf.getvalue()
