import csv
import datetime
import ipaddress
import json

from celery.result import AsyncResult
from django.contrib.auth.decorators import login_required
from django.utils.datastructures import MultiValueDictKeyError
import requests
from decouple import config
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import JsonResponse, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views import View
from django.views.decorators.http import require_POST, require_http_methods
from django.views.generic import ListView

from administration_app.models import PortalProperty
from administration_app.security_service import unban_ip_address, get_security_monitor_data
from administration_app.system_monitor_service import get_system_monitor_payload
from administration_app.celery_monitor_service import CeleryMonitorService
from administration_app.utils import get_client_ip, get_device_info
from contracts_app.models import Contract
from contracts_app.views import update_contract_dates_from_comment

from customers_app.models import DataBaseUser, Groups, Job, AccessLevel
from hrdepartment_app.models import ReportCard
from hrdepartment_app.tasks import get_sick_leave, birthday_telegram, upload_json, get_vacation, get_year_report, \
    save_report, send_email_notification, vacation_schedule_send, vacation_check, vacation_schedule
from finance_app.tasks import check_overdraft_tranches_task

from core import logger


# Create your views here.

def index(request):
    pass


# def get_sick_leave(year, triger):
#     """
#     Получение неявок на рабочее место.
#     :param year: Год, за который запрашиваем информацию.
#     :param triger: 1 - больничные, 2 - мед осмотры.
#     :return:
#     """
#     if triger == 1:
#         url = f'http://192.168.10.11/72095052-970f-11e3-84fb-00e05301b4e4/odata/standard.odata/InformationRegister_ДанныеСостоянийСотрудников_RecordType?$format=application/json;odata=nometadata&$filter=year(Окончание)%20eq%20{year}%20and%20Состояние%20eq%20%27Болезнь%27'
#         triger_type = 'StandardODATA.Document_БольничныйЛист'
#         record_type = '16'
#     if triger == 2:
#         url = f'http://192.168.10.11/72095052-970f-11e3-84fb-00e05301b4e4/odata/standard.odata/InformationRegister_ДанныеСостоянийСотрудников_RecordType?$format=application/json;odata=nometadata&$filter=year(Окончание)%20eq%20{year}%20and%20ВидВремени_Key%20eq%20guid%27e58f3899-3c5b-11ea-a186-0cc47a7917f4%27'
#         triger_type = 'StandardODATA.Document_ОплатаПоСреднемуЗаработку'
#         record_type = '17'
#
#     source_url = url
#     try:
#         response = requests.get(source_url, auth=(config('HRM_LOGIN'), config('HRM_PASS')))
#         dt = json.loads(response.text)
#         rec_number_count = 0
#         for item in dt['value']:
#             if item['Recorder_Type'] == triger_type and item['Active'] == True:
#                 interval = get_date_interval(datetime.datetime.strptime(item['Начало'][:10], "%Y-%m-%d"),
#                                              datetime.datetime.strptime(item['Окончание'][:10], "%Y-%m-%d"))
#                 rec_list = ReportCard.objects.filter(doc_ref_key=item['ДокументОснование'])
#                 for record in rec_list:
#                     record.delete()
#                 try:
#                     user_obj = DataBaseUser.objects.get(ref_key=item['Сотрудник_Key'])
#                     for date in interval:
#                         rec_number_count += 1
#                         start_time, end_time = check_day(date, datetime.datetime(1, 1, 1, 9, 30).time(),
#                                                          datetime.datetime(1, 1, 1, 18, 0).time())
#                         kwargs_obj = {
#                             'report_card_day': date,
#                             'employee': user_obj,
#                             'rec_no': rec_number_count,
#                             'doc_ref_key': item['ДокументОснование'],
#                             'record_type': record_type,
#                             'reason_adjustment': 'Запись введена автоматически из 1С ЗУП',
#                             'start_time': start_time,
#                             'end_time': end_time,
#                         }
#                         ReportCard.objects.update_or_create(report_card_day=date, doc_ref_key=item['ДокументОснование'],
#                                                             defaults=kwargs_obj)
#                         print(kwargs_obj)
#                 except Exception as _ex:
#                     logger.error(f"{item['Сотрудник_Key']} не найден в базе данных")
#     except Exception as _ex:
#         logger.debug(f'{_ex}')
#         return {'value': ""}

def import_data(request):
    error = {'error': ''}
    try:
        if request.method == 'POST' and request.FILES['json_file']:
            trigger = 2
            if request.POST.get('contragent') == "on":
                trigger = 0
            if request.POST.get('contract') == "on":
                trigger = 1
            json_file = request.FILES['json_file']
            dt = json.load(json_file)
            upload_json.delay(dt, trigger)
            error = {
                'error': 'Данные отправлены на сервер для загрузки. Результат загрузки можно посмотреть в файле debug.json'}
            return render(request, 'administration_app/success.html', context=error)
    except MultiValueDictKeyError:
        error = {'error': 'Не выбран файл'}
        return render(request, 'administration_app/json.html', context=error)
    return render(request, 'administration_app/json.html', context=error)


