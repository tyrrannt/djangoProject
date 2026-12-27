# models.py
import datetime
import pathlib
import uuid

from django.conf import settings
from django.core.cache import cache
from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone
import os

# from customers_app.models import DataBaseUser, Job


# Create your models here.

class PortalProperty(models.Model):
    UI_STYLE_STANDARD = 'standard'
    UI_STYLE_GLASS = 'glass'
    UI_STYLE_CHOICES = [
        (UI_STYLE_STANDARD, 'Стандарт 2026'),
        (UI_STYLE_GLASS, 'Стекло 2026 (Enterprise Glass)'),
    ]

    class Meta:
        verbose_name = 'Настройка'
        verbose_name_plural = 'Настройки'

    portal_name = models.CharField(verbose_name='Название портала', max_length=100, blank=True,
                                   default='ООО Авиакомпания "БАРКОЛ"')
    portal_paginator = models.IntegerField(verbose_name='Пагинация по умолчанию', default=10)
    portal_session = models.BigIntegerField(verbose_name='Длительность сессии', default=3600)
    mobile_app_version = models.CharField(verbose_name='Версия мобильного приложения', max_length=20, blank=True, default='1.0.0')
    ui_style = models.CharField(
        verbose_name='Стиль интерфейса по умолчанию',
        max_length=20,
        choices=UI_STYLE_CHOICES,
        default=UI_STYLE_STANDARD,
    )

    def __str__(self):
        return str(self.pk)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        cache.delete('portal_default_ui_style')

    def get_data(self):
        return {
            'portal_name': self.portal_name,
            'portal_paginator': self.portal_paginator,
            'portal_session': self.portal_session,
            'mobile_app_version': self.mobile_app_version,
            'ui_style': self.ui_style,
        }


class MetaMainMenu(models.Model):
    class Meta:
        abstract = True

    parent = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True)
    name = models.CharField(verbose_name='Название пункта меню', max_length=128, unique=True)
    url_address = models.CharField(verbose_name='URL адрес пункта', max_length=100)
    description = models.TextField(verbose_name='Описание пункта меню', blank=True)

    def __str__(self):
        if self.parent:
            return f'{self.parent}/{self.name}'
        else:
            return self.name


class MainMenu(MetaMainMenu):
    class Meta:
        verbose_name = 'Меню'
        verbose_name_plural = 'Меню'

    def __init__(self, *args, **kwargs):
        super(MainMenu, self).__init__(*args, **kwargs)


# ToDo: Доработать генератор меню
def make_menu():
    urls = ''
    items = MainMenu.objects.all()
    for item in items:
        urls = f'<li class="nav-parent"> <a class="nav-link" href="#"><i class="bx bx-file" aria-hidden="true">' \
               f'</i><span>{item}</span></a></li>'
    return urls


class BaseItems(models.Model):
    """
    Описание
        Класс BaseItems представляет собой базовый класс для моделей сущностей, содержащих уникальный номер (ref_key),
        код (code), название (name) и статус активности (active). Этот класс является абстрактным, что означает, что
        он не может быть создан напрямую и предназначен для наследования другими моделями.
    Поля
        ref_key: Уникальный номер сущности. Тип: строка (до 37 символов). Значение по умолчанию — пустая строка.
        code: Код сущности. Тип: строка (до 10 символов). Значение по умолчанию — пустая строка.
        name: Название сущности. Тип: строка (до 128 символов). Значение по умолчанию — пустая строка.
        active: Статус активности сущности. Тип: логический тип (True/False). Значение по умолчанию — True.
    Примечание
        Этот класс предназначен для наследования другими моделями, которые будут расширять или модифицировать его
        поля и поведение.
    """
    class Meta:
        abstract = True

    ref_key = models.CharField(verbose_name='Уникальный номер', max_length=37, default='', help_text='')
    code = models.CharField(verbose_name='Код', max_length=10, default='', help_text='')
    name = models.CharField(verbose_name='Название', max_length=128, default='')
    active = models.BooleanField(verbose_name='Активность', default=True)


