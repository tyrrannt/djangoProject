"""Регистрация отчёта по должностным инструкциям (по структуре) в реестре доступа к отчётам."""

from django.db import migrations


def add_report_item(apps, schema_editor):
    ReportAccessItem = apps.get_model("customers_app", "ReportAccessItem")
    ReportAccessItem.objects.update_or_create(
        code="jobdescription_structure",
        defaults={
            "name": "Отчёт по должностным инструкциям (по структуре)",
            "category": "Персонал",
            "url_name": "hrdepartment_app:jobdescription_structure_report",
            "default_policy": "denied",
            "sort_order": 160,
            "is_active": True,
        },
    )


def remove_report_item(apps, schema_editor):
    ReportAccessItem = apps.get_model("customers_app", "ReportAccessItem")
    ReportAccessItem.objects.filter(code="jobdescription_structure").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("customers_app", "0103_populate_report_access_items"),
    ]

    operations = [
        migrations.RunPython(add_report_item, remove_report_item),
    ]
