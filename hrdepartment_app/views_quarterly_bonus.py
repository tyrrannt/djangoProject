# -*- coding: utf-8 -*-
"""Представления для формирования приказа о ежеквартальной премии за выслугу лет."""

import datetime
import json
from typing import Any, Dict

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import DetailView

from customers_app.models import DataBaseUser, DocumentSigner
from hrdepartment_app.models import QuarterlyBonusOrder
from hrdepartment_app.services.quarterly_bonus_service import (
    build_quarterly_bonus_preview,
    create_quarterly_bonus_order,
    get_quarter_info,
    update_quarterly_bonus_order,
)


class QuarterlyBonusCreateView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Мастер расчёта и создания приказа о ежеквартальной премии за выслугу лет."""

    template_name = "hrdepartment_app/quarterly_bonus_form.html"
    permission_required = "hrdepartment_app.add_quarterlybonusorder"

    def _base_context(self, year: int, quarter: int) -> Dict[str, Any]:
        today = datetime.date.today()
        _, quarter_end, default_pay = get_quarter_info(year, quarter)
        signers = DocumentSigner.objects.filter(is_active=True).order_by("-is_default", "sort_order", "short_name")
        default_signer = signers.filter(is_default=True).first() or signers.first()
        return {
            "title": "Приказ о ежеквартальной премии за выслугу лет",
            "years": list(range(today.year - 2, today.year + 2)),
            "selected_year": year,
            "selected_quarter": quarter,
            "quarter_end_date": quarter_end,
            "default_payment_period": default_pay,
            "default_order_date": today.strftime("%Y-%m-%d"),
            "signers": signers,
            "default_signer_id": default_signer.pk if default_signer else "",
            "default_chief_accountant": "Щеголевой А.В.",
            "default_control_person": "Заместителя генерального директора Бархотову Н.В.",
        }

    def get(self, request):
        today = datetime.date.today()
        default_q = max(1, (today.month - 1) // 3) if today.month > 3 else 4
        default_y = today.year if today.month > 3 else today.year - 1

        year = int(request.GET.get("year") or default_y)
        quarter = int(request.GET.get("quarter") or default_q)
        ctx = self._base_context(year, quarter)

        if request.GET.get("preview") == "1":
            preview = build_quarterly_bonus_preview(year, quarter)
            ctx["preview"] = preview
            if preview["warning_1c"]:
                messages.warning(request, preview["warning_1c"])

        return render(request, self.template_name, ctx)

    def post(self, request):
        action = request.POST.get("action", "preview")
        year = int(request.POST.get("year") or datetime.date.today().year)
        quarter = int(request.POST.get("quarter") or 3)
        ctx = self._base_context(year, quarter)

        if action == "preview":
            preview = build_quarterly_bonus_preview(year, quarter)
            ctx["preview"] = preview
            ctx["form_values"] = {
                "document_number": request.POST.get("document_number", ""),
                "document_date": request.POST.get("document_date", ctx["default_order_date"]),
                "payment_period_text": request.POST.get("payment_period_text") or preview["payment_period_text"],
                "signer_id": request.POST.get("signer", ctx["default_signer_id"]),
                "chief_accountant": request.POST.get("chief_accountant", ctx["default_chief_accountant"]),
                "control_person": request.POST.get("control_person", ctx["default_control_person"]),
            }
            if preview["warning_1c"]:
                messages.warning(request, preview["warning_1c"])
            return render(request, self.template_name, ctx)

        # action == "create"
        document_number = (request.POST.get("document_number") or "").strip()
        raw_doc_date = (request.POST.get("document_date") or "").strip()
        try:
            document_date = datetime.datetime.strptime(raw_doc_date, "%Y-%m-%d").date()
        except ValueError:
            document_date = datetime.date.today()

        payment_period_text = (request.POST.get("payment_period_text") or "").strip()
        signer_id = request.POST.get("signer")
        signer = DocumentSigner.objects.filter(pk=signer_id).first() if signer_id else None
        chief_accountant = request.POST.get("chief_accountant") or ctx["default_chief_accountant"]
        control_person = request.POST.get("control_person") or ctx["default_control_person"]

        raw_items_json = request.POST.get("items_json") or "[]"
        try:
            items_payload = json.loads(raw_items_json)
        except json.JSONDecodeError:
            messages.error(request, "Ошибка передачи данных таблицы расчёта.")
            return redirect(reverse("hrdepartment_app:quarterly_bonus_create"))

        bonus_order = create_quarterly_bonus_order(
            executor=request.user,
            year=year,
            quarter=quarter,
            document_number=document_number,
            document_date=document_date,
            payment_period_text=payment_period_text,
            signer=signer,
            chief_accountant=chief_accountant,
            control_person=control_person,
            items_payload=items_payload,
        )
        messages.success(request, f"Приказ № {document_number or bonus_order.order.pk} и файл расчёта успешно сформированы.")
        if getattr(bonus_order, "_template_render_error", None):
            messages.warning(
                request,
                f"Не удалось применить пользовательский шаблон quarterly_bonus_order ({bonus_order._template_render_error}) — "
                "использован встроенный шаблон. Исправьте теги в .docx и обновите приказ.",
            )
        return redirect("hrdepartment_app:quarterly_bonus_detail", pk=bonus_order.pk)


class QuarterlyBonusUpdateView(QuarterlyBonusCreateView):
    """Редактирование ранее созданного приказа о квартальной премии и его расчёта."""

    permission_required = "hrdepartment_app.change_quarterlybonusorder"

    def _build_preview_from_saved(self, bonus_order: QuarterlyBonusOrder) -> Dict[str, Any]:
        roman, _, _ = get_quarter_info(bonus_order.year, bonus_order.quarter)
        items = bonus_order.items.select_related("employee__user_work_profile").order_by("employee_full_name")
        rows = []
        for it in items:
            wp = it.employee.user_work_profile if it.employee and hasattr(it.employee, "user_work_profile") else None
            rows.append({
                "employee_id": it.employee_id or "",
                "full_name": it.employee_full_name,
                "position": it.employee_position,
                "staff_category_name": it.staff_category_name or "Прочий персонал",
                "hire_date": it.hire_date.strftime("%Y-%m-%d") if it.hire_date else "",
                "has_custom_date": bool(wp and wp.seniority_start_date),
                "seniority_years": f"{it.seniority_years:.2f}",
                "salary": f"{it.salary:.2f}",
                "bonus_percent": it.bonus_percent,
                "bonus_amount": f"{it.bonus_amount:.2f}",
                "is_included": it.is_included,
                "is_dismissed": bool(it.employee and not it.employee.is_active),
                "comment": it.comment or "",
            })
        return {
            "roman_quarter": roman,
            "quarter_end_date": bonus_order.quarter_end_date,
            "payment_period_text": bonus_order.payment_period_text,
            "rows": rows,
            "total_amount": bonus_order.total_amount,
            "warning_1c": None,
        }

    def get(self, request, pk):
        bonus_order = get_object_or_404(
            QuarterlyBonusOrder.objects.select_related("order", "signer"),
            pk=pk,
        )
        ctx = self._base_context(bonus_order.year, bonus_order.quarter)
        ctx["is_edit"] = True
        ctx["bonus_order"] = bonus_order
        ctx["title"] = f"Редактирование приказа № {bonus_order.order.document_number or 'б/н'}"
        ctx["form_values"] = {
            "document_number": bonus_order.order.document_number or "",
            "document_date": bonus_order.order.document_date.strftime("%Y-%m-%d"),
            "payment_period_text": bonus_order.payment_period_text,
            "signer_id": bonus_order.signer_id or ctx["default_signer_id"],
            "chief_accountant": bonus_order.chief_accountant,
            "control_person": bonus_order.control_person,
        }
        ctx["preview"] = self._build_preview_from_saved(bonus_order)
        return render(request, self.template_name, ctx)

    def post(self, request, pk):
        bonus_order = get_object_or_404(
            QuarterlyBonusOrder.objects.select_related("order", "signer"),
            pk=pk,
        )
        action = request.POST.get("action", "preview")
        year = int(request.POST.get("year") or bonus_order.year)
        quarter = int(request.POST.get("quarter") or bonus_order.quarter)
        ctx = self._base_context(year, quarter)
        ctx["is_edit"] = True
        ctx["bonus_order"] = bonus_order
        ctx["title"] = f"Редактирование приказа № {bonus_order.order.document_number or 'б/н'}"

        if action == "preview":
            preview = build_quarterly_bonus_preview(year, quarter)
            ctx["preview"] = preview
            ctx["form_values"] = {
                "document_number": request.POST.get("document_number", ""),
                "document_date": request.POST.get("document_date", ctx["default_order_date"]),
                "payment_period_text": request.POST.get("payment_period_text") or preview["payment_period_text"],
                "signer_id": request.POST.get("signer", ctx["default_signer_id"]),
                "chief_accountant": request.POST.get("chief_accountant", ctx["default_chief_accountant"]),
                "control_person": request.POST.get("control_person", ctx["default_control_person"]),
            }
            if preview["warning_1c"]:
                messages.warning(request, preview["warning_1c"])
            return render(request, self.template_name, ctx)

        document_number = (request.POST.get("document_number") or "").strip()
        raw_doc_date = (request.POST.get("document_date") or "").strip()
        try:
            document_date = datetime.datetime.strptime(raw_doc_date, "%Y-%m-%d").date()
        except ValueError:
            document_date = bonus_order.order.document_date

        payment_period_text = (request.POST.get("payment_period_text") or "").strip()
        signer_id = request.POST.get("signer")
        signer = DocumentSigner.objects.filter(pk=signer_id).first() if signer_id else None
        chief_accountant = request.POST.get("chief_accountant") or bonus_order.chief_accountant
        control_person = request.POST.get("control_person") or bonus_order.control_person

        raw_items_json = request.POST.get("items_json") or "[]"
        try:
            items_payload = json.loads(raw_items_json)
        except json.JSONDecodeError:
            messages.error(request, "Ошибка передачи данных таблицы расчёта.")
            return redirect("hrdepartment_app:quarterly_bonus_edit", pk=bonus_order.pk)

        updated = update_quarterly_bonus_order(
            bonus_order,
            year=year,
            quarter=quarter,
            document_number=document_number,
            document_date=document_date,
            payment_period_text=payment_period_text,
            signer=signer,
            chief_accountant=chief_accountant,
            control_person=control_person,
            items_payload=items_payload,
        )
        messages.success(request, f"Приказ № {document_number or updated.order.pk} и файл расчёта обновлены.")
        if getattr(updated, "_template_render_error", None):
            messages.warning(
                request,
                f"Не удалось применить пользовательский шаблон quarterly_bonus_order ({updated._template_render_error}) — "
                "использован встроенный шаблон. Исправьте теги в .docx и обновите приказ.",
            )
        return redirect("hrdepartment_app:quarterly_bonus_detail", pk=updated.pk)


class QuarterlyBonusDetailView(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    """Просмотр сформированного приказа о квартальной премии и скачивание файлов."""

    model = QuarterlyBonusOrder
    template_name = "hrdepartment_app/quarterly_bonus_detail.html"
    context_object_name = "bonus_order"
    permission_required = "hrdepartment_app.view_quarterlybonusorder"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        items = list(self.object.items.all().order_by("employee_full_name"))
        context["items"] = items
        context["included_count"] = sum(1 for i in items if i.is_included and i.bonus_percent > 0)
        return context


class QuarterlyBonusSaveSeniorityDateApiView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """AJAX-сохранение ручной даты начала стажа в профиль сотрудника."""

    permission_required = "hrdepartment_app.add_quarterlybonusorder"

    def has_permission(self) -> bool:
        user = self.request.user
        return user.has_perm("hrdepartment_app.add_quarterlybonusorder") or user.has_perm(
            "hrdepartment_app.change_quarterlybonusorder"
        )

    def post(self, request):
        try:
            payload = json.loads(request.body.decode("utf-8")) if request.body else request.POST
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "Некорректный формат запроса."}, status=400)

        emp_id = payload.get("employee_id")
        raw_date = (payload.get("hire_date") or "").strip()

        emp = DataBaseUser.objects.select_related("user_work_profile").filter(pk=emp_id).first()
        if not emp or not emp.user_work_profile:
            return JsonResponse({"ok": False, "error": "Профиль сотрудника не найден."}, status=404)

        parsed_date = None
        if raw_date:
            try:
                parsed_date = datetime.datetime.strptime(raw_date, "%Y-%m-%d").date()
            except ValueError:
                return JsonResponse({"ok": False, "error": "Некорректный формат даты."}, status=400)

        wp = emp.user_work_profile
        wp.seniority_start_date = parsed_date
        wp.save(update_fields=["seniority_start_date"])

        effective_date = wp.seniority_start_date or wp.date_of_employment
        return JsonResponse({
            "ok": True,
            "hire_date": effective_date.strftime("%Y-%m-%d") if effective_date else "",
            "has_custom_date": bool(wp.seniority_start_date),
        })
