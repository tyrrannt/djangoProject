# -*- coding: utf-8 -*-
"""Создание групп прав для приказов о квартальной премии (просмотр и полный доступ)."""

from django.contrib.auth.management import create_permissions
from django.db import migrations


VIEW_GROUP_NAME = "Приказы о квартальной премии (просмотр)"
FULL_GROUP_NAME = "Приказы о квартальной премии (полный доступ)"


def create_quarterly_bonus_groups(apps, schema_editor):
    """Создаёт две группы прав и назначает разрешения на QuarterlyBonusOrder."""
    app_config = apps.get_app_config("hrdepartment_app")
    app_config.models_module = True
    create_permissions(app_config, verbosity=0)

    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    ContentType = apps.get_model("contenttypes", "ContentType")

    ct = ContentType.objects.filter(app_label="hrdepartment_app", model="quarterlybonusorder").first()
    if not ct:
        return

    view_perms = list(
        Permission.objects.filter(content_type=ct, codename__in=["view_quarterlybonusorder"])
    )
    full_perms = list(
        Permission.objects.filter(
            content_type=ct,
            codename__in=[
                "add_quarterlybonusorder",
                "change_quarterlybonusorder",
                "view_quarterlybonusorder",
                "delete_quarterlybonusorder",
            ],
        )
    )

    view_group, _ = Group.objects.get_or_create(name=VIEW_GROUP_NAME)
    if view_perms:
        view_group.permissions.add(*view_perms)

    full_group, _ = Group.objects.get_or_create(name=FULL_GROUP_NAME)
    if full_perms:
        full_group.permissions.add(*full_perms)


def remove_quarterly_bonus_groups(apps, schema_editor):
    """Удаляет созданные группы при откате миграции."""
    Group = apps.get_model("auth", "Group")
    Group.objects.filter(name__in=[VIEW_GROUP_NAME, FULL_GROUP_NAME]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("hrdepartment_app", "0179_quarterlybonusorder_quarterlybonusorderitem"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(create_quarterly_bonus_groups, remove_quarterly_bonus_groups),
    ]
