# -*- coding: utf-8 -*-
"""Data-миграция: наполняет 4 базовых корпоративных шаблона писем в PortalEmailTemplate."""

from django.db import migrations


def seed_email_templates(apps, schema_editor):
    from administration_app.email_templates_service import DEFAULT_EMAIL_TEMPLATES_SEED

    # На MariaDB/MySQL гарантируем поддержку utf8mb4 (эмодзи и спецсимволы)
    if schema_editor.connection.vendor == "mysql":
        schema_editor.execute(
            "ALTER TABLE administration_app_portalemailtemplate "
            "CONVERT TO CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )

    PortalEmailTemplate = apps.get_model("administration_app", "PortalEmailTemplate")
    for item in DEFAULT_EMAIL_TEMPLATES_SEED:
        slug = item["slug"]
        defaults = {k: v for k, v in item.items() if k != "slug"}
        PortalEmailTemplate.objects.get_or_create(slug=slug, defaults=defaults)


def reverse_seed(apps, schema_editor):
    from administration_app.email_templates_service import DEFAULT_EMAIL_TEMPLATES_SEED

    PortalEmailTemplate = apps.get_model("administration_app", "PortalEmailTemplate")
    slugs = [item["slug"] for item in DEFAULT_EMAIL_TEMPLATES_SEED]
    PortalEmailTemplate.objects.filter(slug__in=slugs).delete()


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ("administration_app", "0009_portalemailtemplate"),
    ]

    operations = [
        migrations.RunPython(seed_email_templates, reverse_seed),
    ]
