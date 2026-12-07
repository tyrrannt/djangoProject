from core import logger
from administration_app.utils import make_custom_field
from customers_app.models import AccessLevel, Counteragent, DataBaseUser, Division
from .models import Contract, ContractUserAccess, Estate, Posts, TypeContract, TypeDocuments, TypeProperty
from django import forms


def _apply_bs5_select2(form):
    """Переключает поля Select2 на тему Bootstrap 5 для корректных границ и скролла."""
    for field in form.fields.values():
        attrs = field.widget.attrs
        if attrs.get('data-plugin-selectTwo'):
            attrs['data-plugin-options'] = '{"theme": "bootstrap-5", "width": "100%"}'


class ContractsAddForm(forms.ModelForm):
    divisions = forms.ModelMultipleChoiceField(queryset=Division.objects.filter(active=True).order_by('code'))
    official_information = forms.CharField(required=False)

    class Meta:
        model = Contract
        fields = ['parent_category', 'contract_counteragent', 'contract_number', 'official_information',
                  'date_conclusion', 'subject_contract', 'cost', 'type_of_contract',
                  'divisions', 'type_property', 'employee', 'closing_date', 'prolongation',
                  'comment', 'doc_file', 'access', 'executor', 'type_of_document', 'allowed_placed']

    def __init__(self, *args, **kwargs):
        self.parent = kwargs.pop('parent')
        self.executor_user = kwargs.pop('executor')

        if self.parent:
            initial = kwargs.get('initial', {})
            try:
                get_obj = Contract.objects.get(pk=self.parent)
                initial['contract_number'] = get_obj.contract_number
                initial['date_conclusion'] = get_obj.date_conclusion
                initial['closing_date'] = get_obj.closing_date
                initial['contract_counteragent'] = get_obj.contract_counteragent
                initial['type_of_contract'] = get_obj.type_of_contract
                initial['prolongation'] = get_obj.prolongation
                initial['type_property'] = get_obj.type_property.all()
                initial['divisions'] = get_obj.divisions.all()
                initial['employee'] = get_obj.employee.all()
                initial['cost'] = get_obj.cost
                initial['access'] = get_obj.access
                initial['subject_contract'] = get_obj.subject_contract
                initial['parent_category'] = get_obj.pk
                initial['executor'] = get_obj.executor
                initial['allowed_placed'] = get_obj.allowed_placed
                kwargs['initial'] = initial

            except Contract.DoesNotExist:
                logger.error(f'Запись с UIN={self.parent} отсутствует в базе данных')
        else:
            initial = kwargs.get('initial', {})
            initial['parent_category'] = None
        super(ContractsAddForm, self).__init__(*args, **kwargs)
        self.fields['executor'].queryset = DataBaseUser.objects.filter(pk=self.executor_user)
        self.fields['executor'].required = False
        self.fields['access'].required = False
        if not self.parent and not self.instance.pk:
            self.initial['access'] = None

        for field in self.fields.values():
            make_custom_field(field)
        _apply_bs5_select2(self)

        ca_field = self.fields['contract_counteragent']
        ca_field.widget.attrs.pop('data-plugin-selectTwo', None)
        ca_field.widget.attrs.pop('data-plugin-options', None)
        ca_field.widget.attrs['data-contracts-ca-ajax'] = 'true'
        if not self.is_bound:
            ca_initial = self.initial.get('contract_counteragent') or initial.get('contract_counteragent')
            ca_pk = ca_initial.pk if hasattr(ca_initial, 'pk') else ca_initial
            if ca_pk:
                ca_field.queryset = Counteragent.objects.filter(pk=ca_pk)
            else:
                ca_field.queryset = Counteragent.objects.none()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('executor') is None and self.executor_user:
            cleaned['executor'] = DataBaseUser.objects.filter(pk=self.executor_user).first()
        if cleaned.get('access') is None:
            tc = cleaned.get('type_of_contract')
            if tc and tc.default_access_id:
                cleaned['access'] = tc.default_access
            else:
                cleaned['access'] = AccessLevel.objects.order_by('-level').first()
        return cleaned


class ContractsUpdateForm(forms.ModelForm):
    employee = forms.ModelMultipleChoiceField(
        queryset=DataBaseUser.objects.all().order_by('last_name').exclude(is_ppa=True), required=False)
    divisions = forms.ModelMultipleChoiceField(queryset=Division.objects.filter(active=True).order_by('code'))
    parent_category = forms.ModelChoiceField(
        queryset=Contract.objects.all().select_related('contract_counteragent', 'type_of_contract', 'type_of_document',
                                                       'executor'), required=False)

    class Meta:
        model = Contract
        fields = ('parent_category', 'contract_counteragent', 'type_of_contract', 'employee', 'contract_number',
                  'date_conclusion', 'closing_date', 'divisions', 'type_property', 'type_of_document', 'access',
                  'subject_contract', 'cost', 'prolongation', 'allowed_placed', 'doc_file', 'official_information',
                  'comment', 'actuality')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)
        _apply_bs5_select2(self)

        ca_field = self.fields['contract_counteragent']
        ca_field.widget.attrs.pop('data-plugin-selectTwo', None)
        ca_field.widget.attrs.pop('data-plugin-options', None)
        ca_field.widget.attrs['data-contracts-ca-ajax'] = 'true'
        if not self.is_bound:
            if self.instance and self.instance.contract_counteragent_id:
                ca_field.queryset = Counteragent.objects.filter(pk=self.instance.contract_counteragent_id)
            else:
                ca_field.queryset = Counteragent.objects.none()


