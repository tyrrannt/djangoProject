from typing import Dict, Tuple

from django.apps import apps
from django.core.cache import cache
from django.db.models import Q

from contracts_app.models import Contract
from customers_app.models import Posts
from hrdepartment_app.models import (
    ApprovalOficialMemoProcess,
    DocumentsJobDescription, CreatingTeam, BusinessProcessRoutes,
)
from core import logger
from django.urls import resolve, Resolver404
from django.utils import timezone
from django.utils.translation import gettext as _

from administration_app.utils import get_device_info


BREADCRUMB_MAPPING: Dict[str, str] = {
    # Корневые разделы
    "users": "Пользователи",
    "contracts": "Договоры",
    "hr": "Кадры и документация",
    "flight": "Лётное производство",
    "finance": "Финансы",
    "mail": "Корпоративная почта",
    "tasks": "Задачи",
    "tickets": "Добровольные сообщения (СДС)",
    "surveys": "Опросы",
    "testing": "Тестирование",
    "logistics": "Логистика и СЭД",
    "docflow": "СЭД",
    "map": "Карты",
    "chat": "Чат",
    "pass": "Менеджер паролей",
    "portal": "Администрирование",
    "event": "Мероприятия",
    "events": "Мероприятия",
    "equipment": "Оборудование и ПТД",
    "ias": "ИАС",
    "help": "Справка",
    # Подразделы и отчёты
    "forms": "Формы",
    "advanced": "Дополнительно",
    "profile": "Профиль",
    "settings": "Настройки",
    "access": "Доступ к договорам",
    "blank": "Бланки",
    "guidance_documents": "Руководящие документы",
    "medical": "Медицинские направления",
    "operational": "Нормативные акты",
    "jobdescription": "Должностные инструкции",
    "briefings": "Инструктажи",
    "labor_protection_instructions": "Инструкции по ТО ВС",
    "provisions": "Положения",
    "order": "Приказы",
    "labor_protection": "Процедуры по охране труда",
    "staff": "Список пользователей",
    "team": "Старшие бригад",
    "creatingteam": "Бригады",
    "report": "Отчёты",
    "reports": "Отчёты",
    "jobs": "Должности",
    "harmful": "Вредные условия труда",
    "typedocuments": "Типы документов",
    "typecontracts": "Типы договоров",
    "typepropertys": "Типы имущества",
    "estate": "Имущество",
    "divisions": "Подразделения",
    "counteragent": "Контрагенты",
    "counteragents": "Контрагенты",
    "documents": "Документы",
    "purpose": "Цели служебных поездок",
    "medicalorg": "Медицинские организации",
    "place": "Места назначения",
    "student_agreement": "Ученические договоры",
    "bpmemo": "Бизнес-процесс",
    "memo": "Служебные записки",
    "lock-screen": "Блокировка экрана",
    "password_change": "Смена пароля",
    "timesheet": "Табель",
    "matrix": "Матрица планирования",
    "checks": "Периодические проверки",
    "my-schedule": "Мой график",
    "my-assignments": "Мои назначения",
    "weather": "Метеоцентр",
    "apartments": "Проживание",
    "aircraft-hours": "Налёт ВС",
    "aircraft-locations": "Локации ВС",
    "aircraft-types": "Типы ВС",
    "employee-checks": "Проверки сотрудников",
    "employee-statuses": "Состояния персонала",
    "mpd": "МПД",
    "mpds": "МПД",
    "overdrafts": "Овердрафты",
    "credits": "Кредитные линии",
    "key-rates": "Ключевая ставка ЦБ",
    "calendar": "Платёжный календарь",
    "compose": "Новое письмо",
    "mailboxes": "Почтовые ящики",
    "print-settings": "Настройки печати",
    "contacts": "Контакты",
    "templates": "Шаблоны",
    "holidays": "Праздники и шаблоны писем",
    "monitoring": "Мониторинг сервера",
    "celery": "Мониторинг Celery",
    "terminal": "Веб-терминал",
    "property": "Настройки портала",
    "ssl-converter": "Конвертер SSL",
    "my-ip": "Мой IP",
    "odata": "Запросы 1С OData",
    "reports-access": "Доступ к отчётам",
    "dashboard": "Дашборд руководителя",
    "payroll-reports": "Аналитика ФОТ",
    "tariffication": "Тарификация",
    "payslip": "Расчётный листок",
    "outfit-card": "Карты-наряды",
    "outfit_cards": "Карты-наряды",
    "crs-certificates": "Сертификаты CRS",
    "poa": "Доверенности",
    "poas": "Доверенности",
    "expense": "Расходы",
    "expenses": "Расходы",
    "seasonality-report": "Сезонность отпусков",
    "seasonality_report": "Сезонность отпусков",
    "quarterly-bonus": "Квартальная премия",
    "onboarding": "Приём сотрудников",
    "org-structure": "Оргструктура",
    "orgstructure": "Оргструктура",
    "structure-editor": "Редактор структуры",
    "verifications": "Сверки и поверки",
    "verification-dates": "Даты проверок",
    "locations": "Местонахождения",
    "transfers": "Перемещения",
    "trips": "Рейсы",
    "packages": "Посылки",
    "game": "БАРКОЛ Тетрис",
    "kanban": "Канбан-доска",
    "subtasks": "Подзадачи",
    "lectures": "Лекции",
    "videos": "Видеоматериалы",
    "questions": "Вопросы",
    "results": "Результаты",
    "attempts": "Попытки",
    "notifications": "Уведомления",
    "waybill": "Накладная",
    # Типовые действия
    "create": "Создание",
    "add": "Добавление",
    "update": "Редактирование",
    "edit": "Редактирование",
    "delete": "Удаление",
    "detail": "Просмотр",
    "list": "Список",
    "cancel": "Отмена",
    "change": "Изменение",
    "history": "История",
    "analytics": "Аналитика",
    "import": "Импорт",
    "export": "Экспорт",
    "print": "Печать",
    "preview": "Предпросмотр",
    "search": "Поиск",
    "admin": "Управление",
    "vote": "Голосование",
    "review": "Проверка",
    "sign": "Подписание",
}

