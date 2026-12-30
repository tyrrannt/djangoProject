# -*- coding: utf-8 -*-
import os
from celery import Celery
from celery.schedules import crontab

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'djangoProject.settings')

app = Celery('djangoProject')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.conf.result_extended = True
app.autodiscover_tasks()

app.conf.beat_schedule = {
    'load_report_card': {
        'task': 'hrdepartment_app.tasks.report_card_separator',
        'schedule': crontab(minute='*/5'),
    },
    'sync_hr_directories': {
        'task': 'hrdepartment_app.tasks.sync_hr_directories_task',
        'schedule': crontab(minute='25,55'),
    },
    'load_database_user': {
        'task': 'hrdepartment_app.tasks.get_database_user',
        'schedule': crontab(minute='*/30'),
    },
    'birthday_gift': {
        'task': 'hrdepartment_app.tasks.happy_birthday',
        'schedule': crontab(hour='7', minute='0'),
    },
    'birthday_channel_telegram': {
        'task': 'hrdepartment_app.tasks.birthday_telegram',
        'schedule': crontab(hour='9', minute='30'),
    },
    'send_telegram_notify': {
        'task': 'hrdepartment_app.tasks.send_telegram_notify',
        'schedule': crontab(minute='*/1'),
    },
    'expire_old_bookings': {
        'task': 'hrdepartment_app.tasks.expire_old_bookings',
        'schedule': crontab(hour='0', minute='0'),
    },
    'sync_finance_directories': {
        'task': 'finance_app.tasks.sync_directories_task',
        'schedule': crontab(minute=0, hour='*/12'),
    },
    'sync_finance_debts': {
        'task': 'finance_app.tasks.sync_debts_task',
        'schedule': crontab(minute='*/30'),
    },
    'sync_finance_payments': {
        'task': 'finance_app.tasks.sync_payments_task',
        'schedule': crontab(minute='*/15'),
    },
    'sync_finance_credits': {
        'task': 'finance_app.tasks.sync_credits_task',
        'schedule': crontab(minute='*/8'),
    },
    'send_finance_payment_notifications': {
        'task': 'finance_app.tasks.send_upcoming_payment_notifications_task',
        'schedule': crontab(minute='*/10'),
    },
    'check_finance_overdraft_tranches': {
        'task': 'finance_app.tasks.check_overdraft_tranches_task',
        'schedule': crontab(hour=9, minute=0),
    },
    'testing_check_expired_attempts': {
        'task': 'testing_app.tasks.check_expired_attempts_task',
        'schedule': crontab(minute='*/5'),
    },
    'testing_deadline_reminders': {
        'task': 'testing_app.tasks.send_deadline_reminders_task',
        'schedule': crontab(hour='8', minute='0'),
    },
    'testing_auto_activate_scheduled_events': {
        'task': 'testing_app.tasks.auto_activate_scheduled_testings_task',
        'schedule': crontab(minute='*/15'),
    },
    'mailbox_process_scheduled_emails': {
        'task': 'mailbox_app.tasks.process_scheduled_emails_task',
        'schedule': crontab(minute='*/1'),
    },
    'mailbox_poll_unread_all': {
        'task': 'mailbox_app.tasks.poll_mailboxes_unread_task',
        'schedule': crontab(minute='*/1'),
        'kwargs': {'only_online': True},
    },
    'mailbox_poll_unread_nightly_full': {
        'task': 'mailbox_app.tasks.poll_mailboxes_unread_task',
        'schedule': crontab(hour='3', minute='30'),
        'kwargs': {'only_online': False},
    },
    'tasks_check_deadlines': {
        'task': 'tasks_app.tasks.check_task_deadlines_task',
        'schedule': crontab(minute='*/15'),
    },
    'tasks_create_recurring': {
        'task': 'tasks_app.tasks.create_recurring_tasks_task',
        'schedule': crontab(minute='*/30'),
    },
    'flight_sync_aviation_weather': {
        'task': 'flight_planning.tasks.sync_all_aviation_weather_task',
        'schedule': crontab(minute='*/30'),
    },
    'surveys_dispatch_scheduled_invitations': {
        'task': 'surveys_app.tasks.dispatch_scheduled_survey_invitations_task',
        'schedule': crontab(minute='*/5'),
    },
    'docflow_check_sla_deadlines': {
        'task': 'logistics_app.tasks.check_docflow_sla_deadlines_task',
        'schedule': crontab(minute=15, hour='9-18', day_of_week='1-5'),
    },


    # 'sync_finance_directories': {
    #     'task': 'finance_app.tasks.sync_directories_task',
    #     'schedule': crontab(minute=0, hour='*/12'),
    # },
    # 'sync_finance_debts': {
    #     'task': 'finance_app.tasks.sync_debts_task',
    #     'schedule': crontab(minute='*/30'),
    # },
    # 'sync_finance_payments': {
    #     'task': 'finance_app.tasks.sync_payments_task',
    #     'schedule': crontab(minute='*/15'),
    # },
    # 'sync_finance_credits': {
    #     'task': 'finance_app.tasks.sync_credits_task',
    #     'schedule': crontab(minute='*/15'),
    # },
    # 'send_finance_payment_notifications': {
    #     'task': 'finance_app.tasks.send_upcoming_payment_notifications_task',
    #     'schedule': crontab(hour=9, minute=0),
    # },
}

"""
Запуск планировщика (только в виртуальной среде: $source venv/bin/activate) :  $celery -A djangoProject worker -l INFO --beat
Пример планировщика: Смысл

crontab(): Выполняйте каждую минуту.
crontab(minute=0, hour=0): Выполнять ежедневно в полночь.
crontab(minute=0, hour='*/3') :Выполнять каждые три часа: полночь, 3 утра, 6 утра, 9 утра, полдень, 3 вечера, 6 вечера, 9 вечера.
crontab(minute=0, hour='0,3,6,9,12,15,18,21'): То же, что и предыдущий.
crontab(minute='*/15'): Выполняется каждые 15 минут.
crontab(day_of_week='sunday'): Выполняется каждую минуту (!) по воскресеньям.
crontab(minute='*', hour='*', day_of_week='sun'): То же, что и предыдущий.
crontab(minute='*/10',hour='3,17,22', day_of_week='thu,fri'): Выполнять каждые десять минут, но только между 3-4 часами утра, 5-6 часами вечера и 10-11 часами вечера по четвергам или пятницам.
crontab(minute=0, hour='*/2,*/3'): Выполнять каждый четный час и каждый час, кратный трем. Это означает: в каждый час за исключением: 1 утра, 5 утра, 7 утра, 11 утра, 1 вечера, 5 вечера, 7 вечера, 11 вечера.
crontab(minute=0, hour='*/5'): Выполнение часа, кратного 5. Это означает, что он срабатывает в 15:00, а не в 17:00 (так как 15:00 равно 24-часовому значению часов «15», которое делится на 5).
crontab(minute=0, hour='*/3,8-17'): Выполнять каждый час, кратный 3, и каждый час в рабочее время (с 8 утра до 5 вечера).
crontab(0, 0, day_of_month='2'): Выполнять во второй день каждого месяца.
crontab(0, 0, day_of_month='2-30/2'): Выполняйте в каждый четный день.
crontab(0, 0, day_of_month='1-7,15-21'): Выполнять в первую и третью недели месяца.
crontab(0, 0, day_of_month='11', month_of_year='5'): Выполняется одиннадцатого мая каждого года.
crontab(0, 0, month_of_year='*/3'): Выполнять каждый день в первый месяц каждого квартала.
"""