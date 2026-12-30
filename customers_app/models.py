import datetime
import pathlib
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

from django.apps import apps
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.contrib.auth.models import AbstractUser
from django.db.models import ForeignKey, Q
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django_ckeditor_5.fields import CKEditor5Field

from administration_app.models import TemplateDocument
from contracts_app.templatetags.custom import empty_item
from djangoProject.settings import BASE_DIR
from django.contrib.auth.models import Group, Permission


class Groups(Group):
    class Meta:
        verbose_name = "Группа"
        verbose_name_plural = "Группы"

    def get_data(self):
        permissions = [str(item.name) for item in self.permissions.iterator()]

        return {
            "pk": self.pk,
            "name": self.name,
            "permissions": "; ".join(permissions),
        }


def sync_missing_groups() -> int:
    """Синхронизирует записи между django.contrib.auth.models.Group и customers_app.models.Groups.

    При multi-table inheritance модель Groups ожидает наличие соответствующей
    записи в таблице customers_app_groups (group_ptr_id) для каждой строки auth_group.
    Если группа была создана через стандартную админку Django (/admin/auth/group/)
    или через Group.objects.create(), запись в дочерней таблице отсутствует, из-за чего
    группа исключается при INNER JOIN (Groups.objects.all()) и не отображается в списке /users/group/.
    Данная функция находит все отсутствующие группы и безопасно вставляет указатели наследования.

    Returns:
        int: Количество синхронизированных групп.
    """
    from django.db import connection

    existing_group_ids = set(Groups.objects.values_list("pk", flat=True))
    all_auth_ids = set(Group.objects.values_list("pk", flat=True))
    missing_ids = all_auth_ids - existing_group_ids

    if not missing_ids:
        return 0

    inserted_count = 0
    with connection.cursor() as cursor:
        for gid in missing_ids:
            cursor.execute(
                "INSERT INTO customers_app_groups (group_ptr_id) VALUES (%s)",
                [gid],
            )
            inserted_count += 1
    return inserted_count


@receiver(post_save, sender=Group)
def ensure_customers_group_ptr(sender, instance, created, **kwargs):
    """Гарантирует создание записи в customers_app_groups при создании группы через auth.Group.

    Args:
        sender: Класс модели (django.contrib.auth.models.Group).
        instance: Экземпляр созданной или измененной группы.
        created (bool): Флаг создания новой записи.
    """
    if created:
        from django.db import connection

        if not Groups.objects.filter(pk=instance.pk).exists():
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO customers_app_groups (group_ptr_id) VALUES (%s)",
                    [instance.pk],
                )


class ViewDocumentsPhysical(models.Model):
    class Meta:
        verbose_name = "Вид документа физического лица"
        verbose_name_plural = "Виды документов физических лиц"

    ref_key = models.CharField(
        verbose_name="Уникальный номер", max_length=37, default=""
    )
    codeMVD = models.CharField(verbose_name="Код МВД", max_length=5, default="")
    codePFR = models.CharField(verbose_name="Код ПФР", max_length=5, default="")
    name = models.TextField(verbose_name="Наименование")


class AccessLevel(models.Model):
    """
    Представляет уровень доступа в системе.

    Attributes:
        level (int): Уровень доступа.
        name (str): Имя уровня доступа.
        description (str): Описание уровня доступа.

    Meta:
        verbose_name (str): Имя уровня доступа в единственном числе.
        verbose_name_plural (str): Имя уровня доступа во множественном числе.
    """

    class Meta:
        verbose_name = "Уровень доступа"
        verbose_name_plural = "Уровни доступа"

    level = models.PositiveIntegerField(verbose_name="Уровень доступа", default=0)
    name = models.CharField(verbose_name="", max_length=26, blank=True, default="")
    description = models.TextField(verbose_name="Описание категории", blank=True)

    def __str__(self):
        return self.name


class HarmfulWorkingConditions(models.Model):
    """
    Вредные условия труда
    """

    class Meta:
        verbose_name = "Вредные условия труда"
        verbose_name_plural = "Вредные условия труда"

    ref_key = models.CharField(
        verbose_name="Уникальный номер", max_length=37, default=""
    )
    code = models.CharField(verbose_name="Код", max_length=9, default="")
    name = models.TextField(verbose_name="Наименование")
    frequency_inspection = models.PositiveSmallIntegerField(
        verbose_name="Периодичность осмотров", default=0
    )
    frequency_multiplicity = models.PositiveSmallIntegerField(
        verbose_name="Кратность осмотров", default=0
    )

    def __str__(self):
        return self.code

    def get_data(self):
        return {
            "pk": self.pk,
            "code": self.code,
            "name": self.name,
            "frequency_multiplicity": self.frequency_multiplicity,
            "frequency_inspection": self.frequency_inspection,
        }


class Affiliation(models.Model):
    """
    Модель, представляющая принадлежность к подразделению.

    Поля:
        name (str): Название принадлежности.

    Атрибуты:
        name: (CharField) Имя принадлежности.
    """

    class Meta:
        verbose_name = "Принадлежность к подразделению"
        verbose_name_plural = "Принадлежности к подразделению"

    name = models.CharField(verbose_name="Наименование", max_length=40, help_text="")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        """
        Этот метод возвращает абсолютный URL-адрес для представления «affiliation-list» в приложении
        «customers_app».

        :return: Абсолютный URL-адрес представления «список принадлежности».
        """
        return reverse("customers_app:affiliation-list")


class StaffCategory(models.Model):
    """Справочник категорий персонала для группировки сотрудников в отчётах (АУП, ИТП, ЧЛЭ, Прочий персонал)."""

    class Meta:
        verbose_name = "Категория персонала"
        verbose_name_plural = "Категории персонала"
        ordering = ["sort_order", "name"]

    name = models.CharField(verbose_name="Полное наименование", max_length=150)
    short_name = models.CharField(verbose_name="Краткое обозначение", max_length=30, unique=True)
    sort_order = models.PositiveSmallIntegerField(verbose_name="Порядок", default=100)
    is_active = models.BooleanField(verbose_name="Активна", default=True)

    def __str__(self) -> str:
        return self.short_name or self.name


class Job(models.Model):
    """
    Класс должностей
    """

    job_type = [
        ("0", "Общий состав"),
        ("1", "Летный состав"),
        ("2", "Инженерный состав"),
        ("3", "Транспортный отдел"),
    ]

    class Meta:
        verbose_name = "Должность"
        verbose_name_plural = "Должности"

    ref_key = models.CharField(
        verbose_name="Уникальный номер", max_length=37, default="", blank=True
    )
    code = models.CharField(
        verbose_name="Код должности", max_length=5, help_text="", default="", blank=True
    )
    name = models.CharField(verbose_name="Должность", max_length=200, help_text="")
    type_of_job = models.CharField(
        verbose_name="Принадлежность",
        choices=job_type,
        null=True,
        blank=True,
        max_length=18,
    )
    division_affiliation = models.ForeignKey(
        Affiliation,
        verbose_name="Принадлежность",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    staff_category = models.ForeignKey(
        StaffCategory,
        verbose_name="Категория персонала (по умолчанию)",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="jobs",
    )
    date_entry = models.DateField(
        verbose_name="Дата ввода", auto_now_add=True, null=True
    )
    date_exclusions = models.DateField(
        verbose_name="Дата исключения", auto_now_add=True, null=True
    )
    excluded_standard_spelling = models.BooleanField(
        verbose_name="Исключена из штатного расписания", default=True
    )
    employment_function = models.CharField(
        verbose_name="Трудовая функция", max_length=37, default="", blank=True
    )
    harmful = models.ManyToManyField(
        HarmfulWorkingConditions, verbose_name="Вредные условия труда", blank=True
    )
    right_to_approval = models.BooleanField(
        verbose_name="Имеет право на согласование", default=False
    )
    group = models.ManyToManyField(
        Groups, verbose_name="Группы должности", blank=True
    )

    def __str__(self):
        return f"{self.name}"

    def get_title(self):
        return f"{self.name}"

    def get_data(self):
        return {
            "pk": self.pk,
            "code": self.code,
            "name": self.name,
            "type_of_job": self.get_type_of_job_display(),
            "harmful": "",  # if not self.parent_category else str(self.parent_category),
        }


class Category(models.Model):
    """Класс Category является родительским классом для таких классов как MainMenu,

    Основное применение - задает общие характеристики дочерним классам

    Attributes
    ----------
    parent_category : ForeignKey
        внешний ключ на себя, служит для организации подкатегорий объекта
    name : str
        содержит название категории
    description : str
        содержит описание категории
    access : ForeignKey
        внешний ключ на модель AccessLevel, служит для определения категории доступа

    Methods
    -------
    __str__(self)
        используется для представления отдельных записей на сайте администрирования
        (и в любом другом месте, где нужно обратиться к экземпляру модели).
    """

    class Meta:
        abstract = True

    """
        Соответствие полей со справочником из 1С:

        ref_key = Ref_Key
        parent_category = Parent_Key; если = "00000000-0000-0000-0000-000000000000" значит нет родительской категории
        code = Code
        name = Description
        history = ДатаСоздания
        okved = КодОКВЭД2
        active = Расформировано

        URL API:
        http://192.168.10.11/hrmnew/odata/standard.odata/Catalog_ПодразделенияОрганизаций?$format=application/json;odata=nometadata

        Десериализация:
        for item in range(0, len(data['value'])):
            if data['value'][item]['DeletionMark'] == False:
                print(data['value'][item])
    """

    ref_key = models.CharField(
        verbose_name="Уникальный номер", max_length=37, default="", help_text=""
    )
    parent_category = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True
    )
    code = models.CharField(
        verbose_name="Код подразделения", max_length=10, default="", help_text=""
    )
    name = models.CharField(
        verbose_name="Название категории", max_length=128, default=""
    )
    description = models.TextField(verbose_name="Описание категории", blank=True)
    history = models.DateField(
        verbose_name="Дата создания", auto_created=True, null=True
    )
    okved = models.CharField(
        verbose_name="Код ОКВЭД2", max_length=8, default="", help_text="", blank=True
    )
    active = models.BooleanField(verbose_name="Активность", default=True)

    def __str__(self):
        return self.name


class Division(Category):
    """
    Класс Division - содержит подразделения компании
    """

    type_of = [("0", "Общий"), ("1", "НО"), ("2", "Кадры"), ("3", "Бухгалтерия")]

    class Meta:
        verbose_name = "Подразделение"
        verbose_name_plural = "Подразделения организации"
        ordering = ["code"]  # сортировка по полю name

    type_of_role = models.CharField(
        verbose_name="Роль подразделения",
        choices=type_of,
        null=True,
        blank=True,
        max_length=11,
    )
    destination_point = models.BooleanField(
        verbose_name="Используется как место назначения", default=False
    )
    address = models.CharField(
        verbose_name="Адрес", max_length=250, default="", blank=True
    )
    tariff_group_code = models.CharField(
        verbose_name="Код группировки (отчёты)",
        max_length=20,
        default="",
        blank=True,
        db_index=True,
        help_text="Формат X.XX.XX.XX (до 4 уровней). По умолчанию равен коду 1С; при ручной настройке не перезаписывается синхронизацией.",
    )
    is_manual_group_code = models.BooleanField(
        verbose_name="Ручная группировка",
        default=False,
    )

    def __init__(self, *args, **kwargs):
        super(Division, self).__init__(*args, **kwargs)

    def __str__(self):
        return self.name if self.active else f"{self.name} (расформировано)"

    def get_title(self):
        return self.name if self.active else f"{self.name} (расформировано)"

    def get_data(self):
        return {
            "pk": self.pk,
            "code": self.code,
            "name": self.name,
            "parent_category": ""
            if not self.parent_category
            else str(self.parent_category),
        }


class Citizenships(models.Model):
    """
    Класс Citizenship - содержит гражданство пользователя
    """

    class Meta:
        verbose_name = "Гражданство пользователя"
        verbose_name_plural = "Гражданства пользователей"

    city = models.CharField(verbose_name="Страна", max_length=50)

    def __str__(self):
        return self.city


