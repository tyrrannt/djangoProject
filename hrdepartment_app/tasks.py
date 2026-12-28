# -*- coding: utf-8 -*-
from typing import Any, Dict, List, Optional, Tuple, Union
import calendar
import datetime

import json
import urllib.request
from collections import defaultdict
from random import randrange
import pandas as pd
from dateutil.relativedelta import relativedelta
import requests
import xlrd
from dateutil import rrule
from decouple import config
from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.db.models import Q
from django.template.loader import render_to_string
from django.utils.html import strip_tags
from core import logger
from administration_app.utils import (
    get_jsons_data_filter2,
    get_date_interval,
    get_jsons_data_filter, adjust_time, process_group_year, format_name_initials,
    send_notification, get_jsons_data, transliterate,
)
from contracts_app.models import Contract

from customers_app.models import DataBaseUser, Division, Posts, HappyBirthdayGreetings, VacationScheduleList, \
    VacationSchedule, Counteragent, DataBaseUserProfile, ApartmentBooking
from djangoProject import settings
from djangoProject.celery import app
from djangoProject.settings import EMAIL_HOST_USER, BASE_DIR, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID
from hrdepartment_app.models import (
    ReportCard,
    WeekendDay,
    check_day,
    ProductionCalendar, get_norm_time_at_custom_day,
)
from telegram_app.management.commands.bot import send_message_tg
from celery import shared_task
from hrdepartment_app.services.celery_services import (
    process_sick_leave, process_report_card_daily, process_vacation_check,
    process_save_report, process_vacation_schedule, process_get_vacation,
    process_sync_database_users, get_type_of_employment, process_get_year_report, run_full_staff_sync,
    sync_all_hr_directories,
)


TELEGRAM_PROXY = getattr(settings, "TELEGRAM_PROXY", None) or config("TELEGRAM_PROXY", default=config("WEATHER_PROXY", default="")).strip()
proxies = {"http": TELEGRAM_PROXY, "https": TELEGRAM_PROXY} if TELEGRAM_PROXY else None

# В tasks.py
@app.task()
def expire_old_bookings():
    today = datetime.date.today()
    ApartmentBooking.objects.filter(
        date_end__lt=today,
        is_active=True
    ).update(is_active=False)

def xldate_to_datetime(xldate):
    """
        Преобразует Excel-дату (в виде числа) в строку формата 'YYYY-MM-DD HH:MM:SS'.

        Использует библиотеку `xlrd`, чтобы конвертировать Excel-дату (float)
        в объект `datetime`, а затем в удобную для отображения строку.

        Args:
            xldate (float): Дата в формате Excel (серийное число).

        Returns:
            str: Строка даты и времени в формате 'YYYY-MM-DD HH:MM:SS'.
    """
    try:
        # Конвертируем Excel-дату в объект datetime
        datetime_date = xlrd.xldate_as_datetime(xldate, 0)

        # Возвращаем строку в нужном формате
        return datetime_date.strftime("%Y-%m-%d %H:%M:%S")

    except Exception as e:
        # Лучше логировать ошибки, чем просто печатать
        logger.error(f"Ошибка при преобразовании Excel-даты: {e}")
        return None


@app.task()
def send_email():
    print("It is work!")


@app.task()
def send_email_notification():
    count, errors = 0, 0
    for item in DataBaseUser.objects.filter(is_active=True).exclude(is_superuser=True):
        if item.user_work_profile.work_email_password:
            item.set_password(item.user_work_profile.work_email_password)
            item.save()
            mail_to = item.email
            subject_mail = (
                f"Уведомление о доступе к Вашей учетной записи на портале"
            )
            current_context = {
                "name": item.first_name,
                "surname": item.surname,
                "text": f"Уведомляем Вас, что для Вам открыт доступ к корпоративному порталу. Данные для авторизации указаны ниже:",
                "sign": f"Ваш логин: <u>{item.username}</u><br>Ваш пароль: <u>{item.user_work_profile.work_email_password}</u>",
                "color": "white",
            }
            text_content = render_to_string(
                "hrdepartment_app/change_password.html", current_context
            )
            html_content = render_to_string(
                "hrdepartment_app/change_password.html", current_context
            )
            plain_message = strip_tags(html_content)
            try:
                mail.send_mail(
                    subject_mail,
                    plain_message,
                    EMAIL_HOST_USER,
                    [
                        mail_to,
                        EMAIL_HOST_USER,
                    ],
                    html_message=html_content,
                )
                logger.info(f"Сообщение для {mail_to} отправлено!")
            except Exception as _ex:
                logger.error(f"Failed to send email to {mail_to} because {_ex}")
            count += 1
        else:
            errors += 1
        logger.error(f"Failed to change {errors} passwords!")
    return count, errors


@app.task()
def send_email_single_notification(pk):
    item = DataBaseUser.objects.get(pk=pk, is_active=True)
    mail_to = item.email
    subject_mail = (
        f"Уведомление о доступе к Вашей учетной записи на портале"
    )
    current_context = {
        "name": item.first_name,
        "surname": item.surname,
        "text": f"Уведомляем Вас, что для Вам открыт доступ к корпоративному порталу. Данные для авторизации указаны ниже:",
        "sign": f"Ваш логин: <u>{item.username}</u><br>Ваш пароль: <u>{item.user_work_profile.work_email_password}</u>",
        "color": "white",
    }
    text_content = render_to_string(
        "hrdepartment_app/change_password.html", current_context
    )
    html_content = render_to_string(
        "hrdepartment_app/change_password.html", current_context
    )
    plain_message = strip_tags(html_content)
    try:
        mail.send_mail(
            subject_mail,
            plain_message,
            EMAIL_HOST_USER,
            [
                mail_to,
                EMAIL_HOST_USER,
            ],
            html_message=html_content,
        )
        logger.info(f"Сообщение для {mail_to} отправлено!")
    except Exception as _ex:
        logger.debug(f"Failed to send email to {mail_to} because {_ex}")


def change_sign():
    """
    Обновляет поле 'sign' всех объектов модели HappyBirthdayGreetings.

    Эта функция извлекает все записи из модели `HappyBirthdayGreetings` и устанавливает
    для каждого объекта одно и то же значение в поле `sign`. После установки нового значения
    каждый объект сохраняется в базе данных.

    Атрибуты:
        list_obj (QuerySet): Все объекты модели HappyBirthdayGreetings.
        item (HappyBirthdayGreetings): Отдельный объект модели, чьё поле sign обновляется.
    """
    list_obj = HappyBirthdayGreetings.objects.all()
    for item in list_obj:
        item.sign = 'Генеральный директор<br>ООО Авиакомпания "БАРКОЛ"<br>Бархотов В.С.<br>и весь коллектив!!!'
        item.save()


