# -*- coding: utf-8 -*-
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hrdepartment_app", "0180_quarterly_bonus_groups"),
    ]

    operations = [
        migrations.AddField(
            model_name="documentsorder",
            name="created_on_portal",
            field=models.BooleanField(default=False, verbose_name="Создаётся на портале"),
        ),
    ]
