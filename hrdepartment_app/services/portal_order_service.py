# -*- coding: utf-8 -*-
"""Генерация .docx файла приказа, создаваемого на портале из текста CKEditor5."""

import html as html_lib
import io
import logging
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

from django.core.files.base import ContentFile
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt
from docxtpl import DocxTemplate

from administration_app.models import TemplateDocument
from hrdepartment_app.models import DocumentsOrder

logger = logging.getLogger(__name__)


class _WordHtmlRenderer(HTMLParser):
    """Переносит HTML-разметку из CKEditor5 в документ python-docx / docxtpl subdoc."""

    def __init__(self, target_doc: Any) -> None:
        super().__init__(convert_charrefs=True)
        self.doc = target_doc
        self.current_p = None
        self.bold = 0
        self.italic = 0
        self.underline = 0
        self.list_stack: List[str] = []
        self.ol_counters: List[int] = []
        self.in_table = False
        self.table_rows: List[List[str]] = []
        self.current_row: List[str] = []
        self.in_cell = False
        self.cell_buf: List[str] = []
        self.heading_level: Optional[int] = None

    def _ensure_paragraph(self, align: Optional[WD_ALIGN_PARAGRAPH] = None) -> Any:
        if self.current_p is None:
            self.current_p = self.doc.add_paragraph()
            if align is not None:
                self.current_p.alignment = align
        return self.current_p

    @staticmethod
    def _parse_align(attrs: List[tuple]) -> Optional[WD_ALIGN_PARAGRAPH]:
        style = dict(attrs).get("style", "") or ""
        m = re.search(r"text-align\s*:\s*(left|center|right|justify)", style, re.I)
        if not m:
            return None
        val = m.group(1).lower()
        return {
            "left": WD_ALIGN_PARAGRAPH.LEFT,
            "center": WD_ALIGN_PARAGRAPH.CENTER,
            "right": WD_ALIGN_PARAGRAPH.RIGHT,
            "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
        }.get(val)

    def handle_starttag(self, tag: str, attrs: List[tuple]) -> None:
        t = tag.lower()
        if t == "table":
            self.current_p = None
            self.in_table = True
            self.table_rows = []
        elif t == "tr" and self.in_table:
            self.current_row = []
        elif t in ("td", "th") and self.in_table:
            self.in_cell = True
            self.cell_buf = []
        elif t in ("p", "div") and not self.in_table:
            self.current_p = self.doc.add_paragraph()
            align = self._parse_align(attrs)
            if align is not None:
                self.current_p.alignment = align
        elif t in ("h1", "h2", "h3", "h4") and not self.in_table:
            self.heading_level = int(t[1])
            self.current_p = self.doc.add_paragraph()
            align = self._parse_align(attrs)
            if align is not None:
                self.current_p.alignment = align
        elif t in ("ul", "ol") and not self.in_table:
            self.current_p = None
            self.list_stack.append(t)
            self.ol_counters.append(0)
        elif t == "li" and not self.in_table:
            self.current_p = self.doc.add_paragraph()
            self.current_p.paragraph_format.left_indent = Cm(0.75 * max(1, len(self.list_stack)))
            prefix = "• "
            if self.list_stack and self.list_stack[-1] == "ol":
                self.ol_counters[-1] += 1
                prefix = f"{self.ol_counters[-1]}. "
            r = self.current_p.add_run(prefix)
            r.font.name = "Times New Roman"
            r.font.size = Pt(13)
        elif t == "br":
            if self.in_cell:
                self.cell_buf.append("\n")
            else:
                self._ensure_paragraph().add_run("\n")
        elif t in ("strong", "b"):
            self.bold += 1
        elif t in ("em", "i"):
            self.italic += 1
        elif t == "u":
            self.underline += 1

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self.in_table:
            self.current_row.append("".join(self.cell_buf).strip())
            self.in_cell = False
            self.cell_buf = []
        elif t == "tr" and self.in_table:
            if self.current_row:
                self.table_rows.append(self.current_row)
            self.current_row = []
        elif t == "table" and self.in_table:
            self._flush_table()
            self.in_table = False
            self.table_rows = []
        elif t in ("p", "div", "li"):
            self.current_p = None
        elif t in ("h1", "h2", "h3", "h4"):
            self.heading_level = None
            self.current_p = None
        elif t in ("ul", "ol"):
            if self.list_stack:
                self.list_stack.pop()
            if self.ol_counters:
                self.ol_counters.pop()
            self.current_p = None
        elif t in ("strong", "b"):
            self.bold = max(0, self.bold - 1)
        elif t in ("em", "i"):
            self.italic = max(0, self.italic - 1)
        elif t == "u":
            self.underline = max(0, self.underline - 1)

    def handle_data(self, data: str) -> None:
        if not data:
            return
        text = html_lib.unescape(data).replace("\xa0", " ")
        if self.in_cell:
            self.cell_buf.append(text)
            return
        if not text.strip() and self.current_p is None:
            return
        p = self._ensure_paragraph()
        r = p.add_run(text)
        r.font.name = "Times New Roman"
        r.font.size = Pt(14 if self.heading_level else 13)
        r.bold = bool(self.bold or self.heading_level)
        r.italic = bool(self.italic)
        r.underline = bool(self.underline)

    def _flush_table(self) -> None:
        if not self.table_rows:
            return
        cols = max(len(r) for r in self.table_rows)
        if cols == 0:
            return
        tbl = self.doc.add_table(rows=len(self.table_rows), cols=cols)
        tbl.style = "Table Grid"
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        for r_idx, row_vals in enumerate(self.table_rows):
            for c_idx in range(cols):
                val = row_vals[c_idx] if c_idx < len(row_vals) else ""
                p = tbl.rows[r_idx].cells[c_idx].paragraphs[0]
                run = p.add_run(val)
                run.font.name = "Times New Roman"
                run.font.size = Pt(11)


