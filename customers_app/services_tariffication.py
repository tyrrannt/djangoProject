# -*- coding: utf-8 -*-
"""Сервисный слой тарификации: read-only синхронизация 1С ЗУП OData, история снимков, Excel и аналитика."""

import datetime
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

import openpyxl
import requests
from decouple import config
from django.db import transaction
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from customers_app.models import (
    DataBaseUser,
    Division,
    Job,
    PayrollCalculationTypeCache,
    TariffCalculationMapping,
    TariffSnapshot,
    TariffSnapshotLine,
)
from customers_app.services_payroll_reports import (
    ODATA_1C_ZUP_BASE,
    _parse_decimal,
    sync_calculation_types_cache,
)


def _division_sort_key(code: str, name: str = "") -> Tuple:
    """Естественная числовая сортировка кодов подразделений ('1', '1.1', '1.2.03', '2', ..., '10')."""
    parts: List[Tuple[int, Any]] = []
    for seg in (code or "").strip().split("."):
        seg = seg.strip()
        if not seg:
            continue
        if seg.isdigit():
            parts.append((0, int(seg)))
        else:
            parts.append((1, seg.lower()))
    if not parts:
        parts.append((2, (name or "").lower()))
    return tuple(parts)


def _guess_tariff_column(description: str) -> str:
    """Подбирает колонку тарификации по наименованию вида начисления из 1С."""
    d = (description or "").lower()
    if any(k in d for k in ("оплата по окладу", "часовому тарифу", "тарифная ставка")):
        if "при служебной поездке" in d or "повышения квалификации" in d:
            return TariffCalculationMapping.COL_IGNORE
        return TariffCalculationMapping.COL_BASE_SALARY
    if "вредн" in d:
        return TariffCalculationMapping.COL_HARMFUL
    if "увеличение объема работ" in d or "увеличение объёма работ" in d:
        return TariffCalculationMapping.COL_VOLUME
    if "профессиональную квалификацию" in d or "класс квалификации" in d:
        return TariffCalculationMapping.COL_QUALIFICATION
    if "премия" in d and ("процентом от оклада" in d or "месячная (оклад)" in d):
        return TariffCalculationMapping.COL_BONUS
    if "совмещ" in d or "замещен" in d:
        return TariffCalculationMapping.COL_OTHER
    return TariffCalculationMapping.COL_IGNORE


def ensure_default_tariff_mappings(refresh_from_1c: bool = False) -> int:
    """Создаёт недостающие записи настройки начислений из кэша 1С (не перезаписывает ручные правки)."""
    if refresh_from_1c:
        sync_calculation_types_cache()

    existing_keys = set(
        TariffCalculationMapping.objects.values_list("calculation_type_key", flat=True)
    )
    to_create: List[TariffCalculationMapping] = []
    for calc in PayrollCalculationTypeCache.objects.all():
        if calc.ref_key in existing_keys:
            continue
        col = _guess_tariff_column(calc.description)
        to_create.append(
            TariffCalculationMapping(
                calculation_type_key=calc.ref_key,
                calculation_type_name=calc.description,
                column_code=col,
                is_active=(col != TariffCalculationMapping.COL_IGNORE),
            )
        )
    if to_create:
        TariffCalculationMapping.objects.bulk_create(to_create, ignore_conflicts=True)
    return len(to_create)


