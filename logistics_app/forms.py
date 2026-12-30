from decimal import Decimal
from typing import Any, Dict, Optional

from django import forms
from django.db.models import Q
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.utils import timezone

from administration_app.utils import make_custom_field
from customers_app.models import Counteragent, DataBaseUser, Division
from hrdepartment_app.models import MaintenanceEquipment, PlaceProductionActivity
from logistics_app.models import (
    CargoCategory,
    CargoItemCatalog,
    DocFlowApprovalLog,
    DocFlowComment,
    DocFlowDocument,
    DocFlowDocumentType,
    DocFlowFile,
    DocFlowFileVersion,
    DocFlowRouteStep,
    DocFlowRouteStepTemplate,
    DocFlowRouteTemplate,
    Package,
    PackageEventLog,
    PackageImage,
    PackageItem,
    ShipmentTrip,
    TripStop,
    WayBill,
)


class WayBillCreateForm(forms.ModelForm):
    class Meta:
        model = WayBill
        fields = '__all__'
        widgets = {
            "document_date": forms.DateInput(
                format="%d.%m.%Y",
                attrs={
                    "type": "text",
                    "class": "form-control form-control-modern",
                    "autocomplete": "off",
                    "placeholder": "ДД.ММ.ГГГГ",
                    "data-plugin-datepicker": "true",
                    "data-date-language": "ru",
                    "data-plugin-options": '{"orientation": "bottom", "format": "dd.mm.yyyy", "language": "ru", "todayBtn": true, "clearBtn": true, "autoclose": true, "todayHighlight": true, "forceParse": false}',
                },
            ),
        }

    def __init__(self, *args, **kwargs):
        super(WayBillCreateForm, self).__init__(*args, **kwargs)
        for field in self.fields:
            make_custom_field(self.fields[field])


class WayBillForm(forms.ModelForm):
    class Meta:
        model = WayBill
        fields = ['document_date', 'place_of_departure', 'comment', 'place_division', 'sender', 'state', 'responsible',
                  'executor', 'urgency']
        widgets = {
            "document_date": forms.DateInput(
                format="%d.%m.%Y",
                attrs={
                    "type": "text",
                    "class": "form-control form-control-modern",
                    "autocomplete": "off",
                    "placeholder": "ДД.ММ.ГГГГ",
                    "data-plugin-datepicker": "true",
                    "data-date-language": "ru",
                    "data-plugin-options": '{"orientation": "bottom", "format": "dd.mm.yyyy", "language": "ru", "todayBtn": true, "clearBtn": true, "autoclose": true, "todayHighlight": true, "forceParse": false}',
                },
            ),
        }

    def __init__(self, *args, **kwargs):
        super(WayBillForm, self).__init__(*args, **kwargs)
        for field in self.fields:
            make_custom_field(self.fields[field])


class WayBillUpdateForm(forms.ModelForm):
    place_division = forms.ModelChoiceField(
        queryset=Division.objects.filter(active=True).exclude(name__icontains='Основное подразделение'),
        label="Подразделение")

    class Meta:
        model = WayBill
        fields = '__all__'
        widgets = {
            "document_date": forms.DateInput(
                format="%d.%m.%Y",
                attrs={
                    "type": "text",
                    "class": "form-control form-control-modern",
                    "autocomplete": "off",
                    "placeholder": "ДД.ММ.ГГГГ",
                    "data-plugin-datepicker": "true",
                    "data-date-language": "ru",
                    "data-plugin-options": '{"orientation": "bottom", "format": "dd.mm.yyyy", "language": "ru", "todayBtn": true, "clearBtn": true, "autoclose": true, "todayHighlight": true, "forceParse": false}',
                },
            ),
        }

    def __init__(self, *args, **kwargs):
        super(WayBillUpdateForm, self).__init__(*args, **kwargs)
        for field in self.fields:
            make_custom_field(self.fields[field])


class PackageCreateForm(forms.ModelForm):
    class Meta:
        model = Package
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super(PackageCreateForm, self).__init__(*args, **kwargs)
        for field in self.fields:
            make_custom_field(self.fields[field])


