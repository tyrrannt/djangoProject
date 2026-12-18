import os
from datetime import datetime
from typing import Any
from urllib.parse import quote

from django import template
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse

register = template.Library()


@register.filter
def split(value, arg):
    """Разделяет строку по разделителю"""
    if not value:
        return []
    return value.split(arg)

@register.filter
def contains(value, arg):
    """Проверяет, содержит ли строка подстроку (регистронезависимо)"""
    if not value:
        return False
    return arg.lower() in value.lower()


@register.filter
def get_item(dictionary, key):
    """Получить значение из словаря по ключу"""
    if dictionary is None:
        return {}
    return dictionary.get(key, {})


@register.filter(name='abs')
def abs_filter(val):
    """Возвращает абсолютное значение числа (модуль).

    Args:
        val: Число или строка с числом.

    Returns:
        int | float: Модуль числа или исходное значение при ошибке.
    """
    try:
        return abs(int(val))
    except (ValueError, TypeError):
        try:
            return abs(float(val))
        except (ValueError, TypeError):
            return val



@register.filter
def get_job_name(user):
    """Получить название должности пользователя"""
    try:
        if user.user_work_profile and user.user_work_profile.job:
            return user.user_work_profile.job.name
    except:
        pass
    return 'Должность не указана'


@register.filter
def is_commander(user):
    """Проверить, является ли пользователь командиром"""
    try:
        if user.user_work_profile and user.user_work_profile.job:
            job_name = user.user_work_profile.job.name.lower()
            return 'командир' in job_name
    except:
        pass
    return False


@register.simple_tag
def get_file_icon(file_extension):
    file_icons = {
        'pdf': 'far fa-file-pdf',
        'doc': 'far fa-file-word',
        'docx': 'far fa-file-word',
        'xls': 'far fa-file-excel',
        'xlsx': 'far fa-file-excel',
        'jpg': 'far fa-file-image',
        'jpeg': 'far fa-file-image',
        'png': 'far fa-file-image',
        'txt': 'far fa-file-alt',
        'zip': 'far fa-file-archive',
        'rar': 'far fa-file-archive',
        'mp3': 'far fa-file-audio',
        'mp4': 'far fa-file-video',
        'ppt': 'far fa-file-powerpoint',
        'pptx': 'far fa-file-powerpoint',
        'default': 'far fa-file'
    }
    return file_icons.get(file_extension, file_icons['default'])


@register.filter
def split(value, delimiter):
    """Разделяет строку по разделителю и возвращает список."""
    return value.split(delimiter)


@register.filter
def basename(value):
    """Возвращает имя файла из полного пути."""
    return os.path.basename(value)


@register.filter
def url_encode(value):
    return quote(value)


@register.filter
def content_type_id(obj):
    return ContentType.objects.get_for_model(obj).id


def media_folder_products(string):
    """
    Автоматически добавляет относительный URL-путь к медиафайлам продуктов
    products_images/product1.jpg --> /media/products_images/product1.jpg
    """
    if not string:
        string = ""
    return f"{settings.MEDIA_URL}{string}"


def empty_item(string):
    """
    :param string: Входная строка, которую нужно проверить на пустоту.
    :return: Возвращает входную строку, если она не пуста, иначе возвращает пустую строку ('').
    """
    return string or ""


@register.filter
def FIO_format(value: Any, reverse: bool = False) -> str:
    """
    Форматирует ФИО в виде:
      - Обычный: "Фамилия И.О."
      - Reverse:  "И.О. Фамилия"

    Поддерживает 1–3 части имени. Лишние части игнорируются.
    Пустые строки, None и некорректные значения обрабатываются корректно.
    """
    if not value:
        return ""

    if isinstance(value, str):
        raw_str = value
    elif hasattr(value, 'title') and isinstance(value.title, str) and value.title:
        raw_str = value.title
    elif hasattr(value, 'get_full_name') and callable(value.get_full_name) and value.get_full_name():
        raw_str = str(value.get_full_name())
    elif hasattr(value, 'username') and isinstance(value.username, str) and value.username:
        raw_str = value.username
    else:
        raw_str = str(value)

    # Приводим к строке и разбиваем по пробелам, удаляя пустые
    parts = raw_str.strip().split()
    parts = [part for part in parts if part]

    if not parts:
        return ""

    if len(parts) == 1:
        return parts[0]
    elif len(parts) == 2:
        return f"{parts[0]} {parts[1][0]}."
    else:  # len >= 3
        last_name, first_name, patronymic = parts[0], parts[1], parts[2]
        formatted = f"{first_name[0]}.{patronymic[0]}." if not reverse else f"{last_name}"
        if reverse:
            return f"{first_name[0]}.{patronymic[0]}. {last_name}"
        else:
            return f"{last_name} {first_name[0]}.{patronymic[0]}."


