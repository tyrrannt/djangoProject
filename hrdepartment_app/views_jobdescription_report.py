# -*- coding: utf-8 -*-
"""Отчёт по должностным инструкциям (ДИ) в разрезе новой структуры подразделений и штатного расписания."""

import datetime
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

import openpyxl
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.encoding import escape_uri_path
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from customers_app.models import Division, TariffSnapshot, TariffSnapshotLine
from customers_app.services.report_access import report_access_required
from customers_app.views_tariffication import (
    _build_1c_division_tree_nodes,
    _build_manual_division_tree_nodes,
)
from hrdepartment_app.models import DocumentsJobDescription


def _resolve_snapshot(request: HttpRequest) -> Tuple[List[TariffSnapshot], Optional[TariffSnapshot]]:
    snapshots = list(TariffSnapshot.objects.order_by("-report_date", "-pk"))
    if not snapshots:
        return [], None
    snap_param = (request.GET.get("snapshot") or "").strip()
    if snap_param.isdigit():
        snap_id = int(snap_param)
        for snap in snapshots:
            if snap.pk == snap_id:
                return snapshots, snap
    return snapshots, snapshots[0]


def _build_jd_structure_report(snapshot: Optional[TariffSnapshot], show_vacant: bool = False) -> Dict[str, Any]:
    """Собирает иерархию подразделений (из редактора структуры), штатные должности из снимка и привязанные ДИ."""
    today = datetime.date.today()

    active_divs = list(Division.objects.filter(active=True).order_by("code", "name"))
    active_div_ids = {d.pk for d in active_divs}
    manual_tree, unassigned_nodes = _build_manual_division_tree_nodes(active_divs)
    if manual_tree:
        root_tree = manual_tree
    else:
        root_tree = _build_1c_division_tree_nodes(active_divs)
        unassigned_nodes = []

    all_jds = list(
        DocumentsJobDescription.objects.select_related(
            "document_division", "document_job", "document_order"
        ).order_by("-actuality", "-validity_period_start", "-document_date", "-pk")
    )
    replaced_ids: Set[int] = set(
        DocumentsJobDescription.objects.filter(parent_document__isnull=False)
        .values_list("parent_document_id", flat=True)
    )

    def _is_actual(jd: DocumentsJobDescription) -> bool:
        if not jd.actuality:
            return False
        if jd.pk in replaced_ids:
            return False
        if jd.validity_period_end and jd.validity_period_end < today:
            return False
        return True

    def _outdated_reason(jd: DocumentsJobDescription) -> str:
        if jd.pk in replaced_ids:
            return "Заменён новой редакцией"
        if jd.validity_period_end and jd.validity_period_end < today:
            return f"Истёк срок ({jd.validity_period_end:%d.%m.%Y})"
        if not jd.actuality:
            return "Отмечен неактуальным"
        return "Актуален"

    def _effective_date(jd: DocumentsJobDescription) -> Optional[datetime.date]:
        return jd.validity_period_start or jd.document_date

    jds_by_pair: Dict[Tuple[int, int], Dict[str, List[DocumentsJobDescription]]] = defaultdict(
        lambda: {"actual": [], "old": []}
    )
    actual_by_job_id: Dict[int, List[DocumentsJobDescription]] = defaultdict(list)
    actual_by_job_name: Dict[str, List[DocumentsJobDescription]] = defaultdict(list)

    for jd in all_jds:
        actual_flag = _is_actual(jd)
        if jd.document_division_id and jd.document_job_id:
            bucket = jds_by_pair[(jd.document_division_id, jd.document_job_id)]
            bucket["actual" if actual_flag else "old"].append(jd)
        if actual_flag and jd.document_job_id:
            actual_by_job_id[jd.document_job_id].append(jd)
            jname = (jd.document_job.name or "").strip().lower() if jd.document_job else ""
            if jname:
                actual_by_job_name[jname].append(jd)

    if snapshot is None:
        return {
            "has_snapshot": False,
            "tree_rows": [],
            "orphan_jds": [],
            "stats": {
                "total": 0,
                "actual": 0,
                "outdated": 0,
                "other_div": 0,
                "missing": 0,
                "coverage_pct": 0.0,
                "duplicates_total": 0,
                "orphan_count": 0,
                "hidden_vacant_count": 0,
            },
        }

    # Агрегация штатных должностей из снимка тарификации
    lines = (
        TariffSnapshotLine.objects.filter(snapshot=snapshot)
        .select_related("division", "job")
        .order_by("sort_order", "id")
    )
    positions_map: Dict[Tuple[Optional[int], Any], Dict[str, Any]] = {}
    extra_div_names: Dict[int, str] = {}
    extra_div_codes: Dict[int, str] = {}

    for ln in lines:
        div_id = ln.division_id
        div_name = ln.division.name if ln.division else (ln.division_name or "Без подразделения")
        if div_id:
            extra_div_names[div_id] = div_name
            if ln.division and ln.division.code:
                extra_div_codes[div_id] = ln.division.code
        job_id = ln.job_id
        job_name = (ln.job.name if ln.job else (ln.job_name or "Должность не указана")).strip()
        job_key = job_id if job_id else f"name:{job_name.lower()}"
        pair_key = (div_id, job_key)

        entry = positions_map.get(pair_key)
        if entry is None:
            entry = {
                "division_id": div_id,
                "division_name": div_name,
                "job_id": job_id,
                "job_name": job_name,
                "occupied_lines": 0,
                "vacant_lines": 0,
                "staff_units": 0.0,
            }
            positions_map[pair_key] = entry

        if ln.is_vacant:
            entry["vacant_lines"] += 1
        else:
            entry["occupied_lines"] += 1
        entry["staff_units"] += float(ln.staff_units or 0)

    matched_jd_ids: Set[int] = set()
    visible_positions_by_div: Dict[Optional[int], List[Dict[str, Any]]] = defaultdict(list)
    hidden_vacant_count = 0
    duplicates_total = 0

    for pos in positions_map.values():
        pos["is_vacant_only"] = pos["occupied_lines"] == 0 and pos["vacant_lines"] > 0
        div_id = pos["division_id"]
        job_id = pos["job_id"]

        # Учитываем ДИ даже для скрытых вакансий, чтобы они не попали ошибочно в «Вне штата»
        if div_id and job_id and (div_id, job_id) in jds_by_pair:
            b = jds_by_pair[(div_id, job_id)]
            for jd in b["actual"]:
                matched_jd_ids.add(jd.pk)
            for jd in b["old"]:
                matched_jd_ids.add(jd.pk)

        if pos["is_vacant_only"]:
            hidden_vacant_count += 1
            if not show_vacant:
                continue

        pair_bucket = jds_by_pair.get((div_id, job_id), {"actual": [], "old": []}) if (div_id and job_id) else {"actual": [], "old": []}
        actual_list = pair_bucket["actual"]
        old_list = pair_bucket["old"]

        # Подсказка: есть ли актуальная ДИ по этой же должности в другом подразделении (или без подразделения)
        other_div_jds: List[DocumentsJobDescription] = []
        if not actual_list:
            candidates = list(actual_by_job_id.get(job_id, [])) if job_id else []
            if not candidates:
                candidates = list(actual_by_job_name.get(pos["job_name"].lower(), []))
            other_div_jds = [c for c in candidates if c.document_division_id != div_id]

        other_div_jd = other_div_jds[0] if other_div_jds else None

        if actual_list:
            status = "actual"
            primary_jd = actual_list[0]
            extra_actual_jds = actual_list[1:]
            duplicate_count = len(actual_list)
            if duplicate_count > 1:
                duplicates_total += 1
        elif old_list:
            status = "outdated"
            primary_jd = old_list[0]
            extra_actual_jds = []
            duplicate_count = 0
        elif other_div_jd is not None:
            status = "other_div"
            primary_jd = None
            extra_actual_jds = []
            duplicate_count = 0
        else:
            status = "missing"
            primary_jd = None
            extra_actual_jds = []
            duplicate_count = 0

        pos_enriched = {
            **pos,
            "status": status,
            "primary_jd": primary_jd,
            "effective_date": _effective_date(primary_jd) if primary_jd else None,
            "outdated_reason": _outdated_reason(primary_jd) if (primary_jd and status == "outdated") else "",
            "duplicate_count": duplicate_count,
            "extra_actual_jds": extra_actual_jds,
            "old_jds": old_list if status == "actual" else old_list[1:],
            "other_div_jd": other_div_jd,
            "other_div_count": len(other_div_jds),
        }
        visible_positions_by_div[div_id].append(pos_enriched)

    for div_positions in visible_positions_by_div.values():
        div_positions.sort(key=lambda p: (p["job_name"].lower(), p["is_vacant_only"]))

    # Рекурсивное разворачивание дерева подразделений с подсчётом покрытия по поддереву
    tree_rows: List[Dict[str, Any]] = []
    visited_div_ids: Set[int] = set()

    def _flatten_node(node: Dict[str, Any], level: int, parent_key: str, ancestors: List[str]) -> Dict[str, int]:
        div_id = node["id"]
        visited_div_ids.add(div_id)
        node_key = f"div_{div_id}"
        own_positions = visible_positions_by_div.get(div_id, [])

        counts = {"total": 0, "actual": 0, "outdated": 0, "other_div": 0, "missing": 0}
        for p in own_positions:
            counts["total"] += 1
            counts[p["status"]] += 1

        # Сначала собираем дочерние строки во временный список, чтобы знать итоговые счётчики узла
        child_rows: List[Dict[str, Any]] = []
        child_ancestors = ancestors + [node_key]

        for p in own_positions:
            child_rows.append({
                "kind": "position",
                "level": level + 1,
                "parent_key": node_key,
                "ancestor_keys": " ".join(child_ancestors),
                **p,
            })

        for ch in node.get("children", []):
            before_idx = len(tree_rows)
            sub_counts = _flatten_node(ch, level + 1, node_key, child_ancestors)
            # Забираем добавленные поддеревом строки в правильном порядке
            sub_slice = tree_rows[before_idx:]
            del tree_rows[before_idx:]
            child_rows.extend(sub_slice)
            for k in counts:
                counts[k] += sub_counts[k]

        if counts["total"] == 0:
            return counts

        coverage_pct = round((counts["actual"] / counts["total"]) * 100, 1) if counts["total"] else 0.0
        tree_rows.append({
            "kind": "division",
            "level": level,
            "node_key": node_key,
            "parent_key": parent_key,
            "ancestor_keys": " ".join(ancestors),
            "division_id": div_id,
            "code": node.get("code") or "",
            "group_code": node.get("group_code") or "",
            "name": node.get("name") or "",
            "counts": counts,
            "coverage_pct": coverage_pct,
        })
        tree_rows.extend(child_rows)
        return counts

    grand_counts = {"total": 0, "actual": 0, "outdated": 0, "other_div": 0, "missing": 0}
    for root_node in root_tree:
        c = _flatten_node(root_node, 0, "", [])
        for k in grand_counts:
            grand_counts[k] += c[k]

    # Подразделения вне ручной структуры (unassigned или расформированные, но присутствующие в снимке)
    leftover_div_ids = [
        did for did in visible_positions_by_div.keys()
        if did is None or did not in visited_div_ids
    ]
    if leftover_div_ids:
        unassigned_name_map = {u["id"]: u["name"] for u in unassigned_nodes}
        unassigned_code_map = {u["id"]: (u.get("code") or "") for u in unassigned_nodes}
        synth_key = "div_unassigned_root"
        synth_counts = {"total": 0, "actual": 0, "outdated": 0, "other_div": 0, "missing": 0}
        synth_children: List[Dict[str, Any]] = []

        for did in sorted(leftover_div_ids, key=lambda x: (x is None, (extra_div_names.get(x, "") or "").lower())):
            pos_list = visible_positions_by_div[did]
            if not pos_list:
                continue
            sub_key = f"div_extra_{did or 'none'}"
            sub_counts = {"total": 0, "actual": 0, "outdated": 0, "other_div": 0, "missing": 0}
            for p in pos_list:
                sub_counts["total"] += 1
                sub_counts[p["status"]] += 1
                synth_counts["total"] += 1
                synth_counts[p["status"]] += 1
            sub_cov = round((sub_counts["actual"] / sub_counts["total"]) * 100, 1) if sub_counts["total"] else 0.0
            synth_children.append({
                "kind": "division",
                "level": 1,
                "node_key": sub_key,
                "parent_key": synth_key,
                "ancestor_keys": synth_key,
                "division_id": did,
                "code": unassigned_code_map.get(did) or extra_div_codes.get(did) or "",
                "name": unassigned_name_map.get(did) or extra_div_names.get(did) or "Без подразделения",
                "counts": sub_counts,
                "coverage_pct": sub_cov,
            })
            for p in pos_list:
                synth_children.append({
                    "kind": "position",
                    "level": 2,
                    "parent_key": sub_key,
                    "ancestor_keys": f"{synth_key} {sub_key}",
                    **p,
                })

        if synth_counts["total"] > 0:
            synth_cov = round((synth_counts["actual"] / synth_counts["total"]) * 100, 1)
            tree_rows.append({
                "kind": "division",
                "level": 0,
                "node_key": synth_key,
                "parent_key": "",
                "ancestor_keys": "",
                "division_id": None,
                "code": "—",
                "name": "Подразделения вне структуры",
                "counts": synth_counts,
                "coverage_pct": synth_cov,
            })
            tree_rows.extend(synth_children)
            for k in grand_counts:
                grand_counts[k] += synth_counts[k]

    # Внештатные / непривязанные / архивные ДИ
    orphan_jds: List[Dict[str, Any]] = []
    for jd in all_jds:
        if jd.pk in matched_jd_ids:
            continue
        actual_flag = _is_actual(jd)
        if not jd.document_division_id or not jd.document_job_id:
            reason = "Не указано подразделение или должность"
        elif jd.document_division_id not in active_div_ids:
            reason = "Подразделение расформировано"
        else:
            reason = "Должность отсутствует в выбранном снимке"
        orphan_jds.append({
            "jd": jd,
            "is_actual": actual_flag,
            "outdated_reason": _outdated_reason(jd),
            "reason": reason,
            "effective_date": _effective_date(jd),
        })

    coverage_pct = round((grand_counts["actual"] / grand_counts["total"]) * 100, 1) if grand_counts["total"] else 0.0

    return {
        "has_snapshot": True,
        "tree_rows": tree_rows,
        "orphan_jds": orphan_jds,
        "stats": {
            "total": grand_counts["total"],
            "actual": grand_counts["actual"],
            "outdated": grand_counts["outdated"],
            "other_div": grand_counts["other_div"],
            "missing": grand_counts["missing"],
            "coverage_pct": coverage_pct,
            "duplicates_total": duplicates_total,
            "orphan_count": len(orphan_jds),
            "hidden_vacant_count": hidden_vacant_count,
        },
    }


