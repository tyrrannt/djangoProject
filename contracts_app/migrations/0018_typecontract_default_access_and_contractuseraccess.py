from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('contracts_app', '0017_estate_decommission_date'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='typecontract',
            name='default_access',
            field=models.ForeignKey(
                blank=True,
                help_text='Автоматически подставляется при создании договора этого типа',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to='customers_app.accesslevel',
                verbose_name='Уровень доступа по умолчанию',
            ),
        ),
        migrations.AlterField(
            model_name='typecontract',
            name='authorized_person',
            field=models.ManyToManyField(blank=True, to=settings.AUTH_USER_MODEL, verbose_name='Авторизованное лицо'),
        ),
        migrations.CreateModel(
            name='ContractUserAccess',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('is_active', models.BooleanField(default=True, verbose_name='Доступ активен')),
                ('access_scope', models.CharField(
                    choices=[
                        ('all', 'Полный доступ (все договоры)'),
                        ('by_level', 'По уровню доступа (+ исключения и расширения)'),
                        ('only_selected', 'Только выбранные типы и/или контрагенты'),
                    ],
                    default='by_level',
                    max_length=20,
                    verbose_name='Режим доступа',
                )),
                ('can_view', models.BooleanField(default=True, verbose_name='Просмотр договоров')),
                ('can_add', models.BooleanField(default=False, verbose_name='Создание договоров')),
                ('can_edit', models.BooleanField(default=False, verbose_name='Редактирование договоров')),
                ('can_delete', models.BooleanField(default=False, verbose_name='Удаление договоров')),
                ('can_view_unpublished', models.BooleanField(default=False, verbose_name='Просмотр неопубликованных')),
                ('can_report', models.BooleanField(default=False, verbose_name='Отчёты и экспорт Excel')),
                ('comment', models.CharField(blank=True, default='', max_length=255, verbose_name='Примечание')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='Обновлено')),
                ('allowed_counteragents', models.ManyToManyField(
                    blank=True,
                    related_name='allowed_contract_accesses',
                    to='customers_app.counteragent',
                    verbose_name='Разрешённые контрагенты',
                )),
                ('allowed_types', models.ManyToManyField(
                    blank=True,
                    related_name='allowed_user_accesses',
                    to='contracts_app.typecontract',
                    verbose_name='Разрешённые типы договоров',
                )),
                ('denied_counteragents', models.ManyToManyField(
                    blank=True,
                    related_name='denied_contract_accesses',
                    to='customers_app.counteragent',
                    verbose_name='Запрещённые контрагенты',
                )),
                ('denied_types', models.ManyToManyField(
                    blank=True,
                    related_name='denied_user_accesses',
                    to='contracts_app.typecontract',
                    verbose_name='Запрещённые типы договоров',
                )),
                ('max_access_level', models.ForeignKey(
                    blank=True,
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    to='customers_app.accesslevel',
                    verbose_name='Максимальный уровень доступа',
                )),
                ('updated_by', models.ForeignKey(
                    blank=True,
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='updated_contract_accesses',
                    to=settings.AUTH_USER_MODEL,
                    verbose_name='Кем обновлено',
                )),
                ('user', models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='contract_access',
                    to=settings.AUTH_USER_MODEL,
                    verbose_name='Сотрудник',
                )),
            ],
            options={
                'verbose_name': 'Доступ к договорам',
                'verbose_name_plural': 'Доступ к договорам',
                'ordering': ['user__last_name', 'user__first_name'],
            },
        ),
    ]