def export_users_to_csv(file_path):
    # Открываем файл для записи
    with open(file_path, mode='w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file, delimiter=';')

        # Записываем заголовки
        headers = ["Name", "Password", "FullName", "Description", "MailAddress", "Groups"]
        writer.writerow(headers)

        # Получаем данные из модели DataBaseUser
        users = DataBaseUser.objects.select_related('user_work_profile').all().exclude(is_active=False, is_ppa=True)

        # Записываем данные для каждого пользователя
        for user in users:
            email = user.email.split('@')[0] if user.email else ''
            full_name = user.get_title()
            password = user.user_work_profile.work_email_password if user.user_work_profile else ''

            row = [
                email,  # Name
                password,  # Password
                full_name,  # FullName
                "",  # Description
                email,  # MailAddress
                "",  # Groups
            ]
            writer.writerow(row)


def new_export_users_to_csv(file_path):
    # Открываем файл для записи
    with open(file_path, mode='w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file, delimiter=';')

        # Записываем заголовки
        headers = [
            "Порядковый номер", "Подразделение", "Табельный номер", "Фамилия", "Имя", "Отчество",
            "Дата рождения", "Должность", "Email"
        ]
        writer.writerow(headers)

        # Получаем данные из модели DataBaseUser с предварительной выборкой связанных данных
        users = DataBaseUser.objects.select_related(
            'user_work_profile', 'user_work_profile__divisions', 'user_work_profile__job'
        ).filter(is_active=True).order_by('user_work_profile__divisions__code', 'last_name')

        # Счетчик для порядкового номера
        counter = 1

        # Переменная для хранения текущего подразделения
        current_division = None

        # Записываем данные для каждого пользователя
        for user in users:
            # Получаем данные из связанных моделей
            work_profile = user.user_work_profile
            division = work_profile.divisions.name if work_profile and work_profile.divisions else "Не указано"
            job = work_profile.job.name if work_profile and work_profile.job else "Не указано"
            service_number = user.service_number if user.service_number else "Не указано"
            surname = user.surname if user.surname else ""
            first_name = user.first_name if user.first_name else ""
            last_name = user.last_name if user.last_name else ""
            birthday = user.birthday.strftime("%d.%m.%Y") if user.birthday else "Не указано"
            email = user.email if user.email else "Не указано"

            # Если подразделение изменилось, добавляем пустую строку для разделения
            if division != current_division:
                writer.writerow([])  # Пустая строка для разделения
                current_division = division

            # Формируем строку для записи в CSV
            row = [
                counter,  # Порядковый номер
                division,  # Подразделение
                service_number,  # Табельный номер
                last_name,  # Фамилия
                first_name,  # Имя
                surname,  # Отчество
                birthday,  # Дата рождения
                job,  # Должность
                email,  # Email
            ]
            writer.writerow(row)

            # Увеличиваем счетчик
            counter += 1

    # error = {'error': ''}
    # updated = 0
    # create = 0
    # if request.POST.get('contragent') == "on":
    #     try:
    #         if request.method == 'POST' and request.FILES['json_file']:
    #             json_file = request.FILES['json_file']
    #             data = json.load(json_file)
    #             for item in data:
    #                 counteragent = {
    #                     "ref_key": item['fields']['ref_key'],
    #                     "short_name": item['fields']['short_name'] if item['fields']['short_name'] else '',
    #                     "full_name": item['fields']['full_name'],
    #                     "inn": item['fields']['inn'],
    #                     "kpp": item['fields']['kpp'] if item['fields']['kpp'] else '',
    #                     "ogrn": item['fields']['ogrn'],
    #                     "type_counteragent": item['fields']['type_counteragent'],
    #                     "juridical_address": item['fields']['juridical_address'],
    #                     "physical_address": item['fields']['physical_address'],
    #                     "email": item['fields']['email'] if item['fields']['email'] else '',
    #                     "phone": item['fields']['phone'] if item['fields']['phone'] else '',
    #                     "base_counteragent": item['fields']['base_counteragent'],
    #                     "director": item['fields']['director'],
    #                     "accountant": item['fields']['accountant'],
    #                     "contact_person": item['fields']['contact_person'],
    #                 }
    #                 try:
    #                     obj, created = Counteragent.objects.update_or_create(inn=item['fields']['inn'],
    #                                                                          kpp=item['fields']['kpp'],
    #                                                                          defaults=counteragent)
    #                     if created:
    #                         create += 1
    #                     else:
    #                         updated += 1
    #                 except MultipleObjectsReturned:
    #                     error[
    #                         'error'] += f"Найдено нескольких объектов в базе данных с таким {item['fields']['inn']} \n"
    #             error['updated'] = updated
    #             error['created'] = create
    #             return render(request, 'administration_app/success.html', context=error)
    #     except MultiValueDictKeyError:
    #         error = {'error': 'Не выбран файл'}
    #         return render(request, 'administration_app/json.html', context=error)
    # if request.POST.get('contract') == "on":
    #     try:
    #         if request.method == 'POST' and request.FILES['json_file']:
    #             json_file = request.FILES['json_file']
    #             data = json.load(json_file)
    #             for item in data:
    #                 contract = {
    #                     "contract_counteragent_id": int(item['contract_counteragent']),
    #                     "contract_number": item['contract_number'],
    #                     "date_conclusion": item['date_conclusion'] if item['date_conclusion'] else None,
    #                     "subject_contract": item['subject_contract'],
    #                     "cost": float(item['cost']) if item['cost'] else 0,
    #                     "type_of_contract_id": item['type_of_contract'],
    #                     "type_of_document_id": item['type_of_document'],
    #                     "closing_date": item['closing_date'] if item['closing_date'] else None,
    #                     "prolongation": item['prolongation'],
    #                     "comment": item['comment'],
    #                     "date_entry": item['date_entry'] if item['date_entry'] else None,
    #                     "executor_id": item['executor'],
    #                     "doc_file": item['doc_file'],
    #                     "access_id": item['access'],
    #                     "allowed_placed": item['allowed_placed'],
    #                     "actuality": item['actuality'],
    #                     "official_information": item['official_information'],
    #
    #                 }
    #                 try:
    #                     # counteragent = Counteragent.objects.get(pk=item['contract_counteragent'])
    #                     # print(counteragent)
    #                     # new_obj = Contract(**contract)
    #                     # new_obj.save()
    #                     obj, created = Contract.objects.update_or_create(
    #                         contract_counteragent_id=item['contract_counteragent'],
    #                         contract_number=item['contract_number'],
    #                         date_conclusion=item['date_conclusion'],
    #                         defaults=contract)
    #                     if created:
    #                         if len(item['divisions']) > 0:
    #                             obj.divisions.set(item['divisions'])
    #                         if len(item['type_property']) > 0:
    #                             obj.type_property.set(item['type_property'])
    #                         if len(item['employee']) > 0:
    #                             obj.employee.set(item['employee'])
    #                         # obj.save()
    #                         create += 1
    #                     else:
    #                         updated += 1
    #                 except MultipleObjectsReturned:
    #                     error[
    #                         'error'] += f"Найдено нескольких объектов в базе данных с таким {item['fields']['inn']} \n"
    #             error['updated'] = updated
    #             error['created'] = create
    #             return render(request, 'administration_app/success.html', context=error)
    #     except MultiValueDictKeyError:
    #         error = {'error': 'Не выбран файл'}
    #         return render(request, 'administration_app/json.html', context=error)

    # return render(request, 'administration_app/json.html')


class PortalPropertyList(LoginRequiredMixin, ListView):
    model = PortalProperty

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        from django.contrib.auth.models import Group
        context['Group'] = Group.objects.all().order_by('name')
        context['title'] = 'Настройки портала'
        context['users'] = DataBaseUser.objects.filter(is_active=True).order_by('last_name', 'first_name')
        return context

    def get(self, request, *args, **kwargs):
        if self.request.user.is_superuser:
            # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                property_list = PortalProperty.objects.all()
                data = [property_item.get_data() for property_item in property_list]
                response = {'data': data}
                return JsonResponse(response)
            # Установка общих прав пользователя наследованием из групп
            if request.GET.get('update') == '0':
                group_list = [unit for unit in Groups.objects.filter(name__contains='Общая')]
                job_list = Job.objects.all()
                for item in job_list:
                    for unit in group_list:
                        item.group.add(unit.id)
            # Установка прав пользователя по трехуровневой модели (должность + персональные + защищенные роли)
            if request.GET.get('update') == '1':
                from administration_app.access_service import UserAccessService

                UserAccessService.sync_all_users_groups()
            # Обновить заголовки СЗ
            if request.GET.get('update') == '2':
                users_list = DataBaseUser.objects.all().exclude(is_superuser=True)
                user_access = AccessLevel.objects.get(level=3)
                for item in users_list:
                    item.user_access = user_access
                    item.save()
                # memo_list = OfficialMemo.objects.all()
                # for item in memo_list:
                #     if item.title == '':
                #         item.save()
            if request.GET.get('update') == '3':
                control_date = request.GET.get('control_date')
                if control_date:
                    current_data = datetime.datetime.strptime(control_date, '%Y-%m-%d').date()
                else:
                    current_data = datetime.datetime.today().date()
                rec_obj = ReportCard.objects.filter(Q(report_card_day=current_data) & Q(record_type='1'))
                for item in rec_obj:
                    print(item)
                    item.delete()
                # current_data1 = datetime.datetime.date(datetime.datetime(2023, 1, 1))
                # current_data2 = datetime.datetime.date(datetime.datetime(2023, 5, 25))
                url = f"http://192.168.10.233:5053/api/time/intervals?startdate={current_data}&enddate={current_data}"
                source_url = url
                try:
                    response = requests.get(source_url, auth=('proxmox', 'PDO#rLv@Server'))
                except Exception as _ex:
                    return f"{_ex} ошибка"
                dicts = json.loads(response.text)
                for item in dicts['data']:
                    usr = item['FULLNAME']
                    # current_data = datetime.datetime.strptime(item['STARTDATE'], "%d.%m.%Y").date()
                    current_intervals = True if item['ISGO'] == '0' else False
                    start_time = datetime.datetime.strptime(item['STARTTIME'], "%d.%m.%Y %H:%M:%S").time()
                    if current_intervals:
                        end_time = datetime.datetime.strptime(item['ENDTIME'], "%d.%m.%Y %H:%M:%S").time()
                    else:
                        end_time = datetime.datetime(1, 1, 1, 0, 0).time()
                    rec_no = int(item['rec_no'])

                    search_user = usr.split(' ')
                    try:
                        user_obj = DataBaseUser.objects.get(last_name=search_user[0], first_name=search_user[1],
                                                            surname=search_user[2])
                        kwargs = {
                            'report_card_day': current_data,
                            'employee': user_obj,
                            'start_time': start_time,
                            'end_time': end_time,
                            'record_type': '1',
                            'current_intervals': current_intervals,
                        }
                        ReportCard.objects.update_or_create(report_card_day=current_data, employee=user_obj,
                                                            rec_no=rec_no,
                                                            defaults=kwargs)
                    except Exception as _ex:
                        logger.error(f"{item['FULLNAME']} not found in the database: {_ex}")

            if request.GET.get('update') == '4':
                # change_password()
                result = send_email_notification.delay()
                # birthday_telegram()

                pass
                # vacation_check()
                # for report_record in ReportCard.objects.filter(Q(report_card_day__gte=datetime.datetime(2023, 1, 1, 0, 0)) & Q(record_type__in=['2', '3', '4', '5', '6', '7', '8', '9', '10', '11', '12', ])):
                #     report_record.delete()
                # date_admission, vacation = get_json_vacation(self.request.user.ref_key)
                # days = 0
                # for item in vacation['value']:
                #     if item['Active'] and not item['Компенсация']:
                #         if item['ВидЕжегодногоОтпуска_Key'] == 'ebbd9c67-cfaf-11e6-bad8-902b345cadc2':
                #             if datetime.datetime.strptime(item['ДатаНачала'][:10], "%Y-%m-%d") > date_admission:
                #                 days += int(item['Количество'])
                # year = relativedelta(datetime.datetime.today(), date_admission).years
                # month = relativedelta(datetime.datetime.today(), date_admission).months
                # dates = [dt for dt in rrule.rrule(rrule.MONTHLY, dtstart=date_admission, until=datetime.datetime.today())]
                # print(((len(dates)-1)*(28/12)) - days)
                # object_item = ApprovalOficialMemoProcess.objects.filter(document__official_memo_type='1')
                # for item in object_item:
                #     item.save()
                pass
                # report_card_separator_loc()
                # happy_birthday_loc()
                # Получение видов рабочего времени с 1с
                # dt = get_types_userworktime()
                # for item in dt['value']:
                #     # print(value)
                #     kwargs_obj = {
                #         'ref_key': item['Ref_Key'],
                #         'description': item['Description'],
                #         'letter_code': item['БуквенныйКод'],
                #         'active': False,
                #     }
                #     TypesUserworktime.objects.update_or_create(ref_key=item['Ref_Key'], defaults=kwargs_obj)
            if request.GET.get('update') == '5':
                # Получение неявок на рабочее место.
                try:
                    year = int(request.GET.get('year'))
                    get_sick_leave.delay(year, 1)
                except Exception as _ex:
                    year = datetime.datetime.today().year
                    get_sick_leave.delay(year, 1)
            if request.GET.get('update') == '7':
                # Получение неявок на рабочее место.
                try:
                    year = int(request.GET.get('year'))
                    get_sick_leave.delay(year, 2)
                except Exception as _ex:
                    year = datetime.datetime.today().year
                    get_sick_leave.delay(year, 2)
            if request.GET.get('update') == '8':
                try:
                    year = int(request.GET.get('year'))
                    get_sick_leave.delay(year, 3)
                except Exception as _ex:
                    year = datetime.datetime.today().year
                    get_sick_leave.delay(year, 3)
                # Получение неявок на рабочее место - Отгул
            if request.GET.get('update') == '6':
                birthday_telegram.delay()
            if request.GET.get('update') == '9':
                qs = Contract.objects.all()
                for item in qs:
                    try:
                        if item.pk == item.parent_category.pk:
                            item.parent_category = None
                            item.save()
                    except AttributeError:
                        pass
            if request.GET.get('update') == '10':
                try:
                    year = int(request.GET.get('year'))
                    get_vacation.delay(year)
                except Exception as _ex:
                    logger.error(f"Ошибка при получении отпусков {_ex}")
            if request.GET.get('update') == '11':
                get_year_report.delay()
            if request.GET.get('update') == '12':
                try:
                    groups = Groups.objects.all()
                    groups_dict = dict()
                    for item in groups:
                        jobs = Job.objects.filter(group=item)
                        users_list = []
                        for unit in jobs:
                            users_list += [user.title for user in
                                           DataBaseUser.objects.filter(user_work_profile__job=unit).exclude(
                                               is_active=False, is_ppa=True)]

                        groups_dict[item.name] = users_list
                    logger.info(f"Права групп: {groups_dict} ")
                    with open('groups.json', 'w') as f:
                        json.dump(groups_dict, f, ensure_ascii=False, indent=4)
                except Exception as e:
                    logger.error(f"Ошибка при получении прав групп: {e}")
            if request.GET.get('update') == '13':
                save_report.delay()
            if request.GET.get('update') == '14':
                vacation_schedule_send.delay()
            if request.GET.get('update') == '15':
                vacation_check.delay()
            if request.GET.get('update') == '16':
                new_export_users_to_csv('users_export.csv')
            if request.GET.get('update') == '17':
                try:
                    year = int(request.GET.get('year'))
                    vacation_schedule.delay(year)
                except Exception as _ex:
                    logger.error(f"Ошибка при получении отпусков {_ex}")
            if request.GET.get('update') == '18':
                update_contract_dates_from_comment()
            if request.GET.get('update') == '19':
                user_id = request.GET.get('user_id')
                vacation_schedule_send.delay(triger=0, user_id=user_id)
            if request.GET.get('update') == '20':
                check_overdraft_tranches_task.delay()
        return super().get(request, *args, **kwargs)


class PortalPropertyTaskRunView(LoginRequiredMixin, View):
    """Представление для безопасного запуска сервисных задач Celery и синхронизаций."""

    def post(self, request, *args, **kwargs):
        """Обрабатывает POST-запрос на запуск задачи.

        Returns:
            JsonResponse: Результат запуска задачи.
        """
        return self._handle_task_run(request)

    def get(self, request, *args, **kwargs):
        """Обрабатывает GET-запрос на запуск задачи.

        Returns:
            JsonResponse: Результат запуска задачи.
        """
        return self._handle_task_run(request)

    def _handle_task_run(self, request):
        """Выполняет запуск указанной задачи на основе параметра update.

        Args:
            request (HttpRequest): Объект HTTP-запроса.

        Returns:
            JsonResponse: Результат запуска с ID задачи Celery или данными синхронного выполнения.
        """
        if not request.user.is_superuser:
            return JsonResponse({"success": False, "error": "Доступ разрешен только суперадминистратору."}, status=403)

        update = str(request.POST.get("update") or request.GET.get("update") or "").strip()
        year_str = request.POST.get("year") or request.GET.get("year")
        try:
            year = int(year_str) if year_str else datetime.datetime.today().year
        except ValueError:
            year = datetime.datetime.today().year

        control_date_str = request.POST.get("control_date") or request.GET.get("control_date")
        user_id = request.POST.get("user_id") or request.GET.get("user_id")

        try:
            if update == "0":
                group_list = list(Groups.objects.filter(name__contains="Общая"))
                job_list = Job.objects.all()
                count = 0
                for item in job_list:
                    for unit in group_list:
                        item.group.add(unit.id)
                        count += 1
                return JsonResponse({
                    "success": True,
                    "is_async": False,
                    "task_name": "Выдача общих прав группам",
                    "status": "SUCCESS",
                    "result": f"Общие права успешно привязаны к {len(job_list)} должностям (привязок: {count})."
                })

            elif update == "1":
                from administration_app.access_service import UserAccessService

                res = UserAccessService.sync_all_users_groups()
                return JsonResponse({
                    "success": True,
                    "is_async": False,
                    "task_name": "Обновление прав пользователей",
                    "status": "SUCCESS",
                    "result": res["message"],
                    "stats": res,
                })

            elif update == "2":
                users_list = DataBaseUser.objects.all().exclude(is_superuser=True)
                user_access = AccessLevel.objects.get(level=3)
                for item in users_list:
                    item.user_access = user_access
                    item.save()
                return JsonResponse({
                    "success": True,
                    "is_async": False,
                    "task_name": "Установка общего уровня доступа",
                    "status": "SUCCESS",
                    "result": f"Уровень доступа (level=3) назначен {users_list.count()} пользователям."
                })

            elif update == "3":
                if control_date_str:
                    current_data = datetime.datetime.strptime(control_date_str, "%Y-%m-%d").date()
                else:
                    current_data = datetime.datetime.today().date()

                rec_obj = ReportCard.objects.filter(Q(report_card_day=current_data) & Q(record_type="1"))
                deleted_count = rec_obj.count()
                rec_obj.delete()

                url = f"http://192.168.10.233:5053/api/time/intervals?startdate={current_data}&enddate={current_data}"
                resp = requests.get(url, auth=("proxmox", "PDO#rLv@Server"), timeout=15)
                resp.raise_for_status()
                dicts = json.loads(resp.text)
                created_count = 0
                for item in dicts.get("data", []):
                    usr = item["FULLNAME"]
                    current_intervals = True if item.get("ISGO") == "0" else False
                    start_time = datetime.datetime.strptime(item["STARTTIME"], "%d.%m.%Y %H:%M:%S").time()
                    if current_intervals:
                        end_time = datetime.datetime.strptime(item["ENDTIME"], "%d.%m.%Y %H:%M:%S").time()
                    else:
                        end_time = datetime.datetime(1, 1, 1, 0, 0).time()
                    rec_no = int(item["rec_no"])
                    search_user = usr.split(" ")
                    if len(search_user) >= 3:
                        try:
                            user_obj = DataBaseUser.objects.get(
                                last_name=search_user[0], first_name=search_user[1], surname=search_user[2]
                            )
                            kwargs_rc = {
                                "report_card_day": current_data,
                                "employee": user_obj,
                                "start_time": start_time,
                                "end_time": end_time,
                                "record_type": "1",
                                "current_intervals": current_intervals,
                            }
                            ReportCard.objects.update_or_create(
                                report_card_day=current_data, employee=user_obj, rec_no=rec_no, defaults=kwargs_rc
                            )
                            created_count += 1
                        except Exception as ex:
                            logger.error(f"{usr} не найден в БД: {ex}")
                return JsonResponse({
                    "success": True,
                    "is_async": False,
                    "task_name": f"Синхронизация TimeControl ({current_data})",
                    "status": "SUCCESS",
                    "result": f"Синхронизация завершена. Удалено старых записей: {deleted_count}, создано/обновлено: {created_count}."
                })

            elif update == "4":
                task = send_email_notification.delay()
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": "Обновление паролей и рассылка email",
                })

            elif update == "5":
                task = get_sick_leave.delay(year, 1)
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": f"Синхронизация больничных листов ({year} год)",
                })

            elif update == "6":
                task = birthday_telegram.delay()
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": "Поздравления с днем рождения (Telegram)",
                })

            elif update == "7":
                task = get_sick_leave.delay(year, 2)
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": f"Синхронизация медосмотров ({year} год)",
                })

            elif update == "8":
                task = get_sick_leave.delay(year, 3)
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": f"Синхронизация отгулов ({year} год)",
                })

            elif update == "9":
                qs = Contract.objects.all()
                fixed_count = 0
                for item in qs:
                    try:
                        if item.parent_category and item.pk == item.parent_category.pk:
                            item.parent_category = None
                            item.save()
                            fixed_count += 1
                    except AttributeError:
                        pass
                return JsonResponse({
                    "success": True,
                    "is_async": False,
                    "task_name": "Проверка иерархии договоров",
                    "status": "SUCCESS",
                    "result": f"Проверка завершена. Исправлено зацикленных родительских категорий: {fixed_count}."
                })

            elif update == "10":
                task = get_vacation.delay(year)
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": f"Синхронизация данных по отпускам ({year} год)",
                })

            elif update == "11":
                task = get_year_report.delay()
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": "Формирование годового отчета",
                })

            elif update == "12":
                groups = Groups.objects.all()
                groups_dict = dict()
                for item in groups:
                    jobs = Job.objects.filter(group=item)
                    users_list = []
                    for unit in jobs:
                        users_list += [
                            user.title for user in
                            DataBaseUser.objects.filter(user_work_profile__job=unit).exclude(is_active=False, is_ppa=True)
                        ]
                    groups_dict[item.name] = users_list
                with open("groups.json", "w", encoding="utf-8") as f:
                    json.dump(groups_dict, f, ensure_ascii=False, indent=4)
                return JsonResponse({
                    "success": True,
                    "is_async": False,
                    "task_name": "Экспорт прав групп доступа в JSON",
                    "status": "SUCCESS",
                    "result": f"Группы и пользователи ({len(groups_dict)} групп) успешно экспортированы в groups.json."
                })

            elif update == "13":
                task = save_report.delay()
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": "Выгрузка модели табеля в файл",
                })

            elif update == "14":
                task = vacation_schedule_send.delay()
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": "Рассылка графика отпусков сотрудникам",
                })

            elif update == "15":
                task = vacation_check.delay()
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": "Заполнение и проверка графика отпусков",
                })

            elif update == "16":
                new_export_users_to_csv("users_export.csv")
                return JsonResponse({
                    "success": True,
                    "is_async": False,
                    "task_name": "Экспорт пользователей для Kerio Connect",
                    "status": "SUCCESS",
                    "result": "Файл users_export.csv успешно сформирован."
                })

            elif update == "17":
                task = vacation_schedule.delay(year)
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": f"Перенос графика отпусков в табель ({year} год)",
                })

            elif update == "18":
                update_contract_dates_from_comment()
                return JsonResponse({
                    "success": True,
                    "is_async": False,
                    "task_name": "Проверка дат документов договоров",
                    "status": "SUCCESS",
                    "result": "Даты договоров из комментариев успешно обновлены."
                })

            elif update == "19":
                task = vacation_schedule_send.delay(triger=0, user_id=user_id)
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": f"Рассылка графика отпусков для пользователя ID={user_id}",
                })

            elif update == "20":
                task = check_overdraft_tranches_task.delay()
                return JsonResponse({
                    "success": True,
                    "is_async": True,
                    "task_id": task.id,
                    "task_name": "Проверка и рассылка уведомлений по траншам",
                })

            else:
                return JsonResponse({"success": False, "error": f"Неизвестный параметр действия update={update}"}, status=400)

        except Exception as e:
            logger.exception(f"Ошибка выполнения сервисного действия update={update}: {e}")
            return JsonResponse({"success": False, "error": str(e)}, status=500)