def _build_birthday_post_description(item: DataBaseUser, age: int) -> str:
    """Формирует текст поста-поздравления с ДР."""
    if item.gender == "male":
        return f"Сегодня {item} празднует свой {age}-й день рождения!"
    return f"Сегодня {item} празднует свой 18-й день рождения!"


def send_mail(
    person: DataBaseUser,
    age: int,
    record: Posts,
    connection=None,
    force: bool = False,
) -> bool:
    """
    Отправляет поздравительное email-сообщение пользователю с днем рождения
    в едином корпоративном стиле (с AI-генерацией и фоллбэком на HappyBirthdayGreetings).
    Возвращает True при успешной отправке.
    """
    if record.email_send and not force:
        return False
    mail_to = (person.email or "").strip()
    if not mail_to:
        logger.warning(f"Skip birthday email for user pk={person.pk}: empty email")
        return False

    from administration_app.email_templates_service import build_birthday_email

    subject_mail, html_content = build_birthday_email(person, age)
    plain_message = strip_tags(html_content)
    recipients = [mail_to]
    if EMAIL_HOST_USER and mail_to.lower() != str(EMAIL_HOST_USER).strip().lower():
        recipients.append(EMAIL_HOST_USER)
    try:
        email_msg = mail.EmailMultiAlternatives(
            subject=subject_mail,
            body=plain_message,
            from_email=EMAIL_HOST_USER,
            to=recipients,
            connection=connection,
        )
        email_msg.attach_alternative(html_content, "text/html")
        email_msg.send(fail_silently=False)
        record.email_send = True
        record.save(update_fields=["email_send"])
        return True
    except Exception as _ex:
        logger.error(f"Failed to send birthday email to user pk={person.pk} ({mail_to}): {_ex}")
        return False


def send_birthday_emails_for_date(target_date=None, user_ids=None, force: bool = False) -> dict:
    """
    Создаёт сегодняшние посты и рассылает поздравления с ДР за указанную дату.
    Безопасно работает при нескольких именинниках в один день:
    - ищет/создаёт пост строго за сегодняшнюю дату (не блокируется прошлогодними постами);
    - изолирует ошибки каждого сотрудника через try/except;
    - использует одно общее SMTP-соединение на всю рассылку.
    """
    import time as _time

    today_date = target_date or datetime.date.today()
    division = [item.pk for item in Division.objects.filter(active=True)]
    qs = (
        DataBaseUser.objects.filter(
            Q(birthday__day=today_date.day) & Q(birthday__month=today_date.month)
        )
        .exclude(is_active=False)
        .exclude(is_ppa=True)
        .select_related("user_work_profile__job", "user_work_profile__divisions")
        .order_by("title")
    )
    if user_ids is not None:
        clean_ids = [int(uid) for uid in user_ids if str(uid).isdigit()]
        qs = qs.filter(pk__in=clean_ids)

    birthday_people = list(qs)
    result = {
        "date": today_date.strftime("%d.%m.%Y"),
        "found": len(birthday_people),
        "sent": [],
        "skipped": [],
        "errors": [],
    }
    if not birthday_people:
        return result

    responsible = DataBaseUser.objects.filter(pk=1).first() or DataBaseUser.objects.filter(username="proxmox").first()

    connection = None
    try:
        connection = mail.get_connection(fail_silently=False)
        try:
            connection.open()
        except Exception as conn_err:
            logger.warning(f"[BirthdayEmail] Предварительное открытие SMTP не удалось (будет переоткрыто): {conn_err}")
            connection = None

        for idx, item in enumerate(birthday_people):
            user_label = (item.title or str(item)).strip()
            try:
                age = today_date.year - item.birthday.year
                description = _build_birthday_post_description(item, age)
                post_title = f"День рождения: {format_name_initials(item.title)}"[:100]

                post = Posts.objects.filter(
                    post_description=description,
                    post_date_start=today_date,
                ).first()
                if post is None:
                    post = Posts.objects.create(
                        post_title=post_title,
                        post_description=description,
                        allowed_placed=True,
                        responsible=responsible,
                        post_date_start=today_date,
                        post_date_end=today_date,
                    )
                    if division:
                        post.post_divisions.add(*division)

                if post.email_send and not force:
                    result["skipped"].append({"id": item.pk, "title": user_label, "reason": "уже отправлено сегодня"})
                    continue

                mail_to = (item.email or "").strip()
                if not mail_to:
                    result["skipped"].append({"id": item.pk, "title": user_label, "reason": "не указан email"})
                    continue

                ok = send_mail(item, age, post, connection=connection, force=force)
                if ok:
                    result["sent"].append({"id": item.pk, "title": user_label, "email": mail_to})
                    if idx < len(birthday_people) - 1:
                        _time.sleep(0.5)
                else:
                    result["errors"].append({"id": item.pk, "title": user_label, "error": "ошибка отправки SMTP"})
            except Exception as exc:
                logger.exception(f"[BirthdayEmail] Ошибка обработки именинника pk={item.pk}: {exc}")
                result["errors"].append({"id": item.pk, "title": user_label, "error": str(exc)[:200]})
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass

    logger.info(
        f"[BirthdayEmail] Итог за {result['date']}: найдено={result['found']}, "
        f"отправлено={len(result['sent'])}, пропущено={len(result['skipped'])}, "
        f"ошибок={len(result['errors'])}"
    )
    return result


