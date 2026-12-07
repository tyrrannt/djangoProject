import datetime
import os

from django.db import models
from django.db.models import Max
from django.db.models.signals import pre_save
from django.dispatch import receiver
from django.urls import reverse

from customers_app.models import DataBaseUser, Counteragent, AccessLevel, Division
from djangoProject import settings


def contract_directory_path(instance, filename):
    """
    Формирует путь для сохранения файла контракта в зависимости от свойств экземпляра.

    Путь состоит из идентификатора контрагента (ИНН или ID), КПП контрагента,
    даты заключения контракта и уникального идентификатора файла. Возвращает
    относительный путь, который используется Django при сохранении файла.

    Args:
        instance (Contract): Экземпляр модели контракта.
        filename (str): Имя исходного загружаемого файла.

    Returns:
        str: Относительный путь к файлу вида:
             'contracts/<inn>/<kpp>/<префикс_типа_документа>-<inn>-<kpp>-<дата>-<uid>.<расширение>'
    """

    # file will be uploaded to MEDIA_ROOT / user_<id>/<filename>
    if instance.contract_counteragent.inn == '':
        inn = f'{instance.contract_counteragent.pk:010}'
    else:
        inn = instance.contract_counteragent.inn

    ext = filename.split('.')[-1]
    # Формируем уникальное окончание файла. Длинна в 7 символов. В окончании номер записи: рк, спереди дополняющие нули
    # try:
    #     max_pk = instance.pk
    #     print('max_pk', max_pk)
    # except AttributeError:
    #     max_pk = Contract.objects.aggregate(Max('pk'))['pk__max']
    #     max_pk += 1
    #     print('max_pk_exception', max_pk)
    max_pk = Contract.objects.aggregate(max_pk=Max('pk'))['max_pk']
    max_pk = instance.pk if instance.pk is not None else max_pk

    uid = f'{max_pk:07}'
    filename = f'{instance.type_of_document.file_name_prefix}-{inn}-' \
               f'{instance.contract_counteragent.kpp}-{instance.date_conclusion}-{uid}.{ext}'

    return f'contracts/{inn}/{instance.contract_counteragent.kpp}/{filename}'


class TypeDocuments(models.Model):
    class Meta:
        verbose_name = 'Тип документа'
        verbose_name_plural = 'Тип документов'
        ordering = ['type_document']

    type_document = models.CharField(verbose_name='Тип документа', max_length=50)
    short_name = models.CharField(verbose_name='Краткое наименование', max_length=3, default='')
    file_name_prefix = models.CharField(verbose_name='Префикс файла', max_length=3)

    def __str__(self):
        return f'{self.type_document}'

    def get_data(self):
        return {
            'pk': self.pk,
            'type_document': self.type_document,
            'short_name': self.short_name,
            'file_name_prefix': self.file_name_prefix,
        }


class TypeContract(models.Model):
    class Meta:
        verbose_name = 'Тип договора'
        verbose_name_plural = 'Тип договоров'
        ordering = ['type_contract']

    type_contract = models.CharField(verbose_name='Тип договора', max_length=50)
    default_access = models.ForeignKey(
        AccessLevel,
        verbose_name='Уровень доступа по умолчанию',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text='Автоматически подставляется при создании договора этого типа',
    )
    authorized_person = models.ManyToManyField(DataBaseUser, verbose_name='Авторизованное лицо', blank=True)

    def __str__(self):
        return f'{self.type_contract}'

    def get_data(self):
        return {
            'pk': self.pk,
            'type_contract': self.type_contract,
            'default_access': self.default_access.name if self.default_access else '—',
            'authorized_person': [str(u) for u in self.authorized_person.all()],
        }



class TypeProperty(models.Model):
    class Meta:
        verbose_name = 'Тип имущества'
        verbose_name_plural = 'Тип имущества'
        ordering = ['type_property']

    type_property = models.CharField(verbose_name='Тип имущества', max_length=50, blank=True, default='',
                                     help_text='')

    def __str__(self):
        return f'{self.type_property}'

    def get_data(self):
        return {
            'pk': self.pk,
            'type_property': self.type_property,
        }


