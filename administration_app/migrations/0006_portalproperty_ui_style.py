# Generated manually for Enterprise Glass UI style setting

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('administration_app', '0005_webterminalsession'),
    ]

    operations = [
        migrations.AddField(
            model_name='portalproperty',
            name='ui_style',
            field=models.CharField(
                choices=[
                    ('standard', 'Стандарт 2026'),
                    ('glass', 'Стекло 2026 (Enterprise Glass)'),
                ],
                default='standard',
                max_length=20,
                verbose_name='Стиль интерфейса по умолчанию',
            ),
        ),
    ]