class IdentityDocuments(models.Model):
    """
    Класс IdentityDocuments - содержит документы пользователя
    """

    class Meta:
        verbose_name = "Паспорт пользователя"
        verbose_name_plural = "Паспорта пользователей"

    ref_key = models.CharField(
        verbose_name="Уникальный номер", max_length=37, default=""
    )
    series = models.CharField(verbose_name="Серия", max_length=5, default="")
    number = models.CharField(verbose_name="Номер", max_length=6, default="")
    issued_by_whom = models.CharField(
        verbose_name="Кем выдан", max_length=250, default=""
    )
    date_of_issue = models.DateField(verbose_name="Дата выдачи", null=True)
    division_code = models.CharField(
        verbose_name="Код подразделения", max_length=7, default=""
    )

    def __str__(self):
        return f"{self.series} {self.number}, {self.issued_by_whom}, {self.date_of_issue.strftime('%d.%m.%Y')}, {self.division_code}"


class DataBaseUserProfile(models.Model):
    class Meta:
        verbose_name = "Профиль пользователя"
        verbose_name_plural = "Профили пользователей"

    ref_key = models.CharField(
        verbose_name="Уникальный номер", max_length=37, default=""
    )
    citizenship = models.ForeignKey(
        Citizenships,
        verbose_name="Гражданство",
        blank=True,
        on_delete=models.SET_NULL,
        null=True,
    )
    passport = models.OneToOneField(
        IdentityDocuments,
        verbose_name="Паспорт",
        blank=True,
        on_delete=models.SET_NULL,
        null=True,
    )
    snils = models.CharField(
        verbose_name="СНИЛС", max_length=14, blank=True, default=""
    )
    oms = models.CharField(
        verbose_name="Полис ОМС", max_length=24, blank=True, default=""
    )
    inn = models.CharField(verbose_name="ИНН", max_length=12, blank=True, default="")


def get_time(text):
    """
    Преобразует строковое представление времени в формате «ЧЧ:ММ:СС» в объект времени Python.
    :param text: Строка, представляющая время в формате "ЧЧ:ММ:СС"
    :return: Объект времени, представляющий время ввода
    """
    return datetime.datetime.strptime(text, "%H:%M:%S").time()


class DataBaseUserWorkProfile(models.Model):
    """
    Модель рабочего профиля пользователя
    """

    class Meta:
        verbose_name = "Рабочий профиль пользователя"
        verbose_name_plural = "Рабочие профили пользователей"

    ref_key = models.CharField(
        verbose_name="Уникальный номер", max_length=37, default=""
    )
    date_of_employment = models.DateField(
        verbose_name="Дата приема на работу", blank=True, null=True
    )
    date_of_dismissal = models.DateField(
        verbose_name="Дата увольнения", blank=True, null=True
    )
    seniority_start_date = models.DateField(
        verbose_name="Дата начала стажа (для приказов)",
        blank=True,
        null=True,
        help_text="Если указана вручную, используется при расчете стажа в приказах и не перезаписывается из 1С.",
    )
    internal_phone = models.CharField(
        verbose_name="Внутренний номер телефона",
        max_length=3,
        help_text="",
        blank=True,
        default="",
    )
    job = models.ForeignKey(
        Job,
        verbose_name="Должность",
        on_delete=models.SET_NULL,
        null=True,
        help_text="",
        blank=True,
    )
    divisions = models.ForeignKey(
        Division,
        verbose_name="Подразделение",
        on_delete=models.SET_NULL,
        null=True,
        help_text="",
        blank=True,
    )
    work_email_password = models.CharField(
        verbose_name="Пароль от корпоративной почты",
        max_length=50,
        blank=True,
        default="",
    )
    work_application_password = models.CharField(
        verbose_name="Пароль приложения от корпоративной почты",
        max_length=100,
        blank=True,
        default="",
    )
    personal_work_schedule_start = models.TimeField(
        verbose_name="Начало рабочего времени", default=get_time("9:30:00")
    )
    personal_work_schedule_end = models.TimeField(
        verbose_name="Окончание рабочего времени", default=get_time("18:00:00")
    )
    staff_category = models.ForeignKey(
        StaffCategory,
        verbose_name="Категория персонала (индивидуально)",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="work_profiles",
    )


class Apartments(models.Model):
    class Meta:
        verbose_name = "Квартира"
        verbose_name_plural = "Квартиры"

    title = models.CharField(
        verbose_name="Наименование", max_length=200, default="", blank=True
    )
    place = models.ForeignKey('hrdepartment_app.PlaceProductionActivity', on_delete=models.CASCADE)
    address = models.CharField(
        verbose_name="Адрес", max_length=250, default="", blank=True
    )
    contracts = models.ForeignKey(
        'contracts_app.Contract',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name='Договор',
        limit_choices_to={'parent_category__isnull': True, 'type_of_contract__type_contract': 'Аренда квартир'}
    )
    validity_period = models.DateField(verbose_name="Срок действия", null=True, blank=True)
    beds_number = models.IntegerField(verbose_name="Количество мест", default=0)
    type_description = models.CharField(verbose_name="Описание", max_length=250, default="", blank=True)

    occupied_beds = models.IntegerField(
        verbose_name="Занято мест",
        default=0
    )

    def get_available_beds(self, date_start, date_end, exclude_process=None):
        """
        Возвращает количество доступных мест на период
        exclude_process: Исключить бронирование конкретного процесса (для редактирования)
        """
        bookings_query = Q(
            is_active=True,
            date_start__lt=date_end,
            date_end__gt=date_start
        )

        # Исключаем собственное бронирование при проверке
        if exclude_process:
            bookings_query = bookings_query & ~Q(process=exclude_process)

        overlapping_bookings = self.bookings.filter(bookings_query)
        occupied = overlapping_bookings.count()
        return max(0, self.beds_number - occupied)

    def get_busy_periods(self, date_start, date_end, exclude_process=None):
        """
        Возвращает список периодов, когда квартира занята внутри запрашиваемого диапазона.
        Используется для отображения пользователю причин недоступности.
        """
        query = Q(
            is_active=True,
            date_start__lt=date_end,
            date_end__gt=date_start
        )
        if exclude_process:
            query = query & ~Q(process=exclude_process)

        busy = []
        for b in self.bookings.filter(query):
            start = max(b.date_start, date_start)
            end = min(b.date_end, date_end)
            if start < end:
                busy.append({'start': start, 'end': end})
        return busy

    def is_available(self, date_start, date_end, exclude_process=None):
        """Проверка доступности (с исключением текущего процесса при редактировании)"""
        return self.get_available_beds(date_start, date_end, exclude_process) > 0

    def clean(self):
        """Проверка корректности occupied_beds при сохранении через форму или админку"""
        if self.occupied_beds < 0:
            raise ValidationError("Занято мест не может быть меньше 0.")
        if self.occupied_beds > self.beds_number:
            raise ValidationError("Занято мест не может превышать общее количество мест.")

    def save(self, *args, **kwargs):
        self.full_clean()  # вызывает clean()
        super().save(*args, **kwargs)

    def increase_occupied(self, amount=1):
        """Увеличивает занятое количество мест на `amount` (по умолчанию 1)"""
        if amount <= 0:
            raise ValueError("Amount must be positive.")
        new_value = self.occupied_beds + amount
        if new_value > self.beds_number:
            raise ValueError(f"Нельзя занять больше {self.beds_number} мест. Текущее: {self.occupied_beds}.")
        self.occupied_beds = new_value
        self.save(update_fields=['occupied_beds'])

    def decrease_occupied(self, amount=1):
        """Уменьшает занятое количество мест на `amount` (по умолчанию 1)"""
        if amount <= 0:
            raise ValueError("Amount must be positive.")
        new_value = self.occupied_beds - amount
        if new_value < 0:
            raise ValueError("Занято мест не может быть меньше 0.")
        self.occupied_beds = new_value
        self.save(update_fields=['occupied_beds'])

    def __str__(self):
        if self.title:
            return self.title
        else:
            return f"{self.place} {self.address}"


class ApartmentBooking(models.Model):
    """
        Бронирование места в квартире
    """

    class Meta:
        verbose_name = "Бронирование квартиры"
        verbose_name_plural = "Бронирования квартир"
        ordering = ['date_start']

    apartment = models.ForeignKey(
        'Apartments',
        on_delete=models.CASCADE,
        verbose_name="Квартира",
        related_name='bookings'
    )
    process = models.OneToOneField(  # ВАЖНО: OneToOneField, не ForeignKey!
        'hrdepartment_app.ApprovalOficialMemoProcess',
        verbose_name="Бизнес-процесс",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="apartment_booking"  # Это позволяет process.apartment_booking
    )
    date_start = models.DateField(verbose_name="Дата начала")
    date_end = models.DateField(verbose_name="Дата окончания")
    date_created = models.DateTimeField(verbose_name="Дата создания", default=timezone.now)
    is_active = models.BooleanField(verbose_name="Активно", default=True)

    def __str__(self):
        return f"{self.apartment} ({self.date_start} - {self.date_end})"

    def clean(self):
        """Проверка на пересечение дат для этой квартиры (исключая собственное бронирование)"""
        if self.pk:  # При обновлении
            overlapping = ApartmentBooking.objects.filter(
                apartment=self.apartment,
                is_active=True,
                date_start__lt=self.date_end,
                date_end__gt=self.date_start
            ).exclude(pk=self.pk)
        else:  # При создании
            overlapping = ApartmentBooking.objects.filter(
                apartment=self.apartment,
                is_active=True,
                date_start__lt=self.date_end,
                date_end__gt=self.date_start
            )

        if overlapping.exists():
            raise ValidationError("На выбранный период в этой квартире нет свободных мест.")


def get_biometric_consent_upload_path(instance, filename):
    """
    Генерирует путь для сохранения файла скана согласия:
    media/docs/BC/YYYY/MM/DD/<UUID>.<ext>

    Args:
        instance: Экземпляр модели, содержащий FileField.
        filename (str): Оригинальное имя файла.

    Returns:
        str: Относительный путь для сохранения файла.
    """
    # Извлекаем расширение с помощью pathlib — более надёжно
    ext = pathlib.Path(filename).suffix.lower()

    # Генерируем уникальное имя
    unique_name = f"{uuid.uuid4().hex}{ext}"

    # Определяем дату: из поля или текущая
    upload_date = instance.consent_date or timezone.now().date()
    if isinstance(upload_date, datetime.datetime):
        upload_date = upload_date.date()

    date_path = upload_date.strftime("%Y/%m/%d")

    return f"docs/BC/{date_path}/{unique_name}"


