from django import forms
from django_ckeditor_5.widgets import CKEditor5Widget

from administration_app.utils import make_custom_field
from customers_app.models import DataBaseUser, Division
from library_app.models import HelpTopic, HelpCategory, HashTag, DocumentForm, Poem, CompanyEvent


class HelpItemAddForm(forms.ModelForm):
    hash_tag = forms.ModelMultipleChoiceField(
        queryset=HashTag.objects.all(), label="Хэштег"
    )
    hash_tag.widget.attrs.update(
        {"class": "form-control form-control-modern", "data-plugin-selectTwo": True}
    )
    category = forms.ModelChoiceField(
        queryset=HelpCategory.objects.all(), label="Категория"
    )
    category.widget.attrs.update(
        {"class": "form-control form-control-modern", "data-plugin-selectTwo": True}
    )

    class Meta:
        model = HelpTopic
        fields = "__all__"
        widgets = {
            "text": CKEditor5Widget(
                attrs={"class": "django_ckeditor_5"}, config_name="extends"
            )
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["text"].required = False


class HelpItemUpdateForm(forms.ModelForm):
    hash_tag = forms.ModelMultipleChoiceField(
        queryset=HashTag.objects.all(), label="Хэштег"
    )
    hash_tag.widget.attrs.update(
        {"class": "form-control form-control-modern", "data-plugin-selectTwo": True}
    )
    category = forms.ModelChoiceField(
        queryset=HelpCategory.objects.all(), label="Категория"
    )
    category.widget.attrs.update(
        {"class": "form-control form-control-modern", "data-plugin-selectTwo": True}
    )

    class Meta:
        model = HelpTopic
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["text"].widget.attrs.update(
            {"class": "form-control django_ckeditor_5"}
        )
        self.fields["text"].required = False


def _configure_blank_form(form: forms.ModelForm) -> None:
    """Единая настройка виджетов Bootstrap 5 + Select2 BS5 для форм раздела /blank/."""
    for name, field in form.fields.items():
        if isinstance(field, forms.BooleanField):
            field.widget = forms.CheckboxInput(
                attrs={"class": "form-check-input", "role": "switch"}
            )
            continue

        if isinstance(field.widget, (forms.Select, forms.SelectMultiple)):
            attrs = field.widget.attrs
            attrs.pop("data-plugin-multiselect", None)
            attrs["class"] = "form-select"
            attrs["data-plugin-selectTwo"] = "true"
            attrs["data-plugin-options"] = '{"theme": "bootstrap-5", "width": "100%"}'
            continue

        if isinstance(field, forms.FileField):
            attrs = field.widget.attrs
            attrs["class"] = "form-control"
            if name == "draft":
                attrs["accept"] = ".doc,.docx,.xls,.xlsx"
            elif name == "scan":
                attrs["accept"] = ".pdf,application/pdf"
            elif name == "sample":
                attrs["accept"] = ".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf"
            continue

        attrs = field.widget.attrs
        attrs["class"] = "form-control"


class DocumentFormAddForm(forms.ModelForm):
    division = forms.ModelMultipleChoiceField(
        queryset=Division.objects.filter(active=True).exclude(
            name__icontains="Основное подразделение"
        ),
        required=False,
        label="Подразделения",
    )

    class Meta:
        model = DocumentForm
        fields = (
            "title",
            "draft",
            "draft_visible",
            "scan",
            "sample",
            "division",
            "employee",
            "executor",
        )

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user")
        super(DocumentFormAddForm, self).__init__(*args, **kwargs)
        self.fields["executor"].queryset = DataBaseUser.objects.filter(pk=self.user)
        self.fields["executor"].initial = self.user
        self.fields["employee"].queryset = DataBaseUser.objects.filter(
            is_active=True
        ).exclude(username="proxmox")
        self.fields["employee"].required = False
        self.fields["division"].required = False
        _configure_blank_form(self)


class DocumentFormUpdateForm(forms.ModelForm):
    """Форма редактирования бланка документа (DocumentForm)."""

    class Meta:
        model = DocumentForm
        fields = ("title", "draft", "draft_visible", "scan", "sample", "division", "employee")

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user")
        super(DocumentFormUpdateForm, self).__init__(*args, **kwargs)
        self.fields["division"].queryset = Division.objects.filter(active=True).exclude(
            name__icontains="Основное подразделение"
        )
        self.fields["division"].required = False
        self.fields["employee"].queryset = DataBaseUser.objects.filter(
            is_active=True
        ).exclude(username="proxmox")
        self.fields["employee"].required = False
        _configure_blank_form(self)


class PoemForm(forms.ModelForm):
    class Meta:
        model = Poem
        fields = ['title', 'content']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields:
            make_custom_field(self.fields[field])


class VoteConfirmationForm(forms.Form):
    confirm_vote = forms.BooleanField(label='Подтвердите переголосование')


class CompanyEventForm(forms.ModelForm):
    class Meta:
        model = CompanyEvent
        fields = ['title', 'event_date', 'decoding', 'results', 'event_report', 'event_media', 'event_video',
                  'participants']
        widgets = {
            "decoding": CKEditor5Widget(
                attrs={"class": "django_ckeditor_5"}, config_name="extends"
            ),
            "results": CKEditor5Widget(
                attrs={"class": "django_ckeditor_5"}, config_name="extends"
            )
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["results"].required = False
        self.fields["event_report"].required = False
        self.fields["event_media"].required = False
        self.fields["event_video"].required = False
        self.fields["participants"].required = False
        custom_fields = self.fields.copy()
        custom_fields.pop("results")
        custom_fields.pop("decoding")

        for field in custom_fields:
            make_custom_field(self.fields[field])