def _odata_get_all_readonly(url: str, auth: Tuple[str, str], params: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """Строго GET read-only постраничная выгрузка OData 1С."""
    base_params = dict(params or {})
    base_params["$format"] = "json"
    all_rows: List[Dict[str, Any]] = []
    skip = 0
    page_size = 1000
    while True:
        page_params = dict(base_params)
        page_params["$top"] = str(page_size)
        page_params["$skip"] = str(skip)
        full_url = f"{url}?{urlencode(page_params)}"
        resp = requests.get(full_url, auth=auth, timeout=45)
        resp.raise_for_status()
        batch = resp.json().get("value", [])
        if not batch:
            break
        all_rows.extend(batch)
        if len(batch) < page_size:
            break
        skip += page_size
    return all_rows


def _parse_odata_dt(raw: Any) -> Optional[datetime.date]:
    if not raw:
        return None
    s = str(raw).strip()
    if s.startswith("0001-01-01"):
        return None
    try:
        return datetime.date.fromisoformat(s[:10])
    except ValueError:
        return None


def _is_active_on_date(end_raw: Any, report_date: datetime.date) -> bool:
    end_d = _parse_odata_dt(end_raw)
    if end_d is None:
        return True
    return end_d >= report_date


@transaction.atomic
def generate_tariff_snapshot_from_1c(
    report_date: datetime.date,
    user: Optional[DataBaseUser] = None,
    title: str = "",
    notes: str = "",
    snapshot: Optional[TariffSnapshot] = None,
) -> TariffSnapshot:
    """Формирует новый или обновляет существующий снимок тарификации на дату из 1С ЗУП (строго GET read-only)."""
    ensure_default_tariff_mappings(refresh_from_1c=False)

    host = config("ODATA_1C_HOST", default="192.168.10.11").strip()
    auth = (config("HRM_LOGIN"), config("HRM_PASS"))
    base_url = ODATA_1C_ZUP_BASE.format(host=host)
    period_end_iso = f"{report_date:%Y-%m-%d}T23:59:59"

    # 1. Справочник штатного расписания
    staffing_rows = _odata_get_all_readonly(
        f"{base_url}/Catalog_ШтатноеРасписание",
        auth=auth,
        params={
            "$select": (
                "Ref_Key,DeletionMark,Description,Подразделение_Key,Должность_Key,"
                "КоличествоСтавок,Утверждена,ДатаУтверждения,Закрыта,ДатаЗакрытия,"
                "ГруппаПозицийПодразделения"
            )
        },
    )

    # 2. Справочник должностей 1С и сотрудников 1С (для ФИО совместителей без учётной записи на портале)
    jobs_1c_raw = _odata_get_all_readonly(
        f"{base_url}/Catalog_Должности",
        auth=auth,
        params={"$select": "Ref_Key,Description"},
    )
    jobs_1c = {r.get("Ref_Key", ""): r for r in jobs_1c_raw if r.get("Ref_Key")}

    emps_1c_raw = _odata_get_all_readonly(
        f"{base_url}/Catalog_Сотрудники",
        auth=auth,
        params={"$select": "Ref_Key,Description,ФизическоеЛицо_Key"},
    )
    emps_1c = {r.get("Ref_Key", ""): r for r in emps_1c_raw if r.get("Ref_Key")}

    # 3. Кадровая история и виды занятости сотрудников на дату (исключает «хвосты» после переводов и увольнений)
    emp_hr_state: Dict[str, Dict[str, Any]] = {}
    try:
        hr_sets = _odata_get_all_readonly(
            f"{base_url}/InformationRegister_КадроваяИсторияСотрудников",
            auth=auth,
        )
        hr_by_emp: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for entry in hr_sets:
            for rec in entry.get("RecordSet") or []:
                if not rec or not rec.get("Active", True):
                    continue
                if str(rec.get("Period", "")) > period_end_iso:
                    continue
                emp_k = rec.get("Сотрудник_Key", "")
                if emp_k:
                    hr_by_emp[emp_k].append(rec)

        for emp_k, recs in hr_by_emp.items():
            recs.sort(
                key=lambda r: (
                    str(r.get("Period", "")),
                    int(r.get("LineNumber", 0) or 0),
                    0 if r.get("ВидСобытия") == "Увольнение" else 1,
                )
            )
            latest_ev = None
            dismissed = False
            report_iso = report_date.isoformat()
            for r in recs:
                ev_type = r.get("ВидСобытия", "")
                if ev_type == "Увольнение":
                    # День увольнения в 1С ЗУП считается последним рабочим днём
                    dismissed = str(r.get("Period", ""))[:10] < report_iso
                    latest_ev = r
                elif ev_type in ("Прием", "Перемещение"):
                    # Временный перевод с истёкшим ДействуетДо на report_date уже завершён —
                    # в 1С обратная запись не создаётся, сотрудник вернулся на прежнюю позицию
                    if ev_type == "Перемещение" and not _is_active_on_date(r.get("ДействуетДо"), report_date):
                        continue
                    dismissed = False
                    latest_ev = r
            if latest_ev is not None:
                emp_hr_state[emp_k] = {
                    "dismissed": dismissed,
                    "pos_key": (
                        latest_ev.get("ДолжностьПоШтатномуРасписанию_Key")
                        or latest_ev.get("ПозицияШтатногоРасписания_Key")
                        or ""
                    ),
                    "div_key": latest_ev.get("Подразделение_Key", ""),
                    "job_key": latest_ev.get("Должность_Key", ""),
                    "units": _parse_decimal(latest_ev.get("КоличествоСтавок", 1)),
                }
    except requests.HTTPError:
        pass

    emp_employment_type: Dict[str, str] = {}
    try:
        vz_sets = _odata_get_all_readonly(
            f"{base_url}/InformationRegister_ВидыЗанятостиСотрудников",
            auth=auth,
        )
        vz_latest: Dict[str, Tuple[str, str]] = {}
        for entry in vz_sets:
            for rec in entry.get("RecordSet") or []:
                if not rec or not rec.get("Active", True):
                    continue
                p_str = str(rec.get("Period", ""))
                if p_str > period_end_iso:
                    continue
                emp_k = rec.get("Сотрудник_Key", "")
                if emp_k and (emp_k not in vz_latest or p_str >= vz_latest[emp_k][0]):
                    vz_latest[emp_k] = (p_str, rec.get("ВидЗанятости", ""))
        emp_employment_type = {k: v[1] for k, v in vz_latest.items()}
    except requests.HTTPError:
        pass

    # 4. Занятость позиций штатного расписания на дату
    try:
        occ_rows = _odata_get_all_readonly(
            f"{base_url}/InformationRegister_ЗанятостьПозицийШтатногоРасписания/SliceLast(Period=datetime'{period_end_iso}')",
            auth=auth,
        )
    except requests.HTTPError:
        try:
            occ_rows_raw = _odata_get_all_readonly(
                f"{base_url}/InformationRegister_ЗанятостьПозицийШтатногоРасписания_RecordType",
                auth=auth,
                params={"$filter": f"Period le datetime'{period_end_iso}' and Active eq true"},
            )
        except requests.HTTPError:
            occ_sets = _odata_get_all_readonly(
                f"{base_url}/InformationRegister_ЗанятостьПозицийШтатногоРасписания",
                auth=auth,
            )
            occ_rows_raw = []
            for entry in occ_sets:
                for rec in entry.get("RecordSet") or []:
                    if rec.get("Active", True) and str(rec.get("Period", "")) <= period_end_iso:
                        occ_rows_raw.append(rec)

        latest_occ: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for rec in occ_rows_raw:
            if not rec.get("Active", True):
                continue
            key = (rec.get("ПозицияШтатногоРасписания_Key", ""), rec.get("Сотрудник_Key", ""))
            prev = latest_occ.get(key)
            p_cur = (str(rec.get("Period", "")), int(rec.get("LineNumber", 0) or 0))
            p_prev = (str(prev.get("Period", "")), int(prev.get("LineNumber", 0) or 0)) if prev else None
            if prev is None or p_cur >= p_prev:
                latest_occ[key] = rec
        occ_rows = list(latest_occ.values())

    # 5. Плановый ФОТ сотрудников на дату
    try:
        fot_raw = _odata_get_all_readonly(
            f"{base_url}/InformationRegister_ПлановыйФОТ/SliceLast(Period=datetime'{period_end_iso}')",
            auth=auth,
            params={
                "$filter": "Используется eq true",
                "$select": "Period,Сотрудник_Key,Начисление_Key,ДатаОкончания,ВкладВФОТ,Используется",
            },
        )
    except requests.HTTPError:
        fot_raw = _odata_get_all_readonly(
            f"{base_url}/InformationRegister_ПлановыйФОТ",
            auth=auth,
            params={
                "$filter": "Используется eq true",
                "$select": "Period,Сотрудник_Key,Начисление_Key,ДатаОкончания,ВкладВФОТ,Используется",
            },
        )

    latest_fot: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for rec in fot_raw:
        if str(rec.get("Period", "")) > period_end_iso:
            continue
        if not rec.get("Используется", True):
            continue
        key = (rec.get("Сотрудник_Key", ""), rec.get("Начисление_Key", ""))
        prev = latest_fot.get(key)
        if prev is None or str(rec.get("Period", "")) >= str(prev.get("Period", "")):
            latest_fot[key] = rec

    # Карта настройки колонок тарификации
    active_mappings = list(
        TariffCalculationMapping.objects.filter(is_active=True).exclude(
            column_code=TariffCalculationMapping.COL_IGNORE
        )
    )
    mapping_by_key = {m.calculation_type_key: m.column_code for m in active_mappings}
    hourly_calc_keys = {
        m.calculation_type_key
        for m in active_mappings
        if m.column_code == TariffCalculationMapping.COL_BASE_SALARY
        and "часовому тарифу" in (m.calculation_type_name or "").lower()
    }
    no_bonus_base_keys = {
        m.calculation_type_key
        for m in active_mappings
        if m.column_code == TariffCalculationMapping.COL_BASE_SALARY
        and any(k in (m.calculation_type_name or "").lower() for k in ("совмещ", "замещ"))
    }

    # Агрегируем плановый ФОТ по Сотрудник_Key
    emp_fot: Dict[str, Dict[str, Decimal]] = defaultdict(
        lambda: {
            TariffCalculationMapping.COL_BASE_SALARY: Decimal("0.00"),
            TariffCalculationMapping.COL_HARMFUL: Decimal("0.00"),
            TariffCalculationMapping.COL_VOLUME: Decimal("0.00"),
            TariffCalculationMapping.COL_QUALIFICATION: Decimal("0.00"),
            TariffCalculationMapping.COL_BONUS: Decimal("0.00"),
            TariffCalculationMapping.COL_OTHER: Decimal("0.00"),
        }
    )
    emp_bonus_base: Dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    emp_has_hourly_calc = set()
    for (emp_key, calc_key), rec in latest_fot.items():
        if not emp_key or not _is_active_on_date(rec.get("ДатаОкончания"), report_date):
            continue
        col_code = mapping_by_key.get(calc_key)
        if not col_code:
            continue
        amt = _parse_decimal(rec.get("ВкладВФОТ", 0))
        emp_fot[emp_key][col_code] += amt
        if col_code == TariffCalculationMapping.COL_BASE_SALARY and calc_key not in no_bonus_base_keys:
            emp_bonus_base[emp_key] += amt
        if calc_key in hourly_calc_keys and amt > Decimal("0.00"):
            emp_has_hourly_calc.add(emp_key)

    # 5.1. Часовые тарифные ставки сотрудников из периодических показателей расчёта зарплаты (read-only)
    emp_hourly_rate: Dict[str, Decimal] = {}
    if emp_has_hourly_calc:
        try:
            ind_rows = _odata_get_all_readonly(
                f"{base_url}/Catalog_ПоказателиРасчетаЗарплаты",
                auth=auth,
                params={"$select": "Ref_Key,Идентификатор"},
            )
            hourly_ind_keys = {
                r.get("Ref_Key", "")
                for r in ind_rows
                if r.get("Ref_Key")
                and r.get("Идентификатор") in ("ТарифнаяСтавкаЧасовая", "ЧасовойТарифПоДолжности")
            }
            if hourly_ind_keys:
                ind_sets = _odata_get_all_readonly(
                    f"{base_url}/InformationRegister_ЗначенияПериодическихПоказателейРасчетаЗарплатыСотрудников",
                    auth=auth,
                )
                latest_hourly_rec: Dict[str, Tuple[Tuple[str, int], Dict[str, Any]]] = {}
                for entry in ind_sets:
                    for rec in entry.get("RecordSet") or []:
                        if not rec or not rec.get("Active", True):
                            continue
                        if rec.get("Показатель_Key", "") not in hourly_ind_keys:
                            continue
                        ek = rec.get("Сотрудник_Key", "")
                        if ek not in emp_has_hourly_calc:
                            continue
                        p_str = str(rec.get("Period", ""))
                        if p_str > period_end_iso:
                            continue
                        cur_k = (p_str, int(rec.get("LineNumber", 0) or 0))
                        prev = latest_hourly_rec.get(ek)
                        if prev is None or cur_k >= prev[0]:
                            latest_hourly_rec[ek] = (cur_k, rec)

                for ek, (_, rec) in latest_hourly_rec.items():
                    if not _is_active_on_date(rec.get("ДействуетДо"), report_date):
                        continue
                    val = _parse_decimal(rec.get("Значение", 0))
                    if val > Decimal("0.00"):
                        emp_hourly_rate[ek] = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        except requests.HTTPError:
            pass

    # Локальные справочники портала
    divisions_by_ref = {d.ref_key: d for d in Division.objects.exclude(ref_key="")}
    jobs_by_ref = {j.ref_key: j for j in Job.objects.exclude(ref_key="")}
    users_by_ref = {u.ref_key: u for u in DataBaseUser.objects.exclude(ref_key="")}
    users_by_person_ref = {u.person_ref_key: u for u in DataBaseUser.objects.exclude(person_ref_key="")}

    # Сначала отбираем только актуальные утверждённые позиции ШР на дату,
    # чтобы закрытые/удалённые позиции не перебивали активные в latest_primary_by_emp
    active_staffing_rows: List[Dict[str, Any]] = []
    active_pos_keys = set()
    for pos in staffing_rows:
        if pos.get("DeletionMark") or pos.get("ГруппаПозицийПодразделения"):
            continue
        if not pos.get("Утверждена", True):
            continue
        close_date = _parse_odata_dt(pos.get("ДатаЗакрытия"))
        if pos.get("Закрыта") and (close_date is None or close_date <= report_date):
            continue
        ref_k = pos.get("Ref_Key", "")
        if ref_k:
            active_pos_keys.add(ref_k)
        active_staffing_rows.append(pos)

    # Индексируем занятость по ПозицияШтатногоРасписания_Key:
    # 1) Если доступна КадроваяИсторияСотрудников (emp_hr_state), основную занятость берём из неё по ДолжностьПоШтатномуРасписанию_Key —
    #    в отличие от ЗанятостьПозицийШтатногоРасписания, она не портится отпусками/больничными и хвостами переводов.
    # 2) Из ЗанятостьПозицийШтатногоРасписания всегда берём "Совмещена" (совмещения в КадровойИстории не хранятся),
    #    а при отсутствии КадровойИстории — используем её как fallback и для основных записей.
    occ_by_pos: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    latest_primary_by_emp: Dict[Tuple[str, str], Tuple[str, Dict[str, Any]]] = {}
    hr_primary_emps = set()

    if emp_hr_state:
        for emp_key, hr_info in emp_hr_state.items():
            if hr_info["dismissed"]:
                continue
            pos_key = hr_info["pos_key"]
            if not pos_key or pos_key not in active_pos_keys:
                continue
            is_part_timer = "Совместительство" in emp_employment_type.get(emp_key, "")
            hr_primary_emps.add(emp_key)
            occ_by_pos[pos_key].append(
                {
                    "Сотрудник_Key": emp_key,
                    "ПозицияШтатногоРасписания_Key": pos_key,
                    "ВидЗанятостиПозиции": "Занята",
                    "КоличествоСтавок": hr_info["units"],
                    "_is_combination": is_part_timer,
                    "_is_sovm_status": False,
                }
            )

    for rec in occ_rows:
        occ_status = rec.get("ВидЗанятостиПозиции", "")
        if occ_status not in ("Занята", "ВременноЗанята", "Совмещена"):
            continue
        pos_key = rec.get("ПозицияШтатногоРасписания_Key", "")
        emp_key = rec.get("Сотрудник_Key", "")
        if not pos_key or pos_key not in active_pos_keys:
            continue

        hr_info = emp_hr_state.get(emp_key)
        if hr_info and hr_info["dismissed"]:
            continue

        doc_type = str(rec.get("ДокументОснование_Type", "") or "")
        is_sovm_status = occ_status == "Совмещена" or "Совмещение" in doc_type
        is_part_timer = "Совместительство" in emp_employment_type.get(emp_key, "")

        if is_sovm_status:
            # Срок окончания проверяем только для совмещений, т.к. по Занята/ВременноЗанята 1С сама ставит Свободна
            if not _is_active_on_date(rec.get("ДействуетДо"), report_date):
                continue
            rec["_is_combination"] = True
            rec["_is_sovm_status"] = True
            occ_by_pos[pos_key].append(rec)
            continue

        if emp_key and emp_key in hr_primary_emps:
            # Основная позиция уже точно взята из КадроваяИсторияСотрудников
            if occ_status == "ВременноЗанята" and pos_key != hr_info["pos_key"]:
                # Временное замещение другой позиции сверх основной
                rec["_is_combination"] = is_part_timer
                rec["_is_sovm_status"] = False
                primary_k = (emp_key, occ_status)
                p_str = str(rec.get("Period", "") or "")
                prev = latest_primary_by_emp.get(primary_k)
                if prev is None or p_str >= prev[0]:
                    latest_primary_by_emp[primary_k] = (p_str, rec)
            continue

        rec["_is_combination"] = is_part_timer
        rec["_is_sovm_status"] = False
        p_str = str(rec.get("Period", "") or "")
        if emp_key:
            primary_k = (emp_key, occ_status)
            prev = latest_primary_by_emp.get(primary_k)
            if prev is None or p_str >= prev[0]:
                latest_primary_by_emp[primary_k] = (p_str, rec)
        else:
            occ_by_pos[pos_key].append(rec)

    for _, rec in latest_primary_by_emp.values():
        occ_by_pos[rec.get("ПозицияШтатногоРасписания_Key", "")].append(rec)

    # Формируем строки снимка
    lines_buffer: List[Tuple[Tuple, TariffSnapshotLine]] = []
    total_approved = Decimal("0.00")
    total_occupied = Decimal("0.00")
    total_base = Decimal("0.00")
    total_harmful = Decimal("0.00")
    total_volume = Decimal("0.00")
    total_qual = Decimal("0.00")
    total_bonus = Decimal("0.00")
    total_other = Decimal("0.00")
    total_accrued = Decimal("0.00")
    seen_employees = set()

    # Чтобы ФОТ одного сотрудника не дублировался и не возникали дубли одной позиции
    allocated_fot_employees = set()
    seen_primary_emp = set()

    for pos in active_staffing_rows:
        pos_key = pos.get("Ref_Key", "")
        div_key = pos.get("Подразделение_Key", "")
        job_key = pos.get("Должность_Key", "")
        approved_units = _parse_decimal(pos.get("КоличествоСтавок", 0))
        total_approved += approved_units

        div_obj = divisions_by_ref.get(div_key)
        div_code = div_obj.code if div_obj else ""
        div_name = div_obj.name if div_obj else (pos.get("Description") or "Без подразделения")

        job_obj = jobs_by_ref.get(job_key)
        job_1c = jobs_1c.get(job_key, {})
        job_name = (job_obj.name if job_obj else job_1c.get("Description")) or pos.get("Description") or ""
        okpdr = (job_obj.code if job_obj and job_obj.code else "") or ""

        pos_occupants = occ_by_pos.get(pos_key, [])
        pos_occ_sum = Decimal("0.00")

        for occ in pos_occupants:
            emp_key = occ.get("Сотрудник_Key", "")
            occ_status = occ.get("ВидЗанятостиПозиции", "")
            is_comb = bool(occ.get("_is_combination"))
            is_sovm_status = bool(occ.get("_is_sovm_status"))
            if emp_key and not is_sovm_status and (emp_key, occ_status) in seen_primary_emp:
                # Исключаем дубль основной/совместительской позиции по одному (Сотрудник_Key, статус)
                continue

            units = _parse_decimal(occ.get("КоличествоСтавок", 0))
            pos_occ_sum += units
            total_occupied += units

            emp_1c = emps_1c.get(emp_key, {})
            emp_obj = users_by_ref.get(emp_key) or users_by_person_ref.get(
                emp_1c.get("ФизическоеЛицо_Key", "")
            )
            if emp_1c.get("Description"):
                emp_name = str(emp_1c["Description"]).strip()
            elif emp_obj:
                emp_name = f"{emp_obj.last_name} {emp_obj.first_name} {emp_obj.surname}".strip() or str(emp_obj)
            else:
                emp_name = f"Сотрудник 1С ({emp_key[:8]})"

            if emp_key:
                seen_employees.add(emp_key)
                if not is_sovm_status:
                    seen_primary_emp.add((emp_key, occ_status))

            # Доплата за совмещение в 1С начисляется по основной должности сотрудника,
            # поэтому для строки Совмещена по той же учётной записи суммы оставляем 0.00
            if emp_key and not is_sovm_status and emp_key not in allocated_fot_employees:
                sums = emp_fot.get(emp_key, {})
                bon_base = emp_bonus_base.get(emp_key, Decimal("0.00"))
                line_hourly_rate = emp_hourly_rate.get(emp_key)
                allocated_fot_employees.add(emp_key)
            else:
                sums = {}
                bon_base = Decimal("0.00")
                line_hourly_rate = None

            b_sal = sums.get(TariffCalculationMapping.COL_BASE_SALARY, Decimal("0.00"))
            h_amt = sums.get(TariffCalculationMapping.COL_HARMFUL, Decimal("0.00"))
            v_amt = sums.get(TariffCalculationMapping.COL_VOLUME, Decimal("0.00"))
            q_amt = sums.get(TariffCalculationMapping.COL_QUALIFICATION, Decimal("0.00"))
            bon = sums.get(TariffCalculationMapping.COL_BONUS, Decimal("0.00"))
            if bon == Decimal("0.00") and bon_base > Decimal("0.00"):
                # Премия 15% рассчитывается от оклада (включая РК), но без доплат за совмещение/замещение
                bon = (bon_base * Decimal("0.15")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            oth = sums.get(TariffCalculationMapping.COL_OTHER, Decimal("0.00"))
            row_tot = b_sal + h_amt + v_amt + q_amt + bon + oth

            total_base += b_sal
            total_harmful += h_amt
            total_volume += v_amt
            total_qual += q_amt
            total_bonus += bon
            total_other += oth
            total_accrued += row_tot

            sort_tuple = (_division_sort_key(div_code, div_name), job_name.lower(), emp_name.lower())
            line = TariffSnapshotLine(
                division=div_obj,
                division_code=div_code,
                division_name=div_name,
                job=job_obj,
                job_name=job_name,
                okpdr_code=okpdr[:32],
                employee=emp_obj,
                employee_name=emp_name,
                is_combination=is_comb,
                is_vacant=False,
                staff_units=units,
                base_salary=b_sal,
                hourly_rate=line_hourly_rate,
                harmful_allowance=h_amt,
                volume_allowance=v_amt,
                qualification_allowance=q_amt,
                bonus_amount=bon,
                other_amount=oth,
                total_accrued=row_tot,
            )
            lines_buffer.append((sort_tuple, line))

        # Если по позиции остались свободные штатные единицы — выводим строку с пустым ФИО
        vacant_units = approved_units - pos_occ_sum
        if vacant_units > Decimal("0.00"):
            sort_tuple = (_division_sort_key(div_code, div_name), job_name.lower(), "яяя_вакансия")
            vac_line = TariffSnapshotLine(
                division=div_obj,
                division_code=div_code,
                division_name=div_name,
                job=job_obj,
                job_name=job_name,
                okpdr_code=okpdr[:32],
                employee=None,
                employee_name="",
                is_combination=False,
                is_vacant=True,
                staff_units=vacant_units,
            )
            lines_buffer.append((sort_tuple, vac_line))

    total_vacant = max(total_approved - total_occupied, Decimal("0.00"))
    snap_title = (title or "").strip() or f"Тарификация на {report_date:%d.%m.%Y}"

    if snapshot is None:
        snapshot = TariffSnapshot.objects.create(
            report_date=report_date,
            title=snap_title,
            source=TariffSnapshot.SOURCE_ODATA,
            total_staff_approved=total_approved,
            total_staff_occupied=total_occupied,
            total_staff_vacant=total_vacant,
            total_base_salary=total_base,
            total_harmful=total_harmful,
            total_volume=total_volume,
            total_qualification=total_qual,
            total_bonus=total_bonus,
            total_other=total_other,
            total_accrued=total_accrued,
            employees_count=len(seen_employees),
            notes=notes or "",
            created_by=user,
        )
    else:
        snapshot.lines.all().delete()
        snapshot.source = TariffSnapshot.SOURCE_ODATA
        snapshot.total_staff_approved = total_approved
        snapshot.total_staff_occupied = total_occupied
        snapshot.total_staff_vacant = total_vacant
        snapshot.total_base_salary = total_base
        snapshot.total_harmful = total_harmful
        snapshot.total_volume = total_volume
        snapshot.total_qualification = total_qual
        snapshot.total_bonus = total_bonus
        snapshot.total_other = total_other
        snapshot.total_accrued = total_accrued
        snapshot.employees_count = len(seen_employees)
        snapshot.save(
            update_fields=[
                "source",
                "total_staff_approved",
                "total_staff_occupied",
                "total_staff_vacant",
                "total_base_salary",
                "total_harmful",
                "total_volume",
                "total_qualification",
                "total_bonus",
                "total_other",
                "total_accrued",
                "employees_count",
            ]
        )

    lines_buffer.sort(key=lambda pair: pair[0])
    ordered_lines: List[TariffSnapshotLine] = []
    for idx, (_, line) in enumerate(lines_buffer):
        line.snapshot = snapshot
        line.sort_order = idx
        ordered_lines.append(line)

    TariffSnapshotLine.objects.bulk_create(ordered_lines, batch_size=500)
    return snapshot


@transaction.atomic
def recalculate_tariff_snapshot_totals(snapshot: TariffSnapshot) -> TariffSnapshot:
    """Пересчитывает итоговые показатели снимка после редактирования или удаления строк."""
    total_occupied = Decimal("0.00")
    total_vacant = Decimal("0.00")
    total_base = Decimal("0.00")
    total_harmful = Decimal("0.00")
    total_volume = Decimal("0.00")
    total_qual = Decimal("0.00")
    total_bonus = Decimal("0.00")
    total_other = Decimal("0.00")
    total_accrued = Decimal("0.00")
    unique_employees = set()

    for ln in snapshot.lines.all():
        units = Decimal(ln.staff_units or 0)
        if ln.is_vacant:
            total_vacant += units
        else:
            total_occupied += units
            if ln.employee_id:
                unique_employees.add(("id", ln.employee_id))
            elif (ln.employee_name or "").strip():
                unique_employees.add(("name", (ln.employee_name or "").strip()))
            else:
                unique_employees.add(("line", ln.pk))
        total_base += Decimal(ln.base_salary or 0)
        total_harmful += Decimal(ln.harmful_allowance or 0)
        total_volume += Decimal(ln.volume_allowance or 0)
        total_qual += Decimal(ln.qualification_allowance or 0)
        total_bonus += Decimal(ln.bonus_amount or 0)
        total_other += Decimal(ln.other_amount or 0)
        total_accrued += Decimal(ln.total_accrued or 0)

    snapshot.total_staff_occupied = total_occupied
    snapshot.total_staff_vacant = total_vacant
    snapshot.total_staff_approved = total_occupied + total_vacant
    snapshot.total_base_salary = total_base
    snapshot.total_harmful = total_harmful
    snapshot.total_volume = total_volume
    snapshot.total_qualification = total_qual
    snapshot.total_bonus = total_bonus
    snapshot.total_other = total_other
    snapshot.total_accrued = total_accrued
    snapshot.employees_count = len(unique_employees)
    snapshot.save(
        update_fields=[
            "total_staff_occupied",
            "total_staff_vacant",
            "total_staff_approved",
            "total_base_salary",
            "total_harmful",
            "total_volume",
            "total_qualification",
            "total_bonus",
            "total_other",
            "total_accrued",
            "employees_count",
        ]
    )
    return snapshot


def _parse_manual_group_code(code: str) -> Optional[Tuple[int, int, int, int]]:
    """Разбирает ручной код группировки формата X.XX.XX.XX (4 уровня)."""
    c = (code or "").strip()
    parts = c.split(".")
    if len(parts) != 4 or not all(p.isdigit() for p in parts):
        return None
    return (int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3]))