class PortalPropertyTaskStatusView(LoginRequiredMixin, View):
    """Представление для получения текущего статуса выполнения задачи Celery в реальном времени."""

    def get(self, request, task_id, *args, **kwargs):
        """Возвращает JSON с текущим состоянием задачи Celery.

        Args:
            request (HttpRequest): Объект HTTP-запроса.
            task_id (str): Идентификатор задачи Celery (UUID).

        Returns:
            JsonResponse: Состояние (PENDING/STARTED/PROGRESS/SUCCESS/FAILURE), результат или ошибка.
        """
        if not request.user.is_superuser:
            return JsonResponse({"success": False, "error": "Доступ разрешен только суперадминистратору."}, status=403)

        res = AsyncResult(task_id)
        state = res.status
        is_ready = res.ready()

        result_data = None
        error_msg = None
        traceback_str = None
        progress_data = None

        if state == "SUCCESS":
            result_val = res.result
            if isinstance(result_val, (dict, list, str, int, float, bool)):
                result_data = result_val
            else:
                result_data = str(result_val) if result_val is not None else "Успешно"
        elif state == "FAILURE":
            error_msg = str(res.result) if res.result else "Произошла ошибка при выполнении задачи."
            traceback_str = str(res.traceback) if res.traceback else ""
        elif state == "PROGRESS":
            if isinstance(res.info, dict):
                progress_data = res.info

        return JsonResponse({
            "task_id": task_id,
            "state": state,
            "ready": is_ready,
            "successful": res.successful() if is_ready else False,
            "failed": res.failed() if is_ready else False,
            "result": result_data,
            "error": error_msg,
            "traceback": traceback_str,
            "progress": progress_data,
        })


@login_required
def system_monitor(request):
    """Страница комплексного мониторинга параметров сервера и интеллектуальной диагностики.

    Отображает аппаратные метрики в реальном времени, график сетевого трафика,
    топ ресурсоемких процессов и блок рекомендаций администратору.

    Args:
        request: Объект входящего HTTP-запроса.

    Returns:
        HttpResponse: Отрендеренная страница мониторинга.

    Raises:
        PermissionDenied: Если у пользователя нет статуса персонала или суперпользователя.
    """
    if not (request.user.is_staff or request.user.is_superuser):
        raise PermissionDenied("Доступ к мониторингу параметров сервера разрешен только администраторам.")

    initial_data = get_system_monitor_payload()
    client_ip = get_client_ip(request)
    context = {
        "title": "Мониторинг параметров сервера",
        "initial_data": initial_data,
        "initial_data_json": json.dumps(initial_data),
        "client_ip": client_ip,
    }
    return render(request, "administration_app/system_monitor.html", context)