@app.task()
def birthday_telegram():
    """Отправляет поздравления именинников текущего дня в корпоративный Telegram-канал.

    Использует настроенный прокси TELEGRAM_PROXY / WEATHER_PROXY (wireproxy) для надежной
    доставки сообщений через requests.post в обход региональных блокировок.

    Returns:
        None.
    """
    today = datetime.datetime.today()
    list_obj = (
        DataBaseUser.objects.filter(Q(birthday__day=today.day) & Q(birthday__month=today.month))
        .exclude(is_active=False)
        .exclude(is_ppa=True)
        .order_by('title')
    )
    from administration_app.email_templates_service import build_birthday_telegram_wish

    api_url = f'https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage'
    messages = f'<b>\U0001F382 Сегодня {today.strftime("%d.%m.%Y")}:\n</b>'
    count = 0
    for item in list_obj:
        job_name = (
            item.user_work_profile.job.name
            if (getattr(item, "user_work_profile", None) and getattr(item.user_work_profile, "job", None))
            else ""
        )
        ai_wish = build_birthday_telegram_wish(item)
        wish_line = f"\n<i>{ai_wish}</i>" if ai_wish else ""
        if item.gender == "male":
            age = today.year - item.birthday.year
            messages += f'\n<blockquote>{job_name}\n<b>{item.title}</b>\nпразднует свой {age}-й день рождения!{wish_line}</blockquote>\n'
        else:
            messages += f'\n<blockquote>{job_name}\n<b>{item.title}</b>\nпразднует свой 18-й день рождения! \U0001F339{wish_line}</blockquote>\n'
        count += 1
    messages += '\n<b>Поздравляем\nС Днём Рождения! \U0001f389 \U0001f389 \U0001f389</b>'
    # Вставка картинки в сообщение, если есть. &#8205; - это символ невидимого неразрывного пробела
    messages += '<a href="https://corp.barkol.ru/static/admin_templates/img/Cakes_Candles_Holidays.jpg">&#8205;</a>'

    if count >= 1:
        try:
            response = requests.post(
                api_url,
                json={
                    'chat_id': TELEGRAM_CHAT_ID,
                    'parse_mode': 'html',
                    'text': messages,
                    'disable_web_page_preview': False,
                },
                proxies=proxies,
                timeout=10,
            )
            if response.status_code == 200:
                logger.info(f"Telegram birthday notification sent successfully: HTTP {response.status_code}")
            else:
                logger.error(f"Telegram birthday notification failed [HTTP {response.status_code}]: {response.text}")
        except Exception as e:
            logger.error(f"Exception while sending Telegram birthday notification: {e}")

        # Дублирование поздравления в мессенджер MAX (канал MAX_CHAT_ID + подписчики notify_birthdays)
        try:
            from django.conf import settings as dj_settings
            from max_app.models import MaxChat
            from max_app.services.max_service import UniversalMaxService

            if UniversalMaxService.get_token():
                max_chat_id = (getattr(dj_settings, "MAX_CHAT_ID", "") or "").strip()
                if max_chat_id:
                    UniversalMaxService.send_message_sync(chat_id=max_chat_id, text=messages)
                subscribers = MaxChat.objects.filter(is_active=True, notify_birthdays=True)
                for sub in subscribers:
                    if max_chat_id and str(sub.chat_id).strip() == max_chat_id:
                        continue
                    UniversalMaxService.send_message_sync(
                        user_id=sub.max_user_id,
                        chat_id=(sub.chat_id or None),
                        text=messages,
                    )
        except Exception as max_exc:
            logger.warning("Exception while sending MAX birthday notification: %s", max_exc)


@app.task()
def holiday_telegram():
    """Отправляет праздничное поздравление в корпоративный Telegram-канал.

    Использует настроенный прокси TELEGRAM_PROXY / WEATHER_PROXY (wireproxy) для надежной
    доставки сообщений через requests.post в обход региональных блокировок.

    Returns:
        None.
    """
    today = datetime.datetime.today()
    api_url = f'https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage'
    messages = f'<b>Уважаемые коллеги!\n</b>'
    count = 1
    messages += f'\n<blockquote> Поздравляем вас с Днём Победы! Желаем вам чистого неба над головой, мира и добра. Пусть в вашей жизни всегда будет радость и счастье!</blockquote>\n'
    # Вставка картинки в сообщение, если есть. &#8205; - это символ невидимого неразрывного пробела
    messages += '<a href="https://corp.barkol.ru/static/admin_templates/img/9may.jpg">&#8205;</a>'

    if count >= 1:
        try:
            response = requests.post(
                api_url,
                json={
                    'chat_id': TELEGRAM_CHAT_ID,
                    'parse_mode': 'html',
                    'text': messages,
                    'disable_web_page_preview': False,
                },
                proxies=proxies,
                timeout=10,
            )
            if response.status_code == 200:
                logger.info(f"Telegram holiday notification sent successfully: HTTP {response.status_code}")
            else:
                logger.error(f"Telegram holiday notification failed [HTTP {response.status_code}]: {response.text}")
        except Exception as e:
            logger.error(f"Exception while sending Telegram holiday notification: {e}")


def happy_birthday_loc():
    today = datetime.datetime.today()
    posts_dict = dict()
    division = [item.pk for item in Division.objects.filter(active=True)]
    list_birthday_people = DataBaseUser.objects.filter(
        Q(birthday__day=today.day) & Q(birthday__month=today.month)
    )
    description = ""
    for item in list_birthday_people:
        age = today.year - item.birthday.year
        description = f"Сегодня {item} празднует свой {age}-й день рождения!"
        posts_dict = {
            "post_description": description,
            "allowed_placed": True,
            "responsible": DataBaseUser.objects.get(pk=1, is_active=True),
            "post_date_start": datetime.datetime.today(),
            "post_date_end": datetime.datetime.today(),
        }
        post, created = Posts.objects.update_or_create(
            post_description=description, defaults=posts_dict
        )

        if created:
            post.post_divisions.add(*division)
            post.save()
            if not post.email_send:
                send_mail(item, age, post)
        else:
            if not post.email_send:
                send_mail(
                    item,
                    age,
                    Posts.objects.filter(post_description=description).first(),
                )


@app.task()
def send_telegram_notify():
    print(send_message_tg())
    dt = datetime.datetime.now()

    if dt.hour == 23 and dt.minute == 30:
        get_sick_leave(dt.year, 1)
    if dt.hour == 23 and dt.minute == 35:
        get_sick_leave(dt.year, 2)
    if dt.hour == 23 and dt.minute == 40:
        report_card_separator_daily()
    if dt.hour == 23 and dt.minute == 50:
        get_vacation()


@app.task()
def happy_birthday():
    return send_birthday_emails_for_date()


# @app.task()
# def report_card_separator():
#     try:
#         file = pathlib.Path.joinpath(BASE_DIR, 'rsync/timecontrol/PersonsWorkLite.txt')
#         logger.info(f'File received: {file}')
#     except Exception as _ex:
#         logger.info(f'File opening error: {_ex}')
#     import re
#     result = {}
#     try:
#         with open(file, encoding='cp1251') as fd:
#             for line in fd:
#                 match = re.search(r'\D*', line)
#                 start_time = line[len(match[0]) + 5:len(match[0]) + 21]
#                 end_time = line[len(match[0]) + 21:-1]
#                 if end_time:
#                     result.update({f'{match[0]}': [start_time, end_time]})
#                     search_user = match[0].split(' ')
#                     try:
#                         user_obj = DataBaseUser.objects.get(last_name=search_user[0], first_name=search_user[1],
#                                                             surname=search_user[2])
#                         report_card_day = datetime.datetime.strptime(
#                             xldate_to_datetime(float(start_time.replace(',', '.'))), '%Y-%m-%d %H:%M:%S')
#
#                         kwargs = {
#                             'report_card_day': report_card_day.date(),
#                             'employee': user_obj,
#                             'start_time': datetime.datetime.strptime(
#                                 xldate_to_datetime(float(start_time.replace(',', '.'))), '%Y-%m-%d %H:%M:%S').time(),
#                             'end_time': datetime.datetime.strptime(
#                                 xldate_to_datetime(float(end_time.replace(',', '.'))), '%Y-%m-%d %H:%M:%S').time(),
#                         }
#                         ReportCard.objects.update_or_create(report_card_day=report_card_day.date(), employee=user_obj,
#                                                             defaults=kwargs)
#                     except Exception as _ex:
#                         logger.error(f'{match[0]} not found in the database: {_ex}')
#         return result
#     except IOError:
#         logger.error(f'File opening error: {IOError}')
#     finally:
#         fd.close()


