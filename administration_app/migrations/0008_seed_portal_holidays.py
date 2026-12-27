# -*- coding: utf-8 -*-
"""Data-миграция: наполняет базовый набор праздников БАРКОЛ в PortalHoliday."""

from django.db import migrations


def seed_default_holidays(apps, schema_editor):
    from administration_app.holidays_service import DEFAULT_HOLIDAYS_SEED

    # На MariaDB/MySQL таблица могла создаться с кодировкой utf8mb3 (без поддержки эмодзи)
    if schema_editor.connection.vendor == "mysql":
        schema_editor.execute(
            "ALTER TABLE administration_app_portalholiday "
            "CONVERT TO CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )

    PortalHoliday = apps.get_model("administration_app", "PortalHoliday")
    for item in DEFAULT_HOLIDAYS_SEED:
        slug = item["slug"]
        defaults = {k: v for k, v in item.items() if k != "slug"}
        PortalHoliday.objects.get_or_create(slug=slug, defaults=defaults)


def reverse_seed(apps, schema_editor):
    from administration_app.holidays_service import DEFAULT_HOLIDAYS_SEED

    PortalHoliday = apps.get_model("administration_app", "PortalHoliday")
    slugs = [item["slug"] for item in DEFAULT_HOLIDAYS_SEED]
    PortalHoliday.objects.filter(slug__in=slugs).delete()


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ("administration_app", "0007_portalholiday"),
    ]

    operations = [
        migrations.RunPython(seed_default_holidays, reverse_seed),
    ]