@login_required
def system_monitor_data_api(request):
    """REST API эндпоинт для получения текущих метрик и рекомендаций сервера (AJAX fallback).

    Args:
        request: Объект входящего HTTP-запроса.

    Returns:
        JsonResponse: Телеметрические показатели и рекомендации в формате JSON.
    """
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({"error": "Доступ запрещен"}, status=403)

    payload = get_system_monitor_payload()
    return JsonResponse(payload)


@login_required
@require_POST
def system_monitor_unban_ip_api(request):
    """API эндпоинт для оперативной разблокировки IP-адреса администратором из интерфейса.

    Снимает блокировку в Django Cache и выполняет команду unbanip в Fail2ban (если служба активна).
    Доступ разрешен только персоналу и суперпользователям.

    Args:
        request: Объект входящего HTTP-запроса (HttpRequest, POST).

    Returns:
        JsonResponse: Результат выполнения операции и обновленный срез параметров безопасности.
    """
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({"success": False, "error": "Доступ запрещен."}, status=403)

    try:
        data = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        data = request.POST

    ip = data.get("ip", "").strip()
    if not ip:
        return JsonResponse({"success": False, "error": "Не указан IP-адрес для разблокировки."}, status=400)

    admin_name = request.user.get_full_name() or request.user.username
    success, msg = unban_ip_address(ip, admin_name)
    sec_stats = get_security_monitor_data()

    return JsonResponse({
        "success": success,
        "message": msg,
        "security_stats": sec_stats,
    })


def check_my_ip(request):
    """Диагностический просмотр входящего IP-адреса и сетевых HTTP-заголовков проксирования.

    Позволяет администратору или пользователю в реальном времени проверить
    корректность передачи реального IP-адреса клиента через цепочку сетевых шлюзов
    (Kerio Control -> NGINX Proxy Manager -> WebServer Nginx -> Gunicorn -> Django).

    Args:
        request (HttpRequest): Входящий HTTP-запрос.

    Returns:
        HttpResponse: HTML-страница диагностики либо JsonResponse (если format=json).
    """
    client_ip = get_client_ip(request)
    device_info = get_device_info(request)
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR', '')
    x_real_ip = request.META.get('HTTP_X_REAL_IP', '')
    remote_addr = request.META.get('REMOTE_ADDR', '')
    user_agent = request.META.get('HTTP_USER_AGENT', '')

    is_public = False
    is_kerio_snat = (client_ip == '192.168.10.7')
    try:
        ip_obj = ipaddress.ip_address(client_ip)
        is_public = not (ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_reserved or ip_obj.is_link_local)
    except ValueError:
        pass

    if request.GET.get('format') == 'json' or request.headers.get('accept') == 'application/json':
        return JsonResponse({
            'client_ip': client_ip,
            'is_public': is_public,
            'is_kerio_snat': is_kerio_snat,
            'device_type': device_info['device_type'],
            'device_category': device_info['device_category'],
            'os_name': device_info['os_name'],
            'browser_name': device_info['browser_name'],
            'x_forwarded_for': x_forwarded_for,
            'x_real_ip': x_real_ip,
            'remote_addr': remote_addr,
        })

    context = {
        'title': 'Диагностика IP-адреса и устройства',
        'client_ip': client_ip,
        'is_public': is_public,
        'is_kerio_snat': is_kerio_snat,
        'device_info': device_info,
        'x_forwarded_for': x_forwarded_for,
        'x_real_ip': x_real_ip,
        'remote_addr': remote_addr,
        'user_agent': user_agent,
    }
    return render(request, 'administration_app/check_my_ip.html', context)


ODATA_1C_ALLOWED_OBJECT_TYPES = {
    "Catalog",
    "Document",
    "DocumentJournal",
    "Constant",
    "ExchangePlan",
    "ChartOfAccounts",
    "ChartOfCalculationTypes",
    "ChartOfCharacteristicTypes",
    "InformationRegister",
    "AccumulationRegister",
    "CalculationRegister",
    "AccountingRegister",
    "BusinessProcess",
    "Task",
}

ODATA_1C_FORMAT_MAP = {
    "json": "json",
    "json_minimal": "application/json;odata=minimalmetadata",
    "json_nometadata": "application/json;odata=nometadata",
    "json_fullmetadata": "application/json;odata=fullmetadata",
    "atom": "atom",
}


def _check_odata_access(request: HttpRequest) -> bool:
    """Проверяет права доступа пользователя к разделу конструктора OData 1С."""
    return bool(request.user and request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser))


def _get_1c_odata_host() -> str:
    """Возвращает хост сервера 1С для OData-запросов."""
    return config("ODATA_1C_HOST", default="192.168.10.11").strip()


def _get_1c_odata_credentials(base_id: str) -> tuple[str, str]:
    """Возвращает логин и пароль для указанной информационной базы 1С."""
    if base_id == "72095052-970f-11e3-84fb-00e05301b4e4":
        return config("HRM_LOGIN"), config("HRM_PASS")
    return config("ACC_LOGIN"), config("ACC_PASS")


def _format_odata_filter_value(value: str, value_type: str) -> str:
    """Форматирует значение для выражения $filter согласно протоколу OData v3 в 1С."""
    raw = str(value).strip()
    if value_type == "boolean":
        lowered = raw.lower()
        if lowered not in ("true", "false"):
            raise ValueError(f"Булево значение должно быть true или false, получено: {raw}")
        return lowered
    if value_type == "number":
        try:
            float(raw.replace(",", "."))
        except ValueError:
            raise ValueError(f"Значение '{raw}' не является числом")
        return raw.replace(",", ".")
    if value_type == "guid":
        inner = raw
        if inner.lower().startswith("guid'") and inner.endswith("'"):
            inner = inner[5:-1]
        inner = inner.strip("'\"")
        return f"guid'{inner}'"
    if value_type == "datetime":
        inner = raw
        if inner.lower().startswith("datetime'") and inner.endswith("'"):
            inner = inner[9:-1]
        inner = inner.strip("'\"")
        if len(inner) == 10 and inner[4] == "-" and inner[7] == "-":
            inner = f"{inner}T00:00:00"
        return f"datetime'{inner}'"
    if value_type == "raw":
        return raw
    escaped = raw.replace("'", "''")
    return f"'{escaped}'"


def _build_odata_filter_clause(field: str, operator: str, value: str, value_type: str = "string") -> str:
    """Строит одно условие фильтра $filter по правилам 1С OData v3."""
    field = field.strip()
    if not field:
        raise ValueError("Имя поля фильтра не может быть пустым")

    if operator in ("eq", "ne", "gt", "ge", "lt", "le"):
        formatted = _format_odata_filter_value(value, value_type)
        return f"{field} {operator} {formatted}"
    if operator == "not_eq":
        formatted = _format_odata_filter_value(value, value_type)
        return f"not ({field} eq {formatted})"
    if operator in ("substringof", "contains"):
        formatted = _format_odata_filter_value(value, "string")
        return f"substringof({formatted}, {field}) eq true"
    if operator == "startswith":
        formatted = _format_odata_filter_value(value, "string")
        return f"startswith({field}, {formatted}) eq true"
    if operator == "endswith":
        formatted = _format_odata_filter_value(value, "string")
        return f"endswith({field}, {formatted}) eq true"
    if operator == "like":
        formatted = _format_odata_filter_value(value, "string")
        return f"like({field}, {formatted})"

    raise ValueError(f"Неизвестный оператор фильтра: {operator}")


def _extract_1c_odata_error(xml_text: str) -> dict | None:
    """Извлекает внутренний код и сообщение ошибки 1С OData из XML-ответа (раздел 17.4.10)."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None

    code_el = root.find(".//{http://schemas.microsoft.com/ado/2007/08/dataservices/metadata}code")
    msg_el = root.find(".//{http://schemas.microsoft.com/ado/2007/08/dataservices/metadata}message")
    if code_el is None and msg_el is None:
        return None
    return {
        "code": code_el.text if code_el is not None else None,
        "message": msg_el.text if msg_el is not None else "",
    }


def _parse_csdl_entity_fields(xml_text: str, entity_full_name: str) -> list[dict]:
    """Извлекает список свойств и навигационных ссылок сущности из $metadata (CSDL XML)."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml_text)
    edm_ns = "{http://schemas.microsoft.com/ado/2009/11/edm}"
    # В 1С CSDL используется либо 2009/11/edm, либо 2008/09/edm
    entity_types = root.findall(f".//{edm_ns}EntityType")
    if not entity_types:
        edm_ns = "{http://schemas.microsoft.com/ado/2008/09/edm}"
        entity_types = root.findall(f".//{edm_ns}EntityType")
    if not entity_types:
        edm_ns = "{http://schemas.microsoft.com/ado/2006/04/edm}"
        entity_types = root.findall(f".//{edm_ns}EntityType")

    target_el = None
    for et in entity_types:
        if et.attrib.get("Name") == entity_full_name:
            target_el = et
            break

    if target_el is None:
        return []

    fields: list[dict] = []
    for prop in target_el.findall(f"{edm_ns}Property"):
        fields.append({
            "name": prop.attrib.get("Name", ""),
            "type": prop.attrib.get("Type", "Edm.String"),
            "nullable": prop.attrib.get("Nullable", "true") == "true",
            "is_navigation": False,
        })
    for nav in target_el.findall(f"{edm_ns}NavigationProperty"):
        fields.append({
            "name": nav.attrib.get("Name", ""),
            "type": "Navigation",
            "nullable": True,
            "is_navigation": True,
        })
    return fields


@login_required
def odata_request(request: HttpRequest) -> HttpResponse:
    """Отображает веб-конструктор и тестер OData-запросов к 1С."""
    if not _check_odata_access(request):
        raise PermissionDenied("Доступ к разделу конструктора OData 1С разрешен только администраторам.")
    return render(
        request,
        "administration_app/odata.html",
        {
            "title": "Генератор OData-запросов к 1С",
            "default_host": _get_1c_odata_host(),
        },
    )