# @app.task()
# def report_card_separator():
#     import pandas as pd
#     # Load the xlsx file
#     excel_data = pd.read_excel(pathlib.Path.joinpath(BASE_DIR, 'rsync/timecontrol/PersonsWorkLite.xls'))
#     # Read the values of the file in the dataframe
#     data = pd.DataFrame(excel_data, columns=['ФИО', 'Дата', 'Время прихода', 'Время ухода'])
#     # # Print the content
#     dictionary = data.to_dict('records')
#     for key in dictionary:
#         usr, d1, t1, t2 = key['ФИО'], key['Дата'], key['Время прихода'], key['Время ухода']
#
#         search_user = usr.split(' ')
#         try:
#             user_obj = DataBaseUser.objects.get(last_name=search_user[0], first_name=search_user[1],
#                                                 surname=search_user[2])
#             kwargs = {
#                 'report_card_day': datetime.datetime.date(d1),
#                 'employee': user_obj,
#                 'start_time': datetime.datetime.time(t1),
#                 'end_time': datetime.datetime.time(t2),
#             }
#             ReportCard.objects.update_or_create(report_card_day=datetime.datetime.date(d1), employee=user_obj,
#                                                 defaults=kwargs)
#         except Exception as _ex:
#             logger.error(f'{key} not found in the database: {_ex}')
#     return dictionary


@shared_task(bind=True, max_retries=3)
def report_card_separator(self):
    """Периодическая задача Celery для синхронизации интервалов СКУД TimeControl за текущий день.

    Делегирует исполнение в process_report_card_daily(0, 0, 0) сервисного слоя.

    Returns:
        dict: Результаты синхронизации интервалов СКУД.

    Raises:
        Exception: Повторяет задачу через self.retry при сетевых ошибках или сбоях сервера СКУД.
    """
    logger.info("Celery task report_card_separator started")
    try:
        res = process_report_card_daily(0, 0, 0)
        logger.info(f"Celery task report_card_separator completed: {res}")
        return res
    except Exception as exc:
        logger.error(f"Error in report_card_separator task: {exc}", exc_info=True)
        raise self.retry(exc=exc, countdown=60)


def calc_diff(start, end):
    today = datetime.date.today()
    d_start = datetime.datetime.combine(today, start)
    d_end = datetime.datetime.combine(today, end)
    if d_start < d_end:
        diff = d_end - d_start
    else:
        diff = end
    return diff


@shared_task(bind=True, max_retries=3)
def save_report(self):
    try:
        return process_save_report()
    except Exception as e:
        logger.error(f"Ошибка сохранения отчета: {e}")
        raise self.retry(exc=e)


@shared_task(bind=True, max_retries=3)
def get_year_report(self, report_year=None, html_mode=True):
    """Задача Celery для формирования годового отчета табеля рабочего времени сотрудников.

    Делегирует аналитический расчет в process_get_year_report сервисного слоя.

    Args:
        report_year (Optional[int]): Год для формирования отчета (по умолчанию текущий).
        html_mode (bool): Возврат HTML-строки (True) или DataFrame (False).

    Returns:
        Union[str, pd.DataFrame, dict]: Сформированный годовой отчет табеля.

    Raises:
        Exception: Повторяет задачу через self.retry при ошибках построения отчета.
    """
    logger.info(f"Celery task get_year_report started for year={report_year}")
    try:
        res = process_get_year_report(report_year=report_year, html_mode=html_mode)
        logger.info("Celery task get_year_report completed successfully")
        return res
    except Exception as exc:
        logger.error(f"Error in get_year_report task: {exc}", exc_info=True)
        raise self.retry(exc=exc, countdown=60)


@shared_task(bind=True, max_retries=3)
def get_vacation(self, year=None):
    """Задача Celery для синхронизации фактических данных отпусков сотрудников с 1С ЗУП.

    Делегирует выполнение функции process_get_vacation в сервисном слое.

    Args:
        year (Optional[int]): Год синхронизации (по умолчанию текущий календарный год).

    Returns:
        dict: Результат выполнения со статусом и количеством созданных записей табеля.

    Raises:
        Exception: Повторяет задачу через self.retry при сбоях сети или 1С.
    """
    logger.info(f"Celery task get_vacation started for year={year}")
    try:
        res = process_get_vacation(year=year)
        logger.info(f"Celery task get_vacation completed: {res}")
        return res
    except Exception as exc:
        logger.error(f"Error in get_vacation task: {exc}", exc_info=True)
        raise self.retry(exc=exc, countdown=60)



@shared_task(bind=True, max_retries=3)
def vacation_check(self):
    try:
        return process_vacation_check()
    except Exception as e:
        logger.error(f"Ошибка синхронизации графика отпусков: {e}")
        raise self.retry(exc=e)


@app.task()
def vacation_schedule_send(triger=0, user_id=0):
    if triger==0:
        if user_id == 0:
            employee = DataBaseUser.objects.all().exclude(is_active=False)
        else:
            employee = DataBaseUser.objects.filter(pk=user_id)
    else:
        employee = DataBaseUser.objects.filter(is_superuser=True).exclude(is_active=False)
    sender = DataBaseUser.objects.get(last_name="Кирюшкина", is_active=True)
    for item in employee:
        get_vacation_shedule = VacationSchedule.objects.filter(employee=item, years=2026)
        if len(get_vacation_shedule) > 0:
            message = ""
            for unit in get_vacation_shedule:
                message += f"С {unit.start_date.strftime('%d.%m.%Y')} на {unit.days} календарных дней. <br />"
            current_context = {
                "greetings": "Уважаемый"
                if item.gender == "male"
                else "Уважаемая",
                "person": str(item),
                "message": message,
            }
            logger.debug(f"Email string: {current_context}")
            subject_mail = "График отпусков"
            mail_to = item.email
            try:
                send_notification(sender, mail_to, subject_mail, "administration_app/vacation_send.html",
                                  current_context, attachment='', division=3, document=3)
            except Exception as _ex:
                logger.debug(f"Failed to send email. {_ex}")