BREADCRUMB_PATH_MAPPING: Dict[str, str] = {
    "contracts/admin": "Управление договорами",
    "portal/holidays": "Праздники и шаблоны писем",
    "portal/property": "Настройки портала",
    "portal/templates": "Шаблоны документов",
    "hr/dashboard": "Дашборд руководителя",
    "hr/bpmemo/expense": "Расходы на командировки",
    "hr/bpmemo/report": "Отчёт по служебным запискам",
    "flight/my-schedule": "Мой график",
    "users/game": "БАРКОЛ Тетрис",
    "users/documents": "Документы контрагентов",
}

# Карта резолверов ID -> (app_label, model_name, candidate_fields, prefix)
BREADCRUMB_ID_RESOLVERS: Dict[str, Tuple[str, str, Tuple[str, ...], str]] = {
    "contracts": ("contracts_app", "Contract", ("contract_number",), "№ "),
    "contracts/estate": ("contracts_app", "Estate", ("registration_number",), ""),
    "users/profile": ("customers_app", "DataBaseUser", ("title", "last_name"), ""),
    "users/staff": ("customers_app", "DataBaseUser", ("title", "last_name"), ""),
    "users/counteragent": ("customers_app", "Counteragent", ("short_name", "full_name"), ""),
    "users/divisions": ("customers_app", "Division", ("name",), ""),
    "users/jobs": ("customers_app", "Job", ("name",), ""),
    "tasks": ("tasks_app", "Task", ("title",), ""),
    "tickets": ("tickets_app", "Ticket", ("title",), ""),
    "surveys": ("surveys_app", "Survey", ("title",), ""),
    "hr/order": ("hrdepartment_app", "DocumentsOrder", ("document_number", "document_name"), "Приказ № "),
    "hr/jobdescription": ("hrdepartment_app", "DocumentsJobDescription", ("document_name", "document_number"), ""),
    "hr/provisions": ("hrdepartment_app", "Provisions", ("document_name", "document_number"), ""),
    "hr/memo": ("hrdepartment_app", "OfficialMemo", ("title",), ""),
    "hr/bpmemo": ("hrdepartment_app", "ApprovalOficialMemoProcess", ("document__person__title",), "СЗ · "),
    "hr/outfit-card": ("hrdepartment_app", "OutfitCard", ("outfit_card_number",), "КН № "),
    "hr/poa": ("hrdepartment_app", "PowerOfAttorney", ("number",), "Доверенность № "),
    "hr/place": ("hrdepartment_app", "PlaceProductionActivity", ("name",), ""),
    "logistics/docflow": ("logistics_app", "DocflowDocument", ("title", "reg_number"), ""),
    "finance/credits": ("finance_app", "CreditAgreement", ("contract_number",), "Кредит № "),
    "finance/contracts": ("finance_app", "FinancialContract", ("contract_number",), "№ "),
    "ppequipment/equipment": ("ppequipment_app", "Equipment", ("name",), ""),
    "event": ("library_app", "CompanyEvent", ("title",), ""),
    "events": ("library_app", "CompanyEvent", ("title",), ""),
}