def _manual_parent_code(parsed: Tuple[int, int, int, int]) -> Optional[str]:
    """Возвращает код родительского уровня для 4-уровневого кода X.XX.XX.XX."""
    a, b, c, d = parsed
    if d != 0:
        return f"{a}.{b:02d}.{c:02d}.00"
    if c != 0:
        return f"{a}.{b:02d}.00.00"
    if b != 0:
        return f"{a}.00.00.00"
    return None


def build_tariff_division_tree(lines: Any) -> List[Dict[str, Any]]:
    """Строит плоский список узлов дерева подразделений.

    Если у подразделений настроена ручная группировка (`is_manual_group_code=True`
    в формате X.XX.XX.XX), дерево и порядок сортировки строятся строго по ней,
    неразмещённые подразделения помещаются в конец иерархии, а отображаемым кодом
    остаётся код подразделения из 1С.
    """
    all_divs = list(Division.objects.all())
    div_by_id: Dict[int, Division] = {d.pk: d for d in all_divs}
    div_by_code: Dict[str, Division] = {
        (d.code or "").strip(): d for d in all_divs if (d.code or "").strip()
    }
    div_by_name: Dict[str, Division] = {
        (d.name or "").strip(): d for d in all_divs if (d.name or "").strip()
    }
    manual_divs_by_group_code: Dict[str, Division] = {
        (d.tariff_group_code or "").strip(): d
        for d in all_divs
        if d.is_manual_group_code and _parse_manual_group_code(d.tariff_group_code) is not None
    }
    has_manual_hierarchy = bool(manual_divs_by_group_code)

    active_divs_by_code = {
        (d.code or "").strip(): d.name
        for d in all_divs
        if d.active and (d.code or "").strip()
    }

    node_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
    code_to_key: Dict[str, Tuple[str, str]] = {}
    group_code_to_key: Dict[str, Tuple[str, str]] = {}

    def _resolve_division(ln: Any) -> Optional[Division]:
        if getattr(ln, "division_id", None) and ln.division_id in div_by_id:
            return div_by_id[ln.division_id]
        c = (getattr(ln, "division_code", "") or "").strip()
        if c and c in div_by_code:
            return div_by_code[c]
        n = (getattr(ln, "division_name", "") or "").strip()
        if n and n in div_by_name:
            return div_by_name[n]
        return None

    def _get_or_create_node(code: str, name: str, div_obj: Optional[Division] = None) -> Dict[str, Any]:
        c = (code or "").strip()
        if div_obj is not None and (div_obj.code or "").strip():
            c = div_obj.code.strip()
        n = (name or "").strip() or (div_obj.name.strip() if div_obj else "") or active_divs_by_code.get(c) or "Без подразделения"

        g_code = ""
        if has_manual_hierarchy and div_obj is not None and div_obj.is_manual_group_code:
            cand = (div_obj.tariff_group_code or "").strip()
            if _parse_manual_group_code(cand) is not None:
                g_code = cand

        k = (g_code or c, n) if has_manual_hierarchy else (c, n)
        if k not in node_map:
            node_map[k] = {
                "code": c,
                "group_code": g_code,
                "name": n,
                "lines": [],
                "children": [],
                "units": 0.0,
                "base_salary": 0.0,
                "harmful": 0.0,
                "volume": 0.0,
                "qualification": 0.0,
                "bonus": 0.0,
                "other": 0.0,
                "total": 0.0,
                "tree_units": 0.0,
                "tree_base_salary": 0.0,
                "tree_harmful": 0.0,
                "tree_volume": 0.0,
                "tree_qualification": 0.0,
                "tree_bonus": 0.0,
                "tree_other": 0.0,
                "tree_total": 0.0,
                "parent_key": None,
                "level": 0,
            }
            if c and c not in code_to_key:
                code_to_key[c] = k
            if g_code and g_code not in group_code_to_key:
                group_code_to_key[g_code] = k
        return node_map[k]

    for ln in lines:
        div_obj = _resolve_division(ln)
        grp = _get_or_create_node(ln.division_code, ln.division_name, div_obj=div_obj)
        grp["lines"].append(ln)
        if not ln.is_vacant:
            grp["units"] += float(ln.staff_units)
            grp["base_salary"] += float(ln.base_salary)
            grp["harmful"] += float(ln.harmful_allowance)
            grp["volume"] += float(ln.volume_allowance)
            grp["qualification"] += float(ln.qualification_allowance)
            grp["bonus"] += float(ln.bonus_amount)
            grp["other"] += float(ln.other_amount)
            grp["total"] += float(ln.total_accrued)

    if has_manual_hierarchy:
        # Создаём недостающие родительские узлы из ручной структуры (например, Управление без прямых сотрудников)
        for g_code in list(group_code_to_key.keys()):
            parsed = _parse_manual_group_code(g_code)
            while parsed is not None:
                p_code = _manual_parent_code(parsed)
                if not p_code:
                    break
                if p_code not in group_code_to_key and p_code in manual_divs_by_group_code:
                    p_div = manual_divs_by_group_code[p_code]
                    _get_or_create_node(p_div.code, p_div.name, div_obj=p_div)
                parsed = _parse_manual_group_code(p_code)

        def _node_sort_key(node: Dict[str, Any]) -> Tuple:
            parsed = _parse_manual_group_code(node.get("group_code", ""))
            if parsed is not None:
                return (0, parsed, node["name"].lower())
            # Подразделения без ручного кода — в самый конец иерархии
            return (1, _division_sort_key(node["code"], node["name"]))

        roots: List[Dict[str, Any]] = []
        for key in sorted(node_map.keys(), key=lambda k_item: _node_sort_key(node_map[k_item])):
            node = node_map[key]
            parent_node = None
            parsed = _parse_manual_group_code(node.get("group_code", ""))
            while parsed is not None:
                p_code = _manual_parent_code(parsed)
                if not p_code:
                    break
                p_key = group_code_to_key.get(p_code)
                if p_key and p_key != key and p_key in node_map:
                    parent_node = node_map[p_key]
                    break
                parsed = _parse_manual_group_code(p_code)
            if parent_node is not None:
                node["parent_key"] = (parent_node["group_code"] or parent_node["code"], parent_node["name"])
                parent_node["children"].append(node)
            else:
                roots.append(node)
    else:
        existing_keys = list(node_map.keys())
        for c, _ in existing_keys:
            if "." not in c:
                continue
            parts = [p for p in c.split(".") if p]
            for end_idx in range(1, len(parts)):
                p_code = ".".join(parts[:end_idx])
                if p_code not in code_to_key and p_code in active_divs_by_code:
                    _get_or_create_node(p_code, active_divs_by_code[p_code])

        def _node_sort_key(node: Dict[str, Any]) -> Tuple:
            return _division_sort_key(node["code"], node["name"])

        roots = []
        for key in sorted(node_map.keys(), key=lambda item: _division_sort_key(item[0], item[1])):
            node = node_map[key]
            c = node["code"]
            parent_node = None
            if "." in c:
                parts = [p for p in c.split(".") if p]
                for end_idx in range(len(parts) - 1, 0, -1):
                    p_code = ".".join(parts[:end_idx])
                    p_key = code_to_key.get(p_code)
                    if p_key and p_key != key and p_key in node_map:
                        parent_node = node_map[p_key]
                        break
            if parent_node is not None:
                node["parent_key"] = (parent_node["code"], parent_node["name"])
                parent_node["children"].append(node)
            else:
                roots.append(node)

    groups: List[Dict[str, Any]] = []
    counter = [0]

    def _walk(node: Dict[str, Any], level: int, parent_id: str, ancestors: List[str]) -> Dict[str, float]:
        counter[0] += 1
        node_id = f"div-node-{counter[0]}"
        node["node_id"] = node_id
        node["level"] = level
        node["parent_id"] = parent_id
        node["ancestors_str"] = " ".join(ancestors)
        self_and_anc = ancestors + [node_id]
        node["self_and_ancestors_str"] = " ".join(self_and_anc)
        node["has_children"] = bool(node["children"])

        groups.append(node)

        agg = {
            "units": node["units"],
            "base_salary": node["base_salary"],
            "harmful": node["harmful"],
            "volume": node["volume"],
            "qualification": node["qualification"],
            "bonus": node["bonus"],
            "other": node["other"],
            "total": node["total"],
        }
        node["children"].sort(key=_node_sort_key)
        for ch in node["children"]:
            ch_agg = _walk(ch, level + 1, node_id, self_and_anc)
            for f_name in agg:
                agg[f_name] += ch_agg[f_name]

        node["tree_units"] = agg["units"]
        node["tree_base_salary"] = agg["base_salary"]
        node["tree_harmful"] = agg["harmful"]
        node["tree_volume"] = agg["volume"]
        node["tree_qualification"] = agg["qualification"]
        node["tree_bonus"] = agg["bonus"]
        node["tree_other"] = agg["other"]
        node["tree_total"] = agg["total"]
        return agg

    roots.sort(key=_node_sort_key)
    for root_node in roots:
        _walk(root_node, 0, "", [])
    return groups