# @app.task()
# def vacation_schedule():
#     def search_vacation(name, people):
#         """
#         Поиск отпуска по названию в списке людей.
#
#         Аргументы:
#             name (str): Имя для поиска.
#             people (list): список словарей, представляющих людей, каждый из которых содержит ключ «Сотрудник_Key».
#
#         Возврат:
#             list: список словарей, представляющих людей, у которых «Сотрудник_Key» равен данному имени.
#         """
#         return [element for element in people if element["Сотрудник_Key"] == name]
#
#     vacation_list = list()
#     graph_vacacion = get_jsons_data_filter(
#         "Document", "ГрафикОтпусков", "Number", "710-лс", 0, 0, False, True
#     )
#     postponement_of_vacation = get_jsons_data_filter(
#         "Document",
#         "ПереносОтпуска",
#         "year(ИсходнаяДатаНачала)",
#         2023,
#         0,
#         0,
#         False,
#         False,
#     )
#     for item in graph_vacacion["value"][0]["Сотрудники"]:
#         postponement_list = search_vacation(
#             item["Сотрудник_Key"], postponement_of_vacation["value"]
#         )
#         finded = 0
#         if len(postponement_list) == 0:
#             vacation_list.append(item)
#         else:
#             for unit in postponement_list:
#                 if unit["ИсходнаяДатаНачала"] == item["ДатаНачала"]:
#                     for slice_element in unit["Переносы"]:
#                         item["ДатаНачала"] = slice_element["ДатаНачала"]
#                         item["ДатаОкончания"] = slice_element["ДатаОкончания"]
#                         item["КоличествоДней"] = slice_element["КоличествоДней"]
#                         item["Примечание"] = "Перенос отпуска №: " + unit["Number"]
#                         vacation_list.append(item)
#                         finded = 1
#                 if finded == 0:
#                     vacation_list.append(item)
#     year = datetime.datetime.today().year
#     for report_record in ReportCard.objects.filter(
#             Q(report_card_day__year=year) & Q(record_type="18")
#     ):
#         report_record.delete()
#     docs = graph_vacacion["value"][0]["Ref_Key"]
#     counter = 1
#     report_card_list = list()
#     for item in vacation_list:
#         if (
#                 datetime.datetime.strptime(item["ДатаОкончания"][:10], "%Y-%m-%d")
#                 >= datetime.datetime.today()
#         ):
#             if DataBaseUser.objects.filter(ref_key=item["Сотрудник_Key"]).exists():
#                 del item["Ref_Key"]
#                 del item["LineNumber"]
#                 del item["ФизическоеЛицо_Key"]
#                 usr_obj = DataBaseUser.objects.get(ref_key=item["Сотрудник_Key"])
#                 item["Сотрудник_Key"] = DataBaseUser.objects.get(
#                     ref_key=item["Сотрудник_Key"]
#                 ).title
#                 item["ДатаНачала"] = datetime.datetime.strptime(
#                     item["ДатаНачала"][:10], "%Y-%m-%d"
#                 )
#                 # item['ДатаОкончания'] = datetime.datetime.strptime(item['ДатаОкончания'][:10], "%Y-%m-%d")
#                 period = list(
#                     rrule.rrule(
#                         rrule.DAILY,
#                         count=item["КоличествоДней"],
#                         dtstart=item["ДатаНачала"],
#                     )
#                 )
#                 for unit in period:
#                     if unit > datetime.datetime.today():
#                         kwargs_obj = {
#                             "report_card_day": unit,
#                             "employee": usr_obj,
#                             "start_time": datetime.datetime(1, 1, 1, 9, 30),
#                             "end_time": datetime.datetime(1, 1, 1, 18, 00),
#                             "record_type": "18",
#                             "reason_adjustment": "График отпусков"
#                             if item["Примечание"] == ""
#                             else item["Примечание"],
#                             "doc_ref_key": docs,
#                         }
#                         report_card_list.append(kwargs_obj)
#                         counter += 1
#
#     try:
#         objs = ReportCard.objects.bulk_create(
#             [ReportCard(**q) for q in report_card_list]
#         )
#     except Exception as _ex:
#         logger.error(f"Ошибка синхронизации графика отпусков {_ex}")
#     return logger.info(f"Создано {len(objs)} записей")


@shared_task(bind=True, max_retries=3)
def vacation_schedule(self, year=None):
    try:
        return process_vacation_schedule(year)
    except Exception as e:
        logger.error(f"Ошибка генерации графика отпусков: {e}")
        raise self.retry(exc=e)


@shared_task(bind=True, max_retries=3)
def report_card_separator_daily(self, year=0, month=0, day=0):
    try:
        return process_report_card_daily(year, month, day)
    except Exception as e:
        logger.error(f"Ошибка получения табеля за день: {e}")
        raise self.retry(exc=e)


def report_card_separator_loc():
    current_data1 = datetime.datetime.date(datetime.datetime(2023, 6, 1))
    current_data2 = datetime.datetime.date(datetime.datetime(2023, 6, 7))
    rec_obj = ReportCard.objects.filter(
        Q(report_card_day__gte=current_data1)
        & Q(report_card_day__lte=current_data2)
        & Q(record_type="1")
    )
    for item in rec_obj:
        # print(item)
        item.delete()
    url = f"http://192.168.10.233:5053/api/time/intervals?startdate={current_data1}&enddate={current_data2}"
    # url = 'http://192.168.10.233:5053/api/time/intervals?startdate=2020-01-01&enddate=2023-06-04&FULLNAME=Елистратова'
    source_url = url
    try:
        response = requests.get(source_url, auth=("proxmox", "PDO#rLv@Server"))
    except Exception as _ex:
        return f"{_ex} ошибка"
    dicts = json.loads(response.text)
    for item in dicts["data"]:
        usr = item["FULLNAME"]
        current_data = datetime.datetime.strptime(item["STARTDATE"], "%d.%m.%Y").date()
        current_intervals = True if item["ISGO"] == "0" else False
        start_time = datetime.datetime.strptime(
            item["STARTTIME"], "%d.%m.%Y %H:%M:%S"
        ).time()
        if current_intervals:
            end_time = datetime.datetime.strptime(
                item["ENDTIME"], "%d.%m.%Y %H:%M:%S"
            ).time()
        else:
            end_time = datetime.datetime(1, 1, 1, 0, 0).time()
        rec_no = int(item["rec_no"])

        search_user = usr.split(" ")
        try:
            user_obj = DataBaseUser.objects.get(
                last_name=search_user[0],
                first_name=search_user[1],
                surname=search_user[2],
                is_active=True
            )
            kwargs = {
                "report_card_day": current_data,
                "employee": user_obj,
                "start_time": start_time,
                "end_time": end_time,
                "record_type": "1",
                "current_intervals": current_intervals,
            }
            ReportCard.objects.update_or_create(
                report_card_day=current_data,
                employee=user_obj,
                rec_no=rec_no,
                defaults=kwargs,
            )
        except Exception as _ex:
            logger.error(f"{item['FULLNAME']} not found in the database: {_ex}")
    return dicts