class ContractsPostAddForm(forms.ModelForm):
    class Meta:
        model = Posts
        fields = ('contract_number', 'post_description', 'responsible_person')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name, field in self.fields.items():
            field.widget.attrs['class'] = 'form-control'


class TypeDocumentsAddForm(forms.ModelForm):
    class Meta:
        model = TypeDocuments
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)


class TypeDocumentsUpdateForm(forms.ModelForm):
    class Meta:
        model = TypeDocuments
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)


class TypeContractsAddForm(forms.ModelForm):
    class Meta:
        model = TypeContract
        fields = ['type_contract', 'default_access', 'authorized_person']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['authorized_person'].required = False
        for field in self.fields.values():
            make_custom_field(field)
        _apply_bs5_select2(self)


class TypeContractsUpdateForm(forms.ModelForm):
    class Meta:
        model = TypeContract
        fields = ['type_contract', 'default_access', 'authorized_person']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['authorized_person'].required = False
        for field in self.fields.values():
            make_custom_field(field)
        _apply_bs5_select2(self)


class TypePropertysAddForm(forms.ModelForm):
    class Meta:
        model = TypeProperty
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)


class TypePropertysUpdateForm(forms.ModelForm):
    class Meta:
        model = TypeProperty
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)


class EstateAddForm(forms.ModelForm):
    """Форма добавления нового объекта имущества / воздушного судна.

    Настраивает поля даты (дата выпуска, дата вывода из эксплуатации) с поддержкой
    ручного ввода в формате ДД.ММ.ГГГГ и интерактивного выбора через Bootstrap Datepicker.
    """

    class Meta:
        model = Estate
        fields = '__all__'
        widgets = {
            'release_date': forms.DateInput(
                format='%d.%m.%Y',
                attrs={
                    'type': 'text',
                    'class': 'form-control form-control-modern',
                    'autocomplete': 'off',
                    'placeholder': 'ДД.ММ.ГГГГ',
                }
            ),
            'decommission_date': forms.DateInput(
                format='%d.%m.%Y',
                attrs={
                    'type': 'text',
                    'class': 'form-control form-control-modern',
                    'autocomplete': 'off',
                    'placeholder': 'ДД.ММ.ГГГГ',
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        """Инициализирует форму и стилизует поля через make_custom_field."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)
        _apply_bs5_select2(self)


class ContractUserAccessForm(forms.ModelForm):
    """Форма настройки персонального доступа сотрудника к договорам."""

    class Meta:
        model = ContractUserAccess
        fields = [
            'user',
            'is_active',
            'access_scope',
            'max_access_level',
            'allowed_types',
            'allowed_counteragents',
            'denied_types',
            'denied_counteragents',
            'can_view',
            'can_add',
            'can_edit',
            'can_delete',
            'can_view_unpublished',
            'can_report',
            'comment',
        ]
        widgets = {
            'user': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
            'access_scope': forms.Select(attrs={'class': 'form-select'}),
            'max_access_level': forms.Select(attrs={'class': 'form-select'}),
            'allowed_types': forms.SelectMultiple(attrs={'class': 'form-select', 'multiple': 'multiple'}),
            'allowed_counteragents': forms.SelectMultiple(attrs={'class': 'form-select', 'multiple': 'multiple'}),
            'denied_types': forms.SelectMultiple(attrs={'class': 'form-select', 'multiple': 'multiple'}),
            'denied_counteragents': forms.SelectMultiple(attrs={'class': 'form-select', 'multiple': 'multiple'}),
            'can_view': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'can_add': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'can_edit': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'can_delete': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'can_view_unpublished': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'can_report': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'comment': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Например: Юр. отдел / Договоры страхования'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['user'].queryset = DataBaseUser.objects.filter(pk=self.instance.user_id)
            self.fields['user'].disabled = True
        else:
            self.fields['user'].queryset = (
                DataBaseUser.objects.filter(is_active=True)
                .exclude(is_ppa=True)
                .exclude(contract_access__isnull=False)
                .order_by('last_name', 'first_name')
            )

        self.fields['max_access_level'].queryset = AccessLevel.objects.all().order_by('level')
        self.fields['max_access_level'].required = False
        self.fields['max_access_level'].empty_label = '— Не выбрано (общий по умолчанию) —'
        self.fields['allowed_types'].queryset = TypeContract.objects.all().order_by('type_contract')
        self.fields['denied_types'].queryset = TypeContract.objects.all().order_by('type_contract')

        # Для Select2 AJAX на GET отображаем только выбранных контрагентов, на POST принимаем всех
        if self.is_bound:
            self.fields['allowed_counteragents'].queryset = Counteragent.objects.all()
            self.fields['denied_counteragents'].queryset = Counteragent.objects.all()
        else:
            if self.instance and self.instance.pk:
                self.fields['allowed_counteragents'].queryset = self.instance.allowed_counteragents.all()
                self.fields['denied_counteragents'].queryset = self.instance.denied_counteragents.all()
            else:
                self.fields['allowed_counteragents'].queryset = Counteragent.objects.none()
                self.fields['denied_counteragents'].queryset = Counteragent.objects.none()


class EstateUpdateForm(forms.ModelForm):
    """Форма редактирования параметров объекта имущества / воздушного судна.

    Обеспечивает корректное отображение существующих дат выпуска и вывода из эксплуатации
    в формате ДД.ММ.ГГГГ, а также возможность их редактирования и очистки.
    """

    class Meta:
        model = Estate
        fields = '__all__'
        widgets = {
            'release_date': forms.DateInput(
                format='%d.%m.%Y',
                attrs={
                    'type': 'text',
                    'class': 'form-control form-control-modern',
                    'autocomplete': 'off',
                    'placeholder': 'ДД.ММ.ГГГГ',
                }
            ),
            'decommission_date': forms.DateInput(
                format='%d.%m.%Y',
                attrs={
                    'type': 'text',
                    'class': 'form-control form-control-modern',
                    'autocomplete': 'off',
                    'placeholder': 'ДД.ММ.ГГГГ',
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        """Инициализирует форму и стилизует поля через make_custom_field."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)
        _apply_bs5_select2(self)


class ContractUserAccessForm(forms.ModelForm):
    """Форма настройки персонального доступа сотрудника к договорам."""

    class Meta:
        model = ContractUserAccess
        fields = [
            'user',
            'is_active',
            'access_scope',
            'max_access_level',
            'allowed_types',
            'allowed_counteragents',
            'denied_types',
            'denied_counteragents',
            'can_view',
            'can_add',
            'can_edit',
            'can_delete',
            'can_view_unpublished',
            'can_report',
            'comment',
        ]
        widgets = {
            'user': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
            'access_scope': forms.Select(attrs={'class': 'form-select'}),
            'max_access_level': forms.Select(attrs={'class': 'form-select'}),
            'allowed_types': forms.SelectMultiple(attrs={'class': 'form-select', 'multiple': 'multiple'}),
            'allowed_counteragents': forms.SelectMultiple(attrs={'class': 'form-select', 'multiple': 'multiple'}),
            'denied_types': forms.SelectMultiple(attrs={'class': 'form-select', 'multiple': 'multiple'}),
            'denied_counteragents': forms.SelectMultiple(attrs={'class': 'form-select', 'multiple': 'multiple'}),
            'can_view': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'can_add': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'can_edit': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'can_delete': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'can_view_unpublished': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'can_report': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'comment': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Например: Юр. отдел / Договоры страхования'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['user'].queryset = DataBaseUser.objects.filter(pk=self.instance.user_id)
            self.fields['user'].disabled = True
        else:
            self.fields['user'].queryset = (
                DataBaseUser.objects.filter(is_active=True)
                .exclude(is_ppa=True)
                .exclude(contract_access__isnull=False)
                .order_by('last_name', 'first_name')
            )

        self.fields['max_access_level'].queryset = AccessLevel.objects.all().order_by('level')
        self.fields['max_access_level'].required = False
        self.fields['max_access_level'].empty_label = '— Не выбрано (общий по умолчанию) —'
        self.fields['allowed_types'].queryset = TypeContract.objects.all().order_by('type_contract')
        self.fields['denied_types'].queryset = TypeContract.objects.all().order_by('type_contract')

        # Для Select2 AJAX на GET отображаем только выбранных контрагентов, на POST принимаем всех
        if self.is_bound:
            self.fields['allowed_counteragents'].queryset = Counteragent.objects.all()
            self.fields['denied_counteragents'].queryset = Counteragent.objects.all()
        else:
            if self.instance and self.instance.pk:
                self.fields['allowed_counteragents'].queryset = self.instance.allowed_counteragents.all()
                self.fields['denied_counteragents'].queryset = self.instance.denied_counteragents.all()
            else:
                self.fields['allowed_counteragents'].queryset = Counteragent.objects.none()
                self.fields['denied_counteragents'].queryset = Counteragent.objects.none()