def _resolve_id_label(prev_path: str, pk_str: str, is_authenticated: bool) -> str:
    fallback = f"№ {pk_str}"
    if not is_authenticated:
        return fallback
    spec = BREADCRUMB_ID_RESOLVERS.get(prev_path)
    if not spec:
        return fallback
    app_label, model_name, fields, prefix = spec
    try:
        model_cls = apps.get_model(app_label, model_name)
        row = model_cls.objects.filter(pk=int(pk_str)).values_list(*fields).first()
        if not row:
            return fallback
        val = ""
        for item in row:
            if item is not None and str(item).strip():
                val = str(item).strip()
                break
        if not val:
            return fallback
        if len(val) > 42:
            val = val[:41].rstrip() + "…"
        if prefix and not val.startswith(prefix.strip()):
            return f"{prefix}{val}"
        return val
    except Exception:
        return fallback


def breadcrumbs(request):
    path = request.path
    path_segments = [s for s in path.split('/') if s]
    crumbs = []
    url_acc = '/'
    acc_parts = []
    user = getattr(request, "user", None)
    is_auth = bool(user and getattr(user, "is_authenticated", False))

    for i, segment in enumerate(path_segments):
        prev_path = "/".join(acc_parts)
        acc_parts.append(segment.lower())
        acc_key = "/".join(acc_parts)
        url_acc += f"{segment}/"

        if segment.isdigit():
            name = _resolve_id_label(prev_path, segment, is_auth)
        else:
            name = BREADCRUMB_PATH_MAPPING.get(acc_key)
            if not name:
                name = BREADCRUMB_MAPPING.get(segment.lower())
            if not name:
                name = segment.replace('-', ' ').replace('_', ' ').capitalize()

        try:
            resolve(url_acc)
            crumbs.append({
                'name': _(name),
                'url': url_acc if i < len(path_segments) - 1 else None
            })
        except Resolver404:
            # Для ID или ненайденных путей оставляем просто текст
            crumbs.append({
                'name': name,
                'url': None
            })

    return {'breadcrumbs': crumbs}

# ToDo: Создать модель в которую будет записываться вся статистика,
#  а занесение информации будет посредством метода моделей save()