@login_required
def generate_1c_odata_request(request: HttpRequest) -> JsonResponse:
    """Генерирует URL OData-запроса к 1С согласно стандарту OData v3 (1С:Предприятие)."""
    if not _check_odata_access(request):
        return JsonResponse({"error": "Доступ запрещен"}, status=403)

    host = (request.GET.get("host") or _get_1c_odata_host()).strip()
    base = (request.GET.get("base") or "").strip()
    object_type = (request.GET.get("object_type") or "").strip()
    object_name = (request.GET.get("object_name") or "").strip()
    output_format = (request.GET.get("format") or "json").strip().lower()
    resource_mode = (request.GET.get("resource_mode") or "list").strip()
    entity_key = (request.GET.get("entity_key") or "").strip()
    tabular_name = (request.GET.get("tabular_name") or "").strip()
    virtual_func = (request.GET.get("virtual_func") or "").strip()
    property_path = (request.GET.get("property_path") or "").strip().lstrip("/")

    if not all([host, base, object_type, object_name]):
        return JsonResponse({"error": "Не заполнены обязательные параметры (база, тип и имя объекта)"}, status=400)

    if object_type not in ODATA_1C_ALLOWED_OBJECT_TYPES:
        return JsonResponse({"error": f"Недопустимый тип объекта: {object_type}"}, status=400)

    if output_format not in ODATA_1C_FORMAT_MAP:
        return JsonResponse({"error": "Неверный формат вывода. Используйте json или atom"}, status=400)

    # Формирование пути ресурса согласно 17.4.4, 17.4.8, 17.4.9
    resource_name = f"{object_type}_{object_name}"
    if resource_mode == "record_type":
        if not resource_name.endswith("_RecordType"):
            resource_name = f"{resource_name}_RecordType"
    elif resource_mode == "tabular":
        if not tabular_name:
            return JsonResponse({"error": "Укажите имя табличной части"}, status=400)
        resource_name = f"{resource_name}_{tabular_name}"
    elif resource_mode == "key":
        if not entity_key:
            return JsonResponse({"error": "Укажите GUID или составной ключ сущности"}, status=400)
        if "=" in entity_key or entity_key.lower().startswith("guid'"):
            key_expr = entity_key
        else:
            key_expr = f"guid'{entity_key.strip(chr(39) + chr(34))}'"
        resource_name = f"{resource_name}({key_expr})"
        if property_path:
            resource_name = f"{resource_name}/{property_path}"
    elif resource_mode == "virtual":
        func_expr = virtual_func or "SliceLast()"
        if "(" not in func_expr:
            func_expr = f"{func_expr}()"
        resource_name = f"{resource_name}/{func_expr}"
    elif resource_mode == "count":
        resource_name = f"{resource_name}/$count"

    base_url = f"http://{host}/{base}/odata/standard.odata/{resource_name}"
    params: list[str] = []

    # Формирование $filter
    filter_mode = (request.GET.get("filter_mode") or "builder").strip()
    filters_json = request.GET.get("filters_json")
    raw_filter = (request.GET.get("raw_filter") or "").strip()
    legacy_filter = request.GET.get("$filter")

    final_filter = ""
    try:
        if filter_mode == "raw" and raw_filter:
            final_filter = raw_filter
        elif filters_json:
            items = json.loads(filters_json)
            if not isinstance(items, list):
                raise ValueError("filters_json должен быть массивом")
            expr_parts: list[str] = []
            for idx, item in enumerate(items):
                field = (item.get("field") or "").strip()
                operator = (item.get("operator") or "eq").strip()
                value = str(item.get("value") or "").strip()
                value_type = (item.get("value_type") or "string").strip()
                logic = (item.get("logic") or "and").strip().lower()
                if logic not in ("and", "or"):
                    logic = "and"
                if not field or value == "":
                    continue
                clause = _build_odata_filter_clause(field, operator, value, value_type)
                if expr_parts:
                    expr_parts.append(f" {logic} {clause}")
                else:
                    expr_parts.append(clause)
            final_filter = "".join(expr_parts)
        elif legacy_filter:
            # Обратная совместимость со старым строковым форматом $filter
            legacy_parts = []
            for part in legacy_filter.split(" and "):
                tokens = part.strip().split(" ")
                if len(tokens) < 3:
                    raise ValueError("Неверный формат фильтра")
                field, op = tokens[0], tokens[1]
                val = " ".join(tokens[2:]).strip("'")
                if val.lower() in ("true", "false"):
                    vtype = "boolean"
                elif val.lower().startswith("guid'") or val.lower().startswith("guid"):
                    vtype = "guid"
                elif val.lower().startswith("datetime'"):
                    vtype = "datetime"
                else:
                    try:
                        float(val)
                        vtype = "number"
                    except ValueError:
                        vtype = "string"
                legacy_parts.append(_build_odata_filter_clause(field, op, val, vtype))
            final_filter = " and ".join(legacy_parts)
    except Exception as exc:
        return JsonResponse({"error": f"Ошибка в параметре $filter: {exc}"}, status=400)

    if final_filter:
        params.append(f"$filter={final_filter}")

    # $select и $expand (17.4.6.4, 17.4.8)
    expand_fields = (request.GET.get("$expand") or "").strip()
    if expand_fields and expand_fields != "undefined":
        params.append(f"$expand={expand_fields}")

    select_fields = (request.GET.get("$select") or "").strip()
    if select_fields and select_fields != "undefined":
        params.append(f"$select={select_fields}")

    # Пагинация и счётчики (17.4.5.3, 17.4.5.5, 17.4.6.2)
    top = (request.GET.get("$top") or "").strip()
    if top and top != "undefined" and resource_mode != "count":
        if not top.isdigit():
            return JsonResponse({"error": "Параметр $top должен быть целым числом"}, status=400)
        params.append(f"$top={top}")

    skip = (request.GET.get("$skip") or "").strip()
    if skip and skip != "undefined" and resource_mode != "count":
        if not skip.isdigit():
            return JsonResponse({"error": "Параметр $skip должен быть целым числом"}, status=400)
        params.append(f"$skip={skip}")

    inlinecount = (request.GET.get("$inlinecount") or "").strip().lower()
    if inlinecount == "allpages" and resource_mode not in ("key", "count"):
        params.append("$inlinecount=allpages")

    allowed_only = (request.GET.get("$allowedOnly") or "").strip().lower()
    if allowed_only == "true" and resource_mode not in ("key", "count"):
        params.append("$allowedOnly=true")

    # $orderby (17.4.6.3 — без дублирования направления)
    orderby = (request.GET.get("$orderby") or "").strip()
    if orderby and orderby != "undefined" and resource_mode != "count":
        direction = (request.GET.get("direction") or "").strip().lower()
        has_dir = any(orderby.lower().endswith(suffix) for suffix in (" asc", " desc"))
        if "," not in orderby and not has_dir and direction in ("asc", "desc"):
            params.append(f"$orderby={orderby} {direction}")
        else:
            params.append(f"$orderby={orderby}")

    # $format (для /$count формат не добавляется — возвращается число)
    if resource_mode != "count":
        params.append(f"$format={ODATA_1C_FORMAT_MAP[output_format]}")

    query_string = "&".join(params)
    full_url = f"{base_url}?{query_string}" if params else base_url

    return JsonResponse({
        "request_url": full_url,
        "parameters": {
            "host": host,
            "base": base,
            "object_type": object_type,
            "object_name": object_name,
            "resource_mode": resource_mode,
            "format": output_format,
            "filter": final_filter or None,
            "select": select_fields or None,
            "expand": expand_fields or None,
            "top": top or None,
            "skip": skip or None,
            "orderby": orderby or None,
            "inlinecount": inlinecount or None,
            "allowed_only": allowed_only == "true",
        },
    })


@login_required
def test_1c_odata_request(request: HttpRequest) -> JsonResponse:
    """Выполняет тестовый GET-запрос к OData 1С и возвращает структурированный результат."""
    import time
    from urllib.parse import urlparse
    import xml.dom.minidom

    if not _check_odata_access(request):
        return JsonResponse({"error": "Доступ запрещен"}, status=403)

    url = (request.GET.get("url") or "").strip()
    if not url:
        return JsonResponse({"error": "URL не указан"}, status=400)

    parsed = urlparse(url)
    allowed_host = _get_1c_odata_host()
    if parsed.scheme not in ("http", "https") or parsed.hostname != allowed_host or "/odata/standard.odata" not in parsed.path:
        return JsonResponse({"error": f"Разрешены только OData-запросы к серверу {allowed_host}"}, status=400)

    base_id = "72095052-970f-11e3-84fb-00e05301b4e4" if "72095052-970f-11e3-84fb-00e05301b4e4" in url else ""
    username, password = _get_1c_odata_credentials(base_id)

    headers = {}
    if "$format=atom" not in url.lower() and "/$metadata" not in url.lower() and "/$count" not in url.lower():
        headers["Accept"] = "application/json"

    started = time.monotonic()
    try:
        response = requests.get(
            url,
            auth=(username, password),
            timeout=20,
            headers=headers,
        )
        elapsed_ms = int((time.monotonic() - started) * 1000)
        content_type = response.headers.get("Content-Type", "")
        raw_text = response.text or ""

        if "json" in content_type.lower() or raw_text.lstrip().startswith(("{", "[")):
            try:
                parsed_json = response.json()
                return JsonResponse({
                    "status_code": response.status_code,
                    "elapsed_ms": elapsed_ms,
                    "content_type": content_type,
                    "format": "json",
                    "data": parsed_json,
                })
            except ValueError:
                pass

        if "xml" in content_type.lower() or raw_text.lstrip().startswith("<"):
            odata_error = _extract_1c_odata_error(raw_text) if response.status_code >= 400 else None
            pretty_xml = raw_text
            try:
                dom = xml.dom.minidom.parseString(raw_text.encode("utf-8"))
                pretty_xml = dom.toprettyxml(indent="  ")
            except Exception:
                pass
            return JsonResponse({
                "status_code": response.status_code,
                "elapsed_ms": elapsed_ms,
                "content_type": content_type,
                "format": "xml",
                "raw_text": pretty_xml,
                "odata_error": odata_error,
            })

        return JsonResponse({
            "status_code": response.status_code,
            "elapsed_ms": elapsed_ms,
            "content_type": content_type,
            "format": "text",
            "raw_text": raw_text,
        })
    except requests.exceptions.ConnectionError:
        return JsonResponse({"error": "Не удалось подключиться к 1С. Проверьте адрес и состояние сервера."}, status=503)
    except requests.exceptions.Timeout:
        return JsonResponse({"error": "Таймаут подключения к 1С (превышено 20 сек)."}, status=504)
    except Exception as exc:
        return JsonResponse({"error": f"Ошибка выполнения запроса: {exc}"}, status=500)


@login_required
def get_1c_metadata(request: HttpRequest) -> JsonResponse:
    """Возвращает упрощённый список сущностей OData для выбранной базы 1С."""
    if not _check_odata_access(request):
        return JsonResponse({"error": "Доступ запрещен"}, status=403)

    base = (request.GET.get("base") or "").strip()
    if not base:
        return JsonResponse({"error": "Не указана информационная база"}, status=400)

    host = _get_1c_odata_host()
    username, password = _get_1c_odata_credentials(base)
    url = f"http://{host}/{base}/odata/standard.odata/?$format=json"

    try:
        response = requests.get(url, auth=(username, password), timeout=15)
        if response.status_code != 200:
            return JsonResponse({"error": f"Не удалось получить список объектов (HTTP {response.status_code})"}, status=response.status_code)
        return JsonResponse(response.json())
    except requests.exceptions.Timeout:
        return JsonResponse({"error": "Таймаут при загрузке списка объектов 1С"}, status=504)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)