# @app.task()
# def get_sick_leave(year, trigger):
#     """
#     Получение неявок на рабочее место.
#     :param year: Год, за который запрашиваем информацию.
#     :param trigger: 1 - больничные, 2 - мед осмотры.
#     :return:
#     """
#     if trigger == 1:
#         url = f"http://192.168.10.11/72095052-970f-11e3-84fb-00e05301b4e4/odata/standard.odata/InformationRegister_ДанныеСостоянийСотрудников_RecordType?$format=application/json;odata=nometadata&$filter=year(Окончание)%20eq%20{year}%20and%20Состояние%20eq%20%27Болезнь%27"
#         trigger_type = "StandardODATA.Document_БольничныйЛист"
#         record_type = "16"
#     if trigger == 2:
#         url = f"http://192.168.10.11/72095052-970f-11e3-84fb-00e05301b4e4/odata/standard.odata/InformationRegister_ДанныеСостоянийСотрудников_RecordType?$format=application/json;odata=nometadata&$filter=year(Окончание)%20eq%20{year}%20and%20ВидВремени_Key%20eq%20guid%27e58f3899-3c5b-11ea-a186-0cc47a7917f4%27"
#         trigger_type = "StandardODATA.Document_ОплатаПоСреднемуЗаработку"
#         record_type = "17"
#     if trigger == 3:
#         url = f"http://192.168.10.11/72095052-970f-11e3-84fb-00e05301b4e4/odata/standard.odata/InformationRegister_ДанныеСостоянийСотрудников_RecordType?$format=application/json;odata=nometadata&$filter=year(Окончание)%20eq%20{year}%20and%20Состояние%20eq%20%27ДополнительныеВыходныеДниНеОплачиваемые%27"
#         trigger_type = "StandardODATA.Document_Отгул"
#         record_type = "20"
#
#     source_url = url
#     try:
#         response = requests.get(
#             source_url, auth=(config("HRM_LOGIN"), config("HRM_PASS"))
#         )
#         dt = json.loads(response.text)
#         rec_number_count = 0
#         for item in dt["value"]:
#             if item["Recorder_Type"] == trigger_type and item["Active"]:
#                 interval = get_date_interval(
#                     datetime.datetime.strptime(item["Начало"][:10], "%Y-%m-%d"),
#                     datetime.datetime.strptime(item["Окончание"][:10], "%Y-%m-%d"),
#                 )
#                 rec_list = ReportCard.objects.filter(
#                     doc_ref_key=item["ДокументОснование"]
#                 )
#                 for record in rec_list:
#                     record.delete()
#                 user_obj = ""
#
#                 try:
#                     user_obj = DataBaseUser.objects.get(ref_key=item["Сотрудник_Key"], is_active=True)
#                 except Exception as _ex:
#                     logger.error(f"{item['Сотрудник_Key']} не найден в базе данных")
#                 if user_obj != "":
#                     for date in interval:
#                         rec_number_count += 1
#                         start_time, end_time, type_of_day = check_day(
#                             date,
#                             datetime.datetime(1, 1, 1, 9, 30).time(),
#                             datetime.datetime(1, 1, 1, 18, 0).time(),
#                         )
#                         kwargs_obj = {
#                             "report_card_day": date,
#                             "employee": user_obj,
#                             "rec_no": rec_number_count,
#                             "doc_ref_key": item["ДокументОснование"],
#                             "record_type": record_type,
#                             "reason_adjustment": "Запись введена автоматически из 1С ЗУП",
#                             "start_time": start_time,
#                             "end_time": end_time,
#                         }
#                         ReportCard.objects.update_or_create(
#                             report_card_day=date,
#                             doc_ref_key=item["ДокументОснование"],
#                             defaults=kwargs_obj,
#                         )
#     except Exception as _ex:
#         logger.debug(f"654654654 {_ex}")
#         return {"value": _ex}