def get_all_contracts(request):
    data = {}
    user = getattr(request, "user", None)
    if not user or user.is_anonymous:
        return data

    cache_key = f"get_all_contracts_{user.id}"

    contracts_count = Contract.objects.filter(
        Q(parent_category=None),
        Q(allowed_placed=True),
        Q(type_of_document__type_document="Договор"),
    ).count()

    if not user.is_anonymous:
        try:
            contracts_not_published = Contract.objects.filter(Q(allowed_placed=False))
            documents_not_published = DocumentsJobDescription.objects.filter(
                Q(allowed_placed=False)
            )
        except Exception as _ex:
            contracts_not_published = Contract.objects.filter(allowed_placed=False)
            documents_not_published = DocumentsJobDescription.objects.filter(
                allowed_placed=False
            )
        contracts_not_published_count = contracts_not_published.count()
        documents_not_published_count = documents_not_published.count()
    else:
        contracts_not_published = ""
        contracts_not_published_count = 0
        documents_not_published = ""
        documents_not_published_count = 0

    posts_not_published = Posts.objects.filter(allowed_placed=False)
    posts_not_published_count = Posts.objects.filter(allowed_placed=False).count()

    data = {
        "contracts_count": contracts_count,
        "contracts_not_published": contracts_not_published,
        "posts_not_published": posts_not_published,
        "contracts_not_published_count": contracts_not_published_count,
        "documents_not_published": documents_not_published,
        "documents_not_published_count": documents_not_published_count,
        "posts_not_published_count": posts_not_published_count,
    }

    cache.set(cache_key, data, 60 * 15)  # Кэшировать результат на 15 минут
    return data


def make_list(n):
    for _ in range(n):
        yield []  # empty list