@login_required
def get_1c_entity_fields(request: HttpRequest) -> JsonResponse:
    """Возвращает список полей и навигационных ссылок объекта 1С из $metadata (с кэшированием)."""
    from django.core.cache import cache

    if not _check_odata_access(request):
        return JsonResponse({"error": "Доступ запрещен"}, status=403)

    base = (request.GET.get("base") or "").strip()
    object_type = (request.GET.get("object_type") or "").strip()
    object_name = (request.GET.get("object_name") or "").strip()
    if not all([base, object_type, object_name]):
        return JsonResponse({"error": "Укажите base, object_type и object_name"}, status=400)

    cache_key = f"odata_1c_metadata_xml_{base}"
    xml_text = cache.get(cache_key)
    if xml_text is None:
        host = _get_1c_odata_host()
        username, password = _get_1c_odata_credentials(base)
        url = f"http://{host}/{base}/odata/standard.odata/$metadata"
        try:
            response = requests.get(url, auth=(username, password), timeout=25)
            if response.status_code != 200:
                return JsonResponse({"error": f"Ошибка загрузки $metadata (HTTP {response.status_code})"}, status=response.status_code)
            xml_text = response.text
            cache.set(cache_key, xml_text, timeout=600)
        except Exception as exc:
            return JsonResponse({"error": f"Ошибка загрузки $metadata: {exc}"}, status=500)

    entity_full_name = f"{object_type}_{object_name}"
    fields = _parse_csdl_entity_fields(xml_text, entity_full_name)
    return JsonResponse({"entity": entity_full_name, "fields": fields})

from django.http import JsonResponse
from administration_app.models import PortalProperty

def get_app_version(request):
    prop = PortalProperty.objects.first()
    version = prop.mobile_app_version if prop else "1.0.0"
    return JsonResponse({"version": version, "download_url": "https://corp.barkol.ru/media/app/android/app-release.apk"})


from django.http import HttpResponse
from django.utils.encoding import escape_uri_path
from administration_app import ssl_services