# ==============================================================================
# ФОРМЫ РЕЙСОВ, ВНУТРЕННИХ ПОСЫЛОК И ПРИЕМОЧНОГО КОНТРОЛЯ
# ==============================================================================

class ShipmentTripForm(forms.ModelForm):
    """Форма создания и редактирования заявки на рейс машины на МПД."""

    class Meta:
        model = ShipmentTrip
        fields = [
            "planned_date",
            "origin_point",
            "origin_custom",
            "vehicle_type",
            "vehicle_model",
            "vehicle_reg_number",
            "driver_user",
            "driver_name",
            "driver_phone",
            "comment",
        ]
        widgets = {
            "planned_date": forms.DateInput(
                format="%d.%m.%Y",
                attrs={
                    "type": "text",
                    "class": "form-control form-control-modern",
                    "autocomplete": "off",
                    "placeholder": "ДД.ММ.ГГГГ",
                    "data-plugin-datepicker": "true",
                    "data-date-language": "ru",
                    "data-plugin-options": '{"orientation": "bottom", "format": "dd.mm.yyyy", "language": "ru", "todayBtn": true, "clearBtn": true, "autoclose": true, "todayHighlight": true, "forceParse": false}',
                },
            ),
            "comment": forms.Textarea(attrs={
                "rows": 3,
                "class": "form-control",
                "placeholder": "Маршрут, особенности погрузки, промежуточные заезды...",
            }),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)


class TripStopForm(forms.ModelForm):
    """Форма добавления промежуточной точки/МПД в маршрут рейса."""

    class Meta:
        model = TripStop
        fields = ["mpd", "stop_order", "planned_arrival_date", "comment"]
        widgets = {
            "planned_arrival_date": forms.DateInput(
                format="%d.%m.%Y",
                attrs={
                    "type": "text",
                    "class": "form-control form-control-modern",
                    "autocomplete": "off",
                    "placeholder": "ДД.ММ.ГГГГ",
                    "data-plugin-datepicker": "true",
                    "data-date-language": "ru",
                    "data-plugin-options": '{"orientation": "bottom", "format": "dd.mm.yyyy", "language": "ru", "todayBtn": true, "clearBtn": true, "autoclose": true, "todayHighlight": true, "forceParse": false}',
                },
            ),
            "stop_order": forms.NumberInput(attrs={"class": "form-control", "style": "max-width: 90px;"}),
            "comment": forms.TextInput(attrs={"class": "form-control", "placeholder": "Примечание к заезду"}),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)


TripStopFormSet = inlineformset_factory(
    ShipmentTrip,
    TripStop,
    form=TripStopForm,
    extra=1,
    can_delete=True,
    can_delete_extra=True,
)