def get_approval_oficial_memo_process(request):
    user = getattr(request, "user", None)
    if not user or user.is_anonymous:
        return {"notifications": []}

    # Пытаемся получить готовые уведомления из кэша
    # Читаем текущую версию кэша (по умолчанию 1)
    version = cache.get("memo_notif_version", 1)
    cache_key = f"memo_notif_{user.id}_v{version}"
    cached_data = cache.get(cache_key)
    if cached_data is not None:
        return cached_data

    notifications = []

    def add_notification(qs, icon, title, url_name, view_all_url, color="red", large=False):
        items = list(qs)
        if not items:
            return

        if callable(color):
            items_with_color = [(item, color(item)) for item in items]
        else:
            items_with_color = [(item, color) for item in items]

        notifications.append({
            "count": len(items),
            "icon_class": icon,
            "title": title,
            "items": items_with_color,
            "url_name": url_name,
            "view_all_url": view_all_url,
            "large": large
        })

    try:
        user = request.user
        profile = user.user_work_profile
        job = profile.job

        job_pk = job.pk
        division_pk = job.division_affiliation.pk
        division_name = job.division_affiliation.name

        # ===== Роли (1 запрос вместо 8) =====
        # routes = BusinessProcessRoutes.objects.filter(
        #     business_process_type__in=["1", "2"]
        # ).values(
        #     "business_process_type",
        #     "person_agreement__pk",
        #     "person_clerk__pk",
        #     "person_hr__pk",
        #     "person_sd__pk",
        #     "person_accounting__pk",
        # )
        routes = cache.get("global_bp_routes")
        if not routes:
            routes = list(BusinessProcessRoutes.objects.filter(
                business_process_type__in=["1", "2"]
            ).values(
                "business_process_type",
                "person_agreement__pk",
                "person_clerk__pk",
                "person_hr__pk",
                "person_sd__pk",
                "person_accounting__pk",
            ))
            cache.set("global_bp_routes", routes, 60 * 60 * 24)

        person_agreement = set()
        person_clerk = set()
        person_hr = set()
        person_distributor = set()
        person_accounting = set()

        person_agreement_cto = set()
        person_clerk_cto = set()
        person_hr_cto = set()

        for r in routes:
            if r["business_process_type"] == "1":
                person_agreement.add(r["person_agreement__pk"])
                person_clerk.add(r["person_clerk__pk"])
                person_hr.add(r["person_hr__pk"])
                person_distributor.add(r["person_sd__pk"])
                person_accounting.add(r["person_accounting__pk"])
            else:
                person_agreement_cto.add(r["person_agreement__pk"])
                person_clerk_cto.add(r["person_clerk__pk"])
                person_hr_cto.add(r["person_hr__pk"])

        # ===== Базовый queryset (убрали N+1) =====
        bpmemo_qs = ApprovalOficialMemoProcess.objects.exclude(cancellation=True).select_related(
            "document",
            "document__person",
            "document__person__user_work_profile",
            "document__person__user_work_profile__job",
            "person_executor__user_work_profile__job__division_affiliation",
        )

        # ===== Цвет =====
        def color_by_job(item):
            t = item.document.person.user_work_profile.job.type_of_job
            if t == "1":
                return "red"
            elif t == "2":
                return "green"
            return "black"

        # ===== Обычные БП =====
        if user.pk in person_agreement or user.is_superuser:
            add_notification(
                bpmemo_qs.filter(
                    person_executor__user_work_profile__job__division_affiliation__name=division_name,
                    document_not_agreed=False
                ),
                "bx bx-select-multiple", "Согласование",
                "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list"
            )

        if user.pk in person_distributor or user.is_superuser:
            add_notification(
                bpmemo_qs.filter(
                    location_selected=False,
                    document_not_agreed=True
                ).exclude(document__official_memo_type="3"),
                "bx bx-hotel", "Место проживания",
                "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list"
            )

        if user.pk in person_clerk or user.is_superuser:
            add_notification(
                bpmemo_qs.filter(
                    person_executor__user_work_profile__job__division_affiliation__pk=division_pk,
                    originals_received=False,
                    process_accepted=True
                ).exclude(document__official_memo_type="2"),
                "bx bx-notepad", "Оригиналы",
                "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list",
                color=color_by_job
            )

        if user.pk in person_hr or user.is_superuser:
            add_notification(
                bpmemo_qs.filter(
                    process_accepted=False,
                    location_selected=True
                ).exclude(document__official_memo_type="3"),
                "bx bx-user-pin", "Приказ",
                "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list",
                color=color_by_job
            )

            add_notification(
                bpmemo_qs.filter(
                    hr_accepted=False,
                    originals_received=True,
                    date_transfer_hr__isnull=False
                ).exclude(document__official_memo_type="2"),
                "bx bx-pencil", "Проверка",
                "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list",
                color=color_by_job
            )

        if user.pk in person_accounting or user.is_superuser:
            add_notification(
                bpmemo_qs.filter(
                    accepted_accounting=False,
                    hr_accepted=True
                ).exclude(document__official_memo_type="2"),
                "bx bx-check-shield", "Авансовый отчет",
                "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list"
            )

            add_notification(
                bpmemo_qs.filter(
                    document__expenses=False,
                    document__expenses_summ__gt=0,
                    process_accepted=True
                ),
                "bx bxs-bank text-danger", "Запрос аванса",
                "hrdepartment_app:expenses_list", "hrdepartment_app:expenses_list"
            )

        # ===== CTO =====
        team_qs = CreatingTeam.objects.exclude(cancellation=True).select_related("senior_brigade")

        if user.pk in person_agreement_cto or user.is_superuser:
            add_notification(
                team_qs.filter(agreed=False),
                "fa fa-check text-primary", "Согласование приказа СБ",
                "hrdepartment_app:team_agreed", "hrdepartment_app:team_list"
            )

        if user.pk in person_hr_cto or user.is_superuser:
            add_notification(
                team_qs.filter(agreed=True)
                .filter(Q(number="") | Q(scan_file="")),
                "fa fa-book text-primary", "Регистрация приказа СБ",
                "hrdepartment_app:team_number", "hrdepartment_app:team_list"
            )

        if user.pk in person_clerk_cto or user.is_superuser:
            add_notification(
                team_qs.filter(agreed=True)
                .exclude(number="")
                .exclude(scan_file="")
                .filter(email_send=False),
                "fa fa-envelope text-primary", "Отправка письма приказа СБ",
                "hrdepartment_app:team", "hrdepartment_app:team_list"
            )

        result = {"notifications": notifications}
        cache.set(cache_key, result, 60 * 60)  # Кэшируем на 5 минут
        return result

    except Exception as ex:
        logger.error(ex)
        return {"notifications": []}