@register.filter(name="short_job")
def short_job(value: Any, mode: str = "standard") -> str:
    """Форматирует наименование должности сотрудника в краткий общепринятый авиационный вид.

    Применяет точные отраслевые авиационные сокращения (напр. «КВС Ми-8», «2П Ми-8»,
    «Б/М-инструктор Ми-8», «Авиатехник по экспл. ВС») для компактного вывода в шаблонах.

    Args:
        value (Any): Исходное наименование должности или объект Job.
        mode (str): Режим сокращения: 'standard' (по умолчанию) или 'ultra'.

    Returns:
        str: Краткое наименование должности.
    """
    try:
        from flight_planning.services import format_short_job
        return format_short_job(value, mode=mode)
    except Exception:
        return str(value or "")



@register.simple_tag()
def multiply(first, second, *args, **kwargs):
    """Возвращает произведение двух чисел в виде кастомного шаблонного фильтра Django.

    Кастомный фильтр для использования в шаблонах Django. Принимает два аргумента —
    первый и второй множители — и возвращает их произведение. Может использоваться
    в HTML-шаблонах для выполнения простых арифметических операций без предварительного
    вычисления значений в представлении (view).

    Поддерживает передачу дополнительных позиционных (*args) и именованных (**kwargs)
    аргументов для возможного расширения функциональности (например, локализация,
    форматирование результата), хотя в текущей реализации они не используются.

    Внимание: фильтр не выполняет проверку типов. Если переданные значения не поддерживают
    операцию умножения, будет выброшено исключение во время рендеринга шаблона.

    Args:
        first (int | float): Первый множитель. Ожидается числовое значение.
        second (int | float): Второй множитель. Ожидается числовое значение.
        *args: Дополнительные позиционные аргументы (не используются).
        **kwargs: Дополнительные именованные аргументы (не используются).

    Returns:
        int | float: Результат умножения `first` на `second`. Тип зависит от входных данных
        (например, умножение целых даст int, смешанные типы могут привести к float).

    Raises:
        TypeError: Может быть выброшено, если `first` или `second` не являются
                   типами, поддерживающими операцию умножения (например, str, None).

    Example:
        В шаблоне Django:
        {% load custom %}
        {{ 5|multiply:3 }}  <!-- выведет 15 -->

        Также можно использовать с переменными:
        {{ value|multiply:2 }}

    Note:
        Убедитесь, что в шаблоне загружены кастомные теги:
        {% load custom %}
    """
    return first * second


@register.filter(name="has_group")
def has_group(user, group_name):
    """Проверяет, состоит ли пользователь в группе Django с указанным именем.

    Кастомный шаблонный фильтр для Django, используемый в HTML-шаблонах
    для управления отображением элементов интерфейса на основе принадлежности
    пользователя к определённой группе (например, 'Managers', 'Editors' и т.д.).

    Фильтр работает через связь Many-to-Many между моделью User и Group
    (auth.Group). Выполняет запрос к базе данных: проверяет существование
    связи пользователя с группой, имеющей заданное имя. Используется метод
    `.exists()`, который эффективен по производительности, так как возвращает
    булево значение и останавливает выполнение запроса при первом совпадении.

    Пример использования в шаблоне:
        {% if request.user|has_group:"Managers" %}
            <a href="/admin/">Админ-панель</a>
        {% endif %}

    Args:
        user (django.contrib.auth.models.User): Объект пользователя,
            полученный, например, из `request.user`. Должен быть экземпляром
            модели User из Django auth.
        group_name (str): Название группы (соответствует полю `name` в таблице `auth_group`).

    Returns:
        bool: True, если пользователь состоит в группе с указанным именем;
              False в противном случае.

    Raises:
        Никакие исключения не выбрасываются. Если пользователь анонимный
        (AnonymousUser), метод `.groups.filter(...)` вернёт пустой QuerySet,
        и результат будет False — поведение безопасно.

    Note:
        Убедитесь, что в шаблоне загружены кастомные теги:
        {% load custom %}
    """
    # return user.groups.filter(name=group_name).exists()
    # Если групп еще нет в памяти объекта user — достаем их разом за 1 запрос
    if not hasattr(user, '_group_names_cache'):
        user._group_names_cache = [group.name for group in user.groups.all()]

    # Теперь все последующие проверки в шаблоне работают мгновенно из оперативки
    return group_name in user._group_names_cache