@login_required
@report_access_required("jobdescription_structure")
def jobdescription_structure_report(request: HttpRequest) -> HttpResponse:
    """Отчёт по должностным инструкциям в иерархии новой структуры подразделений."""
    snapshots, selected_snapshot = _resolve_snapshot(request)
    show_vacant = request.GET.get("show_vacant") == "1"

    payload = _build_jd_structure_report(selected_snapshot, show_vacant=show_vacant)
    context = {
        "title": "Отчёт по должностным инструкциям (по структуре)",
        "snapshots": snapshots,
        "selected_snapshot": selected_snapshot,
        "show_vacant": show_vacant,
        **payload,
    }
    return render(request, "hrdepartment_app/jobdescription_structure_report.html", context)


@login_required
@report_access_required("jobdescription_structure", action="export")
def jobdescription_structure_report_export(request: HttpRequest) -> HttpResponse:
    """Экспорт отчёта по должностным инструкциям (по структуре) в Excel (.xlsx)."""
    _, selected_snapshot = _resolve_snapshot(request)
    show_vacant = request.GET.get("show_vacant") == "1"
    payload = _build_jd_structure_report(selected_snapshot, show_vacant=show_vacant)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Структура ДИ"

    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    title_font = Font(name="Calibri", size=13, bold=True, color="0F172A")
    head_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="1E3A5F")
    div_fills = [
        PatternFill("solid", fgColor="DCE6F2"),
        PatternFill("solid", fgColor="E9EFF7"),
        PatternFill("solid", fgColor="F2F5FA"),
        PatternFill("solid", fgColor="F8FAFC"),
    ]
    status_fills = {
        "actual": PatternFill("solid", fgColor="E6F4EA"),
        "outdated": PatternFill("solid", fgColor="FEF7E0"),
        "other_div": PatternFill("solid", fgColor="FCE8D5"),
        "missing": PatternFill("solid", fgColor="FCE8E6"),
    }
    status_labels = {
        "actual": "Актуальна",
        "outdated": "Устарела",
        "other_div": "В другом подр.",
        "missing": "Нет ДИ",
    }

    snap_label = (
        f"{selected_snapshot.title} ({selected_snapshot.report_date:%d.%m.%Y})"
        if selected_snapshot else "Снимок не найден"
    )
    stats = payload["stats"]
    ws.merge_cells("A1:H1")
    ws["A1"] = f"Отчёт по должностным инструкциям по структуре подразделений — {snap_label}"
    ws["A1"].font = title_font
    ws.merge_cells("A2:H2")
    ws["A2"] = (
        f"Всего должностей: {stats['total']} | Актуальные ДИ: {stats['actual']} ({stats['coverage_pct']}%) | "
        f"Устаревшие: {stats['outdated']} | В др. подр.: {stats['other_div']} | Нет ДИ: {stats['missing']} | "
        f"Вакансии: {'включены' if show_vacant else 'скрыты'}"
    )
    ws["A2"].font = Font(name="Calibri", size=10, italic=True, color="475569")

    headers = [
        "Код",
        "Подразделение / Должность",
        "Статус",
        "Наименование документа",
        "Номер документа",
        "Действителен с",
        "Приказ об утверждении",
        "Примечание",
    ]
    header_row = 4
    for col_idx, h_text in enumerate(headers, 1):
        cell = ws.cell(row=header_row, column=col_idx, value=h_text)
        cell.font = head_font
        cell.fill = head_fill
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[header_row].height = 24

    row_num = header_row + 1
    for item in payload["tree_rows"]:
        if item["kind"] == "division":
            lvl = min(item["level"], 3)
            fill = div_fills[lvl]
            cnt = item["counts"]
            vals = [
                item["code"],
                item["name"],
                f"{cnt['actual']} / {cnt['total']} ({item['coverage_pct']}%)",
                "",
                "",
                "",
                "",
                f"Нет ДИ: {cnt['missing']}, устар.: {cnt['outdated']}, в др. подр.: {cnt['other_div']}",
            ]
            for c_idx, val in enumerate(vals, 1):
                cell = ws.cell(row=row_num, column=c_idx, value=val)
                cell.fill = fill
                cell.border = border
                cell.font = Font(name="Calibri", size=10, bold=True, color="0F172A")
                cell.alignment = Alignment(
                    indent=min(item["level"], 6) if c_idx == 2 else 0,
                    horizontal="center" if c_idx in (1, 3) else "left",
                    vertical="center",
                    wrap_text=True,
                )
        else:
            st = item["status"]
            jd = item["primary_jd"]
            eff = item["effective_date"]
            notes = []
            if item["is_vacant_only"]:
                notes.append("Вакансия")
            if item["duplicate_count"] > 1:
                notes.append(f"Дубль акт. ДИ: {item['duplicate_count']}")
            if item["outdated_reason"]:
                notes.append(item["outdated_reason"])
            if item["old_jds"]:
                notes.append(f"Архив. версий: {len(item['old_jds'])}")
            if item["other_div_jd"]:
                od = item["other_div_jd"]
                od_div = od.document_division.name if od.document_division else "без подразделения"
                notes.append(f"Есть ДИ №{od.document_number} в «{od_div}»")

            vals = [
                "",
                item["job_name"],
                status_labels.get(st, st),
                jd.document_name if jd else "",
                jd.document_number if jd else "",
                eff.strftime("%d.%m.%Y") if eff else "",
                str(jd.document_order) if (jd and jd.document_order) else "",
                "; ".join(notes),
            ]
            row_fill = status_fills.get(st)
            for c_idx, val in enumerate(vals, 1):
                cell = ws.cell(row=row_num, column=c_idx, value=val)
                if row_fill and c_idx in (2, 3):
                    cell.fill = row_fill
                cell.border = border
                cell.font = Font(name="Calibri", size=10, color="0F172A")
                cell.alignment = Alignment(
                    indent=min(item["level"], 6) if c_idx == 2 else 0,
                    horizontal="center" if c_idx in (3, 5, 6) else "left",
                    vertical="center",
                    wrap_text=True,
                )
        row_num += 1

    col_widths = [14, 42, 18, 40, 18, 16, 30, 38]
    for idx, w in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(idx)].width = w
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:H{max(4, row_num - 1)}"

    # Лист 2: Непривязанные и старые ДИ
    ws2 = wb.create_sheet("Вне штата и архив")
    headers2 = [
        "Статус ДИ",
        "Причина",
        "Наименование документа",
        "Номер документа",
        "Действителен с",
        "Подразделение в ДИ",
        "Должность в ДИ",
        "Приказ об утверждении",
    ]
    for col_idx, h_text in enumerate(headers2, 1):
        cell = ws2.cell(row=1, column=col_idx, value=h_text)
        cell.font = head_font
        cell.fill = head_fill
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws2.row_dimensions[1].height = 24

    for r_idx, item in enumerate(payload["orphan_jds"], 2):
        jd = item["jd"]
        eff = item["effective_date"]
        vals2 = [
            "Актуален" if item["is_actual"] else item["outdated_reason"],
            item["reason"],
            jd.document_name or "",
            jd.document_number or "",
            eff.strftime("%d.%m.%Y") if eff else "",
            str(jd.document_division) if jd.document_division else "—",
            str(jd.document_job) if jd.document_job else "—",
            str(jd.document_order) if jd.document_order else "—",
        ]
        for c_idx, val in enumerate(vals2, 1):
            cell = ws2.cell(row=r_idx, column=c_idx, value=val)
            cell.border = border
            cell.font = Font(name="Calibri", size=10)
            cell.alignment = Alignment(
                horizontal="center" if c_idx in (1, 4, 5) else "left",
                vertical="center",
                wrap_text=True,
            )

    col_widths2 = [22, 34, 40, 18, 16, 32, 32, 28]
    for idx, w in enumerate(col_widths2, 1):
        ws2.column_dimensions[get_column_letter(idx)].width = w
    ws2.freeze_panes = "A2"

    date_suffix = selected_snapshot.report_date.strftime("%Y-%m-%d") if selected_snapshot else datetime.date.today().strftime("%Y-%m-%d")
    filename = f"Отчет_ДИ_по_структуре_{date_suffix}.xlsx"
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="{escape_uri_path(filename)}"'
    wb.save(response)
    return response