def record_device_visit(category: str) -> None:
    """Учитывает обращение устройства заданной категории в суточных счетчиках кэша.

    Используется сервисом системного мониторинга для построения аналитики
    распределения пользовательских устройств (Смартфоны, Планшеты, ПК).

    Args:
        category (str): Категория устройства ('mobile', 'tablet', 'desktop').
    """
    today_str = timezone.now().strftime("%Y-%m-%d")
    cache_key = f"device_stat_day_{today_str}_{category}"
    try:
        if cache.get(cache_key) is None:
            cache.set(cache_key, 1, timeout=86400 * 7)
        else:
            cache.incr(cache_key)
    except Exception:
        pass


def device_context(request) -> dict:
    """Глобальный контекстный процессор для адаптации UI под тип устройства пользователя.

    Предоставляет во все Django-шаблоны информацию о типе клиентского устройства,
    операционной системе, браузере и булевы флаги (is_mobile, is_tablet, is_desktop).
    Также выполняет учет обращений по категориям устройств в кэше для аналитики
    в панели мониторинга сервера.

    Args:
        request: Входящий HTTP-запрос (HttpRequest).

    Returns:
        dict: Словарь с параметрами устройства:
            - client_device (str): Название типа ('Смартфон', 'Планшет', 'Компьютер / Ноутбук')
            - device_category (str): Категория ('mobile', 'tablet', 'desktop')
            - device_icon (str): CSS-класс иконки Boxicons ('bx bx-mobile-alt', etc.)
            - is_mobile (bool): True, если пользователь зашел со смартфона
            - is_tablet (bool): True, если пользователь зашел с планшета
            - is_desktop (bool): True, если пользователь зашел с ПК/ноутбука
            - client_os (str): Название операционной системы
            - client_browser (str): Название веб-браузера
            - device_info (dict): Полный словарь параметров устройства
    """
    try:
        dev_info = get_device_info(request)
        category = dev_info.get("device_category", "desktop")

        # Исключаем учет статических ресурсов, служебных путей и API-запросов
        path = getattr(request, "path_info", "")
        if not path.startswith(("/static/", "/media/", "/favicon.ico", "/ws/", "/monitoring/api/")):
            session_key = f"dev_rec_{category}"
            if hasattr(request, "session") and not request.session.get(session_key):
                record_device_visit(category)
                try:
                    request.session[session_key] = True
                except Exception:
                    pass

        return {
            "client_device": dev_info.get("device_type", "Компьютер / Ноутбук"),
            "device_category": category,
            "device_icon": dev_info.get("device_icon", "bx bx-laptop"),
            "is_mobile": category == "mobile",
            "is_tablet": category == "tablet",
            "is_desktop": category == "desktop",
            "client_os": dev_info.get("os_name", "Не определена"),
            "client_browser": dev_info.get("browser_name", "Браузер"),
            "device_info": dev_info,
        }
    except Exception as ex:
        logger.error(f"device_context error: {ex}")
        return {
            "client_device": "Компьютер / Ноутбук",
            "device_category": "desktop",
            "device_icon": "bx bx-laptop",
            "is_mobile": False,
            "is_tablet": False,
            "is_desktop": True,
            "client_os": "Не определена",
            "client_browser": "Браузер",
            "device_info": {},
        }


PORTAL_UI_STYLE_CACHE_KEY = "portal_default_ui_style"
_VALID_PORTAL_UI_STYLES = ("standard", "glass")