@register.filter(name="change_key")
def change_key(key2):
    result_dict = {
        "value": "Наименование компании",
        "inn": "ИНН",
        "kpp": "КПП",
        "ogrn": "ОГРН",
        "ogrn_date": "Дата выдачи ОГРН",
        "hid": "Внутренний идентификатор",
        "type": "Тип организации",
        "name": "Наименование",
        "full_with_opf": "полное наименование",
        "short_with_opf": "краткое наименование",
        "okato": "Код ОКАТО",
        "oktmo": "Код ОКМО",
        "okpo": "Код ОКПО",
        "okogu": "Код ОКОГУ",
        "okfs": "Код ОКФС",
        "okved": "Код ОКВЭД",
        "okved_type": "Версия справочника ОКВЭД (2001 или 2014)",
        "opf": "Организационно-правовая форма",
        "management": "Руководитель",
        "name": "ФИО руководителя",
        "post": "должность руководителя",
        "branch_count": "Количество филиалов",
        "branch_type": "Тип подразделения",
        "address": "Адрес",
        "source": "адрес одной строкой как в ЕГРЮЛ",
        "qc": "код проверки адреса",
        "state": "Состояние",
        "actuality_date": "дата последних изменений",
        "registration_date": "дата регистрации",
        "liquidation_date": "дата ликвидации",
        "unrestricted_value": "Наименование",
        "postal_code": "Почтовый индекс",
        "country": "Страна",
        "country_iso_code": "Код страны",
        "federal_district": "Округ",
        "city": "Город",
        "city_type": "Наименование",
        "city_type_full": "Полное наименование",
        "full": "Полное наименование",
        "short": "Краткое наименование",
        "geo_lat": "Географическая привязка",
        "geo_lon": "Географическая привязка",
        "house": "Дом",
        "street": "Улица",
        "street_type": "Тип",
        "street_type_full": "Полное наименование",
        "floor": "Этаж",
        "metro": "Метро",
        "finance": "Налоговый режим",
        "phones": "Телефон",
        "emails": "Электронная почта",
        "timezone": "Часовой пояс",
        "tax_office": "Код налогового органа",
        "region": "Регион",
        "region_type": "Тип региона",
        "region_type_full": "Полное наименование региона",
        "status": "Статус",
        "code": "Код",
        "data": "Данные",
        "fio": "ФИО",
        "surname": "Фамилия",
        "patronymic": "Отчество",
    }
    result = result_dict[key2] if key2 in result_dict else ""
    return result if result != "" else key2


@register.filter(name="change_value")
def change_value(key, value):
    result_dict = {
        "LEGAL": "юридическое лицо",
        "INDIVIDUAL": "индивидуальный предприниматель",
        "MAIN": "головная организация",
        "BRANCH": "филиал",
        "ACTIVE": "действующая",
        "LIQUIDATING": "ликвидируется",
        "LIQUIDATED": "ликвидирована",
        "BANKRUPT": "банкротство",
        "REORGANIZING": "в процессе присоединения к другому юрлицу, с последующей ликвидацией",
    }
    try:
        result = result_dict[value]
        return result
    except TypeError:
        result = value
    except KeyError:
        result = value
    if key in ["actuality_date", "registration_date", "liquidation_date", "issue_date", "valid_from",
               "valid_to", "ogrn_date", ]:
        ts = int(value) / 1000
        print(ts)
        result = datetime.fromtimestamp(ts).strftime('%d.%m.%Y %H:%M:%S')
    return result


@register.filter(name="date_from_timestamp")
def date_from_timestamp(value: Any) -> str:
    """Преобразует числовой timestamp (в миллисекундах или секундах) в дату формата ДД.ММ.ГГГГ.

    Args:
        value (Any): Числовой timestamp в миллисекундах (формат DaData) или секундах, либо строка.

    Returns:
        str: Строка с датой в формате 'dd.mm.YYYY' либо исходное значение/пустая строка при ошибке.
    """
    if not value:
        return ""
    try:
        ts = float(value)
        # Если передан timestamp в миллисекундах (13 знаков)
        if ts > 1e11:
            ts = ts / 1000.0
        return datetime.fromtimestamp(ts).strftime("%d.%m.%Y")
    except (ValueError, TypeError, OSError):
        return str(value) if value else ""