class ConsentType(models.Model):
    """
    Тип согласия на обработку биометрических данных
    """

    class Meta:
        verbose_name = "Тип согласия"
        verbose_name_plural = "Типы согласий"
        ordering = ['name']
        indexes = [
            models.Index(fields=['code', 'is_active']),
        ]

    # Основная информация
    name = models.CharField(
        verbose_name="Наименование типа согласия",
        max_length=200,
        help_text="Например: Стандартное согласие, Расширенное согласие и т.д."
    )
    code = models.SlugField(
        verbose_name="Кодовое обозначение",
        max_length=50,
        unique=True,
        help_text="Уникальный код типа согласия (например: standard, extended)"
    )

    # Связь с шаблоном документа
    template = models.ForeignKey(
        'administration_app.TemplateDocument',
        verbose_name="Шаблон документа",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='consent_types',
        help_text="Шаблон согласия для этого типа"
    )

    # Описание
    description = models.TextField(
        verbose_name="Описание",
        blank=True,
        help_text="Описание типа согласия"
    )

    # Статус
    is_active = models.BooleanField(
        verbose_name="Активен",
        default=True,
        help_text="Отметьте, если этот тип согласия используется"
    )
    requires_signer = models.BooleanField(
        verbose_name="Требуется подписант от работодателя",
        default=False,
        help_text="Включите для договоров и соглашений, подписываемых директором или представителем по доверенности."
    )
    number_prefix = models.CharField(
        verbose_name="Префикс нумерации",
        max_length=12,
        default="БС",
        help_text="Префикс номера документа (например: БС, ПД, СКИ, ОКТ, ВУ, ДМО)."
    )
    is_required_on_hire = models.BooleanField(
        verbose_name="Входит в пакет при приёме на работу",
        default=True,
        help_text="Отметьте, чтобы документ автоматически выбирался при формировании пакета при приёме."
    )

    # Сортировка
    sort_order = models.PositiveIntegerField(
        verbose_name="Порядок сортировки",
        default=0,
        help_text="Чем меньше число, тем выше в списке"
    )

    # Автоматические поля
    created_at = models.DateTimeField(
        verbose_name="Дата создания",
        auto_now_add=True
    )
    updated_at = models.DateTimeField(
        verbose_name="Дата обновления",
        auto_now=True
    )
    created_by = models.ForeignKey(
        'DataBaseUser',
        verbose_name="Кто создал",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_consent_types'
    )

    def __str__(self):
        return self.name

    # def get_active_template(self):
    #     """
    #     Получить актуальный шаблон документа для этого типа согласия
    #     """
    #     if self.template:
    #         return TemplateDocument.get_active_template(self.template.unique_code)
    #     return None

    def save(self, *args, **kwargs):
        # Автоматическая генерация code из name, если не указан
        if not self.code and self.name:
            from django.utils.text import slugify
            self.code = slugify(self.name)
        super().save(*args, **kwargs)


class DocumentSigner(models.Model):
    """Подписант кадровых документов и договоров со стороны работодателя.

    Позволяет централизованно хранить реквизиты директора и уполномоченных
    заместителей без дублирования шаблонов Word. Если подписант действует не по
    Уставу (``acts_by_charter=False``), при оформлении документа обязательно
    выбирается одна или несколько доверенностей из реестра ``PowerOfAttorney``.
    """

    class Meta:
        verbose_name = "Подписант от работодателя"
        verbose_name_plural = "Подписанты от работодателя"
        ordering = ["-is_default", "sort_order", "short_name"]

    employee = models.ForeignKey(
        "DataBaseUser",
        verbose_name="Сотрудник (подписант)",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="signer_profiles",
        help_text="Привязка к сотруднику портала для автоматического подбора его доверенностей.",
    )
    full_name_genitive = models.CharField(
        verbose_name="ФИО в родительном падеже",
        max_length=255,
        help_text="Например: Бархотова Виктора Сергеевича / Шмакова Дмитрия Александровича.",
    )
    short_name = models.CharField(
        verbose_name="Краткое ФИО (для блока подписей)",
        max_length=100,
        help_text="Например: В.С. Бархотов / Д.А. Шмаков.",
    )
    position_genitive = models.CharField(
        verbose_name="Должность в родительном падеже",
        max_length=255,
        help_text="Например: генерального директора / первого заместителя генерального директора-исполнительного директора.",
    )
    acts_by_charter = models.BooleanField(
        verbose_name="Действует на основании Устава",
        default=False,
        help_text="Если отмечено, доверенность не требуется (для Генерального директора).",
    )
    is_default = models.BooleanField(
        verbose_name="Подписант по умолчанию",
        default=False,
        help_text="Автоматически подставляется в формах оформления документов.",
    )
    is_active = models.BooleanField(
        verbose_name="Активен",
        default=True,
    )
    sort_order = models.PositiveIntegerField(
        verbose_name="Порядок сортировки",
        default=0,
    )

    def __str__(self) -> str:
        """Возвращает читаемое представление подписанта с основанием полномочий."""
        basis = "Устав" if self.acts_by_charter else "по доверенности"
        return f"{self.short_name} ({basis})"

    def format_acting_basis(self, powers_of_attorney=None) -> str:
        """Формирует юридическую формулировку основания полномочий для шаблонов Word.

        Args:
            powers_of_attorney: Итерируемая коллекция или QuerySet объектов
                ``hrdepartment_app.models.PowerOfAttorney``.

        Returns:
            str: Строка основания («Устава» или «Доверенности <номера> от <дата>г.»).
        """
        if self.acts_by_charter:
            return "Устава"

        poas = list(powers_of_attorney) if powers_of_attorney is not None else []
        if not poas:
            return "Доверенности"

        # Сортируем по дате выдачи и номеру по возрастанию для предсказуемого порядка
        poas.sort(key=lambda p: (p.issue_date or datetime.date.min, str(p.number or "").strip()))

        # Группируем доверенности по дате выдачи, чтобы номера одной даты выводились через запятую
        grouped_by_date = {}
        for poa in poas:
            date_key = poa.issue_date.strftime("%d.%m.%Y") if poa.issue_date else ""
            grouped_by_date.setdefault(date_key, []).append(str(poa.number).strip())

        if len(grouped_by_date) == 1:
            date_str, numbers = next(iter(grouped_by_date.items()))
            numbers_joined = ", ".join(numbers)
            if date_str:
                return f"Доверенности {numbers_joined} от {date_str}г."
            return f"Доверенности {numbers_joined}"

        parts = []
        for date_str, numbers in grouped_by_date.items():
            numbers_joined = ", ".join(numbers)
            if date_str:
                parts.append(f"{numbers_joined} от {date_str}г.")
            else:
                parts.append(numbers_joined)
        return "Доверенностей " + ", ".join(parts)


class BiometricConsent(models.Model):
    """
    Согласия и кадровые документы сотрудника при приёме на работу
    (биометрия, ПД, КИ, коммерческая тайна, воинский учёт, мат. ответственность).
    """

    class Meta:
        verbose_name = "Документ / согласие сотрудника"
        verbose_name_plural = "Согласия и документы при приёме"
        ordering = ['-consent_date']
        constraints = [
            models.UniqueConstraint(fields=['consent_number'], name='unique_consent_number')
        ]
        indexes = [
            # Ускоряет поиск last_consent__endswith
            models.Index(fields=['consent_number']),
        ]

    # Связь с сотрудником (привязка к пользователю)
    employee = models.ForeignKey(
        'DataBaseUser',
        verbose_name="Сотрудник",
        on_delete=models.CASCADE,
        related_name='biometric_consents',
        help_text="Сотрудник, давший согласие"
    )

    # НОВОЕ ПОЛЕ: Тип согласия
    consent_type = models.ForeignKey(
        'ConsentType',
        verbose_name="Тип согласия",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='biometric_consents',
        help_text="Тип согласия на обработку биометрии"
    )

    # Основные реквизиты документа
    consent_number = models.CharField(
        verbose_name="Номер согласия",
        max_length=50,
        unique=True,
        help_text="Уникальный номер документа"
    )
    consent_date = models.DateField(
        verbose_name="Дата подписания",
        help_text="Дата, когда подписано согласие"
    )

    # Данные сотрудника на момент подписания
    employee_full_name = models.CharField(
        verbose_name="ФИО сотрудника",
        max_length=150,
        help_text="ФИО на момент подписания согласия"
    )
    employee_position = models.CharField(
        verbose_name="Должность",
        max_length=200,
        blank=True,
        help_text="Должность на момент подписания"
    )

    # Подписант от работодателя и доверенности (для договоров и соглашений)
    signer = models.ForeignKey(
        "DocumentSigner",
        verbose_name="Подписант от работодателя",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="signed_consents",
        help_text="Директор или первый заместитель, подписывающий договор/соглашение.",
    )
    powers_of_attorney = models.ManyToManyField(
        "hrdepartment_app.PowerOfAttorney",
        verbose_name="Доверенности подписанта",
        blank=True,
        related_name="signed_consents",
        help_text="Доверенность или несколько доверенностей, на основании которых действует подписант.",
    )
    employment_contract_number = models.CharField(
        verbose_name="Номер трудового договора",
        max_length=50,
        blank=True,
        default="",
        help_text="Если не указан — подставляется из карточки сотрудника.",
    )
    employment_contract_date = models.DateField(
        verbose_name="Дата трудового договора",
        null=True,
        blank=True,
        help_text="Если не указана — подставляется из карточки сотрудника или даты документа.",
    )

    # Комментарий
    comment = models.TextField(
        verbose_name="Комментарий",
        blank=True,
        help_text="Дополнительная информация"
    )

    # Скан документа с подписью
    scanned_copy = models.FileField(
        verbose_name="Скан документа с подписью",
        upload_to=get_biometric_consent_upload_path,
        blank=True,
        null=True,
        validators=[FileExtensionValidator(allowed_extensions=['pdf', 'jpg', 'jpeg', 'png'])],
        help_text="Загрузите скан подписанного документа (PDF, JPG, PNG)"
    )

    # Автоматические поля
    created_at = models.DateTimeField(
        verbose_name="Дата создания записи",
        auto_now_add=True
    )
    updated_at = models.DateTimeField(
        verbose_name="Дата обновления",
        auto_now=True
    )
    created_by = models.ForeignKey(
        'DataBaseUser',
        verbose_name="Кто создал запись",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_consents'
    )

    # Статус (если нужно отслеживать отзывы)
    is_active = models.BooleanField(
        verbose_name="Действует",
        default=True,
        help_text="Отметьте, если согласие не отозвано"
    )
    revocation_date = models.DateField(
        verbose_name="Дата отзыва",
        null=True,
        blank=True,
        help_text="Дата, когда сотрудник отозвал согласие"
    )

    def save(self, *args, **kwargs):
        # Автоматически подставляем ФИО и должность из профиля сотрудника
        if not self.pk and not self.employee_full_name:
            self.employee_full_name = self.employee.get_title()

        if not self.employee_position and self.employee.user_work_profile:
            if self.employee.user_work_profile.job:
                self.employee_position = str(self.employee.user_work_profile.job)

        super().save(*args, **kwargs)

    def __str__(self):
        return f"Согласие №{self.consent_number} от {self.consent_date} - {self.employee_full_name}"


class RoleType(models.TextChoices):
    COMMON = "0", "Общий"
    NO = "1", "Наземное обеспечение"
    HR = "2", "Отдел кадров"
    ACCOUNTING = "3", "Бухгалтерия"