def portal_ui_context(request) -> dict:
    """Возвращает глобальный стиль интерфейса портала по умолчанию ('standard' | 'glass')."""
    style = cache.get(PORTAL_UI_STYLE_CACHE_KEY)
    if style not in _VALID_PORTAL_UI_STYLES:
        try:
            from administration_app.models import PortalProperty

            db_style = PortalProperty.objects.values_list("ui_style", flat=True).first()
            style = db_style if db_style in _VALID_PORTAL_UI_STYLES else "standard"
        except Exception as ex:
            logger.error(f"portal_ui_context error: {ex}")
            style = "standard"
        cache.set(PORTAL_UI_STYLE_CACHE_KEY, style, 300)
    holiday = None
    try:
        from administration_app.holidays_service import get_active_holiday_for_user

        holiday = get_active_holiday_for_user(
            getattr(request, "user", None),
            preview_key=request.GET.get("holiday_preview", ""),
        )
    except Exception as ex:
        logger.error(f"portal_ui_context holiday error: {ex}")
    return {"portal_default_ui_style": style, "portal_holiday": holiday}


# скрипт до изменения
# def get_approval_oficial_memo_process(request):
#     notifications = []
#     if request.user.is_anonymous:
#         return {"notifications": []}
#
#     def add_notification(qs, icon, title, url_name, view_all_url, color="red", large=False):
#         """Упрощает добавление уведомлений."""
#         if not qs.exists():
#             return
#         if callable(color):
#             items = [(item, color(item)) for item in qs]
#         else:
#             items = [(item, color) for item in qs]
#         notifications.append({
#             "count": qs.count(),
#             "icon_class": icon,
#             "title": title,
#             "items": items,
#             "url_name": url_name,
#             "view_all_url": view_all_url,
#             "large": large
#         })
#
#     try:
#         user = request.user
#         job_pk = user.user_work_profile.job.pk
#         division_pk = user.user_work_profile.job.division_affiliation.pk
#         division_name = user.user_work_profile.job.division_affiliation.name
#
#         # ===== Сбор ролей =====
#         bp1 = BusinessProcessRoutes.objects.filter(business_process_type=1)
#         bp2 = BusinessProcessRoutes.objects.filter(business_process_type=2)
#
#         person_agreement = set(bp1.values_list("person_agreement__pk", flat=True))
#         person_clerk = set(bp1.values_list("person_clerk__pk", flat=True))
#         person_hr = set(bp1.values_list("person_hr__pk", flat=True))
#         person_agreement_cto = set(bp2.values_list("person_agreement__pk", flat=True))
#         person_clerk_cto = set(bp2.values_list("person_clerk__pk", flat=True))
#         person_hr_cto = set(bp2.values_list("person_hr__pk", flat=True))
#         person_distributor = set(bp1.values_list("person_sd__pk", flat=True))
#         person_accounting = set(bp1.values_list("person_accounting__pk", flat=True))
#
#         # person_distributor = set(DataBaseUser.objects.filter(
#         #     type_of_role=RoleType.NO,
#         #     user_work_profile__job__right_to_approval=True,
#         #     is_active=True
#         # ).values_list("pk", flat=True))
#         #
#         # person_accounting = set(DataBaseUser.objects.filter(
#         #     type_of_role=RoleType.ACCOUNTING,
#         #     user_work_profile__job__right_to_approval=True,
#         #     is_active=True
#         # ).values_list("pk", flat=True))
#
#         bpmemo_qs = ApprovalOficialMemoProcess.objects.exclude(cancellation=True)
#
#         # ===== Обычные БП =====
#         if user.pk in person_agreement or user.is_superuser:
#             add_notification(
#                 bpmemo_qs.filter(
#                     person_executor__user_work_profile__job__division_affiliation__name=division_name,
#                     document_not_agreed=False
#                 ),
#                 "bx bx-select-multiple", "Согласование",
#                 "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list"
#             )
#
#         if user.pk in person_distributor or user.is_superuser:
#             add_notification(
#                 bpmemo_qs.filter(location_selected=False, document_not_agreed=True)
#                 .exclude(document__official_memo_type="3"),
#                 "bx bx-hotel", "Место проживания",
#                 "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list"
#             )
#
#         if user.pk in person_clerk or user.is_superuser:
#             add_notification(
#                 bpmemo_qs.filter(
#                     person_executor__user_work_profile__job__division_affiliation__pk=division_pk,
#                     originals_received=False, process_accepted=True
#                 ).exclude(document__official_memo_type="2"),
#                 "bx bx-notepad", "Оригиналы",
#                 "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list",
#                 color=lambda i: "red" if i.document.person.user_work_profile.job.type_of_job == "1"
#                 else "green" if i.document.person.user_work_profile.job.type_of_job == "2"
#                 else "black"
#             )
#
#         if user.pk in person_hr or user.is_superuser:
#             add_notification(
#                 bpmemo_qs.filter(process_accepted=False, location_selected=True)
#                 .exclude(document__official_memo_type="3"),
#                 "bx bx-user-pin", "Приказ",
#                 "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list",
#                 color=lambda i: "red" if i.document.person.user_work_profile.job.type_of_job == "1"
#                 else "green" if i.document.person.user_work_profile.job.type_of_job == "2"
#                 else "black"
#             )
#             add_notification(
#                 bpmemo_qs.filter(
#                     hr_accepted=False, originals_received=True, date_transfer_hr__isnull=False
#                 ).exclude(document__official_memo_type="2"),
#                 "bx bx-pencil", "Проверка",
#                 "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list",
#                 color=lambda i: "red" if i.document.person.user_work_profile.job.type_of_job == "1"
#                 else "green" if i.document.person.user_work_profile.job.type_of_job == "2"
#                 else "black"
#             )
#
#         if user.pk in person_accounting or user.is_superuser:
#             add_notification(
#                 bpmemo_qs.filter(accepted_accounting=False, hr_accepted=True)
#                 .exclude(document__official_memo_type="2"),
#                 "bx bx-check-shield", "Авансовый отчет",
#                 "hrdepartment_app:bpmemo_update", "hrdepartment_app:bpmemo_list"
#             )
#             add_notification(
#                 bpmemo_qs.filter(
#                     document__expenses=False, document__expenses_summ__gt=0, process_accepted=True
#                 ),
#                 "bx bxs-bank text-danger", "Запрос аванса",
#                 "hrdepartment_app:expenses_list", "hrdepartment_app:expenses_list"
#             )
#
#         # ===== CTO =====
#         if user.pk in person_agreement_cto or user.is_superuser:
#             add_notification(
#                 CreatingTeam.objects.filter(agreed=False).exclude(cancellation=True),
#                 "fa fa-check text-primary", "Согласование приказа СБ",
#                 "hrdepartment_app:team_agreed", "hrdepartment_app:team_list"
#             )
#
#         if user.pk in person_hr_cto or user.is_superuser:
#             add_notification(
#                 CreatingTeam.objects.filter(agreed=True)
#                 .filter(Q(number="") | Q(scan_file=""))
#                 .exclude(cancellation=True),
#                 "fa fa-book text-primary", "Регистрация приказа СБ",
#                 "hrdepartment_app:team_number", "hrdepartment_app:team_list"
#             )
#
#         if user.pk in person_clerk_cto or user.is_superuser:
#             add_notification(
#                 CreatingTeam.objects.filter(agreed=True)
#                 .exclude(number="").exclude(scan_file="")
#                 .filter(email_send=False)
#                 .exclude(cancellation=True),
#                 "fa fa-envelope text-primary", "Отправка письма приказа СБ",
#                 "hrdepartment_app:team", "hrdepartment_app:team_list"
#             )
#         return {"notifications": notifications}
#
#     except Exception as ex:
#         logger.error(ex)
#         return {"notifications": []}


#
# def get_qrcode(request):
#     import qrcode
#
#     img = qrcode.make(request.build_absolute_uri())
#     try:
#         img.save(pathlib.Path.joinpath(MEDIA_ROOT, f"qr/{request.user.ref_key}.png"))
#         return {"qrcode": f"/media/qr/{request.user.ref_key}.png"}
#     except AttributeError:
#         return {}