class Notification(models.Model):
    class Meta:
        verbose_name = 'Уведомление'
        verbose_name_plural = 'Уведомления'
        ordering = ['name']
        unique_together = ('name', 'document_type', 'division_type')

    name = models.CharField(verbose_name='Наименование', max_length=128, default='')
    document_type = models.CharField(verbose_name='Тип документа', max_length=3, default='')
    division_type = models.CharField(verbose_name='Тип подразделения', max_length=128, default='')
    job_list = models.ManyToManyField('customers_app.Job', verbose_name='Список должностей', blank=True)
    count = models.IntegerField(verbose_name='Количество уведомлений', default=0)


def get_template_document_upload_path(instance, filename):
    """
    Генерирует путь для сохранения файла шаблона:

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
    upload_date = instance.start_date or timezone.now().date()
    if isinstance(upload_date, datetime.datetime):
        upload_date = upload_date.date()

    date_path = upload_date.strftime("%Y/%m/%d")

    return f"templates/documents/{date_path}/{unique_name}"


class TemplateDocument(models.Model):
    """
    Модель для хранения версионированных шаблонов документов
    """
    TEMPLATE_TYPES = [
        ('word', 'Microsoft Word'),
        ('excel', 'Microsoft Excel'),
        ('other', 'Другой тип'),
    ]

    # Основная информация
    name = models.CharField('Наименование шаблона', max_length=255)
    unique_code = models.SlugField('Уникальный код шаблона', max_length=100, unique=True)
    template_type = models.CharField('Тип шаблона', max_length=20, choices=TEMPLATE_TYPES, default='word')

    # Файл шаблона
    template_file = models.FileField(
        'Файл шаблона',
        upload_to=get_template_document_upload_path,
        help_text='Поддерживаются форматы: .docx, .xlsx, .doc, .xls'
    )

    # Период действия
    start_date = models.DateTimeField('Дата начала использования', default=timezone.now)
    end_date = models.DateTimeField('Дата окончания использования', null=True, blank=True)

    # Метаданные
    is_active = models.BooleanField('Активен', default=True)
    version = models.PositiveIntegerField('Версия', default=1)
    created_at = models.DateTimeField('Дата создания', auto_now_add=True)
    updated_at = models.DateTimeField('Дата обновления', auto_now=True)

    # Дополнительная информация
    description = models.TextField('Описание', blank=True)
    created_by = models.ForeignKey(
        'customers_app.DataBaseUser',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name='Создал'
    )

    class Meta:
        verbose_name = 'Шаблон документа'
        verbose_name_plural = 'Шаблоны документов'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['unique_code', 'is_active']),
            models.Index(fields=['start_date', 'end_date']),
        ]

    def __str__(self):
        return f"{self.name} (v{self.version}) - {self.unique_code}"

    def clean(self):
        """Валидация дат и файлов"""
        if self.end_date and self.end_date <= self.start_date:
            raise ValidationError('Дата окончания должна быть позже даты начала')

        # Проверка расширения файла
        if self.template_file:
            ext = os.path.splitext(self.template_file.name)[1].lower()
            valid_extensions = ['.docx', '.xlsx', '.doc', '.xls']
            if ext not in valid_extensions:
                raise ValidationError(f'Неподдерживаемый формат файла. Разрешены: {", ".join(valid_extensions)}')

    def save(self, *args, **kwargs):
        """Автоматическое управление версиями и активностью"""
        # Если это новый шаблон с таким же unique_code
        if not self.pk:
            last_template = TemplateDocument.objects.filter(
                unique_code=self.unique_code
            ).order_by('-version').first()

            if last_template:
                self.version = last_template.version + 1
                # Деактивируем предыдущие активные шаблоны
                TemplateDocument.objects.filter(
                    unique_code=self.unique_code,
                    is_active=True
                ).update(is_active=False)

        self.full_clean()
        super().save(*args, **kwargs)

    @classmethod
    def get_active_template(cls, unique_code):
        """
        Получить активный шаблон по уникальному коду на текущий момент
        """
        now = timezone.now()
        return cls.objects.filter(
            unique_code=unique_code,
            is_active=True,
            start_date__lte=now,
        ).exclude(
            end_date__lt=now
        ).first()

    @property
    def is_currently_valid(self):
        """Проверяет, действителен ли шаблон сейчас"""
        now = timezone.now()
        return (self.start_date <= now and
                (self.end_date is None or self.end_date > now) and
                self.is_active)


class WebTerminalSession(models.Model):
    """Модель аудита интерактивных сессий веб-терминала управления сервером.

    Фиксирует факты подключения суперадминистраторов к PTY (bash / tmux),
    время активности, длительность работы и сетевой адрес клиента для обеспечения
    информационной безопасности и сквозного аудита действий на сервере.

    Attributes:
        user (models.ForeignKey): Аутентифицированный пользователь (суперадминистратор).
        ip_address (models.CharField): IP-адрес клиентского подключения.
        user_agent (models.CharField): Клиентский браузер (User-Agent).
        tab_id (models.CharField): Идентификатор вкладки терминала.
        is_tmux (models.BooleanField): Флаг использования устойчивой сессии tmux.
        started_at (models.DateTimeField): Время открытия PTY-сессии.
        ended_at (models.DateTimeField): Время закрытия сессии.
        duration_seconds (models.IntegerField): Длительность сессии в секундах.
        close_code (models.IntegerField): WebSocket код закрытия соединения.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Пользователь",
        related_name="terminal_sessions",
    )
    ip_address = models.CharField(
        max_length=64,
        default="127.0.0.1",
        verbose_name="IP-адрес клиента",
    )
    user_agent = models.CharField(
        max_length=512,
        blank=True,
        default="",
        verbose_name="User-Agent",
    )
    tab_id = models.CharField(
        max_length=32,
        default="tab_1",
        verbose_name="Идентификатор вкладки",
    )
    is_tmux = models.BooleanField(
        default=False,
        verbose_name="Сессия tmux",
        help_text="Использовалась ли устойчивая сессия tmux",
    )
    started_at = models.DateTimeField(
        default=timezone.now,
        verbose_name="Время начала",
        db_index=True,
    )
    ended_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Время завершения",
    )
    duration_seconds = models.IntegerField(
        null=True,
        blank=True,
        verbose_name="Длительность (сек)",
    )
    close_code = models.IntegerField(
        null=True,
        blank=True,
        verbose_name="Код закрытия",
    )

    class Meta:
        verbose_name = "Сессия веб-терминала"
        verbose_name_plural = "Сессии веб-терминала"
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["-started_at"]),
            models.Index(fields=["user", "-started_at"]),
        ]

    def __str__(self) -> str:
        """Строковое представление сессии терминала.

        Returns:
            str: Информация о пользователе и времени подключения.
        """
        username = self.user.username if self.user else "Anonymous"
        start_str = self.started_at.strftime("%Y-%m-%d %H:%M:%S")
        mode = "tmux" if self.is_tmux else "bash"
        return f"{username} [{mode}] ({start_str})"

    def calculate_duration(self) -> None:
        """Вычисляет и сохраняет длительность сессии на основе started_at и ended_at."""
        if self.started_at and self.ended_at:
            delta = self.ended_at - self.started_at
            self.duration_seconds = max(0, int(delta.total_seconds()))