class DataBaseUser(AbstractUser):
    """
    Класс DataBaseUser - модель пользователя
    """

    class Meta:
        verbose_name = "Пользователь"
        verbose_name_plural = "Пользователи"
        ordering = ["last_name"]
        indexes = [models.Index(fields=['title'])]

    type_of = [
        ("natural_person", "физическое лицо"),
        ("staff_member", "штатный сотрудник"),
        ("freelancer", "внештатный сотрудник"),
    ]

    type_of_gender = [("male", "мужской"), ("female", "женский")]

    type_of_role = models.CharField(
        verbose_name="Роль подразделения",
        max_length=1,  # максимум 1 символ
        choices=RoleType.choices,
        null=True,
        blank=True,
    )

    ref_key = models.CharField(
        verbose_name="Уникальный номер", max_length=37, default=""
    )
    title = models.CharField(
        verbose_name="Наименование", max_length=200, default="", blank=True
    )
    person_ref_key = models.CharField(
        verbose_name="Уникальный номер физ лица", max_length=37, default=""
    )
    service_number = models.CharField(
        verbose_name="Табельный номер", max_length=10, default="", blank=True
    )
    surname = models.CharField(
        verbose_name="Отчество", max_length=40, blank=True, default="", help_text=""
    )
    avatar = models.ImageField(upload_to="users_avatars", blank=True, help_text="")
    birthday = models.DateField(
        verbose_name="День рождения", blank=True, null=True, help_text=""
    )

    user_access = models.ForeignKey(
        AccessLevel,
        verbose_name="Права доступа",
        help_text="",
        blank=True,
        on_delete=models.SET_NULL,
        null=True,
    )
    address = models.TextField(verbose_name="Адрес", null=True, blank=True)
    type_users = models.CharField(
        verbose_name="Тип пользователя",
        max_length=40,
        choices=type_of,
        help_text="",
        blank=True,
        default="",
    )
    personal_phone = models.CharField(
        verbose_name="Личный номер телефона",
        max_length=15,
        help_text="",
        blank=True,
        default="",
    )
    gender = models.CharField(
        verbose_name="Пол",
        max_length=7,
        blank=True,
        choices=type_of_gender,
        help_text="",
        default="",
    )
    user_profile = models.OneToOneField(
        DataBaseUserProfile,
        verbose_name="Личный профиль пользователя",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    user_work_profile = models.OneToOneField(
        DataBaseUserWorkProfile,
        verbose_name="Рабочий профиль пользователя",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    passphrase = models.CharField(
        verbose_name="Парольная фраза", max_length=256, default="", blank=True
    )
    telegram_id = models.CharField(
        verbose_name="Telegram ID", max_length=20, blank=True
    )
    max_id = models.CharField(
        verbose_name="MAX ID", max_length=32, default="", blank=True
    )
    is_ppa = models.BooleanField(default=False, verbose_name="МПД")
    updated_at = models.DateTimeField(auto_now=True)
    employment_contract = models.CharField(
        verbose_name="Номер трудового договора", max_length=15, default="", blank=True
    )
    employment_contract_date = models.DateField(
        verbose_name="Дата трудового договора", blank=True, null=True
    )
    personal_groups = models.ManyToManyField(
        Group,
        verbose_name="Персональные группы доступа",
        blank=True,
        related_name="personal_group_users",
        help_text="Индивидуальные дополнительные группы доступа сотрудника (не сбрасываются при синхронизации по должности).",
    )
    maintenance_staff_certificate = models.CharField(
        verbose_name="Свидетельство специалиста по ТО ВС",
        max_length=100,
        blank=True,
        default="",
        help_text="Номер бессрочного свидетельства специалиста по техническому обслуживанию ВС (например, III. № 0184728).",
    )
    allowed_aircraft_types = models.ManyToManyField(
        "contracts_app.TypeProperty",
        verbose_name="Типы ВС по свидетельству специалиста",
        blank=True,
        related_name="certifying_staff_users",
        help_text="Типы воздушных судов, указанные в свидетельстве специалиста по ТО ВС.",
    )
    onboarding_completed = models.BooleanField(
        verbose_name="Ознакомительная экскурсия пройдена",
        default=False,
        help_text="Отметка о прохождении или пропуске ознакомительной экскурсии по корпоративному порталу.",
    )
    onboarding_completed_at = models.DateTimeField(
        verbose_name="Дата прохождения экскурсии",
        null=True,
        blank=True,
        help_text="Дата и время завершения ознакомительной экскурсии по порталу.",
    )

    def save(self, *args, **kwargs):
        """
        Автоматически генерирует поле `title` из непустых частей ФИО.
        Упорядочивание: last_name first_name surname.
        Если все части пустые — валидация запрещает сохранение.
        """
        name_parts = [
            self.last_name or '',
            self.first_name or '',
            self.surname or ''
        ]
        new_title = ' '.join(filter(None, name_parts)).strip()

        if not new_title:
            raise ValidationError("Необходимо указать хотя бы одно имя (фамилию, имя или отчество).")

        self.title = new_title
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title

    def get_title(self):
        """
        Возвращает наименование пользователя
        :return:
        """
        return self.title

    def get_data(self):
        """
        Возврат пользовательских данных в формате словаря.

        :return: Dictionary containing the following keys:
            - 'pk': The primary key of the user.
            - 'number': The service number of the user.
            - 'person': ФИО пользователя.
            - 'division': Подразделение пользователя, если оно присутствует, или пустая строка.
            - 'job': Должность пользователя, если она присутствует, или пустая строка.
            - 'phone': Внутренний номер телефона пользователя, если он есть, или пустая строка.
            - 'email': Электронный адрес пользователя.
            - 'password': Пароль рабочей электронной почты пользователя, если он есть, или пустая строка.
            - 'telegram_id': Telegram ID пользователя.

        """
        return {
            "pk": self.pk,
            "number": self.service_number,
            "person": self.title,
            "division": str(self.user_work_profile.divisions)
            if self.user_work_profile
            else "",
            "job": str(self.user_work_profile.job) if self.user_work_profile else "",
            "phone": str(self.user_work_profile.internal_phone)
            if self.user_work_profile
            else "",
            "email": self.email,
            "password": str(self.user_work_profile.work_email_password)
            if self.user_work_profile
            else "",
            "telegram_id": str(self.telegram_id),
            "rules": self.user_access.name if self.user_access else "",
        }

    def get_absolute_url(self):
        return reverse("customers_app:staff_list")

    def get_staff_category(self):
        """Возвращает категорию персонала: индивидуальную из рабочего профиля или по умолчанию от должности."""
        wp = getattr(self, "user_work_profile", None)
        if wp:
            if wp.staff_category_id:
                return wp.staff_category
            if wp.job_id and wp.job and wp.job.staff_category_id:
                return wp.job.staff_category
        return None


def rename(file_name, path_name, instance, pfx):
    """

    :param file_name: The name of the file being renamed.
    :param path_name: The directory path where the file is located.
    :param instance: The instance of the model where the file is being renamed.
    :param pfx: The prefix for the renamed file.
    :return: None

    """
    try:
        if instance.avatar:
            # Получаем расширение файла
            ext = file_name.split(".")[-1]
            # Формируем уникальное окончание файла. Длинна в 7 символов. В окончании номер записи: рк, спереди дополняющие нули
            filename = f"{instance.username}.{ext}"
            if file_name:
                try:
                    pathlib.Path.rename(
                        pathlib.Path.joinpath(BASE_DIR, "media", path_name, file_name),
                        pathlib.Path.joinpath(BASE_DIR, "media", path_name, filename),
                    )
                except Exception as _ex0:
                    print(_ex0)
            instance.avatar = f"users_avatars/{filename}"
            if file_name != filename:
                instance.save()

    except Exception as _ex:
        print(_ex)


@receiver(post_save, sender=DataBaseUser)
def change_filename(sender, instance, **kwargs):
    """
    :param sender: Объект отправителя.
    :param instance: Сохраняемый объект экземпляра.
    :param kwargs: Дополнительные аргументы ключевого слова, если таковые имеются.
    :return: None

    Этот метод представляет собой приемник сигнала, который запускается после сохранения объекта `DataBaseUser`.
    Он выполняет следующие действия:
    1. Создает новый заголовок, используя значения полей `last_name`, `first_name` и `surname` объекта `instance`.
    2. Проверяет, отличается ли поле «заголовок» «экземпляра» от созданного нового заголовка.
        - Если отличается, обновляет поле «заголовок» «экземпляра» новым заголовком и сохраняет экземпляр.
        - Если не отличается, никаких действий не предпринимается.
    3. Попытки получить имя сохраненного файла из поля «аватар» объекта «экземпляр».
    4. Попытки получить путь к сохраненному файлу из поля «аватар» объекта «экземпляр».
    5. Вызывает функцию «переименовать» с полученным именем файла, путем, «экземпляром» и пустой строкой в качестве параметров.

    """
    # new_title = f"{empty_item(instance.last_name)} {empty_item(instance.first_name)} {empty_item(instance.surname)}"
    # if instance.title != new_title:
    #     instance.title = new_title
    #     instance.save()
    try:
        # Получаем имя сохраненного файла
        file_name = pathlib.Path(instance.avatar.name).name
        # Получаем путь к файлу
        path_name = pathlib.Path(instance.avatar.name).parent
        rename(file_name, path_name, instance, "")

    except Exception as _ex:
        print(_ex)


class UserStats(models.Model):
    user = models.ForeignKey(DataBaseUser, on_delete=models.CASCADE, related_name='stats')
    score = models.IntegerField(default=0)
    level = models.IntegerField(default=1)
    lines_cleared = models.IntegerField(default=0)
    games_played = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.username} - Score: {self.score}"


class Counteragent(models.Model):
    """
    Контрагенты
    """

    class Meta:
        verbose_name = "Контрагент"
        verbose_name_plural = "Контрагенты"
        ordering = ["short_name"]
        indexes = [
            models.Index(fields=['inn', 'kpp']),
            models.Index(fields=['inn']),
        ]

    type_of = [
        ("juridical_person", "юридическое лицо"),
        ("physical_person", "физическое лицо"),
        ("separate_subdivision", "обособленное подразделение"),
        ("government_agency", "государственный орган"),
    ]

    ref_key = models.CharField(
        verbose_name="Уникальный номер", max_length=37, default=""
    )
    short_name = models.CharField(
        verbose_name="Наименование", max_length=400, default="", help_text="", blank=True,
    )
    full_name = models.CharField(
        verbose_name="Полное наименование", max_length=400, default="", help_text="", blank=True,
    )
    natural_person = models.CharField(
        verbose_name="Физическое лицо", max_length=400, default="", help_text="", blank=True,
    )
    inn = models.CharField(
        verbose_name="ИНН", max_length=12, blank=True, default="", help_text=""
    )
    kpp = models.CharField(
        verbose_name="КПП", max_length=9, blank=True, default="", help_text=""
    )
    ogrn = models.CharField(
        verbose_name="ОГРН", max_length=15, blank=True, default="", help_text=""
    )
    type_counteragent = models.CharField(
        verbose_name="Тип контрагента",
        max_length=40,
        choices=type_of,
        help_text="",
        default="",
    )
    juridical_address = models.TextField(
        verbose_name="Юридический адрес", default="", blank=True
    )
    physical_address = models.TextField(
        verbose_name="Физический адрес", default="", blank=True
    )
    email = models.EmailField(verbose_name="Email", default="", blank=True)
    phone = models.CharField(
        verbose_name="Корпоративный номер телефона",
        max_length=15,
        help_text="",
        blank=True,
        default="",
    )
    base_counteragent = models.BooleanField(
        verbose_name="Основная организация", default=False
    )
    director = models.ForeignKey(
        DataBaseUser,
        verbose_name="Директор",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="direct",
    )
    accountant = models.ForeignKey(
        DataBaseUser,
        verbose_name="Бухгалтер",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="account",
    )
    contact_person = models.ForeignKey(
        DataBaseUser,
        verbose_name="Контактное лицо",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contact",
    )
    educational_organization = models.BooleanField(verbose_name="Образовательная организация", default=False)

    @classmethod
    def find_duplicates_by_inn_kpp(cls):
        """
        Находит все дубликаты по ИНН и КПП
        Возвращает словарь: {'инн_кпп': [список_объектов]}
        """
        # Находим все записи с заполненными ИНН (не пустыми)
        with_inn_kpp = cls.objects.exclude(inn='')

        # Группируем по ИНН+КПП и находим дубликаты
        duplicates = {}

        # Сначала группируем по ИНН
        for counteragent in with_inn_kpp:
            key = (counteragent.inn, counteragent.kpp)
            if key not in duplicates:
                duplicates[key] = []
            duplicates[key].append(counteragent)

        # Убираем уникальные записи (где только 1 объект в группе)
        duplicates = {k: v for k, v in duplicates.items() if len(v) > 1}

        return duplicates

    @classmethod
    def find_duplicates_by_inn(cls):
        """
        Находит дубликаты только по ИНН (без учета КПП)
        """
        # Используем аннотацию для более эффективного запроса
        from django.db.models import Count

        duplicate_inns = cls.objects.values('inn') \
            .exclude(inn='') \
            .annotate(count=Count('id')) \
            .filter(count__gt=1) \
            .values_list('inn', flat=True)

        duplicates = {}
        for inn in duplicate_inns:
            duplicates[inn] = cls.objects.filter(inn=inn)

        return duplicates

    @classmethod
    def get_potential_duplicates(cls, counteragent):
        """
        Находит потенциальные дубликаты для конкретного контрагента
        """
        if not counteragent.inn:
            return cls.objects.none()

        # Ищем по ИНН
        same_inn = cls.objects.filter(inn=counteragent.inn).exclude(id=counteragent.id)

        # Если есть КПП, ищем точное совпадение ИНН+КПП
        if counteragent.kpp:
            exact_matches = same_inn.filter(kpp=counteragent.kpp)
            if exact_matches.exists():
                return exact_matches

        return same_inn

    def has_duplicates(self):
        """Проверяет, есть ли у текущего контрагента дубликаты"""
        return self.get_potential_duplicates(self).exists()

    def __str__(self):
        if self.short_name == "":
            if self.full_name == "":
                self.short_name = self.natural_person
            else:
                self.short_name = self.full_name
            self.save()

        return f"{self.short_name}"

    def get_data(self):
        return {
            "pk": self.pk,
            "short_name": self.short_name,
            "inn": self.inn,
            "kpp": self.kpp,
            "address": self.juridical_address,
        }

    def get_related_documents(self):
        """
        Возвращает список всех документов, ссылающихся на этот контрагент
        """
        related_docs = []

        # Получаем все модели приложения
        all_models = apps.get_models()

        for model in all_models:
            # Проверяем все поля модели
            for field in model._meta.get_fields():
                if (isinstance(field, ForeignKey) and
                        field.related_model == Counteragent):

                    # Находим все объекты этой модели, ссылающиеся на этот контрагент
                    related_objects = model.objects.filter(**{field.name: self})

                    for obj in related_objects:
                        # Пытаемся получить URL для детального просмотра
                        try:
                            # Имя URL обычно строится как 'modelname-detail'
                            url_name = f'{model._meta.model_name}-detail'
                            url = reverse_lazy(url_name, kwargs={'pk': obj.pk})
                        except:
                            # Если нет детального представления, используем список
                            try:
                                url_name = f'{model._meta.model_name}-list'
                                url = reverse_lazy(url_name)
                            except:
                                url = None

                        related_docs.append({
                            'model_name': model._meta.verbose_name,
                            'model_name_plural': model._meta.verbose_name_plural,
                            'object': obj,
                            'url': url,
                            'count': related_objects.count()
                        })

        return related_docs


def document_directory_path(instance, filename):
    name = uuid.uuid4()
    ext = pathlib.Path(filename or (instance.document.name if instance.document else "")).suffix
    filename = f"{name}{ext}"
    return f"hr/counteragent/{instance.package.pk}/{filename}"


class CounteragentDocuments(models.Model):
    class Meta:
        verbose_name = "Документ контрагента"
        verbose_name_plural = "Документы контрагента"
        ordering = ["-date_of_creation"]

    date_of_creation = models.DateField(verbose_name='Дата и время создания', auto_now_add=True)
    document = models.FileField(verbose_name='Документ', upload_to=document_directory_path)
    description = models.CharField(verbose_name='Описание', max_length=400, default='')
    package = models.ForeignKey(Counteragent, verbose_name='Контрагент', on_delete=models.CASCADE)

    def __str__(self):
        return f"{self.document.file}"

    def get_data(self):
        return {
            "pk": self.pk,
            "document": self.document.name,
            "description": self.description,
            "package": self.package.short_name,
        }

    def get_absolute_url(self):
        return reverse("customers_app:documents_list")


class Posts(models.Model):
    """
    Класс для хранения постов
    """

    class Meta:
        """
        Meta class: определяет метаданные модели
        """

        verbose_name = "Новость"
        verbose_name_plural = "Сообщения"

    post_title = models.CharField(verbose_name="Заголовок", max_length=100, blank=True)
    creation_date = models.DateField(verbose_name="Дата создания", auto_now_add=True)
    post_description = CKEditor5Field("Содержание", config_name="extends", blank=True)
    post_divisions = models.ManyToManyField(
        Division,
        verbose_name="Подразделения поста",
    )
    allowed_placed = models.BooleanField(
        verbose_name="Разрешение на публикацию", default=False
    )
    responsible = models.ForeignKey(
        DataBaseUser,
        verbose_name="Ответственное лицо",
        on_delete=models.SET_NULL,
        null=True,
        related_name="responsible_person",
    )
    post_date_start = models.DateField(
        verbose_name="Дата начала отображения", blank=True, null=True
    )
    post_date_end = models.DateField(
        verbose_name="Дата окончания отображения", blank=True, null=True
    )
    email_send = models.BooleanField(verbose_name="Письмо отправлено", default=False)

    def __str__(self):
        return f"{self.creation_date} / {self.pk}"


class HistoryChange(models.Model):
    """
    Модель HistoryChange - введена для возможности отследить изменения моделей.
    """

    class Meta:
        verbose_name = "История"
        verbose_name_plural = "Список истории"

    date_add = models.DateTimeField(verbose_name="Время добавления", auto_now_add=True)
    author = models.ForeignKey(
        DataBaseUser,
        verbose_name="Автор",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="author_changes",
    )
    body = models.TextField(blank=True)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey()

    def __str__(self):
        return f"{str(self.content_type.name)} : {str(self.content_object)}"


class HappyBirthdayGreetings(models.Model):
    """
    Класс для хранения сообщений дня рождения
    """

    type_of_gender = [("male", "мужской"), ("female", "женский")]

    class Meta:
        verbose_name = "Поздравление"
        verbose_name_plural = "Поздравления"

    age_from = models.IntegerField(verbose_name="", default=0)
    age_to = models.IntegerField(verbose_name="", default=0)
    gender = models.CharField(
        verbose_name="Пол",
        max_length=7,
        blank=True,
        choices=type_of_gender,
        help_text="",
        default="",
    )
    greetings = models.TextField(blank=True)
    sign = models.TextField(
        verbose_name="Подпись",
        default='Генеральный директор<br>ООО Авиакомпания "БАРКОЛ"<br>Бархотов В.С.<br>и весь коллектив!!!',
    )

    def __str__(self):
        if self.age_from == self.age_to:
            return f"{self.get_gender_display()} на {self.age_to} летие"
        else:
            return f"{self.get_gender_display()} c {self.age_from} по {self.age_to}"


class VacationScheduleList(models.Model):
    """
    Класс для хранения расписания отпусков
    """

    class Meta:
        verbose_name = "Номер документа графика отпусков"
        verbose_name_plural = "Номера документов графиков отпусков"

    document_number = models.CharField(
        verbose_name="Номер документа", max_length=100,
    )
    document_year = models.IntegerField(
        verbose_name="Год документа", default=0,
    )

    def __str__(self):
        return f"{self.pk}"


class VacationSchedule(models.Model):
    """
    Класс для хранения расписания отпусков
    """
    VACATION_TYPE = [
        ("dd940e62-cfaf-11e6-bad8-902b345cadc2", "Отпуск за свой счет"),
        ("b51bdb10-8fb9-11e9-80cc-309c23d346b4", "Дополнительный оплачиваемый отпуск пострадавшим на ЧАЭС"),
        ("c3e8c3e8-cfb6-11e6-bad8-902b345cadc2", "Дополнительный неоплачиваемый отпуск пострадавшим на ЧАЭС"),
        ("c3e8c3e7-cfb6-11e6-bad8-902b345cadc2", "Дополнительный учебный отпуск (оплачиваемый)"),
        ("dd940e63-cfaf-11e6-bad8-902b345cadc2", "Дополнительный учебный отпуск без оплаты"),
        ("6f4631a7-df12-11e6-950a-0cc47a7917f4", "Дополнительный отпуск КЛО, ЗКЛО, начальник ИБП"),
        ("56f643c6-bf49-11e9-a3dc-0cc47a7917f4", "Дополнительный оплачиваемый отпуск пострадавшим в аварии на ЧАЭС"),
        ("dd940e60-cfaf-11e6-bad8-902b345cadc2", "Дополнительный ежегодный отпуск"),
        ("ebbd9c67-cfaf-11e6-bad8-902b345cadc2", "Основной"),
    ]

    class Meta:
        verbose_name = "Расписание отпусков"
        verbose_name_plural = "Расписание отпусков"

    employee = models.ForeignKey(DataBaseUser, on_delete=models.CASCADE)
    start_date = models.DateField(verbose_name="Начало отпуска")
    end_date = models.DateField(verbose_name="Конец отпуска")
    type_vacation = models.CharField(
        verbose_name="Тип отпуска", max_length=100, choices=VACATION_TYPE
    )
    days = models.IntegerField(verbose_name="Количество дней", default=0)
    years = models.IntegerField(verbose_name="Год графика", default=0)
    comment = models.TextField(verbose_name="Комментарий", blank=True)


class PushSubscription(models.Model):
    """Модель хранения подписок устройств пользователей на Web Push уведомления.

    Attributes:
        user (ForeignKey): Пользователь, которому принадлежит подписка.
        endpoint (TextField): Уникальный URL push-сервера браузера / вендора.
        p256dh (CharField): Публичный ключ шифрования устройства пользователя (Diffie-Hellman P-256).
        auth (CharField): Секретный ключ аутентификации устройства.
        user_agent (CharField): Сведения о браузере и ОС устройства.
        created_at (DateTimeField): Дата и время создания подписки.
        updated_at (DateTimeField): Дата и время последнего обновления подписки.
    """

    class Meta:
        verbose_name = "Push-подписка устройства"
        verbose_name_plural = "Push-подписки устройств"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user"]),
        ]

    user = models.ForeignKey(
        DataBaseUser,
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
        verbose_name="Пользователь",
    )
    endpoint = models.TextField(verbose_name="Endpoint URL push-сервера", unique=True)
    p256dh = models.CharField(verbose_name="Ключ p256dh", max_length=255)
    auth = models.CharField(verbose_name="Ключ auth", max_length=255)
    user_agent = models.CharField(
        verbose_name="Устройство / Браузер", max_length=512, blank=True, default=""
    )
    created_at = models.DateTimeField(verbose_name="Дата создания", auto_now_add=True)
    updated_at = models.DateTimeField(verbose_name="Дата обновления", auto_now=True)

    def __str__(self):
        """Строковое представление подписки.

        Returns:
            str: Имя пользователя и краткий endpoint.
        """
        return f"{self.user} ({self.endpoint[:40]}...)"