# @app.task()
# def get_sick_leave(year, trigger):
#     """
#     Получение неявок на рабочее место.
#     :param year: Год, за который запрашиваем информацию.
#     :param trigger: 1 - больничные, 2 - мед осмотры, 3 - неоплачиваемые выходные.
#     :return: dict с результатом выполнения задачи.
#     """
#     # Словарь для определения URL, типа документа и record_type по trigger
#     config_map = {
#         1: {
#             "url": f"http://192.168.10.11/72095052-970f-11e3-84fb-00e05301b4e4/odata/standard.odata/InformationRegister_ДанныеСостоянийСотрудников_RecordType?$format=application/json;odata=nometadata&$filter=year(Окончание)%20eq%20{year}%20and%20Состояние%20eq%20%27Болезнь%27",
#             "trigger_type": "StandardODATA.Document_БольничныйЛист",
#             "record_type": "16"
#         },
#         2: {
#             "url": f"http://192.168.10.11/72095052-970f-11e3-84fb-00e05301b4e4/odata/standard.odata/InformationRegister_ДанныеСостоянийСотрудников_RecordType?$format=application/json;odata=nometadata&$filter=year(Окончание)%20eq%20{year}%20and%20ВидВремени_Key%20eq%20guid%27e58f3899-3c5b-11ea-a186-0cc47a7917f4%27",
#             "trigger_type": "StandardODATA.Document_ОплатаПоСреднемуЗаработку",
#             "record_type": "17"
#         },
#         3: {
#             "url": f"http://192.168.10.11/72095052-970f-11e3-84fb-00e05301b4e4/odata/standard.odata/InformationRegister_ДанныеСостоянийСотрудников_RecordType?$format=application/json;odata=nometadata&$filter=year(Окончание)%20eq%20{year}%20and%20Состояние%20eq%20%27ДополнительныеВыходныеДниНеоплачиваемые%27",
#             "trigger_type": "StandardODATA.Document_Отгул",
#             "record_type": "20"
#         }
#     }
#
#     if trigger not in config_map:
#         logger.error(f"Неизвестный триггер: {trigger}")
#         return {"error": f"Неизвестный триггер: {trigger}"}
#
#     source_url = config_map[trigger]["url"]
#     trigger_type = config_map[trigger]["trigger_type"]
#     record_type = config_map[trigger]["record_type"]
#
#     try:
#         response = requests.get(
#             source_url,
#             auth=(config("HRM_LOGIN"), config("HRM_PASS")),
#             timeout=10  # Добавлен таймаут для безопасности
#         )
#         response.raise_for_status()  # Проверка HTTP статуса
#         dt = json.loads(response.text)
#         rec_number_count = 0
#
#         for item in dt["value"]:
#             if item["Recorder_Type"] == trigger_type and item.get("Active", False):
#                 start_date = datetime.datetime.strptime(item["Начало"][:10], "%Y-%m-%d").date()
#                 end_date = datetime.datetime.strptime(item["Окончание"][:10], "%Y-%m-%d").date()
#                 interval = get_date_interval(start_date, end_date)
#
#                 try:
#                     user_obj = DataBaseUser.objects.get(ref_key=item["Сотрудник_Key"], is_active=True)
#                 except DataBaseUser.DoesNotExist:
#                     # logger.error(f"{item['Сотрудник_Key']} не найден в базе данных")
#                     continue  # Пропускаем запись, если сотрудник не найден
#
#                 existing_records = ReportCard.objects.filter(doc_ref_key=item["ДокументОснование"])
#                 existing_dates = {rec.report_card_day for rec in existing_records}
#                 target_dates = set(interval)
#
#                 to_add = target_dates - existing_dates
#                 to_delete = existing_dates - target_dates
#
#                 # Удаляем только лишние дни
#                 if to_delete:
#                     ReportCard.objects.filter(
#                         doc_ref_key=item["ДокументОснование"],
#                         report_card_day__in=to_delete
#                     ).delete()
#
#                 for date in to_add:
#                     rec_number_count += 1
#                     start_time, end_time, type_of_day = check_day(
#                         date,
#                         datetime.time(9, 30),
#                         datetime.time(18, 0)
#                     )
#
#                     kwargs_obj = {
#                         "report_card_day": date,
#                         "employee": user_obj,
#                         "rec_no": rec_number_count,
#                         "doc_ref_key": item["ДокументОснование"],
#                         "record_type": record_type,
#                         "reason_adjustment": "Запись введена автоматически из 1С ЗУП",
#                         "start_time": start_time,
#                         "end_time": end_time,
#                     }
#
#                     ReportCard.objects.update_or_create(
#                         report_card_day=date,
#                         doc_ref_key=item["ДокументОснование"],
#                         defaults=kwargs_obj
#                     )
#
#         return {"status": "success", "count": rec_number_count}
#
#     except requests.RequestException as req_ex:
#         logger.error(f"Ошибка запроса к API: {req_ex}")
#         return {"error": "Ошибка при получении данных", "details": str(req_ex)}
#     except json.JSONDecodeError as json_ex:
#         logger.error(f"Ошибка декодирования JSON: {json_ex}")
#         return {"error": "Ошибка JSON", "details": str(json_ex)}
#     except Exception as ex:
#         logger.exception("Произошла неожиданная ошибка")
#         return {"error": "Неизвестная ошибка", "details": str(ex)}

@shared_task(bind=True, max_retries=3)
def get_sick_leave(self, year, trigger):
    """
    Получение неявок на рабочее место.
    """
    try:
        return process_sick_leave(year, trigger)
    except Exception as e:
        logger.error(f"Ошибка получения неявок: {e}")
        raise self.retry(exc=e)


@app.task(bind=True)
def send_mail_notification(self, mail_attributes: dict, obj, item):
    """
    Метод для отправки писем
    :param mail_attributes: Словарь с параметрами для отправки писем, содержащий следующие параметры:
    - subject: Тема письма.
    - sender: Адрес отправителя.
    - receiver: Адрес получателя. Тип: список
    - template_name: Название шаблона.
    - attachment_path: Путь к файлу для отправки.
    - current_context: Контекст для шаблона. Для шаблона используется словарь с данными из контекста.

    :return: Возвращает True если письмо отправлено, иначе False
    """
    # Метод для отправки писем
    html_content = render_to_string(
        mail_attributes["template_name"], mail_attributes["current_context"]
    )
    plain_message = strip_tags(html_content)

    try:
        email = EmailMultiAlternatives(mail_attributes["subject"], plain_message, mail_attributes["sender"],
                                       [*mail_attributes["receiver"]])
        email.attach_alternative(html_content, "text/html")
        if "attachment_path" in mail_attributes:
            # file_name = pathlib.Path.joinpath(BASE_DIR, mail_attributes["attachment_path"])
            file_name_string = str(BASE_DIR) + mail_attributes["attachment_path"]
            # print(file_name_string)
            with open(file_name_string, 'rb') as file:
                file_content = file.read()
            # mime_type = magic.from_buffer(file_content, mime=True)
            # Extract the filename from the attachment_path

            # email.attach(file_name_string, file_content, mime_type)
            email.attach_file(file_name_string)
        # Send the email
        email.send()
        logger.info(f"Сообщение для {mail_attributes['receiver']} отправлено!")
        obj.change_status(item, True)
        obj.save()
    except Exception as exc:
        logger.debug(f"Failed to send email to {mail_attributes['receiver']} because {exc}")
        raise self.retry(exc=exc)