class CompanyProperty(models.Model):
    class Meta:
        verbose_name = 'УДАЛЕНО'
        verbose_name_plural = 'УДАЛЕНО'
        ordering = ['name']

    category = models.ForeignKey(TypeProperty, verbose_name='Тип имущества', on_delete=models.SET_NULL, null=True)
    name = models.CharField(verbose_name='Наименование', max_length=200)

    def __str__(self):
        return f'{self.name}'


class Estate(models.Model):
    class Meta:
        verbose_name = 'Имущество'
        verbose_name_plural = 'Имущество'

    type_property = models.ForeignKey(TypeProperty, verbose_name='Тип имущества', on_delete=models.SET_NULL, null=True)
    registration_number = models.CharField(verbose_name='Номер машины', max_length=100, default='', blank=True)
    release_date = models.DateField(verbose_name='Дата выпуска')
    factory_number = models.CharField(verbose_name='Заводской номер', max_length=100, default='', blank=True)
    exploits = models.CharField(verbose_name='Баркол эксплуатирует', max_length=100, default='', blank=True)
    gtd = models.CharField(verbose_name='GTD', max_length=100, default='', blank=True)
    passport = models.CharField(verbose_name='Паспорт', max_length=100, default='', blank=True)
    ownership_right = models.CharField(verbose_name='Право владения', max_length=100, default='', blank=True)
    year_of_manufacture = models.CharField(verbose_name='Год выпуска авто', max_length=100, default='', blank=True)
    decommission_date = models.DateField(verbose_name='Дата вывода из эксплуатации', null=True, blank=True,
                                         help_text='Если дата указана, воздушное судно/имущество считается выведенным из эксплуатации')

    @property
    def is_decommissioned(self):
        """
        Проверяет, выведено ли воздушное судно/имущество из эксплуатации.
        Возвращает True, если дата вывода из эксплуатации заполнена.
        """
        return self.decommission_date is not None

    def __str__(self):
        return f'{self.registration_number}'

    def get_data(self):
        return {
            'pk': self.pk,
            'type_property': self.type_property.type_property if self.type_property else '',
            'registration_number': self.registration_number,
            'factory_number': self.factory_number,
            'release_date': self.release_date.strftime('%d.%m.%Y') if self.release_date else '',
            'year_of_manufacture': self.year_of_manufacture,
            'ownership_right': self.ownership_right,
            'exploits': self.exploits,
            'passport': self.passport,
            'gtd': self.gtd,
            'decommission_date': self.decommission_date.strftime('%d.%m.%Y') if self.decommission_date else '',
            'is_decommissioned': self.is_decommissioned,
        }