class UserPasskey(models.Model):
    """Модель хранения криптографических учетных данных Passkey / WebAuthn для беспарольного входа (Face ID, Touch ID, биометрия).

    Attributes:
        user (ForeignKey): Пользователь портала, к которому привязаны учетные данные.
        name (CharField): Пользовательское название устройства (например, 'iPhone 15 (Safari)', 'Xiaomi (Chrome)').
        credential_id (CharField): Уникальный идентификатор открытого ключа WebAuthn (в формате Base64URL).
        public_key (TextField): Открытый ключ учетных данных в формате SubjectPublicKeyInfo PEM.
        sign_count (BigIntegerField): Счетчик использования подписей для защиты от атак повторного воспроизведения (replay attack).
        aaguid (CharField): Идентификатор типа аутентификатора (AAGUID).
        device_type (CharField): Тип аутентификатора ('platform' для Face ID / Touch ID, 'cross-platform' для аппаратных ключей).
        transports (CharField): Поддерживаемые транспорты (internal, usb, nfc, ble, hybrid).
        user_agent (CharField): Сведения о браузере и операционной системе при регистрации.
        created_at (DateTimeField): Дата и время привязки устройства.
        last_used_at (DateTimeField): Дата и время последней успешной аутентификации.
    """

    class Meta:
        verbose_name = "Ключ доступа (Passkey / Биометрия)"
        verbose_name_plural = "Ключи доступа (Passkeys / Биометрия)"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["credential_id"]),
            models.Index(fields=["user", "-last_used_at"]),
        ]

    user = models.ForeignKey(
        DataBaseUser,
        on_delete=models.CASCADE,
        related_name="passkeys",
        verbose_name="Пользователь",
    )
    name = models.CharField(
        verbose_name="Название устройства",
        max_length=100,
        default="Мобильное устройство",
        help_text="Например: iPhone (Safari), Samsung (Chrome)",
    )
    credential_id = models.CharField(
        verbose_name="Идентификатор учетных данных (Credential ID)",
        max_length=512,
        unique=True,
        db_index=True,
    )
    public_key = models.TextField(
        verbose_name="Публичный ключ (PEM)",
        help_text="Экспортированный публичный ключ в формате SubjectPublicKeyInfo PEM",
    )
    sign_count = models.BigIntegerField(
        verbose_name="Счетчик подписей",
        default=0,
    )
    aaguid = models.CharField(
        verbose_name="AAGUID аутентификатора",
        max_length=64,
        blank=True,
        default="",
    )
    device_type = models.CharField(
        verbose_name="Тип устройства",
        max_length=64,
        blank=True,
        default="platform",
    )
    transports = models.CharField(
        verbose_name="Транспорты",
        max_length=255,
        blank=True,
        default="",
    )
    user_agent = models.CharField(
        verbose_name="User-Agent браузера",
        max_length=512,
        blank=True,
        default="",
    )
    created_at = models.DateTimeField(
        verbose_name="Дата регистрации",
        auto_now_add=True,
    )
    last_used_at = models.DateTimeField(
        verbose_name="Последнее использование",
        null=True,
        blank=True,
    )

    def __str__(self):
        """Строковое представление ключа доступа Passkey.

        Returns:
            str: Название устройства и логин пользователя.
        """
        return f"{self.name} ({self.user.username})"