@register.filter(name="format_bytes")
def format_bytes(size: int | float) -> str:
    """Форматирует размер файла в байтах в человекочитаемый вид (Кб, Мб, Гб).

    Args:
        size (int | float): Размер в байтах.

    Returns:
        str: Форматированная строка с единицей измерения.
    """
    try:
        power = 2 ** 10
        n = 0
        power_labels = {0: '', 1: 'К', 2: 'M', 3: 'Г', 4: 'Т'}
        size_val = float(size)
        while size_val > power and n < 4:
            size_val /= power
            n += 1
        return f"{size_val:.2f} {power_labels[n]}б"
    except (ValueError, TypeError):
        return str(size) if size else "0 б"


@register.filter(name="filename")
def filename(value: Any) -> str:
    """Извлекает базовое имя файла из поля FileField / FieldFile.

    Args:
        value (Any): Объект файла Django или путь.

    Returns:
        str: Имя файла или сообщение об отсутствии.
    """
    try:
        return os.path.basename(value.file.name)
    except (FileNotFoundError, AttributeError, ValueError):
        if hasattr(value, 'name') and value.name:
            return os.path.basename(value.name)
        return 'Файл отсутствует'



@register.filter
def get_key(dictionary, key):
    return dictionary.get(key, 0)


@register.filter
def get_url(obj, url_name):
    """
    Универсальный фильтр для получения URL по имени маршрута.
    """
    if hasattr(obj, 'pk') and obj.pk:
        try:
            return reverse(url_name, args=[obj.pk])
        except:
            pass
    return '#'


@register.filter
def index(list_, index):
    """Возвращает элемент списка по индексу."""
    try:
        return list_[index]
    except (IndexError, TypeError):
        return ""


@register.filter
def div(value, arg):
    """Делит value на arg с обработкой нуля"""
    try:
        return float(value) / float(arg)
    except (ValueError, ZeroDivisionError):
        return 0


@register.filter(name='get_trip_type_display')
def get_trip_type_display(value):
    trip_types = {
        '1': 'Служебная поездка',
        '2': 'Командировка'
    }
    return trip_types.get(value, 'Неизвестный тип')


@register.simple_tag
def static_version(path):
    """
    Возвращает URL статического файла с query-параметром версии (на основе mtime файла):
    /static/admin_templates/js/flight_planning.js?v=1724687220
    При изменении файла на сервере mtime автоматически обновляется,
    гарантируя загрузку свежей версии в браузерах пользователей без необходимости ручной очистки кэша.
    """
    from django.templatetags.static import static
    import pathlib

    url = static(path)
    clean_path = str(path).lstrip('/')

    full_path = None
    for s_dir in getattr(settings, 'STATICFILES_DIRS', []):
        p = pathlib.Path(s_dir) / clean_path
        if p.is_file():
            full_path = p
            break

    if not full_path and getattr(settings, 'STATIC_ROOT', None):
        p = pathlib.Path(settings.STATIC_ROOT) / clean_path
        if p.is_file():
            full_path = p

    if not full_path:
        p = pathlib.Path(settings.BASE_DIR) / 'static' / clean_path
        if p.is_file():
            full_path = p

    if full_path and os.path.exists(full_path):
        try:
            mtime = int(os.path.getmtime(full_path))
            return f"{url}?v={mtime}"
        except OSError:
            pass

    app_version = getattr(settings, 'STATIC_VERSION', getattr(settings, 'APP_VERSION', '1.0'))
    return f"{url}?v={app_version}"


@register.filter(name="can_view_flight_planning")
def filter_can_view_flight_planning(user) -> bool:
    """Шаблонный фильтр для проверки базовых прав доступа к разделу планирования полетов.

    Args:
        user (DataBaseUser): Объект текущего пользователя.

    Returns:
        bool: True при наличии доступа, иначе False.
    """
    try:
        from flight_planning.permissions import can_view_flight_planning
        return can_view_flight_planning(user)
    except Exception:
        return bool(user and user.is_authenticated and (user.is_superuser or user.groups.filter(name__in=["Планирование полетов", "Руководство полетов", "Летный состав"]).exists()))


@register.filter(name="can_view_my_schedule")
def filter_can_view_my_schedule(user) -> bool:
    """Шаблонный фильтр для проверки доступа к разделу «Мой график» (роль ЛПК или наличие в матрице)."""
    try:
        from flight_planning.permissions import can_view_my_schedule
        return can_view_my_schedule(user)
    except Exception:
        return bool(user and user.is_authenticated and user.is_superuser)