class ContractModel(models.Model):
    """
    Абстрактная модель договоров. Введена для возможности реализации иерархической вложенности. Элемент модели
    может выступать в качестве родителя и дочернего объекта.
    """

    class Meta:
        abstract = True

    type_of_prolongation = [
        ('auto', 'Автоматическая пролонгация'),
        ('ag', 'Оформление ДС')
    ]

    parent_category = models.ForeignKey('self', verbose_name='Главный документ', on_delete=models.CASCADE, null=True,
                                        blank=True)
    contract_counteragent = models.ForeignKey(Counteragent, verbose_name='Контрагент', on_delete=models.SET_NULL,
                                              null=True)
    contract_number = models.CharField(verbose_name='Номер договора', max_length=50, blank=True, default='',
                                       help_text='')
    date_conclusion = models.DateField(verbose_name='Дата заключения договора', null=True, blank=True)
    subject_contract = models.TextField(verbose_name='Предмет договора', blank=True)
    cost = models.FloatField(verbose_name='Стоимость', default=0, null=True, blank=True)
    type_of_contract = models.ForeignKey(TypeContract, verbose_name='Тип договора', on_delete=models.SET_NULL,
                                         null=True)
    type_of_document = models.ForeignKey(TypeDocuments, verbose_name='Тип документа', on_delete=models.SET_NULL,
                                         null=True)
    divisions = models.ManyToManyField(Division, verbose_name='Подразделение', blank=True)
    type_property = models.ManyToManyField(TypeProperty, verbose_name='Тип имущества', blank=True)
    employee = models.ManyToManyField(settings.AUTH_USER_MODEL, verbose_name='Ответственное лицо', blank=True)
    closing_date = models.DateField(verbose_name='Дата закрытия договора', null=True, blank=True)
    prolongation = models.CharField(verbose_name='Пролонгация', max_length=40, choices=type_of_prolongation,
                                    help_text='', blank=True, default='', )
    comment = models.TextField(verbose_name='Примечание', blank=True)
    date_entry = models.DateField(verbose_name='Дата ввода информации', auto_now_add=True)
    executor = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name='Исполнитель', on_delete=models.SET_NULL,
                                 null=True,
                                 related_name='contract_executor')
    doc_file = models.FileField(verbose_name='Файл документа', max_length=150, upload_to=contract_directory_path,
                                blank=True)
    access = models.ForeignKey(AccessLevel, verbose_name='Уровень доступа к документу', on_delete=models.SET_NULL,
                               null=True, default=5)
    allowed_placed = models.BooleanField(verbose_name='Разрешение на публикацию', default=False)
    actuality = models.BooleanField(verbose_name='Актуальность', default=False)
    official_information = models.CharField(verbose_name='Служебная информация', max_length=400, blank=True,
                                            default='', )

    @property
    def is_past_due(self):
        """
        Этот метод проверяет, прошёл ли срок завершения контракта.
        Он возвращает True, если срок завершения контракта уже прошёл или если срок завершения равен None
        (что вызывает ошибку TypeError при сравнении с today.date()). В противном случае возвращает False.
        :return: bool
        """
        try:
            today = datetime.datetime.today()
            return today.date() < self.closing_date
        except TypeError:
            return True

    def __str__(self):
        if self.parent_category:
            if self.contract_number:
                return f'{self.parent_category}-{self.parent_category.pk}/{self.contract_counteragent}-{self.contract_number}'
            else:
                return f'{self.parent_category}/{self.contract_counteragent}-(без номера)'
        else:
            if self.contract_number:
                return f'{self.contract_counteragent}-{self.contract_number}'
            else:
                return f'{self.contract_counteragent}-(без номера)'

    def get_absolute_url(self):
        return reverse('contracts_app:detail', kwargs={'pk': self.pk})


class Contract(ContractModel):
    """
    Модель договора
    """

    class Meta:
        verbose_name = 'Договор'
        verbose_name_plural = 'Договора'
        ordering = ['-date_conclusion']

    updated_at = models.DateTimeField(auto_now=True)

    def get_data(self):
        # Безопасная проверка наличия расширения
        variable = str(self.doc_file.name).split('.')
        is_file_exists = True if len(variable) > 1 and variable[1] != '' else False

        try:
            return {
                'pk': self.pk,
                'contract_number': self.contract_number,
                'date_conclusion': f'{self.date_conclusion:%d.%m.%Y} г.' if self.date_conclusion else '',
                'type_of_document': str(self.type_of_document),
                'type_of_contract': str(self.type_of_contract),
                'subject_contract': str(self.subject_contract),
                'contract_counteragent': str(self.contract_counteragent),
                'is_file': is_file_exists,
                'actuality': getattr(self, 'is_past_due', False),
            }
        except Exception as e:
            return {
                'pk': self.pk,
                'contract_number': '',
                'date_conclusion': '',
                'type_of_document': '',
                'type_of_contract': '',
                'subject_contract': '',
                'contract_counteragent': str(self.contract_counteragent),
                'is_file': False,
                'actuality': False,
            }

    def __init__(self, *args, **kwargs):
        super(Contract, self).__init__(*args, **kwargs)