class UserCertificate(models.Model):
    """Модель хранения открытых ключей и квалифицированных сертификатов ЭЦП (КЭП / ГОСТ / КриптоПро / Рутокен).

    Используется для беспарольной аутентификации сотрудников по электронной цифровой подписи
    (ГОСТ Р 34.10-2012 / RSA), юридически значимого подтверждения действий и проверки полномочий.

    Attributes:
        user (ForeignKey): Пользователь портала, которому принадлежит сертификат.
        name (CharField): Пользовательское название сертификата (например, 'КЭП ФНС Рутокен ЭЦП 3.0').
        thumbprint (CharField): SHA-1 отпечаток сертификата в шестнадцатеричном формате (в верхнем регистре).
        serial_number (CharField): Серийный номер сертификата.
        subject_name (TextField): Полная строка реквизитов владельца сертификата (DN).
        issuer_name (TextField): Полная строка реквизитов удостоверяющего центра (УЦ / DN).
        snils (CharField): Страховой номер индивидуального лицевого счета (СНИЛС, 11 цифр).
        inn (CharField): Идентификационный номер налогоплательщика (ИНН физлица/ИП, 12 цифр).
        cn (CharField): Общее имя владельца (Common Name / ФИО).
        valid_from (DateTimeField): Дата и время начала действия сертификата.
        valid_to (DateTimeField): Дата и время окончания действия сертификата.
        certificate_data (TextField): Тело открытого сертификата X.509 в формате Base64 / DER.
        is_active (BooleanField): Флаг активности сертификата (разрешен ли вход по данному сертификату).
        created_at (DateTimeField): Дата и время привязки сертификата к учетной записи.
        last_used_at (DateTimeField): Дата и время последней успешной аутентификации.
    """

    class Meta:
        verbose_name = "Сертификат ЭЦП (КЭП / ГОСТ)"
        verbose_name_plural = "Сертификаты ЭЦП (КЭП / ГОСТ)"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["thumbprint"]),
            models.Index(fields=["snils"]),
            models.Index(fields=["inn"]),
            models.Index(fields=["user", "-last_used_at"]),
        ]

    user = models.ForeignKey(
        DataBaseUser,
        on_delete=models.CASCADE,
        related_name="certificates",
        verbose_name="Пользователь",
    )
    name = models.CharField(
        verbose_name="Название сертификата",
        max_length=200,
        default="Сертификат ЭЦП",
        help_text="Например: Рутокен ЭЦП 3.0 (Иванов И.И.), КЭП ФНС",
    )
    thumbprint = models.CharField(
        verbose_name="Отпечаток SHA-1 (Thumbprint)",
        max_length=64,
        unique=True,
        db_index=True,
    )
    serial_number = models.CharField(
        verbose_name="Серийный номер",
        max_length=128,
        blank=True,
        default="",
    )
    subject_name = models.TextField(
        verbose_name="Субъект (Владелец)",
        help_text="Полная строка DN субъекта сертификата",
    )
    issuer_name = models.TextField(
        verbose_name="Издатель (Удостоверяющий центр)",
        help_text="Полная строка DN издателя сертификата",
    )
    snils = models.CharField(
        verbose_name="СНИЛС владельца",
        max_length=20,
        blank=True,
        default="",
        db_index=True,
    )
    inn = models.CharField(
        verbose_name="ИНН владельца",
        max_length=20,
        blank=True,
        default="",
        db_index=True,
    )
    cn = models.CharField(
        verbose_name="ФИО владельца (Common Name)",
        max_length=255,
        blank=True,
        default="",
    )
    valid_from = models.DateTimeField(
        verbose_name="Действителен с",
        null=True,
        blank=True,
    )
    valid_to = models.DateTimeField(
        verbose_name="Действителен по",
        null=True,
        blank=True,
    )
    certificate_data = models.TextField(
        verbose_name="Данные сертификата (Base64)",
        blank=True,
        default="",
    )
    is_active = models.BooleanField(
        verbose_name="Активен для входа",
        default=True,
    )
    created_at = models.DateTimeField(
        verbose_name="Дата привязки",
        auto_now_add=True,
    )
    last_used_at = models.DateTimeField(
        verbose_name="Последнее использование",
        null=True,
        blank=True,
    )

    def is_expired(self) -> bool:
        """Проверяет, истек ли срок действия сертификата.

        Returns:
            bool: True если срок действия истек, иначе False.
        """
        if not self.valid_to:
            return False
        return timezone.now() > self.valid_to

    def __str__(self):
        """Строковое представление сертификата ЭЦП.

        Returns:
            str: Название, ФИО и логин пользователя.
        """
        owner = self.cn or self.user.get_full_name() or self.user.username
        return f"{self.name} — {owner} ({self.thumbprint[:10]}...)"


class OrgStructure(models.Model):
    """Схема организационной структуры компании с версионированием и датой ввода в действие.

    Хранит официальную редакцию структуры компании с реквизитами утверждения,
    датой ввода в действие и сохраненной разметкой визуального конструктора.

    Attributes:
        title (CharField): Наименование схемы структуры (например, "Общая структурная схема ООО Авиакомпания БАРКОЛ").
        version_code (CharField): Код / номер версии (например, "2026-09").
        start_date (DateField): Дата ввода схемы в действие.
        end_date (DateField, optional): Дата окончания действия редакции структуры.
        is_active (BooleanField): Флаг актуальной действующей структуры.
        approved_by (CharField): Гриф утверждения (например, "Генеральный директор В.С. Бархотов").
        approval_date (DateField, optional): Дата утверждения схемы.
        description (TextField, optional): Описание или обоснование (приказ/распоряжение).
        raw_layout_json (JSONField): Сохраненная конфигурация визуального конструктора (координаты узлов, масштаб).
        created_at (DateTimeField): Дата создания записи.
        updated_at (DateTimeField): Дата последнего обновления.
    """

    class Meta:
        verbose_name = "Организационная структура"
        verbose_name_plural = "Организационные структуры"
        ordering = ["-start_date", "-created_at"]

    title = models.CharField(
        verbose_name="Наименование структуры",
        max_length=255,
        default="Общая структурная схема ООО Авиакомпания «БАРКОЛ»",
    )
    version_code = models.CharField(
        verbose_name="Код версии",
        max_length=50,
        default="2026-09",
        blank=True,
    )
    start_date = models.DateField(
        verbose_name="Дата ввода в действие",
        default=timezone.now,
    )
    end_date = models.DateField(
        verbose_name="Дата окончания действия",
        null=True,
        blank=True,
    )
    is_active = models.BooleanField(
        verbose_name="Актуальная действующая структура",
        default=True,
    )
    approved_by = models.CharField(
        verbose_name="Кем утверждено",
        max_length=255,
        default="Генеральный директор В.С. Бархотов",
        blank=True,
    )
    approval_date = models.DateField(
        verbose_name="Дата утверждения",
        null=True,
        blank=True,
    )
    description = models.TextField(
        verbose_name="Описание / основание",
        blank=True,
        default="",
    )
    raw_layout_json = models.JSONField(
        verbose_name="Разметка холста конструктора (JSON)",
        default=dict,
        blank=True,
    )
    created_at = models.DateTimeField(
        verbose_name="Дата создания",
        auto_now_add=True,
    )
    updated_at = models.DateTimeField(
        verbose_name="Дата обновления",
        auto_now=True,
    )

    def __str__(self) -> str:
        """Строковое представление схемы оргструктуры.

        Returns:
            str: Название схемы с датой ввода и признаком актуальности.
        """
        status_label = " (Актуальная)" if self.is_active else ""
        date_str = self.start_date.strftime("%d.%m.%Y") if self.start_date else "-"
        return f"{self.title} [с {date_str}]{status_label}"


class OrgStructureNode(models.Model):
    """Узел организационной структуры (подразделение, орган управления или служба).

    Attributes:
        structure (ForeignKey): Ссылка на схему оргструктуры.
        division (ForeignKey, optional): Связанное подразделение из справочника Division.
        custom_name (CharField, optional): Пользовательское наименование узла.
        parent (ForeignKey, optional): Вышестоящий узел в иерархии подчинения.
        head_job (ForeignKey, optional): Руководящая должность данного узла из справочника Job.
        node_type (CharField): Тип узла (TOP_MANAGEMENT, SERVICE, DIVISION, DETACHMENT, GROUP, SUBDIVISION, ADVISORY, ASSISTANT).
        level (PositiveIntegerField): Уровень иерархии (0 - Гендиректор, 1 - Заместители, 2 - Службы/Отделы, 3 - Секторы/Группы, 4 - ОП МПД).
        order (PositiveIntegerField): Порядковый номер сортировки среди соседних узлов.
        pos_x (IntegerField): Координата X на холсте блок-схемы.
        pos_y (IntegerField): Координата Y на холсте блок-схемы.
        color_scheme (CharField): Цветовая тема узла.
        is_active (BooleanField): Флаг активности узла.
    """

    class NodeType(models.TextChoices):
        TOP_MANAGEMENT = "TOP_MANAGEMENT", "Высшее руководство"
        SERVICE = "SERVICE", "Служба"
        DETACHMENT = "DETACHMENT", "Летный отряд"
        DIVISION = "DIVISION", "Отдел / Подразделение"
        GROUP = "GROUP", "Группа / Участок / Сектор"
        SUBDIVISION = "SUBDIVISION", "Обособленное подразделение (ОП МПД)"
        ADVISORY = "ADVISORY", "Совещательный орган / Совет"
        ASSISTANT = "ASSISTANT", "Аппарат руководства / Секретариат"

    class Meta:
        verbose_name = "Узел оргструктуры"
        verbose_name_plural = "Узлы оргструктуры"
        ordering = ["level", "order", "id"]

    structure = models.ForeignKey(
        OrgStructure,
        on_delete=models.CASCADE,
        related_name="nodes",
        verbose_name="Схема оргструктуры",
    )
    division = models.ForeignKey(
        Division,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="org_nodes",
        verbose_name="Подразделение",
    )
    custom_name = models.CharField(
        verbose_name="Наименование блока",
        max_length=255,
        blank=True,
        default="",
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
        verbose_name="Вышестоящее звено (Родитель)",
    )
    head_job = models.ForeignKey(
        Job,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="org_head_nodes",
        verbose_name="Руководящая должность",
    )
    node_type = models.CharField(
        verbose_name="Тип узла",
        max_length=30,
        choices=NodeType.choices,
        default=NodeType.DIVISION,
    )
    level = models.PositiveIntegerField(
        verbose_name="Уровень иерархии",
        default=1,
    )
    order = models.PositiveIntegerField(
        verbose_name="Порядок сортировки",
        default=0,
    )
    pos_x = models.IntegerField(
        verbose_name="Координата X на холсте",
        default=100,
    )
    pos_y = models.IntegerField(
        verbose_name="Координата Y на холсте",
        default=100,
    )
    color_scheme = models.CharField(
        verbose_name="Цветовая тема",
        max_length=30,
        default="blue",
        blank=True,
    )
    is_active = models.BooleanField(
        verbose_name="Активен",
        default=True,
    )

    def get_display_name(self) -> str:
        """Возвращает отображаемое имя узла.

        Returns:
            str: Пользовательское наименование, имя подразделения или руководящей должности.
        """
        if self.custom_name:
            return self.custom_name
        if self.division:
            return self.division.name
        if self.head_job:
            return self.head_job.name
        return f"Узел #{self.id}"

    def get_current_leader(self) -> Optional["OrgNodeLeadershipHistory"]:
        """Возвращает действующего руководителя узла.

        Returns:
            Optional[OrgNodeLeadershipHistory]: Активная запись руководителя или None.
        """
        return self.leadership_history.filter(is_current=True).select_related("employee", "job").first()

    def get_leader_on_date(self, target_date: Optional[datetime.date] = None) -> Optional["OrgNodeLeadershipHistory"]:
        """Возвращает руководителя, занимавшего должность на указанную дату.

        Args:
            target_date (Optional[datetime.date]): Дата, на которую запрашивается руководитель.

        Returns:
            Optional[OrgNodeLeadershipHistory]: Запись руководителя на указанную дату или None.
        """
        if not target_date:
            return self.get_current_leader()
        return (
            self.leadership_history.filter(date_from__lte=target_date)
            .filter(Q(date_to__gte=target_date) | Q(date_to__isnull=True))
            .select_related("employee", "job")
            .first()
        )

    def get_all_descendant_division_ids(self) -> Set[int]:
        """Рекурсивно возвращает множество ID всех подразделений (Division.id) текущего узла и всех его потомков.

        Returns:
            Set[int]: Множество первичных ключей подразделений поддерева.
        """
        result: Set[int] = set()
        if self.division_id:
            result.add(self.division_id)
        for child in self.children.filter(is_active=True):
            result.update(child.get_all_descendant_division_ids())
        return result

    def get_all_descendant_node_ids(self) -> Set[int]:
        """Рекурсивно возвращает множество ID всех узлов (OrgStructureNode.id) текущего узла и всех его потомков.

        Returns:
            Set[int]: Множество первичных ключей узлов поддерева.
        """
        result: Set[int] = {self.id}
        for child in self.children.filter(is_active=True):
            result.update(child.get_all_descendant_node_ids())
        return result

    def __str__(self) -> str:
        """Строковое представление узла оргструктуры.

        Returns:
            str: Отображаемое название узла.
        """
        return self.get_display_name()