class InternalPackageForm(forms.ModelForm):
    """Форма оформления посылки на МПД с динамической фильтрацией открытых рейсов.

    Автоматически ограничивает доступные для выбора рейсы теми, которые следуют через
    выбранный МПД назначения, имеют плановую дату отправления не ранее текущей даты
    и находятся в статусе формирования или консолидации.
    """

    class Meta:
        model = Package
        fields = [
            "destination",
            "origin",
            "origin_custom",
            "trip",
            "recipient",
            "urgency",
            "package_type",
            "weight_kg",
            "places_count",
            "description",
        ]
        widgets = {
            "description": forms.Textarea(attrs={
                "rows": 2,
                "class": "form-control",
                "placeholder": "Краткое назначение посылки...",
            }),
            "weight_kg": forms.NumberInput(attrs={"class": "form-control", "step": "0.1", "placeholder": "0.0"}),
            "places_count": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Инициализирует форму и настраивает динамический QuerySet рейсов под выбранный МПД.

        Args:
            *args (Any): Позиционные аргументы.
            **kwargs (Any): Именованные аргументы.
        """
        super().__init__(*args, **kwargs)
        self.fields["destination"].required = True
        self.fields["trip"].required = False

        today = timezone.localdate()
        dest_id: Optional[int] = None

        if self.data and "destination" in self.data:
            try:
                dest_id = int(self.data.get("destination") or 0)
            except (ValueError, TypeError):
                dest_id = None
        elif self.instance and self.instance.destination_id:
            dest_id = self.instance.destination_id

        if dest_id:
            trip_qs = (
                ShipmentTrip.objects.filter(
                    Q(stops__mpd_id=dest_id)
                    & (Q(planned_date__gte=today) | Q(stops__planned_arrival_date__gte=today))
                    & Q(status__in=[ShipmentTrip.Status.PLANNING, ShipmentTrip.Status.CONSOLIDATED, ShipmentTrip.Status.IN_TRANSIT])
                )
                .exclude(status__in=[ShipmentTrip.Status.COMPLETED, ShipmentTrip.Status.CANCELLED])
                .order_by("planned_date", "trip_number")
                .distinct()
            )
            if self.instance and self.instance.trip_id:
                trip_qs = (
                    (trip_qs | ShipmentTrip.objects.filter(pk=self.instance.trip_id))
                    .order_by("planned_date", "trip_number")
                    .distinct()
                )
            self.fields["trip"].queryset = trip_qs
            if not trip_qs.exists():
                self.fields["trip"].empty_label = "— Нет запланированных рейсов на этот МПД —"
            else:
                self.fields["trip"].empty_label = "— Не назначать (поставить в очередь ожидания) —"
        else:
            self.fields["trip"].queryset = ShipmentTrip.objects.none()
            self.fields["trip"].empty_label = "— Сначала выберите МПД назначения —"

        for field in self.fields.values():
            make_custom_field(field)

    def clean(self) -> Dict[str, Any]:
        """Выполняет проверку соответствия рейса выбранному МПД назначения и статуса рейса.

        Returns:
            Dict[str, Any]: Очищенные данные формы.
        """
        cleaned_data = super().clean()
        destination = cleaned_data.get("destination")
        trip = cleaned_data.get("trip")

        if trip and destination:
            # Проверка наличия точки МПД в остановках маршрута
            if not trip.stops.filter(mpd=destination).exists():
                self.add_error(
                    "trip",
                    f"Рейс № {trip.trip_number} не следует через выбранный МПД «{destination.name}».",
                )

            # Проверка статуса: рейс не должен быть завершен или отменен
            if trip.status in [ShipmentTrip.Status.COMPLETED, ShipmentTrip.Status.CANCELLED]:
                self.add_error(
                    "trip",
                    f"Рейс № {trip.trip_number} находится в статусе «{trip.get_status_display()}» и закрыт для добавления посылок.",
                )

            is_same_trip = bool(self.instance and self.instance.trip_id == trip.id)
            if not is_same_trip and trip.planned_date < timezone.localdate():
                if trip.status not in [ShipmentTrip.Status.PLANNING, ShipmentTrip.Status.CONSOLIDATED]:
                    self.add_error(
                        "trip",
                        f"Рейс № {trip.trip_number} имеет прошедшую дату отправления ({trip.planned_date.strftime('%d.%m.%Y')}).",
                    )

        return cleaned_data


class PackageItemForm(forms.ModelForm):
    """Форма позиции в описи вложения посылки с поддержкой каталога грузов.

    Позволяет связывать позиции описи с каталогом CargoItemCatalog, специнструментом
    ТО MaintenanceEquipment или документами СЭД DocFlowDocument, либо вводить свободный текст.
    """

    quantity_sent = forms.DecimalField(
        min_value=Decimal("0.01"),
        initial=Decimal("1"),
        label="Количество",
        widget=forms.NumberInput(attrs={
            "class": "form-control",
            "step": "any",
            "min": "0.01",
            "style": "max-width: 100px;",
            "placeholder": "1",
        }),
    )
    catalog_item = forms.ModelChoiceField(
        queryset=CargoItemCatalog.objects.all(),
        required=False,
        widget=forms.HiddenInput(),
    )
    maintenance_equipment = forms.ModelChoiceField(
        queryset=MaintenanceEquipment.objects.all(),
        required=False,
        widget=forms.HiddenInput(),
    )
    docflow_document = forms.ModelChoiceField(
        queryset=DocFlowDocument.objects.all(),
        required=False,
        widget=forms.HiddenInput(),
    )
    item_specs_raw = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
    )

    class Meta:
        model = PackageItem
        fields = [
            "catalog_item",
            "maintenance_equipment",
            "docflow_document",
            "name",
            "part_number",
            "serial_number",
            "quantity_sent",
            "unit",
            "sender_comment",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control item-name-input", "placeholder": "Наименование ТМЦ / запчасти / документа"}),
            "part_number": forms.TextInput(attrs={"class": "form-control item-pn-input", "placeholder": "P/N"}),
            "serial_number": forms.TextInput(attrs={"class": "form-control item-sn-input", "placeholder": "S/N"}),
            "unit": forms.TextInput(attrs={"class": "form-control item-unit-input", "style": "max-width: 80px;", "placeholder": "шт."}),
            "sender_comment": forms.TextInput(attrs={"class": "form-control item-comment-input", "placeholder": "Примечание"}),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Инициализирует форму позиции описи с адаптивной стилизацией полей.

        Args:
            *args (Any): Позиционные аргументы.
            **kwargs (Any): Именованные аргументы.
        """
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)
        if self.instance and self.instance.pk and self.instance.item_specs:
            import json
            try:
                self.initial["item_specs_raw"] = json.dumps(self.instance.item_specs, ensure_ascii=False)
            except Exception:
                pass

    def clean(self) -> Dict[str, Any]:
        """Обрабатывает и валидирует характеристики строки описи.

        Returns:
            Dict[str, Any]: Очищенные данные формы.
        """
        cleaned_data = super().clean()
        specs_raw = cleaned_data.get("item_specs_raw")
        if specs_raw:
            import json
            try:
                cleaned_data["item_specs"] = json.loads(specs_raw)
            except Exception:
                cleaned_data["item_specs"] = {}
        return cleaned_data

    def save(self, commit: bool = True) -> PackageItem:
        """Сохраняет позицию описи с сохранением JSON-спецификаций.

        Args:
            commit (bool): Флаг фиксации в БД. Defaults to True.

        Returns:
            PackageItem: Сохраненный объект позиции.
        """
        instance: PackageItem = super().save(commit=False)
        if "item_specs" in self.cleaned_data:
            instance.item_specs = self.cleaned_data["item_specs"]
        if commit:
            instance.save()
        return instance


