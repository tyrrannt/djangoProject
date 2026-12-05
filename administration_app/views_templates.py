# -*- coding: utf-8 -*-
"""Представления для управления шаблонами документов из интерфейса портала."""

from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db.models import Q
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, ListView, UpdateView
from docxtpl import DocxTemplate

from administration_app.models import TemplateDocument


class SuperuserOrTemplatePermMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Доступ разрешён суперпользователям или пользователям с правами на TemplateDocument."""

    required_perm = "administration_app.view_templatedocument"

    def test_func(self) -> bool:
        user = self.request.user
        return bool(user.is_authenticated and (user.is_superuser or user.has_perm(self.required_perm)))


class TemplateDocumentForm(forms.ModelForm):
    """Форма создания и редактирования версионированного шаблона документа."""

    class Meta:
        model = TemplateDocument
        fields = [
            "name",
            "unique_code",
            "template_type",
            "template_file",
            "start_date",
            "end_date",
            "is_active",
            "description",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Например: Приказ о квартальной премии"}),
            "unique_code": forms.TextInput(attrs={"class": "form-control", "placeholder": "Например: quarterly_bonus_order"}),
            "template_type": forms.Select(attrs={"class": "form-select"}),
            "template_file": forms.ClearableFileInput(attrs={"class": "form-control"}),
            "start_date": forms.DateTimeInput(attrs={"class": "form-control", "type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "end_date": forms.DateTimeInput(attrs={"class": "form-control", "type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["start_date"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M"]
        self.fields["end_date"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M"]


def _validate_docx_jinja_syntax(template_obj: TemplateDocument) -> str | None:
    """Проверяет .docx шаблон на корректность Jinja2-тегов (docxtpl)."""
    if template_obj.template_type != "word" or not template_obj.template_file:
        return None
    if not str(template_obj.template_file.name).lower().endswith(".docx"):
        return None
    try:
        doc = DocxTemplate(template_obj.template_file.path)
        # Пробуем скомпилировать XML-шаблон через фиктивный render_init / get_undeclared_template_variables
        doc.get_undeclared_template_variables()
        return None
    except Exception as exc:
        return str(exc)


class TemplateDocumentListView(SuperuserOrTemplatePermMixin, ListView):
    """Список всех шаблонов документов и приказов."""

    model = TemplateDocument
    template_name = "administration_app/template_document_list.html"
    context_object_name = "templates_list"
    required_perm = "administration_app.view_templatedocument"

    def get_queryset(self):
        qs = TemplateDocument.objects.all().order_by("unique_code", "-version", "-created_at")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(unique_code__icontains=q) | Q(description__icontains=q))
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["title"] = "Шаблоны документов и приказов"
        ctx["search_query"] = self.request.GET.get("q", "")
        return ctx


class TemplateDocumentCreateView(SuperuserOrTemplatePermMixin, CreateView):
    """Создание нового шаблона документа."""

    model = TemplateDocument
    form_class = TemplateDocumentForm
    template_name = "administration_app/template_document_form.html"
    success_url = reverse_lazy("administration_app:template_list")
    required_perm = "administration_app.add_templatedocument"

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        response = super().form_valid(form)
        syntax_err = _validate_docx_jinja_syntax(self.object)
        if syntax_err:
            messages.warning(
                self.request,
                f"Шаблон «{self.object.name}» сохранён, но в .docx обнаружена синтаксическая ошибка Jinja2: {syntax_err}. "
                "Перенаберите теги {{ ... }} / {%tr ... %} вручную без копирования форматирования.",
            )
        else:
            messages.success(self.request, f"Шаблон «{self.object.name}» успешно добавлен.")
        return response

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["title"] = "Добавление шаблона документа"
        return ctx


class TemplateDocumentUpdateView(SuperuserOrTemplatePermMixin, UpdateView):
    """Редактирование и замена файла шаблона документа."""

    model = TemplateDocument
    form_class = TemplateDocumentForm
    template_name = "administration_app/template_document_form.html"
    success_url = reverse_lazy("administration_app:template_list")
    required_perm = "administration_app.change_templatedocument"

    def form_valid(self, form):
        if "template_file" in form.changed_data:
            form.instance.version = (form.instance.version or 1) + 1
        response = super().form_valid(form)
        syntax_err = _validate_docx_jinja_syntax(self.object)
        if syntax_err:
            messages.warning(
                self.request,
                f"Шаблон «{self.object.name}» обновлён, но в .docx обнаружена синтаксическая ошибка Jinja2: {syntax_err}. "
                "Перенаберите теги {{ ... }} / {%tr ... %} вручную без копирования форматирования.",
            )
        else:
            messages.success(self.request, f"Шаблон «{self.object.name}» (v{self.object.version}) успешно обновлён.")
        return response

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["title"] = f"Редактирование шаблона: {self.object.name}"
        return ctx


class TemplateDocumentDeleteView(SuperuserOrTemplatePermMixin, DeleteView):
    """Удаление шаблона документа."""

    model = TemplateDocument
    template_name = "administration_app/template_document_confirm_delete.html"
    success_url = reverse_lazy("administration_app:template_list")
    required_perm = "administration_app.delete_templatedocument"

    def form_valid(self, form):
        messages.success(self.request, f"Шаблон «{self.object.name}» удалён.")
        return super().form_valid(form)