class OrgStructureIndirectLink(models.Model):
    """Косвенное (функциональное) подчинение между узлами оргструктуры с текстовым уточнением."""

    class Meta:
        verbose_name = "Косвенное подчинение"
        verbose_name_plural = "Косвенные подчинения"
        unique_together = ("parent_node", "child_node")
        ordering = ["id"]

    parent_node = models.ForeignKey(
        OrgStructureNode,
        on_delete=models.CASCADE,
        related_name="indirect_child_links",
        verbose_name="Вышестоящее звено (косвенное)",
    )
    child_node = models.ForeignKey(
        OrgStructureNode,
        on_delete=models.CASCADE,
        related_name="indirect_parent_links",
        verbose_name="Подчинённый узел",
    )
    label = models.CharField(
        verbose_name="Уточнение подчинения",
        max_length=120,
        blank=True,
        default="",
    )

    def __str__(self) -> str:
        suffix = f" ({self.label})" if self.label else ""
        return f"{self.parent_node} ⇢ {self.child_node}{suffix}"


class OrgNodeLeadershipHistory(models.Model):
    """Исторический реестр назначения руководителей на узлы оргструктуры.

    Фиксирует персоналии руководителей с привязкой к должности и временному периоду,
    позволяя точно определять руководителя подразделения на любую дату в прошлом или настоящем.

    Attributes:
        node (ForeignKey): Узел оргструктуры.
        job (ForeignKey, optional): Должность руководителя из справочника Job.
        employee (ForeignKey): Назначенный сотрудник (DataBaseUser).
        date_from (DateField): Дата начала руководства.
        date_to (DateField, optional): Дата окончания руководства (null = бессрочно).
        is_current (BooleanField): Признак действующего руководителя на текущий момент.
        order_number (CharField, optional): Реквизиты приказа о назначении/переводе.
        comment (CharField, optional): Служебные примечания (и.о., совмещение, повышение).
        created_at (DateTimeField): Дата создания записи.
    """

    class Meta:
        verbose_name = "История руководства узла"
        verbose_name_plural = "История руководства узлов"
        ordering = ["-is_current", "-date_from", "-created_at"]

    node = models.ForeignKey(
        OrgStructureNode,
        on_delete=models.CASCADE,
        related_name="leadership_history",
        verbose_name="Узел оргструктуры",
    )
    job = models.ForeignKey(
        Job,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="leadership_records",
        verbose_name="Должность руководителя",
    )
    employee = models.ForeignKey(
        DataBaseUser,
        on_delete=models.CASCADE,
        related_name="leadership_records",
        verbose_name="Руководитель (Сотрудник)",
    )
    date_from = models.DateField(
        verbose_name="Дата начала руководства",
        default=timezone.now,
    )
    date_to = models.DateField(
        verbose_name="Дата окончания руководства",
        null=True,
        blank=True,
    )
    is_current = models.BooleanField(
        verbose_name="Действующий руководитель",
        default=True,
    )
    order_number = models.CharField(
        verbose_name="Приказ / основание",
        max_length=150,
        blank=True,
        default="",
    )
    comment = models.CharField(
        verbose_name="Примечание",
        max_length=255,
        blank=True,
        default="",
    )
    created_at = models.DateTimeField(
        verbose_name="Дата фиксации записи",
        auto_now_add=True,
    )

    def __str__(self) -> str:
        """Строковое представление исторической записи руководства.

        Returns:
            str: ФИО сотрудника, должность и период руководства.
        """
        date_to_str = self.date_to.strftime("%d.%m.%Y") if self.date_to else "н.в."
        date_from_str = self.date_from.strftime("%d.%m.%Y") if self.date_from else "-"
        job_title = self.job.name if self.job else "Руководитель"
        user_name = self.employee.title or self.employee.get_full_name() or self.employee.username
        return f"{user_name} ({job_title}) [{date_from_str} — {date_to_str}]"


class PayrollReportBatch(models.Model):
    """Загруженный отчёт ФНС КНД 1151162 (Персонифицированные сведения о физлицах)."""

    class Meta:
        verbose_name = "Пакет отчёта КНД 1151162"
        verbose_name_plural = "Пакеты отчётов КНД 1151162"
        ordering = ["-year", "-month", "-correction_number", "-uploaded_at"]

    file_id = models.CharField(verbose_name="Идентификатор файла (ИдФайл)", max_length=255, unique=True)
    year = models.PositiveSmallIntegerField(verbose_name="Отчётный год", db_index=True)
    month = models.PositiveSmallIntegerField(verbose_name="Отчётный период (месяц)", db_index=True)
    correction_number = models.PositiveSmallIntegerField(verbose_name="Номер корректировки", default=0)
    doc_date = models.DateField(verbose_name="Дата документа", null=True, blank=True)
    org_name = models.CharField(verbose_name="Организация", max_length=255, blank=True, default="")
    org_inn = models.CharField(verbose_name="ИНН организации", max_length=12, blank=True, default="")
    org_kpp = models.CharField(verbose_name="КПП организации", max_length=9, blank=True, default="")
    raw_filename = models.CharField(verbose_name="Имя файла", max_length=255, blank=True, default="")
    uploaded_by = models.ForeignKey(
        DataBaseUser,
        verbose_name="Загрузил",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_payroll_batches",
    )
    uploaded_at = models.DateTimeField(verbose_name="Дата загрузки", auto_now_add=True)

    def __str__(self) -> str:
        return f"КНД 1151162 за {self.month:02d}.{self.year} (корр. {self.correction_number})"