def export_tariff_snapshot_excel(snapshot: TariffSnapshot) -> openpyxl.Workbook:
    """Формирует Excel (.xlsx) по форме 'Тарификационный список' с иерархической группировкой (outline) и формулами."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Тарификация"
    ws.sheet_properties.outlinePr.summaryBelow = False
    ws.sheet_view.showOutlineSymbols = True

    navy_fill = PatternFill(start_color="0D2A54", end_color="0D2A54", fill_type="solid")
    div_fills = [
        PatternFill(start_color="D9E6F7", end_color="D9E6F7", fill_type="solid"),
        PatternFill(start_color="E8F0FE", end_color="E8F0FE", fill_type="solid"),
        PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid"),
        PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid"),
    ]
    sub_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    total_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
    thin = Side(style="thin", color="94A3B8")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    title_font = Font(name="Calibri", size=14, bold=True, color="0D2A54")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    div_font = Font(name="Calibri", size=10, bold=True, color="0D2A54")
    bold_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    reg_font = Font(name="Calibri", size=10, color="0F172A")
    vac_font = Font(name="Calibri", size=10, italic=True, color="64748B")

    # Заголовок
    ws.merge_cells("A1:N1")
    ws["A1"] = f"Тарификационный список на {snapshot.report_date:%d.%m.%Y}"
    ws["A1"].font = title_font
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    headers = [
        "Внутренний код",
        "Структурное подразделение",
        "Должность (специальность, профессия)",
        "Код по ОКПДР",
        "Занятых штатных единиц",
        "Фамилия Имя Отчество",
        "Тарифная ставка (оклад), руб.",
        "За вредные условия труда 4%, руб.",
        "Увеличение объема работ, руб.",
        "За высокую проф. квалификацию, руб.",
        "Премия 15% от оклада, руб.",
        "Прочие доплаты, руб.",
        "Всего начислено, руб.",
        "Часовая ставка, руб./час",
    ]
    for col_i, h in enumerate(headers, start=1):
        c = ws.cell(row=3, column=col_i, value=h)
        c.font = hdr_font
        c.fill = navy_fill
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[3].height = 36

    for col_i in range(1, 15):
        c = ws.cell(row=4, column=col_i, value=col_i)
        c.font = bold_font
        c.fill = sub_fill
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center")

    all_lines = list(snapshot.lines.select_related("division").order_by("sort_order", "id"))
    tree_nodes = build_tariff_division_tree(all_lines)
    root_nodes = [n for n in tree_nodes if n["level"] == 0]

    row_cursor = [5]
    money_cols = (7, 8, 9, 10, 11, 12, 13)
    num_fmt = "#,##0.00"

    def _write_node(node: Dict[str, Any]) -> int:
        header_row = row_cursor[0]
        row_cursor[0] += 1
        lvl = int(node["level"])
        fill = div_fills[min(lvl, len(div_fills) - 1)]
        indent = "  " * lvl

        ws.cell(row=header_row, column=1, value=node["code"]).font = div_font
        ws.cell(row=header_row, column=2, value=f"{indent}{node['name']}").font = div_font
        for col_i in range(1, 15):
            cell = ws.cell(row=header_row, column=col_i)
            cell.fill = fill
            cell.border = border
            cell.font = div_font
        if lvl > 0:
            ws.row_dimensions[header_row].outline_level = min(lvl, 7)

        # Сначала собственные строки подразделения (сотрудники / вакансии), затем дочерние подразделения
        own_start = row_cursor[0]
        for ln in node["lines"]:
            r = row_cursor[0]
            row_cursor[0] += 1
            if ln.is_vacant:
                emp_label = ""
                units_val: Any = ""
            else:
                emp_label = f"совмещение {ln.employee_name}" if ln.is_combination else ln.employee_name
                units_val = float(ln.staff_units)
            expected_15 = (Decimal(ln.base_salary or 0) * Decimal("0.15")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if not ln.is_vacant and (
                Decimal(ln.bonus_amount or 0) == expected_15
                or (Decimal(ln.bonus_amount or 0) == Decimal("0.00") and Decimal(ln.base_salary or 0) > Decimal("0.00"))
            ):
                bonus_val: Any = f"=ROUND(G{r}*0.15,2)"
            else:
                bonus_val = float(ln.bonus_amount)
            hourly_val: Any = float(ln.hourly_rate) if (not ln.is_vacant and ln.hourly_rate is not None) else ""
            vals = [
                "",
                "",
                ln.job_name,
                ln.okpdr_code,
                units_val,
                emp_label,
                float(ln.base_salary),
                float(ln.harmful_allowance),
                float(ln.volume_allowance),
                float(ln.qualification_allowance),
                bonus_val,
                float(ln.other_amount),
                f"=SUM(G{r}:L{r})",
                hourly_val,
            ]
            for col_i, val in enumerate(vals, start=1):
                c = ws.cell(row=r, column=col_i, value=val)
                c.font = reg_font
                c.border = border
                if col_i == 5:
                    c.number_format = "0.00"
                    c.alignment = Alignment(horizontal="center")
                elif col_i in money_cols or col_i == 14:
                    c.number_format = num_fmt
                    c.alignment = Alignment(horizontal="right")
                elif col_i == 4:
                    c.alignment = Alignment(horizontal="center")
            ws.row_dimensions[r].outline_level = min(lvl + 1, 7)
        own_end = row_cursor[0] - 1

        child_header_rows: List[int] = []
        for ch in node["children"]:
            child_header_rows.append(_write_node(ch))

        # Сводные формулы в строке заголовка подразделения сверху (не дублируют детей и собственные строки)
        for col_i in (5,) + money_cols:
            col_let = get_column_letter(col_i)
            parts: List[str] = [f"{col_let}{ch_r}" for ch_r in child_header_rows]
            if own_end >= own_start:
                parts.append(f"{col_let}{own_start}:{col_let}{own_end}")
            c_hdr = ws.cell(row=header_row, column=col_i)
            if parts:
                c_hdr.value = f"=SUM({','.join(parts)})"
            else:
                c_hdr.value = 0
            c_hdr.number_format = "0.00" if col_i == 5 else num_fmt
            c_hdr.alignment = Alignment(horizontal="center" if col_i == 5 else "right")

        return header_row

    root_header_rows: List[int] = []
    for root_node in root_nodes:
        root_header_rows.append(_write_node(root_node))

    row = row_cursor[0]
    # Общий итог ВСЕГО (суммирует только корневые узлы level=0)
    ws.cell(row=row, column=2, value="ВСЕГО по авиакомпании").font = div_font
    for col_i in range(1, 15):
        c = ws.cell(row=row, column=col_i)
        c.fill = total_fill
        c.border = border
        c.font = div_font
        if col_i in (5,) + money_cols and root_header_rows:
            col_let = get_column_letter(col_i)
            c.value = "=" + "+".join(f"{col_let}{r}" for r in root_header_rows)
            c.number_format = "0.00" if col_i == 5 else num_fmt
            c.alignment = Alignment(horizontal="center" if col_i == 5 else "right")
    row += 2

    # Сводка штатных единиц
    summary_rows = [
        ("Занятых штатных должностей", float(snapshot.total_staff_occupied)),
        ("Утверждено по штатному расписанию", float(snapshot.total_staff_approved)),
        ("Свободно штатных единиц", float(snapshot.total_staff_vacant)),
    ]
    for lbl, val in summary_rows:
        ws.cell(row=row, column=2, value=lbl).font = bold_font
        c_val = ws.cell(row=row, column=5, value=val)
        c_val.font = vac_font if "Свободно" in lbl else bold_font
        c_val.number_format = "0.00"
        c_val.alignment = Alignment(horizontal="center")
        row += 1

    widths = {
        1: 15, 2: 34, 3: 42, 4: 14, 5: 15, 6: 32,
        7: 18, 8: 16, 9: 16, 10: 18, 11: 16, 12: 15, 13: 18, 14: 16,
    }
    for col_i, w in widths.items():
        ws.column_dimensions[get_column_letter(col_i)].width = w

    ws.freeze_panes = "A5"
    return wb


def build_tariff_analytics(
    compare_from_id: Optional[int] = None,
    compare_to_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Строит исторические отчёты для руководства и HR по сохранённым снимкам тарификации."""
    snapshots = list(TariffSnapshot.objects.order_by("report_date", "created_at"))
    timeline = [
        {
            "id": s.pk,
            "date": f"{s.report_date:%d.%m.%Y}",
            "title": s.title,
            "total_accrued": float(s.total_accrued),
            "base_salary": float(s.total_base_salary),
            "allowances": float(
                s.total_harmful + s.total_volume + s.total_qualification + s.total_other
            ),
            "bonus": float(s.total_bonus),
            "occupied": float(s.total_staff_occupied),
            "vacant": float(s.total_staff_vacant),
            "employees": s.employees_count,
        }
        for s in snapshots
    ]

    snap_by_id = {s.pk: s for s in snapshots}
    snap_to = snap_by_id.get(compare_to_id) or (snapshots[-1] if snapshots else None)
    snap_from = snap_by_id.get(compare_from_id) or (
        snapshots[-2] if len(snapshots) >= 2 else snap_to
    )

    division_stats: List[Dict[str, Any]] = []
    hr_insights: Dict[str, Any] = {
        "combinations_count": 0,
        "part_time_count": 0,
        "vacant_positions_count": 0,
        "fill_rate_percent": 0.0,
    }
    structure_breakdown: List[Dict[str, Any]] = []

    if snap_to:
        lines_to = list(snap_to.lines.all())
        div_agg: Dict[str, Dict[str, Any]] = {}
        for ln in lines_to:
            d_key = f"{ln.division_code} {ln.division_name}".strip() or "Без подразделения"
            if d_key not in div_agg:
                div_agg[d_key] = {
                    "code": ln.division_code,
                    "name": ln.division_name or "Без подразделения",
                    "label": d_key,
                    "occupied_units": Decimal("0.00"),
                    "vacant_units": Decimal("0.00"),
                    "total_accrued": Decimal("0.00"),
                    "employees": 0,
                }
            if ln.is_vacant:
                div_agg[d_key]["vacant_units"] += ln.staff_units
                hr_insights["vacant_positions_count"] += 1
            else:
                div_agg[d_key]["occupied_units"] += ln.staff_units
                div_agg[d_key]["total_accrued"] += ln.total_accrued
                div_agg[d_key]["employees"] += 1
                if ln.is_combination:
                    hr_insights["combinations_count"] += 1
                if Decimal("0.00") < ln.staff_units < Decimal("1.00"):
                    hr_insights["part_time_count"] += 1

        for item in div_agg.values():
            app_units = item["occupied_units"] + item["vacant_units"]
            fill_pct = (
                round(float(item["occupied_units"] / app_units * 100), 1)
                if app_units > 0
                else 100.0
            )
            division_stats.append(
                {
                    "code": item["code"],
                    "name": item["name"],
                    "label": item["label"],
                    "occupied_units": float(item["occupied_units"]),
                    "vacant_units": float(item["vacant_units"]),
                    "fill_percent": fill_pct,
                    "total_accrued": float(item["total_accrued"]),
                    "employees": item["employees"],
                }
            )
        division_stats.sort(key=lambda x: _division_sort_key(x["code"], x["name"]))

        if snap_to.total_staff_approved > 0:
            hr_insights["fill_rate_percent"] = round(
                float(snap_to.total_staff_occupied / snap_to.total_staff_approved * 100), 1
            )

        structure_breakdown = [
            {"label": "Оклады / тариф", "amount": float(snap_to.total_base_salary)},
            {"label": "Премия 15%", "amount": float(snap_to.total_bonus)},
            {"label": "Увеличение объёма", "amount": float(snap_to.total_volume)},
            {"label": "Вредность 4%", "amount": float(snap_to.total_harmful)},
            {"label": "Квалификация", "amount": float(snap_to.total_qualification)},
            {"label": "Прочие доплаты", "amount": float(snap_to.total_other)},
        ]

    # Сравнение двух дат (Дельта по подразделениям)
    comparison_rows: List[Dict[str, Any]] = []
    if snap_from and snap_to:
        def _agg_snap(snap: TariffSnapshot) -> Dict[str, Dict[str, Decimal]]:
            res: Dict[str, Dict[str, Decimal]] = defaultdict(
                lambda: {"units": Decimal("0.00"), "accrued": Decimal("0.00")}
            )
            for ln in snap.lines.filter(is_vacant=False):
                k = f"{ln.division_code} {ln.division_name}".strip() or "Без подразделения"
                res[k]["units"] += ln.staff_units
                res[k]["accrued"] += ln.total_accrued
            return res

        m_from = _agg_snap(snap_from)
        m_to = _agg_snap(snap_to)
        all_keys = sorted(set(m_from.keys()) | set(m_to.keys()), key=lambda k: _division_sort_key(k.split(" ")[0], k))
        for k in all_keys:
            u1, a1 = m_from[k]["units"], m_from[k]["accrued"]
            u2, a2 = m_to[k]["units"], m_to[k]["accrued"]
            delta_a = a2 - a1
            delta_pct = round(float(delta_a / a1 * 100), 1) if a1 > 0 else (100.0 if a2 > 0 else 0.0)
            comparison_rows.append(
                {
                    "division": k,
                    "units_from": float(u1),
                    "units_to": float(u2),
                    "units_delta": float(u2 - u1),
                    "accrued_from": float(a1),
                    "accrued_to": float(a2),
                    "accrued_delta": float(delta_a),
                    "accrued_delta_pct": delta_pct,
                }
            )

    return {
        "snapshots": snapshots,
        "timeline": timeline,
        "snap_from": snap_from,
        "snap_to": snap_to,
        "division_stats": division_stats,
        "hr_insights": hr_insights,
        "structure_breakdown": structure_breakdown,
        "comparison_rows": comparison_rows,
    }
