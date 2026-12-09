"""Сервис экспорта итогов корпоративного опроса в Excel (.xlsx)."""

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from django.utils import timezone

from surveys_app.models import Survey
from surveys_app.services.analytics_service import build_survey_results


def _auto_fit_columns(ws, min_width: int = 12, max_width: int = 58) -> None:
    for col_idx in range(1, ws.max_column + 1):
        col_letter = get_column_letter(col_idx)
        max_len = min_width
        for row_idx in range(1, ws.max_row + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is not None:
                length = max(len(line) for line in str(val).splitlines()) if str(val) else 0
                if length + 3 > max_len:
                    max_len = length + 3
        ws.column_dimensions[col_letter].width = min(max_len, max_width)


def generate_survey_report_excel(
    survey: Survey, include_participants: bool = True
) -> openpyxl.Workbook:
    """Формирует оформленную книгу Excel с итогами опроса, текстовыми ответами и явкой."""
    data = build_survey_results(survey, include_participants_detail=include_participants)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Сводка и итоги"

    navy_fill = PatternFill(start_color="0D2A54", end_color="0D2A54", fill_type="solid")
    sub_fill = PatternFill(start_color="E8F0FE", end_color="E8F0FE", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    thin_side = Side(style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    title_font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    section_font = Font(name="Calibri", size=11, bold=True, color="0D2A54")
    bold_font = Font(name="Calibri", size=10, bold=True, color="1E293B")
    regular_font = Font(name="Calibri", size=10, color="1E293B")

    # Заголовок отчёта
    ws.merge_cells("A1:D1")
    ws["A1"] = f"ИТОГИ ОПРОСА: {survey.title}"
    ws["A1"].font = title_font
    ws["A1"].fill = navy_fill
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 30

    # Паспорт опроса
    meta_rows = [
        ("Дата опроса", survey.created_date.strftime("%d.%m.%Y")),
        ("Инициатор", str(survey.initiator)),
        (
            "Период проведения",
            f"{timezone.localtime(survey.starts_at).strftime('%d.%m.%Y %H:%M')} — "
            f"{timezone.localtime(survey.ends_at).strftime('%d.%m.%Y %H:%M')}",
        ),
        ("Статус", data["status_label"]),
        ("Режим", "Анонимный" if survey.is_anonymous else "Открытый"),
        (
            "Явка участников",
            f"{data['participated_count']} из {data['total_audience']} ({data['turnout_percent']}%)",
        ),
    ]
    row = 3
    for label, value in meta_rows:
        ws.cell(row=row, column=1, value=label).font = bold_font
        ws.cell(row=row, column=1).fill = zebra_fill
        ws.cell(row=row, column=1).border = border
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=4)
        cell_val = ws.cell(row=row, column=2, value=value)
        cell_val.font = regular_font
        for col_i in range(2, 5):
            ws.cell(row=row, column=col_i).border = border
        row += 1

    row += 1

    # Результаты по каждому вопросу
    for q in data["questions"]:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
        q_cell = ws.cell(
            row=row,
            column=1,
            value=f"Вопрос {q['order']}. {q['text']} ({q['question_type_label']} · Ответили: {q['answered_count']})",
        )
        q_cell.font = section_font
        q_cell.fill = sub_fill
        q_cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[row].height = 24
        for col_i in range(1, 5):
            ws.cell(row=row, column=col_i).border = border
        row += 1

        if q["question_type"] == "text":
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
            ws.cell(
                row=row,
                column=1,
                value=f"Свободных ответов получено: {len(q['text_answers'])} (подробности на листе «Текстовые ответы»)",
            ).font = regular_font
            row += 2
            continue

        headers = ["№", "Вариант ответа", "Голосов", "Доля (%)"]
        for col_idx, h in enumerate(headers, start=1):
            c = ws.cell(row=row, column=col_idx, value=h)
            c.font = header_font
            c.fill = navy_fill
            c.alignment = Alignment(
                horizontal="center" if col_idx != 2 else "left", vertical="center"
            )
            c.border = border
        row += 1

        for idx, ch in enumerate(q["choices"], start=1):
            ws.cell(row=row, column=1, value=idx).alignment = Alignment(horizontal="center")
            ws.cell(row=row, column=2, value=ch["text"]).alignment = Alignment(wrap_text=True)
            ws.cell(row=row, column=3, value=ch["count"]).alignment = Alignment(horizontal="center")
            ws.cell(row=row, column=4, value=f"{ch['percent']}%").alignment = Alignment(horizontal="center")
            for col_i in range(1, 5):
                cell = ws.cell(row=row, column=col_i)
                cell.font = regular_font
                cell.border = border
                if idx % 2 == 0:
                    cell.fill = zebra_fill
            row += 1

        if q["allow_other"]:
            ws.cell(row=row, column=1, value="—").alignment = Alignment(horizontal="center")
            ws.cell(row=row, column=2, value="Свой вариант")
            ws.cell(row=row, column=3, value=q["other_count"]).alignment = Alignment(horizontal="center")
            ws.cell(row=row, column=4, value=f"{q['other_percent']}%").alignment = Alignment(horizontal="center")
            for col_i in range(1, 5):
                cell = ws.cell(row=row, column=col_i)
                cell.font = regular_font
                cell.border = border
            row += 1

        row += 1

    _auto_fit_columns(ws)

    # Лист 2: Текстовые ответы и «Свой вариант»
    has_text_items = any(q["text_answers"] or q["other_answers"] for q in data["questions"])
    if has_text_items:
        ws_txt = wb.create_sheet(title="Текстовые ответы")
        txt_headers = ["Вопрос", "Тип", "Сотрудник", "Дата", "Текст ответа"]
        for col_idx, h in enumerate(txt_headers, start=1):
            c = ws_txt.cell(row=1, column=col_idx, value=h)
            c.font = header_font
            c.fill = navy_fill
            c.border = border
        t_row = 2
        for q in data["questions"]:
            for item in q["text_answers"]:
                vals = [f"В{q['order']}. {q['text']}", "Свободный ответ", item["user_name"], item["submitted_at"], item["text"]]
                for col_idx, v in enumerate(vals, start=1):
                    c = ws_txt.cell(row=t_row, column=col_idx, value=v)
                    c.font = regular_font
                    c.border = border
                    c.alignment = Alignment(wrap_text=True, vertical="top")
                t_row += 1
            for item in q["other_answers"]:
                vals = [f"В{q['order']}. {q['text']}", "Свой вариант", item["user_name"], item["submitted_at"], item["text"]]
                for col_idx, v in enumerate(vals, start=1):
                    c = ws_txt.cell(row=t_row, column=col_idx, value=v)
                    c.font = regular_font
                    c.border = border
                    c.alignment = Alignment(wrap_text=True, vertical="top")
                t_row += 1
        _auto_fit_columns(ws_txt)

    # Лист 3: Явка участников (для ответственных)
    if include_participants:
        ws_part = wb.create_sheet(title="Явка участников")
        p_headers = ["ФИО сотрудника", "Подразделение", "Статус", "Дата прохождения"]
        for col_idx, h in enumerate(p_headers, start=1):
            c = ws_part.cell(row=1, column=col_idx, value=h)
            c.font = header_font
            c.fill = navy_fill
            c.border = border
        p_row = 2
        for u in data.get("participated_users", []):
            for col_idx, v in enumerate([u["name"], u["division"], "Прошёл", u["submitted_at"]], start=1):
                c = ws_part.cell(row=p_row, column=col_idx, value=v)
                c.font = regular_font
                c.border = border
            p_row += 1
        for u in data.get("pending_users", []):
            for col_idx, v in enumerate([u["name"], u["division"], "Не прошёл", "—"], start=1):
                c = ws_part.cell(row=p_row, column=col_idx, value=v)
                c.font = regular_font
                c.border = border
                c.fill = zebra_fill
            p_row += 1
        _auto_fit_columns(ws_part)

    # Лист 4: Детализация ответов (только для открытых опросов и ответственных)
    if include_participants and not survey.is_anonymous and data.get("detailed_rows"):
        ws_det = wb.create_sheet(title="Детализация ответов")
        d_headers = ["ФИО сотрудника", "Подразделение", "Дата"] + [
            f"В{q['order']}. {q['text']}" for q in data["questions"]
        ]
        for col_idx, h in enumerate(d_headers, start=1):
            c = ws_det.cell(row=1, column=col_idx, value=h)
            c.font = header_font
            c.fill = navy_fill
            c.border = border
            c.alignment = Alignment(wrap_text=True, vertical="center")
        d_row = 2
        for r in data["detailed_rows"]:
            row_vals = [r["user_name"], r["division"], r["submitted_at"]] + r["answers"]
            for col_idx, v in enumerate(row_vals, start=1):
                c = ws_det.cell(row=d_row, column=col_idx, value=v)
                c.font = regular_font
                c.border = border
                c.alignment = Alignment(wrap_text=True, vertical="top")
            d_row += 1
        _auto_fit_columns(ws_det, max_width=45)

    return wb
