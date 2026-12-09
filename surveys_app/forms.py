from datetime import timedelta

from django import forms
from django.utils import timezone
from django_ckeditor_5.widgets import CKEditor5Widget

from customers_app.models import DataBaseUser, Division
from surveys_app.models import Survey


class SurveyForm(forms.ModelForm):
    """Форма создания и редактирования корпоративного опроса."""

    starts_at = forms.DateTimeField(
        label="Дата и время начала",
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local", "class": "form-control"},
        ),
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"],
    )
    ends_at = forms.DateTimeField(
        label="Дата и время окончания",
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local", "class": "form-control"},
        ),
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"],
    )

    class Meta:
        model = Survey
        fields = (
            "created_date",
            "title",
            "description",
            "initiator",
            "responsibles",
            "all_employees",
            "audience_divisions",
            "audience_users",
            "starts_at",
            "ends_at",
            "is_anonymous",
            "allow_revote",
            "show_results_to_participants",
            "auto_notify",
            "allow_result_adjustment",
            "is_published",
        )
        widgets = {
            "created_date": forms.DateInput(
                format="%Y-%m-%d",
                attrs={"type": "date", "class": "form-control"},
            ),
            "title": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Например: Оценка условий труда и корпоративных сервисов",
                }
            ),
            "description": CKEditor5Widget(
                attrs={"class": "django_ckeditor_5"}, config_name="extends"
            ),
        }

    def __init__(self, *args, **kwargs):
        self.request_user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)

        active_users = DataBaseUser.objects.filter(is_active=True).exclude(
            username="proxmox"
        )
        active_divisions = Division.objects.filter(active=True).exclude(
            name__icontains="Основное подразделение"
        )

        self.fields["description"].required = False
        self.fields["responsibles"].queryset = active_users
        self.fields["responsibles"].required = False
        self.fields["audience_divisions"].queryset = active_divisions
        self.fields["audience_divisions"].required = False
        self.fields["audience_users"].queryset = active_users
        self.fields["audience_users"].required = False

        if self.request_user and not self.request_user.is_superuser:
            self.fields["initiator"].queryset = DataBaseUser.objects.filter(
                pk=self.request_user.pk
            )
            self.fields["initiator"].initial = self.request_user.pk
        else:
            self.fields["initiator"].queryset = DataBaseUser.objects.filter(is_active=True)
            if not self.instance.pk and self.request_user:
                self.fields["initiator"].initial = self.request_user.pk

        # Дефолтные даты для нового опроса
        if not self.instance.pk and not self.is_bound:
            now_local = timezone.localtime(timezone.now()).replace(second=0, microsecond=0)
            self.initial.setdefault("created_date", now_local.date())
            self.initial.setdefault("starts_at", now_local)
            self.initial.setdefault("ends_at", now_local + timedelta(days=7))
        elif self.instance.pk and not self.is_bound:
            if self.instance.starts_at:
                self.initial["starts_at"] = timezone.localtime(self.instance.starts_at)
            if self.instance.ends_at:
                self.initial["ends_at"] = timezone.localtime(self.instance.ends_at)

        # Единая настройка BS5 + Select2 BS5 + переключателей
        for name, field in self.fields.items():
            if name == "description":
                continue
            if isinstance(field, forms.BooleanField):
                field.widget = forms.CheckboxInput(
                    attrs={"class": "form-check-input", "role": "switch"}
                )
            elif isinstance(field.widget, (forms.Select, forms.SelectMultiple)):
                field.widget.attrs["class"] = "form-select"
                field.widget.attrs["data-plugin-selectTwo"] = "true"
                field.widget.attrs["data-plugin-options"] = (
                    '{"theme": "bootstrap-5", "width": "100%"}'
                )

    def clean(self):
        cleaned_data = super().clean()
        starts_at = cleaned_data.get("starts_at")
        ends_at = cleaned_data.get("ends_at")
        if starts_at and ends_at and ends_at <= starts_at:
            self.add_error(
                "ends_at", "Дата и время окончания должны быть позже даты и времени начала."
            )

        is_published = cleaned_data.get("is_published")
        all_employees = cleaned_data.get("all_employees")
        divs = cleaned_data.get("audience_divisions")
        users = cleaned_data.get("audience_users")
        if is_published and not all_employees:
            has_divs = bool(divs and divs.exists())
            has_users = bool(users and users.exists())
            if not has_divs and not has_users:
                self.add_error(
                    "audience_users",
                    "Выберите аудиторию опроса: включите «Для всех сотрудников» либо укажите подразделения / конкретных сотрудников.",
                )
        return cleaned_data