@app.task()
def upload_json(data, trigger):
    match trigger:
        case 0:
            for item in data:
                counteragent = {
                    "ref_key": item['fields']['ref_key'],
                    "short_name": item['fields']['short_name'] if item['fields']['short_name'] else '',
                    "full_name": item['fields']['full_name'],
                    "inn": item['fields']['inn'],
                    "kpp": item['fields']['kpp'] if item['fields']['kpp'] else '',
                    "ogrn": item['fields']['ogrn'],
                    "type_counteragent": item['fields']['type_counteragent'],
                    "juridical_address": item['fields']['juridical_address'],
                    "physical_address": item['fields']['physical_address'],
                    "email": item['fields']['email'] if item['fields']['email'] else '',
                    "phone": item['fields']['phone'] if item['fields']['phone'] else '',
                    "base_counteragent": item['fields']['base_counteragent'],
                    "director": item['fields']['director'],
                    "accountant": item['fields']['accountant'],
                    "contact_person": item['fields']['contact_person'],
                }
                try:
                    obj, created = Counteragent.objects.update_or_create(inn=item['fields']['inn'],
                                                                         kpp=item['fields']['kpp'],
                                                                         defaults=counteragent)
                    if created:
                        logger.info(f"Объект: {item} успешно создан")
                except Exception as _exc:
                    logger.error(f"Не удалось создать объект  {item}")
        case 1:
            Contract.objects.all().delete()
            for item in data:
                contract = {
                    "contract_counteragent_id": int(item['contract_counteragent']),
                    "contract_number": item['contract_number'],
                    "date_conclusion": item['date_conclusion'] if item['date_conclusion'] else None,
                    "subject_contract": item['subject_contract'],
                    "cost": float(item['cost']) if item['cost'] else 0,
                    "type_of_contract_id": item['type_of_contract'],
                    "type_of_document_id": item['type_of_document'],
                    "closing_date": item['closing_date'] if item['closing_date'] else None,
                    "prolongation": item['prolongation'],
                    "comment": item['comment'],
                    "date_entry": item['date_entry'] if item['date_entry'] else None,
                    "executor_id": item['executor'],
                    "doc_file": item['doc_file'],
                    "access_id": item['access'],
                    "allowed_placed": item['allowed_placed'],
                    "actuality": item['actuality'],
                    "official_information": item['official_information'],
                }

                try:
                    obj, created = Contract.objects.update_or_create(
                        contract_counteragent_id=item['contract_counteragent'],
                        contract_number=item['contract_number'],
                        date_conclusion=item['date_conclusion'],
                        defaults=contract)
                    if created:
                        try:
                            if len(item['divisions']) > 0:
                                obj.divisions.set(item['divisions'])
                        except TypeError:
                            pass
                        try:
                            if len(item['type_property']) > 0:
                                obj.type_property.set(item['type_property'])
                        except TypeError:
                            pass
                        try:
                            if len(item['employee']) > 0:
                                obj.employee.set(item['employee'])
                        except TypeError:
                            pass
                        logger.info(f"Объект: {item} успешно создан")
                except Exception as _exc:
                    logger.error(f"Не удалось создать объект  {_exc}")


def get_type_of_employment(Ref_Key):
    data = get_jsons_data_filter(
        "Document", "ПриемНаРаботу", "Сотрудник_Key", Ref_Key, 0, 0, True, True
    )
    match len(data["value"]):
        case 0:
            return False
        case 1:
            if data["value"][0]["ВидЗанятости"] in ["ОсновноеМестоРаботы", "Совместительство"]:
                return True
        case _:
            for item in data["value"]:
                if (
                        item["ВидЗанятости"] in ["ОсновноеМестоРаботы", "Совместительство"]
                        and item["ИсправленныйДокумент_Key"]
                        != "00000000-0000-0000-0000-000000000000"
                ):
                    return True
    return False


def get_filter_list(filter_list, variable, meaning):
    """
    Поиск элементов в списке словарей
    :param filter_list: Список значений
    :param variable: Ключ
    :param meaning: Значение
    :return: Вывод первого элемента списка в случае если поиск завершился успешно, иначе False
    """
    result = list(
        filter(lambda item_filter: item_filter[variable] == meaning, filter_list)
    )
    return result[0] if len(result) == 1 else False


@shared_task(bind=True, max_retries=3)
def get_database_user(self):
    """Периодическая задача Celery для синхронизации сотрудников и физлиц из 1С ЗУП.

    Делегирует исполнение в process_sync_database_users сервисного слоя.

    Returns:
        dict: Результаты синхронизации со статусом и количеством обновленных/созданных записей.

    Raises:
        Exception: Повторяет задачу через self.retry при сетевых ошибках 1С.
    """
    logger.info("Celery task get_database_user started")
    try:
        res = process_sync_database_users()
        logger.info(f"Celery task get_database_user completed: {res}")
        return res
    except Exception as exc:
        logger.error(f"Error in get_database_user task: {exc}", exc_info=True)
        raise self.retry(exc=exc, countdown=60)


@shared_task(bind=True, max_retries=1)
def sync_all_staff_from_1c_task(self, report_id: str):
    """Полная 3-этапная синхронизация сотрудников из 1С с сохранением отчёта изменений в кэш."""
    logger.info(f"Celery task sync_all_staff_from_1c_task started: report_id={report_id}")
    return run_full_staff_sync(report_id)


@shared_task(bind=True, max_retries=2)
def sync_hr_directories_task(self):
    """Периодическая синхронизация кадровых справочников (подразделения, должности, вредности, медорганизации)."""
    logger.info("Celery task sync_hr_directories_task started")
    res = sync_all_hr_directories()
    logger.info(f"Celery task sync_hr_directories_task completed: {res}")
    return res


@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=10,
    name="hrdepartment_app.tasks.process_memo_notification_task",
)
def process_memo_notification_task(
    self,
    process_id: int,
    event_type: str,
    actor_id: Optional[int] = None,
    extra_context: Optional[Dict[str, Any]] = None,
) -> bool:
    """Фоновая задача Celery для отправки уведомлений по событиям служебных записок.

    Args:
        self: Экземпляр текущей задачи Celery.
        process_id (int): Первичный ключ процесса ApprovalOficialMemoProcess.
        event_type (str): Тип бизнес-события ('SUBMITTED', 'APPROVED', 'LOCATION_SET',
            'ORDER_ISSUED', 'ORIGINALS_RECEIVED', 'TRANSFERRED_TO_ACCOUNTING',
            'COMPLETED', 'CANCELLED', 'REJECTED').
        actor_id (Optional[int]): ID пользователя-инициатора события.
        extra_context (Optional[Dict[str, Any]]): Дополнительные параметры контекста.

    Returns:
        bool: True при успешной обработке уведомления.

    Raises:
        self.retry: При сбоях отправки с экспоненциальным backoff.
    """
    logger.info(
        "[Celery:MemoNotify] Старт обработки события '%s' для СЗ ID=%d (попытка %d)",
        event_type,
        process_id,
        self.request.retries + 1,
    )
    try:
        from hrdepartment_app.services.memo_notification_service import MemoNotificationService
        success = MemoNotificationService.handle_event_sync(
            process_id=process_id,
            event_type=event_type,
            actor_id=actor_id,
            extra_context=extra_context,
        )
        return success
    except Exception as exc:
        logger.error(
            "[Celery:MemoNotify] Ошибка при обработке события %s для СЗ ID=%d: %s",
            event_type,
            process_id,
            exc,
            exc_info=True,
        )
        countdown = (2 ** self.request.retries) * 10
        raise self.retry(exc=exc, countdown=countdown)