PackageItemFormSet = inlineformset_factory(
    Package,
    PackageItem,
    form=PackageItemForm,
    extra=1,
    can_delete=True,
    can_delete_extra=True,
)


class MultipleFileInput(forms.FileInput):
    """Виджет выбора нескольких файлов."""
    allow_multiple_selected = True


class PackageReceptionForm(forms.Form):
    """Форма приемочного контроля посылки на МПД."""

    reception_comment = forms.CharField(
        label="Акт приемки / Общие замечания",
        required=False,
        widget=forms.Textarea(attrs={
            "rows": 3,
            "class": "form-control",
            "placeholder": "Зафиксируйте состояние упаковки, пломб или причины претензий...",
        }),
    )
    photos = forms.FileField(
        label="Фотофиксация приемки",
        required=False,
        widget=MultipleFileInput(attrs={
            "multiple": True,
            "class": "form-control",
            "accept": "image/*",
        }),
        help_text="Можно прикрепить несколько фото тары или поврежденных деталей прямо с камеры телефона",
    )


# ==============================================================================
# ФОРМЫ ПОДСИСТЕМЫ ЭЛЕКТРОННОГО ДОКУМЕНТООБОРОТА (СЭД)
# ==============================================================================

class DocFlowDocumentForm(forms.ModelForm):
    """Форма создания и редактирования учетной карточки документа СЭД.

    Поддерживает как использование предопределенных шаблонов маршрутов,
    так и динамическое формирование маршрута «на лету» с выбором согласующего лица.
    """

    route_mode = forms.ChoiceField(
        choices=[
            ("TEMPLATE", "По типовому маршруту (из справочника)"),
            ("DYNAMIC", "Динамический маршрут (указать согласующего вручную)"),
        ],
        initial="TEMPLATE",
        required=False,
        label="Режим согласования",
        widget=forms.RadioSelect(attrs={"class": "form-check-input"}),
    )
    first_approver = forms.ModelChoiceField(
        queryset=DataBaseUser.objects.filter(is_active=True).order_by("last_name", "first_name"),
        label="Согласующий руководитель / сотрудник",
        required=False,
        help_text="Выберите конкретного руководителя или согласующего для первого этапа.",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    first_approver_division = forms.ModelChoiceField(
        queryset=Division.objects.all().order_by("name"),
        label="Подразделение визирования",
        required=False,
        help_text="Оставьте пустым или выберите отдел, если визирует любое уполномоченное лицо отдела.",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    first_approver_sla = forms.IntegerField(
        min_value=1,
        initial=24,
        required=False,
        label="Срок рассмотрения (в часах)",
        widget=forms.NumberInput(attrs={"class": "form-control", "min": 1}),
    )
    route_template = forms.ModelChoiceField(
        queryset=DocFlowRouteTemplate.objects.all(),
        label="Шаблон маршрута согласования",
        required=False,
        help_text="Выберите типовой маршрут или оставьте пустым для применения маршрута по умолчанию.",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    initial_file = forms.FileField(
        label="Основной файл документа",
        required=False,
        help_text="Прикрепите исходный проект документа (PDF, Word, Excel, скан).",
    )
    initial_file_title = forms.CharField(
        label="Название файла",
        max_length=255,
        required=False,
        initial="Основной документ",
    )

    class Meta:
        model = DocFlowDocument
        fields = [
            "doc_type",
            "title",
            "flow_type",
            "urgency",
            "responsible",
            "counteragent",
            "counteragent_contact_email",
            "deadline",
            "description",
            "related_waybill",
            "related_package",
            "related_contract",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "Введите тему или краткое наименование документа"}),
            "description": forms.Textarea(attrs={"rows": 4, "placeholder": "Подробное описание, примечания или сопроводительный текст"}),
            "counteragent_contact_email": forms.EmailInput(attrs={"placeholder": "email@counteragent.ru"}),
            "deadline": forms.DateTimeInput(
                format="%d.%m.%Y %H:%M",
                attrs={
                    "type": "text",
                    "class": "form-control form-control-modern",
                    "autocomplete": "off",
                    "placeholder": "ДД.ММ.ГГГГ ЧЧ:ММ",
                    "data-plugin-datetimepicker": "true",
                    "data-date-language": "ru",
                    "data-plugin-options": '{"format": "dd.mm.yyyy hh:ii", "language": "ru", "autoclose": true, "todayBtn": true, "minuteStep": 5, "forceParse": false}',
                },
            ),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Инициализация формы документа с корректной Bootstrap 5 стилизацией полей."""
        super().__init__(*args, **kwargs)
        select_fields = {
            "flow_type",
            "doc_type",
            "urgency",
            "responsible",
            "counteragent",
            "related_waybill",
            "related_package",
            "related_contract",
            "route_template",
            "first_approver",
            "first_approver_division",
        }
        for field_name, field in self.fields.items():
            if field_name == "route_mode":
                # Не применяем make_custom_field к RadioSelect (иначе превращается в form-control)
                field.widget.attrs["class"] = "form-check-input"
            elif field_name in select_fields:
                field.widget.attrs["class"] = "form-select"
            elif field_name == "initial_file":
                field.widget.attrs["class"] = "form-control"
            else:
                make_custom_field(field)


class DocFlowApprovalActionForm(forms.Form):
    """Форма наложения визы согласования с Простой Электронной Подписью (ПЭП).

    Позволяет согласующему лицу согласовать документ, наложить резолюцию,
    а также динамически назначить следующего конкретного исполнителя (или группу)
    для дальнейшей отработки документа.
    """

    comment = forms.CharField(
        widget=forms.Textarea(attrs={
            "rows": 3,
            "class": "form-control",
            "placeholder": "Комментарий / резолюция (необязательно)",
        }),
        required=False,
        label="Комментарий / Резолюция",
    )
    is_minor_edit = forms.BooleanField(
        required=False,
        label="Согласовано с редакционными замечаниями",
        help_text="Отметьте, если замечания носят характер мелких правок и не требуют отката процесса.",
    )
    confirm_pep = forms.BooleanField(
        required=True,
        initial=True,
        label="Подтверждаю наложение Простой Электронной Подписи (ПЭП) в СЭД АК «БАРКОЛ»",
    )

    # Динамическая маршрутизация следующего этапа (Исполнение поручения)
    next_step_action = forms.ChoiceField(
        choices=[
            ("AUTO", "По маршруту / Завершить (если завершающий этап)"),
            ("ASSIGN_EXECUTOR", "Направить на исполнение сотруднику / группе"),
            ("FINISH", "Завершить согласование (финализировать документ)"),
        ],
        initial="AUTO",
        required=False,
        label="Дальнейшее действие",
        widget=forms.Select(attrs={"class": "form-select", "id": "id_next_step_action"}),
    )
    next_executor = forms.ModelChoiceField(
        queryset=DataBaseUser.objects.filter(is_active=True).order_by("last_name", "first_name"),
        required=False,
        label="Назначить исполнителя",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    next_executors = forms.ModelMultipleChoiceField(
        queryset=DataBaseUser.objects.filter(is_active=True).order_by("last_name", "first_name"),
        required=False,
        label="Назначить группу исполнителей (для совместного исполнения)",
        widget=forms.SelectMultiple(attrs={"class": "form-select"}),
    )
    next_division = forms.ModelChoiceField(
        queryset=Division.objects.all().order_by("name"),
        required=False,
        label="Назначить подразделение-исполнитель",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    next_step_name = forms.CharField(
        max_length=255,
        required=False,
        initial="Исполнение служебной записки",
        label="Наименование этапа исполнения",
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    next_sla_hours = forms.IntegerField(
        min_value=1,
        required=False,
        initial=48,
        label="Срок на исполнение (в часах)",
        widget=forms.NumberInput(attrs={"class": "form-control", "min": 1}),
    )
    next_step_instructions = forms.CharField(
        widget=forms.Textarea(attrs={
            "rows": 3,
            "class": "form-control",
            "placeholder": "Опишите текст поручения / задачи исполнителям...",
        }),
        required=False,
        label="Поручение / указания исполнителям",
    )


class DocFlowRouteStepForm(forms.ModelForm):
    """Форма добавления и редактирования динамического этапа маршрута документа СЭД."""

    assigned_user = forms.ModelChoiceField(
        queryset=DataBaseUser.objects.filter(is_active=True).order_by("last_name", "first_name"),
        required=False,
        label="Назначенный сотрудник",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    assigned_users = forms.ModelMultipleChoiceField(
        queryset=DataBaseUser.objects.filter(is_active=True).order_by("last_name", "first_name"),
        required=False,
        label="Группа сотрудников (для параллельного)",
        widget=forms.SelectMultiple(attrs={"class": "form-select"}),
    )
    assigned_division = forms.ModelChoiceField(
        queryset=Division.objects.all().order_by("name"),
        required=False,
        label="Назначенное подразделение",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    class Meta:
        model = DocFlowRouteStep
        fields = [
            "step_name",
            "step_type",
            "assigned_user",
            "assigned_users",
            "assigned_division",
            "sla_hours",
            "can_rollback_to",
            "allow_reviewer_file_edit",
        ]
        widgets = {
            "step_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Например: Согласование руководителем"}),
            "step_type": forms.Select(attrs={"class": "form-select"}),
            "sla_hours": forms.NumberInput(attrs={"class": "form-control", "min": 1}),
            "can_rollback_to": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "allow_reviewer_file_edit": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Инициализация формы этапа с кастомизацией полей."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)


class DocFlowRollbackActionForm(forms.Form):
    """Форма выполнения многошагового отката на выбранный предшествующий этап."""

    target_step_order = forms.ChoiceField(
        label="Выберите этап для отката",
        required=True,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    comment = forms.CharField(
        widget=forms.Textarea(attrs={
            "rows": 4,
            "class": "form-control",
            "placeholder": "Опишите подробные замечания и причину возврата на данный этап...",
        }),
        required=True,
        label="Причина отката и замечания",
    )

    def __init__(self, *args, document=None, current_step=None, **kwargs):
        """Динамически заполняет список доступных пройденных этапов для отката."""
        super().__init__(*args, **kwargs)
        if document and current_step:
            choices = []
            previous_steps = document.route_steps.filter(
                step_order__lt=current_step.step_order,
                can_rollback_to=True,
            ).order_by("step_order")

            for s in previous_steps:
                assignee = s.assigned_user.get_full_name() if s.assigned_user else (s.assigned_division.name if s.assigned_division else "Группа")
                choices.append((str(s.step_order), f"Шаг {s.step_order}: {s.step_name} ({assignee})"))

            self.fields["target_step_order"].choices = choices


class DocFlowReworkActionForm(forms.Form):
    """Форма возврата документа автору на доработку."""

    comment = forms.CharField(
        widget=forms.Textarea(attrs={
            "rows": 4,
            "class": "form-control",
            "placeholder": "Опишите перечень замечаний, которые автор обязан исправить...",
        }),
        required=True,
        label="Перечень замечаний для доработки",
    )


class DocFlowFileUploadForm(forms.Form):
    """Форма загрузки новой версии файла документа СЭД."""

    file = forms.FileField(
        label="Выберите обновленный файл",
        required=True,
        widget=forms.ClearableFileInput(attrs={"class": "form-control"}),
    )
    comment = forms.CharField(
        widget=forms.Textarea(attrs={
            "rows": 3,
            "class": "form-control",
            "placeholder": "Что было изменено в данной версии (например, обновлена спецификация цен)...",
        }),
        required=False,
        label="Комментарий к изменениям",
    )
    is_reviewer_edit = forms.BooleanField(
        required=False,
        label="Правка согласующего лица (минорная версия vX.1)",
        help_text="Отметьте, если вы загружаете файл со своими редакторскими пометками.",
    )


class DocFlowCommentForm(forms.ModelForm):
    """Форма добавления сообщения во внутренний чат документа."""

    class Meta:
        model = DocFlowComment
        fields = ["text", "parent"]
        widgets = {
            "text": forms.Textarea(attrs={
                "rows": 3,
                "class": "form-control",
                "placeholder": "Напишите сообщение, вопрос или уточнение коллегам...",
            }),
            "parent": forms.HiddenInput(),
        }


def transliterate_to_code(text: str) -> str:
    """Транслитерирует русский текст в верхнерегистровый латинский символьный код.

    Args:
        text (str): Исходное наименование вида документа на русском языке.

    Returns:
        str: Символьный код латиницей в верхнем регистре с подчеркиваниями (например, 'DOGOVOR_POSTAVKI_MTR').
    """
    translit_map = {
        'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'e',
        'ж': 'zh', 'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm',
        'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u',
        'ф': 'f', 'х': 'kh', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'shch',
        'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
    }
    cleaned_text = text.strip().lower()
    char_list = []
    for ch in cleaned_text:
        if ch in translit_map:
            char_list.append(translit_map[ch])
        elif ch.isalnum():
            char_list.append(ch)
        else:
            char_list.append('_')
    raw_code = "".join(char_list)
    code = re.sub(r'_+', '_', raw_code).strip('_').upper()
    return code or "DOC_TYPE"


class DocFlowDocumentTypeForm(forms.ModelForm):
    """Форма создания и редактирования вида документа СЭД с автогенерацией символьного кода."""

    code = forms.CharField(
        required=False,
        label="Символьный код (латиницей)",
        widget=forms.TextInput(attrs={
            "placeholder": "Генерируется автоматически из наименования...",
            "class": "form-control text-uppercase font-monospace",
            "id": "id_code",
        }),
        help_text="Оставьте пустым для автоматической генерации из названия или задайте свой уникальный код.",
    )

    class Meta:
        model = DocFlowDocumentType
        fields = [
            "name",
            "category",
            "code",
            "description",
            "default_sla_hours",
            "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={
                "placeholder": "Например: Договор поставки МТР / Служебная записка",
                "id": "id_name",
            }),
            "category": forms.Select(attrs={"class": "form-select"}),
            "description": forms.Textarea(attrs={"rows": 3, "placeholder": "Описание регламента и назначения вида документа"}),
            "default_sla_hours": forms.NumberInput(attrs={"min": 1, "placeholder": "24"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        """Инициализация формы вида документа."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)

    def clean_code(self) -> str:
        """Валидирует и при необходимости автоматически генерирует уникальный символьный код."""
        code = self.cleaned_data.get("code", "").strip()
        name = self.cleaned_data.get("name", "").strip()

        if not code and name:
            base_code = transliterate_to_code(name)
            code = base_code
            counter = 1
            qs = DocFlowDocumentType.objects.filter(code=code)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            while qs.exists():
                code = f"{base_code}_{counter}"
                counter += 1
                qs = DocFlowDocumentType.objects.filter(code=code)
                if self.instance and self.instance.pk:
                    qs = qs.exclude(pk=self.instance.pk)
        elif code:
            # Форматируем введенный вручную код
            code = re.sub(r'[^A-Za-z0-9_]', '_', code).strip('_').upper()
            code = re.sub(r'_+', '_', code)

        if not code:
            code = "DOC_TYPE"

        return code


class DocFlowRouteTemplateForm(forms.ModelForm):
    """Форма создания и редактирования шаблона маршрута согласования."""

    class Meta:
        model = DocFlowRouteTemplate
        fields = ["name", "doc_type", "is_default", "description"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "Например, «Маршрут согласования ученического договора»"}),
            "doc_type": forms.Select(attrs={"class": "form-select"}),
            "description": forms.Textarea(attrs={"rows": 3, "placeholder": "Краткое описание регламента маршрута"}),
            "is_default": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        """Инициализация формы с настройкой виджетов."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)


class DocFlowRouteStepTemplateForm(forms.ModelForm):
    """Форма редактирования шага шаблона маршрута."""

    assigned_user = forms.ModelChoiceField(
        queryset=DataBaseUser.objects.filter(is_active=True).order_by("last_name", "first_name"),
        required=False,
        label="Назначенный сотрудник",
        widget=forms.Select(attrs={"class": "form-select"})
    )
    assigned_users = forms.ModelMultipleChoiceField(
        queryset=DataBaseUser.objects.filter(is_active=True).order_by("last_name", "first_name"),
        required=False,
        label="Группа сотрудников (для параллельного)",
        widget=forms.SelectMultiple(attrs={"class": "form-select"})
    )
    assigned_division = forms.ModelChoiceField(
        queryset=Division.objects.all().order_by("name"),
        required=False,
        label="Назначенное подразделение",
        widget=forms.Select(attrs={"class": "form-select"})
    )

    class Meta:
        model = DocFlowRouteStepTemplate
        fields = [
            "step_order",
            "step_name",
            "step_type",
            "assigned_user",
            "assigned_users",
            "assigned_division",
            "sla_hours",
            "allow_reviewer_file_edit",
            "can_rollback_to",
        ]
        widgets = {
            "step_order": forms.NumberInput(attrs={"class": "form-control step-order-field", "min": 1}),
            "step_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Например: Согласование руководителем"}),
            "step_type": forms.Select(attrs={"class": "form-select step-type-select"}),
            "sla_hours": forms.NumberInput(attrs={"class": "form-control", "min": 1, "placeholder": "24"}),
            "allow_reviewer_file_edit": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "can_rollback_to": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        """Инициализация формы этапа."""
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            make_custom_field(field)


DocFlowRouteStepTemplateFormSet = inlineformset_factory(
    parent_model=DocFlowRouteTemplate,
    model=DocFlowRouteStepTemplate,
    form=DocFlowRouteStepTemplateForm,
    extra=0,
    can_delete=True,
    min_num=0,
    validate_min=False,
)

