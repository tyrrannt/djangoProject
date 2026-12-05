"""Настройки админ-панели Unfold."""

from decouple import config
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

IS_PRODUCTION = not config("DEBUG", default=False, cast=bool)

UNFOLD = {
    "SITE_TITLE": "Корпоративный портал | Админка",  # Суффикс в <title> вкладки браузера
    "SITE_HEADER": "ООО АК 'БАРКОЛ'",  # Большой текст вверху сайдбара
    "SITE_SUBHEADER": "Внутренняя система",  # Подзаголовок под SITE_HEADER
    "SITE_URL": "/",  # Куда ведёт клик по логотипу (обычно "/")
    "DASHBOARD_CALLBACK": "administration_app.dashboard_service.dashboard_callback",

    "BORDER_RADIUS": "8px",
    "COLORS": {
        "base": {
            "50": "oklch(98.5% .002 247.839)",
            "100": "oklch(96.7% .003 264.542)",
            "200": "oklch(92.8% .006 264.531)",
            "300": "oklch(87.2% .01 258.338)",
            "400": "oklch(70.7% .022 261.325)",
            "500": "oklch(55.1% .027 264.364)",
            "600": "oklch(44.6% .03 256.802)",
            "700": "oklch(37.3% .034 259.733)",
            "800": "oklch(27.8% .033 256.848)",
            "900": "oklch(21% .034 264.665)",
            "950": "oklch(13% .028 261.692)",
        },
        "primary": {
            "50": "oklch(97.7% .014 308.299)",
            "100": "oklch(94.6% .033 307.174)",
            "200": "oklch(90.2% .063 306.703)",
            "300": "oklch(82.7% .119 306.383)",
            "400": "oklch(71.4% .203 305.504)",
            "500": "oklch(62.7% .265 303.9)",
            "600": "oklch(55.8% .288 302.321)",
            "700": "oklch(49.6% .265 301.924)",
            "800": "oklch(43.8% .218 303.724)",
            "900": "oklch(38.1% .176 304.987)",
            "950": "oklch(29.1% .149 302.717)",
        },
        "font": {
            "subtle-light": "var(--color-base-500)",  # text-base-500
            "subtle-dark": "var(--color-base-400)",  # text-base-400
            "default-light": "var(--color-base-600)",  # text-base-600
            "default-dark": "var(--color-base-300)",  # text-base-300
            "important-light": "var(--color-base-900)",  # text-base-900
            "important-dark": "var(--color-base-100)",  # text-base-100
        },
    },
    "SIDEBAR": {
        "show_search": True,  # Поиск по всем пунктам сайдбара
        "command_search": True,  # Командная строка / глобальный поиск (Ctrl+K)
        "show_all_applications": True,
        # ОЧЕНЬ ВАЖНО! Внизу автоматически появятся все модели, которые не вошли в ручной navigation

        "navigation": [
            # ==================== 1. ГЛАВНАЯ ====================
            {
                "title": _("Главная"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Дашборд"),
                        "icon": "dashboard",
                        "link": reverse_lazy("admin:index"),
                    },
                ],
            },

            # ==================== 2. ПОЛЬЗОВАТЕЛИ И БЕЗОПАСНОСТЬ ====================
            {
                "title": _("Пользователи и доступ"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Пользователи базы"),
                        "icon": "people",
                        "link": reverse_lazy("admin:customers_app_databaseuser_changelist"),
                    },
                    {
                        "title": _("Группы и права"),
                        "icon": "admin_panel_settings",
                        "link": reverse_lazy("admin:auth_group_changelist"),
                    },
                    {
                        "title": _("Рабочие профили"),
                        "icon": "work_history",
                        "link": reverse_lazy("admin:customers_app_databaseuserworkprofile_changelist"),
                    },
                    {
                        "title": _("Профили пользователей"),
                        "icon": "person",
                        "link": reverse_lazy("admin:customers_app_databaseuserprofile_changelist"),
                    },
                    {
                        "title": _("Ключи Passkey / Биометрия"),
                        "icon": "fingerprint",
                        "link": reverse_lazy("admin:customers_app_userpasskey_changelist"),
                    },
                    {
                        "title": _("Сертификаты ЭЦП (КЭП)"),
                        "icon": "vpn_key",
                        "link": reverse_lazy("admin:customers_app_usercertificate_changelist"),
                    },
                    {
                        "title": _("Web Push подписки"),
                        "icon": "notifications_active",
                        "link": reverse_lazy("admin:customers_app_pushsubscription_changelist"),
                    },
                    {
                        "title": _("Документы личности"),
                        "icon": "badge",
                        "link": reverse_lazy("admin:customers_app_identitydocuments_changelist"),
                    },
                    {
                        "title": _("Гражданства"),
                        "icon": "flag",
                        "link": reverse_lazy("admin:customers_app_citizenships_changelist"),
                    },
                    {
                        "title": _("Просмотр документов физлиц"),
                        "icon": "visibility",
                        "link": reverse_lazy("admin:customers_app_viewdocumentsphysical_changelist"),
                    },
                    {
                        "title": _("Уровни доступа"),
                        "icon": "key",
                        "link": reverse_lazy("admin:customers_app_accesslevel_changelist"),
                    },
                    {
                        "title": _("История изменений"),
                        "icon": "history",
                        "link": reverse_lazy("admin:customers_app_historychange_changelist"),
                    },
                    {
                        "title": _("Статистика пользователей"),
                        "icon": "analytics",
                        "link": reverse_lazy("admin:customers_app_userstats_changelist"),
                    },
                ],
            },

            # ==================== 3. ОРГАНИЗАЦИОННАЯ СТРУКТУРА ====================
            {
                "title": _("Организационная структура"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Схемы оргструктуры"),
                        "icon": "account_tree",
                        "link": reverse_lazy("admin:customers_app_orgstructure_changelist"),
                    },
                    {
                        "title": _("Узлы оргструктуры"),
                        "icon": "hub",
                        "link": reverse_lazy("admin:customers_app_orgstructurenode_changelist"),
                    },
                    {
                        "title": _("История руководства"),
                        "icon": "manage_accounts",
                        "link": reverse_lazy("admin:customers_app_orgnodeleadershiphistory_changelist"),
                    },
                    {
                        "title": _("Подразделения"),
                        "icon": "corporate_fare",
                        "link": reverse_lazy("admin:customers_app_division_changelist"),
                    },
                    {
                        "title": _("Должности"),
                        "icon": "work",
                        "link": reverse_lazy("admin:customers_app_job_changelist"),
                    },
                    {
                        "title": _("Должности (сотрудники)"),
                        "icon": "id_card",
                        "link": reverse_lazy("admin:customers_app_posts_changelist"),
                    },
                    {
                        "title": _("Контрагенты"),
                        "icon": "business",
                        "link": reverse_lazy("admin:customers_app_counteragent_changelist"),
                    },
                    {
                        "title": _("Документы контрагентов"),
                        "icon": "folder_shared",
                        "link": reverse_lazy("admin:customers_app_counteragentdocuments_changelist"),
                    },
                    {
                        "title": _("Принадлежность"),
                        "icon": "group",
                        "link": reverse_lazy("admin:customers_app_affiliation_changelist"),
                    },
                    {
                        "title": _("Согласия на обработку ПД и БД"),
                        "icon": "how_to_reg",
                        "link": reverse_lazy("admin:customers_app_biometricconsent_changelist"),
                    },
                    {
                        "title": _("Типы согласий и документов"),
                        "icon": "assignment_turned_in",
                        "link": reverse_lazy("admin:customers_app_consenttype_changelist"),
                    },
                    {
                        "title": _("Подписанты документов"),
                        "icon": "draw",
                        "link": reverse_lazy("admin:customers_app_documentsigner_changelist"),
                    },
                    {
                        "title": _("Вредные условия труда"),
                        "icon": "warning",
                        "link": reverse_lazy("admin:customers_app_harmfulworkingconditions_changelist"),
                    },
                    {
                        "title": _("Графики отпусков"),
                        "icon": "beach_access",
                        "link": reverse_lazy("admin:customers_app_vacationschedule_changelist"),
                    },
                    {
                        "title": _("Списки графиков отпусков"),
                        "icon": "calendar_month",
                        "link": reverse_lazy("admin:customers_app_vacationschedulelist_changelist"),
                    },
                    {
                        "title": _("Поздравления с ДР"),
                        "icon": "cake",
                        "link": reverse_lazy("admin:customers_app_happybirthdaygreetings_changelist"),
                    },
                    {
                        "title": _("Квартиры"),
                        "icon": "apartment",
                        "link": reverse_lazy("admin:customers_app_apartments_changelist"),
                    },
                    {
                        "title": _("Бронирование квартир"),
                        "icon": "domain_add",
                        "link": reverse_lazy("admin:customers_app_apartmentbooking_changelist"),
                    },
                ],
            },

            # ==================== 4. ЛЕТНО-ПРОИЗВОДСТВЕННЫЙ КОМПЛЕКС (ЛПК) ====================
            {
                "title": _("Летное производство (ЛПК)"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Летные экипажи"),
                        "icon": "flight",
                        "link": reverse_lazy("admin:flight_planning_flightcrew_changelist"),
                    },
                    {
                        "title": _("Члены экипажей"),
                        "icon": "groups",
                        "link": reverse_lazy("admin:flight_planning_crewmember_changelist"),
                    },
                    {
                        "title": _("Назначения пилотов"),
                        "icon": "person_pin_circle",
                        "link": reverse_lazy("admin:flight_planning_pilotassignment_changelist"),
                    },
                    {
                        "title": _("Передвижения ВС"),
                        "icon": "flight_takeoff",
                        "link": reverse_lazy("admin:flight_planning_aircraftmovement_changelist"),
                    },
                    {
                        "title": _("Заметки по экипажам"),
                        "icon": "note_alt",
                        "link": reverse_lazy("admin:flight_planning_flightcrewnote_changelist"),
                    },
                    {
                        "title": _("Справочник метеостанций (ICAO)"),
                        "icon": "cell_tower",
                        "link": reverse_lazy("admin:flight_planning_aviationweatherstation_changelist"),
                    },
                    {
                        "title": _("Архив метеонаблюдений (METAR)"),
                        "icon": "cloud_sync",
                        "link": reverse_lazy("admin:flight_planning_aviationweatherobservation_changelist"),
                    },
                    {
                        "title": _("Прогнозы погоды (TAF)"),
                        "icon": "airwave",
                        "link": reverse_lazy("admin:flight_planning_aviationweatherforecast_changelist"),
                    },
                    {
                        "title": _("Координатные прогнозы (ECMWF/GFS)"),
                        "icon": "thermostat",
                        "link": reverse_lazy("admin:flight_planning_coordinateweatherforecast_changelist"),
                    },
                    {
                        "title": _("Виды проверок"),
                        "icon": "checklist",
                        "link": reverse_lazy("admin:flight_planning_periodicchecktype_changelist"),
                    },
                    {
                        "title": _("Журнал проверок"),
                        "icon": "fact_check",
                        "link": reverse_lazy("admin:flight_planning_periodiccheckrecord_changelist"),
                    },
                    {
                        "title": _("Закрепления проверок"),
                        "icon": "assignment_ind",
                        "link": reverse_lazy("admin:flight_planning_employeerequiredcheck_changelist"),
                    },
                    {
                        "title": _("Виды статусов"),
                        "icon": "label",
                        "link": reverse_lazy("admin:flight_planning_employeestatustype_changelist"),
                    },
                    {
                        "title": _("Статусы сотрудников"),
                        "icon": "event_busy",
                        "link": reverse_lazy("admin:flight_planning_employeestatusrecord_changelist"),
                    },
                ],
            },

            # ==================== 5. СЭД (ДОКУМЕНТООБОРОТ) ====================
            {
                "title": _("Электронный документооборот (СЭД)"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Документы СЭД"),
                        "icon": "description",
                        "link": reverse_lazy("admin:logistics_app_docflowdocument_changelist"),
                    },
                    {
                        "title": _("Типы документов СЭД"),
                        "icon": "category",
                        "link": reverse_lazy("admin:logistics_app_docflowdocumenttype_changelist"),
                    },
                    {
                        "title": _("Шаблоны маршрутов"),
                        "icon": "alt_route",
                        "link": reverse_lazy("admin:logistics_app_docflowroutetemplate_changelist"),
                    },
                    {
                        "title": _("Счетчики автонумерации"),
                        "icon": "pin",
                        "link": reverse_lazy("admin:logistics_app_docflownumbercounter_changelist"),
                    },
                    {
                        "title": _("Журнал визирования и действий"),
                        "icon": "fact_check",
                        "link": reverse_lazy("admin:logistics_app_docflowapprovallog_changelist"),
                    },
                    {
                        "title": _("Комментарии к документам"),
                        "icon": "comment",
                        "link": reverse_lazy("admin:logistics_app_docflowcomment_changelist"),
                    },
                ],
            },

            # ==================== 6. ЛОГИСТИКА И СКЛАД ====================
            {
                "title": _("Логистика и склад"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Рейсы на МПД"),
                        "icon": "route",
                        "link": reverse_lazy("admin:logistics_app_shipmenttrip_changelist"),
                    },
                    {
                        "title": _("Путевые листы"),
                        "icon": "local_shipping",
                        "link": reverse_lazy("admin:logistics_app_waybill_changelist"),
                    },
                    {
                        "title": _("Посылки"),
                        "icon": "package_2",
                        "link": reverse_lazy("admin:logistics_app_package_changelist"),
                    },
                    {
                        "title": _("Описи вложений"),
                        "icon": "inventory_2",
                        "link": reverse_lazy("admin:logistics_app_packageitem_changelist"),
                    },
                    {
                        "title": _("Каталог грузов (НСИ)"),
                        "icon": "category",
                        "link": reverse_lazy("admin:logistics_app_cargoitemcatalog_changelist"),
                    },
                    {
                        "title": _("Категории грузов"),
                        "icon": "label",
                        "link": reverse_lazy("admin:logistics_app_cargocategory_changelist"),
                    },
                    {
                        "title": _("Журнал трекинга"),
                        "icon": "timeline",
                        "link": reverse_lazy("admin:logistics_app_packageeventlog_changelist"),
                    },
                    {
                        "title": _("Изображения посылок"),
                        "icon": "image",
                        "link": reverse_lazy("admin:logistics_app_packageimage_changelist"),
                    },
                    {
                        "title": _("Номенклатура"),
                        "icon": "inventory",
                        "link": reverse_lazy("admin:logistics_app_nomenclature_changelist"),
                    },
                    {
                        "title": _("Группы номенклатуры"),
                        "icon": "folder",
                        "link": reverse_lazy("admin:logistics_app_nomenclaturegroup_changelist"),
                    },
                    {
                        "title": _("Единицы номенклатуры"),
                        "icon": "straighten",
                        "link": reverse_lazy("admin:logistics_app_nomenclatureunit_changelist"),
                    },
                    {
                        "title": _("Оценки"),
                        "icon": "star",
                        "link": reverse_lazy("admin:logistics_app_grade_changelist"),
                    },
                ],
            },

            # ==================== 7. ДОГОВОРЫ И ИМУЩЕСТВО ====================
            {
                "title": _("Договоры и имущество"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Договоры"),
                        "icon": "contract",
                        "link": reverse_lazy("admin:contracts_app_contract_changelist"),
                    },
                    {
                        "title": _("Типы договоров"),
                        "icon": "description",
                        "link": reverse_lazy("admin:contracts_app_typecontract_changelist"),
                    },
                    {
                        "title": _("Объекты имущества и ВС"),
                        "icon": "home",
                        "link": reverse_lazy("admin:contracts_app_estate_changelist"),
                    },
                    {
                        "title": _("Типы имущества"),
                        "icon": "category",
                        "link": reverse_lazy("admin:contracts_app_typeproperty_changelist"),
                    },
                    {
                        "title": _("Типы документов"),
                        "icon": "folder",
                        "link": reverse_lazy("admin:contracts_app_typedocuments_changelist"),
                    },
                    {
                        "title": _("Свойства компаний"),
                        "icon": "business",
                        "link": reverse_lazy("admin:contracts_app_companyproperty_changelist"),
                    },
                    {
                        "title": _("Должности (договоры)"),
                        "icon": "work",
                        "link": reverse_lazy("admin:contracts_app_posts_changelist"),
                    },
                ],
            },

            # ==================== 8. ФИНАНСЫ И КАЗНАЧЕЙСТВО ====================
            {
                "title": _("Финансы и казначейство"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Организации"),
                        "icon": "account_balance",
                        "link": reverse_lazy("admin:finance_app_organization_changelist"),
                    },
                    {
                        "title": _("Финансовые договоры"),
                        "icon": "receipt_long",
                        "link": reverse_lazy("admin:finance_app_financialcontract_changelist"),
                    },
                    {
                        "title": _("Финансовые обязательства"),
                        "icon": "account_balance_wallet",
                        "link": reverse_lazy("admin:finance_app_financialobligation_changelist"),
                    },
                    {
                        "title": _("Графики платежей"),
                        "icon": "calendar_month",
                        "link": reverse_lazy("admin:finance_app_paymentschedule_changelist"),
                    },
                    {
                        "title": _("Факты оплат"),
                        "icon": "payments",
                        "link": reverse_lazy("admin:finance_app_paymentfact_changelist"),
                    },
                    {
                        "title": _("Снимки задолженности"),
                        "icon": "trending_down",
                        "link": reverse_lazy("admin:finance_app_debtsnapshot_changelist"),
                    },
                    {
                        "title": _("Кредитные договоры"),
                        "icon": "request_quote",
                        "link": reverse_lazy("admin:finance_app_creditagreement_changelist"),
                    },
                    {
                        "title": _("Графики кредитов"),
                        "icon": "event_repeat",
                        "link": reverse_lazy("admin:finance_app_creditpaymentschedule_changelist"),
                    },
                    {
                        "title": _("Платежи по кредитам"),
                        "icon": "price_check",
                        "link": reverse_lazy("admin:finance_app_creditpaymentfact_changelist"),
                    },
                    {
                        "title": _("Типы обязательств"),
                        "icon": "category",
                        "link": reverse_lazy("admin:finance_app_obligationtype_changelist"),
                    },
                    {
                        "title": _("Журнал аудита финансов"),
                        "icon": "history",
                        "link": reverse_lazy("admin:finance_app_financeauditlog_changelist"),
                    },
                    {
                        "title": _("Журнал синхронизации 1С"),
                        "icon": "sync",
                        "link": reverse_lazy("admin:finance_app_synclog_changelist"),
                    },
                    {
                        "title": _("Уведомления финансов"),
                        "icon": "notifications",
                        "link": reverse_lazy("admin:finance_app_notification_changelist"),
                    },
                    {
                        "title": _("Настройки уведомлений"),
                        "icon": "tune",
                        "link": reverse_lazy("admin:finance_app_usernotificationsetting_changelist"),
                    },
                ],
            },

            # ==================== 9. КОРПОРАТИВНАЯ ПОЧТА ====================
            {
                "title": _("Корпоративная почта"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Персональные ящики («Моя почта»)"),
                        "icon": "mail",
                        "link": reverse_lazy("admin:mailbox_app_mailaccount_changelist"),
                    },
                    {
                        "title": _("Общие и ведомственные ящики"),
                        "icon": "inbox",
                        "link": reverse_lazy("admin:mailbox_app_mailbox_changelist"),
                    },
                    {
                        "title": _("Запланированные письма"),
                        "icon": "schedule_send",
                        "link": reverse_lazy("admin:mailbox_app_scheduledemail_changelist"),
                    },
                    {
                        "title": _("Вложения запланированных писем"),
                        "icon": "attachment",
                        "link": reverse_lazy("admin:mailbox_app_scheduledemailattachment_changelist"),
                    },
                    {
                        "title": _("Адресная книга / Контакты"),
                        "icon": "contact_mail",
                        "link": reverse_lazy("admin:mailbox_app_mailcontact_changelist"),
                    },
                    {
                        "title": _("Шаблоны быстрых ответов"),
                        "icon": "mark_email_read",
                        "link": reverse_lazy("admin:mailbox_app_mailtemplate_changelist"),
                    },
                    {
                        "title": _("Бланк официальной печати"),
                        "icon": "print",
                        "link": reverse_lazy("admin:mailbox_app_mailprintsettings_changelist"),
                    },
                ],
            },

            # ==================== 10. ТЕСТИРОВАНИЕ И АТТЕСТАЦИЯ ====================
            {
                "title": _("Тестирование и аттестация"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Мероприятия тестирования"),
                        "icon": "quiz",
                        "link": reverse_lazy("admin:testing_app_testing_changelist"),
                    },
                    {
                        "title": _("Банк вопросов"),
                        "icon": "help_center",
                        "link": reverse_lazy("admin:testing_app_question_changelist"),
                    },
                    {
                        "title": _("Категории вопросов"),
                        "icon": "category",
                        "link": reverse_lazy("admin:testing_app_questioncategory_changelist"),
                    },
                    {
                        "title": _("Группы тестирования"),
                        "icon": "groups",
                        "link": reverse_lazy("admin:testing_app_testinggroup_changelist"),
                    },
                    {
                        "title": _("Назначения сотрудников"),
                        "icon": "assignment_ind",
                        "link": reverse_lazy("admin:testing_app_testingassignment_changelist"),
                    },
                    {
                        "title": _("Попытки и результаты"),
                        "icon": "verified",
                        "link": reverse_lazy("admin:testing_app_testingattempt_changelist"),
                    },
                    {
                        "title": _("Лекционные материалы"),
                        "icon": "menu_book",
                        "link": reverse_lazy("admin:testing_app_lecturematerial_changelist"),
                    },
                    {
                        "title": _("Видеолекции"),
                        "icon": "video_library",
                        "link": reverse_lazy("admin:testing_app_videolecture_changelist"),
                    },
                    {
                        "title": _("Просмотры материалов"),
                        "icon": "visibility",
                        "link": reverse_lazy("admin:testing_app_materialviewlog_changelist"),
                    },
                    {
                        "title": _("Журнал аудита тестирования"),
                        "icon": "history_edu",
                        "link": reverse_lazy("admin:testing_app_testingauditlog_changelist"),
                    },
                ],
            },

            # ==================== 11. HR И КАДРОВЫЕ ПРОЦЕССЫ ====================
            {
                "title": _("HR и кадровые процессы"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Официальные записки"),
                        "icon": "description",
                        "link": reverse_lazy("admin:hrdepartment_app_officialmemo_changelist"),
                    },
                    {
                        "title": _("Процесс согласования записок"),
                        "icon": "approval",
                        "link": reverse_lazy("admin:hrdepartment_app_approvaloficialmemoprocess_changelist"),
                    },
                    {
                        "title": _("Маршруты бизнес-процессов"),
                        "icon": "alt_route",
                        "link": reverse_lazy("admin:hrdepartment_app_businessprocessroutes_changelist"),
                    },
                    {
                        "title": _("Направления бизнес-процессов"),
                        "icon": "route",
                        "link": reverse_lazy("admin:hrdepartment_app_businessprocessdirection_changelist"),
                    },
                    {
                        "title": _("Приказы"),
                        "icon": "gavel",
                        "link": reverse_lazy("admin:hrdepartment_app_documentsorder_changelist"),
                    },
                    {
                        "title": _("Описание приказов"),
                        "icon": "edit_note",
                        "link": reverse_lazy("admin:hrdepartment_app_orderdescription_changelist"),
                    },
                    {
                        "title": _("Должностные инструкции"),
                        "icon": "menu_book",
                        "link": reverse_lazy("admin:hrdepartment_app_documentsjobdescription_changelist"),
                    },
                    {
                        "title": _("Табель учёта рабочего времени"),
                        "icon": "table_chart",
                        "link": reverse_lazy("admin:hrdepartment_app_reportcard_changelist"),
                    },
                    {
                        "title": _("Таймшит"),
                        "icon": "timer",
                        "link": reverse_lazy("admin:hrdepartment_app_timesheet_changelist"),
                    },
                    {
                        "title": _("Места производственной деятельности"),
                        "icon": "factory",
                        "link": reverse_lazy("admin:hrdepartment_app_placeproductionactivity_changelist"),
                    },
                    {
                        "title": _("Производственный календарь"),
                        "icon": "calendar_today",
                        "link": reverse_lazy("admin:hrdepartment_app_productioncalendar_changelist"),
                    },
                    {
                        "title": _("Выходные дни"),
                        "icon": "weekend",
                        "link": reverse_lazy("admin:hrdepartment_app_weekendday_changelist"),
                    },
                    {
                        "title": _("Предпраздничные дни"),
                        "icon": "event",
                        "link": reverse_lazy("admin:hrdepartment_app_preholidayday_changelist"),
                    },
                    {
                        "title": _("Типы рабочего времени"),
                        "icon": "schedule",
                        "link": reverse_lazy("admin:hrdepartment_app_typesuserworktime_changelist"),
                    },
                    {
                        "title": _("Медицинские осмотры"),
                        "icon": "medical_services",
                        "link": reverse_lazy("admin:hrdepartment_app_medical_changelist"),
                    },
                    {
                        "title": _("Медицинские организации"),
                        "icon": "local_hospital",
                        "link": reverse_lazy("admin:hrdepartment_app_medicalorganisation_changelist"),
                    },
                    {
                        "title": _("Инструкции"),
                        "icon": "menu_book",
                        "link": reverse_lazy("admin:hrdepartment_app_instructions_changelist"),
                    },
                    {
                        "title": _("Положения"),
                        "icon": "policy",
                        "link": reverse_lazy("admin:hrdepartment_app_provisions_changelist"),
                    },
                    {
                        "title": _("Руководящие документы"),
                        "icon": "policy",
                        "link": reverse_lazy("admin:hrdepartment_app_guidancedocuments_changelist"),
                    },
                    {
                        "title": _("Охрана труда"),
                        "icon": "shield",
                        "link": reverse_lazy("admin:hrdepartment_app_laborprotection_changelist"),
                    },
                    {
                        "title": _("Инструкции по охране труда"),
                        "icon": "menu_book",
                        "link": reverse_lazy("admin:hrdepartment_app_laborprotectioninstructions_changelist"),
                    },
                    {
                        "title": _("Инструктажи"),
                        "icon": "school",
                        "link": reverse_lazy("admin:hrdepartment_app_briefings_changelist"),
                    },
                    {
                        "title": _("Подтверждение документов"),
                        "icon": "fact_check",
                        "link": reverse_lazy("admin:hrdepartment_app_documentacknowledgment_changelist"),
                    },
                    {
                        "title": _("Доверенности"),
                        "icon": "verified_user",
                        "link": reverse_lazy("admin:hrdepartment_app_powerofattorney_changelist"),
                    },
                    {
                        "title": _("Наряд-допуск"),
                        "icon": "assignment",
                        "link": reverse_lazy("admin:hrdepartment_app_outfitcard_changelist"),
                    },
                    {
                        "title": _("Оперативная деятельность"),
                        "icon": "engineering",
                        "link": reverse_lazy("admin:hrdepartment_app_operational_changelist"),
                    },
                    {
                        "title": _("Оперативная работа"),
                        "icon": "construction",
                        "link": reverse_lazy("admin:hrdepartment_app_operationalwork_changelist"),
                    },
                    {
                        "title": _("Периодическая работа"),
                        "icon": "repeat",
                        "link": reverse_lazy("admin:hrdepartment_app_periodicwork_changelist"),
                    },
                    {
                        "title": _("Наработка ВС (ФАП-367)"),
                        "icon": "speed",
                        "link": reverse_lazy("admin:hrdepartment_app_aircrafthourstracking_changelist"),
                    },
                    {
                        "title": _("Сертификаты организации ТО (ФАП-145)"),
                        "icon": "verified",
                        "link": reverse_lazy("admin:hrdepartment_app_companymaintenancecertificate_changelist"),
                    },
                    {
                        "title": _("Журнал свидетельств о ТО ВС (CRS)"),
                        "icon": "workspace_premium",
                        "link": reverse_lazy("admin:hrdepartment_app_maintenancereleasecertificate_changelist"),
                    },
                    {
                        "title": _("Привлеченные организации ТО (ФАП-145)"),
                        "icon": "handshake",
                        "link": reverse_lazy("admin:hrdepartment_app_externalmaintenanceorganization_changelist"),
                    },
                    {
                        "title": _("Авиационные компоненты (ФАП-145)"),
                        "icon": "extension",
                        "link": reverse_lazy("admin:hrdepartment_app_aviationcomponent_changelist"),
                    },
                    {
                        "title": _("Движение компонентов при ТО"),
                        "icon": "published_with_changes",
                        "link": reverse_lazy("admin:hrdepartment_app_outfitcardcomponent_changelist"),
                    },
                    {
                        "title": _("Каталог наименований СИ и инструмента"),
                        "icon": "inventory_2",
                        "link": reverse_lazy("admin:hrdepartment_app_equipmentname_changelist"),
                    },
                    {
                        "title": _("Типы и модели СИ (ФАП-145)"),
                        "icon": "tune",
                        "link": reverse_lazy("admin:hrdepartment_app_equipmenttypemodel_changelist"),
                    },
                    {
                        "title": _("Оборудование и инструмент ТО (ФАП-145)"),
                        "icon": "construction",
                        "link": reverse_lazy("admin:hrdepartment_app_maintenanceequipment_changelist"),
                    },
                    {
                        "title": _("Поверки оборудования (102-ФЗ)"),
                        "icon": "straighten",
                        "link": reverse_lazy("admin:hrdepartment_app_equipmentverificationrecord_changelist"),
                    },
                    {
                        "title": _("Табель оснащения работ ТО"),
                        "icon": "checklist_rtl",
                        "link": reverse_lazy("admin:hrdepartment_app_maintenanceworkequipmentrequirement_changelist"),
                    },
                    {
                        "title": _("Перемещения оборудования (МПД)"),
                        "icon": "local_shipping",
                        "link": reverse_lazy("admin:hrdepartment_app_equipmenttransferrequest_changelist"),
                    },
                    {
                        "title": _("Учебные подразделения"),
                        "icon": "school",
                        "link": reverse_lazy("admin:hrdepartment_app_trainingunit_changelist"),
                    },
                    {
                        "title": _("Учебные программы"),
                        "icon": "menu_book",
                        "link": reverse_lazy("admin:hrdepartment_app_trainingprogram_changelist"),
                    },
                    {
                        "title": _("Студенческие договоры"),
                        "icon": "contract",
                        "link": reverse_lazy("admin:hrdepartment_app_studentagreement_changelist"),
                    },
                    {
                        "title": _("Создание команды"),
                        "icon": "group_add",
                        "link": reverse_lazy("admin:hrdepartment_app_creatingteam_changelist"),
                    },
                    {
                        "title": _("Цели"),
                        "icon": "flag",
                        "link": reverse_lazy("admin:hrdepartment_app_purpose_changelist"),
                    },
                    {
                        "title": _("Причины отмены"),
                        "icon": "cancel",
                        "link": reverse_lazy("admin:hrdepartment_app_reasonforcancellation_changelist"),
                    },
                    {
                        "title": _("События пользователей"),
                        "icon": "event_note",
                        "link": reverse_lazy("admin:hrdepartment_app_databaseuserevent_changelist"),
                    },
                ],
            },

            # ==================== 12. ЗАДАЧИ И ПОРУЧЕНИЯ ====================
            {
                "title": _("Задачи и поручения"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Задачи"),
                        "icon": "task_alt",
                        "link": reverse_lazy("admin:tasks_app_task_changelist"),
                    },
                    {
                        "title": _("Категории задач"),
                        "icon": "category",
                        "link": reverse_lazy("admin:tasks_app_category_changelist"),
                    },
                    {
                        "title": _("Подзадачи / Чек-листы"),
                        "icon": "checklist",
                        "link": reverse_lazy("admin:tasks_app_subtask_changelist"),
                    },
                    {
                        "title": _("Поручения"),
                        "icon": "assignment_ind",
                        "link": reverse_lazy("admin:tasks_app_taskassignment_changelist"),
                    },
                    {
                        "title": _("Файлы задач"),
                        "icon": "attach_file",
                        "link": reverse_lazy("admin:tasks_app_taskfile_changelist"),
                    },
                    {
                        "title": _("Комментарии к задачам"),
                        "icon": "comment",
                        "link": reverse_lazy("admin:tasks_app_taskcomment_changelist"),
                    },
                    {
                        "title": _("История изменений задач"),
                        "icon": "history",
                        "link": reverse_lazy("admin:tasks_app_taskhistory_changelist"),
                    },
                ],
            },

            # ==================== 13. ПОРТАЛ И НАСТРОЙКИ ====================
            {
                "title": _("Портал и настройки"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Свойства портала"),
                        "icon": "settings",
                        "link": reverse_lazy("admin:administration_app_portalproperty_changelist"),
                    },
                    {
                        "title": _("Главное меню"),
                        "icon": "menu",
                        "link": reverse_lazy("admin:administration_app_mainmenu_changelist"),
                    },
                    {
                        "title": _("Уведомления"),
                        "icon": "notifications",
                        "link": reverse_lazy("admin:administration_app_notification_changelist"),
                    },
                    {
                        "title": _("Шаблоны документов"),
                        "icon": "data_thresholding",
                        "link": reverse_lazy("admin:administration_app_templatedocument_changelist"),
                    },
                ],
            },

            # ==================== 14. ИНВЕНТАРНЫЙ УЧЕТ ОБОРУДОВАНИЯ ====================
            {
                "title": _("Инвентарный учёт оборудования"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Справочник оборудования"),
                        "icon": "devices",
                        "link": reverse_lazy("admin:ppequipment_app_equipment_changelist"),
                    },
                    {
                        "title": _("Связь оборудования с локацией"),
                        "icon": "place",
                        "link": reverse_lazy("admin:ppequipment_app_location_changelist"),
                    },
                    {
                        "title": _("Данные инвентаризации"),
                        "icon": "verified",
                        "link": reverse_lazy("admin:ppequipment_app_verification_changelist"),
                    },
                    {
                        "title": _("Даты инвентаризации"),
                        "icon": "event",
                        "link": reverse_lazy("admin:ppequipment_app_verificationdate_changelist"),
                    },
                    {
                        "title": _("Справочник «Назн-лит»"),
                        "icon": "category",
                        "link": reverse_lazy("admin:ppequipment_app_destlit_changelist"),
                    },
                    {
                        "title": _("Справочник местоположений"),
                        "icon": "location_on",
                        "link": reverse_lazy("admin:ppequipment_app_locationref_changelist"),
                    },
                    {
                        "title": _("Справочник типов ВС"),
                        "icon": "flight",
                        "link": reverse_lazy("admin:ppequipment_app_aircrafttype_changelist"),
                    },
                    {
                        "title": _("Справочник статусов контр-раб"),
                        "icon": "engineering",
                        "link": reverse_lazy("admin:ppequipment_app_contractorstatus_changelist"),
                    },
                ],
            },

            # ==================== 15. МЕНЕДЖЕР ПАРОЛЕЙ ====================
            {
                "title": _("Менеджер паролей"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Записи паролей"),
                        "icon": "lock",
                        "link": reverse_lazy("admin:password_manager_encryptedpassword_changelist"),
                    },
                    {
                        "title": _("Группы паролей"),
                        "icon": "folder",
                        "link": reverse_lazy("admin:password_manager_passwordgroup_changelist"),
                    },
                    {
                        "title": _("История изменений"),
                        "icon": "history",
                        "link": reverse_lazy("admin:password_manager_passwordhistory_changelist"),
                    },
                    {
                        "title": _("Хеши ключевых фраз"),
                        "icon": "vpn_key",
                        "link": reverse_lazy("admin:password_manager_userkeyhash_changelist"),
                    },
                ],
            },

            # ==================== 16. ЗАЯВКИ И ДОБРОВОЛЬНЫЕ СООБЩЕНИЯ ====================
            {
                "title": _("Заявки и сообщения"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Заявки"),
                        "icon": "confirmation_number",
                        "link": reverse_lazy("admin:tickets_app_ticket_changelist"),
                    },
                    {
                        "title": _("Добровольные сообщения"),
                        "icon": "mail",
                        "link": reverse_lazy("admin:tickets_app_message_changelist"),
                    },
                    {
                        "title": _("Вложения заявок"),
                        "icon": "attach_file",
                        "link": reverse_lazy("admin:tickets_app_attachment_changelist"),
                    },
                    {
                        "title": _("Настройки СДС"),
                        "icon": "manage_accounts",
                        "link": reverse_lazy("admin:tickets_app_ticketsettings_changelist"),
                    },
                ],
            },

            # ==================== 17. ЧАТ И ТЕЛЕГРАМ ====================
            {
                "title": _("Чат и коммуникации"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Сообщения чата"),
                        "icon": "chat",
                        "link": reverse_lazy("admin:chat_app_message_changelist"),
                    },
                    {
                        "title": _("Чаты Telegram"),
                        "icon": "forum",
                        "link": reverse_lazy("admin:telegram_app_chatid_changelist"),
                    },
                    {
                        "title": _("Уведомления Telegram"),
                        "icon": "send",
                        "link": reverse_lazy("admin:telegram_app_telegramnotification_changelist"),
                    },
                ],
            },

            # ==================== 18. БИБЛИОТЕКА И СОБЫТИЯ ====================
            {
                "title": _("Библиотека и события"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("События компании"),
                        "icon": "celebration",
                        "link": reverse_lazy("admin:library_app_companyevent_changelist"),
                    },
                    {
                        "title": _("Хэштеги"),
                        "icon": "tag",
                        "link": reverse_lazy("admin:library_app_hashtag_changelist"),
                    },
                    {
                        "title": _("Категории помощи"),
                        "icon": "help",
                        "link": reverse_lazy("admin:library_app_helpcategory_changelist"),
                    },
                    {
                        "title": _("Темы помощи"),
                        "icon": "help_outline",
                        "link": reverse_lazy("admin:library_app_helptopic_changelist"),
                    },
                    {
                        "title": _("Формы документов"),
                        "icon": "description",
                        "link": reverse_lazy("admin:library_app_documentform_changelist"),
                    },
                    {
                        "title": _("Конкурсы"),
                        "icon": "emoji_events",
                        "link": reverse_lazy("admin:library_app_contest_changelist"),
                    },
                    {
                        "title": _("Стихотворения"),
                        "icon": "book",
                        "link": reverse_lazy("admin:library_app_poem_changelist"),
                    },
                    {
                        "title": _("Голосования"),
                        "icon": "poll",
                        "link": reverse_lazy("admin:library_app_vote_changelist"),
                    },
                ],
            },

            # ==================== 19. КАРТЫ ====================
            {
                "title": _("Полетные карты"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Источники и слои карт"),
                        "icon": "map",
                        "link": reverse_lazy("admin:map_viewer_mapsource_changelist"),
                    },
                ],
            },
        ],
    },

    "SHOW_HISTORY": True,  # Кнопка "История" в changeform
    "SHOW_VIEW_ON_SITE": True,  # Кнопка "Посмотреть на сайте"
    "SHOW_BACK_BUTTON": True,  # Кнопка "Назад" в шапке формы редактирования

    # Отключите отладочные функции в production
    "ENVIRONMENT": "administration_app.environment_callback" if not IS_PRODUCTION else None,
    "ENVIRONMENT_TITLE_PREFIX": "administration_app.environment_title_prefix_callback" if not IS_PRODUCTION else None,

    "SITE_DROPDOWN": [
        {
            "icon": "diamond",
            "title": _("Корпоративный портал"),
            "link": "https://corp.barkol.ru",
            "attrs": {
                "target": "_blank",
            },
        },
        {
            "icon": "diamond",
            "title": _("Администрирование"),
            "link": reverse_lazy("admin:index"),
        },
    ],
    "TABS": [
        {
            "models": [
                # Administration
                "administration_app.portalproperty",
                "administration_app.mainmenu",
                "administration_app.notification",
                "administration_app.templatedocument",
                # Chat & Telegram
                "chat_app.message",
                "telegram_app.chatid",
                "telegram_app.telegramnotification",
                # Contracts
                "contracts_app.contract",
                "contracts_app.typecontract",
                "contracts_app.estate",
                "contracts_app.typeproperty",
                "contracts_app.typedocuments",
                "contracts_app.companyproperty",
                "contracts_app.posts",
                # Customers & Auth
                "customers_app.databaseuser",
                "customers_app.databaseuserworkprofile",
                "customers_app.databaseuserprofile",
                "customers_app.userpasskey",
                "customers_app.usercertificate",
                "customers_app.pushsubscription",
                "customers_app.identitydocuments",
                "customers_app.citizenships",
                "customers_app.viewdocumentsphysical",
                "customers_app.accesslevel",
                "customers_app.historychange",
                "customers_app.userstats",
                "customers_app.orgstructure",
                "customers_app.orgstructurenode",
                "customers_app.orgnodeleadershiphistory",
                "customers_app.division",
                "customers_app.job",
                "customers_app.posts",
                "customers_app.counteragent",
                "customers_app.counteragentdocuments",
                "customers_app.affiliation",
                "customers_app.biometricconsent",
                "customers_app.consenttype",
                "customers_app.documentsigner",
                "customers_app.harmfulworkingconditions",
                "customers_app.vacationschedule",
                "customers_app.vacationschedulelist",
                "customers_app.happybirthdaygreetings",
                "customers_app.apartments",
                "customers_app.apartmentbooking",
                # Flight planning
                "flight_planning.flightcrew",
                "flight_planning.crewmember",
                "flight_planning.pilotassignment",
                "flight_planning.aircraftmovement",
                "flight_planning.flightcrewnote",
                "flight_planning.aviationweatherstation",
                "flight_planning.aviationweatherobservation",
                "flight_planning.aviationweatherforecast",
                "flight_planning.coordinateweatherforecast",
                "flight_planning.periodicchecktype",
                "flight_planning.periodiccheckrecord",
                "flight_planning.employeerequiredcheck",
                "flight_planning.employeestatustype",
                "flight_planning.employeestatusrecord",
                # Finance
                "finance_app.organization",
                "finance_app.financialcontract",
                "finance_app.financialobligation",
                "finance_app.paymentschedule",
                "finance_app.paymentfact",
                "finance_app.debtsnapshot",
                "finance_app.creditagreement",
                "finance_app.creditpaymentschedule",
                "finance_app.creditpaymentfact",
                "finance_app.obligationtype",
                "finance_app.financeauditlog",
                "finance_app.synclog",
                "finance_app.notification",
                "finance_app.usernotificationsetting",
                # Mailbox
                "mailbox_app.mailaccount",
                "mailbox_app.mailbox",
                "mailbox_app.scheduledemail",
                "mailbox_app.scheduledemailattachment",
                "mailbox_app.mailcontact",
                "mailbox_app.mailtemplate",
                "mailbox_app.mailprintsettings",
                # Testing
                "testing_app.testing",
                "testing_app.question",
                "testing_app.questioncategory",
                "testing_app.testinggroup",
                "testing_app.testingassignment",
                "testing_app.testingattempt",
                "testing_app.lecturematerial",
                "testing_app.videolecture",
                "testing_app.materialviewlog",
                "testing_app.testingauditlog",
                # HR Department
                "hrdepartment_app.officialmemo",
                "hrdepartment_app.approvaloficialmemoprocess",
                "hrdepartment_app.businessprocessroutes",
                "hrdepartment_app.businessprocessdirection",
                "hrdepartment_app.documentsorder",
                "hrdepartment_app.orderdescription",
                "hrdepartment_app.documentsjobdescription",
                "hrdepartment_app.reportcard",
                "hrdepartment_app.timesheet",
                "hrdepartment_app.placeproductionactivity",
                "hrdepartment_app.productioncalendar",
                "hrdepartment_app.weekendday",
                "hrdepartment_app.preholidayday",
                "hrdepartment_app.typesuserworktime",
                "hrdepartment_app.medical",
                "hrdepartment_app.medicalorganisation",
                "hrdepartment_app.instructions",
                "hrdepartment_app.provisions",
                "hrdepartment_app.guidancedocuments",
                "hrdepartment_app.laborprotection",
                "hrdepartment_app.laborprotectioninstructions",
                "hrdepartment_app.briefings",
                "hrdepartment_app.documentacknowledgment",
                "hrdepartment_app.powerofattorney",
                "hrdepartment_app.outfitcard",
                "hrdepartment_app.operational",
                "hrdepartment_app.operationalwork",
                "hrdepartment_app.periodicwork",
                "hrdepartment_app.aircrafthourstracking",
                "hrdepartment_app.externalmaintenanceorganization",
                "hrdepartment_app.aviationcomponent",
                "hrdepartment_app.outfitcardcomponent",
                "hrdepartment_app.companymaintenancecertificate",
                "hrdepartment_app.maintenancereleasecertificate",
                "hrdepartment_app.equipmentname",
                "hrdepartment_app.equipmenttypemodel",
                "hrdepartment_app.maintenanceequipment",
                "hrdepartment_app.equipmentverificationrecord",
                "hrdepartment_app.maintenanceworkequipmentrequirement",
                "hrdepartment_app.equipmenttransferrequest",
                "hrdepartment_app.trainingunit",
                "hrdepartment_app.trainingprogram",
                "hrdepartment_app.studentagreement",
                "hrdepartment_app.creatingteam",
                "hrdepartment_app.purpose",
                "hrdepartment_app.reasonforcancellation",
                "hrdepartment_app.databaseuserevent",
                # Logistics & DocFlow
                "logistics_app.docflowdocument",
                "logistics_app.docflowdocumenttype",
                "logistics_app.docflowroutetemplate",
                "logistics_app.docflownumbercounter",
                "logistics_app.docflowapprovallog",
                "logistics_app.docflowcomment",
                "logistics_app.waybill",
                "logistics_app.shipmenttrip",
                "logistics_app.package",
                "logistics_app.packageitem",
                "logistics_app.cargoitemcatalog",
                "logistics_app.cargocategory",
                "logistics_app.packageimage",
                "logistics_app.packageeventlog",
                "logistics_app.nomenclature",
                "logistics_app.nomenclaturegroup",
                "logistics_app.nomenclatureunit",
                "logistics_app.grade",
                # Tasks
                "tasks_app.task",
                "tasks_app.category",
                "tasks_app.subtask",
                "tasks_app.taskassignment",
                "tasks_app.taskfile",
                "tasks_app.taskcomment",
                "tasks_app.taskhistory",
                # PPEquipment
                "ppequipment_app.equipment",
                "ppequipment_app.location",
                "ppequipment_app.verification",
                "ppequipment_app.verificationdate",
                "ppequipment_app.destlit",
                "ppequipment_app.locationref",
                "ppequipment_app.aircrafttype",
                "ppequipment_app.contractorstatus",
                # Password manager
                "password_manager.encryptedpassword",
                "password_manager.passwordgroup",
                "password_manager.passwordhistory",
                "password_manager.userkeyhash",
                # Tickets
                "tickets_app.ticket",
                "tickets_app.message",
                "tickets_app.attachment",
                "tickets_app.ticketsettings",
                # Library
                "library_app.companyevent",
                "library_app.hashtag",
                "library_app.helpcategory",
                "library_app.helptopic",
                "library_app.documentform",
                "library_app.contest",
                "library_app.poem",
                "library_app.vote",
                # Map viewer
                "map_viewer.mapsource",
            ],
            "items": [
                {
                    "title": _("Пользователи"),
                    "icon": "people",
                    "link": reverse_lazy("admin:customers_app_databaseuser_changelist"),
                },
                {
                    "title": _("Оргструктура"),
                    "icon": "account_tree",
                    "link": reverse_lazy("admin:customers_app_orgstructure_changelist"),
                },
                {
                    "title": _("Полеты"),
                    "icon": "flight",
                    "link": reverse_lazy("admin:flight_planning_flightcrew_changelist"),
                },
                {
                    "title": _("СЭД"),
                    "icon": "description",
                    "link": reverse_lazy("admin:logistics_app_docflowdocument_changelist"),
                },
                {
                    "title": _("Финансы"),
                    "icon": "account_balance",
                    "link": reverse_lazy("admin:finance_app_financialcontract_changelist"),
                },
                {
                    "title": _("Почта"),
                    "icon": "mail",
                    "link": reverse_lazy("admin:mailbox_app_mailaccount_changelist"),
                },
                {
                    "title": _("Тестирование"),
                    "icon": "quiz",
                    "link": reverse_lazy("admin:testing_app_testing_changelist"),
                },
                {
                    "title": _("Кадры (HR)"),
                    "icon": "badge",
                    "link": reverse_lazy("admin:hrdepartment_app_officialmemo_changelist"),
                },
                {
                    "title": _("Задачи"),
                    "icon": "task_alt",
                    "link": reverse_lazy("admin:tasks_app_task_changelist"),
                },
                {
                    "title": _("Договоры"),
                    "icon": "contract",
                    "link": reverse_lazy("admin:contracts_app_contract_changelist"),
                },
                {
                    "title": _("Логистика"),
                    "icon": "local_shipping",
                    "link": reverse_lazy("admin:logistics_app_waybill_changelist"),
                },
                {
                    "title": _("Пароли"),
                    "icon": "lock",
                    "link": reverse_lazy("admin:password_manager_encryptedpassword_changelist"),
                },
            ],
        },
    ],
}

