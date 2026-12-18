"""Заполнение реестра ReportAccessItem 15 основными отчётами портала (политика Б: denied)."""

from django.db import migrations


INITIAL_REPORTS = [
    # Учет рабочего времени
    ("reportcard_detail", "Табель РВ", "Учет рабочего времени", "hrdepartment_app:reportcard_detail", 10),
    ("reportcard_detail_year", "Табель РВ (годовой)", "Учет рабочего времени", "hrdepartment_app:reportcard_detail_year", 20),
    ("reportcard_detail_fact", "Табель РВ (факт)", "Учет рабочего времени", "hrdepartment_app:reportcard_detail_fact", 30),
    ("reportcard_detail_ias", "Табель РВ (ИАС)", "Учет рабочего времени", "hrdepartment_app:reportcard_detail_ias", 40),
    # Служебные поездки
    ("bpmemo_report", "Отчет по сотрудникам (СЗ)", "Служебные поездки", "hrdepartment_app:bpmemo_report", 50),
    ("management_dashboard", "Отчеты для руководства (дашборд)", "Служебные поездки", "hrdepartment_app:management_dashboard", 60),
    ("expense_report", "Отчет по служебным поездкам (расходы)", "Служебные поездки", "hrdepartment_app:expense_report", 70),
    # Персонал
    ("seasonality_report", "Сезонность отпусков", "Персонал", "hrdepartment_app:seasonality-report", 80),
    ("absence_analysis", "Анализ пропусков работы", "Персонал", "hrdepartment_app:absence_analysis", 90),
    ("weekday_analysis", "Влияние дня недели на отгулы", "Персонал", "hrdepartment_app:weekday-analysis", 100),
    ("time_distribution", "Распределение типов времени", "Персонал", "hrdepartment_app:time_distribution", 110),
    ("inactive_users", "Неактивные пользователи", "Персонал", "customers_app:inactive_users_report", 120),
    ("training_debt", "Расчет долга за обучение", "Персонал", "hrdepartment_app:training_debt_report", 130),
    ("apartments_usage", "Использование квартир", "Персонал", "customers_app:apartments_usage_report", 140),
    ("apartment_occupancy", "Занятость квартир на дату", "Персонал", "customers_app:apartment_occupancy_report", 150),
]


def populate_reports(apps, schema_editor):
    ReportAccessItem = apps.get_model("customers_app", "ReportAccessItem")
    for code, name, category, url_name, sort_order in INITIAL_REPORTS:
        ReportAccessItem.objects.update_or_create(
            code=code,
            defaults={
                "name": name,
                "category": category,
                "url_name": url_name,
                "default_policy": "denied",
                "sort_order": sort_order,
                "is_active": True,
            },
        )


def reverse_populate_reports(apps, schema_editor):
    ReportAccessItem = apps.get_model("customers_app", "ReportAccessItem")
    codes = [item[0] for item in INITIAL_REPORTS]
    ReportAccessItem.objects.filter(code__in=codes).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("customers_app", "0102_reportaccessitem_reportuseraccess"),
    ]

    operations = [
        migrations.RunPython(populate_reports, reverse_populate_reports),
    ]
