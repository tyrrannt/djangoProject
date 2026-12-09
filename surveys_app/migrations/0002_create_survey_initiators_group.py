from django.db import migrations


GROUP_NAME = "Инициаторы опроса"


def create_initiators_group(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    ContentType = apps.get_model("contenttypes", "ContentType")

    group, _ = Group.objects.get_or_create(name=GROUP_NAME)
    content_type, _ = ContentType.objects.get_or_create(
        app_label="surveys_app",
        model="survey",
    )

    perm_specs = [
        ("add_survey", "Can add Опрос"),
        ("change_survey", "Can change Опрос"),
        ("view_survey", "Can view Опрос"),
        ("delete_survey", "Can delete Опрос"),
    ]
    perms = []
    for codename, name in perm_specs:
        perm, _ = Permission.objects.get_or_create(
            content_type=content_type,
            codename=codename,
            defaults={"name": name},
        )
        perms.append(perm)

    group.permissions.add(*perms)


def remove_initiators_group(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.filter(name=GROUP_NAME).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("surveys_app", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(create_initiators_group, remove_initiators_group),
    ]