def check_ssl_converter_perm(user) -> bool:
    """Проверяет права доступа к разделу генерации и конвертации SSL-сертификатов.

    Доступ разрешен:
    1. Суперадминистраторам (is_superuser=True);
    2. Участникам специальной группы «Администраторы почты».

    Args:
        user: Объект аутентифицированного пользователя Django.

    Returns:
        bool: True если доступ разрешен, False в противном случае.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return user.groups.filter(name="Администраторы почты").exists()


@login_required
def ssl_cert_converter_view(request):
    """Техническая страница конвертера SSL-сертификатов для администраторов.

    Позволяет администратору вставить текстовые данные SSL-сертификата, закрытого ключа
    и цепочки сертификатов (CA Bundle), проверить их валидность и скачать готовые файлы
    в различных форматах: PEM (Fullchain, Bundle, Cert, Key), DER, PKCS#7 (P7B),
    PKCS#12 (PFX) или в едином ZIP-пакете.
    Данные обрабатываются исключительно в оперативной памяти и не сохраняются в БД.
    Доступ предоставляется суперадминистраторам и участникам группы «Администраторы почты».

    Args:
        request (HttpRequest): Объект HTTP-запроса пользователя.

    Returns:
        HttpResponse: HTML-страница конвертера (при GET или ошибке) либо сгенерированный
            бинарный/текстовый файл сертификата для скачивания с заголовком Content-Disposition (при POST).

    Raises:
        PermissionDenied: Если у пользователя нет прав доступа.
    """
    if not check_ssl_converter_perm(request.user):
        raise PermissionDenied("Доступ к разделу SSL-конвертера разрешен только суперадминистраторам и участникам группы 'Администраторы почты'.")

    breadcrumbs = [
        {"name": "Вспомогательные сервисы", "url": "#"},
        {"name": "Конвертер SSL-сертификатов", "url": ""},
    ]

    context = {
        "title": "Конвертер SSL-сертификатов",
        "breadcrumbs": breadcrumbs,
        "cert_pem": "",
        "key_pem": "",
        "chain_pem": "",
        "pfx_password": "",
        "filename": "certificate",
        "pem_mode": "fullchain",
        "error": None,
    }

    if request.method == "POST":
        cert_pem = request.POST.get("cert_pem", "").strip()
        key_pem = request.POST.get("key_pem", "").strip()
        chain_pem = request.POST.get("chain_pem", "").strip()
        format_type = request.POST.get("format", "zip").strip().lower()
        pem_mode = request.POST.get("pem_mode", "fullchain").strip().lower()
        pfx_password = request.POST.get("pfx_password", "").strip()
        key_password = request.POST.get("key_password", "").strip() or None
        filename = request.POST.get("filename", "").strip() or "certificate"

        # Сохраняем введенные значения в контексте на случай ошибок
        context.update({
            "cert_pem": cert_pem,
            "key_pem": key_pem,
            "chain_pem": chain_pem,
            "pfx_password": pfx_password,
            "filename": filename,
            "pem_mode": pem_mode,
        })

        if not cert_pem:
            context["error"] = "Необходимо заполнить поле 'SSL-сертификат'."
            return render(request, "administration_app/ssl_cert_converter.html", context)

        try:
            file_bytes, filename_out, content_type = ssl_services.generate_ssl_export(
                format_type=format_type,
                cert_pem=cert_pem,
                key_pem=key_pem,
                chain_pem=chain_pem,
                pfx_password=pfx_password,
                key_password=key_password,
                base_name=filename,
                pem_export_mode=pem_mode,
            )
            response = HttpResponse(file_bytes, content_type=content_type)
            ascii_filename = filename_out.encode("ascii", "replace").decode("ascii").replace("?", "_")
            response["Content-Disposition"] = f'attachment; filename="{ascii_filename}"; filename*=UTF-8\'\'{escape_uri_path(filename_out)}'
            response["Content-Length"] = len(file_bytes)
            return response
        except Exception as exc:
            context["error"] = str(exc)
            return render(request, "administration_app/ssl_cert_converter.html", context)

    return render(request, "administration_app/ssl_cert_converter.html", context)


@login_required
def ssl_cert_inspect_api(request):
    """AJAX API эндпоинт для мгновенного анализа и верификации SSL компонентов.

    Принимает введенные администратором строки PEM-сертификата, закрытого ключа
    и цепочки сертификатов, проводит их криптографический аудит, извлекает CN, SAN,
    даты действия, проверяет совпадение открытого ключа в сертификате и приватном ключе.
    Доступ разрешен только суперадминистратору.

    Args:
        request (HttpRequest): HTTP POST-запрос с параметрами:
            - 'cert_pem' (str): Текст сертификата в формате PEM.
            - 'key_pem' (str, optional): Текст закрытого ключа.
            - 'chain_pem' (str, optional): Текст цепочки промежуточных сертификатов.
            - 'key_password' (str, optional): Пароль расшифровки ключа.

    Returns:
        JsonResponse: Результат аудита в формате:
            - 'success' (bool): True при успешном разборе основного сертификата.
            - 'error' (str, optional): Текст ошибки при сбое.
            - 'cert_info' (dict): Метаданные сертификата (CN, SANs, Issuer, Dates, Key Type).
            - 'key_status' (str): Статус ключа ('match', 'mismatch', 'invalid', 'encrypted', 'empty').
            - 'key_message' (str): Человекочитаемый статус проверки ключа.
            - 'chain_count' (int): Количество сертификатов в цепочке доверия.
            - 'recommended_filename' (str): Рекомендуемое базовое имя для сохранения файлов.
    """
    if not check_ssl_converter_perm(request.user):
        return JsonResponse({"success": False, "error": "Доступ разрешен только суперадминистраторам и участникам группы 'Администраторы почты'."}, status=403)

    if request.method != "POST":
        return JsonResponse({"success": False, "error": "Метод не поддерживается. Ожидается POST."}, status=405)

    if request.content_type == "application/json":
        try:
            body = json.loads(request.body)
        except Exception:
            body = {}
        cert_pem = body.get("cert_pem", "")
        key_pem = body.get("key_pem", "")
        chain_pem = body.get("chain_pem", "")
        key_password = body.get("key_password") or None
    else:
        cert_pem = request.POST.get("cert_pem", "")
        key_pem = request.POST.get("key_pem", "")
        chain_pem = request.POST.get("chain_pem", "")
        key_password = request.POST.get("key_password") or None

    result = ssl_services.inspect_ssl_bundle(
        cert_pem=cert_pem,
        key_pem=key_pem,
        chain_pem=chain_pem,
        key_password=key_password,
    )
    return JsonResponse(result)


@login_required
def ssl_cert_demo_api(request):
    """AJAX API эндпоинт для генерации тестовой связки SSL сертификатов.

    Генерирует демонстрационную трехуровневую иерархию X.509:
    Barkol Root CA -> Barkol Intermediate CA -> portal.barkol.ru (с ключом RSA 2048 бит).
    Позволяет администраторам быстро протестировать форму и возможности экспорта в 1 клик.

    Args:
        request (HttpRequest): HTTP-запрос от администратора.

    Returns:
        JsonResponse: Словарь с тестовыми данными ('cert_pem', 'key_pem', 'chain_pem', 'filename').
    """
    if not check_ssl_converter_perm(request.user):
        return JsonResponse({"success": False, "error": "Доступ разрешен только суперадминистраторам и участникам группы 'Администраторы почты'."}, status=403)

    demo_data = ssl_services.generate_demo_ssl_bundle()
    return JsonResponse({"success": True, "data": demo_data})


@login_required
def web_terminal_view(request: HttpRequest) -> HttpResponse:
    """Отображает интерактивный веб-терминал для прямого управления сервером.

    Предоставляет авторизованному суперадминистратору полноэкранную консоль bash / tmux
    на базе xterm.js с двунаправленной передачей команд через WebSocket (PTY),
    поддержкой вкладок, устойчивых сессий tmux, монитором сетевой задержки,
    безопасным режимом подтверждения опасных команд и историей сессий.
    Доступ строго ограничен пользователями с флагом is_superuser=True.

    Args:
        request (HttpRequest): HTTP-запрос от пользователя.

    Returns:
        HttpResponse: Срендеренная страница administration_app/web_terminal.html с контекстом.

    Raises:
        PermissionDenied: Если у пользователя отсутствует флаг суперпользователя.
    """
    if not request.user.is_superuser:
        logger.warning(
            f"[WebTerminal] Попытка несанкционированного доступа к веб-терминалу: "
            f"user={request.user.username} (ID: {request.user.pk})"
        )
        raise PermissionDenied("Доступ к веб-терминалу управления сервером разрешен исключительно суперпользователям.")

    import socket
    import platform
    import shutil
    from django.conf import settings
    from administration_app.models import WebTerminalSession

    server_info = {
        'hostname': socket.gethostname(),
        'os': platform.system(),
        'release': platform.release(),
        'machine': platform.machine(),
        'python_version': platform.python_version(),
    }

    recent_sessions = list(
        WebTerminalSession.objects.select_related('user')
        .order_by('-started_at')[:10]
    )

    return render(request, 'administration_app/web_terminal.html', {
        'title': 'Веб-терминал управления сервером',
        'server_info': server_info,
        'production_dir': '/home/proxmox/djangoProject',
        'base_dir': str(settings.BASE_DIR),
        'tmux_available': bool(shutil.which('tmux')),
        'recent_sessions': recent_sessions,
    })


# ==============================================================================
# МОНИТОРИНГ И ИНТЕРАКТИВНОЕ УПРАВЛЕНИЕ ЗАДАЧАМИ CELERY
# ==============================================================================

@login_required
def celery_monitor_view(request):
    """Главная страница центра мониторинга и управления фоновыми задачами Celery.

    Отображает интерактивный дашборд с активными задачами, воркерами,
    расписанием Celery Beat, очередями Redis и журналом ошибок.

    Args:
        request: Объект входящего HTTP-запроса (HttpRequest).

    Returns:
        HttpResponse: Отрендеренная страница дашборда administration_app/celery_monitor.html.

    Raises:
        PermissionDenied: Если пользователь не является персоналом или суперпользователем.
    """
    if not (request.user.is_staff or request.user.is_superuser):
        raise PermissionDenied("Доступ к мониторингу задач Celery разрешен только администраторам.")

    initial_payload = CeleryMonitorService.get_comprehensive_payload()
    client_ip = get_client_ip(request)

    context = {
        "title": "Управление и мониторинг задач Celery",
        "initial_data": initial_payload,
        "initial_data_json": json.dumps(initial_payload, ensure_ascii=False),
        "client_ip": client_ip,
    }
    return render(request, "administration_app/celery_monitor.html", context)


@login_required
def celery_monitor_data_api(request):
    """REST API эндпоинт для получения актуального среза телеметрии Celery (AJAX fallback).

    Args:
        request: Объект входящего HTTP-запроса.

    Returns:
        JsonResponse: Срез данных в формате JSON.
    """
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({"error": "Доступ запрещен"}, status=403)

    payload = CeleryMonitorService.get_comprehensive_payload()
    return JsonResponse(payload)


@login_required
@require_POST
def celery_task_run_api(request):
    """REST API эндпоинт для принудительного запуска задачи с заданными параметрами.

    Поддерживает передачу позиционных (args) и именованных (kwargs) аргументов в формате JSON.

    Args:
        request: Входящий HTTP-запрос (HttpRequest, POST).

    Returns:
        JsonResponse: Статус запуска и идентификатор созданной задачи (task_id).
    """
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({"success": False, "error": "Доступ запрещен"}, status=403)

    try:
        data = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        data = request.POST

    task_name = data.get("task_name", "").strip()
    if not task_name:
        return JsonResponse({"success": False, "error": "Не указано наименование задачи."}, status=400)

    raw_args = data.get("args", [])
    raw_kwargs = data.get("kwargs", {})

    # Валидация типов параметров
    if isinstance(raw_args, str):
        try:
            raw_args = json.loads(raw_args) if raw_args.strip() else []
        except Exception:
            return JsonResponse({"success": False, "error": "Некорректный JSON в позиционных аргументах (args)."}, status=400)

    if isinstance(raw_kwargs, str):
        try:
            raw_kwargs = json.loads(raw_kwargs) if raw_kwargs.strip() else {}
        except Exception:
            return JsonResponse({"success": False, "error": "Некорректный JSON в именованных аргументах (kwargs)."}, status=400)

    if not isinstance(raw_args, list):
        raw_args = [raw_args]
    if not isinstance(raw_kwargs, dict):
        raw_kwargs = {}

    admin_username = request.user.username
    client_ip = get_client_ip(request)

    success, message, task_id = CeleryMonitorService.run_task_manually(
        task_name=task_name,
        args=raw_args,
        kwargs=raw_kwargs,
        admin_username=admin_username,
        ip_address=client_ip,
    )

    return JsonResponse({
        "success": success,
        "message": message,
        "task_id": task_id,
        "task_name": task_name,
    })


@login_required
@require_POST
def celery_task_revoke_api(request):
    """REST API эндпоинт для отзыва или экстренного прерывания выполнения активной задачи.

    Args:
        request: Входящий HTTP-запрос (HttpRequest, POST).

    Returns:
        JsonResponse: Результат отзыва задачи.
    """
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({"success": False, "error": "Доступ запрещен"}, status=403)

    try:
        data = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        data = request.POST

    task_id = data.get("task_id", "").strip()
    terminate = bool(data.get("terminate", True))
    signal = data.get("signal", "SIGTERM")

    admin_username = request.user.username
    client_ip = get_client_ip(request)

    success, message = CeleryMonitorService.revoke_task(
        task_id=task_id,
        terminate=terminate,
        signal=signal,
        admin_username=admin_username,
        ip_address=client_ip,
    )

    return JsonResponse({
        "success": success,
        "message": message,
        "task_id": task_id,
    })


@login_required
def celery_task_detail_api(request, task_id):
    """REST API эндпоинт для получения расширенных деталей задачи и стека ошибки (Traceback).

    Args:
        request: Объект входящего HTTP-запроса.
        task_id (str): UUID задачи Celery.

    Returns:
        JsonResponse: Детальные данные задачи.
    """
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({"error": "Доступ запрещен"}, status=403)

    details = CeleryMonitorService.get_task_details(task_id)
    return JsonResponse({"success": True, "details": details})


@login_required
@require_POST
def celery_queue_purge_api(request):
    """REST API эндпоинт для очистки необработанных задач из очереди брокера.

    Args:
        request: Входящий HTTP-запрос (HttpRequest, POST).

    Returns:
        JsonResponse: Количество сброшенных задач и статус выполнения.
    """
    if not request.user.is_superuser:
        return JsonResponse({"success": False, "error": "Очистка очереди брокера разрешена только суперпользователям."}, status=403)

    try:
        data = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        data = request.POST

    queue_name = data.get("queue_name", "celery")
    admin_username = request.user.username
    client_ip = get_client_ip(request)

    success, message, purged_count = CeleryMonitorService.purge_queue(
        queue_name=queue_name,
        admin_username=admin_username,
        ip_address=client_ip,
    )

    return JsonResponse({
        "success": success,
        "message": message,
        "purged_count": purged_count,
    })


@login_required
@require_POST
def celery_workers_ping_api(request):
    """REST API эндпоинт для проверки времени отклика (RTT) воркеров Celery.

    Args:
        request: Входящий HTTP-запрос (HttpRequest, POST).

    Returns:
        JsonResponse: Результаты пинга воркеров с latency в миллисекундах.
    """
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({"error": "Доступ запрещен"}, status=403)

    results = CeleryMonitorService.ping_workers()
    return JsonResponse({"success": True, "data": results})


@login_required
@require_http_methods(["GET"])
def portal_permissions_audit_api(request: HttpRequest) -> JsonResponse:
    """Возвращает отчет аудита прав для ревизии нестандартных доступов сотрудников.

    Показывает сотрудников, у которых есть группы, не входящие в должность,
    не являющиеся доменными ролями ЛПК и еще не оформленные как персональные.

    Args:
        request (HttpRequest): Входящий HTTP GET запрос от администратора.

    Returns:
        JsonResponse: JSON-структура со списком сотрудников, их должностями и нестандартными группами.
    """
    if not request.user.is_superuser:
        return JsonResponse({"success": False, "error": "Доступ разрешен только администратору."}, status=403)

    from administration_app.access_service import UserAccessService

    audit_data = UserAccessService.get_permissions_audit_report()
    return JsonResponse({
        "success": True,
        "count": len(audit_data),
        "data": audit_data,
    })


@login_required
@require_http_methods(["POST"])
def portal_promote_extra_groups_api(request: HttpRequest) -> JsonResponse:
    """Переносит нестандартные группы пользователя в персональные права (personal_groups).

    Args:
        request (HttpRequest): Входящий HTTP POST запрос с параметром 'user_id'.

    Returns:
        JsonResponse: Статус операции и количество зафиксированных персональных групп.
    """
    if not request.user.is_superuser:
        return JsonResponse({"success": False, "error": "Доступ разрешен только администратору."}, status=403)

    user_id_raw = request.POST.get("user_id")
    from administration_app.access_service import UserAccessService

    if user_id_raw == "all":
        summary = UserAccessService.promote_all_extra_groups_to_personal()
        return JsonResponse({
            "success": True,
            "promoted_count": summary["groups_count"],
            "users_count": summary["users_count"],
            "message": (
                f"Успешно зафиксировано {summary['groups_count']} групп как персональные "
                f"для {summary['users_count']} сотрудников."
            ),
        })

    try:
        user_id = int(user_id_raw)
    except (TypeError, ValueError):
        return JsonResponse({"success": False, "error": "Некорректный идентификатор пользователя."}, status=400)

    promoted_count = UserAccessService.promote_extra_groups_to_personal(user_id)
    return JsonResponse({
        "success": True,
        "promoted_count": promoted_count,
        "message": f"Успешно зафиксировано {promoted_count} групп как персональные права сотрудника.",
    })


@login_required
@require_http_methods(["GET"])
def portal_user_permissions_api(request: HttpRequest, user_id: int) -> JsonResponse:
    """Возвращает агрегированный срез действующих прав конкретного сотрудника по категориям.

    Используется на портале для отображения бейджей должностных, персональных,
    защищенных и нераспределенных прав доступа сотрудника.

    Args:
        request (HttpRequest): Входящий HTTP GET запрос от администратора.
        user_id (int): Идентификатор пользователя DataBaseUser.

    Returns:
        JsonResponse: JSON с категоризированными правами пользователя.
    """
    if not request.user.is_superuser:
        return JsonResponse({"success": False, "error": "Доступ разрешен только администратору."}, status=403)

    from administration_app.access_service import UserAccessService

    summary = UserAccessService.get_user_permissions_summary(user_id)
    if not summary:
        return JsonResponse({"success": False, "error": "Пользователь не найден."}, status=404)

    return JsonResponse({
        "success": True,
        "data": summary,
        **summary,
    })


@login_required
@require_http_methods(["POST"])
def portal_manage_personal_group_api(request: HttpRequest) -> JsonResponse:
    """Назначает или отзывает право доступа сотрудника через портальный интерфейс.

    Поддерживает добавление персональных прав, а также отзыв персональных прав,
    защищенных ролей подсистем и прав, назначенных напрямую в системе.

    Args:
        request (HttpRequest): Входящий HTTP POST запрос с параметрами user_id, group_id, action.

    Returns:
        JsonResponse: Статус операции, обновленный срез прав и сообщение.
    """
    if not request.user.is_superuser:
        return JsonResponse({"success": False, "error": "Доступ разрешен только администратору."}, status=403)

    user_id_raw = request.POST.get("user_id")
    group_id_raw = request.POST.get("group_id")
    action = request.POST.get("action", "add")

    try:
        user_id = int(user_id_raw)
        group_id = int(group_id_raw)
    except (TypeError, ValueError):
        return JsonResponse({"success": False, "error": "Некорректные параметры запроса."}, status=400)

    from administration_app.access_service import UserAccessService

    if action == "add":
        success, message = UserAccessService.add_personal_group(user_id, group_id)
    elif action == "remove":
        success, message = UserAccessService.revoke_user_group(user_id, group_id)
    else:
        return JsonResponse({"success": False, "error": f"Неизвестное действие: '{action}'."}, status=400)

    if not success:
        return JsonResponse({"success": False, "error": message}, status=400)

    updated_summary = UserAccessService.get_user_permissions_summary(user_id) or {}
    return JsonResponse({
        "success": True,
        "message": message,
        "data": updated_summary,
        **updated_summary,
    })


@login_required
@require_POST
def portal_ui_style_default_api(request):
    """Сохраняет стиль интерфейса портала по умолчанию (только для суперпользователя)."""
    if not request.user.is_superuser:
        return JsonResponse(
            {"ok": False, "error": "Недостаточно прав для изменения стиля портала по умолчанию."},
            status=403,
        )

    ui_style = None
    if request.body:
        try:
            payload = json.loads(request.body.decode("utf-8"))
            if isinstance(payload, dict):
                ui_style = payload.get("ui_style")
        except (ValueError, UnicodeDecodeError):
            ui_style = None
    if not ui_style:
        ui_style = request.POST.get("ui_style")

    valid_styles = (PortalProperty.UI_STYLE_STANDARD, PortalProperty.UI_STYLE_GLASS)
    if ui_style not in valid_styles:
        return JsonResponse(
            {"ok": False, "error": "Некорректный стиль интерфейса."},
            status=400,
        )

    prop = PortalProperty.objects.first()
    if prop is None:
        prop = PortalProperty.objects.create(ui_style=ui_style)
    else:
        prop.ui_style = ui_style
        prop.save(update_fields=["ui_style"])

    return JsonResponse({
        "ok": True,
        "ui_style": prop.ui_style,
        "label": prop.get_ui_style_display(),
    })


@login_required
def portal_birthdays_today_api(request):
    """Возвращает список сегодняшних именинников и статус отправки письма за сегодня (superuser)."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "error": "Доступ запрещён."}, status=403)

    from customers_app.models import Posts
    from hrdepartment_app.tasks import _build_birthday_post_description

    today_date = datetime.date.today()
    qs = (
        DataBaseUser.objects.filter(
            Q(birthday__day=today_date.day) & Q(birthday__month=today_date.month)
        )
        .exclude(is_active=False)
        .exclude(is_ppa=True)
        .select_related("user_work_profile__job", "user_work_profile__divisions")
        .order_by("title")
    )
    items = []
    for u in qs:
        age = today_date.year - u.birthday.year
        desc = _build_birthday_post_description(u, age)
        already_sent = Posts.objects.filter(
            post_description=desc,
            post_date_start=today_date,
            email_send=True,
        ).exists()
        wp = getattr(u, "user_work_profile", None)
        div_name = wp.divisions.name if (wp and getattr(wp, "divisions", None)) else ""
        job_name = wp.job.name if (wp and getattr(wp, "job", None)) else ""
        items.append({
            "id": u.pk,
            "title": (u.title or str(u)).strip(),
            "email": (u.email or "").strip(),
            "division": div_name,
            "job": job_name,
            "already_sent": already_sent,
        })

    return JsonResponse({
        "ok": True,
        "today_str": today_date.strftime("%d.%m.%Y"),
        "items": items,
    })