class PayrollFnsLine(models.Model):
    """Строка по физическому лицу из загруженного отчёта КНД 1151162."""

    class Meta:
        verbose_name = "Строка отчёта КНД 1151162"
        verbose_name_plural = "Строки отчётов КНД 1151162"
        ordering = ["last_name", "first_name", "surname"]
        indexes = [
            models.Index(fields=["snils"]),
            models.Index(fields=["person_ref_key"]),
        ]

    batch = models.ForeignKey(
        PayrollReportBatch,
        verbose_name="Пакет отчёта",
        on_delete=models.CASCADE,
        related_name="lines",
    )
    employee = models.ForeignKey(
        DataBaseUser,
        verbose_name="Сотрудник на портале",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="fns_payroll_lines",
    )
    person_ref_key = models.CharField(
        verbose_name="GUID физлица (1С)",
        max_length=37,
        blank=True,
        default="",
    )
    inn = models.CharField(verbose_name="ИНН ФЛ", max_length=12, blank=True, default="")
    snils = models.CharField(verbose_name="СНИЛС", max_length=20, blank=True, default="")
    last_name = models.CharField(verbose_name="Фамилия", max_length=100, blank=True, default="")
    first_name = models.CharField(verbose_name="Имя", max_length=100, blank=True, default="")
    surname = models.CharField(verbose_name="Отчество", max_length=100, blank=True, default="")
    full_name = models.CharField(verbose_name="ФИО", max_length=255, blank=True, default="")
    total_amount = models.DecimalField(
        verbose_name="Сумма выплат (СумВыпл)",
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    def __str__(self) -> str:
        return f"{self.full_name} — {self.total_amount}"


class PayrollCalculationTypeCache(models.Model):
    """Кэш справочника видов начислений и удержаний из 1С ЗУП (read-only OData)."""

    class Meta:
        verbose_name = "Вид расчёта 1С (кэш)"
        verbose_name_plural = "Виды расчётов 1С (кэш)"

    ref_key = models.CharField(verbose_name="GUID вида расчёта", max_length=37, unique=True)
    kind = models.CharField(verbose_name="Тип плана видов расчёта", max_length=100, blank=True, default="")
    description = models.CharField(verbose_name="Наименование", max_length=255, blank=True, default="")
    exclude_from_salary = models.BooleanField(
        verbose_name="Выделять отдельно (не включать в общую ЗП)",
        default=False,
    )
    updated_at = models.DateTimeField(verbose_name="Обновлено", auto_now=True)

    def __str__(self) -> str:
        return self.description or self.ref_key


class PayrollODataDetail(models.Model):
    """Детализация начислений и удержаний сотрудников из 1С ЗУП (OData read-only)."""

    class Meta:
        verbose_name = "Детализация начислений 1С"
        verbose_name_plural = "Детализация начислений 1С"
        indexes = [
            models.Index(fields=["year", "month"]),
            models.Index(fields=["person_ref_key", "year", "month"]),
            models.Index(fields=["group_type"]),
        ]

    year = models.PositiveSmallIntegerField(verbose_name="Год")
    month = models.PositiveSmallIntegerField(verbose_name="Месяц")
    employee = models.ForeignKey(
        DataBaseUser,
        verbose_name="Сотрудник на портале",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="odata_payroll_details",
    )
    person_ref_key = models.CharField(verbose_name="GUID физлица (1С)", max_length=37, blank=True, default="")
    employee_ref_key = models.CharField(verbose_name="GUID сотрудника (1С)", max_length=37, blank=True, default="")
    division = models.ForeignKey(
        Division,
        verbose_name="Подразделение",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="odata_payroll_details",
    )
    division_ref_key = models.CharField(verbose_name="GUID подразделения (1С)", max_length=37, blank=True, default="")
    group_type = models.CharField(verbose_name="Группа (Начислено/Удержано/Выплачено)", max_length=64, blank=True, default="")
    calculation_type_key = models.CharField(verbose_name="GUID вида начисления/удержания", max_length=37, blank=True, default="")
    calculation_type_name = models.CharField(verbose_name="Вид начисления/удержания", max_length=255, blank=True, default="")
    calculation_category = models.CharField(verbose_name="Категория (Начисления/Удержания/НДФЛ)", max_length=64, blank=True, default="")
    amount = models.DecimalField(verbose_name="Сумма", max_digits=14, decimal_places=2, default=0)
    is_storno = models.BooleanField(verbose_name="Сторно", default=False)
    synced_at = models.DateTimeField(verbose_name="Синхронизировано", auto_now=True)

    def __str__(self) -> str:
        return f"{self.month:02d}.{self.year} | {self.calculation_type_name}: {self.amount}"


class TariffCalculationMapping(models.Model):
    """Таблица настройки: привязка видов начислений 1С ЗУП к колонкам тарификации."""

    COL_BASE_SALARY = "base_salary"
    COL_HARMFUL = "harmful"
    COL_VOLUME = "volume"
    COL_QUALIFICATION = "qualification"
    COL_BONUS = "bonus"
    COL_OTHER = "other"
    COL_IGNORE = "ignore"

    COLUMN_CHOICES = [
        (COL_BASE_SALARY, "Тарифная ставка (оклад)"),
        (COL_HARMFUL, "За вредные условия труда 4%"),
        (COL_VOLUME, "Увеличение объема работ"),
        (COL_QUALIFICATION, "За высокую профессиональную квалификацию"),
        (COL_BONUS, "Премия 15% от оклада"),
        (COL_OTHER, "Прочие постоянные доплаты (в Итого)"),
        (COL_IGNORE, "Не учитывать в тарификации"),
    ]

    calculation_type_key = models.CharField(
        verbose_name="GUID вида расчёта 1С", max_length=37, unique=True
    )
    calculation_type_name = models.CharField(
        verbose_name="Наименование вида расчёта", max_length=255, blank=True, default=""
    )
    column_code = models.CharField(
        verbose_name="Колонка тарификации",
        max_length=32,
        choices=COLUMN_CHOICES,
        default=COL_IGNORE,
    )
    is_active = models.BooleanField(verbose_name="Активно", default=True)
    updated_at = models.DateTimeField(verbose_name="Обновлено", auto_now=True)

    class Meta:
        verbose_name = "Настройка начисления тарификации"
        verbose_name_plural = "Настройки начислений тарификации"
        ordering = ["column_code", "calculation_type_name"]

    def __str__(self) -> str:
        return f"{self.calculation_type_name or self.calculation_type_key} → {self.get_column_code_display()}"


class TariffSnapshot(models.Model):
    """Сохранённый исторический снимок тарификации на выбранную дату."""

    SOURCE_ODATA = "odata_1c"
    SOURCE_MANUAL = "manual"
    SOURCE_CHOICES = [
        (SOURCE_ODATA, "1С ЗУП (OData)"),
        (SOURCE_MANUAL, "Ручной / Импорт"),
    ]

    report_date = models.DateField(verbose_name="Дата тарификации", db_index=True)
    title = models.CharField(verbose_name="Название", max_length=200)
    source = models.CharField(
        verbose_name="Источник", max_length=20, choices=SOURCE_CHOICES, default=SOURCE_ODATA
    )
    total_staff_approved = models.DecimalField(
        verbose_name="Утверждено штатных единиц", max_digits=10, decimal_places=2, default=0
    )
    total_staff_occupied = models.DecimalField(
        verbose_name="Занято штатных единиц", max_digits=10, decimal_places=2, default=0
    )
    total_staff_vacant = models.DecimalField(
        verbose_name="Свободно штатных единиц", max_digits=10, decimal_places=2, default=0
    )
    total_base_salary = models.DecimalField(
        verbose_name="Итого оклады (руб.)", max_digits=14, decimal_places=2, default=0
    )
    total_harmful = models.DecimalField(
        verbose_name="Итого вредность (руб.)", max_digits=14, decimal_places=2, default=0
    )
    total_volume = models.DecimalField(
        verbose_name="Итого объём работ (руб.)", max_digits=14, decimal_places=2, default=0
    )
    total_qualification = models.DecimalField(
        verbose_name="Итого квалификация (руб.)", max_digits=14, decimal_places=2, default=0
    )
    total_bonus = models.DecimalField(
        verbose_name="Итого премия (руб.)", max_digits=14, decimal_places=2, default=0
    )
    total_other = models.DecimalField(
        verbose_name="Итого прочие доплаты (руб.)", max_digits=14, decimal_places=2, default=0
    )
    total_accrued = models.DecimalField(
        verbose_name="Всего начислено (руб.)", max_digits=14, decimal_places=2, default=0
    )
    employees_count = models.PositiveIntegerField(
        verbose_name="Сотрудников в тарификации", default=0
    )
    notes = models.TextField(verbose_name="Примечание", blank=True, default="")
    created_by = models.ForeignKey(
        DataBaseUser,
        verbose_name="Сформировал",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_tariff_snapshots",
    )
    created_at = models.DateTimeField(verbose_name="Создан", auto_now_add=True)

    class Meta:
        verbose_name = "Снимок тарификации"
        verbose_name_plural = "История тарификаций"
        ordering = ["-report_date", "-created_at"]
        permissions = [
            ("view_tariffication", "Просмотр тарификации и исторических отчётов"),
            ("manage_tariffication", "Формирование и настройка тарификации"),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.report_date:%d.%m.%Y})"


class TariffSnapshotLine(models.Model):
    """Строка сохранённого снимка тарификации (фиксирует состояние на дату снимка)."""

    snapshot = models.ForeignKey(
        TariffSnapshot,
        verbose_name="Снимок тарификации",
        on_delete=models.CASCADE,
        related_name="lines",
    )
    sort_order = models.PositiveIntegerField(verbose_name="Порядок", default=0)
    division = models.ForeignKey(
        Division,
        verbose_name="Подразделение",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    division_code = models.CharField(verbose_name="Внутренний код", max_length=50, blank=True, default="")
    division_name = models.CharField(verbose_name="Структурное подразделение", max_length=255, blank=True, default="")
    job = models.ForeignKey(
        Job,
        verbose_name="Должность",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    job_name = models.CharField(verbose_name="Должность (текст)", max_length=255, blank=True, default="")
    okpdr_code = models.CharField(verbose_name="Код по ОКПДР", max_length=32, blank=True, default="")
    employee = models.ForeignKey(
        DataBaseUser,
        verbose_name="Сотрудник",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    employee_name = models.CharField(verbose_name="ФИО сотрудника", max_length=255, blank=True, default="")
    is_combination = models.BooleanField(verbose_name="Совмещение", default=False)
    is_vacant = models.BooleanField(verbose_name="Вакантная единица", default=False)
    staff_units = models.DecimalField(
        verbose_name="Занятых штатных единиц", max_digits=8, decimal_places=2, default=0
    )
    base_salary = models.DecimalField(verbose_name="Тарифная ставка (оклад)", max_digits=14, decimal_places=2, default=0)
    hourly_rate = models.DecimalField(
        verbose_name="Часовая тарифная ставка, руб./час",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        default=None,
    )
    harmful_allowance = models.DecimalField(verbose_name="За вредные условия труда 4%", max_digits=14, decimal_places=2, default=0)
    volume_allowance = models.DecimalField(verbose_name="Увеличение объема работ", max_digits=14, decimal_places=2, default=0)
    qualification_allowance = models.DecimalField(verbose_name="За высокую проф. квалификацию", max_digits=14, decimal_places=2, default=0)
    bonus_amount = models.DecimalField(verbose_name="Премия 15% от оклада", max_digits=14, decimal_places=2, default=0)
    other_amount = models.DecimalField(verbose_name="Прочие постоянные доплаты", max_digits=14, decimal_places=2, default=0)
    total_accrued = models.DecimalField(verbose_name="Всего начислено", max_digits=14, decimal_places=2, default=0)

    class Meta:
        verbose_name = "Строка тарификации"
        verbose_name_plural = "Строки тарификации"
        ordering = ["sort_order", "id"]

    def __str__(self) -> str:
        return f"{self.division_code} {self.job_name} — {self.employee_name or 'Вакансия'}"


class ReportAccessItem(models.Model):
    """Реестр отчётов портала для централизованного управления правами доступа."""

    POLICY_DENIED = "denied"
    POLICY_ALL = "all"
    POLICY_CHOICES = [
        (POLICY_DENIED, "Только суперпользователи и назначенные сотрудники/группы"),
        (POLICY_ALL, "Открыт всем авторизованным сотрудникам"),
    ]

    code = models.SlugField(
        verbose_name="Код отчёта",
        max_length=80,
        unique=True,
        db_index=True,
        help_text="Уникальный идентификатор отчёта (например, seasonality_report).",
    )
    name = models.CharField(
        verbose_name="Наименование отчёта",
        max_length=200,
    )
    category = models.CharField(
        verbose_name="Категория",
        max_length=120,
        default="Персонал",
    )
    url_name = models.CharField(
        verbose_name="URL-имя маршрута",
        max_length=150,
        blank=True,
        default="",
        help_text="Например: hrdepartment_app:seasonality-report",
    )
    default_policy = models.CharField(
        verbose_name="Политика доступа по умолчанию",
        max_length=16,
        choices=POLICY_CHOICES,
        default=POLICY_DENIED,
    )
    default_groups = models.ManyToManyField(
        "auth.Group",
        verbose_name="Разрешённые группы по умолчанию",
        blank=True,
        related_name="accessible_report_items",
    )
    sort_order = models.PositiveIntegerField(
        verbose_name="Порядок сортировки",
        default=100,
    )
    is_active = models.BooleanField(
        verbose_name="Активен в реестре",
        default=True,
    )
    updated_at = models.DateTimeField(
        verbose_name="Обновлён",
        auto_now=True,
    )

    class Meta:
        verbose_name = "Отчёт в реестре доступа"
        verbose_name_plural = "Реестр доступа к отчётам"
        ordering = ["sort_order", "category", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class ReportUserAccess(models.Model):
    """Персональный профиль доступа сотрудника к отчётам портала."""

    SCOPE_ALL = "all"
    SCOPE_ONLY_SELECTED = "only_selected"
    SCOPE_CHOICES = [
        (SCOPE_ONLY_SELECTED, "Только выбранные отчёты"),
        (SCOPE_ALL, "Все отчёты портала (кроме запрещённых)"),
    ]

    user = models.OneToOneField(
        DataBaseUser,
        verbose_name="Сотрудник",
        on_delete=models.CASCADE,
        related_name="report_access_profile",
    )
    is_active = models.BooleanField(
        verbose_name="Профиль активен",
        default=True,
    )
    access_scope = models.CharField(
        verbose_name="Область доступа",
        max_length=24,
        choices=SCOPE_CHOICES,
        default=SCOPE_ONLY_SELECTED,
    )
    allowed_reports = models.ManyToManyField(
        ReportAccessItem,
        verbose_name="Разрешённые отчёты",
        blank=True,
        related_name="user_access_allowed",
    )
    denied_reports = models.ManyToManyField(
        ReportAccessItem,
        verbose_name="Запрещённые отчёты (исключения)",
        blank=True,
        related_name="user_access_denied",
    )
    can_export = models.BooleanField(
        verbose_name="Разрешить экспорт (Excel / CSV)",
        default=True,
    )
    comment = models.CharField(
        verbose_name="Примечание / основание",
        max_length=300,
        blank=True,
        default="",
    )
    updated_by = models.ForeignKey(
        DataBaseUser,
        verbose_name="Кем изменён",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_report_access_profiles",
    )
    updated_at = models.DateTimeField(
        verbose_name="Обновлён",
        auto_now=True,
    )

    class Meta:
        verbose_name = "Персональный доступ к отчётам"
        verbose_name_plural = "Персональный доступ к отчётам"
        ordering = ["-is_active", "user__last_name", "user__first_name"]

    def __str__(self) -> str:
        return f"Доступ к отчётам: {self.user}"