@register.filter(name="can_view_flight_reports")
def filter_can_view_flight_reports(user) -> bool:
    """Шаблонный фильтр для проверки прав доступа к аналитическим отчетам полетов.

    Args:
        user (DataBaseUser): Объект текущего пользователя.

    Returns:
        bool: True при наличии доступа к отчетам, иначе False.
    """
    try:
        from flight_planning.permissions import can_view_flight_reports
        return can_view_flight_reports(user)
    except Exception:
        return bool(user and user.is_authenticated and (user.is_superuser or user.groups.filter(name__in=["Планирование полетов", "Руководство полетов"]).exists()))


@register.filter(name="is_flight_planner")
def filter_is_flight_planner(user) -> bool:
    """Шаблонный фильтр для проверки прав диспетчера планирования полетов.

    Args:
        user (DataBaseUser): Объект текущего пользователя.

    Returns:
        bool: True при наличии прав планировщика, иначе False.
    """
    try:
        from flight_planning.permissions import is_flight_planner
        return is_flight_planner(user)
    except Exception:
        return bool(user and user.is_authenticated and (user.is_superuser or user.groups.filter(name="Планирование полетов").exists()))


@register.simple_tag(name="can_edit_target_checks")
@register.filter(name="can_edit_target_checks")
def can_edit_target_checks(user, target_employee) -> bool:
    """Шаблонный тег и фильтр для проверки права редактирования допусков конкретного сотрудника с учетом division_affiliation.

    Args:
        user: Текущий пользователь (request.user).
        target_employee: Целевой сотрудник, запись о котором проверяется.

    Returns:
        bool: True, если редактирование разрешено.
    """
    try:
        from flight_planning.permissions import can_edit_checks_for_employee
        return can_edit_checks_for_employee(user, target_employee)
    except Exception:
        return False


@register.simple_tag(name="can_edit_target_status")
@register.filter(name="can_edit_target_status")
def can_edit_target_status(user, target_employee) -> bool:
    """Шаблонный тег и фильтр для проверки права редактирования состояний конкретного сотрудника с учетом division_affiliation.

    Args:
        user: Текущий пользователь (request.user).
        target_employee: Целевой сотрудник, запись о котором проверяется.

    Returns:
        bool: True, если редактирование разрешено.
    """
    try:
        from flight_planning.permissions import can_edit_employee_statuses
        return can_edit_employee_statuses(user, target_employee)
    except Exception:
        return False


@register.filter(name="can_view_contracts")
def can_view_contracts_filter(user) -> bool:
    """Проверяет, имеет ли пользователь доступ к просмотру договоров."""
    try:
        from contracts_app.services.access import ContractAccessService
        return ContractAccessService.can_view_contracts(user)
    except Exception:
        return bool(user and getattr(user, 'is_superuser', False))


@register.filter(name="can_add_contracts")
def can_add_contracts_filter(user) -> bool:
    """Проверяет, имеет ли пользователь право создавать договоры."""
    try:
        from contracts_app.services.access import ContractAccessService
        return ContractAccessService.can_add_contract(user)
    except Exception:
        return bool(user and getattr(user, 'is_superuser', False))


@register.filter(name="can_report_contracts")
def can_report_contracts_filter(user) -> bool:
    """Проверяет, имеет ли пользователь доступ к отчётам по договорам."""
    try:
        from contracts_app.services.access import ContractAccessService
        return ContractAccessService.can_view_reports(user)
    except Exception:
        return bool(user and getattr(user, 'is_superuser', False))


@register.filter(name="money_fmt")
def money_fmt(value: Any, decimals: int = 2) -> str:
    """Форматирует сумму с пробелами между тысячами и точкой перед копейками: XXX XXX XXX.XX."""
    try:
        num = float(value or 0)
        dec = int(decimals)
    except (TypeError, ValueError):
        return "0.00"
    return f"{num:,.{dec}f}".replace(",", "\u00a0")


@register.filter(name="can_view_report")
def can_view_report_filter(user, report_code: str) -> bool:
    """Проверяет, имеет ли пользователь доступ к просмотру отчёта по его коду."""
    try:
        from customers_app.services.report_access import ReportAccessService
        return ReportAccessService.can_view_report(user, str(report_code))
    except Exception:
        return bool(user and getattr(user, "is_superuser", False))


@register.filter(name="can_export_report")
def can_export_report_filter(user, report_code: str) -> bool:
    """Проверяет, имеет ли пользователь право экспорта отчёта по его коду."""
    try:
        from customers_app.services.report_access import ReportAccessService
        return ReportAccessService.can_export_report(user, str(report_code))
    except Exception:
        return bool(user and getattr(user, "is_superuser", False))


register.filter("has_group", has_group)
register.filter("multiply", multiply)
register.filter("empty_item", empty_item)
register.filter("media_folder_products", media_folder_products)


