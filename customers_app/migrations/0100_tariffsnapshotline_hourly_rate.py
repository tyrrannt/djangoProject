# Generated manually for hourly tariff rate display in TariffSnapshotLine

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('customers_app', '0099_create_tariffication_groups'),
    ]

    operations = [
        migrations.AddField(
            model_name='tariffsnapshotline',
            name='hourly_rate',
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                default=None,
                max_digits=12,
                null=True,
                verbose_name='Часовая тарифная ставка, руб./час',
            ),
        ),
    ]