@login_required
@require_POST
def portal_birthdays_send_api(request):
    """Вручную отправляет поздравительные письма с ДР выбранным именинникам за сегодня (superuser)."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "error": "Доступ запрещён."}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"ok": False, "error": "Некорректный JSON."}, status=400)

    raw_ids = payload.get("user_ids") or []
    if not isinstance(raw_ids, list):
        return JsonResponse({"ok": False, "error": "Некорректный список сотрудников."}, status=400)
    user_ids = [int(x) for x in raw_ids if str(x).isdigit()]
    if not user_ids:
        return JsonResponse({"ok": False, "error": "Выберите хотя бы одного сотрудника."}, status=400)

    force = bool(payload.get("force", False))
    from hrdepartment_app.tasks import send_birthday_emails_for_date

    result = send_birthday_emails_for_date(user_ids=user_ids, force=force)
    return JsonResponse({"ok": True, "result": result})


@login_required
@require_POST
def portal_director_greeting_send_api(request):
    """Публикует поздравление (открытку и/или текст) от имени Гендиректора в Telegram и MAX."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "error": "Доступ запрещён."}, status=403)

    import html as _html
    import os
    from django.conf import settings as dj_settings
    from max_app.services.max_service import UniversalMaxService
    from telegram_app.services.telegram_service import UniversalTelegramService

    holiday_title = (request.POST.get("holiday_title") or "").strip()
    body_text = (request.POST.get("body_text") or "").strip()
    signature = (request.POST.get("signature") or "").strip()
    send_tg = request.POST.get("send_telegram") in ("1", "true", "on", "yes")
    send_max = request.POST.get("send_max") in ("1", "true", "on", "yes")
    test_only = request.POST.get("test_only") in ("1", "true", "on", "yes")

    card_file = request.FILES.get("card_image")
    photo_bytes = b""
    photo_name = "card.png"
    if card_file:
        ext = os.path.splitext(card_file.name or "")[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            return JsonResponse(
                {"ok": False, "error": "Поддерживаются только изображения PNG, JPG, JPEG, WEBP."},
                status=400,
            )
        if card_file.size > 10 * 1024 * 1024:
            return JsonResponse(
                {"ok": False, "error": "Размер открытки не должен превышать 10 МБ."},
                status=400,
            )
        photo_bytes = card_file.read()
        photo_name = os.path.basename(card_file.name or f"card{ext}")

    if not (holiday_title or body_text or photo_bytes):
        return JsonResponse(
            {"ok": False, "error": "Укажите заголовок/текст поздравления или прикрепите открытку."},
            status=400,
        )
    if not (send_tg or send_max):
        return JsonResponse(
            {"ok": False, "error": "Выберите хотя бы один канал для отправки (Telegram или MAX)."},
            status=400,
        )

    parts = []
    if holiday_title:
        parts.append(f"<b>{_html.escape(holiday_title)}</b>")
    if body_text:
        parts.append(_html.escape(body_text))
    if signature:
        parts.append(f"<i>{_html.escape(signature)}</i>")
    message_html = "\n\n".join(parts)

    tg_res = {"enabled": send_tg, "sent": False, "error": None}
    max_res = {"enabled": send_max, "sent": False, "error": None}

    if send_tg:
        target_tg = (
            getattr(request.user, "telegram_id", None)
            if test_only
            else (getattr(dj_settings, "TELEGRAM_CHAT_ID", "") or "").strip()
        )
        if not target_tg:
            tg_res["error"] = (
                "У вашей учётной записи не привязан Telegram."
                if test_only
                else "Не задан TELEGRAM_CHAT_ID в настройках."
            )
        else:
            if photo_bytes:
                ok_tg, err_tg = UniversalTelegramService.send_photo_sync(
                    chat_id=target_tg,
                    photo_bytes=photo_bytes,
                    filename=photo_name,
                    caption=message_html,
                    parse_mode="HTML",
                )
            else:
                ok_tg, err_tg = UniversalTelegramService.send_message_sync(
                    chat_id=target_tg,
                    text=message_html,
                    parse_mode="HTML",
                )
            tg_res["sent"] = bool(ok_tg)
            tg_res["error"] = err_tg

    if send_max:
        target_max_user = (getattr(request.user, "max_id", "") or "").strip() if test_only else None
        target_max_chat = None if test_only else (getattr(dj_settings, "MAX_CHAT_ID", "") or "").strip()
        if test_only and not target_max_user:
            max_res["error"] = "У вашей учётной записи не привязан MAX."
        elif not test_only and not target_max_chat:
            max_res["error"] = "Не задан MAX_CHAT_ID в настройках."
        else:
            if photo_bytes:
                ok_mx, err_mx = UniversalMaxService.send_photo_sync(
                    user_id=target_max_user,
                    chat_id=target_max_chat,
                    photo_bytes=photo_bytes,
                    filename=photo_name,
                    caption=message_html,
                    fmt="html",
                )
            else:
                ok_mx, err_mx = UniversalMaxService.send_message_sync(
                    user_id=target_max_user,
                    chat_id=target_max_chat,
                    text=message_html,
                    fmt="html",
                )
            max_res["sent"] = bool(ok_mx)
            max_res["error"] = err_mx

    overall_ok = (not send_tg or tg_res["sent"]) and (not send_max or max_res["sent"])
    return JsonResponse({
        "ok": overall_ok,
        "test_only": test_only,
        "telegram": tg_res,
        "max": max_res,
    })


@login_required
@require_POST
def portal_director_greeting_ai_draft_api(request):
    """Генерирует текст поздравления от имени Гендиректора через локальный БАРКОЛ AI (с fallback)."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "error": "Доступ запрещён."}, status=403)

    import requests as _requests
    from django.conf import settings as dj_settings

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        payload = {}

    holiday_title = (payload.get("holiday_title") or "С наступающим Новым годом!").strip()
    extra_notes = (payload.get("extra_notes") or "").strip()

    ai_url = (getattr(dj_settings, "AI_DOCSEARCH_URL", "http://127.0.0.1:8765") or "").rstrip("/")
    fallback_text = (
        f"Уважаемые коллеги!\n\n"
        f"Сердечно поздравляю Вас с праздником — {holiday_title}!\n"
        f"Благодарю каждого из Вас за профессионализм, ответственность и надёжную работу "
        f"в авиакомпании «БАРКОЛ». Желаю Вам и Вашим близким крепкого здоровья, "
        f"благополучия, уверенности в завтрашнем дне и безопасных полётов!"
    )

    try:
        resp = _requests.post(
            f"{ai_url}/api/holidays/generate-greeting",
            json={
                "kind": "holiday",
                "holiday_name": holiday_title + (f". {extra_notes}" if extra_notes else ""),
                "recipient_name": "весь коллектив авиакомпании «БАРКОЛ»",
                "job_title": "сотрудники авиакомпании",
                "division": "Авиакомпания «БАРКОЛ»",
                "gender": "",
                "tone": "тепло, торжественно и уважительно от имени генерального директора, на Вы",
                "channel": "telegram",
            },
            timeout=60,
        )
        if resp.status_code == 200:
            data = resp.json() or {}
            text = (data.get("body") or data.get("text") or data.get("greeting") or "").strip()
            if text:
                return JsonResponse({"ok": True, "source": "ai", "text": text})
    except Exception as exc:
        logger.warning("[DirectorGreeting] AI недоступен, используется шаблон: %s", exc)

    return JsonResponse({"ok": True, "source": "fallback", "text": fallback_text})