class PortalHoliday(models.Model):
    """Гибкая модель праздничных и профессиональных дней оформления портала БАРКОЛ."""

    DATE_RULE_CHOICES = [
        ("fixed", "Фиксированная дата (месяц/день)"),
        ("range", "Диапазон дат (с ... по ...)"),
        ("nth_weekday", "N-й день недели месяца"),
        ("day_of_year", "День года по номеру (1..366)"),
    ]

    WEEKDAY_CHOICES = [
        (0, "Понедельник"),
        (1, "Вторник"),
        (2, "Среда"),
        (3, "Четверг"),
        (4, "Пятница"),
        (5, "Суббота"),
        (6, "Воскресенье"),
    ]

    EFFECT_CHOICES = [
        ("none", "Без анимации"),
        ("snowflakes", "Снежинки (6-лучевые)"),
        ("petals", "Парящие лепестки"),
        ("sparks", "Золотые искры (вверх)"),
        ("stars", "Мерцающие звёзды"),
        ("confetti", "Праздничное конфетти"),
        ("sparkles", "Мерцающие огоньки/искорки"),
    ]

    INTENSITY_CHOICES = [
        ("low", "Лёгкая"),
        ("medium", "Средняя"),
        ("high", "Насыщенная"),
    ]

    ACCENT_CHOICES = [
        ("new_year", "Новогодний (ледяной синий)"),
        ("sky", "Небесный / Авиационный"),
        ("navy", "Торжественный синий"),
        ("rose", "Весенний розовый"),
        ("victory", "Победный золотой"),
        ("birthday", "День рождения (золотой)"),
        ("pro", "Профессиональный (изумрудный)"),
    ]

    name = models.CharField(
        max_length=150,
        verbose_name="Название / поздравление",
        help_text="Показывается во всплывающей подсказке кнопки в шапке.",
    )
    slug = models.SlugField(
        max_length=64,
        unique=True,
        verbose_name="Код (slug)",
        help_text="Используется для предпросмотра: /?holiday_preview=<slug>",
    )
    badge_text = models.CharField(
        max_length=60,
        verbose_name="Короткий текст на пилюле",
    )
    icon = models.CharField(
        max_length=16,
        default="🎉",
        verbose_name="Эмодзи / иконка",
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name="Включён",
    )

    date_rule = models.CharField(
        max_length=20,
        choices=DATE_RULE_CHOICES,
        default="fixed",
        verbose_name="Правило даты",
    )
    start_month = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Месяц (начала)", help_text="1–12"
    )
    start_day = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="День (начала)", help_text="1–31"
    )
    end_month = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Месяц окончания", help_text="Только для диапазона (1–12)"
    )
    end_day = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="День окончания", help_text="Только для диапазона (1–31)"
    )
    weekday = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=WEEKDAY_CHOICES, verbose_name="День недели"
    )
    nth_week = models.SmallIntegerField(
        null=True,
        blank=True,
        verbose_name="Номер недели",
        help_text="1..4 или -1 (последний в месяце)",
    )
    day_of_year_num = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name="Номер дня в году",
        help_text="Например, 256 для Дня программиста",
    )

    effect = models.CharField(
        max_length=24,
        choices=EFFECT_CHOICES,
        default="sparkles",
        verbose_name="Спецэффект",
    )
    intensity = models.CharField(
        max_length=16,
        choices=INTENSITY_CHOICES,
        default="medium",
        verbose_name="Интенсивность",
    )
    has_garland = models.BooleanField(
        default=False,
        verbose_name="Новогодняя гирлянда",
    )
    has_victory_ribbon = models.BooleanField(
        default=False,
        verbose_name="Георгиевская лента",
    )
    accent = models.CharField(
        max_length=24,
        choices=ACCENT_CHOICES,
        default="sky",
        verbose_name="Цветовой акцент пилюли",
    )

    target_keywords = models.TextField(
        blank=True,
        default="",
        verbose_name="Ключевые слова должностей/отделов",
        help_text="Через запятую (в нижнем регистре). Если пусто — праздник общий для всех сотрудников.",
    )
    priority = models.PositiveSmallIntegerField(
        default=50,
        verbose_name="Приоритет",
        help_text="Выше значение — важнее при совпадении дат (общие: 50, проф.: 70).",
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Обновлено")

    class Meta:
        verbose_name = "Праздничное оформление"
        verbose_name_plural = "Праздничные оформления"
        ordering = ["-priority", "start_month", "start_day", "name"]

    def __str__(self) -> str:
        return f"{self.icon} {self.badge_text} ({self.slug})"

    def matches_date(self, ref_date) -> bool:
        """Проверяет, попадает ли дата ref_date под правило праздника."""
        import calendar
        import datetime

        if not ref_date:
            return False
        md = (ref_date.month, ref_date.day)

        if self.date_rule == "fixed":
            return bool(self.start_month and self.start_day and md == (self.start_month, self.start_day))

        if self.date_rule == "range":
            if not (self.start_month and self.start_day and self.end_month and self.end_day):
                return False
            start_md = (self.start_month, self.start_day)
            end_md = (self.end_month, self.end_day)
            if start_md <= end_md:
                return start_md <= md <= end_md
            # Переход через Новый год (например 15.12 – 14.01)
            return md >= start_md or md <= end_md

        if self.date_rule == "nth_weekday":
            if not (self.start_month and self.weekday is not None and self.nth_week):
                return False
            if ref_date.month != self.start_month or ref_date.weekday() != self.weekday:
                return False
            last_day = calendar.monthrange(ref_date.year, self.start_month)[1]
            if self.nth_week > 0:
                matches = [
                    d
                    for d in range(1, last_day + 1)
                    if datetime.date(ref_date.year, self.start_month, d).weekday() == self.weekday
                ]
                return 0 < self.nth_week <= len(matches) and ref_date.day == matches[self.nth_week - 1]
            matches_rev = [
                d
                for d in range(last_day, 0, -1)
                if datetime.date(ref_date.year, self.start_month, d).weekday() == self.weekday
            ]
            idx = abs(self.nth_week) - 1
            return idx < len(matches_rev) and ref_date.day == matches_rev[idx]

        if self.date_rule == "day_of_year":
            if not self.day_of_year_num:
                return False
            target = datetime.date(ref_date.year, 1, 1) + datetime.timedelta(days=self.day_of_year_num - 1)
            return ref_date == target

        return False

    def matches_user_role(self, role_blob: str) -> bool:
        """Проверяет, подходит ли праздник сотруднику по его должности/подразделению."""
        raw = (self.target_keywords or "").strip()
        if not raw:
            return True
        if not role_blob:
            return False
        keywords = [kw.strip().lower() for kw in raw.split(",") if kw.strip()]
        return any(kw in role_blob for kw in keywords)

    def to_context_dict(self, *, is_preview: bool = False, force_garland: bool = False) -> dict:
        return {
            "key": self.slug,
            "title": self.name,
            "badge_text": self.badge_text,
            "icon": self.icon,
            "effect": self.effect,
            "intensity": self.intensity,
            "accent": self.accent,
            "has_garland": bool(self.has_garland or force_garland),
            "has_victory_ribbon": bool(self.has_victory_ribbon),
            "is_preview": is_preview,
        }

    def save(self, *args, **kwargs):
        from django.core.cache import cache

        super().save(*args, **kwargs)
        cache.delete("portal_holidays_active_list_v1")

    def delete(self, *args, **kwargs):
        from django.core.cache import cache

        res = super().delete(*args, **kwargs)
        cache.delete("portal_holidays_active_list_v1")
        return res


class PortalEmailTemplate(models.Model):
    """Единые корпоративные шаблоны email-писем портала БАРКОЛ (4 категории)."""

    CATEGORY_CHOICES = [
        ("general_holiday", "Общие праздники"),
        ("personal_holiday", "Персональные / профессиональные"),
        ("birthday", "День рождения"),
        ("official_notice", "Официальное уведомление"),
    ]

    slug = models.SlugField(
        max_length=64,
        unique=True,
        verbose_name="Код шаблона (slug)",
    )
    name = models.CharField(
        max_length=150,
        verbose_name="Название шаблона",
    )
    category = models.CharField(
        max_length=32,
        choices=CATEGORY_CHOICES,
        default="official_notice",
        verbose_name="Категория",
    )
    subject = models.CharField(
        max_length=200,
        verbose_name="Тема письма",
        help_text="Доступны переменные: {fio}, {first_name}, {surname}, {job}, {division}, {holiday_name}",
    )
    headline = models.CharField(
        max_length=200,
        verbose_name="Заголовок внутри письма",
    )
    body_text = models.TextField(
        verbose_name="Текст письма (резервный / базовый)",
        help_text="Используется напрямую или как fallback при недоступности локального AI.",
    )
    button_text = models.CharField(
        max_length=80,
        blank=True,
        default="",
        verbose_name="Текст кнопки (необязательно)",
    )
    button_url = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Ссылка кнопки (необязательно)",
    )
    signature = models.CharField(
        max_length=200,
        blank=True,
        default="С уважением, коллектив авиакомпании «БАРКОЛ»",
        verbose_name="Подпись",
    )
    use_ai_greeting = models.BooleanField(
        default=False,
        verbose_name="Использовать AI-генерацию текста",
        help_text="Если локальный AI недоступен, автоматически подставится шаблонный текст.",
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name="Активен",
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Обновлено")

    class Meta:
        verbose_name = "Шаблон корпоративного письма"
        verbose_name_plural = "Шаблоны корпоративных писем"
        ordering = ["category", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_category_display()})"