def _render_html_to_doc(target_doc: Any, raw_html: str) -> None:
    renderer = _WordHtmlRenderer(target_doc)
    renderer.feed(raw_html or "")
    renderer.close()


def _save_docx_and_optional_scan(order_obj: DocumentsOrder, doc_bytes: bytes) -> None:
    """Сохраняет .docx в order_obj.doc_file и при возможности генерирует PDF-скан."""
    import os
    filename = f"portal_order_{order_obj.pk or 'new'}.docx"
    order_obj.doc_file.save(filename, ContentFile(doc_bytes), save=False)
    update_dict: Dict[str, Any] = {"doc_file": order_obj.doc_file.name}

    try:
        from msoffice2pdf import convert

        docx_path = order_obj.doc_file.path
        out_dir = os.path.dirname(docx_path)
        pdf_path = convert(source=docx_path, output_dir=out_dir, soft=0)
        if pdf_path and os.path.isfile(pdf_path):
            rel_pdf = os.path.relpath(pdf_path, os.path.dirname(os.path.dirname(os.path.dirname(out_dir))))
            # Более надёжно: читаем и сохраняем через FieldFile
            with open(pdf_path, "rb") as f:
                pdf_bytes = f.read()
            pdf_name = f"portal_order_{order_obj.pk or 'new'}.pdf"
            order_obj.scan_file.save(pdf_name, ContentFile(pdf_bytes), save=False)
            update_dict["scan_file"] = order_obj.scan_file.name
    except Exception as exc:
        logger.debug("[PortalOrder] PDF-скан не сформирован: %s", exc)

    DocumentsOrder.objects.filter(pk=order_obj.pk).update(**update_dict)


def generate_portal_order_docx(order_obj: DocumentsOrder) -> Optional[str]:
    """Генерирует .docx приказа из CKEditor5-текста и прикрепляет к order_obj.doc_file.

    Сначала пытается использовать активный шаблон TemplateDocument с кодом 'portal_order'.
    При его отсутствии или ошибке рендеринга формирует документ по встроенному эталону.

    Returns:
        Optional[str]: Текст предупреждения при ошибке пользовательского шаблона, иначе None.
    """
    template_error: Optional[str] = None
    doc_date = order_obj.document_date
    date_str = doc_date.strftime("%d.%m.%Y") if doc_date else ""
    order_num = order_obj.document_number or "б/н"
    order_name = str(order_obj.document_name or "")
    executor_name = order_obj.executor.get_title() if order_obj.executor else ""
    order_type = order_obj.get_document_order_type_display() if order_obj.document_order_type else ""
    raw_html = order_obj.description or ""

    tpl = TemplateDocument.get_active_template("portal_order")
    if tpl and tpl.template_file:
        try:
            doc = DocxTemplate(tpl.template_file.path)
            subdoc = doc.new_subdoc()
            _render_html_to_doc(subdoc, raw_html)
            ctx: Dict[str, Any] = {
                "номер_приказа": order_num,
                "дата_приказа": date_str,
                "дата_приказа_г": f"{date_str} г." if date_str else "",
                "наименование": order_name,
                "тип_приказа": order_type,
                "исполнитель": executor_name,
                "текст_приказа": subdoc,
            }
            doc.render(ctx)
            buf = io.BytesIO()
            doc.save(buf)
            _save_docx_and_optional_scan(order_obj, buf.getvalue())
            return None
        except Exception as exc:
            logger.warning("[PortalOrder] Шаблон portal_order не применён: %s", exc)
            template_error = str(exc)

    # Встроенный генератор приказа по эталону
    doc = Document()
    for section in doc.sections:
        section.top_margin = Cm(2)
        section.bottom_margin = Cm(2)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(1.5)

    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(13)

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_title = p_title.add_run("ПРИКАЗ")
    r_title.bold = True
    r_title.font.size = Pt(14)

    p_meta = doc.add_paragraph()
    p_meta.add_run(f"{date_str} г.\t\t\t\t\t\t№ {order_num}")

    if order_name:
        p_subj = doc.add_paragraph()
        p_subj.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r_subj = p_subj.add_run(order_name)
        r_subj.bold = True

    _render_html_to_doc(doc, raw_html)

    buf = io.BytesIO()
    doc.save(buf)
    _save_docx_and_optional_scan(order_obj, buf.getvalue())
    return template_error
