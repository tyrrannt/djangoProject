# -*- coding: utf-8 -*-
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("customers_app", "0096_databaseuserworkprofile_seniority_start_date"),
    ]

    operations = [
        migrations.AddField(
            model_name="databaseuserworkprofile",
            name="date_of_dismissal",
            field=models.DateField(blank=True, null=True, verbose_name="Дата увольнения"),
        ),
    ]