@receiver(pre_save, sender=Contract)
def delete_old_file_on_change(sender, instance, **kwargs):
    """
    Сигнальный обработчик, удаляющий старый файл контракта при его замене.

    Этот обработчик срабатывает перед сохранением объекта модели `Contract`.
    Если файл поля `doc_file` изменился, старый файл удаляется с диска.

    Args:
        sender (Model): Модель, отправившая сигнал (`Contract`).
        instance (Contract): Экземпляр модели, который готовится к сохранению.
        **kwargs: Дополнительные аргументы, переданные через сигнал.

    Behavior:
        - Если объект новый (не имеет первичного ключа), функция завершает работу.
        - Получает текущий файл из существующей записи в БД.
        - Если файл изменился и старый файл существует на диске, он удаляется.
    """
    if not instance.pk:
        return  # новый объект

    try:
        old_file = Contract.objects.get(pk=instance.pk).doc_file
    except Contract.DoesNotExist:
        return

    new_file = instance.doc_file
    if old_file and old_file.name != getattr(new_file, 'name', None):
        try:
            if os.path.isfile(old_file.path):
                os.remove(old_file.path)
        except Exception as e:
            # Логировать или молча проглотить — по ситуации
            print(f"Ошибка удаления старого файла: {e}")


class Posts(models.Model):
    """
    Модель Posts - введена для возможности ведения заметок к договорам.
    """

    class Meta:
        verbose_name = 'Заметка'
        verbose_name_plural = 'Заметки'

    contract_number = models.ForeignKey(Contract, verbose_name='Номер договора', on_delete=models.CASCADE)
    creation_date = models.DateField(verbose_name='Дата создания', auto_now_add=True)
    post_description = models.TextField(verbose_name='Текст заметки', blank=True)
    responsible_person = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name='Ответственное лицо',
                                           on_delete=models.SET_NULL, null=True)


class ContractUserAccess(models.Model):
    """Персональная матрица прав доступа сотрудника к разделу договоров."""

    SCOPE_ALL = 'all'
    SCOPE_BY_LEVEL = 'by_level'
    SCOPE_ONLY_SELECTED = 'only_selected'

    SCOPE_CHOICES = [
        (SCOPE_ALL, 'Полный доступ (все договоры)'),
        (SCOPE_BY_LEVEL, 'По уровню доступа (+ исключения и расширения)'),
        (SCOPE_ONLY_SELECTED, 'Только выбранные типы и/или контрагенты'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        verbose_name='Сотрудник',
        on_delete=models.CASCADE,
        related_name='contract_access',
    )
    is_active = models.BooleanField(verbose_name='Доступ активен', default=True)
    access_scope = models.CharField(
        verbose_name='Режим доступа',
        max_length=20,
        choices=SCOPE_CHOICES,
        default=SCOPE_BY_LEVEL,
    )
    max_access_level = models.ForeignKey(
        AccessLevel,
        verbose_name='Максимальный уровень доступа',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    allowed_types = models.ManyToManyField(
        TypeContract,
        verbose_name='Разрешённые типы договоров',
        blank=True,
        related_name='allowed_user_accesses',
    )
    allowed_counteragents = models.ManyToManyField(
        Counteragent,
        verbose_name='Разрешённые контрагенты',
        blank=True,
        related_name='allowed_contract_accesses',
    )
    denied_types = models.ManyToManyField(
        TypeContract,
        verbose_name='Запрещённые типы договоров',
        blank=True,
        related_name='denied_user_accesses',
    )
    denied_counteragents = models.ManyToManyField(
        Counteragent,
        verbose_name='Запрещённые контрагенты',
        blank=True,
        related_name='denied_contract_accesses',
    )
    can_view = models.BooleanField(verbose_name='Просмотр договоров', default=True)
    can_add = models.BooleanField(verbose_name='Создание договоров', default=False)
    can_edit = models.BooleanField(verbose_name='Редактирование договоров', default=False)
    can_delete = models.BooleanField(verbose_name='Удаление договоров', default=False)
    can_view_unpublished = models.BooleanField(verbose_name='Просмотр неопубликованных', default=False)
    can_report = models.BooleanField(verbose_name='Отчёты и экспорт Excel', default=False)
    comment = models.CharField(verbose_name='Примечание', max_length=255, blank=True, default='')
    updated_at = models.DateTimeField(verbose_name='Обновлено', auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='Кем обновлено',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_contract_accesses',
    )

    class Meta:
        verbose_name = 'Доступ к договорам'
        verbose_name_plural = 'Доступ к договорам'
        ordering = ['user__last_name', 'user__first_name']

    def __str__(self):
        return f'{self.user} ({self.get_access_scope_display()})'
