# views.py
import calendar
import io
import json
import logging
import os
import pathlib
from time import strptime
from typing import Dict, Any, List, Optional, Tuple, Union, Set

logger = logging.getLogger(__name__)

import openpyxl
from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.views.generic import TemplateView
from datetime import datetime, date, timedelta
from django.utils.encoding import escape_uri_path
import csv
from calendar import monthrange
from collections import defaultdict
from io import StringIO, BytesIO

import pandas as pd
from dateutil import rrule
from dateutil.relativedelta import relativedelta
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import FieldDoesNotExist
from django.db.models import Q, Count, Sum, QuerySet
from django.db.models.functions import ExtractMonth, ExtractYear
from django.forms import inlineformset_factory
from django.http import JsonResponse, HttpResponseRedirect, HttpResponse, FileResponse, HttpRequest
from django.shortcuts import redirect, render, get_object_or_404
from django.urls import reverse_lazy, reverse
from django.utils import timezone
from decimal import Decimal, ROUND_HALF_UP
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.views.generic import (
    ListView,
    CreateView,
    UpdateView,
    DetailView,
    DeleteView, View,
)
from docxtpl import DocxTemplate
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from administration_app.models import PortalProperty, Notification
from customers_app.services.report_access import ReportAccessMixin, report_access_required
from administration_app.utils import (
    change_session_context,
    change_session_get,
    format_name_initials,
    get_jsons_data,
    ending_day,
    get_history,
    get_year_interval, ajax_search, send_notification, get_year_suffix, get_month_suffix,
)
from contracts_app.models import Contract
from contracts_app.templatetags.custom import FIO_format
from customers_app.models import DataBaseUser, Counteragent, ApartmentBooking, StaffCategory
from djangoProject.settings import EMAIL_HOST_USER
from hrdepartment_app.forms import (
    MedicalExaminationAddForm,
    MedicalExaminationUpdateForm,
    OfficialMemoUpdateForm,
    OfficialMemoAddForm,
    ApprovalOficialMemoProcessAddForm,
    ApprovalOficialMemoProcessUpdateForm,
    BusinessProcessDirectionAddForm,
    BusinessProcessDirectionUpdateForm,
    MedicalOrganisationAddForm,
    MedicalOrganisationUpdateForm,
    PurposeAddForm,
    PurposeUpdateForm,
    DocumentsOrderUpdateForm,
    DocumentsOrderAddForm,
    DocumentsJobDescriptionUpdateForm,
    DocumentsJobDescriptionAddForm,
    PlaceProductionActivityAddForm,
    PlaceProductionActivityUpdateForm,
    ApprovalOficialMemoProcessChangeForm,
    ReportCardAddForm,
    ReportCardUpdateForm,
    ProvisionsUpdateForm,
    ProvisionsAddForm,
    OficialMemoCancelForm, GuidanceDocumentsUpdateForm, GuidanceDocumentsAddForm, CreatingTeamAddForm,
    CreatingTeamUpdateForm, CreatingTeamAgreedForm, CreatingTeamSetNumberForm, TimeSheetForm,
    ReportCardForm, OutfitCardForm, BriefingsAddForm, BriefingsUpdateForm, OperationalAddForm, OperationalUpdateForm,
    DataBaseUserEventAddForm, DataBaseUserEventUpdateForm, BusinessProcessRoutesAddForm,
    BusinessProcessRoutesUpdateForm, LaborProtectionAddForm, LaborProtectionUpdateForm,
    LaborProtectionInstructionsUpdateForm, LaborProtectionInstructionsAddForm, StudentAgreementForm,
    TrainingProgramQuickForm, TrainingUnitQuickForm, TrainingDebtReportForm, PowerOfAttorneyForm,
    PeriodicWorkForm, OperationalWorkForm, AircraftHoursTrackingForm, AircraftHoursImportForm,
    MaintenanceReleaseCertificateCreateForm, MaintenanceEquipmentForm, EquipmentVerificationRecordForm,
    EquipmentTransferRequestForm, EquipmentAllocationFilterForm, EquipmentExcelImportForm,
    MaintenanceWorkEquipmentRequirementForm, MaintenanceWorkRequirementsCopyForm,
)
from contracts_app.models import Estate
from hrdepartment_app.services.aircraft_maintenance_service import (
    get_aircraft_latest_hours,
    calculate_maintenance_approaches,
    get_nearest_maintenance_approach,
    generate_aircraft_hours_excel_template,
    import_aircraft_hours_from_excel,
    import_aircraft_hours_from_csv,
)
from hrdepartment_app.services.crs_document_service import generate_crs_docx
from hrdepartment_app.services.equipment_allocation import (
    EquipmentAllocationService,
    copy_work_equipment_requirements,
)
from hrdepartment_app.services.equipment_import import EquipmentExcelImportService
from hrdepartment_app.services.equipment_export import export_maintenance_equipment_to_excel
from hrdepartment_app.hrdepartment_util import (
    get_medical_documents,
    send_mail_change,
    get_month,
    get_working_hours, get_notify, get_first_and_last_day, get_mpd_statistics, get_passport_data, format_date_rus,
    number_to_words_rub, format_currency, number_to_words, format_date_russian,
)
from hrdepartment_app.models import (
    Medical,
    OfficialMemo,
    ApprovalOficialMemoProcess,
    BusinessProcessDirection,
    MedicalOrganisation,
    Purpose,
    DocumentsJobDescription,
    DocumentsOrder,
    PlaceProductionActivity,
    ReportCard,
    ProductionCalendar,
    Provisions, GuidanceDocuments, CreatingTeam, TimeSheet, OutfitCard, DocumentAcknowledgment, Briefings, Operational,
    DataBaseUserEvent, BusinessProcessRoutes, LaborProtection, LaborProtectionInstructions, StudentAgreement,
    TrainingProgram, TrainingUnit, PowerOfAttorney, PeriodicWork, OperationalWork,
    AircraftHoursTracking, HoursTrackingSource,
    MaintenanceReleaseCertificate, CompanyMaintenanceCertificate,
    MaintenanceEquipment, EquipmentType, EquipmentOperationalStatus, EquipmentVerificationType,
    OutfitCardEquipmentUsage, EquipmentVerificationRecord,
    EquipmentName, EquipmentTypeModel, MaintenanceWorkEquipmentRequirement,
    EquipmentTransferRequest, EquipmentTransferStatus,
)
from hrdepartment_app.tasks import send_mail_notification, get_year_report
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from core import logger


# Create your views here.
class MedicalOrganisationList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    model = MedicalOrganisation
    permission_required = "customers_app.view_medicalorganisation"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            medicals = MedicalOrganisation.objects.all()
            data = [medical.get_data() for medical in medicals]
            response = {"data": data}
            return JsonResponse(response)
        if self.request.GET.get("update") == "0":
            from hrdepartment_app.services.celery_services import sync_medical_orgs_from_1c
            sync_medical_orgs_from_1c()
            url_match = reverse_lazy("hrdepartment_app:medicalorg_list")
            return redirect(url_match)
        change_session_get(self.request, self)
        return super(MedicalOrganisationList, self).get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        """
        Извлекает контекстные данные для представления.

        Параметры:
            object_list (список): список объектов, которые будут отображаться в представлении. По умолчанию — Нет.
            **kwargs (dict): дополнительные аргументы ключевого слова.

        Возврат:
            dict: данные контекста для представления.
        """
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Медицинские организации"
        return context

    def get_queryset(self):
        """
        Retrieves all MedicalOrganisation objects.

        :param self: The instance of the class.
        :return: A QuerySet containing all MedicalOrganisation objects.
        """
        return MedicalOrganisation.objects.all()


class MedicalOrganisationAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    model = MedicalOrganisation
    form_class = MedicalOrganisationAddForm
    permission_required = "customers_app.add_medicalorganisation"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Добавить медицинскую организацию"
        return context


class MedicalOrganisationUpdate(
    PermissionRequiredMixin, LoginRequiredMixin, UpdateView
):
    model = MedicalOrganisation
    form_class = MedicalOrganisationUpdateForm
    permission_required = "customers_app.change_medicalorganisation"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context


class MedicalExamination(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    model = Medical
    permission_required = "hrdepartment_app.view_medical"

    # paginate_by = 10
    # item_sorted = 'date_entry'
    # sorted_list = ['number', 'date_entry', 'person', 'person__user_work_profile__job__name', 'organisation',
    #                'type_inspection']

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = f"Медицинские направления"
        change_session_context(context, self)
        return context

    def get(self, request, *args, **kwargs):
        if self.request.GET.get("update") == "0":
            error = get_medical_documents()
            if error:
                return render(
                    request,
                    "hrdepartment_app/medical_list.html",
                    {"error": f"{error}: Необходимо обновить список организаций."},
                )
            url_match = reverse_lazy("hrdepartment_app:medical_list")
            return redirect(url_match)

        query = Q()
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            search_list = ['number', 'date_entry',
                           'person__title', 'organisation__description', 'working_status',
                           'view_inspection', 'type_inspection',
                           ]
            context = ajax_search(request, self, search_list, Medical, query)
            return JsonResponse(context, safe=False)

        return super(MedicalExamination, self).get(request, *args, **kwargs)


class MedicalExaminationAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """Представление создания нового медицинского направления.

    Формирует контекст со списками сотрудников, контрагентов, статусов работы,
    видов осмотра и типов осмотра.
    """

    model = Medical
    form_class = MedicalExaminationAddForm
    permission_required = "hrdepartment_app.add_medical"

    def get_context_data(self, **kwargs):
        content = super(MedicalExaminationAdd, self).get_context_data(**kwargs)
        content["all_person"] = DataBaseUser.objects.filter(type_users="staff_member")
        content["all_contragent"] = Counteragent.objects.all()
        content["all_status"] = Medical.type_of
        content["all_view_inspection"] = Medical.inspection_view
        content["all_type_inspection"] = Medical.inspection_type
        content["all_harmful"] = ""
        content["title"] = "Добавить медицинское направление"
        return content

    def get_success_url(self):
        return reverse_lazy("hrdepartment_app:medical_list")


@method_decorator(never_cache, name='dispatch')
class MedicalExaminationUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """Представление редактирования существующего медицинского направления.

    Позволяет актуализировать номер, статус, вид и тип осмотра, а также вредные факторы.
    При сохранении автоматически запускается регенерация бланков ПМО/ПО.
    """

    model = Medical
    form_class = MedicalExaminationUpdateForm
    template_name = "hrdepartment_app/medical_form_update.html"
    permission_required = "hrdepartment_app.change_medical"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    def get_success_url(self):
        return reverse_lazy("hrdepartment_app:medical_list")


class OfficialMemoList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """Представление реестра служебных записок на служебные поездки.

    Предоставляет серверную пагинацию, поиск и фильтрацию для DataTables
    с разграничением прав доступа по подразделениям и правам согласования.
    """

    model = OfficialMemo
    permission_required = "hrdepartment_app.view_officialmemo"

    def get(self, request, *args, **kwargs):
        """Обрабатывает GET-запрос на отображение реестра или отдачу JSON для DataTables.

        Args:
            request (HttpRequest): Объект HTTP-запроса.
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы.

        Returns:
            HttpResponse: JsonResponse для AJAX DataTables или стандартный HTML-ответ.
        """
        query = Q()
        if not request.user.is_superuser or not request.user.is_staff:
            if request.user.user_work_profile.job.division_affiliation.pk != 1:
                query &= Q(responsible__user_work_profile__job__division_affiliation__pk=
                           request.user.user_work_profile.job.division_affiliation.pk)
            if not request.user.user_work_profile.job.right_to_approval:
                query &= Q(person__pk=request.user.pk)
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            search_list = [
                'type_trip',
                'person__title',
                'person__user_work_profile__job__name',
                'place_production_activity__name',
                'purpose_trip__title',
                'period_from',
                'period_for',
                'accommodation',
                'order__document_number',
                'comments',
            ]
            context = ajax_search(request, self, search_list, OfficialMemo, query)
            return JsonResponse(context, safe=False)
        return super(OfficialMemoList, self).get(request, *args, **kwargs)

    def get_queryset(self):
        """Возвращает отфильтрованный QuerySet служебных записок с учетом прав пользователя.

        Returns:
            QuerySet: Записи служебных записок.
        """
        qs = super(OfficialMemoList, self).get_queryset().order_by("pk")
        if not self.request.user.is_superuser:
            user_division = DataBaseUser.objects.get(
                pk=self.request.user.pk
            ).user_work_profile.divisions
            qs = (
                OfficialMemo.objects.filter(
                    responsible__user_work_profile__divisions=user_division
                )
                .order_by("period_from")
                .reverse()
            )
        return qs

    def get_context_data(self, *, object_list=None, **kwargs):
        """Формирует контекст данных для рендеринга шаблона списка служебных записок.

        Args:
            object_list: Опциональный список объектов.
            **kwargs: Именованные аргументы контекста.

        Returns:
            dict: Словарь контекста шаблона с заголовком страницы.
        """
        context = super(OfficialMemoList, self).get_context_data(**kwargs)
        context["title"] = f"Служебные записки"
        return context


class OfficialMemoAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    model = OfficialMemo
    form_class = OfficialMemoAddForm
    permission_required = "hrdepartment_app.add_officialmemo"

    def get_context_data(self, **kwargs):
        content = super(OfficialMemoAdd, self).get_context_data(**kwargs)
        # content['all_status'] = OfficialMemo.type_of_accommodation
        # Генерируем список сотрудников, которые на текущий момент времени не находятся в СП
        users_list = [
            person.person_id
            for person in OfficialMemo.objects.filter(
                Q(period_from__lte=datetime.today())
                & Q(period_for__gte=datetime.today())
            )
        ]
        # Выбираем из базы тех сотрудников, которые содержатся в списке users_list и исключаем из него суперпользователя
        # content['form'].fields['person'].queryset = DataBaseUser.objects.all().exclude(pk__in=users_list).exclude(is_superuser=True)
        user_job = self.request.user
        if self.request.user.user_work_profile.divisions.type_of_role == '2':
            content["form"].fields["person"].queryset = (
                DataBaseUser.objects.filter(is_active=True).exclude(username="proxmox")
            )
        else:
            content["form"].fields["person"].queryset = (
                DataBaseUser.objects.filter(
                    user_work_profile__job__division_affiliation__pk=user_job.user_work_profile.job.division_affiliation.pk
                )
                .exclude(username="proxmox")
                .exclude(is_active=False)
            )
        content["form"].fields[
            "place_production_activity"
        ].queryset = PlaceProductionActivity.objects.all()
        content["title"] = f"Добавить служебную записку"
        return content

    def get_success_url(self):
        return reverse_lazy("hrdepartment_app:memo_list")

    def get(self, request, *args, **kwargs):
        global filter_string
        html = list()
        employee = request.GET.get("employee", None)
        period_from = request.GET.get("period_from", None)
        memo_type = request.GET.get("memo_type", None)
        try:
            person = DataBaseUser.objects.get(pk=employee)
            division = str(person.user_work_profile.divisions)
        except DataBaseUser.DoesNotExist:
            pass
        if memo_type and employee:
            html = {"employee": "", "memo_type": ""}
            if memo_type == "2":
                memo_list = OfficialMemo.objects.filter(
                    Q(person=employee)
                    & Q(official_memo_type="1")
                    & Q(docs__accepted_accounting=False)
                ).exclude(cancellation=True)
                memo_obj_list = dict()
                for item in memo_list:
                    memo_obj_list.update({item.get_title(): item.pk})
                html["memo_type"] = memo_obj_list
                html["employee"] = division
                return JsonResponse(html)
        if employee and period_from:
            check_date = datetime.strptime(period_from, "%Y-%m-%d")
            filters = OfficialMemo.objects.filter(
                Q(person__pk=employee) & Q(period_for__gte=check_date)
            ).exclude(cancellation=True)
            try:
                filter_string = datetime.strptime(
                    "1900-01-01", "%Y-%m-%d"
                ).date()
                for item in filters:
                    if item.period_for > filter_string:
                        filter_string = item.period_for
            except AttributeError:
                logger.info(
                    f"За заданный период СП не найдены. Пользователь {self.request.user.username}, {AttributeError}"
                )
            if filters.count() > 0:
                # html = filter_string + timedelta(days=1)
                label = "Внимание, в заданный интервал имеются другие СЗ:"
                for item in filters:
                    label += " " + str(item) + ";"
                html = label
                return JsonResponse(html, safe=False)
        # Согласно приказу, ограничиваем последним днем предыдущего и первым днем следующего месяцев
        interval = request.GET.get("interval", None)
        if interval:
            request_day = datetime.strptime(interval, "%Y-%m-%d").day
            request_month = datetime.strptime(interval, "%Y-%m-%d").month
            request_year = datetime.strptime(interval, "%Y-%m-%d").year
            current_days = monthrange(request_year, request_month)[1]
            if request_month < 12:
                next_days = monthrange(request_year, request_month + 1)[1]
                next_month = request_month + 1
                next_year = request_year
            else:
                next_days = monthrange(request_year + 1, 1)[1]
                next_month = 1
                next_year = request_year + 1
            min_date = datetime.strptime(interval, "%Y-%m-%d")
            if request_day == current_days:
                if request_month == 11:
                    max_date = datetime.strptime(
                        f'{next_year + 1}-{"01"}-{"01"}', "%Y-%m-%d"
                    )
                    dict_obj = [
                        min_date.strftime("%Y-%m-%d"),
                        max_date.strftime("%Y-%m-%d"),
                    ]
                else:
                    max_date = datetime.strptime(
                        f'{next_year}-{next_month + 1}-{"01"}', "%Y-%m-%d"
                    )
                    dict_obj = [
                        min_date.strftime("%Y-%m-%d"),
                        max_date.strftime("%Y-%m-%d"),
                    ]
            else:
                max_date = datetime.strptime(
                    f'{next_year}-{next_month}-{"01"}', "%Y-%m-%d"
                )
                dict_obj = [
                    min_date.strftime("%Y-%m-%d"),
                    max_date.strftime("%Y-%m-%d"),
                ]
            return JsonResponse(dict_obj, safe=False)
        if employee:
            return JsonResponse(division, safe=False)
        return super(OfficialMemoAdd, self).get(request, *args, **kwargs)


class OfficialMemoDetail(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    model = OfficialMemo
    permission_required = "hrdepartment_app.view_officialmemo"

    def get_context_data(self, **kwargs):
        content = super().get_context_data(**kwargs)
        content["change_history"] = get_history(self, OfficialMemo)
        content["title"] = f"{self.object}"
        return content


class OfficialMemoCancel(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    model = OfficialMemo
    permission_required = "hrdepartment_app.change_officialmemo"
    template_name = "hrdepartment_app/officialmemo_form_cancel.html"
    form_class = OficialMemoCancelForm

    def get_context_data(self, **kwargs):
        content = super().get_context_data(**kwargs)
        content["change_history"] = get_history(self, OfficialMemo)
        return content

    def get_success_url(self):
        return reverse_lazy("hrdepartment_app:memo_list")

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        try:
            if self.object.docs:
                cancel = False
        except ApprovalOficialMemoProcess.DoesNotExist:
            cancel = True
        kwargs.update({"cancel": cancel})
        return kwargs


class OfficialMemoUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    model = OfficialMemo
    form_class = OfficialMemoUpdateForm
    template_name = "hrdepartment_app/officialmemo_form_update.html"
    permission_required = "hrdepartment_app.change_officialmemo"

    def get_context_data(self, **kwargs):
        content = super(OfficialMemoUpdate, self).get_context_data(**kwargs)
        # Получаем объект
        obj_item = self.get_object()
        obj_list = OfficialMemo.objects.filter(
            Q(person=obj_item.person)
            & Q(official_memo_type="1")
            & Q(docs__accepted_accounting=False)
        )
        # Получаем разницу в днях, для определения количества дней СП
        delta = self.object.period_for - self.object.period_from
        # Передаем количество дней в контекст
        content["period"] = int(delta.days) + 1
        # Получаем все служебные записки по человеку, исключая текущую
        filters = (
            OfficialMemo.objects.filter(person=self.object.person)
            .exclude(pk=self.object.pk)
            .exclude(cancellation=True)
        )
        filter_string = {
            "pk": 0,
            "period": datetime.strptime("1900-01-01", "%Y-%m-%d").date(),
        }
        # Проходимся по выборке в цикле
        for item in filters:
            if item.period_for > filter_string["period"]:
                filter_string["pk"] = item.pk
                filter_string["period"] = item.period_for

        content["form"].fields[
            "place_production_activity"
        ].queryset = PlaceProductionActivity.objects.all()
        if obj_item.official_memo_type == "2":
            content["form"].fields["document_extension"].queryset = obj_list
        else:
            content["form"].fields[
                "document_extension"
            ].queryset = OfficialMemo.objects.filter(pk=0).exclude(cancellation=True)
        content["title"] = f"{self.object}"
        content["change_history"] = get_history(self, OfficialMemo)
        return content

    def get_success_url(self):
        return reverse_lazy("hrdepartment_app:memo_list")

    def form_invalid(self, form):
        return super(OfficialMemoUpdate, self).form_invalid(form)

    def form_valid(self, form):
        critical_change = 0
        warning_change = 0

        def person_finder(item, instanse_obj):
            person_list = ["person_id"]
            date_field = ["period_from", "period_for"]
            if item in person_list:
                return DataBaseUser.objects.get(pk=instanse_obj[item])
            if item in date_field:
                return instanse_obj[item].strftime("%d.%m.%Y")
            if item == "purpose_trip_id":
                return Purpose.objects.get(pk=instanse_obj[item])
            else:
                return instanse_obj[item]

        if form.is_valid():
            # в old_instance сохраняем старые значения записи
            object_item = self.get_object()
            place_old = set(
                [item.name for item in object_item.place_production_activity.all()]
            )

            old_instance = object_item.__dict__.copy()
            refresh_form = form.save(commit=False)
            if refresh_form.official_memo_type == "1":
                refresh_form.document_extension = None
            refresh_form.save()
            form.save_m2m()
            object_item = self.get_object()
            # в new_instance сохраняем новые значения записи
            new_instance = object_item.__dict__
            place_new = set(
                [item.name for item in object_item.place_production_activity.all()]
            )
            changed = False
            # создаем генератор списка
            diffkeys = [
                k for k in old_instance
                if not k.startswith("_") and old_instance.get(k) != new_instance.get(k)
            ]
            message = (
                "<b>Запись внесена автоматически!</b> <u>Внесены изменения</u>:<br>"
            )
            # print(diffkeys)
            if place_old != place_new:
                critical_change = 1
                message += (
                    f"Место назначения: <strike>{place_old}</strike> -> {place_new}<br>"
                )
                changed = True
            # Доработать замену СЗ
            for k in diffkeys:
                try:
                    field = object_item._meta.get_field(k)
                except FieldDoesNotExist:
                    continue

                if k == "person_id":
                    critical_change = 1
                if k == "period_from":
                    if new_instance[k] < old_instance[k]:
                        critical_change = 1
                    else:
                        warning_change = 1
                if k == "period_for":
                    if (new_instance[k] != old_instance[k]) and (
                            str(object_item.purpose_trip)
                            == "Прохождения курсов повышения квалификации (КПК)"
                    ):
                        critical_change = 1
                    warning_change = 1
                if k == "type_trip":
                    warning_change = 1
                if k == "purpose_trip_id":
                    warning_change = 1
                message += f"{field.verbose_name}: <strike>{person_finder(k, old_instance)}</strike> -> {person_finder(k, new_instance)}<br>"
                changed = True
            get_obj = self.get_object()

            if changed:
                object_item.history_change.create(
                    author=self.request.user, body=message
                )
                if critical_change == 1:
                    try:
                        get_bpmemo_obj = ApprovalOficialMemoProcess.objects.get(
                            pk=object_item.docs.pk
                        )
                        if object_item.order:
                            get_order_obj = object_item.order
                        else:
                            get_order_obj = ""
                        if get_order_obj != "":
                            # ToDo: Сделать обработку отправки письма
                            send_mail_change(1, get_obj, message)
                            if get_obj.period_for < datetime.now().date():
                                get_bpmemo_obj.location_selected = False
                                get_bpmemo_obj.accommodation = ""
                                get_obj.accommodation = ""
                            get_bpmemo_obj.process_accepted = False
                            get_bpmemo_obj.email_send = False
                            get_bpmemo_obj.order = None
                            get_bpmemo_obj.originals_received = False
                            get_bpmemo_obj.hr_accepted = False
                            get_bpmemo_obj.accepted_accounting = False
                            get_order_obj.cancellation = True
                            get_obj.document_accepted = False
                            get_obj.order = None
                            get_obj.comments = "Документ согласован"
                            get_obj.save()
                            get_bpmemo_obj.save()
                            get_order_obj.save()
                        else:
                            # ToDo: Сделать обработку отправки письма
                            send_mail_change(2, get_obj, message)
                            get_bpmemo_obj.location_selected = False
                            get_bpmemo_obj.accommodation = ""
                            get_obj.comments = "Документ согласован"
                            get_obj.save()
                            get_bpmemo_obj.save()
                    except Exception as _ex:
                        print(_ex)
                else:
                    if warning_change == 1:
                        send_mail_change(3, get_obj, message)
            return HttpResponseRedirect(reverse("hrdepartment_app:memo_list"))

        else:
            logger.info(f"{form.errors}")

    def get(self, request, *args, **kwargs):
        global filter_string
        html = list()
        employee = request.GET.get("employee", None)
        period_from = request.GET.get("period_from", None)
        memo_type = request.GET.get("memo_type", None)
        """
        Функция memo_type_change() в officialmemo_form_update.html. Если в качестве типа служебной записки указывается
        продление, то происходит выборка служебных записок с полями Сотрудник = Сотрудник, Тип СЗ = направление
        и поле Принят в бухгалтерию у бизнес процесса по этим СЗ не равно Истина. Поле документ основание заполняется 
        и в форме появляется возможность выбора
        """
        if memo_type and employee:
            if memo_type == "2":
                memo_list = (
                    OfficialMemo.objects.filter(
                        Q(person=employee)
                        & Q(official_memo_type="1")
                        & Q(docs__accepted_accounting=False)
                    )
                    .exclude(pk=self.get_object().pk)
                    .exclude(cancelation=True)
                )
                memo_obj_list = dict()
                for item in memo_list:
                    memo_obj_list.update({item.get_title(): item.pk})
                return JsonResponse(memo_obj_list)
        if employee and period_from:
            check_date = datetime.strptime(period_from, "%Y-%m-%d")
            filters = OfficialMemo.objects.filter(
                Q(person__pk=employee) & Q(period_for__gte=check_date)
            ).exclude(cancelation=True)
            try:
                filter_string = datetime.strptime(
                    "1900-01-01", "%Y-%m-%d"
                ).date()
                for item in filters:
                    if item.period_for > filter_string:
                        filter_string = item.period_for
            except AttributeError:
                logger.info(
                    f"За заданный период СП не найдены. Пользователь {self.request.user.username}, {AttributeError}"
                )
            if filters.count() > 0:
                html = filter_string + timedelta(days=1)
                return JsonResponse(html, safe=False)
        # Согласно приказу, ограничиваем последним днем предыдущего и первым днем следующего месяцев
        interval = request.GET.get("interval", None)
        period_for_value = request.GET.get("pfv", None)
        if interval:
            request_day = datetime.strptime(interval, "%Y-%m-%d").day
            request_month = datetime.strptime(interval, "%Y-%m-%d").month
            request_year = datetime.strptime(interval, "%Y-%m-%d").year
            current_days = monthrange(request_year, request_month)[1]

            if request_month < 12:
                next_days = monthrange(request_year, request_month + 1)[1]
                next_month = request_month + 1
                next_year = request_year
            else:
                next_days = monthrange(request_year + 1, 1)[1]
                next_month = 1
                next_year = request_year + 1
            min_date = datetime.strptime(interval, "%Y-%m-%d")
            if request_day == current_days:
                if request_month == 11:
                    max_date = datetime.strptime(
                        f'{next_year + 1}-{"01"}-{"01"}', "%Y-%m-%d"
                    )
                    dict_obj = [
                        min_date.strftime("%Y-%m-%d"),
                        max_date.strftime("%Y-%m-%d"),
                    ]
                else:
                    max_date = datetime.strptime(
                        f'{next_year}-{next_month + 1}-{"01"}', "%Y-%m-%d"
                    )
                    dict_obj = [
                        min_date.strftime("%Y-%m-%d"),
                        max_date.strftime("%Y-%m-%d"),
                    ]
            else:
                max_date = datetime.strptime(
                    f'{next_year}-{next_month}-{"01"}', "%Y-%m-%d"
                )
                dict_obj = [
                    min_date.strftime("%Y-%m-%d"),
                    max_date.strftime("%Y-%m-%d"),
                ]
            if datetime.strptime(period_for_value, "%Y-%m-%d") > max_date:
                # period_for_value = max_date
                dict_obj.append(max_date)
            else:
                dict_obj.append(period_for_value)
            return JsonResponse(dict_obj, safe=False)
        return super(OfficialMemoUpdate, self).get(request, *args, **kwargs)


class ApprovalOficialMemoProcessList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    model = ApprovalOficialMemoProcess
    permission_required = "hrdepartment_app.view_approvaloficialmemoprocess"
    paginate_by = 10
    ordering = "-id"

    def get_queryset(self):
        qs = super().get_queryset().select_related(
            'document', 'person_agreement', 'person_distributor',
            'person_executor', 'person_department_staff'
        )
        user = self.request.user
        if not user.is_superuser:
            div_id = user.user_work_profile.divisions_id
            qs = qs.filter(
                Q(person_agreement__user_work_profile__divisions_id=div_id)
                | Q(person_distributor__user_work_profile__divisions_id=div_id)
                | Q(person_executor__user_work_profile__divisions_id=div_id)
                | Q(person_department_staff__user_work_profile__divisions_id=div_id)
            )
        return qs

        # qs = super(ApprovalOficialMemoProcessList, self).get_queryset()
        # print(self.request.user.user_work_profile.divisions_id)
        # if not self.request.user.is_superuser:
        #     user_division = DataBaseUser.objects.get(
        #         pk=self.request.user.pk
        #     ).user_work_profile.divisions
        #
        #     qs = ApprovalOficialMemoProcess.objects.filter(
        #         Q(person_agreement__user_work_profile__divisions=user_division)
        #         | Q(person_distributor__user_work_profile__divisions=user_division)
        #         | Q(person_executor__user_work_profile__divisions=user_division)
        #         | Q(person_department_staff__user_work_profile__divisions=user_division)
        #     )
        # return qs

    def get(self, request, *args, **kwargs):
        # # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        # id_all = request.GET.get("id_all", None)
        # # Подготавливаем запросную строку

        # match id_all:
        #     case "1":
        #         query &= Q(cancellation=False)
        #         query &= Q(document_not_agreed=False)
        #     case "2":
        #         query &= Q(cancellation=False)
        #         query &= ~Q(document__official_memo_type=3)  # ~Q это отрицание, т.е. исключение
        #         query &= Q(document_not_agreed=True)
        #         query &= Q(location_selected=False)
        #     case "3":
        #         query &= Q(cancellation=False)
        #         query &= Q(location_selected=True)
        #         query &= Q(process_accepted=False)
        #     case "4":
        #         query &= Q(cancellation=False)
        #         query &= ~Q(document__official_memo_type=2)  # ~Q это отрицание, т.е. исключение
        #         query &= Q(process_accepted=True)
        #         query &= Q(originals_received=False)
        #     case "5":
        #         query &= Q(cancellation=False)
        #         query &= Q(originals_received=True)
        #         query &= Q(hr_accepted=False)
        #     case "6":
        #         query &= Q(cancellation=False)
        #         query &= Q(hr_accepted=True)
        #         query &= Q(accepted_accounting=False)
        #     case "7":
        #         query &= Q(cancellation=False)
        #         query &= Q(accepted_accounting=True)
        #     case "8":
        #         pass
        #     case _:
        #         query &= Q(cancellation=False)
        #         query &= Q(accepted_accounting=False)
        #
        # if not request.user.is_superuser:
        #     if request.user.user_work_profile.job.division_affiliation.pk != 1:
        #         query &= Q(person_executor__user_work_profile__job__division_affiliation__pk=
        #                    request.user.user_work_profile.job.division_affiliation.pk)
        # if request.headers.get("x-requested-with") == "XMLHttpRequest":
        #     approvalmemo_list = ApprovalOficialMemoProcess.objects.filter(query)
        #     data = [approvalmemo_item.get_data() for approvalmemo_item in approvalmemo_list]
        #     response = {"data": data}
        #     return JsonResponse(response)

        # измененный вариант
        """
            "document",
            "submit_for_approval",
            "document_not_agreed",
            "location_selected",
            "process_accepted",
            "accepted_accounting",
            "accommodation",
            "order",
            "comments",
        """
        query = Q()
        if not request.user.is_superuser:
            if request.user.user_work_profile.job.division_affiliation.pk != 1:
                query &= Q(person_executor__user_work_profile__job__division_affiliation__pk=
                           request.user.user_work_profile.job.division_affiliation.pk)
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            search_list = ['document__type_trip', 'document__title', 'person_executor__title',
                           'person_agreement__title', 'person_distributor__title',
                           'person_department_staff__title', 'person_accounting__title',
                           'accommodation', 'order__document_number', 'document__comments',
                           ]
            context = ajax_search(request, self, search_list, ApprovalOficialMemoProcess, query, triger=2)
            return JsonResponse(context, safe=False)
        return super().get(request, *args, **kwargs)
        # if request.headers.get("x-requested-with") == "XMLHttpRequest":
        #     # 1. Берем базовый QuerySet, в котором УЖЕ есть все select_related и права доступа (из get_queryset)
        #     base_qs = self.get_queryset()
        #
        #     # 2. Пустой Q-объект, в который ajax_search допишет условия текстового поиска
        #     query = Q()
        #
        #     search_list = [
        #         'document__type_trip', 'document__title', 'person_executor__title',
        #         'person_agreement__title', 'person_distributor__title',
        #         'person_department_staff__title', 'person_accounting__title',
        #         'accommodation', 'order__document_number', 'document__comments',
        #     ]
        #
        #     # 3. Передаем base_qs вместо ApprovalOficialMemoProcess!
        #     context = ajax_search(request, self, search_list, base_qs, query, triger=2)
        #
        #     return JsonResponse(context, safe=False)
        #
        #     # Обычная загрузка HTML страницы
        # return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Бизнес процесс по служебным поездкам"
        return context


class ApprovalOficialMemoProcessAdd(
    PermissionRequiredMixin, LoginRequiredMixin, CreateView
):
    model = ApprovalOficialMemoProcess
    form_class = ApprovalOficialMemoProcessAddForm
    permission_required = "hrdepartment_app.add_approvaloficialmemoprocess"

    # def get_context_data(self, **kwargs):
    #     global person_agreement_list
    #     content = super(ApprovalOficialMemoProcessAdd, self).get_context_data(**kwargs)
    #     content["form"].fields["document"].queryset = OfficialMemo.objects.filter(
    #         Q(docs__isnull=True) & Q(responsible=self.request.user)
    #     ).exclude(cancellation=True)
    #     business_process = BusinessProcessDirection.objects.filter(
    #         person_executor=self.request.user.user_work_profile.job
    #     )
    #     users_list = (
    #         DataBaseUser.objects.all()
    #         .exclude(username="proxmox")
    #         .exclude(is_active=False)
    #     )
    #     # Для поля Исполнитель, делаем выборку пользователя из БД на основе request
    #     content["form"].fields["person_executor"].queryset = users_list.filter(
    #         pk=self.request.user.pk
    #     )
    #
    #     person_agreement_list = list()
    #     content["form"].fields["person_agreement"].queryset = users_list.filter(
    #         user_work_profile__job__pk__in=person_agreement_list
    #     )
    #     for item in business_process:
    #         if item.person_executor.filter(
    #                 name__contains=self.request.user.user_work_profile.job.name
    #         ):
    #             person_agreement_list = [
    #                 items[0] for items in item.person_agreement.values_list()
    #             ]
    #             content["form"].fields["person_agreement"].queryset = users_list.filter(
    #                 user_work_profile__job__pk__in=person_agreement_list
    #             )
    #     # content['form'].fields['person_distributor'].queryset = users_list.filter(
    #     #     Q(user_work_profile__divisions__type_of_role='1') & Q(user_work_profile__job__right_to_approval=True) &
    #     #     Q(is_superuser=False))
    #     # content['form'].fields['person_department_staff'].queryset = users_list.filter(
    #     #     Q(user_work_profile__divisions__type_of_role='2') & Q(user_work_profile__job__right_to_approval=True) &
    #     #     Q(is_superuser=False))
    #     content[
    #         "title"
    #     ] = f"{PortalProperty.objects.all().last().portal_name} // Добавить бизнес процесс"
    #     return content
    def get_context_data(self, **kwargs):
        content = super().get_context_data(**kwargs)

        # Доступные документы для текущего пользователя
        content["form"].fields["document"].queryset = OfficialMemo.objects.filter(
            Q(docs__isnull=True),
            Q(responsible=self.request.user)
        ).exclude(cancellation=True)

        # Все активные пользователи (кроме тех.учётки)
        users_list = DataBaseUser.objects.exclude(
            username="proxmox"
        ).exclude(is_active=False)

        # Исполнитель — только текущий пользователь
        content["form"].fields["person_executor"].queryset = users_list.filter(
            pk=self.request.user.pk
        )

        # Получаем pk согласующих пользователей напрямую из M2M,
        # для всех процессов, где текущий пользователь — исполнитель
        person_agreement_ids = BusinessProcessRoutes.objects.filter(
            person_executor=self.request.user
        ).values_list(
            "person_agreement__pk", flat=True
        ).distinct()

        content["form"].fields["person_agreement"].queryset = users_list.filter(
            pk__in=person_agreement_ids
        )

        content["title"] = (
            f"{PortalProperty.objects.last().portal_name} // Добавить бизнес процесс"
        )
        return content

    def get_success_url(self):
        return reverse_lazy("hrdepartment_app:bpmemo_list")

    def form_valid(self, form):
        if form.is_valid():
            refresh_form = form.save(commit=False)
            refresh_form.start_date_trip = refresh_form.document.period_from
            refresh_form.end_date_trip = refresh_form.document.period_for
            refresh_form.save()
        return super().form_valid(form)


class ApprovalOficialMemoProcessDetail(
    PermissionRequiredMixin, LoginRequiredMixin, DetailView
):
    model = ApprovalOficialMemoProcess
    form_class = ApprovalOficialMemoProcessUpdateForm
    permission_required = "hrdepartment_app.view_approvaloficialmemoprocess"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super(ApprovalOficialMemoProcessDetail, self).get_context_data(
            object_list=None, **kwargs
        )
        context["title"] = f"Бизнес процесс по служебным поездкам"
        document = self.get_object()
        context["document"] = document.document
        delta = document.document.period_for - document.document.period_from
        context["ending_day"] = ending_day(int(delta.days) + 1)
        context["change_history"] = get_history(self, ApprovalOficialMemoProcess)

        context["without_departure"] = (
            False if document.document.official_memo_type == "3" else True
        )
        context["extension"] = (
            False if document.document.official_memo_type == "2" else True
        )
        return context


class ApprovalOficialMemoProcessUpdate(
    PermissionRequiredMixin, LoginRequiredMixin, UpdateView
):
    model = ApprovalOficialMemoProcess
    form_class = ApprovalOficialMemoProcessUpdateForm
    template_name = "hrdepartment_app/approvaloficialmemoprocess_form_update.html"
    permission_required = "hrdepartment_app.change_approvaloficialmemoprocess"

    def get_queryset(self):
        qs = ApprovalOficialMemoProcess.objects.all().select_related(
            "person_executor",
            "person_agreement",
            "person_distributor",
            "person_department_staff",
            "person_clerk",
            "person_hr",
            "person_accounting",
            "document",
            "order",
        )
        return qs

    def get_context_data(self, **kwargs):
        content = super().get_context_data(**kwargs)

        document = self.get_object()

        # Все активные пользователи (кроме тех. учётки)
        users_list = DataBaseUser.objects.exclude(
            username="proxmox"
        ).exclude(is_active=False)

        # Получаем бизнес-процесс(ы), где исполнитель = текущий исполнитель документа
        business_process_qs = BusinessProcessRoutes.objects.filter(
            person_executor=document.person_executor,
            business_process_type="1",  # раньше было =1
        )

        # Списки согласующих, делопроизводителей, HR
        person_agreement_ids = business_process_qs.values_list(
            "person_agreement__pk", flat=True
        ).distinct()
        person_clerk_ids = business_process_qs.values_list(
            "person_clerk__pk", flat=True
        ).distinct()
        person_accounting_ids = business_process_qs.values_list(
            "person_accounting__pk", flat=True
        )
        person_hr_ids = business_process_qs.values_list(
            "person_hr__pk", flat=True
        ).distinct()
        person_sd_ids = business_process_qs.values_list(
            "person_sd__pk", flat=True
        ).distinct()

        # Документ в контекст
        content["document"] = document.document

        # --- Исполнитель ---
        content["form"].fields["person_executor"].queryset = users_list.filter(
            pk=document.person_executor.pk
        )

        # --- Согласующее лицо ---
        if document.document_not_agreed:
            # Если документ не согласован — фиксируем текущее лицо
            if document.person_agreement:
                content["form"].fields["person_agreement"].queryset = users_list.filter(
                    pk=document.person_agreement.pk
                )
            else:
                content["form"].fields["person_agreement"].queryset = users_list.filter(
                    pk__in=person_agreement_ids
                )
        else:
            # Если текущий пользователь в списке согласующих — даём выбрать только себя
            if self.request.user.pk in person_agreement_ids:
                content["form"].fields["person_agreement"].queryset = users_list.filter(
                    pk=self.request.user.pk
                )
            else:
                content["form"].fields["person_agreement"].queryset = users_list.filter(
                    pk__in=person_agreement_ids
                )

        content["list_agreement"] = list(person_agreement_ids)

        # --- Распределитель ---
        list_distributor = users_list.filter(
            Q(pk__in=person_sd_ids) &
            Q(user_work_profile__job__right_to_approval=True)
        )
        content["form"].fields["person_distributor"].queryset = list_distributor
        content["list_distributor"] = list_distributor

        # --- Сотрудник отдела (HR) ---
        list_department_staff = users_list.filter(
            Q(pk__in=person_hr_ids) &
            Q(user_work_profile__job__right_to_approval=True)
        )
        content["form"].fields["person_department_staff"].queryset = list_department_staff
        content["list_department_staff"] = list_department_staff

        # --- Бухгалтерия ---
        list_accounting = users_list.filter(
            Q(pk__in=person_accounting_ids) &
            Q(user_work_profile__job__right_to_approval=True)
        )
        content["form"].fields["person_accounting"].queryset = list_accounting
        content["list_accounting"] = list_accounting

        # --- Делопроизводитель ---
        list_clerk = users_list.filter(pk__in=person_clerk_ids)
        if document.originals_received:
            if document.person_clerk:
                content["form"].fields["person_clerk"].queryset = users_list.filter(
                    pk=document.person_clerk.pk
                )
            else:
                content["form"].fields["person_clerk"].queryset = list_clerk
        else:
            if self.request.user.pk in person_clerk_ids:
                content["form"].fields["person_clerk"].queryset = users_list.filter(
                    pk=self.request.user.pk
                )
            else:
                content["form"].fields["person_clerk"].queryset = list_clerk
        content["list_clerk"] = list_clerk

        # --- Сотрудник ОК ---
        list_hr = users_list.filter(pk__in=person_hr_ids)
        if document.originals_received:
            if document.person_hr:
                content["form"].fields["person_hr"].queryset = users_list.filter(
                    pk=document.person_hr.pk
                )
            else:
                content["form"].fields["person_hr"].queryset = list_hr
        else:
            if self.request.user.pk in person_hr_ids:
                content["form"].fields["person_hr"].queryset = users_list.filter(
                    pk=self.request.user.pk
                )
            else:
                content["form"].fields["person_hr"].queryset = list_hr
        content["list_hr"] = list_hr

        # Заголовок
        content["title"] = f"{document.document.title}"

        # --- Приказ ---
        if document.document.official_memo_type in ("1", "2"):
            content["form"].fields["order"].queryset = DocumentsOrder.objects.filter(
                document_foundation__pk=document.document.pk
            ).exclude(cancellation=True)
        else:
            content["form"].fields["order"].queryset = DocumentsOrder.objects.none()

        # --- Остальное ---
        delta = document.document.period_for - document.document.period_from
        content["ending_day"] = ending_day(delta.days + 1)
        content["change_history"] = get_history(self, ApprovalOficialMemoProcess)
        content["without_departure"] = document.document.official_memo_type != "3"
        content["extension"] = document.document.official_memo_type != "2"

        return content

    def form_valid(self, form):
        def person_finder(object_item, item, instanse_obj):
            person_list = [
                "Исполнитель",
                "Согласующее лицо",
                "Сотрудник НО",
                "Сотрудник ОК",
                "Сотрудник Бухгалтерии",
                "Делопроизводитель",
            ]
            try:
                field = object_item._meta.get_field(item)
                if field.verbose_name in person_list:
                    if instanse_obj.get(item):
                        return DataBaseUser.objects.get(pk=instanse_obj[item])
                    else:
                        return "Пустое значение"
            except (FieldDoesNotExist, DataBaseUser.DoesNotExist, TypeError, ValueError):
                pass

            val = instanse_obj.get(item)
            if val is True:
                return "Да"
            elif val is False:
                return "Нет"
            else:
                return val

        if form.is_valid():
            object_item = self.get_object()
            # в old_instance сохраняем старые значения записи
            old_instance = object_item.__dict__.copy()

            # Сохраняем данные о бронировании ДО сохранения формы
            old_apartment_booking = None
            if hasattr(object_item, 'apartment_booking') and object_item.apartment_booking:
                old_apartment_booking = object_item.apartment_booking

            if object_item.document.official_memo_type == "2":
                refresh_form = form.save(commit=False)
                refresh_form.hr_accepted = object_item.hr_accepted
                refresh_form.person_accounting = object_item.person_accounting
                refresh_form.accepted_accounting = object_item.accepted_accounting
                refresh_form.date_receipt_original = object_item.date_receipt_original
                refresh_form.submitted_for_signature = (
                    object_item.submitted_for_signature
                )
                refresh_form.date_transfer_hr = object_item.date_transfer_hr
                refresh_form.number_business_trip_days = (
                    object_item.number_business_trip_days
                )
                refresh_form.number_flight_days = object_item.number_flight_days
                refresh_form.person_hr = object_item.person_hr
                refresh_form.start_date_trip = object_item.start_date_trip
                refresh_form.end_date_trip = object_item.end_date_trip
                refresh_form.date_transfer_accounting = (
                    object_item.date_transfer_accounting
                )
                refresh_form.prepaid_expense_summ = object_item.prepaid_expense_summ
                refresh_form.save()
            else:
                form.save()

            # Получаем обновленный экземпляр
            new_instance = self.get_object()
            accommodation = form.cleaned_data.get("accommodation")
            apartment = form.cleaned_data.get("apartment")
            document = new_instance.document

            # Логика управления бронированиями
            if accommodation == "1" and apartment and document.period_from and document.period_for:
                # Всегда создаем или обновляем бронирование
                ApartmentBooking.objects.update_or_create(
                    process=new_instance,
                    defaults={
                        'apartment': apartment,
                        'date_start': document.period_from,
                        'date_end': document.period_for,
                        'is_active': True
                    }
                )
            else:
                # Освобождаем, если тип жилья сменился на гостиницу
                if hasattr(new_instance, 'apartment_booking') and new_instance.apartment_booking:
                    new_instance.apartment_booking.is_active = False
                    new_instance.apartment_booking.save()

            object_item = self.get_object()
            """
            Если проверено отделом бухгалтерией и документооборот завершен, то выбираем все продления и также 
            закрываем их.
            """
            if object_item.accepted_accounting:
                doc_list = object_item.document.extension.all()
                for item in doc_list:
                    try:
                        approval_process_item = ApprovalOficialMemoProcess.objects.get(
                            document=item
                        )
                        approval_process_item.hr_accepted = object_item.hr_accepted
                        approval_process_item.person_accounting = (
                            object_item.person_accounting
                        )
                        approval_process_item.accepted_accounting = (
                            object_item.accepted_accounting
                        )
                        approval_process_item.date_receipt_original = (
                            object_item.date_receipt_original
                        )
                        approval_process_item.submitted_for_signature = (
                            object_item.submitted_for_signature
                        )
                        approval_process_item.date_transfer_hr = (
                            object_item.date_transfer_hr
                        )
                        approval_process_item.number_business_trip_days = (
                            object_item.number_business_trip_days
                        )
                        approval_process_item.number_flight_days = (
                            object_item.number_flight_days
                        )
                        approval_process_item.person_hr = object_item.person_hr
                        approval_process_item.start_date_trip = item.period_from
                        approval_process_item.end_date_trip = object_item.end_date_trip
                        approval_process_item.date_transfer_accounting = (
                            object_item.date_transfer_accounting
                        )
                        approval_process_item.prepaid_expense_summ = (
                            object_item.prepaid_expense_summ
                        )
                        document = approval_process_item.document
                        document.comments = "Документооборот завершен"
                        document.save()
                        approval_process_item.save()
                    except Exception as _ex:
                        logger.warning(f"{_ex}: Документ - {object_item}")
            # в new_instance сохраняем новые значения записи
            new_instance = object_item.__dict__
            changed = False
            # создаем генератор списка
            diffkeys = [
                k for k in old_instance
                if not k.startswith("_") and old_instance.get(k) != new_instance.get(k)
            ]
            message = "<b>Запись внесена автоматически!</b> <u>Внесены изменения</u>:\n"
            for k in diffkeys:
                try:
                    field = object_item._meta.get_field(k)
                except FieldDoesNotExist:
                    continue
                message += f"{field.verbose_name}: <strike>{person_finder(object_item, k, old_instance)}</strike> -> {person_finder(object_item, k, new_instance)}\n"
                changed = True
            if changed:
                object_item.history_change.create(
                    author=self.request.user, body=message
                )

            return HttpResponseRedirect(reverse("hrdepartment_app:bpmemo_list"))
        else:
            logger.info(f"{form.errors}")

    # Проверяем изменения параметров
    def post(self, request, *args, **kwargs):
        """
        Обрабатываем POST запрос. Получаем данные передаваемые в форме. Внутренние переменные:
        data - Дата приказа; number - Номер приказа; accommodation - место проживания; change_status - статус изменения
        документа, 0 - если данные документа не менялись, и 1 - если данные были изменены, document - ссылка на
        служебную записку.

        :param request:
        :param args:
        :param kwargs:
        :return:
        """
        order = request.POST.get("order")
        accommodation = request.POST.get("accommodation")
        apartment = request.POST.get("apartment")
        change_status = 0
        document = OfficialMemo.objects.get(pk=self.get_object().document.pk)
        if document.order != order:
            # Если добавлен или изменен приказ, сохраняем его в документ Служебной записки
            if order != "":
                document.order = DocumentsOrder.objects.get(pk=order)
                change_status = 1

        if document.accommodation != accommodation:
            # Если добавлено или изменено место проживания, сохраняем его в документ Служебной записки
            if accommodation:
                document.accommodation = accommodation
                change_status = 1

        if change_status > 0:
            if document.cancellation:
                document.comments = "Документ отменен"
            document.save()
        # Обработка отмены процесса
        if request.POST.get("cancellation") == "on":
            instance = self.get_object()
            if hasattr(instance, 'apartment_booking') and instance.apartment_booking:
                instance.apartment_booking.is_active = False
                instance.apartment_booking.save()
        return super().post(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        """Обрабатывает GET-запрос страницы редактирования процесса согласования.

        При наличии GET-параметра 'send' выполняет отправку почтового уведомления:
            - send=0: повторное уведомление командируемому сотруднику (trigger=1).
            - send=1: письмо исполнителю/инициатору процесса (trigger=2).
        После отправки уведомления формирует всплывающее уведомление (через Django messages)
        и выполняет перенаправление на чистый URL формы во избежание повторной отправки
        писем при перезагрузке страницы в браузере (F5).

        Args:
            request (HttpRequest): Объект HTTP-запроса.
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы (содержит pk процесса).

        Returns:
            HttpResponse: Отрендеренная страница формы либо перенаправление (redirect).
        """
        send_action = request.GET.get("send")
        if send_action in ("0", "1", "2"):
            obj_item = self.get_object()
            if not obj_item.process_accepted:
                messages.warning(
                    request,
                    "Невозможно отправить уведомление: приказ по служебной поездке еще не издан."
                )
                return redirect("hrdepartment_app:bpmemo_update", obj_item.pk)

            if send_action == "0":
                success, info = obj_item.send_mail(title="Повторное уведомление", trigger=1, force=True)
                action_name = "Повторное уведомление"
            else:
                if send_action == "2":
                    success, info = obj_item.send_mail(title="Письмо на общую почту", trigger=3, force=True)
                    action_name = "Письмо на общую почту"
                else:
                    success, info = obj_item.send_mail(title="Письмо исполнителю", trigger=2, force=True)
                    action_name = "Письмо исполнителю"

            if success:
                messages.success(
                    request,
                    f"{action_name} успешно отправлено на адрес {info}!"
                )
            else:
                messages.error(
                    request,
                    f"Ошибка при отправке ({action_name}): {info}"
                )
            return redirect("hrdepartment_app:bpmemo_update", obj_item.pk)

        return super().get(request, *args, **kwargs)

    def get_success_url(self):
        return reverse_lazy("hrdepartment_app:bpmemo_list")


class ApprovalOficialMemoProcessCancel(LoginRequiredMixin, UpdateView):
    model = ApprovalOficialMemoProcess
    form_class = ApprovalOficialMemoProcessChangeForm
    template_name = "hrdepartment_app/approvaloficialmemoprocess_form_cancel.html"

    def form_valid(self, form):
        if form.is_valid():
            form.save()
            obj_item = self.get_object()

            # === ДОБАВЛЕННЫЙ БЛОК: Освобождение квартиры ===
            # Проверяем, есть ли у процесса активное бронирование квартиры
            if hasattr(obj_item, 'apartment_booking') and obj_item.apartment_booking:
                obj_item.apartment_booking.is_active = False
                obj_item.apartment_booking.save()
            # ================================================

            official_memo = obj_item.document
            order = obj_item.order
            try:
                if official_memo:
                    OfficialMemo.objects.filter(pk=official_memo.pk).update(
                        cancellation=True,
                        reason_cancellation=obj_item.reason_cancellation,
                        comments="Документ отменен",
                    )
                if order:
                    DocumentsOrder.objects.filter(pk=order.pk).update(
                        cancellation=True,
                        reason_cancellation=obj_item.reason_cancellation,
                    )
            except Exception as _ex:
                logger.error(f"Ошибка при отмене БП {_ex}")

        return super().form_valid(form)


class ApprovalOficialMemoProcessReportList(LoginRequiredMixin, ListView):
    """
    Контроль закрытых служебных поездок
    """

    model = ApprovalOficialMemoProcess
    template_name = "hrdepartment_app/approvaloficialmemoprocess_report_list.html"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        current_month = self.request.GET.get("report_month")
        current_year = self.request.GET.get("report_year")
        if current_month and current_year:
            request.session["current_month"] = int(current_month)
            request.session["current_year"] = int(current_year)
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            # if self.request.user.is_superuser:
            #     reportcard_list = ReportCard.objects.all()
            # else:
            #     reportcard_list = ReportCard.objects.filter(employee=self.request.user).select_related('employee')
            if request.session["current_month"] and request.session["current_year"]:
                start_date = date(
                    year=int(request.session["current_year"]),
                    month=int(request.session["current_month"]),
                    day=1,
                )
                end_date = start_date + relativedelta(day=31)
                search_interval = list(
                    rrule.rrule(rrule.DAILY, dtstart=start_date, until=end_date)
                )

                if (
                        request.user.is_superuser
                        or request.user.user_work_profile.job.division_affiliation.pk == 1
                ):
                    reportcard_list = (
                        ApprovalOficialMemoProcess.objects.filter(
                            Q(document__period_for__in=search_interval)
                        )
                        .exclude(
                            document__comments__in=[
                                "Документооборот завершен",
                                "Передано в ОК",
                                "Передано в бухгалтерию",
                            ]
                        )
                        .exclude(document__official_memo_type__in=["2", "3"])
                        .exclude(cancellation=True)
                        .order_by("document__period_for")
                        .reverse()
                    )
                else:
                    reportcard_list = (
                        ApprovalOficialMemoProcess.objects.filter(
                            Q(document__period_for__in=search_interval)
                            & Q(
                                person_executor__user_work_profile__job__division_affiliation__pk=request.user.user_work_profile.job.division_affiliation.pk
                            )
                        )
                        .exclude(
                            document__comments__in=[
                                "Документооборот завершен",
                                "Передано в ОК",
                                "Передано в бухгалтерию",
                            ]
                        )
                        .exclude(document__official_memo_type__in=["2", "3"])
                        .exclude(cancellation=True)
                        .order_by("document__period_for")
                        .reverse()
                    )

            else:
                start_date = date(
                    year=datetime.today().year,
                    month=datetime.today().month,
                    day=1,
                )
                end_date = start_date + relativedelta(day=31)
                search_interval = list(
                    rrule.rrule(rrule.DAILY, dtstart=start_date, until=end_date)
                )
                if (
                        request.user.is_superuser
                        or request.user.user_work_profile.job.division_affiliation == 1
                ):
                    reportcard_list = (
                        ApprovalOficialMemoProcess.objects.filter(
                            Q(document__period_for__in=search_interval)
                        )
                        .exclude(
                            document__comments__in=[
                                "Документооборот завершен",
                                "Передано в ОК",
                                "Передано в бухгалтерию",
                            ]
                        )
                        .exclude(document__official_memo_type__in=["2", "3"])
                        .exclude(cancellation=True)
                        .order_by("document__period_for")
                        .reverse()
                    )
                else:
                    reportcard_list = (
                        ApprovalOficialMemoProcess.objects.filter(
                            Q(document__period_for__in=search_interval)
                            & Q(
                                person_executor__user_work_profile__job__division_affiliation__pk=request.user.user_work_profile.job.division_affiliation.pk
                            )
                        )
                        .exclude(
                            document__comments__in=[
                                "Документооборот завершен",
                                "Передано в ОК",
                                "Передано в бухгалтерию",
                            ]
                        )
                        .exclude(document__official_memo_type__in=["2", "3"])
                        .exclude(cancellation=True)
                        .order_by("document__period_for")
                        .reverse()
                    )
            data = [reportcard_item.get_data() for reportcard_item in reportcard_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        month_dict, year_dict = get_year_interval(2020)
        context["year_dict"] = year_dict
        context["month_dict"] = month_dict
        context["current_year"] = self.request.session["current_year"]
        context["current_month"] = str(self.request.session["current_month"])
        context["title"] = f"Бизнес процессы списком"
        return context


class ExpenseReportView(ReportAccessMixin, LoginRequiredMixin, TemplateView):
    """Отображает аналитический отчет по командировочным расходам сотрудников."""
    report_code = 'expense_report'
    template_name = 'hrdepartment_app/expense_report.html'

    def _populate_filter_context(self, context, year, month, job_type, employee_id):
        years_unique = set(ApprovalOficialMemoProcess.objects.filter(
            document__period_from__isnull=False
        ).values_list('document__period_from__year', flat=True).distinct())
        if datetime.now().year not in years_unique:
            years_unique.add(datetime.now().year)
        context['years'] = sorted(years_unique, reverse=True)

        context['months'] = [
            (1, 'Январь'), (2, 'Февраль'), (3, 'Март'), (4, 'Апрель'),
            (5, 'Май'), (6, 'Июнь'), (7, 'Июль'), (8, 'Август'),
            (9, 'Сентябрь'), (10, 'Октябрь'), (11, 'Ноябрь'), (12, 'Декабрь')
        ]

        context['job_types'] = [
            ('0', 'Общий состав'),
            ('1', 'Летный состав'),
            ('2', 'Инженерный состав'),
            ('3', 'Транспортный отдел')
        ]

        employees_qs = ApprovalOficialMemoProcess.objects.filter(
            document__official_memo_type__in=['1', '3'],
            document__person__isnull=False
        ).values(
            'document__person__id',
            'document__person__last_name',
            'document__person__first_name',
            'document__person__surname'
        ).distinct().order_by('document__person__last_name', 'document__person__first_name')

        employees_list = []
        seen_emp_ids = set()
        for emp in employees_qs:
            eid = emp['document__person__id']
            if eid not in seen_emp_ids:
                seen_emp_ids.add(eid)
                fn = f"{emp['document__person__last_name'] or ''} {emp['document__person__first_name'] or ''} {emp['document__person__surname'] or ''}".strip()
                employees_list.append({
                    'id': eid,
                    'document__person__id': eid,
                    'employee_full_name': fn,
                    'name': fn
                })
        context['employees'] = employees_list
        context['selected_year'] = str(year) if year else ''
        context['selected_month'] = str(month) if month else ''
        context['selected_job_type'] = str(job_type) if job_type else ''
        context['selected_employee'] = str(employee_id) if employee_id else ''

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = 'Отчет по затратам на командировки'

        year = self.request.GET.get('year', datetime.now().year)
        month = self.request.GET.get('month', None)
        job_type = self.request.GET.get('job_type', None)
        employee_id = self.request.GET.get('employee_id', None)

        is_submitted = (
            self.request.GET.get('run') == '1'
            or any(self.request.GET.get(k) for k in ('year', 'month', 'job_type', 'employee_id'))
        )
        context['is_submitted'] = is_submitted
        if not is_submitted:
            self._populate_filter_context(context, year, month, job_type, employee_id)
            return context

        # Получаем данные из базы
        queryset = ApprovalOficialMemoProcess.objects.get_expense_report_data()
        queryset = queryset.filter(document__official_memo_type__in=['1', '3'])

        # Применяем фильтры
        if year:
            queryset = queryset.filter(document__period_from__year=year)

        if month:
            queryset = queryset.filter(document__period_from__month=month)

        if job_type:
            queryset = queryset.filter(
                document__person__user_work_profile__job__type_of_job=job_type
            )

        if employee_id:
            queryset = queryset.filter(document__person__id=employee_id)

        # Преобразуем в DataFrame
        df = pd.DataFrame(list(queryset))

        if df.empty:
            context['no_data'] = True
            context['total_records'] = 0
            context['total_amount'] = 0.0
            context['total_sum'] = 0.0
            context['total_employees'] = 0
            context['report_data'] = []
            context['report_by_month_job_list'] = []
            context['report_by_employee_list'] = []
            context['report_by_division_list'] = []
            context['chart_by_job_type'] = []
            context['chart_by_month'] = []
            context['expense_totals_by_article'] = {'daily': 0.0, 'travel': 0.0, 'accommodation': 0.0, 'other': 0.0}
        else:
            # Преобразуем даты
            df['document__period_from'] = pd.to_datetime(df['document__period_from'])
            df['document__period_for'] = pd.to_datetime(df['document__period_for'])

            # Создаем столбец с месяцем и годом
            df['Месяц'] = df['document__period_from'].dt.to_period('M')

            # Список колонок для конвертации
            numeric_columns = ['daily_allowance', 'travel_expense', 'accommodation_expense', 'other_expense',
                               'prepaid_expense_summ']

            # Конвертируем каждую колонку в числовой формат
            for col in numeric_columns:
                df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0)

            expense_cols = ['daily_allowance', 'travel_expense', 'accommodation_expense', 'other_expense']
            if int(year) > 2025:
                df['prepaid_expense_summ'] = df[expense_cols].sum(axis=1)

            # Создаем полное имя сотрудника
            df['ФИО'] = (
                    df['document__person__last_name'].fillna('') + ' ' +
                    df['document__person__first_name'].fillna('') + ' ' +
                    df['document__person__surname'].fillna('')
            ).str.strip()

            # Создаем отображение типа должности
            job_type_display = {
                '0': 'Общий состав',
                '1': 'Летный состав',
                '2': 'Инженерный состав',
                '3': 'Транспортный отдел'
            }
            df['Тип'] = df['document__person__user_work_profile__job__type_of_job'].map(job_type_display).fillna('—')

            # ==================== ОТЧЕТ 1: СВОДКА ПО МЕСЯЦАМ И ТИПАМ ДОЛЖНОСТЕЙ ====================
            report_by_month_job = df.groupby(['Месяц', 'Тип']).agg({
                'daily_allowance': 'sum',
                'travel_expense': 'sum',
                'accommodation_expense': 'sum',
                'other_expense': 'sum',
            }).round(2)

            report_by_month_job['total_expense'] = report_by_month_job[expense_cols].sum(axis=1)
            report_by_month_job = report_by_month_job.round(2)

            report_by_month_job.columns = [
                'Суточные', 'Проезд', 'Проживание', 'Прочие', 'Итого'
            ]

            report_by_month_job = report_by_month_job.reset_index()
            report_by_month_job['Месяц'] = report_by_month_job['Месяц'].astype(str)

            # Добавляем итоговую строку
            columns_to_sum = ['Суточные', 'Проезд', 'Проживание', 'Прочие', 'Итого']
            total_row = report_by_month_job[columns_to_sum].sum()

            total_row['Месяц'] = 'ИТОГО'
            total_row['Тип'] = 'Все категории'
            report_by_month_job = pd.concat([report_by_month_job, pd.DataFrame([total_row])], ignore_index=True)

            # ==================== ОТЧЕТ 2: ДЕТАЛИЗАЦИЯ ПО СОТРУДНИКАМ ====================
            report_by_employee = df.groupby([
                'Тип',
                'ФИО',
                'document__person__service_number',
                'document__person__user_work_profile__job__name'
            ]).agg({
                'daily_allowance': 'sum',
                'travel_expense': 'sum',
                'accommodation_expense': 'sum',
                'other_expense': 'sum',
                'prepaid_expense_summ': 'sum',
                'id': 'count'
            }).round(2)

            report_by_employee.columns = [
                'Суточные', 'Проезд', 'Проживание', 'Прочие', 'Итого', 'Количество поездок'
            ]

            report_by_employee = report_by_employee.reset_index()
            report_by_employee.columns = ['Тип', 'ФИО', 'Табельный номер', 'Должность', 'Суточные', 'Проезд',
                                          'Проживание', 'Прочие', 'Итого', 'Количество поездок']
            # Сортируем по типу должности и итоговой сумме
            report_by_employee = report_by_employee.sort_values(
                ['Тип', 'Итого'],
                ascending=[True, False]
            )

            # ==================== ОТЧЕТ 3: ПОДРОБНАЯ ТАБЛИЦА ВСЕХ ЗАПИСЕЙ ====================
            for col in ['document__official_memo_type', 'document__person__service_number',
                        'document__person__user_work_profile__job__name', 'Тип']:
                if col not in df.columns:
                    df[col] = None

            detailed_report = df[[
                'Месяц',
                'ФИО',
                'document__person__service_number',
                'document__person__user_work_profile__job__name',
                'Тип',
                'document__period_from',
                'document__period_for',
                'daily_allowance',
                'travel_expense',
                'accommodation_expense',
                'other_expense',
                'prepaid_expense_summ',
                'document__official_memo_type'
            ]].copy()

            # Сортируем по месяцу и сотруднику
            detailed_report = detailed_report.sort_values(['Месяц', 'ФИО'])

            # ==================== ФОРМИРОВАНИЕ КОНТЕКСТА ====================
            total_sum = float(df['prepaid_expense_summ'].sum())
            context['total_records'] = len(df)
            context['total_amount'] = total_sum
            context['total_sum'] = total_sum
            context['total_employees'] = int(df['document__person__id'].nunique())

            # Структурированные списки словарей для шаблона
            month_job_list = []
            for _, row in report_by_month_job.iterrows():
                month_job_list.append({
                    'month': str(row['Месяц']),
                    'job_type': str(row['Тип']),
                    'daily_allowance': float(row['Суточные']),
                    'travel_expense': float(row['Проезд']),
                    'accommodation_expense': float(row['Проживание']),
                    'other_expense': float(row['Прочие']),
                    'total_cost': float(row['Итого']),
                })
            context['report_by_month_job_list'] = month_job_list

            # ==================== ГРУППИРОВКИ ДЛЯ ГРАФИКОВ ====================
            # 1) По принадлежности (категории состава)
            df['ИтогоСтрока'] = df[expense_cols].sum(axis=1) if int(year) > 2025 else df['prepaid_expense_summ']
            by_jt = df.groupby('Тип').agg(
                trips_count=('id', 'count'),
                daily_allowance=('daily_allowance', 'sum'),
                travel_expense=('travel_expense', 'sum'),
                accommodation_expense=('accommodation_expense', 'sum'),
                other_expense=('other_expense', 'sum'),
                total_cost=('ИтогоСтрока', 'sum'),
            ).round(2).reset_index().sort_values('total_cost', ascending=False)
            context['chart_by_job_type'] = [
                {
                    'job_type': str(r['Тип']),
                    'trips_count': int(r['trips_count']),
                    'daily_allowance': float(r['daily_allowance']),
                    'travel_expense': float(r['travel_expense']),
                    'accommodation_expense': float(r['accommodation_expense']),
                    'other_expense': float(r['other_expense']),
                    'total_cost': float(r['total_cost']),
                }
                for _, r in by_jt.iterrows()
            ]

            # 2) По месяцам в разрезе статей
            by_m = df.groupby('Месяц').agg(
                trips_count=('id', 'count'),
                daily_allowance=('daily_allowance', 'sum'),
                travel_expense=('travel_expense', 'sum'),
                accommodation_expense=('accommodation_expense', 'sum'),
                other_expense=('other_expense', 'sum'),
                total_cost=('ИтогоСтрока', 'sum'),
            ).round(2).reset_index()
            by_m['Месяц'] = by_m['Месяц'].astype(str)
            by_m = by_m.sort_values('Месяц')
            context['chart_by_month'] = [
                {
                    'month': str(r['Месяц']),
                    'trips_count': int(r['trips_count']),
                    'daily_allowance': float(r['daily_allowance']),
                    'travel_expense': float(r['travel_expense']),
                    'accommodation_expense': float(r['accommodation_expense']),
                    'other_expense': float(r['other_expense']),
                    'total_cost': float(r['total_cost']),
                }
                for _, r in by_m.iterrows()
            ]

            context['expense_totals_by_article'] = {
                'daily': float(round(df['daily_allowance'].sum(), 2)),
                'travel': float(round(df['travel_expense'].sum(), 2)),
                'accommodation': float(round(df['accommodation_expense'].sum(), 2)),
                'other': float(round(df['other_expense'].sum(), 2)),
            }

            # 3) По структурным подразделениям (иерархия тарификации tariff_group_code / code)
            for c_name in [
                'document__person__user_work_profile__divisions__name',
                'document__person__user_work_profile__divisions__code',
                'document__person__user_work_profile__divisions__tariff_group_code',
            ]:
                if c_name not in df.columns:
                    df[c_name] = None

            df['Подразделение'] = df['document__person__user_work_profile__divisions__name'].fillna('Без подразделения')
            t_code = df['document__person__user_work_profile__divisions__tariff_group_code'].fillna('').astype(str).str.strip()
            d_code = df['document__person__user_work_profile__divisions__code'].fillna('').astype(str).str.strip()
            df['КодПодразделения'] = t_code.where(t_code != '', d_code)

            by_div = df.groupby(['КодПодразделения', 'Подразделение']).agg(
                trips_count=('id', 'count'),
                employees_count=('document__person__id', 'nunique'),
                daily_allowance=('daily_allowance', 'sum'),
                travel_expense=('travel_expense', 'sum'),
                accommodation_expense=('accommodation_expense', 'sum'),
                other_expense=('other_expense', 'sum'),
                total_cost=('ИтогоСтрока', 'sum'),
            ).round(2).reset_index()

            def _div_sort_key(code_str: str, name_str: str):
                parts = []
                for p in str(code_str or '').split('.'):
                    p = p.strip()
                    if p.isdigit():
                        parts.append((0, int(p), ''))
                    elif p:
                        parts.append((1, 0, p))
                if not parts:
                    parts.append((2, 999999, str(name_str)))
                return (parts, str(name_str))

            div_list = [
                {
                    'division_code': str(r['КодПодразделения']),
                    'division_name': str(r['Подразделение']),
                    'trips_count': int(r['trips_count']),
                    'employees_count': int(r['employees_count']),
                    'daily_allowance': float(r['daily_allowance']),
                    'travel_expense': float(r['travel_expense']),
                    'accommodation_expense': float(r['accommodation_expense']),
                    'other_expense': float(r['other_expense']),
                    'total_cost': float(r['total_cost']),
                }
                for _, r in by_div.iterrows()
            ]
            div_list.sort(key=lambda x: _div_sort_key(x['division_code'], x['division_name']))
            context['report_by_division_list'] = div_list

            employee_report_list = []
            for _, row in report_by_employee.iterrows():
                employee_report_list.append({
                    'job_type': str(row['Тип']),
                    'fio': str(row['ФИО']),
                    'service_number': str(row['Табельный номер']) if pd.notna(row['Табельный номер']) else '—',
                    'job_name': str(row['Должность']) if pd.notna(row['Должность']) else '—',
                    'trips_count': int(row['Количество поездок']),
                    'daily_allowance': float(row['Суточные']),
                    'travel_expense': float(row['Проезд']),
                    'accommodation_expense': float(row['Проживание']),
                    'other_expense': float(row['Прочие']),
                    'total_cost': float(row['Итого']),
                })
            context['report_by_employee_list'] = employee_report_list

            detailed_list = []
            for _, row in detailed_report.iterrows():
                p_from = row['document__period_from']
                p_for = row['document__period_for']
                memo_type = row.get('document__official_memo_type', '')
                memo_type_name = 'Командировка' if str(memo_type) == '1' else 'Служебная поездка'
                detailed_list.append({
                    'month': str(row['Месяц']),
                    'employee_name': str(row['ФИО']),
                    'service_number': str(row['document__person__service_number']) if pd.notna(
                        row['document__person__service_number']) else '—',
                    'job_name': str(row['document__person__user_work_profile__job__name']) if pd.notna(
                        row['document__person__user_work_profile__job__name']) else '—',
                    'job_type': str(row['Тип']) if pd.notna(row['Тип']) else memo_type_name,
                    'date_start': p_from.strftime('%d.%m.%Y') if pd.notna(p_from) else '—',
                    'date_end': p_for.strftime('%d.%m.%Y') if pd.notna(p_for) else '—',
                    'daily_allowance': float(row['daily_allowance']),
                    'travel_expense': float(row['travel_expense']),
                    'accommodation_expense': float(row['accommodation_expense']),
                    'other_expense': float(row['other_expense']),
                    'total_cost': float(row['prepaid_expense_summ']),
                })
            context['report_data'] = detailed_list

        self._populate_filter_context(context, year, month, job_type, employee_id)
        return context


class ExportExpenseReportView(ReportAccessMixin, LoginRequiredMixin, View):
    """View для экспорта отчета в Excel"""

    report_code = 'expense_report'
    report_action = 'export'

    def get(self, request, *args, **kwargs):
        # Получаем параметры фильтрации (те же что и в основном view)
        year = request.GET.get('year', datetime.now().year)
        month = request.GET.get('month', None)
        job_type = request.GET.get('job_type', None)
        employee_id = request.GET.get('employee_id', None)

        # Получаем данные из базы
        queryset = ApprovalOficialMemoProcess.objects.get_expense_report_data()
        queryset = queryset.filter(document__official_memo_type__in=['1', '3'])
        # Применяем фильтры
        if year:
            queryset = queryset.filter(document__period_from__year=year)
        if month:
            queryset = queryset.filter(document__period_from__month=month)
        if job_type:
            queryset = queryset.filter(
                document__person__user_work_profile__job__type_of_job=job_type
            )
        if employee_id:
            queryset = queryset.filter(document__person__id=employee_id)

        # Преобразуем в DataFrame
        df = pd.DataFrame(list(queryset))

        if df.empty:
            return HttpResponse("Нет данных для экспорта", content_type='text/plain')

        # Преобразуем даты
        df['document__period_from'] = pd.to_datetime(df['document__period_from'])
        df['document__period_for'] = pd.to_datetime(df['document__period_for'])

        # Создаем столбец с месяцем
        df['Месяц'] = df['document__period_from'].dt.to_period('M').astype(str)

        # Конвертируем числовые колонки
        numeric_columns = ['daily_allowance', 'travel_expense', 'accommodation_expense',
                           'other_expense', 'prepaid_expense_summ']
        for col in numeric_columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')

        expense_cols = ['daily_allowance', 'travel_expense', 'accommodation_expense', 'other_expense']
        if int(year) > 2025:
            df['prepaid_expense_summ'] = df[expense_cols].sum(axis=1)

        # Создаем полное имя
        df['ФИО'] = (
                df['document__person__last_name'] + ' ' +
                df['document__person__first_name'] + ' ' +
                df['document__person__surname']
        )

        # Тип должности
        job_type_display = {
            '0': 'Общий состав',
            '1': 'Летный состав',
            '2': 'Инженерный состав',
            '3': 'Транспортный отдел'
        }
        df['Тип должности'] = df['document__person__user_work_profile__job__type_of_job'].map(job_type_display)

        # Создаем детальный отчет
        detailed_report = df[[
            'Месяц', 'ФИО', 'document__person__service_number',
            'document__person__user_work_profile__job__name', 'Тип должности',
            'document__period_from', 'document__period_for',
            'daily_allowance', 'travel_expense', 'accommodation_expense',
            'other_expense', 'prepaid_expense_summ'
        ]].copy()

        detailed_report.columns = [
            'Месяц', 'Сотрудник', 'Табельный номер', 'Должность', 'Тип должности',
            'Дата начала', 'Дата окончания', 'Суточные', 'Проезд', 'Проживание',
            'Прочие', 'Итого'
        ]

        # === ГЕНЕРАЦИЯ EXCEL ===
        wb = Workbook()
        ws = wb.active
        ws.title = "Отчет"

        # Стили
        bold_font = Font(bold=True)
        thin_border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )

        # Заголовки
        ws['A1'] = 'Месяц/год'
        ws['B1'] = 'Подразделение'
        ws['C1'] = 'Сумма'
        ws['A1'].font = bold_font
        ws['B1'].font = bold_font
        ws['C1'].font = bold_font

        row = 2
        total_all = 0

        departments = {
            'Летный состав': 'Летный состав',
            'Инженерный состав': 'Технический состав',
            'Общий состав': 'Общий состав',
            'Транспортный отдел': 'Транспортный отдел'
        }

        rows_per_month = len(departments) * 6

        for month_val in sorted(detailed_report['Месяц'].unique()):
            month_data = detailed_report[detailed_report['Месяц'] == month_val]

            start_row = row
            end_row = row + rows_per_month - 1
            ws.merge_cells(f'A{start_row}:A{end_row}')
            ws[f'A{start_row}'] = month_val
            ws[f'A{start_row}'].font = Font(bold=True)

            month_total = 0

            for dept_key, dept_name in departments.items():
                dept_rows = month_data[month_data['Тип должности'] == dept_key]

                ws[f'B{row}'] = dept_name
                ws[f'B{row}'].font = Font(bold=True)
                row += 1

                if not dept_rows.empty:
                    travel = dept_rows['Проезд'].sum()
                    daily = dept_rows['Суточные'].sum()
                    accommodation = dept_rows['Проживание'].sum()
                    other = dept_rows['Прочие'].sum()
                    subtotal = dept_rows['Итого'].sum()
                else:
                    travel = daily = accommodation = other = subtotal = 0

                expenses = [
                    ('Проезд', travel),
                    ('Суточные', daily),
                    ('Проживание', accommodation),
                    ('Прочее', other)
                ]

                for exp_name, exp_value in expenses:
                    ws[f'B{row}'] = exp_name
                    ws[f'B{row}'].alignment = Alignment(horizontal='right')
                    ws[f'C{row}'] = exp_value if exp_value != 0 else '-'
                    row += 1

                ws[f'B{row}'] = 'Итого'
                ws[f'B{row}'].font = Font(bold=True)
                ws[f'C{row}'] = subtotal if subtotal != 0 else '-'
                ws[f'C{row}'].font = Font(bold=True)

                month_total += subtotal
                row += 1

            total_all += month_total

        # ВСЕГО
        ws[f'A{row}'] = 'ВСЕГО'
        ws[f'A{row}'].font = Font(bold=True)
        ws[f'C{row}'] = total_all
        ws[f'C{row}'].font = Font(bold=True, size=12)

        # Границы
        for cell in ws['A1':f'C{row}']:
            for c in cell:
                c.border = thin_border

        # Ширина колонок
        ws.column_dimensions['A'].width = 15
        ws.column_dimensions['B'].width = 35
        ws.column_dimensions['C'].width = 15

        # Сохраняем в буфер
        buffer = BytesIO()
        wb.save(buffer)
        buffer.seek(0)

        # Создаем HTTP ответ с файлом
        response = HttpResponse(
            buffer.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )

        # Заголовок для скачивания
        filename = f'отчет_расходы_{year}_{month or "все"}.xlsx'
        response['Content-Disposition'] = f'attachment; filename="{filename}"'

        return response


class PurposeList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    model = Purpose
    permission_required = "hrdepartment_app.view_purpose"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            purpose_list = Purpose.objects.all()
            data = [purpose_item.get_data() for purpose_item in purpose_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Цели служебных поездок"
        return context


class PurposeAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    model = Purpose
    form_class = PurposeAddForm
    permission_required = "hrdepartment_app.add_purpose"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Добавить цель СП"
        return context


class PurposeUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    model = Purpose
    form_class = PurposeUpdateForm
    permission_required = "hrdepartment_app.change_purpose"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context


class BusinessProcessDirectionList(
    PermissionRequiredMixin, LoginRequiredMixin, ListView
):
    model = BusinessProcessDirection
    permission_required = "hrdepartment_app.view_businessprocessdirection"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Направление бизнес-процессов"
        return context


class BusinessProcessDirectionAdd(
    PermissionRequiredMixin, LoginRequiredMixin, CreateView
):
    model = BusinessProcessDirection
    form_class = BusinessProcessDirectionAddForm
    permission_required = "hrdepartment_app.add_businessprocessdirection"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Добавить направление бизнес процесса"
        return context


class BusinessProcessDirectionUpdate(
    PermissionRequiredMixin, LoginRequiredMixin, UpdateView
):
    model = BusinessProcessDirection
    form_class = BusinessProcessDirectionUpdateForm
    permission_required = "hrdepartment_app.change_businessprocessdirection"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context


# Направления бизнес-процессов
class BusinessProcessRoutesList(
    PermissionRequiredMixin, LoginRequiredMixin, ListView
):
    model = BusinessProcessRoutes
    permission_required = "hrdepartment_app.view_businessprocessroutes"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Направление бизнес-процессов"
        return context


class BusinessProcessRoutesAdd(
    PermissionRequiredMixin, LoginRequiredMixin, CreateView
):
    model = BusinessProcessRoutes
    form_class = BusinessProcessRoutesAddForm
    permission_required = "hrdepartment_app.add_businessprocessroutes"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Добавить направление бизнес процесса"
        return context


class BusinessProcessRoutesUpdate(
    PermissionRequiredMixin, LoginRequiredMixin, UpdateView
):
    model = BusinessProcessRoutes
    form_class = BusinessProcessRoutesUpdateForm
    permission_required = "hrdepartment_app.change_businessprocessroutes"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context


class ReportApprovalOficialMemoProcessList(
    ReportAccessMixin, LoginRequiredMixin, ListView
):
    """
    Отчет по сотрудникам
    """

    report_code = "bpmemo_report"
    model = ApprovalOficialMemoProcess
    template_name = "hrdepartment_app/reportapprovaloficialmemoprocess_list.html"

    def post(self, request):  # ***** this method required! ******
        self.object_list = self.get_queryset()
        return HttpResponseRedirect(reverse("hrdepartment_app:bpmemo_report"))

    def get_queryset(self):
        qs = super(ReportApprovalOficialMemoProcessList, self).get_queryset()
        return qs

    def get(self, request, *args, **kwargs):
        # Получаем выборку из базы данных, если был изменен один из параметров

        if self.request.GET:
            current_year = int(self.request.GET.get("CY"))
            current_month = int(self.request.GET.get("CM"))
            current_person = self.request.GET.get("CP")

            html_obj = ""
            report = []
            from calendar import monthrange

            days = monthrange(current_year, current_month)[1]
            date_start = datetime.strptime(
                f"{current_year}-{current_month}-01", "%Y-%m-%d"
            )
            date_end = datetime.strptime(
                f"{current_year}-{current_month}-{days}", "%Y-%m-%d"
            )
            current_person_list = [p for p in (current_person or "").split("&") if str(p).strip().isdigit()]
            u_profile = getattr(self.request.user, "user_work_profile", None)
            u_div = getattr(u_profile, "divisions", None)
            is_hr_div = getattr(u_div, "type_of_role", None) == "2"

            if is_hr_div:
                base_q = Q(report_card_day__gte=date_start) & Q(report_card_day__lte=date_end)
            else:
                u_job = getattr(u_profile, "job", None)
                u_aff_pk = getattr(getattr(u_job, "division_affiliation", None), "pk", None)
                base_q = (
                    Q(employee__user_work_profile__job__division_affiliation__pk=u_aff_pk)
                    & Q(report_card_day__gte=date_start)
                    & Q(report_card_day__lte=date_end)
                )
            if current_person_list:
                base_q &= Q(employee__pk__in=current_person_list)

            report_records = list(
                ReportCard.objects.filter(base_q)
                .select_related("employee")
                .prefetch_related("place_report_card")
                .order_by("employee__last_name", "report_card_day")
            )

            records_by_emp_day: Dict[tuple, List[ReportCard]] = {}
            ordered_emp_titles: List[str] = []
            seen_titles = set()
            for rc in report_records:
                emp_title = rc.employee.title if rc.employee else ""
                if not emp_title:
                    continue
                if emp_title not in seen_titles:
                    seen_titles.add(emp_title)
                    ordered_emp_titles.append(emp_title)
                key_ed = (emp_title, rc.report_card_day)
                records_by_emp_day.setdefault(key_ed, []).append(rc)

            total_days = (date_end - date_start).days + 1
            dict_obj = {}
            for emp_title in ordered_emp_titles:
                person = format_name_initials(emp_title)
                list_obj = []
                for days_count in range(total_days):
                    curent_day = (date_start + timedelta(days_count)).date()
                    day_recs = records_by_emp_day.get((emp_title, curent_day), [])
                    if not day_recs:
                        list_obj.append(["0", "", ""])
                    elif len(day_recs) == 1:
                        obj = day_recs[0]
                        place = "; ".join(item.name for item in obj.place_report_card.all())
                        if not place:
                            place = obj.get_record_type_display()
                        trigger = "2" if obj.confirmed else "1"
                        list_obj.append([trigger, place, obj.record_type])
                    else:
                        place = "; ".join(item.get_record_type_display() for item in day_recs) + "; "
                        place_short = "; ".join(item.record_type for item in day_recs) + "; "
                        list_obj.append(["3", place, place_short])
                dict_obj[person] = list_obj

            if dict_obj:
                table_count = range(1, total_days + 1)
                html_table_count = "".join(
                    f'<th class="report-th-sticky text-center">{item}</th>'
                    for item in table_count
                )
                color = [
                    "f5f5dc",
                    "49c144",
                    "ff0000",
                    "a0dfbd",
                    "FFCC00",
                    "ffff00",
                    "9d76f5",
                    "ff8fa2",
                    "808080",
                    "76e3f5",
                    "46aef2",
                    "e8ef2a",
                    "fafafa",
                ]
                from django.utils.html import escape as html_escape
                rows_html = []
                for key, value in dict_obj.items():
                    key_esc = html_escape(key)
                    row_cells = [f'<tr><td><strong>{key_esc}</strong></td>']
                    for day_idx, unit in enumerate(value, start=1):
                        match unit[0]:
                            case "1":
                                place = html_escape(unit[1].replace('"', ""))
                                match unit[2]:
                                    case "1":
                                        place_short, cnt = "Я", 12
                                    case "4":
                                        place_short, cnt = "БС", 10
                                    case "13":
                                        place_short, cnt = "Р", 12
                                    case "14":
                                        place_short, cnt = "СП", 3
                                    case "15":
                                        place_short, cnt = "К", 3
                                    case "2":
                                        place_short, cnt = "О", 9
                                    case "3" | "5" | "7" | "10" | "11":
                                        place_short, cnt = "ДО", 10
                                    case "16":
                                        place_short, cnt = "Б", 6
                                    case "17":
                                        place_short, cnt = "М", 7
                                    case "18":
                                        place_short, cnt = "ГО", 4
                                    case _:
                                        place_short, cnt = "", 8
                                row_cells.append(
                                    f'<td style="background-color: #{color[cnt]};" class="position-4-success bpmemo-filled-cell" '
                                    f'data-fio="{key_esc}" data-day="{day_idx}" data-code="{place_short}" data-status="По табелю" data-detail="{place}">{place_short}</td>'
                                )
                            case "2":
                                place = html_escape(unit[1].replace('"', ""))
                                match unit[2]:
                                    case "14":
                                        place_short, cnt = "СП", 1
                                    case "15":
                                        place_short, cnt = "К", 1
                                    case _:
                                        place_short, cnt = "", 1
                                row_cells.append(
                                    f'<td style="background-color: #{color[cnt]};" class="position-4-success bpmemo-filled-cell" '
                                    f'data-fio="{key_esc}" data-day="{day_idx}" data-code="{place_short}" data-status="Подтверждено" data-detail="{place}"><strong>{place_short}</strong></td>'
                                )
                            case "3":
                                place = html_escape(unit[1].replace('"', ""))
                                place_short = ""
                                match unit[2]:
                                    case "1; 13; " | "13; 1; " | "1; 2; " | "2; 1; ":
                                        place_short, cnt = "Я", 12
                                    case "2; 18; " | "18; 2; ":
                                        place_short, cnt = "О", 9
                                    case "1; 16; " | "16; 1; ":
                                        place_short, cnt = "Б", 6
                                    case "17; 14; " | "17; 15; " | "15; 17; " | "14; 17; ":
                                        place_short, cnt = "М", 7
                                    case "1; 14; " | "14; 1; " | "13; 14; " | "14; 13; ":
                                        place_short, cnt = "СП", 1
                                    case "1; 15; " | "15; 1; " | "13; 15; " | "15; 13; ":
                                        place_short, cnt = "К", 1
                                    case _:
                                        cnt = 2
                                row_cells.append(
                                    f'<td style="background-color: #{color[cnt]};" class="position-4-success bpmemo-filled-cell" '
                                    f'data-fio="{key_esc}" data-day="{day_idx}" data-code="{place_short}" data-status="Несколько записей" data-detail="{place}"><strong>{place_short}</strong></td>'
                                )
                            case _:
                                row_cells.append('<td class="bpmemo-empty-cell"></td>')
                    row_cells.append("</tr>")
                    rows_html.append("".join(row_cells))

                html_table_set = "".join(rows_html)
                job_type = {
                    "0": "Общий состав",
                    "1": "Летный состав",
                    "2": "Инженерный состав",
                    "3": "Транспортный отдел",
                }
                report_badges = "".join(
                    f'<span class="bpmemo-summary-pill">'
                    f'<span class="text-muted">{job_type[str(counter)]}:</span> '
                    f'<strong>{report_item}</strong></span>'
                    for counter, report_item in enumerate(report)
                )
                html_obj = f"""<div class="bpmemo-summary-bar mb-2">{report_badges}</div>
                            <div class="bpmemo-table-scroll rounded-3">
                                <table class="table table-hover align-middle mb-0 bpmemo-report-table" id="id_datatable">
                                    <thead>
                                    <tr>
                                        <th class="report-th-sticky bpmemo-fio-th">ФИО</th>
                                        {html_table_count}
                                    </tr>
                                    </thead>
                                    <tbody>
                                    {html_table_set}
                                    </tbody>
                                </table>
                            </div>"""

            return JsonResponse(html_obj, safe=False)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        content = super().get_context_data(**kwargs)

        if self.request.GET:
            current_year = int(self.request.GET.get("CY"))
            current_month = int(self.request.GET.get("CM"))
        else:
            current_year = datetime.now().year
            current_month = datetime.now().month
        from calendar import monthrange

        days = monthrange(current_year, current_month)[1]
        date_start = datetime.strptime(
            f"{current_year}-{current_month}-01", "%Y-%m-%d"
        )
        date_end = datetime.strptime(
            f"{current_year}-{current_month}-{days}", "%Y-%m-%d"
        )

        u_profile = getattr(self.request.user, "user_work_profile", None)
        u_div = getattr(u_profile, "divisions", None)
        if getattr(u_div, "type_of_role", None) == "2":
            qs = (
                ApprovalOficialMemoProcess.objects.filter(
                    (
                            Q(start_date_trip__lte=date_start)
                            | Q(start_date_trip__lte=date_end)
                    )
                    & Q(end_date_trip__gte=date_start)
                )
                .exclude(cancellation=True)
                .order_by("document__responsible")
            )
        else:
            u_job = getattr(u_profile, "job", None)
            u_aff_pk = getattr(getattr(u_job, "division_affiliation", None), "pk", None)
            qs = (
                ApprovalOficialMemoProcess.objects.filter(
                    Q(person_executor__user_work_profile__job__division_affiliation__pk=u_aff_pk)
                    & (
                            Q(start_date_trip__lte=date_start)
                            | Q(start_date_trip__lte=date_end)
                    )
                    & Q(end_date_trip__gte=date_start)
                )
                .exclude(cancellation=True)
                .order_by("document__responsible")
            )
        dict_obj = dict()
        for item in qs.all().order_by("document__person__last_name"):
            list_obj = []
            person = format_name_initials(str(item.document.person))
            # Проверяем, заполнялся ли список по сотруднику
            if person in dict_obj:
                list_obj = dict_obj[person]
                for days_count in range(0, (date_end - date_start).days + 1):
                    curent_day = date_start + timedelta(days_count)
                    if item.hr_accepted:
                        if (
                                item.start_date_trip
                                <= curent_day.date()
                                <= item.end_date_trip
                        ):
                            list_obj[days_count] = "2"
                    else:
                        if (
                                item.document.period_from
                                <= curent_day.date()
                                <= item.document.period_for
                        ):
                            list_obj[days_count] = "1"
                dict_obj[format_name_initials(str(item.document.person))] = list_obj
            else:
                dict_obj[format_name_initials(str(item.document.person))] = []
                for days_count in range(0, (date_end - date_start).days + 1):
                    curent_day = date_start + timedelta(days_count)
                    # print(list_obj, days_count, date_end, date_start)
                    if item.hr_accepted:
                        if (
                                item.start_date_trip
                                <= curent_day.date()
                                <= item.end_date_trip
                        ):
                            list_obj.append(["2", ""])
                        else:
                            list_obj.append(["0", ""])
                    else:
                        if (
                                item.document.period_from
                                <= curent_day.date()
                                <= item.document.period_for
                        ):
                            list_obj.append(["1", ""])
                        else:
                            list_obj.append(["0", ""])

                dict_obj[format_name_initials(str(item.document.person))] = list_obj
        month_dict, year_dict = get_year_interval(2020)
        all_person = dict()
        if self.request.user.user_work_profile.divisions.type_of_role == "2":
            person = (
                DataBaseUser.objects.filter(is_active=True)
                .exclude(username="proxmox")
                .values("pk", "title")
                .order_by("last_name")
            )
        else:
            person = (
                DataBaseUser.objects.filter(
                    Q(is_active=True)
                    & Q(
                        user_work_profile__job__division_affiliation__pk=self.request.user.user_work_profile.job.division_affiliation.pk
                    )
                )
                .exclude(username="proxmox")
                .values("pk", "title")
                .order_by("last_name")
            )
        for item in person:
            all_person[item["pk"]] = item["title"]

        content["year_dict"] = year_dict
        content["month_dict"] = month_dict
        content["all_person"] = all_person
        content["table_set"] = dict_obj
        content["table_count"] = range(1, (date_end - date_start).days + 2)
        content["title"] = f"Отчет"
        content["current_year"] = current_year
        content["current_month"] = current_month

        return content


# Должностные инструкции
class DocumentsJobDescriptionList(
    PermissionRequiredMixin, LoginRequiredMixin, ListView
):
    """
    Должностные инструкции - список
    """

    model = DocumentsJobDescription
    permission_required = "hrdepartment_app.view_documentsjobdescription"

    def get_queryset(self):
        return DocumentsJobDescription.objects.filter(Q(allowed_placed=True))

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            documents_job_list = DocumentsJobDescription.objects.all()
            data = [
                documents_job_item.get_data()
                for documents_job_item in documents_job_list
            ]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Должностные инструкции"
        return context


class DocumentsJobDescriptionAdd(
    PermissionRequiredMixin, LoginRequiredMixin, CreateView
):
    """
    Должностные инструкции - создание
    """

    model = DocumentsJobDescription
    form_class = DocumentsJobDescriptionAddForm
    permission_required = "hrdepartment_app.add_documentsjobdescription"

    def get_context_data(self, *, object_list=None, **kwargs):
        content = super().get_context_data(object_list=None, **kwargs)
        content["title"] = f"Добавить должностную инструкцию"
        return content

    # def get_form_kwargs(self):
    #     """
    #     Передаем в форму текущего пользователя. В форме переопределяем метод __init__
    #     :return: PK текущего пользователя
    #     """
    #     kwargs = super().get_form_kwargs()
    #     kwargs.update({"user": self.request.user.pk})
    #     return kwargs


class DocumentsJobDescriptionDetail(
    PermissionRequiredMixin, LoginRequiredMixin, DetailView
):
    """
    Должностные инструкции - просмотр
    """

    model = DocumentsJobDescription
    permission_required = "hrdepartment_app.view_documentsjobdescription"

    def dispatch(self, request, *args, **kwargs):
        try:
            if request.user.is_anonymous:
                return redirect(reverse('customers_app:login'))
            # Получаем уровень доступа для запрашиваемого объекта
            detail_obj = int(self.get_object().access.level)
            # Получаем уровень доступа к документам у пользователя
            user_obj = DataBaseUser.objects.get(
                pk=self.request.user.pk
            ).user_access.level
            # Сравниваем права доступа
            if detail_obj < user_obj:
                # Если права доступа у документа выше чем у пользователя, производим перенаправление к списку документов
                # Иначе не меняем логику работы класса
                url_match = reverse_lazy("library_app:documents_list")
                return redirect(url_match)
        except Exception as _ex:
            # Если при запросах прав произошла ошибка, то перехватываем ее и перенаправляем к списку документов
            url_match = reverse_lazy("library_app:documents_list")
            return redirect(url_match)
        return super(DocumentsJobDescriptionDetail, self).dispatch(
            request, *args, **kwargs
        )

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        content_type_id = ContentType.objects.get_for_model(self.object).id
        document_id = self.object.id
        user = self.request.user
        list_agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id)
        context['list_agree'] = list_agree
        agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id,
                                                      user=user).exists()
        previous = DocumentsJobDescription.objects.filter(parent_document=document_id).values_list('pk').last()
        context['previous'] = previous[0] if previous else False
        context["title"] = f"{self.get_object()}"
        context["agree"] = agree
        return context


class DocumentsJobDescriptionUpdate(
    PermissionRequiredMixin, LoginRequiredMixin, UpdateView
):
    """
    Должностные инструкции - редактирование
    """

    template_name = "hrdepartment_app/documentsjobdescription_update.html"
    model = DocumentsJobDescription
    form_class = DocumentsJobDescriptionUpdateForm
    permission_required = "hrdepartment_app.change_documentsjobdescription"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    # def form_valid(self, form):
    #     if form.is_valid():
    #         refresh_form = form.save(commit=False)
    #         if refresh_form.parent_document:
    #             refresh_form.previous_document = reverse('hrdepartment_app:jobdescription_update',
    #                                                      args=[refresh_form.parent_document.pk])
    #         refresh_form.save()
    #     return super().form_valid(form)

    def get_form(self, form_class=None):
        form = super().get_form(form_class=self.form_class)
        form.fields['parent_document'].queryset = DocumentsJobDescription.objects.all().exclude(pk=self.object.pk)
        return form

    # def get_form_kwargs(self):
    #     """
    #     Передаем в форму текущего пользователя. В форме переопределяем метод __init__
    #     :return: PK текущего пользователя
    #     """
    #     kwargs = super().get_form_kwargs()
    #     kwargs.update({"user": self.request.user.pk})
    #     return kwargs


# Приказы
class DocumentsOrderList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """
    Список приказов
    """

    model = DocumentsOrder
    permission_required = "hrdepartment_app.view_documentsorder"

    # def get_queryset(self):
    #     qs = super().get_queryset().filter(allowed_placed=True)
    #     print(qs)
    #     return DocumentsOrder.objects.filter(Q(allowed_placed=True))

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        # cancellation = request.GET.get("cancellation", None)
        # if request.headers.get("x-requested-with") == "XMLHttpRequest":
        #     if cancellation == "true":
        #         documents_order_list = (
        #             DocumentsOrder.objects.all()
        #         )
        #     else:
        #         documents_order_list = (
        #             DocumentsOrder.objects.filter(
        #                 Q(cancellation=False) & Q(validity_period_end__gte=datetime.now()))
        #         )
        #
        #     data = [
        #         documents_order_item.get_data()
        #         for documents_order_item in documents_order_list
        #     ]
        #     response = {"data": data}
        #     return JsonResponse(response)
        query = Q()
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            search_list = ['document_number', 'document_date',
                           'document_name__name', 'document_foundation__person__title', 'validity_period_end',
                           ]
            context = ajax_search(request, self, search_list, DocumentsOrder, query)
            return JsonResponse(context, safe=False)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = f"Приказы"
        return context


class DocumentsOrderAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """
    Добавление приказа
    """

    model = DocumentsOrder
    form_class = DocumentsOrderAddForm
    permission_required = "hrdepartment_app.add_documentsorder"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Добавление приказа"
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        if self.object.created_on_portal and (self.object.description or "").strip():
            from hrdepartment_app.services.portal_order_service import generate_portal_order_docx
            tpl_err = generate_portal_order_docx(self.object)
            if tpl_err:
                messages.warning(
                    self.request,
                    f"Не удалось применить шаблон portal_order ({tpl_err}) — использован встроенный шаблон.",
                )
        return response

    def get(self, request, *args, **kwargs):
        document_foundation = request.GET.get("document_foundation", None)
        if document_foundation:
            memo_obj = OfficialMemo.objects.get(pk=document_foundation)
            dict_obj = {
                "period_from": datetime.strftime(
                    memo_obj.period_from, "%Y-%m-%d"
                ),
                "period_for": datetime.strftime(
                    memo_obj.period_for, "%Y-%m-%d"
                ),
                "document_date": datetime.strftime(
                    datetime.today(), "%Y-%m-%d"
                ),
            }
            return JsonResponse(dict_obj, safe=False)
        document_date = request.GET.get("document_date", None)
        if document_date:
            document_date = datetime.strptime(document_date, "%Y-%m-%d")
            order_list = [
                item.document_number
                for item in DocumentsOrder.objects.filter(document_date=document_date)
                .exclude(cancellation=True)
            ]
            cancel_order = [
                item.document_number
                for item in DocumentsOrder.objects.filter(
                    Q(document_date=document_date) & Q(cancellation=True)
                )
            ]
            if len(order_list) > 0:
                if len(cancel_order) > 0:
                    result = (
                            "Крайний: "
                            + str(order_list[-1])
                            + "; Отмененные: "
                            + "; ".join(cancel_order)
                    )
                else:
                    result = "Крайний: " + str(order_list[-1])
            else:
                result = "За этот день нет приказов."
            dict_obj = {"document_date": result}
            return JsonResponse(dict_obj, safe=False)

        return super().get(request, *args, **kwargs)


@method_decorator(never_cache, name='dispatch')
class DocumentsOrderDetail(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    # Приказ - просмотр
    model = DocumentsOrder
    permission_required = "hrdepartment_app.view_documentsorder"

    def dispatch(self, request, *args, **kwargs):
        try:
            if request.user.is_anonymous:
                return redirect(reverse('customers_app:login'))
            # Получаем уровень доступа для запрашиваемого объекта
            detail_obj = self.get_object()
            # Получаем уровень доступа к документам у пользователя
            user_obj = DataBaseUser.objects.get(pk=self.request.user.pk)
            # Сравниваем права доступа
            if detail_obj.access.level < user_obj.user_access.level:
                # Если права доступа у документа выше чем у пользователя, производим перенаправление к списку документов
                # Иначе не меняем логику работы класса
                url_match = reverse_lazy("hrdepartment_app:order_list")
                return redirect(url_match)
        except Exception as _ex:
            # Если при запросах прав произошла ошибка, то перехватываем ее и перенаправляем к списку документов
            url_match = reverse_lazy("hrdepartment_app:order_list")
            return redirect(url_match)

        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context


class DocumentsOrderUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    # Приказ - изменение
    template_name = "hrdepartment_app/documentsorder_update.html"
    model = DocumentsOrder
    form_class = DocumentsOrderUpdateForm
    permission_required = "hrdepartment_app.change_documentsorder"

    def form_valid(self, form):
        response = super().form_valid(form)
        if self.object.created_on_portal and (self.object.description or "").strip():
            from hrdepartment_app.services.portal_order_service import generate_portal_order_docx
            tpl_err = generate_portal_order_docx(self.object)
            if tpl_err:
                messages.warning(
                    self.request,
                    f"Не удалось применить шаблон portal_order ({tpl_err}) — использован встроенный шаблон.",
                )
        return response

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        obj_item = self.get_object()
        kwargs = super().get_form_kwargs()
        kwargs.update({"id": obj_item.pk})
        return kwargs

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    def get(self, request, *args, **kwargs):
        document_foundation = request.GET.get("document_foundation", None)
        if document_foundation:
            memo_obj = OfficialMemo.objects.get(pk=document_foundation)
            dict_obj = {
                "period_from": datetime.strftime(
                    memo_obj.period_from, "%Y-%m-%d"
                ),
                "period_for": datetime.strftime(
                    memo_obj.period_for, "%Y-%m-%d"
                ),
                "document_date": datetime.strftime(
                    datetime.today(), "%Y-%m-%d"
                ),
            }

            return JsonResponse(dict_obj, safe=False)
        document_date = request.GET.get("document_date", None)
        if document_date:
            document_date = datetime.strptime(document_date, "%Y-%m-%d")
            order_list = [
                item.document_number
                for item in DocumentsOrder.objects.filter(document_date=document_date)
                .order_by("document_date")
                .exclude(cancellation=True)
            ]
            cancel_order = [
                item.document_number
                for item in DocumentsOrder.objects.filter(
                    Q(document_date=document_date) & Q(cancellation=True)
                ).order_by("document_date")
            ]
            if len(order_list) > 0:
                if len(cancel_order) > 0:
                    result = (
                            "Крайний: "
                            + str(order_list[-1])
                            + "; Отмененные: "
                            + "; ".join(cancel_order)
                    )
                else:
                    result = "Крайний: " + str(order_list[-1])
            else:
                result = "За этот день нет приказов."
            dict_obj = {"document_date": result}
            return JsonResponse(dict_obj, safe=False)
        return super().get(request, *args, **kwargs)


class PlaceProductionActivityList(
    PermissionRequiredMixin, LoginRequiredMixin, ListView
):
    # Места назначения - список
    model = PlaceProductionActivity
    permission_required = "hrdepartment_app.view_placeproductionactivity"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            place_list = PlaceProductionActivity.objects.all()
            data = [place_item.get_data() for place_item in place_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Места назначения"
        return context


class PlaceProductionActivityAdd(
    PermissionRequiredMixin, LoginRequiredMixin, CreateView
):
    # Места назначения - создание
    model = PlaceProductionActivity
    form_class = PlaceProductionActivityAddForm
    permission_required = "hrdepartment_app.add_placeproductionactivity"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Добавить место назначения"
        return context


class PlaceProductionActivityDetail(
    PermissionRequiredMixin, LoginRequiredMixin, DetailView
):
    # Места назначения - просмотр
    model = PlaceProductionActivity
    permission_required = "hrdepartment_app.view_placeproductionactivity"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context


class PlaceProductionActivityUpdate(
    PermissionRequiredMixin, LoginRequiredMixin, UpdateView
):
    # Места назначения - изменение
    model = PlaceProductionActivity
    template_name = "hrdepartment_app/placeproductionactivity_form_update.html"
    form_class = PlaceProductionActivityUpdateForm
    permission_required = "hrdepartment_app.change_placeproductionactivity"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context


class ReportCardList(LoginRequiredMixin, ListView):
    model = ReportCard

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        current_month = self.request.GET.get("report_month")
        current_year = self.request.GET.get("report_year")
        if current_month and current_year:
            request.session["current_month"] = int(current_month)
            request.session["current_year"] = int(current_year)
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            # if self.request.user.is_superuser:
            #     reportcard_list = ReportCard.objects.all()
            # else:
            #     reportcard_list = ReportCard.objects.filter(employee=self.request.user).select_related('employee')
            if request.session["current_month"] and request.session["current_year"]:
                start_date = date(
                    year=int(request.session["current_year"]),
                    month=int(request.session["current_month"]),
                    day=1,
                )
                end_date = start_date + relativedelta(days=31)
                search_interval = list(
                    rrule.rrule(rrule.DAILY, dtstart=start_date, until=end_date)
                )
                reportcard_list = (
                    ReportCard.objects.filter(
                        Q(employee=self.request.user)
                        & Q(record_type="13")
                        & Q(report_card_day__in=search_interval)
                    )
                    .order_by("report_card_day")
                    .reverse()
                )
            else:
                reportcard_list = (
                    ReportCard.objects.filter(
                        Q(employee=self.request.user) & Q(record_type="13")
                    )
                    .order_by("report_card_day")
                    .reverse()
                )
            data = [reportcard_item.get_data() for reportcard_item in reportcard_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        month_dict, year_dict = get_year_interval(2020)
        context["year_dict"] = year_dict
        context["month_dict"] = month_dict
        context["current_year"] = self.request.session["current_year"]
        context["current_month"] = str(self.request.session["current_month"])
        context["title"] = f"Табель учета рабочего времени списком"
        return context


class ReportCardListManual(LoginRequiredMixin, ListView):
    model = ReportCard
    template_name = "hrdepartment_app/reportcard_list_manual.html"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        current_month = self.request.GET.get("report_month")
        current_year = self.request.GET.get("report_year")
        if current_month and current_year:
            request.session["current_month"] = int(current_month)
            request.session["current_year"] = int(current_year)
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            # if self.request.user.is_superuser:
            #     reportcard_list = ReportCard.objects.all()
            # else:
            #     reportcard_list = ReportCard.objects.filter(employee=self.request.user).select_related('employee')
            if request.session["current_month"] and request.session["current_year"]:
                start_date = date(
                    year=int(request.session["current_year"]),
                    month=int(request.session["current_month"]),
                    day=1,
                )
                end_date = start_date + relativedelta(day=31)
                search_interval = list(
                    rrule.rrule(rrule.DAILY, dtstart=start_date, until=end_date)
                )
                reportcard_list = (
                    ReportCard.objects.filter(
                        Q(record_type="13") & Q(report_card_day__in=search_interval)
                    )
                    .order_by("report_card_day")
                    .reverse()
                )
            else:
                start_date = date(
                    year=datetime.today().year,
                    month=datetime.today().month,
                    day=1,
                )
                end_date = start_date + relativedelta(day=31)
                search_interval = list(
                    rrule.rrule(rrule.DAILY, dtstart=start_date, until=end_date)
                )
                reportcard_list = (
                    ReportCard.objects.filter(
                        Q(record_type="13") & Q(report_card_day__in=search_interval)
                    )
                    .order_by("report_card_day")
                    .reverse()
                )
            data = [reportcard_item.get_data() for reportcard_item in reportcard_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        month_dict, year_dict = get_year_interval(2020)
        context["year_dict"] = year_dict
        context["month_dict"] = month_dict
        context["current_year"] = self.request.session["current_year"]
        context["current_month"] = str(self.request.session["current_month"])
        context["title"] = f"Табель учета рабочего времени списком"
        return context


class ReportCardListAdmin(LoginRequiredMixin, ListView):
    model = ReportCard
    template_name = "hrdepartment_app/reportcard_list_admin.html"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        current_month = self.request.GET.get("report_month")
        current_year = self.request.GET.get("report_year")
        if current_month and current_year:
            request.session["current_month"] = int(current_month)
            request.session["current_year"] = int(current_year)
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            # if self.request.user.is_superuser:
            #     reportcard_list = ReportCard.objects.all()
            # else:
            #     reportcard_list = ReportCard.objects.filter(employee=self.request.user).select_related('employee')
            query = Q()
            if request.session["current_month"] and request.session["current_year"]:
                start_date = date(
                    year=int(request.session["current_year"]),
                    month=int(request.session["current_month"]),
                    day=1,
                )
                end_date = start_date + relativedelta(day=31)
                search_interval = list(
                    rrule.rrule(rrule.DAILY, dtstart=start_date, until=end_date)
                )
                query &= Q(report_card_day__in=search_interval)
            else:
                start_date = date(
                    year=datetime.today().year,
                    month=datetime.today().month,
                    day=1,
                )
                end_date = start_date + relativedelta(day=31)
                search_interval = list(
                    rrule.rrule(rrule.DAILY, dtstart=start_date, until=end_date)
                )
                query &= Q(report_card_day__in=search_interval)

            search_list = ['report_card_day', 'employee__title',
                           'start_time', 'end_time', 'reason_adjustment', 'record_type']
            context = ajax_search(request, self, search_list, ReportCard, query)
            return JsonResponse(context, safe=False)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        month_dict, year_dict = get_year_interval(2020)
        context["year_dict"] = year_dict
        context["month_dict"] = month_dict
        context["current_year"] = self.request.session["current_year"]
        context["current_month"] = str(self.request.session["current_month"])
        context["title"] = f"Табель учета рабочего времени списком"
        return context


class ReportCardDelete(LoginRequiredMixin, DeleteView):
    model = ReportCard
    success_url = "/hr/report/admin/"


def format_minutes_to_hours_minutes(minutes) -> str:
    """Форматирует число минут в строковое представление вида '3 ч. 47 мин.'."""
    if minutes is None or (isinstance(minutes, float) and pd.isna(minutes)):
        return "0 ч. 0 мин."
    try:
        minutes_int = int(round(float(minutes)))
    except (ValueError, TypeError):
        return str(minutes)

    sign = "-" if minutes_int < 0 else ""
    abs_mins = abs(minutes_int)
    hours = abs_mins // 60
    mins_rem = abs_mins % 60
    return f"{sign}{hours} ч. {mins_rem} мин."


def generate_report_card_year_excel(report_year: int, pivot_df: pd.DataFrame) -> openpyxl.Workbook:
    """Генерирует профессионально оформленный Excel-файл сводного годового отчета табеля.

    Включает корпоративную шапку «ООО «Авиакомпания «БАРКОЛ»», стилизованные заголовки колонок,
    автоширину, фиксацию областей, вывод значений в формате '3 ч. 47 мин.', цветовую индикацию
    переработок/недоработок и строку итогов по всем сотрудникам.

    Args:
        report_year (int): Отчетный год.
        pivot_df (pd.DataFrame): Сводная таблица минут (строки - ФИО, колонки - месяцы и Sum).

    Returns:
        openpyxl.Workbook: Оформленная рабочая книга openpyxl.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"Табель {report_year}"
    ws.views.sheetView[0].showGridLines = True

    month_names = {
        1: "Январь", 2: "Февраль", 3: "Март", 4: "Апрель",
        5: "Май", 6: "Июнь", 7: "Июль", 8: "Август",
        9: "Сентябрь", 10: "Октябрь", 11: "Ноябрь", 12: "Декабрь"
    }

    def format_col_header(col):
        col_str = str(col)
        if col_str.lower() in ["sum", "итого"]:
            return "ИТОГО ЗА ГОД"
        try:
            parts = col_str.split("-")
            if len(parts) == 2:
                m = int(parts[1])
                return f"{month_names.get(m, parts[1])} {parts[0]}"
        except Exception:
            pass
        return col_str

    # Стили типографики и цветов
    company_font = Font(name="Calibri", size=11, bold=True, color="1E293B")
    dept_font = Font(name="Calibri", size=10, italic=True, color="475569")
    title_font = Font(name="Calibri", size=13, bold=True, color="1E3A8A")
    meta_font = Font(name="Calibri", size=9, italic=True, color="64748B")

    tbl_hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    tbl_hdr_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    sum_hdr_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")

    data_font = Font(name="Calibri", size=9.5, color="0F172A")
    fio_font = Font(name="Calibri", size=9.5, bold=True, color="1E293B")

    positive_font = Font(name="Calibri", size=9.5, bold=True, color="166534")
    positive_fill = PatternFill(start_color="F0FDF4", end_color="F0FDF4", fill_type="solid")

    negative_font = Font(name="Calibri", size=9.5, bold=True, color="991B1B")
    negative_fill = PatternFill(start_color="FEF2F2", end_color="FEF2F2", fill_type="solid")

    neutral_font = Font(name="Calibri", size=9.5, color="64748B")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

    total_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    total_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")

    thin_border_side = Side(border_style="thin", color="CBD5E1")
    cell_border = Border(
        left=thin_border_side,
        right=thin_border_side,
        top=thin_border_side,
        bottom=thin_border_side,
    )
    header_border = Border(
        left=thin_border_side,
        right=thin_border_side,
        top=thin_border_side,
        bottom=Side(border_style="medium", color="0F172A"),
    )
    total_border = Border(
        left=thin_border_side,
        right=thin_border_side,
        top=Side(border_style="thin", color="475569"),
        bottom=Side(border_style="double", color="0F172A"),
    )

    # 1. Шапка документа
    ws["A1"] = "ООО «Авиакомпания «БАРКОЛ»"
    ws["A1"].font = company_font
    ws["A2"] = "Отдел кадров // Табельный учет рабочего времени"
    ws["A2"].font = dept_font
    ws["A4"] = f"СВОДНЫЙ ГОДОВОЙ ОТЧЕТ УЧЕТА РАБОЧЕГО ВРЕМЕНИ ЗА {report_year} ГОД"
    ws["A4"].font = title_font
    ws[
        "A5"] = f"Сформирован: {datetime.now().strftime('%d.%m.%Y %H:%M')} // Баланс отклонений от производственной нормы (переработка / недоработка)"
    ws["A5"].font = meta_font

    start_row = 7

    if pivot_df is None or pivot_df.empty:
        ws.cell(row=start_row, column=1,
                value="Нет данных для построения годового отчета за указанный период.").font = data_font
        return wb

    # 2. Заголовки таблицы
    columns_list = list(pivot_df.columns)
    headers = ["№ п/п", "Сотрудник (Ф.И.О.)"] + [format_col_header(col) for col in columns_list]

    for col_idx, header_text in enumerate(headers, 1):
        cell = ws.cell(row=start_row, column=col_idx, value=header_text)
        cell.font = tbl_hdr_font
        cell.fill = sum_hdr_fill if "ИТОГО" in header_text else tbl_hdr_fill
        cell.alignment = Alignment(horizontal="center" if col_idx != 2 else "left", vertical="center", wrap_text=True)
        cell.border = header_border

    ws.row_dimensions[start_row].height = 28

    # 3. Данные строк
    current_row = start_row + 1
    total_minutes_per_col = [0.0] * len(columns_list)

    for row_idx, (fio, row_data) in enumerate(pivot_df.iterrows(), 1):
        ws.row_dimensions[current_row].height = 20
        is_even = (row_idx % 2 == 0)

        # Колонка №
        c_num = ws.cell(row=current_row, column=1, value=row_idx)
        c_num.font = data_font
        c_num.alignment = Alignment(horizontal="center", vertical="center")
        c_num.border = cell_border
        if is_even:
            c_num.fill = zebra_fill

        # Колонка ФИО
        c_fio = ws.cell(row=current_row, column=2, value=str(fio))
        c_fio.font = fio_font
        c_fio.alignment = Alignment(horizontal="left", vertical="center")
        c_fio.border = cell_border
        if is_even:
            c_fio.fill = zebra_fill

        # Колонки месяцев и Итого
        for col_idx, col_name in enumerate(columns_list, 1):
            val = row_data[col_name]
            try:
                mins = float(val) if not pd.isna(val) else 0.0
            except (ValueError, TypeError):
                mins = 0.0

            total_minutes_per_col[col_idx - 1] += mins

            formatted_val = format_minutes_to_hours_minutes(mins)
            cell = ws.cell(row=current_row, column=col_idx + 2, value=formatted_val)
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = cell_border

            if mins > 0:
                cell.font = positive_font
                cell.fill = positive_fill
            elif mins < 0:
                cell.font = negative_font
                cell.fill = negative_fill
            else:
                cell.font = neutral_font
                if is_even:
                    cell.fill = zebra_fill

        current_row += 1

    # 4. Строка ИТОГО ПО ВСЕМ СОТРУДНИКАМ
    ws.row_dimensions[current_row].height = 24
    ws.merge_cells(start_row=current_row, start_column=1, end_row=current_row, end_column=2)
    tot_title = ws.cell(row=current_row, column=1, value="ИТОГО ПО ВСЕМ СОТРУДНИКАМ:")
    tot_title.font = total_font
    tot_title.fill = total_fill
    tot_title.alignment = Alignment(horizontal="right", vertical="center")
    tot_title.border = total_border
    ws.cell(row=current_row, column=2).border = total_border

    for col_idx, total_mins in enumerate(total_minutes_per_col, 1):
        cell = ws.cell(
            row=current_row,
            column=col_idx + 2,
            value=format_minutes_to_hours_minutes(total_mins)
        )
        cell.font = total_font
        cell.fill = total_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = total_border

    # 5. Ширина колонок и фиксация шапки
    ws.column_dimensions["A"].width = 8
    ws.column_dimensions["B"].width = 34
    for c_idx in range(3, len(headers) + 1):
        col_letter = get_column_letter(c_idx)
        ws.column_dimensions[col_letter].width = 18

    ws.freeze_panes = "C8"

    return wb


def _is_report_submitted(request, filter_keys) -> bool:
    """Возвращает True, если пользователь нажал «Сформировать» (run=1) или передал параметры фильтра."""
    if request.GET.get("run") == "1":
        return True
    return any(bool(request.GET.get(k)) for k in filter_keys)


def _resolve_production_calendar_month(current_day):
    """Возвращает (norm_hours, working_days, days_off, calendar_missing) без падения 500."""
    target_date = current_day.date() if isinstance(current_day, datetime) else current_day
    norm_obj = ProductionCalendar.objects.filter(calendar_month=target_date).first()
    if norm_obj is not None:
        return (
            norm_obj.get_norm_time(),
            norm_obj.number_working_days,
            norm_obj.number_days_off_and_holidays,
            False,
        )
    # Fallback расчёт по стандартной 5-дневке (Пн–Пт), если месяц не занесён в ProductionCalendar
    days_in_month = monthrange(target_date.year, target_date.month)[1]
    working_days = sum(
        1 for d in range(1, days_in_month + 1)
        if date(target_date.year, target_date.month, d).weekday() < 5
    )
    days_off = days_in_month - working_days
    norm_hours = working_days * 8
    return (norm_hours, working_days, days_off, True)


def _build_reportcard_month_context(request, mode: str, title: str) -> dict:
    """Единый оптимизированный расчёт контекста для Табелей РВ (detail / fact / ias)."""
    month = request.GET.get("report_month")
    year = request.GET.get("report_year")
    is_submitted = _is_report_submitted(request, ("report_month", "report_year"))

    try:
        if month and year:
            current_day = datetime(int(year), int(month), 1)
        else:
            current_day = datetime.today() + relativedelta(day=1)
    except (ValueError, TypeError):
        current_day = datetime.today() + relativedelta(day=1)

    first_day = current_day + relativedelta(day=1)
    last_day = current_day + relativedelta(day=31)
    month_dict, year_dict = get_year_interval(2020)

    if not is_submitted:
        return {
            "is_submitted": False,
            "all_dict": {},
            "range": list(range(1, 17)),
            "range2": list(range(16, 32)),
            "year_dict": year_dict,
            "month_dict": month_dict,
            "month_obj": [],
            "first_day": first_day,
            "last_day": last_day,
            "norm_time": 0,
            "norm_day": 0,
            "holidays": 0,
            "calendar_missing": False,
            "current_year": current_day.year,
            "current_month": str(current_day.month),
            "tabel_month": first_day,
            "employees_count": 0,
            "avg_days": 0,
            "underhours_count": 0,
            "manual_underhours_count": 0,
            "total_absences_sum": 0,
            "chart_json": "{}",
            "title": title,
        }

    base_qs = ReportCard.objects.filter(
        report_card_day__gte=first_day.date(),
        report_card_day__lte=last_day.date(),
    )
    if mode == "ias":
        base_qs = base_qs.filter(sign_report_card=True)
        state = 1
    elif mode == "fact":
        base_qs = base_qs.filter(record_type__in=["1", "13"])
        state = 2
    else:
        base_qs = base_qs.filter(record_type__in=["1", "13"])
        state = 1

    emp_ids = list(base_qs.values_list("employee_id", flat=True).distinct())
    users_bulk = DataBaseUser.objects.in_bulk(emp_ids)
    sorted_users = sorted(
        (u for u in users_bulk.values() if u is not None),
        key=lambda u: (u.last_name or "", u.first_name or "", u.surname or ""),
    )

    manual_emp_ids = set(
        ReportCard.objects.filter(
            employee_id__in=emp_ids,
            report_card_day__range=(first_day.date(), last_day.date()),
        )
        .filter(Q(record_type="13") | Q(manual_input=True))
        .values_list("employee_id", flat=True)
        .distinct()
    ) if emp_ids else set()

    month_obj = get_month(current_day)
    norm_hours, norm_days, norm_holidays, calendar_missing = _resolve_production_calendar_month(current_day)

    all_dict = {}
    total_absences_sum = 0
    underhours_count = 0
    manual_underhours_count = 0
    total_days_sum = 0
    chart_rows = []

    for user_obj in sorted_users:
        (
            data_dict,
            total_score,
            all_days_count,
            all_vacation_days,
            all_vacation_time,
            holiday_delta,
        ) = get_working_hours(user_obj.pk, current_day, state=state)

        absences_raw = all_days_count - (norm_days - all_vacation_days)
        absences = abs(absences_raw) if absences_raw < 0 else 0
        worked_hours = round(total_score / 3600.0, 1)
        absence_hours = round(all_vacation_time / 3600.0, 1)
        worked_plus_vac_hours = (all_vacation_time + total_score) / 3600.0
        absences_delta = norm_hours - worked_plus_vac_hours

        hour1, minute1 = divmod(total_score / 60, 60)
        if absences_delta <= 0:
            time_count_hour = "{0:3.0f}&nbspч&nbsp{1:2.0f}&nbspм".format(hour1, minute1)
        else:
            hour2, minute2 = divmod(absences_delta * 60, 60)
            time_count_hour = "{0:3.0f}&nbspч&nbsp{1:2.0f}&nbspм<br>-{2:3.0f}&nbspч&nbsp{3:2.0f}&nbspм".format(
                hour1, minute1, hour2, minute2
            )

        raw_underhours = worked_plus_vac_hours < norm_hours
        has_manual = user_obj.pk in manual_emp_ids
        is_underhours = raw_underhours and not has_manual
        is_manual_underhours = raw_underhours and has_manual

        if is_underhours:
            underhours_count += 1
        elif is_manual_underhours:
            manual_underhours_count += 1

        total_absences_sum += absences
        total_days_sum += all_days_count

        all_dict[user_obj] = {
            "dict_count": data_dict,
            "days_count": all_days_count,
            "time_count_day": timedelta(seconds=total_score).days,
            "time_count_hour": time_count_hour,
            "absences": absences,
            "vacation_time": worked_plus_vac_hours,
            "worked_hours": worked_hours,
            "absence_hours": absence_hours,
            "absence_days": all_vacation_days,
            "has_manual": has_manual,
            "is_underhours": is_underhours,
            "is_manual_underhours": is_manual_underhours,
            "holidays": norm_holidays - holiday_delta,
        }
        first_init = f"{user_obj.first_name[0]}." if user_obj.first_name else ""
        pat_init = f"{user_obj.surname[0]}." if user_obj.surname else ""
        fio_short = f"{user_obj.last_name or ''} {first_init}{pat_init}".strip() or user_obj.username
        chart_rows.append((
            fio_short,
            worked_hours,
            absence_hours,
            all_vacation_days,
            is_underhours,
            has_manual,
        ))

    chart_rows.sort(key=lambda x: (x[1] + x[2]), reverse=True)
    chart_payload = {
        "labels": [r[0] for r in chart_rows],
        "worked": [r[1] for r in chart_rows],
        "absence": [r[2] for r in chart_rows],
        "absence_days": [r[3] for r in chart_rows],
        "is_under": [r[4] for r in chart_rows],
        "has_manual": [r[5] for r in chart_rows],
        "norm_hours": float(norm_hours),
    }

    emp_count = len(all_dict)

    return {
        "is_submitted": True,
        "all_dict": all_dict,
        "range": list(range(1, 17)),
        "range2": list(range(16, 32)),
        "year_dict": year_dict,
        "month_dict": month_dict,
        "month_obj": month_obj,
        "first_day": first_day,
        "last_day": last_day,
        "norm_time": norm_hours,
        "norm_day": norm_days,
        "holidays": norm_holidays,
        "calendar_missing": calendar_missing,
        "current_year": current_day.year,
        "current_month": str(current_day.month),
        "tabel_month": first_day,
        "employees_count": emp_count,
        "avg_days": round(total_days_sum / emp_count, 1) if emp_count else 0,
        "underhours_count": underhours_count,
        "manual_underhours_count": manual_underhours_count,
        "total_absences_sum": total_absences_sum,
        "chart_json": json.dumps(chart_payload, ensure_ascii=False),
        "title": title,
    }


class ReportCardDetailYearXLS(ReportAccessMixin, LoginRequiredMixin, View):
    """Выгрузка сводного годового отчета учета рабочего времени в красивый Excel-документ."""

    report_code = "reportcard_detail_year"
    report_action = "export"

    def get(self, request, *args, **kwargs):
        year = kwargs.get("year")
        if year:
            try:
                report_year = int(year)
            except (ValueError, TypeError):
                report_year = datetime.now().year
        else:
            report_year = datetime.now().year

        df = get_year_report(report_year=report_year, html_mode=False)
        wb = generate_report_card_year_excel(report_year=report_year, pivot_df=df)

        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        filename = f"Табель_учета_рабочего_времени_{report_year}.xlsx"
        response["Content-Disposition"] = f'attachment; filename="{escape_uri_path(filename)}"'

        wb.save(response)
        return response


class ReportCardDetailYear(ReportAccessMixin, LoginRequiredMixin, ListView):
    # Табель учета рабочего времени - таблица по месяцам
    report_code = "reportcard_detail_year"
    model = ReportCard
    template_name = "hrdepartment_app/reportcard_detail_year.html"

    def post(self, request):
        self.object_list = self.get_queryset()
        return HttpResponseRedirect(reverse("hrdepartment_app:reportcard_detail_year"))

    def get_queryset(self):
        return ReportCard.objects.none()

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(**kwargs)
        year = self.request.GET.get("report_year", None)
        try:
            report_year = int(year) if year else datetime.now().year
        except (ValueError, TypeError):
            report_year = datetime.now().year

        years_dates = ReportCard.objects.dates("report_card_day", "year", order="DESC")
        years = [d.year for d in years_dates]
        if report_year not in years:
            years = sorted(set(years + [report_year]), reverse=True)

        is_submitted = _is_report_submitted(self.request, ("report_year",))
        context["is_submitted"] = is_submitted
        context["years"] = years
        context["selected_year"] = str(report_year)
        context["report_year_int"] = report_year
        if not is_submitted:
            context["total_records"] = 0
            context["total_work_records"] = 0
            context["total_vac_records"] = 0
            context["chart_json"] = "{}"
            context["table"] = ""
            return context

        monthly_qs = (
            ReportCard.objects.filter(
                report_card_day__range=(date(report_year, 1, 1), date(report_year, 12, 31))
            )
            .annotate(m=ExtractMonth("report_card_day"))
            .values("m")
            .annotate(
                total=Count("id"),
                work=Count("id", filter=Q(record_type__in=["1", "13"])),
                vac=Count("id", filter=Q(record_type__in=["2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "19"])),
            )
        )
        work_by_m = [0] * 12
        vac_by_m = [0] * 12
        total_records = 0
        for row in monthly_qs:
            m = row["m"]
            if m and 1 <= m <= 12:
                work_by_m[m - 1] = row["work"] or 0
                vac_by_m[m - 1] = row["vac"] or 0
                total_records += row["total"] or 0

        month_names = [
            "Янв", "Фев", "Мар", "Апр", "Май", "Июн",
            "Июл", "Авг", "Сен", "Окт", "Ноя", "Дек",
        ]
        context["years"] = years
        context["selected_year"] = str(report_year)
        context["report_year_int"] = report_year
        context["total_records"] = total_records
        context["total_work_records"] = sum(work_by_m)
        context["total_vac_records"] = sum(vac_by_m)
        context["chart_json"] = json.dumps(
            {"labels": month_names, "work": work_by_m, "vac": vac_by_m},
            ensure_ascii=False,
        )
        context["table"] = get_year_report(report_year=report_year)
        return context


class ReportCardDetailFact(ReportAccessMixin, LoginRequiredMixin, ListView):
    # Табель учета рабочего времени - фактический
    report_code = "reportcard_detail_fact"
    model = ReportCard
    template_name = "hrdepartment_app/reportcard_detail_fact.html"

    def post(self, request):
        self.object_list = self.get_queryset()
        return HttpResponseRedirect(reverse("hrdepartment_app:reportcard_detail_fact"))

    def get_queryset(self):
        return ReportCard.objects.none()

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            _build_reportcard_month_context(
                self.request, mode="fact", title="Табель учета рабочего времени (факт)"
            )
        )
        return context


class ReportCardDetailIAS(ReportAccessMixin, LoginRequiredMixin, ListView):
    # Табель учета рабочего времени - ИАС
    report_code = "reportcard_detail_ias"
    model = ReportCard
    template_name = "hrdepartment_app/reportcard_detail_ias.html"

    def post(self, request):
        self.object_list = self.get_queryset()
        return HttpResponseRedirect(reverse("hrdepartment_app:reportcard_detail_ias"))

    def get_queryset(self):
        return ReportCard.objects.none()

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            _build_reportcard_month_context(
                self.request, mode="ias", title="Табель учета рабочего времени (ИАС)"
            )
        )
        return context


class ReportCardDetail(ReportAccessMixin, LoginRequiredMixin, ListView):
    # Табель учета рабочего времени - таблица по месяцам
    report_code = "reportcard_detail"
    model = ReportCard
    template_name = "hrdepartment_app/reportcard_detail.html"

    def post(self, request):
        self.object_list = self.get_queryset()
        return HttpResponseRedirect(reverse("hrdepartment_app:reportcard_detail"))

    def get_queryset(self):
        return ReportCard.objects.none()

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            _build_reportcard_month_context(
                self.request, mode="detail", title="Табель учета рабочего времени"
            )
        )
        return context


class ReportCardAdd(LoginRequiredMixin, CreateView):
    model = ReportCard
    form_class = ReportCardAddForm

    def get(self, request, *args, **kwargs):
        interval = request.GET.get("interval", None)
        if interval:
            personal_start = (
                self.request.user.user_work_profile.personal_work_schedule_start
            )
            personal_start = timedelta(
                hours=personal_start.hour, minutes=personal_start.minute
            ) - timedelta(hours=3)
            personal_end = (
                self.request.user.user_work_profile.personal_work_schedule_end
            )

            if datetime.strptime(interval, "%Y-%m-%d").weekday() == 4:
                personal_end = timedelta(
                    hours=personal_end.hour, minutes=personal_end.minute
                )
            else:
                personal_end = timedelta(
                    hours=personal_end.hour, minutes=personal_end.minute
                ) + timedelta(hours=2)
            result = [
                datetime.strptime(str(personal_start), "%H:%M:%S")
                .time()
                .strftime("%H:%M"),
                datetime.strptime(str(personal_end), "%H:%M:%S")
                .time()
                .strftime("%H:%M"),
            ]
            return JsonResponse(result, safe=False)
        return super().get(request, *args, **kwargs)

    def form_valid(self, form):
        if form.is_valid():
            search_report = ReportCard.objects.filter(
                Q(employee=self.request.user)
                & Q(report_card_day=form.cleaned_data.get("report_card_day"))
                & Q(record_type="1")
            )
            dt = form.cleaned_data.get("report_card_day")
            search_interval = list()
            start_time = list()
            end_time = list()
            for item in search_report:
                start_time.append(item.start_time.strftime("%H:%M"))
                end_time.append(item.end_time.strftime("%H:%M"))
                first_date1 = datetime(
                    year=dt.year,
                    month=dt.month,
                    day=dt.day,
                    hour=item.start_time.hour,
                    minute=item.start_time.minute,
                )
                first_date2 = datetime(
                    year=dt.year,
                    month=dt.month,
                    day=dt.day,
                    hour=item.end_time.hour,
                    minute=item.end_time.minute,
                )
                search_interval = list(
                    rrule.rrule(rrule.MINUTELY, dtstart=first_date1, until=first_date2)
                )
            first_date3 = datetime(
                year=dt.year,
                month=dt.month,
                day=dt.day,
                hour=form.cleaned_data.get("start_time").hour,
                minute=form.cleaned_data.get("start_time").minute,
            )
            first_date4 = datetime(
                year=dt.year,
                month=dt.month,
                day=dt.day,
                hour=form.cleaned_data.get("end_time").hour,
                minute=form.cleaned_data.get("end_time").minute,
            )
            interval = list(
                rrule.rrule(rrule.MINUTELY, dtstart=first_date3, until=first_date4)
            )
            set1 = set(search_interval)
            set2 = set(interval)
            result = set2.intersection(set1)
            if len(result) > 0:
                form.add_error(
                    "start_time",
                    f'Ошибка! Вы указали время с {form.cleaned_data.get("start_time").strftime("%H:%M")} по {form.cleaned_data.get("end_time").strftime("%H:%M")}, но на заданную дату По TimeControl у вас имеется интервал с {start_time} по {end_time}',
                )
                return super().form_invalid(form)

            refresh_form = form.save(commit=False)
            refresh_form.employee = self.request.user
            refresh_form.record_type = "13"
            refresh_form.manual_input = True

            refresh_form.save()
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("customers_app:profile", args=(self.request.user.pk,))


class ReportCardUpdate(LoginRequiredMixin, UpdateView):
    model = ReportCard
    form_class = ReportCardUpdateForm
    template_name = "hrdepartment_app/reportcard_form_update.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user_obj = self.get_object()
        if self.request.user.is_superuser:
            context["min"] = datetime(1, 1, 1, 1, 0).strftime("%H:%M")
            context["max"] = datetime(1, 1, 1, 23, 0).strftime("%H:%M")
        else:
            context[
                "min"
            ] = user_obj.employee.user_work_profile.personal_work_schedule_start.strftime(
                "%H:%M"
            )
            context[
                "max"
            ] = user_obj.employee.user_work_profile.personal_work_schedule_end.strftime(
                "%H:%M"
            )
        return context

    def get(self, request, *args, **kwargs):
        interval = request.GET.get("interval", None)
        if interval:
            personal_start = (
                self.request.user.user_work_profile.personal_work_schedule_start
            )
            personal_start = timedelta(
                hours=personal_start.hour, minutes=personal_start.minute
            ) - timedelta(hours=3)
            personal_end = (
                self.request.user.user_work_profile.personal_work_schedule_end
            )

            if datetime.strptime(interval, "%Y-%m-%d").weekday() == 4:
                personal_end = timedelta(
                    hours=personal_end.hour, minutes=personal_end.minute
                )
            else:
                personal_end = timedelta(
                    hours=personal_end.hour, minutes=personal_end.minute
                ) + timedelta(hours=2)
            result = [
                datetime.strptime(str(personal_start), "%H:%M:%S")
                .time()
                .strftime("%H:%M"),
                datetime.strptime(str(personal_end), "%H:%M:%S")
                .time()
                .strftime("%H:%M"),
            ]
            return JsonResponse(result, safe=False)
        return super().get(request, *args, **kwargs)

    def get_success_url(self):
        return reverse("hrdepartment_app:reportcard_list")

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs


# Положения
class ProvisionsList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """
    Должностные инструкции - список
    """

    model = Provisions
    permission_required = "hrdepartment_app.view_provisions"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            provisions_list = Provisions.objects.all()
            data = [provisions_item.get_data() for provisions_item in provisions_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Положения"
        return context


class ProvisionsAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """
    Положения - создание
    """

    model = Provisions
    form_class = ProvisionsAddForm
    permission_required = "hrdepartment_app.add_provisions"

    def get_context_data(self, **kwargs):
        content = super(ProvisionsAdd, self).get_context_data(**kwargs)
        content["title"] = f"Добавить положение"
        return content

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs


@method_decorator(never_cache, name='dispatch')
class ProvisionsDetail(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    """
    Положения - просмотр
    """

    model = Provisions
    permission_required = "hrdepartment_app.view_provisions"

    def dispatch(self, request, *args, **kwargs):
        try:
            if request.user.is_anonymous:
                return redirect(reverse('customers_app:login'))
            # Получаем уровень доступа для запрашиваемого объекта
            detail_obj = int(self.get_object().access.level)
            # Получаем уровень доступа к документам у пользователя
            user_obj = DataBaseUser.objects.get(
                pk=self.request.user.pk
            ).user_access.level
            # Сравниваем права доступа
            if detail_obj < user_obj:
                # Если права доступа у документа выше чем у пользователя, производим перенаправление к списку документов
                # Иначе не меняем логику работы класса
                url_match = reverse_lazy("hrdepartment_app:provisions_list")
                return redirect(url_match)
        except Exception as _ex:
            # Если при запросах прав произошла ошибка, то перехватываем ее и перенаправляем к списку документов
            url_match = reverse_lazy("hrdepartment_app:provisions_list")
            return redirect(url_match)
        return super(ProvisionsDetail, self).dispatch(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        content_type_id = ContentType.objects.get_for_model(self.object).id
        document_id = self.object.id
        user = self.request.user
        agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id,
                                                      user=user).exists()
        context['agree'] = agree
        list_agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id)
        context['list_agree'] = list_agree
        previous = Provisions.objects.filter(parent_document=document_id).values_list('pk').last()
        context['previous'] = previous[0] if previous else False
        try:
            context['outdated'] = self.object.validity_period_end < datetime.today()
        except TypeError:
            context['outdated'] = False
        context["title"] = f"{self.get_object()}"
        return context


class ProvisionsUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """
    Положения - редактирование
    """

    template_name = "hrdepartment_app/provisions_form_update.html"
    model = Provisions
    form_class = ProvisionsUpdateForm
    permission_required = "hrdepartment_app.change_provisions"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs

    def get_form(self, form_class=None):
        """
        В данном случае, queryset содержит все объекты Provisions, кроме объекта, который соответствует текущему
        экземпляру класса (self.object). Это может быть полезно, если вы хотите ограничить выбор определенных объектов
        в поле формы.

        :param form_class: Установлен в текущем экземпляре класса. Это позволяет получить экземпляр формы, который
                            в дальнейшем будет использоваться в представлении.
        :return: Возвращаем модифицированную форму.
        """
        # Получаем экземпляр формы, используя родительский метод `get_form`
        form = super().get_form(form_class=self.form_class)

        # Добавляем дополнительное поле 'parent_document' в форму
        form.fields['parent_document'].queryset = Provisions.objects.all().exclude(pk=self.object.pk)

        # Возвращаем модифицированную форму
        return form


class ProvisionsDelete(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):
    """Представление для подтверждения и удаления положения организации.

    Обеспечивает отображение диалоговой формы подтверждения удаления объекта
    положения (Provisions), проверку прав доступа и последующее удаление
    записи из базы данных с перенаправлением на реестр положений.

    Attributes:
        model (Type[Provisions]): Модель положения.
        template_name (str): Имя шаблона подтверждения удаления.
        success_url (str): URL для перенаправления после успешного удаления.
        permission_required (str): Необходимое право доступа для удаления.
    """

    model = Provisions
    template_name = "hrdepartment_app/provisions_confirm_delete.html"
    success_url = reverse_lazy("hrdepartment_app:provisions_list")
    permission_required = "hrdepartment_app.delete_provisions"

    def get_context_data(self, *, object_list=None, **kwargs):
        """Формирует контекстные переменные для шаблона подтверждения удаления.

        Args:
            object_list: Необязательный список объектов.
            **kwargs: Дополнительные именованные аргументы контекста.

        Returns:
            dict: Словарь контекста с сформированным заголовком страницы title и объектом положения.
        """
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Удаление - {self.get_object()}"
        return context


# Инструктажи
class BriefingsList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """
    Инструктажи - список
    """

    model = Briefings
    permission_required = "hrdepartment_app.view_briefings"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            briefings_list = Briefings.objects.all()
            data = [briefings_item.get_data() for briefings_item in briefings_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Инструктажи"
        return context


class BriefingsAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """
    Инструктажи - создание
    """

    model = Briefings
    form_class = BriefingsAddForm
    permission_required = "hrdepartment_app.add_briefings"

    def get_context_data(self, **kwargs):
        content = super(BriefingsAdd, self).get_context_data(**kwargs)
        content["title"] = f"Добавить инструктаж"
        return content

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs


@method_decorator(never_cache, name='dispatch')
class BriefingsDetail(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    """
    Инструктажи - просмотр
    """

    model = Briefings
    permission_required = "hrdepartment_app.view_briefings"

    def dispatch(self, request, *args, **kwargs):
        try:
            if request.user.is_anonymous:
                return redirect(reverse('customers_app:login'))
            # Получаем уровень доступа для запрашиваемого объекта
            detail_obj = int(self.get_object().access.level)
            # Получаем уровень доступа к документам у пользователя
            user_obj = DataBaseUser.objects.get(
                pk=self.request.user.pk
            ).user_access.level
            # Сравниваем права доступа
            if detail_obj < user_obj:
                # Если права доступа у документа выше чем у пользователя, производим перенаправление к списку документов
                # Иначе не меняем логику работы класса
                url_match = reverse_lazy("hrdepartment_app:briefings_list")
                return redirect(url_match)
        except Exception as _ex:
            # Если при запросах прав произошла ошибка, то перехватываем ее и перенаправляем к списку документов
            url_match = reverse_lazy("hrdepartment_app:briefings_list")
            return redirect(url_match)
        return super(BriefingsDetail, self).dispatch(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        content_type_id = ContentType.objects.get_for_model(self.object).id
        document_id = self.object.id
        user = self.request.user
        agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id,
                                                      user=user).exists()
        context['agree'] = agree
        list_agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id)
        context['list_agree'] = list_agree
        previous = Briefings.objects.filter(parent_document=document_id).values_list('pk').last()
        context['previous'] = previous[0] if previous else False
        try:
            context['outdated'] = self.object.validity_period_end < datetime.today()
        except TypeError:
            context['outdated'] = False
        context["title"] = f"{self.get_object()}"
        return context


class BriefingsUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """
    Инструктажи - редактирование
    """

    template_name = "hrdepartment_app/briefings_form_update.html"
    model = Briefings
    form_class = BriefingsUpdateForm
    permission_required = "hrdepartment_app.change_briefings"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs

    def get_form(self, form_class=None):
        """
        В данном случае, queryset содержит все объекты Provisions, кроме объекта, который соответствует текущему
        экземпляру класса (self.object). Это может быть полезно, если вы хотите ограничить выбор определенных объектов
        в поле формы.

        :param form_class: Установлен в текущем экземпляре класса. Это позволяет получить экземпляр формы, который
                            в дальнейшем будет использоваться в представлении.
        :return: Возвращаем модифицированную форму.
        """
        # Получаем экземпляр формы, используя родительский метод `get_form`
        form = super().get_form(form_class=self.form_class)

        # Добавляем дополнительное поле 'parent_document' в форму
        form.fields['parent_document'].queryset = Briefings.objects.all().exclude(pk=self.object.pk)

        # Возвращаем модифицированную форму
        return form


class BriefingsDelete(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):
    model = Briefings
    template_name = "hrdepartment_app/briefings_confirm_delete.html"
    success_url = reverse_lazy("hrdepartment_app:briefings_list")
    permission_required = "hrdepartment_app.delete_briefings"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Удаление - {self.get_object()}"
        return context

    # def get(self, request, *args, **kwargs):
    #     self.object = self.get_object()
    #     self.object.delete()
    #     return redirect(reverse('hrdepartment_app:briefings_list'))


# class CreatingTeamDelete(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):  # DeleteView
#     model = CreatingTeam  # Приказы о старших бригад - удаление
#     template_name = "hrdepartment_app/creatingteam_confirm_delete.html"
#     success_url = reverse_lazy("hrdepartment_app:creatingteam_list")
#     permission_required = "hrdepartment_app.delete_creatingteam"
#
#     def get_context_data(self, *, object_list=None, **kwargs):
#         context = super().get_context_data(object_list=None, **kwargs)
#         context[
#             "title"
#         ] = f"{PortalProperty.objects.all().last().portal_name} // Удаление - {self.get_object()}"
#         return context

# Нормативные акты
class OperationalList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """
    Нормативные акты - список
    """

    model = Operational
    permission_required = "hrdepartment_app.view_operational"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            operational_list = Operational.objects.all()
            data = [operational_item.get_data() for operational_item in operational_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Нормативные акты"
        return context


class OperationalAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """
    Нормативные акты - создание
    """

    model = Operational
    form_class = OperationalAddForm
    permission_required = "hrdepartment_app.add_operational"

    def get_context_data(self, **kwargs):
        content = super(OperationalAdd, self).get_context_data(**kwargs)
        content["title"] = f"Добавить нормативный акт"
        return content

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs


@method_decorator(never_cache, name='dispatch')
class OperationalDetail(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    """
    Нормативные акты - просмотр
    """

    model = Operational
    permission_required = "hrdepartment_app.view_operational"

    def dispatch(self, request, *args, **kwargs):
        try:
            if request.user.is_anonymous:
                return redirect(reverse('customers_app:login'))
        except Exception as _ex:
            # Если при запросах прав произошла ошибка, то перехватываем ее и перенаправляем к списку документов
            url_match = reverse_lazy("hrdepartment_app:operational_list")
            return redirect(url_match)
        return super(OperationalDetail, self).dispatch(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        content_type_id = ContentType.objects.get_for_model(self.object).id
        document_id = self.object.id
        user = self.request.user
        agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id,
                                                      user=user).exists()
        context['agree'] = agree
        list_agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id)
        context['list_agree'] = list_agree
        previous = Operational.objects.filter(parent_document=document_id).values_list('pk').last()
        context['previous'] = previous[0] if previous else False
        try:
            context['outdated'] = self.object.validity_period_end < datetime.today()
        except TypeError:
            context['outdated'] = False
        context["title"] = f"{self.get_object()}"
        return context


class OperationalUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """
    Нормативные акты - редактирование
    """

    template_name = "hrdepartment_app/operational_form_update.html"
    model = Operational
    form_class = OperationalUpdateForm
    permission_required = "hrdepartment_app.change_operational"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs

    def get_form(self, form_class=None):
        """
        В данном случае, queryset содержит все объекты Provisions, кроме объекта, который соответствует текущему
        экземпляру класса (self.object). Это может быть полезно, если вы хотите ограничить выбор определенных объектов
        в поле формы.

        :param form_class: Установлен в текущем экземпляре класса. Это позволяет получить экземпляр формы, который
                            в дальнейшем будет использоваться в представлении.
        :return: Возвращаем модифицированную форму.
        """
        # Получаем экземпляр формы, используя родительский метод `get_form`
        form = super().get_form(form_class=self.form_class)

        # Добавляем дополнительное поле 'parent_document' в форму
        form.fields['parent_document'].queryset = Operational.objects.all().exclude(pk=self.object.pk)

        # Возвращаем модифицированную форму
        return form


# Руководящие документы
class GuidanceDocumentsList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """
    Руководящие документы - список
    """

    model = GuidanceDocuments
    permission_required = "hrdepartment_app.view_guidancedocuments"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            provisions_list = GuidanceDocuments.objects.all()
            data = [provisions_item.get_data() for provisions_item in provisions_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Руководящие документы"
        return context


class GuidanceDocumentsAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """
    Руководящие документы - создание
    """

    model = GuidanceDocuments
    form_class = GuidanceDocumentsAddForm
    permission_required = "hrdepartment_app.add_guidancedocuments"

    def get_context_data(self, **kwargs):
        content = super(GuidanceDocumentsAdd, self).get_context_data(**kwargs)
        content["title"] = f"Добавить руководящий документ"
        return content

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs


@method_decorator(never_cache, name='dispatch')
class GuidanceDocumentsDetail(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    """
    Руководящий документ - просмотр
    """

    model = GuidanceDocuments
    permission_required = "hrdepartment_app.view_guidancedocuments"

    def dispatch(self, request, *args, **kwargs):
        try:
            if request.user.is_anonymous:
                return redirect(reverse('customers_app:login'))
            # Получаем уровень доступа для запрашиваемого объекта
            detail_obj = int(self.get_object().access.level)
            # Получаем уровень доступа к документам у пользователя
            user_obj = DataBaseUser.objects.get(
                pk=self.request.user.pk
            ).user_access.level
            # Сравниваем права доступа
            if detail_obj < user_obj:
                # Если права доступа у документа выше чем у пользователя, производим перенаправление к списку документов
                # Иначе не меняем логику работы класса
                url_match = reverse_lazy("hrdepartment_app:guidance_documents_list")
                return redirect(url_match)
        except Exception as _ex:
            # Если при запросах прав произошла ошибка, то перехватываем ее и перенаправляем к списку документов
            url_match = reverse_lazy("hrdepartment_app:guidance_documents_list")
            return redirect(url_match)
        return super(GuidanceDocumentsDetail, self).dispatch(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        content_type_id = ContentType.objects.get_for_model(self.object).id
        document_id = self.object.id
        user = self.request.user
        agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id,
                                                      user=user).exists()
        context['agree'] = agree
        list_agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id)
        context['list_agree'] = list_agree
        context["title"] = f"{self.get_object()}"
        return context


class GuidanceDocumentsUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """
    Руководящий документ - редактирование
    """

    template_name = "hrdepartment_app/guidancedocuments_form_update.html"
    model = GuidanceDocuments
    form_class = GuidanceDocumentsUpdateForm
    permission_required = "hrdepartment_app.change_guidancedocuments"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs


# Приказы о старших бригад
class CreatingTeamList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """
    Приказы о старших бригад - список
    """

    model = CreatingTeam
    permission_required = "hrdepartment_app.view_creatingteam"
    paginate_by = 10
    ordering = "-id"

    def get(self, request, *args, **kwargs):
        query = Q()
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            search_list = ['senior_brigade__title', 'date_start',
                           'date_end', 'number', 'date_create',
                           'place__name', 'agreed', 'cancellation',
                           'executor_person__title', "email_send",
                           ]
            context = ajax_search(request, self, search_list, CreatingTeam, query)
            return JsonResponse(context, safe=False)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Приказы о старших бригад"
        return context


class CreatingTeamAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """
    Приказы о старших бригад - создание
    """

    model = CreatingTeam
    form_class = CreatingTeamAddForm
    permission_required = "hrdepartment_app.add_creatingteam"

    def get_context_data(self, **kwargs):
        content = super(CreatingTeamAdd, self).get_context_data(**kwargs)
        content["title"] = f"Добавить приказ о старших бригад"

        return content

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        document_type = request.GET.get("document_type", None)
        if document_type:
            html = {"replaceable_document": ""}
            if document_type == "1":
                check_data = datetime.today() + relativedelta(months=-2)
                team_list = CreatingTeam.objects.filter(
                    Q(date_end__gte=check_data) &
                    Q(agreed=True) &
                    Q(cancellation=False)
                ).exclude(number='')
                team_list_obj = dict()
                for item in team_list:
                    team_list_obj.update({str(item): item.pk})
                html["replaceable_document"] = team_list_obj
                print(html)
                return JsonResponse(html)
        return super().get(request, *args, **kwargs)

    def form_valid(self, form):
        refreshed_form = form.save(commit=False)
        if refreshed_form.replaceable_document:
            replaceable_document = refreshed_form.replaceable_document

            current_context = {
                "name": replaceable_document.senior_brigade.first_name,
                "surname": replaceable_document.senior_brigade.surname,
                "text": f'Приказ № {replaceable_document.number} от {replaceable_document.date_create.strftime("%d.%m.%Y")} отменен.',
                "sign": f'Исполнитель {format_name_initials(replaceable_document.executor_person)}'}
            attachment_path = ''
            subject = f"Отмена приказа № {replaceable_document.number} о назначении старшего бригады"
            sm = send_notification(replaceable_document.executor_person, replaceable_document, subject,
                                   "hrdepartment_app/creatingteam_email.html", current_context,
                                   attachment=attachment_path, division=1, document=1)
            if sm == 1:
                replaceable_document.cancellation = True
                replaceable_document.save()
            else:
                self.form_invalid(form)
        refreshed_form.save()

        notify_dict = {
            'name': 'team_create_approve',
            'document_type': 'CTO',
            'division_type': '2'
        }
        get_notify(CreatingTeam, Q(agreed=False), Notification, notify_dict, BusinessProcessDirection,
                   Q(business_process_type='2'), "person_agreement")
        return super().form_valid(form)


@method_decorator(never_cache, name='dispatch')
class CreatingTeamDetail(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    """
    Приказы о старших бригад - просмотр
    """
    model = CreatingTeam
    permission_required = "hrdepartment_app.view_creatingteam"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        user_job = self.request.user.pk
        persons_list = BusinessProcessRoutes.objects.filter(business_process_type="2")
        for person in persons_list:
            print(person.person_executor.iterator())
            if user_job in [item.pk for item in person.person_executor.iterator()]:
                context["is_executor"] = True
            if user_job in [item.pk for item in person.person_agreement.iterator()]:
                context["is_agreement"] = True
            if user_job in [item.pk for item in person.person_hr.iterator()]:
                context["is_hr"] = True
            if user_job in [item.pk for item in person.person_clerk.iterator()]:
                context["is_clerk"] = True
        if not self.object.email_send and self.object.scan_file:
            context["email_send"] = True
        context["change_history"] = get_history(self, CreatingTeam)
        return context

    def get(self, request, *args, **kwargs):
        get_object = self.get_object()
        kwargs = {
            "template_name": "hrdepartment_app/creatingteam_email.html",
            "sender": EMAIL_HOST_USER,
            "receiver": [get_object.senior_brigade.email, get_object.place.email, ],
            "attachment_path": get_object.scan_file.url if get_object.scan_file else None,
            "current_context": {
                "name": get_object.senior_brigade.first_name,
                "surname": get_object.senior_brigade.surname,
                "text": f'Вы назначены старшим бригадой в {get_object.place.name} с {get_object.date_start.strftime("%d.%m.%Y")} по {get_object.date_end.strftime("%d.%m.%Y")}.',
                "sign": f'Исполнитель {format_name_initials(get_object.executor_person)}'}
        }
        if request.GET.get('sm') == '1':
            kwargs["subject"] = "Назначение старшего бригады"
            current_context = {
                "name": get_object.senior_brigade.first_name,
                "surname": get_object.senior_brigade.surname,
                "text": f'Вы назначены старшим бригадой в {get_object.place.name} с {get_object.date_start.strftime("%d.%m.%Y")} по {get_object.date_end.strftime("%d.%m.%Y")}.',
                "sign": f'Исполнитель {format_name_initials(get_object.executor_person)}'}
            attachment_path = get_object.scan_file.url if get_object.scan_file else ''
            sm = send_notification(get_object.executor_person, get_object, 'Назначение старшего бригады',
                                   "hrdepartment_app/creatingteam_email.html", current_context,
                                   attachment=attachment_path, division=1, document=1)
            if sm == 1:
                get_object.email_send = True
                get_object.save()
                notify_dict = {
                    'name': 'team_check_clerk',
                    'document_type': 'CTO',
                    'division_type': '2'
                }
                query = Q(agreed=True) & ~Q(number='') & ~Q(scan_file='')
                get_notify(CreatingTeam, query, Notification, notify_dict, BusinessProcessDirection,
                           Q(business_process_type='2'), "person_hr")

        if request.GET.get('sm') == '2':
            kwargs["subject"] = "Повторное уведомление о назначение старшего бригады"
            if send_mail_notification(kwargs, get_object, 0):
                get_object.email_send = True
                get_object.save()

        return super().get(request, *args, **kwargs)


class CreatingTeamUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """
    Приказы о старших бригад - редактирование
    """

    template_name = "hrdepartment_app/creatingteam_form_update.html"
    model = CreatingTeam
    form_class = CreatingTeamUpdateForm
    permission_required = "hrdepartment_app.change_creatingteam"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs

    def form_valid(self, form):
        if form.is_valid():
            if form.changed_data:
                old_dict = {}
                get_object = self.get_object()
                for item in form.changed_data:
                    if item in ["team_brigade", "company_property"]:
                        old_dict[item] = [item for item in getattr(get_object, item).all()]
                    else:
                        old_dict[item] = getattr(get_object, item)
                refresh_form = form.save(commit=False)
                refresh_form.scan_file = None
                refresh_form.email_send = False
                refresh_form.save()
                form.save_m2m()
                get_object = self.get_object()
                new_dict = {}
                for item in form.changed_data:
                    if item in ["team_brigade", "company_property"]:
                        new_dict[item] = [item for item in getattr(get_object, item).all()]
                    else:
                        new_dict[item] = getattr(get_object, item)
                notify_dict = {
                    'name': 'team_check_clerk',
                    'document_type': 'CTO',
                    'division_type': '2'
                }
                query = Q(agreed=True) & ~Q(number='') & ~Q(scan_file='')
                get_notify(CreatingTeam, query, Notification, notify_dict, BusinessProcessDirection,
                           Q(business_process_type='2'), "clerk")

                message = ("<b>Запись внесена автоматически!</b> <u>Внесены изменения</u>:<br>")

                for k in form.changed_data:
                    if old_dict[k] != new_dict[k]:
                        try:
                            field = self.object._meta.get_field(k)
                            message += f"{field.verbose_name}: <strike>{old_dict[k]}</strike> -> {new_dict[k]}<br>"
                        except FieldDoesNotExist:
                            continue
                self.object.history_change.create(author=self.request.user, body=message)
        return super().form_valid(form)


class CreatingTeamDelete(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):  # DeleteView
    model = CreatingTeam  # Приказы о старших бригад - удаление
    template_name = "hrdepartment_app/creatingteam_confirm_delete.html"
    success_url = reverse_lazy("hrdepartment_app:creatingteam_list")
    permission_required = "hrdepartment_app.delete_creatingteam"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Удаление - {self.get_object()}"
        return context


class CreatingTeamAgreed(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):  # UpdateView
    model = CreatingTeam
    template_name = "hrdepartment_app/creatingteam_form_agreed.html"
    form_class = CreatingTeamAgreedForm
    permission_required = "hrdepartment_app.change_creatingteam"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Согласование - {self.get_object()}"
        return context

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        approving_person_list = [item['person_agreement'] for item in
                                 BusinessProcessRoutes.objects.filter(business_process_type=2).values(
                                     'person_agreement')]

        kwargs.update({"approving_person": approving_person_list})
        return kwargs

    def form_valid(self, form):
        if form.is_valid():
            form.save()
            notify_dict = {
                'name': 'team_create_approve',
                'document_type': 'CTO',
                'division_type': '2'
            }
            get_notify(CreatingTeam, Q(agreed=False), Notification, notify_dict, BusinessProcessDirection,
                       Q(business_process_type='2'), "person_agreement")
            notify_dict = {
                'name': 'team_check_hr',
                'document_type': 'CTO',
                'division_type': '2'
            }
            query = Q(agreed=True) & (Q(number='') | Q(scan_file=''))
            get_notify(CreatingTeam, query, Notification, notify_dict, BusinessProcessDirection,
                       Q(business_process_type='2'), "person_hr")
        return super().form_valid(form)


class CreatingTeamSetNumber(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):  # UpdateView
    model = CreatingTeam
    template_name = "hrdepartment_app/creatingteam_form_number.html"
    form_class = CreatingTeamSetNumberForm
    permission_required = "hrdepartment_app.change_creatingteam"
    success_url = reverse_lazy("hrdepartment_app:team_list")

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Присвоение номера - {self.get_object()}"
        return context

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        hr_person_list = [item['person_hr'] for item in
                          BusinessProcessRoutes.objects.filter(business_process_type=2).values(
                              'person_hr')]
        kwargs.update({"hr_person": hr_person_list})
        return kwargs

    def form_valid(self, form):
        if form.is_valid():
            form.save()

            notify_dict = {
                'name': 'team_check_hr',
                'document_type': 'CTO',
                'division_type': '2'
            }
            query = Q(agreed=True) & (Q(number='') | Q(scan_file=''))
            get_notify(CreatingTeam, query, Notification, notify_dict, BusinessProcessDirection,
                       Q(business_process_type='2'), "person_hr")

            notify_dict = {
                'name': 'team_check_clerk',
                'document_type': 'CTO',
                'division_type': '2'
            }
            query = Q(agreed=True) & ~Q(number='') & ~Q(scan_file='')
            get_notify(CreatingTeam, query, Notification, notify_dict, BusinessProcessDirection,
                       Q(business_process_type='2'), "person_hr")
        return super().form_valid(form)


class ExpensesList(LoginRequiredMixin, ListView):
    model = OfficialMemo
    template_name = "hrdepartment_app/expenses_list.html"

    def get(self, request, *args, **kwargs):
        query = Q()
        expenses_dicts = ApprovalOficialMemoProcess.objects.filter(
            Q(document__expenses=False) &
            Q(document__expenses_summ__gt=0) &
            Q(process_accepted=True)).values('document')
        expenses_list = [item['document'] for item in expenses_dicts]
        query &= Q(id__in=expenses_list)
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            search_list = ['type_trip', 'person__title',
                           'person__user_work_profile__job__name', 'place_production_activity__name',
                           'purpose_trip__title',
                           'period_from', 'period_for', 'accommodation',
                           'order__document_number', 'comments', 'period_from',
                           ]
            context = ajax_search(request, self, search_list, OfficialMemo, query)
            return JsonResponse(context, safe=False)
        return super(ExpensesList, self).get(request, *args, **kwargs)


def expenses_update(request, *args, **kwargs):
    obj = OfficialMemo.objects.get(pk=kwargs['pk'])
    obj.expenses = True
    obj.save()
    return redirect("hrdepartment_app:expenses_list")


# class TimeSheetCreateView(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
#     model = TimeSheet
#     form_class = TimeSheetForm  # Используем созданную форму
#     permission_required = "hrdepartment_app.create_timesheet"
#
#     def get_context_data(self, **kwargs):
#         data = super().get_context_data(**kwargs)
#         if self.request.POST:
#             data['report_cards'] = ReportCardFormSet(self.request.POST)
#         else:
#             data['report_cards'] = ReportCardFormSet()
#         return data
#
#     def form_valid(self, form):
#         context = self.get_context_data()
#         report_cards = context['report_cards']
#         for item in report_cards:
#             print(item)
#         self.object = form.save()
#         if report_cards.is_valid():
#             report_cards.instance = self.object
#             report_cards.save()
#         else:
#             print(report_cards.errors)
#         return super().form_valid(form)
#
#     def form_invalid(self, form):
#         print(form.errors)
#         return super().form_invalid(form)

class TimeSheetCreateView(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """Создает новый табель учета рабочего времени на МПД.

    Поддерживает сохранение в режиме черновика (мягкая валидация) и утверждение смены
    (строгая проверка времени работы и автоматическое подтверждение отметок DataBaseUserEvent).
    """

    model = TimeSheet
    form_class = TimeSheetForm
    permission_required = "hrdepartment_app.create_timesheet"

    def get_context_data(self, **kwargs):
        data = super().get_context_data(**kwargs)
        if self.request.POST:
            data['reportcard_formset'] = inlineformset_factory(TimeSheet, ReportCard, form=ReportCardForm, extra=1)(
                self.request.POST)
        else:
            data['reportcard_formset'] = inlineformset_factory(TimeSheet, ReportCard, form=ReportCardForm, extra=1)()
        data['all_employee'] = DataBaseUser.objects.filter(is_active=True).order_by('title', 'username')
        return data

    def form_valid(self, form):
        context = self.get_context_data()
        reportcard_formset = context['reportcard_formset']
        action = self.request.POST.get('form_action', 'save_draft')
        is_approve = (action == 'approve')

        if not reportcard_formset.is_valid():
            return self.form_invalid(form)

        # Валидация при утверждении табеля: проверяем обязательность и корректность времени
        if is_approve:
            has_errors = False
            has_employees = False
            for r_form in reportcard_formset:
                if r_form.cleaned_data.get('DELETE'):
                    continue
                emp = r_form.cleaned_data.get('employee')
                if emp:
                    has_employees = True
                    st = r_form.cleaned_data.get('start_time')
                    et = r_form.cleaned_data.get('end_time')
                    if not st:
                        r_form.add_error('start_time', 'Укажите время прихода')
                        has_errors = True
                    if not et:
                        r_form.add_error('end_time', 'Укажите время ухода')
                        has_errors = True
                    if st and et and st >= et:
                        r_form.add_error('end_time', 'Время окончания должно быть позже начала')
                        has_errors = True

            if not has_employees:
                form.add_error(None, 'Для утверждения табеля добавьте хотя бы одного сотрудника.')
                has_errors = True

            if has_errors:
                return self.form_invalid(form)

            form.instance.is_draft = False
        else:
            form.instance.is_draft = True

        self.object = form.save()
        reportcard_formset.instance = self.object
        self.save_formset(reportcard_formset)

        if is_approve:
            # Подтверждаем отметки сотрудников, включенных в табель
            included_user_ids = [
                r_form.cleaned_data['employee'].pk
                for r_form in reportcard_formset
                if r_form.cleaned_data.get('employee') and not r_form.cleaned_data.get('DELETE')
            ]
            if included_user_ids:
                DataBaseUserEvent.objects.filter(
                    date_marks=self.object.date,
                    place=self.object.time_sheets_place,
                    person_id__in=included_user_ids,
                ).update(checked=True)
            messages.success(self.request, "Табель успешно утвержден. Отметки сотрудников подтверждены.")
        else:
            messages.info(self.request, "Табель сохранен как черновик.")

        return super().form_valid(form)

    def save_formset(self, formset) -> None:
        """Сохраняет строки табеля с привязкой параметров МПД, типа записи и причины корректировки.

        Args:
            formset: Формсет строк учета рабочего времени ReportCard.
        """
        instances = formset.save(commit=False)
        reason_text = self.object.get_report_card_reason()
        for instance in instances:
            instance.report_card_day = self.object.date
            instance.sign_report_card = True
            instance.manual_input = True
            if not instance.record_type:
                instance.record_type = "13"
            instance.reason_adjustment = reason_text
            instance.save()
            if self.object.time_sheets_place:
                instance.place_report_card.set([self.object.time_sheets_place.pk])
        for deleted_obj in formset.deleted_objects:
            deleted_obj.delete()
        formset.save_m2m()

        # Гарантируем актуализацию реквизитов для всех сохраненных строк табеля
        self.object.report_cards.all().update(
            report_card_day=self.object.date,
            sign_report_card=True,
            manual_input=True,
            reason_adjustment=reason_text,
        )
        if self.object.time_sheets_place:
            for rc in self.object.report_cards.all():
                rc.place_report_card.set([self.object.time_sheets_place.pk])


@method_decorator(csrf_exempt, name='dispatch')
class GetUserEventsView(View):
    """Возвращает список отметок сотрудников на МПД за указанную дату из СКУД."""

    def post(self, request, *args, **kwargs) -> JsonResponse:
        """Обрабатывает AJAX-запрос на получение отметок сотрудников за дату и МПД.

        Args:
            request: Объект HTTP-запроса с параметрами 'date' (строка даты) и 'place_id' (ID МПД).
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы.

        Returns:
            JsonResponse: Список словарей с отметками сотрудников (person_id, user_id, person_name,
                person_fio, road, checked).
        """
        date_str = request.POST.get("date")
        place_id = request.POST.get("place_id")

        if not date_str or not place_id:
            return JsonResponse([], safe=False)

        events = (
            DataBaseUserEvent.objects.filter(date_marks=date_str, place_id=place_id)
            .select_related("person", "place")
            .order_by("person__title")
        )
        data = []
        for e in events:
            person_title = getattr(e.person, "title", "") or getattr(e.person, "username", "")
            data.append({
                "person_id": e.person_id,
                "user_id": e.person_id,
                "person_name": str(e.person),
                "person_fio": format_name_initials(person_title) if person_title else str(e.person),
                "road": bool(e.road),
                "checked": bool(e.checked),
            })
        return JsonResponse(data, safe=False)


@method_decorator(csrf_exempt, name='dispatch')
class GetTeamMembersView(View):
    """Возвращает список сотрудников действующей бригады на данном МПД из приказов CreatingTeam."""

    def post(self, request, *args, **kwargs) -> JsonResponse:
        """Обрабатывает AJAX-запрос на получение состава бригады строго в интервале приказа.

        Ищет неотмененные приказы CreatingTeam для указанного МПД, период действия которых
        (date_start <= target_date <= date_end) строго покрывает дату смены. Если приказ
        на указанную дату отсутствует, возвращает пустой список без неточных приближений.

        Args:
            request: Объект HTTP-запроса с параметрами 'date' (строка даты) и 'place_id' (ID МПД).
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы.

        Returns:
            JsonResponse: Словарь с полями 'senior_id', 'senior_name' и 'members'.
        """
        date_str = request.POST.get("date")
        place_id = request.POST.get("place_id")

        logger.info("[GetTeamMembersView] POST received date_str=%r, place_id=%r", date_str, place_id)

        empty_response = {
            "senior_id": None,
            "senior_name": "",
            "members": [],
        }

        if not date_str or not place_id:
            return JsonResponse(empty_response, safe=False)

        target_date = None
        clean_date_str = date_str.replace("г.", "").replace("г", "").strip() if date_str else ""
        for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%Y.%m.%d", "%d-%m-%Y"):
            try:
                target_date = datetime.strptime(clean_date_str, fmt).date()
                break
            except (ValueError, TypeError, AttributeError):
                continue

        if not target_date:
            logger.warning("[GetTeamMembersView] Could not parse date_str=%r", date_str)
            return JsonResponse(empty_response, safe=False)

        # Формируем условие поиска по МПД (поддерживаем ID и имя)
        place_filter = Q(place_id=place_id)
        if str(place_id).isdigit():
            place_filter |= Q(place__id=int(place_id))
        else:
            place_filter |= Q(place__name__icontains=place_id)

        # Поиск приказа, действующего СТРОГО на указанную дату смены (date_start <= target_date <= date_end)
        # Исключаем отмененные приказы (cancellation=False)
        teams = CreatingTeam.objects.filter(
            place_filter,
            Q(cancellation=False),
            Q(date_start__lte=target_date),
            Q(date_end__gte=target_date),
        ).prefetch_related("team_brigade", "senior_brigade").order_by("-date_create", "-id")

        if not teams.exists():
            logger.info(
                "[GetTeamMembersView] No active CreatingTeam found strictly covering date=%s for place_id=%r",
                target_date, place_id
            )
            return JsonResponse(empty_response, safe=False)

        senior_id = None
        senior_name = ""
        members_dict = {}
        for t in teams:
            if t.senior_brigade and not senior_id:
                senior_id = t.senior_brigade.pk
                senior_name = str(t.senior_brigade)
            if t.senior_brigade:
                members_dict[t.senior_brigade.pk] = t.senior_brigade
            for m in t.team_brigade.all():
                members_dict[m.pk] = m

        data = []
        for m in sorted(members_dict.values(), key=lambda u: getattr(u, "title", "") or str(u)):
            person_title = getattr(m, "title", "") or getattr(m, "username", "")
            data.append({
                "person_id": m.pk,
                "user_id": m.pk,
                "person_name": str(m),
                "person_fio": format_name_initials(person_title) if person_title else str(m),
            })

        response_data = {
            "senior_id": senior_id,
            "senior_name": senior_name,
            "members": data,
        }

        logger.info(
            "[GetTeamMembersView] Returning senior_id=%r, %d members for target_date=%s, place_id=%r",
            senior_id,
            len(data),
            target_date,
            place_id,
        )
        return JsonResponse(response_data, safe=False)


class TimeSheetUpdateView(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """Редактирует существующий табель учета рабочего времени на МПД."""

    model = TimeSheet
    form_class = TimeSheetForm
    permission_required = "hrdepartment_app.change_timesheet"

    def get_context_data(self, **kwargs):
        data = super().get_context_data(**kwargs)
        if self.request.POST:
            data['reportcard_formset'] = inlineformset_factory(TimeSheet, ReportCard, form=ReportCardForm, extra=1)(
                self.request.POST, instance=self.object)
        else:
            data['reportcard_formset'] = inlineformset_factory(TimeSheet, ReportCard, form=ReportCardForm, extra=1)(
                instance=self.object)
        data['all_employee'] = DataBaseUser.objects.filter(is_active=True).order_by('title', 'username')
        return data

    def form_valid(self, form):
        context = self.get_context_data()
        reportcard_formset = context['reportcard_formset']
        action = self.request.POST.get('form_action', 'save_draft')
        is_approve = (action == 'approve')

        if not reportcard_formset.is_valid():
            return self.form_invalid(form)

        # Валидация при утверждении табеля
        if is_approve:
            has_errors = False
            has_employees = False
            for r_form in reportcard_formset:
                if r_form.cleaned_data.get('DELETE'):
                    continue
                emp = r_form.cleaned_data.get('employee')
                if emp:
                    has_employees = True
                    st = r_form.cleaned_data.get('start_time')
                    et = r_form.cleaned_data.get('end_time')
                    if not st:
                        r_form.add_error('start_time', 'Укажите время прихода')
                        has_errors = True
                    if not et:
                        r_form.add_error('end_time', 'Укажите время ухода')
                        has_errors = True
                    if st and et and st >= et:
                        r_form.add_error('end_time', 'Время окончания должно быть позже начала')
                        has_errors = True

            if not has_employees:
                form.add_error(None, 'Для утверждения табеля добавьте хотя бы одного сотрудника.')
                has_errors = True

            if has_errors:
                return self.form_invalid(form)

            form.instance.is_draft = False
        else:
            form.instance.is_draft = True

        self.object = form.save()
        reportcard_formset.instance = self.object
        self.save_formset(reportcard_formset)

        if is_approve:
            included_user_ids = [
                r_form.cleaned_data['employee'].pk
                for r_form in reportcard_formset
                if r_form.cleaned_data.get('employee') and not r_form.cleaned_data.get('DELETE')
            ]
            if included_user_ids:
                DataBaseUserEvent.objects.filter(
                    date_marks=self.object.date,
                    place=self.object.time_sheets_place,
                    person_id__in=included_user_ids,
                ).update(checked=True)
            messages.success(self.request, "Табель успешно утвержден. Отметки сотрудников подтверждены.")
        else:
            messages.info(self.request, "Табель сохранен как черновик.")

        return super().form_valid(form)

    def save_formset(self, formset) -> None:
        """Сохраняет строки табеля с привязкой параметров МПД, типа записи и причины корректировки.

        Args:
            formset: Формсет строк учета рабочего времени ReportCard.
        """
        instances = formset.save(commit=False)
        reason_text = self.object.get_report_card_reason()
        for instance in instances:
            instance.report_card_day = self.object.date
            instance.sign_report_card = True
            instance.manual_input = True
            if not instance.record_type:
                instance.record_type = "13"
            instance.reason_adjustment = reason_text
            instance.save()
            if self.object.time_sheets_place:
                instance.place_report_card.set([self.object.time_sheets_place.pk])
        for deleted_obj in formset.deleted_objects:
            deleted_obj.delete()
        formset.save_m2m()

        # Гарантируем актуализацию реквизитов для всех сохраненных строк табеля
        self.object.report_cards.all().update(
            report_card_day=self.object.date,
            sign_report_card=True,
            manual_input=True,
            reason_adjustment=reason_text,
        )
        if self.object.time_sheets_place:
            for rc in self.object.report_cards.all():
                rc.place_report_card.set([self.object.time_sheets_place.pk])


@login_required
@require_POST
def filter_outfit_cards(request):
    time_sheets_place_id = request.POST.get('time_sheets_place')
    if time_sheets_place_id:
        outfit_cards = OutfitCard.objects.filter(outfit_card_place=time_sheets_place_id)
        data = [{'id': oc.pk, 'name': oc.outfit_card_number} for oc in outfit_cards]
        return JsonResponse(data, safe=False)
    return JsonResponse([], safe=False)


class TimeSheetDetailView(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    model = TimeSheet
    permission_required = "hrdepartment_app.view_timesheet"


class TimeSheetListView(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    model = TimeSheet
    permission_required = "hrdepartment_app.view_timesheet"
    context_object_name = 'timesheets'

    def get(self, request, *args, **kwargs):
        query = Q()
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            search_list = ['date', 'employee__title',
                           'time_sheets_place__name', 'notes', ]
            context = ajax_search(request, self, search_list, TimeSheet, query)
            return JsonResponse(context, safe=False)
        return super(TimeSheetListView, self).get(request, *args, **kwargs)


class TimeSheetDeleteView(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):
    model = TimeSheet
    success_url = reverse_lazy('hrdepartment_app:timesheet_list')
    permission_required = "hrdepartment_app.delete_timesheet"


class OutfitCardReportView(PermissionRequiredMixin, LoginRequiredMixin):
    model = OutfitCard
    permission_required = "hrdepartment_app.view_outfitcard"
    template_name = 'hrdepartment_app/outfit_card_report.html'
    context_object_name = 'outfit_cards'

    def get_context_data(self, **kwargs):
        context = super(OutfitCardReportView, self).get_context_data(**kwargs)
        # context['outfit_cards'] = OutfitCard.objects.filter(employee=self.request.user)
        return context


# Журнал карт-наряда
class OutfitCardCreateView(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    model = OutfitCard
    form_class = OutfitCardForm
    success_url = reverse_lazy('hrdepartment_app:outfit_card_list')
    permission_required = "hrdepartment_app.create_outfitcard"

    def get_form_kwargs(self):
        kwargs = super(OutfitCardCreateView, self).get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs


class OutfitCardUpdateView(PermissionRequiredMixin, LoginRequiredMixin,
                           UpdateView):  # UserPassesTestMixin, UpdateView):
    model = OutfitCard
    form_class = OutfitCardForm
    success_url = reverse_lazy('hrdepartment_app:outfit_card_list')
    permission_required = "hrdepartment_app.change_outfitcard"

    def get_form_kwargs(self):
        kwargs = super(OutfitCardUpdateView, self).get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    # def test_func(self):
    #     # Проверка, что текущий пользователь является автором карты-наряда
    #     return self.request.user == self.get_object().employee


class OutfitCardDetailView(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    """Детальное представление карты-наряда на ТО ВС (ФАП-145)."""

    model = OutfitCard
    permission_required = "hrdepartment_app.view_outfitcard"

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст детальной карточки, включая аудит табеля оснащения СИ."""
        context = super().get_context_data(**kwargs)
        outfit_card = self.object

        from hrdepartment_app.services.outfit_card_release_service import (
            get_outfit_card_equipment_summary,
            get_outfit_card_requirements_allocation,
        )

        context["equipment_summary"] = get_outfit_card_equipment_summary(outfit_card)
        context["requirements_allocation"] = get_outfit_card_requirements_allocation(outfit_card)
        context["title"] = f"Карта-наряд № {outfit_card.outfit_card_number}"
        return context


class OutfitCardDeleteView(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):
    model = OutfitCard
    success_url = reverse_lazy('hrdepartment_app:outfit_card_list')
    permission_required = "hrdepartment_app.delete_outfitcard"

    # def test_func(self):
    #     # Проверка, что текущий пользователь является автором карты-наряда
    #     return self.request.user == self.get_object().employee


class OutfitCardListView(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    model = OutfitCard
    context_object_name = 'outfit_cards'
    permission_required = "hrdepartment_app.view_outfitcard"

    def get(self, request, *args, **kwargs):
        query = Q()
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            search_list = ['outfit_card_date', 'air_board__registration_number', 'works',
                           'outfit_card_number', 'workers', 'employee__title']
            context = ajax_search(request, self, search_list, OutfitCard, query)
            return JsonResponse(context, safe=False)
        return super(OutfitCardListView, self).get(request, *args, **kwargs)


@login_required
def acknowledge_document(request):
    content_type_id = request.POST.get('content_type_id')
    object_id = request.POST.get('object_id')
    user = request.user

    try:
        content_type = ContentType.objects.get_for_id(content_type_id)
        document = content_type.get_object_for_this_type(pk=object_id)
    except (ContentType.DoesNotExist, document.DoesNotExist):
        return JsonResponse({'success': False, 'error': 'Document not found'}, status=404)

    acknowledgment, created = DocumentAcknowledgment.objects.get_or_create(
        document_type=content_type,
        document_id=object_id,
        user=user
    )

    if created:
        return JsonResponse({'success': True})
    else:
        return JsonResponse({'success': False, 'error': 'Acknowledgment already exists'})


@require_POST
@login_required
def unacknowledge_document(request):
    content_type_id = request.POST.get('content_type_id')
    object_id = request.POST.get('object_id')
    user = request.user

    try:
        content_type = ContentType.objects.get_for_id(content_type_id)
        document = content_type.get_object_for_this_type(pk=object_id)
    except (ContentType.DoesNotExist, document.DoesNotExist):
        return JsonResponse({'success': False, 'error': 'Документ не найден'}, status=404)

    acknowledgment = DocumentAcknowledgment.objects.filter(
        document_type=content_type,
        document_id=object_id,
        user=user
    ).first()

    if acknowledgment:
        if acknowledgment.acknowledgment_date.date() == datetime.today().date():
            acknowledgment.delete()
            return JsonResponse({'success': True})
        else:
            return JsonResponse({'success': False, 'error': 'Нельзя отменить ознакомление с документом'})
    else:
        return JsonResponse({'success': False, 'error': 'Ознакомление с документом не найдено'})


def _build_seasonality_metrics(
    main_counts: list[int],
    other_counts: list[int],
    planned_counts: list[int],
    month_names_ru: list[str],
) -> dict:
    """Вычисляет отклонения, средние значения и анализ перегрузок по 12 месяцам."""
    deviation_main = []
    for main, planned in zip(main_counts, planned_counts):
        if planned != 0:
            deviation_main.append(round((main - planned) / planned * 100, 2))
        else:
            deviation_main.append(0 if main == 0 else 100)

    total_actual_counts = [main + other for main, other in zip(main_counts, other_counts)]

    overload_analysis = []
    for month_name, planned, main, other in zip(
        month_names_ru,
        planned_counts,
        main_counts,
        other_counts,
    ):
        if planned == 0:
            status = "⚠️ Нет плана"
            reason = "Не запланировано ни одного отпуска"
        elif main > planned * 1.3:
            status = "⚠️ Частичный перегруз"
            reason = f"Основных отпусков на {round((main / planned - 1) * 100)}% больше плана"
        elif main + other > planned * 1.5:
            status = "❌ Перегруз"
            reason = "Общее количество отпусков значительно превышает план"
        else:
            status = "✅ Норма"
            reason = "В пределах плановых значений"

        overload_analysis.append({
            "month": month_name,
            "status": status,
            "reason": reason,
            "planned": planned,
            "main": main,
            "other": other,
        })

    avg_main = round(sum(main_counts) / 12, 2)
    avg_other = round(sum(other_counts) / 12, 2)
    avg_planned = round(sum(planned_counts) / 12, 2)

    return {
        "main_counts": main_counts,
        "other_counts": other_counts,
        "planned_counts": planned_counts,
        "total_actual_counts": total_actual_counts,
        "deviation_main": deviation_main,
        "overload_analysis": overload_analysis,
        "total_overloads": sum(1 for x in overload_analysis if "перегруз" in x["status"].lower()),
        "avg_main": avg_main,
        "avg_other": avg_other,
        "avg_planned": avg_planned,
        "total_planned": sum(planned_counts),
        "total_main": sum(main_counts),
        "total_other": sum(other_counts),
        "total_actual": sum(total_actual_counts),
    }


@login_required
@report_access_required("seasonality_report")
def seasonality_report(request):
    """Формирует отчет по сезонности отпусков и перегрузкам по месяцам года."""
    selected_year = request.GET.get("year")
    current_year = datetime.now().year
    years = list(range(current_year - 5, current_year + 2))
    selected_year = int(selected_year) if selected_year and selected_year.isdigit() else current_year

    if not _is_report_submitted(request, ("year",)):
        return render(request, "hrdepartment_app/seasonality_report.html", {
            "is_submitted": False,
            "years": years,
            "selected_year": selected_year,
            "months": [],
            "months_json": "[]",
            "planned_counts": [],
            "main_counts": [],
            "other_counts": [],
            "category_reports": [],
            "category_charts_json": "[]",
            "overload_analysis": [],
            "total_planned": 0,
            "total_main": 0,
            "total_other": 0,
            "total_actual": 0,
            "total_overloads": 0,
            "avg_main": 0,
            "avg_other": 0,
        })

    main_codes = {"2", "3"}
    other_codes = {"4", "5", "6", "7", "8", "9", "10", "11", "12", "19"}
    planned_code = "18"
    all_codes = main_codes | other_codes | {planned_code}

    active_categories = list(
        StaffCategory.objects.filter(is_active=True).order_by("sort_order", "name")
    )
    other_cat = next((c for c in active_categories if c.short_name == "Прочий персонал"), None)

    cat_buckets = {
        cat.pk: {
            "id": str(cat.pk),
            "short_name": cat.short_name,
            "name": cat.name,
            "main": [0] * 12,
            "other": [0] * 12,
            "planned": [0] * 12,
        }
        for cat in active_categories
    }
    unassigned_bucket = {
        "id": "none",
        "short_name": "Без категории",
        "name": "Сотрудники без назначенной категории",
        "main": [0] * 12,
        "other": [0] * 12,
        "planned": [0] * 12,
    }

    main_counts = [0] * 12
    other_counts = [0] * 12
    planned_counts = [0] * 12

    year_start = date(selected_year, 1, 1)
    year_end = date(selected_year, 12, 31)

    grouped_rows = (
        ReportCard.objects.filter(
            report_card_day__range=(year_start, year_end),
            record_type__in=all_codes,
        )
        .annotate(m=ExtractMonth("report_card_day"))
        .values(
            "m",
            "record_type",
            "employee__user_work_profile__staff_category_id",
            "employee__user_work_profile__job__staff_category_id",
        )
        .annotate(cnt=Count("id"))
    )

    for row in grouped_rows:
        m = row["m"]
        if not m or not (1 <= m <= 12):
            continue
        m_idx = m - 1
        rtype = row["record_type"]
        cnt = row["cnt"] or 0
        resolved_cat_id = (
            row["employee__user_work_profile__staff_category_id"]
            or row["employee__user_work_profile__job__staff_category_id"]
        )
        if resolved_cat_id in cat_buckets:
            target_bucket = cat_buckets[resolved_cat_id]
        elif other_cat is not None:
            target_bucket = cat_buckets[other_cat.pk]
        else:
            target_bucket = unassigned_bucket

        if rtype in main_codes:
            main_counts[m_idx] += cnt
            target_bucket["main"][m_idx] += cnt
        elif rtype in other_codes:
            other_counts[m_idx] += cnt
            target_bucket["other"][m_idx] += cnt
        elif rtype == planned_code:
            planned_counts[m_idx] += cnt
            target_bucket["planned"][m_idx] += cnt

    month_names_ru = [
        "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
        "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
    ]

    overall_metrics = _build_seasonality_metrics(main_counts, other_counts, planned_counts, month_names_ru)

    category_reports = []
    for bucket in cat_buckets.values():
        metrics = _build_seasonality_metrics(bucket["main"], bucket["other"], bucket["planned"], month_names_ru)
        category_reports.append({
            "id": bucket["id"],
            "short_name": bucket["short_name"],
            "name": bucket["name"],
            **metrics,
        })

    if any(unassigned_bucket["main"]) or any(unassigned_bucket["other"]) or any(unassigned_bucket["planned"]):
        metrics = _build_seasonality_metrics(
            unassigned_bucket["main"],
            unassigned_bucket["other"],
            unassigned_bucket["planned"],
            month_names_ru,
        )
        category_reports.append({
            "id": unassigned_bucket["id"],
            "short_name": unassigned_bucket["short_name"],
            "name": unassigned_bucket["name"],
            **metrics,
        })

    category_charts_payload = [
        {
            "id": item["id"],
            "planned": item["planned_counts"],
            "main": item["main_counts"],
            "other": item["other_counts"],
        }
        for item in category_reports
    ]

    context = {
        "is_submitted": True,
        "months": month_names_ru,
        "months_labels": month_names_ru,
        "months_json": json.dumps(month_names_ru, ensure_ascii=False),
        "years": years,
        "selected_year": selected_year,
        **overall_metrics,
        "category_reports": category_reports,
        "category_charts_json": json.dumps(category_charts_payload, ensure_ascii=False),
    }
    return render(request, "hrdepartment_app/seasonality_report.html", context)


@login_required
@report_access_required("seasonality_report", action="export")
def export_seasonality_data(request):
    selected_year = request.GET.get("year")
    if not selected_year or not selected_year.isdigit():
        selected_year = datetime.now().year
    else:
        selected_year = int(selected_year)

    year_start = date(selected_year, 1, 1)
    year_end = date(selected_year, 12, 31)

    grouped = (
        ReportCard.objects.filter(
            report_card_day__range=(year_start, year_end),
            record_type__in=["2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "19"],
        )
        .annotate(m=ExtractMonth("report_card_day"))
        .values("m")
        .annotate(cnt=Count("id"))
    )
    vacation_counts = [0] * 12
    for row in grouped:
        if row["m"] and 1 <= row["m"] <= 12:
            vacation_counts[row["m"] - 1] = row["cnt"]

    output = StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["Месяц", "Количество отпусков (чел.-дн.)"])
    month_names_ru = [
        "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
        "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
    ]
    for idx, count in enumerate(vacation_counts):
        writer.writerow([month_names_ru[idx], count])

    response = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="vacation_seasonality_{selected_year}.csv"'
    return response


@login_required
@report_access_required("absence_analysis")
def absence_analysis(request):
    """Формирует сводный отчет по пропускам работы, больничным и отгулам сотрудников."""
    absence_types = ["4", "7", "9", "16", "17", "20"]

    selected_year = (request.GET.get("year") or "").strip()
    selected_month = (request.GET.get("month") or "").strip()

    months = [
        {"value": "1", "name": "Январь"},
        {"value": "2", "name": "Февраль"},
        {"value": "3", "name": "Март"},
        {"value": "4", "name": "Апрель"},
        {"value": "5", "name": "Май"},
        {"value": "6", "name": "Июнь"},
        {"value": "7", "name": "Июль"},
        {"value": "8", "name": "Август"},
        {"value": "9", "name": "Сентябрь"},
        {"value": "10", "name": "Октябрь"},
        {"value": "11", "name": "Ноябрь"},
        {"value": "12", "name": "Декабрь"},
    ]
    current_year = datetime.now().year
    years = list(range(current_year - 5, current_year + 2))

    if not _is_report_submitted(request, ("year", "month")):
        return render(request, "hrdepartment_app/absence_analysis.html", {
            "is_submitted": False,
            "employee_absences": [],
            "employees_count": 0,
            "total_absences_sum": 0,
            "total_sick_sum": 0,
            "total_timeoff_sum": 0,
            "top_chart_json": "{}",
            "selected_year": str(current_year),
            "selected_month": "",
            "months": months,
            "years": years,
        })

    absences = ReportCard.objects.filter(record_type__in=absence_types).exclude(employee__is_active=False)
    if selected_year.isdigit():
        y_int = int(selected_year)
        if selected_month.isdigit() and 1 <= int(selected_month) <= 12:
            m_int = int(selected_month)
            first_day, last_day = get_first_and_last_day(y_int, m_int)
            absences = absences.filter(report_card_day__range=(first_day, last_day))
        else:
            absences = absences.filter(report_card_day__range=(date(y_int, 1, 1), date(y_int, 12, 31)))
    elif selected_month.isdigit() and 1 <= int(selected_month) <= 12:
        absences = absences.filter(report_card_day__month=int(selected_month))

    employee_absences = list(
        absences.values(
            "employee__username", "employee__first_name", "employee__last_name", "employee__surname"
        )
        .annotate(
            total_absences=Count("id"),
            sick_leaves=Count("id", filter=Q(record_type="4")),
            time_offs=Count("id", filter=Q(record_type__in=["7", "9", "16", "17", "20"])),
        )
        .order_by("-total_absences")
    )

    total_absences_sum = sum(e["total_absences"] for e in employee_absences)
    total_sick_sum = sum(e["sick_leaves"] for e in employee_absences)
    total_timeoff_sum = sum(e["time_offs"] for e in employee_absences)

    top_15 = employee_absences[:15]
    top_chart_payload = {
        "labels": [
            f"{e['employee__last_name'] or ''} {(e['employee__first_name'] or '')[:1]}.".strip()
            or e["employee__username"]
            for e in top_15
        ],
        "sick": [e["sick_leaves"] for e in top_15],
        "timeoff": [e["time_offs"] for e in top_15],
    }

    context = {
        "is_submitted": True,
        "employee_absences": employee_absences,
        "employees_count": len(employee_absences),
        "total_absences_sum": total_absences_sum,
        "total_sick_sum": total_sick_sum,
        "total_timeoff_sum": total_timeoff_sum,
        "top_chart_json": json.dumps(top_chart_payload, ensure_ascii=False),
        "selected_year": selected_year,
        "selected_month": selected_month,
        "months": months,
        "years": years,
    }
    return render(request, "hrdepartment_app/absence_analysis.html", context)


@login_required
@report_access_required("absence_analysis", action="export")
def export_absence_data(request):
    """Экспортирует данные по пропускам сотрудников в CSV-файл."""
    absence_types = ["4", "7", "9", "16", "17", "20"]

    selected_year = (request.GET.get("year") or "").strip()
    selected_month = (request.GET.get("month") or "").strip()

    months = [
        {"value": "1", "name": "Январь"},
        {"value": "2", "name": "Февраль"},
        {"value": "3", "name": "Март"},
        {"value": "4", "name": "Апрель"},
        {"value": "5", "name": "Май"},
        {"value": "6", "name": "Июнь"},
        {"value": "7", "name": "Июль"},
        {"value": "8", "name": "Август"},
        {"value": "9", "name": "Сентябрь"},
        {"value": "10", "name": "Октябрь"},
        {"value": "11", "name": "Ноябрь"},
        {"value": "12", "name": "Декабрь"},
    ]
    current_year = datetime.now().year
    years = list(range(current_year - 5, current_year + 2))

    if not _is_report_submitted(request, ("year", "month")):
        return render(request, "hrdepartment_app/absence_analysis.html", {
            "is_submitted": False,
            "employee_absences": [],
            "employees_count": 0,
            "total_absences_sum": 0,
            "total_sick_sum": 0,
            "total_timeoff_sum": 0,
            "top_chart_json": "{}",
            "selected_year": str(current_year),
            "selected_month": "",
            "months": months,
            "years": years,
        })

    absences = ReportCard.objects.filter(record_type__in=absence_types).exclude(employee__is_active=False)
    if selected_year.isdigit():
        y_int = int(selected_year)
        if selected_month.isdigit() and 1 <= int(selected_month) <= 12:
            first_day, last_day = get_first_and_last_day(y_int, int(selected_month))
            absences = absences.filter(report_card_day__range=(first_day, last_day))
        else:
            absences = absences.filter(report_card_day__range=(date(y_int, 1, 1), date(y_int, 12, 31)))
    elif selected_month.isdigit() and 1 <= int(selected_month) <= 12:
        absences = absences.filter(report_card_day__month=int(selected_month))

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="absence_data_{selected_year}_{selected_month}.csv"'
    response.write("\ufeff")

    writer = csv.writer(response, delimiter=";")
    writer.writerow(["ФИО", "Количество пропусков", "Больничные", "Отгулы"])

    employee_absences = (
        absences.values("employee__username", "employee__first_name", "employee__last_name", "employee__surname")
        .annotate(
            total_absences=Count("id"),
            sick_leaves=Count("id", filter=Q(record_type="4")),
            time_offs=Count("id", filter=Q(record_type__in=["7", "9", "16", "17", "20"])),
        )
        .order_by("-total_absences")
    )

    for emp in employee_absences:
        fio = " ".join(p for p in [emp["employee__last_name"], emp["employee__first_name"], emp["employee__surname"]] if p)
        writer.writerow([fio or emp["employee__username"], emp["total_absences"], emp["sick_leaves"], emp["time_offs"]])

    return response


@login_required
@report_access_required("absence_analysis")
def employee_absence_details(request, username):
    """Отображает детальную историю пропусков сотрудника с группировкой в непрерывные диапазоны дат."""
    absence_types = ["4", "7", "9", "16", "17", "20"]

    selected_year = (request.GET.get("year") or "").strip()
    selected_month = (request.GET.get("month") or "").strip()

    employee = DataBaseUser.objects.filter(username=username).first()

    absences = (
        ReportCard.objects.select_related("employee")
        .filter(employee__username=username, record_type__in=absence_types)
        .exclude(employee__is_active=False)
        .order_by("report_card_day", "id")
    )
    if selected_year.isdigit():
        y_int = int(selected_year)
        if selected_month.isdigit() and 1 <= int(selected_month) <= 12:
            first_day, last_day = get_first_and_last_day(y_int, int(selected_month))
            absences = absences.filter(report_card_day__range=(first_day, last_day))
        else:
            absences = absences.filter(report_card_day__range=(date(y_int, 1, 1), date(y_int, 12, 31)))
    elif selected_month.isdigit() and 1 <= int(selected_month) <= 12:
        absences = absences.filter(report_card_day__month=int(selected_month))

    absences_asc = list(absences)
    if employee is None and absences_asc:
        employee = absences_asc[0].employee

    # Группировка последовательных календарных дней одного типа пропуска в непрерывные диапазоны
    ranges = []
    seen_day_types = set()
    for card in absences_asc:
        day = card.report_card_day
        rtype = card.record_type
        if not day or (day, rtype) in seen_day_types:
            continue
        seen_day_types.add((day, rtype))
        label = card.get_record_type_display()
        if (
            ranges
            and ranges[-1]["record_type_code"] == rtype
            and day == ranges[-1]["end_date"] + timedelta(days=1)
        ):
            ranges[-1]["end_date"] = day
            ranges[-1]["days_count"] = (day - ranges[-1]["start_date"]).days + 1
            ranges[-1]["is_single_day"] = False
        else:
            ranges.append({
                "record_type_code": rtype,
                "record_type_label": label,
                "is_sick": rtype == "4",
                "start_date": day,
                "end_date": day,
                "days_count": 1,
                "is_single_day": True,
            })

    ranges.sort(key=lambda r: r["start_date"], reverse=True)

    total_days = sum(r["days_count"] for r in ranges)
    total_periods = len(ranges)
    sick_days = sum(r["days_count"] for r in ranges if r["is_sick"])
    sick_periods = sum(1 for r in ranges if r["is_sick"])
    timeoff_days = total_days - sick_days
    timeoff_periods = total_periods - sick_periods

    type_agg = defaultdict(lambda: {"days": 0, "periods": 0, "is_sick": False})
    for r in ranges:
        bucket = type_agg[r["record_type_label"]]
        bucket["days"] += r["days_count"]
        bucket["periods"] += 1
        bucket["is_sick"] = r["is_sick"]
    type_summary = sorted(
        [
            {"label": lbl, "days": v["days"], "periods": v["periods"], "is_sick": v["is_sick"]}
            for lbl, v in type_agg.items()
        ],
        key=lambda x: x["days"],
        reverse=True,
    )

    context = {
        "ranges": ranges,
        "absences": list(reversed(absences_asc)),
        "employee": employee,
        "selected_year": selected_year,
        "selected_month": selected_month,
        "total_days": total_days,
        "total_periods": total_periods,
        "sick_days": sick_days,
        "sick_periods": sick_periods,
        "timeoff_days": timeoff_days,
        "timeoff_periods": timeoff_periods,
        "type_summary": type_summary,
    }
    return render(request, "hrdepartment_app/employee_absence_details.html", context)


@login_required
@report_access_required("weekday_analysis")
def weekday_analysis(request):
    """Анализ распределения отгулов по дням недели за выбранный год."""
    from django.db.models.functions import ExtractWeekDay

    selected_year = request.GET.get("year")
    current_year = datetime.now().year
    years = list(range(current_year - 5, current_year + 2))
    selected_year = int(selected_year) if selected_year and selected_year.isdigit() else current_year

    if not _is_report_submitted(request, ("year",)):
        return render(request, "hrdepartment_app/weekday_analysis.html", {
            "is_submitted": False,
            "weekdays": [],
            "weekdays_json": "[]",
            "leave_counts": [],
            "weekday_rows": [],
            "total_leaves": 0,
            "years": years,
            "selected_year": selected_year,
            "avg_leave_per_weekday": 0,
            "most_popular_day": "—",
        })

    # Django ExtractWeekDay: 1=Вс, 2=Пн, 3=Вт, 4=Ср, 5=Чт, 6=Пт, 7=Сб
    iso_map = {2: 0, 3: 1, 4: 2, 5: 3, 6: 4, 7: 5, 1: 6}
    leave_counts = [0] * 7

    grouped = (
        ReportCard.objects.filter(
            report_card_day__range=(date(selected_year, 1, 1), date(selected_year, 12, 31)),
            record_type="20",
        )
        .exclude(employee__is_active=False)
        .annotate(wd=ExtractWeekDay("report_card_day"))
        .values("wd")
        .annotate(cnt=Count("id"))
    )
    for row in grouped:
        idx = iso_map.get(row["wd"])
        if idx is not None:
            leave_counts[idx] = row["cnt"] or 0

    weekdays_short = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    weekdays_full = [
        "Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"
    ]
    total_leaves = sum(leave_counts)
    avg_leave_per_weekday = round(total_leaves / 7.0, 2) if total_leaves else 0.0
    max_cnt = max(leave_counts) if leave_counts else 0
    most_popular_idx = leave_counts.index(max_cnt) if max_cnt > 0 else 0
    most_popular_day = weekdays_full[most_popular_idx] if max_cnt > 0 else "—"

    weekday_rows = [
        {
            "short": weekdays_short[i],
            "full": weekdays_full[i],
            "count": leave_counts[i],
            "share": round((leave_counts[i] / total_leaves) * 100, 1) if total_leaves else 0.0,
            "is_peak": max_cnt > 0 and leave_counts[i] == max_cnt,
        }
        for i in range(7)
    ]

    context = {
        "is_submitted": True,
        "weekdays": weekdays_short,
        "weekdays_json": json.dumps(weekdays_short, ensure_ascii=False),
        "leave_counts": leave_counts,
        "weekday_rows": weekday_rows,
        "total_leaves": total_leaves,
        "years": years,
        "selected_year": selected_year,
        "avg_leave_per_weekday": avg_leave_per_weekday,
        "most_popular_day": most_popular_day,
    }
    return render(request, "hrdepartment_app/weekday_analysis.html", context)


@login_required
@report_access_required("time_distribution")
def time_distribution(request):
    """Формирует отчет и диаграмму распределения типов рабочего времени (SQL-агрегация без N+1)."""
    selected_year = request.GET.get("year")
    current_year = datetime.now().year
    years = list(range(current_year - 5, current_year + 2))
    selected_year = int(selected_year) if selected_year and selected_year.isdigit() else current_year

    if not _is_report_submitted(request, ("year",)):
        return render(request, "hrdepartment_app/time_distribution.html", {
            "is_submitted": False,
            "time_types": [],
            "time_types_json": "[]",
            "time_counts": [],
            "counts": [],
            "summary_rows": [],
            "total_records": 0,
            "employees_count": 0,
            "years": years,
            "selected_year": selected_year,
            "employee_rows": [],
        })

    year_start = date(selected_year, 1, 1)
    year_end = date(selected_year, 12, 31)

    record_type_labels = dict(ReportCard._meta.get_field("record_type").choices)

    grouped = list(
        ReportCard.objects.filter(report_card_day__range=(year_start, year_end))
        .values("employee_id", "record_type")
        .annotate(cnt=Count("id"))
    )

    time_counts = defaultdict(int)
    emp_counts = defaultdict(dict)
    emp_ids = set()

    for row in grouped:
        rtype_code = row["record_type"]
        label = record_type_labels.get(rtype_code, str(rtype_code))
        cnt = row["cnt"] or 0
        time_counts[label] += cnt
        emp_id = row["employee_id"]
        if emp_id:
            emp_ids.add(emp_id)
            emp_counts[emp_id][label] = emp_counts[emp_id].get(label, 0) + cnt

    sorted_types = sorted(time_counts.items(), key=lambda kv: kv[1], reverse=True)
    time_types = [k for k, _ in sorted_types]
    counts = [v for _, v in sorted_types]
    total_records = sum(counts)

    users_map = DataBaseUser.objects.in_bulk(emp_ids)
    employee_rows = []
    for emp_id, data in emp_counts.items():
        user_obj = users_map.get(emp_id)
        if not user_obj:
            continue
        row_total = sum(data.values())
        employee_rows.append({
            "employee_name": str(user_obj),
            "counts_list": [data.get(t, 0) for t in time_types],
            "total": row_total,
        })
    employee_rows.sort(key=lambda r: r["employee_name"])

    summary_rows = [
        {
            "label": t,
            "count": c,
            "share": round((c / total_records) * 100, 1) if total_records else 0.0,
        }
        for t, c in sorted_types
    ]

    context = {
        "is_submitted": True,
        "time_types": time_types,
        "time_types_json": json.dumps(time_types, ensure_ascii=False),
        "time_counts": counts,
        "counts": counts,
        "summary_rows": summary_rows,
        "total_records": total_records,
        "employees_count": len(employee_rows),
        "years": years,
        "selected_year": selected_year,
        "employee_rows": employee_rows,
    }
    return render(request, "hrdepartment_app/time_distribution.html", context)


@login_required
@report_access_required("time_distribution", action="export")
def export_time_distribution(request):
    """Экспортирует агрегированное распределение типов рабочего времени в CSV-файл."""
    selected_year = request.GET.get("year")
    if not selected_year or not selected_year.isdigit():
        selected_year = datetime.now().year
    else:
        selected_year = int(selected_year)

    record_type_labels = dict(ReportCard._meta.get_field("record_type").choices)
    grouped = (
        ReportCard.objects.filter(
            report_card_day__range=(date(selected_year, 1, 1), date(selected_year, 12, 31))
        )
        .values("record_type")
        .annotate(cnt=Count("id"))
        .order_by("-cnt")
    )

    output = StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["Тип времени", "Количество событий"])
    for row in grouped:
        label = record_type_labels.get(row["record_type"], str(row["record_type"]))
        writer.writerow([label, row["cnt"]])

    response = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="time_distribution_{selected_year}.csv"'
    return response


# @login_required
# def management_dashboard(request):
#     # Получаем текущую дату
#     now = timezone.now()
#
#     # Получаем параметры фильтрации
#     selected_year = request.GET.get('year', now.year)
#     selected_month = request.GET.get('month')
#
#     try:
#         selected_year = int(selected_year)
#     except (ValueError, TypeError):
#         selected_year = now.year
#
#     # Базовый запрос с фильтрацией по году
#     queryset = OfficialMemo.objects.filter(date_of_creation__year=selected_year)
#
#     # Основные метрики (без фильтрации по месяцу)
#     total_trips = queryset.count()
#     active_trips = queryset.filter(
#         Q(period_from__lte=now) & Q(period_for__gte=now)
#     ).count()
#     total_expenses = queryset.aggregate(Sum('expenses_summ'))['expenses_summ__sum'] or 0
#
#     # Аналитика по типам (без фильтрации по месяцу)
#     trip_types = queryset.values('type_trip').annotate(
#         count=Count('id'),
#         total_expenses=Sum('expenses_summ')
#     )
#
#     # Статусы документов (без фильтрации по месяцу)
#     status_stats = {
#         'awaiting_approval': ApprovalOficialMemoProcess.objects.filter(
#             document__in=queryset,
#             submit_for_approval=True,
#             document_not_agreed=False
#         ).count(),
#         'approved': ApprovalOficialMemoProcess.objects.filter(
#             document__in=queryset,
#             document_not_agreed=True
#         ).count(),
#         'rejected': ApprovalOficialMemoProcess.objects.filter(
#             document__in=queryset,
#             cancellation=True
#         ).count()
#     }
#
#     # Для трендов по месяцам используем фильтрацию по году и месяцу
#     monthly_queryset = OfficialMemo.objects.filter(date_of_creation__year=selected_year)
#     if selected_month:
#         try:
#             selected_month = int(selected_month)
#             monthly_queryset = OfficialMemo.objects.filter(Q(date_of_creation__year=selected_year) & Q(date_of_creation__month=selected_month))
#         except (ValueError, TypeError):
#             pass
#
#     monthly_trends = monthly_queryset.annotate(
#         month=ExtractMonth('date_of_creation')
#     ).values('month').annotate(
#         count=Count('id'),
#         expenses=Sum('expenses_summ')
#     ).order_by('month')
#     logger.error(f"monthly_trends: {monthly_trends}")
#     # Создаем список годов от 2023 до текущего
#     current_year = timezone.now().year
#     available_years = list(range(2023, current_year + 1))
#     available_years.reverse()  # Сортируем по убыванию (новые годы сначала)
#
#     # Список месяцев с названиями
#     months = [
#         (1, 'Январь'), (2, 'Февраль'), (3, 'Март'),
#         (4, 'Апрель'), (5, 'Май'), (6, 'Июнь'),
#         (7, 'Июль'), (8, 'Август'), (9, 'Сентябрь'),
#         (10, 'Октябрь'), (11, 'Ноябрь'), (12, 'Декабрь')
#     ]
#
#     # Название выбранного месяца
#     selected_month_name = ''
#     if selected_month:
#         selected_month_name = dict(months).get(int(selected_month), '')
#
#     context = {
#         'total_trips': total_trips,
#         'active_trips': active_trips,
#         'total_expenses': total_expenses,
#         'trip_types': trip_types,
#         'status_stats': status_stats,
#         'monthly_trends': list(monthly_trends),
#         'available_years': available_years,
#         'selected_year': selected_year,
#         'selected_month': selected_month,
#         'selected_month_name': selected_month_name,
#         'months': months,
#     }
#     return render(request, 'hrdepartment_app/management_dashboard.html', context)


@login_required
@report_access_required('management_dashboard')
def management_dashboard(request):
    now = timezone.now()
    today = now.date()

    selected_year = request.GET.get('year', now.year)
    selected_month = request.GET.get('month')

    try:
        selected_year = int(selected_year)
    except (ValueError, TypeError):
        selected_year = now.year

    current_year = now.year
    available_years = list(range(2023, current_year + 1))
    available_years.reverse()
    months = [
        (1, 'Январь'), (2, 'Февраль'), (3, 'Март'),
        (4, 'Апрель'), (5, 'Май'), (6, 'Июнь'),
        (7, 'Июль'), (8, 'Август'), (9, 'Сентябрь'),
        (10, 'Октябрь'), (11, 'Ноябрь'), (12, 'Декабрь')
    ]

    if not _is_report_submitted(request, ('year', 'month')):
        return render(request, 'hrdepartment_app/management_dashboard.html', {
            'is_submitted': False,
            'available_years': available_years,
            'selected_year': selected_year,
            'selected_month': None,
            'selected_month_name': '',
            'months': months,
        })

    year_queryset = ApprovalOficialMemoProcess.objects.filter(document__period_from__year=selected_year)
    queryset = year_queryset

    if selected_month:
        try:
            selected_month = int(selected_month)
            if 1 <= selected_month <= 12:
                first_day, last_day = get_first_and_last_day(selected_year, selected_month)
                queryset = queryset.filter(Q(document__period_from__gte=first_day) & Q(document__period_for__lte=last_day))
            else:
                selected_month = None
        except (ValueError, TypeError):
            selected_month = None

    # Единая агрегация основных KPI и статусов
    agg = queryset.aggregate(
        total_trips=Count('id'),
        active_trips=Count('id', filter=Q(document__period_from__lte=today, document__period_for__gte=today, cancellation=False)),
        total_expenses=Sum('prepaid_expense_summ'),
        awaiting_approval=Count('id', filter=Q(submit_for_approval=True, document_not_agreed=False, cancellation=False)),
        approved=Count('id', filter=Q(document_not_agreed=True, cancellation=False)),
        rejected=Count('id', filter=Q(cancellation=True)),
    )
    total_trips = agg['total_trips'] or 0
    active_trips = agg['active_trips'] or 0
    total_expenses = float(agg['total_expenses'] or 0)
    avg_expense = round(total_expenses / total_trips, 2) if total_trips > 0 else 0.0

    status_stats = {
        'awaiting_approval': agg['awaiting_approval'] or 0,
        'approved': agg['approved'] or 0,
        'rejected': agg['rejected'] or 0,
    }
    approval_rate = round((status_stats['approved'] / total_trips) * 100) if total_trips > 0 else 0

    # Аналитика по типам поездок (исправлен ключ document__type_trip)
    trip_type_choices = dict(OfficialMemo.type_of_trip)
    raw_trip_types = queryset.values('document__type_trip').annotate(
        count=Count('id'),
        total_expenses=Sum('prepaid_expense_summ')
    ).order_by('-count')
    trip_types = []
    for item in raw_trip_types:
        code = item.get('document__type_trip') or '1'
        trip_types.append({
            'code': code,
            'label': trip_type_choices.get(code, f'Тип {code}'),
            'count': item.get('count') or 0,
            'total_expenses': float(item.get('total_expenses') or 0),
        })

    # Статистика по МПД
    mpd_stats = get_mpd_statistics(queryset.filter(accommodation="1"))
    mpd_stats = dict(sorted(mpd_stats.items(), key=lambda x: x[1], reverse=True))

    # ТОП-10 подразделений по поездкам и расходам
    raw_depts = (
        queryset.values('document__person__user_work_profile__divisions__name')
        .annotate(count=Count('id'), expenses=Sum('prepaid_expense_summ'))
        .order_by('-count')[:10]
    )
    department_stats = [
        {
            'name': d.get('document__person__user_work_profile__divisions__name') or 'Без подразделения',
            'count': d.get('count') or 0,
            'expenses': float(d.get('expenses') or 0),
        }
        for d in raw_depts
    ]

    # Динамика по месяцам за весь выбранный год
    monthly_trends = year_queryset.filter(cancellation=False).annotate(
        month=ExtractMonth('document__period_from')
    ).values('month').annotate(
        count=Count('id'),
        expenses=Sum('prepaid_expense_summ')
    ).order_by('month')

    monthly_data = {item['month']: item for item in monthly_trends}
    complete_monthly_trends = []
    for m_num in range(1, 13):
        if m_num in monthly_data:
            complete_monthly_trends.append({
                'month': m_num,
                'count': monthly_data[m_num]['count'] or 0,
                'expenses': float(monthly_data[m_num]['expenses'] or 0),
            })
        else:
            complete_monthly_trends.append({'month': m_num, 'count': 0, 'expenses': 0.0})

    # Активные поездки на текущую дату (до 50 записей)
    active_qs = (
        queryset.filter(document__period_from__lte=today, document__period_for__gte=today, cancellation=False)
        .select_related('document', 'document__person', 'document__person__user_work_profile__divisions')
        .prefetch_related('document__place_production_activity')
        .order_by('document__period_for', 'document__person__last_name')[:50]
    )
    active_trips_list = []
    for proc in active_qs:
        doc = proc.document
        p = doc.person if doc else None
        fio = format_name_initials(str(p)) if p else '—'
        div_name = ''
        if p and hasattr(p, 'user_work_profile') and p.user_work_profile and p.user_work_profile.divisions:
            div_name = p.user_work_profile.divisions.name
        mpds_str = ', '.join(m.short_name or m.name for m in doc.place_production_activity.all()) if doc else ''
        active_trips_list.append({
            'fio': fio,
            'division': div_name or '—',
            'mpd': mpds_str or '—',
            'period_from': doc.period_from if doc else None,
            'period_for': doc.period_for if doc else None,
            'type_label': doc.get_type_trip_display() if doc else '—',
            'expenses': float(proc.prepaid_expense_summ or 0),
            'is_agreed': bool(proc.document_not_agreed),
        })

    selected_month_name = dict(months).get(selected_month, '') if selected_month else ''

    context = {
        'is_submitted': True,
        'total_trips': total_trips,
        'active_trips': active_trips,
        'total_expenses': total_expenses,
        'avg_expense': avg_expense,
        'approval_rate': approval_rate,
        'trip_types': trip_types,
        'status_stats': status_stats,
        'monthly_trends': list(monthly_trends),
        'complete_monthly_trends': complete_monthly_trends,
        'department_stats': department_stats,
        'active_trips_list': active_trips_list,
        'available_years': available_years,
        'selected_year': selected_year,
        'selected_month': selected_month,
        'selected_month_name': selected_month_name,
        'months': months,
        'mpd_stats': mpd_stats,
    }
    return render(request, 'hrdepartment_app/management_dashboard.html', context)


@login_required
@report_access_required('management_dashboard', action='export')
def export_trips_csv(request):
    """Экспортирует данные о командировках и служебных поездках в Excel (.xlsx) или CSV (UTF-8 BOM)."""
    now = timezone.now()
    selected_year = request.GET.get('year', now.year)
    selected_month = request.GET.get('month')
    export_format = (request.GET.get('format') or 'csv').lower()

    try:
        selected_year = int(selected_year)
    except (ValueError, TypeError):
        selected_year = now.year

    month_int = None
    if selected_month:
        try:
            m_val = int(selected_month)
            if 1 <= m_val <= 12:
                month_int = m_val
        except (ValueError, TypeError):
            month_int = None

    queryset = OfficialMemo.objects.filter(period_from__year=selected_year).select_related('person').order_by('period_from')
    if month_int:
        first_day, last_day = get_first_and_last_day(selected_year, month_int)
        queryset = queryset.filter(Q(period_from__gte=first_day) & Q(period_for__lte=last_day))

    filename = f"business_trips_{selected_year}" + (f"_{month_int:02d}" if month_int else "")
    headers_row = ['ID', 'Сотрудник', 'Дата начала', 'Дата окончания', 'Тип', 'Расходы (руб.)']

    if export_format == 'xlsx':
        import openpyxl
        from io import BytesIO
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Поездки"
        ws.append(headers_row)
        for trip in queryset:
            ws.append([
                trip.id,
                trip.person.get_full_name() if trip.person else '',
                trip.period_from.strftime('%d.%m.%Y') if trip.period_from else '',
                trip.period_for.strftime('%d.%m.%Y') if trip.period_for else '',
                trip.get_type_trip_display(),
                float(trip.expenses_summ or 0),
            ])
        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 42)
        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)
        response = HttpResponse(
            buf.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}.xlsx"'
        return response

    response = HttpResponse(content_type='text/csv; charset=utf-8-sig')
    response['Content-Disposition'] = f'attachment; filename="{filename}.csv"'
    response.write('\ufeff')
    writer = csv.writer(response, delimiter=';')
    writer.writerow(headers_row)
    for trip in queryset:
        writer.writerow([
            trip.id,
            trip.person.get_full_name() if trip.person else '',
            trip.period_from.strftime('%d.%m.%Y') if trip.period_from else '',
            trip.period_for.strftime('%d.%m.%Y') if trip.period_for else '',
            trip.get_type_trip_display(),
            trip.expenses_summ or 0,
        ])
    return response


def get_extension_data(request):
    extension_id = request.GET.get("extension_id")
    if extension_id:
        try:
            memo = OfficialMemo.objects.get(pk=extension_id)
            new_start_date = memo.period_for + timedelta(days=1)
            response_data = {
                "period_from": new_start_date.strftime("%Y-%m-%d"),
                "place_production_activity": list(memo.place_production_activity.values_list("pk", flat=True)),
                "place_departure": memo.place_departure_id,
                "purpose_trip": memo.purpose_trip_id
            }
            return JsonResponse(response_data)
        except OfficialMemo.DoesNotExist:
            return JsonResponse({}, status=404)
    return JsonResponse({}, status=400)


# Местоположение сотрудников

class DataBaseUserEventList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """
    Инструктажи - список
    """

    model = DataBaseUserEvent
    permission_required = "hrdepartment_app.view_databaseuserevent"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            databaseuserevent_list = DataBaseUserEvent.objects.all()
            data = [databaseuserevent_item.get_data() for databaseuserevent_item in databaseuserevent_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Инструктажи"
        return context


class DataBaseUserEventAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """
    Местоположение - создание
    """

    model = DataBaseUserEvent
    form_class = DataBaseUserEventAddForm
    permission_required = "hrdepartment_app.add_databaseuserevent"

    def get_context_data(self, **kwargs):
        content = super(DataBaseUserEventAdd, self).get_context_data(**kwargs)
        content["title"] = f"Добавить мое местоположение"
        return content

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs


class DataBaseUserEventDetail(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    """
    Местоположение - просмотр
    """

    model = DataBaseUserEvent
    permission_required = "hrdepartment_app.view_databaseuserevent"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context


class DataBaseUserEventUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """
    Местоположение - редактирование
    """

    model = DataBaseUserEvent
    form_class = DataBaseUserEventUpdateForm
    permission_required = "hrdepartment_app.change_databaseuserevent"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs


class DataBaseUserEventDelete(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):
    model = DataBaseUserEvent
    success_url = reverse_lazy("hrdepartment_app:users_events_list")
    permission_required = "hrdepartment_app.delete_databaseuserevent"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Удаление - {self.get_object()}"
        return context


# Процедуры по охране труда
class LaborProtectionList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """
    Процедуры по охране труда - список
    """

    model = LaborProtection
    permission_required = "hrdepartment_app.view_laborprotection"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            briefings_list = LaborProtection.objects.all()
            data = [briefings_item.get_data() for briefings_item in briefings_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Процедуры по охране труда"
        return context


class LaborProtectionAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """
    Процедуры по охране труда - создание
    """

    model = LaborProtection
    form_class = LaborProtectionAddForm
    permission_required = "hrdepartment_app.add_laborprotection"

    def get_context_data(self, **kwargs):
        content = super(LaborProtectionAdd, self).get_context_data(**kwargs)
        content["title"] = f"Добавить процедуру по охране труда"
        return content

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs


@method_decorator(never_cache, name='dispatch')
class LaborProtectionDetail(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    """
    Процедуры по охране труда - просмотр
    """

    model = LaborProtection
    permission_required = "hrdepartment_app.view_laborprotection"

    def dispatch(self, request, *args, **kwargs):
        try:
            if request.user.is_anonymous:
                return redirect(reverse('customers_app:login'))
            # Получаем уровень доступа для запрашиваемого объекта
            detail_obj = int(self.get_object().access.level)
            # Получаем уровень доступа к документам у пользователя
            user_obj = DataBaseUser.objects.get(
                pk=self.request.user.pk
            ).user_access.level
            # Сравниваем права доступа
            if detail_obj < user_obj:
                # Если права доступа у документа выше чем у пользователя, производим перенаправление к списку документов
                # Иначе не меняем логику работы класса
                url_match = reverse_lazy("hrdepartment_app:labor_protection_list")
                return redirect(url_match)
        except Exception as _ex:
            # Если при запросах прав произошла ошибка, то перехватываем ее и перенаправляем к списку документов
            url_match = reverse_lazy("hrdepartment_app:labor_protection_list")
            return redirect(url_match)
        return super(LaborProtectionDetail, self).dispatch(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        content_type_id = ContentType.objects.get_for_model(self.object).id
        document_id = self.object.id
        user = self.request.user
        agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id,
                                                      user=user).exists()
        context['agree'] = agree
        list_agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id)
        context['list_agree'] = list_agree
        previous = LaborProtection.objects.filter(parent_document=document_id).values_list('pk').last()
        context['previous'] = previous[0] if previous else False
        try:
            context['outdated'] = self.object.validity_period_end < datetime.today()
        except TypeError:
            context['outdated'] = False
        context["title"] = f"{self.get_object()}"
        return context


class LaborProtectionUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """
    Процедуры по охране труда - редактирование
    """

    model = LaborProtection
    form_class = LaborProtectionUpdateForm
    permission_required = "hrdepartment_app.change_laborprotection"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs

    def get_form(self, form_class=None):
        """
        В данном случае, queryset содержит все объекты Provisions, кроме объекта, который соответствует текущему
        экземпляру класса (self.object). Это может быть полезно, если вы хотите ограничить выбор определенных объектов
        в поле формы.

        :param form_class: Установлен в текущем экземпляре класса. Это позволяет получить экземпляр формы, который
                            в дальнейшем будет использоваться в представлении.
        :return: Возвращаем модифицированную форму.
        """
        # Получаем экземпляр формы, используя родительский метод `get_form`
        form = super().get_form(form_class=self.form_class)

        # Добавляем дополнительное поле 'parent_document' в форму
        form.fields['parent_document'].queryset = LaborProtection.objects.all().exclude(pk=self.object.pk)

        # Возвращаем модифицированную форму
        return form


class LaborProtectionDelete(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):
    model = LaborProtection
    success_url = reverse_lazy("hrdepartment_app:labor_protection_list")
    permission_required = "hrdepartment_app.delete_laborprotection"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Удаление - {self.get_object()}"
        return context


# Инструкции по ТО ВС
class LaborProtectionInstructionsList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """
    Инструкции по охране труда - список
    """

    model = LaborProtectionInstructions
    permission_required = "hrdepartment_app.view_laborprotectioninstructions"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            laborprotectioninstructions_list = LaborProtectionInstructions.objects.all()
            data = [laborprotectioninstructions_item.get_data() for laborprotectioninstructions_item in
                    laborprotectioninstructions_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Инструкции по ТО ВС"
        return context


class LaborProtectionInstructionsAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """
    Инструкции по ТО ВС - создание
    """

    model = LaborProtectionInstructions
    form_class = LaborProtectionInstructionsAddForm
    permission_required = "hrdepartment_app.add_laborprotectioninstructions"

    def get_context_data(self, **kwargs):
        content = super(LaborProtectionInstructionsAdd, self).get_context_data(**kwargs)
        content["title"] = f"Добавить инструкцию"
        return content

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs


@method_decorator(never_cache, name='dispatch')
class LaborProtectionInstructionsDetail(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    """
    Инструкции по ТО ВС - просмотр
    """

    model = LaborProtectionInstructions
    permission_required = "hrdepartment_app.view_laborprotectioninstructions"

    def dispatch(self, request, *args, **kwargs):
        try:
            if request.user.is_anonymous:
                return redirect(reverse('customers_app:login'))
            # Получаем уровень доступа для запрашиваемого объекта
            detail_obj = int(self.get_object().access.level)
            # Получаем уровень доступа к документам у пользователя
            user_obj = DataBaseUser.objects.get(
                pk=self.request.user.pk
            ).user_access.level
            # Сравниваем права доступа
            if detail_obj < user_obj:
                # Если права доступа у документа выше чем у пользователя, производим перенаправление к списку документов
                # Иначе не меняем логику работы класса
                url_match = reverse_lazy("hrdepartment_app:lpi_list")
                return redirect(url_match)
        except Exception as _ex:
            # Если при запросах прав произошла ошибка, то перехватываем ее и перенаправляем к списку документов
            url_match = reverse_lazy("hrdepartment_app:lpi_list")
            return redirect(url_match)
        return super(LaborProtectionInstructionsDetail, self).dispatch(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        content_type_id = ContentType.objects.get_for_model(self.object).id
        document_id = self.object.id
        user = self.request.user
        agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id,
                                                      user=user).exists()
        context['agree'] = agree
        list_agree = DocumentAcknowledgment.objects.filter(document_type=content_type_id, document_id=document_id)
        context['list_agree'] = list_agree
        previous = LaborProtectionInstructions.objects.filter(parent_document=document_id).values_list('pk').last()
        context['previous'] = previous[0] if previous else False
        try:
            context['outdated'] = self.object.validity_period_end < datetime.today()
        except TypeError:
            context['outdated'] = False
        context["title"] = f"{self.get_object()}"
        return context


class LaborProtectionInstructionsUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """
    Инструкции по ТО ВС - редактирование
    """

    # template_name = "hrdepartment_app/laborprotectioninstructions_form_update.html"
    model = LaborProtectionInstructions
    form_class = LaborProtectionInstructionsUpdateForm
    permission_required = "hrdepartment_app.change_laborprotectioninstructions"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    def get_form_kwargs(self):
        """
        Передаем в форму текущего пользователя. В форме переопределяем метод __init__
        :return: PK текущего пользователя
        """
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user.pk})
        return kwargs

    def get_form(self, form_class=None):
        """
        В данном случае, queryset содержит все объекты Provisions, кроме объекта, который соответствует текущему
        экземпляру класса (self.object). Это может быть полезно, если вы хотите ограничить выбор определенных объектов
        в поле формы.

        :param form_class: Установлен в текущем экземпляре класса. Это позволяет получить экземпляр формы, который
                            в дальнейшем будет использоваться в представлении.
        :return: Возвращаем модифицированную форму.
        """
        # Получаем экземпляр формы, используя родительский метод `get_form`
        form = super().get_form(form_class=self.form_class)

        # Добавляем дополнительное поле 'parent_document' в форму
        form.fields['parent_document'].queryset = LaborProtectionInstructions.objects.all().exclude(pk=self.object.pk)

        # Возвращаем модифицированную форму
        return form


class LaborProtectionInstructionsDelete(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):
    model = LaborProtectionInstructions
    template_name = "hrdepartment_app/laborprotectioninstructions_confirm_delete.html"
    success_url = reverse_lazy("hrdepartment_app:lpi_list")
    permission_required = "hrdepartment_app.delete_laborprotectioninstructions"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Удаление - {self.get_object()}"
        return context


# Ученические договора
class StudentAgreementCreateView(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    model = StudentAgreement
    form_class = StudentAgreementForm
    success_url = reverse_lazy('hrdepartment_app:student_agreement_list')
    permission_required = "hrdepartment_app.add_studentagreement"

    def get_form_kwargs(self):
        kwargs = super(StudentAgreementCreateView, self).get_form_kwargs()
        # kwargs['user'] = self.request.user
        return kwargs


class StudentAgreementUpdateView(PermissionRequiredMixin, LoginRequiredMixin,
                                 UpdateView):  # UserPassesTestMixin, UpdateView):
    model = StudentAgreement
    form_class = StudentAgreementForm
    success_url = reverse_lazy('hrdepartment_app:student_agreement_list')
    permission_required = "hrdepartment_app.change_studentagreement"

    def get_form_kwargs(self):
        kwargs = super(StudentAgreementUpdateView, self).get_form_kwargs()
        # kwargs['user'] = self.request.user
        return kwargs


class StudentAgreementDetailView(PermissionRequiredMixin, LoginRequiredMixin, DetailView):
    model = StudentAgreement
    permission_required = "hrdepartment_app.view_studentagreement"


class StudentAgreementDeleteView(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):
    model = StudentAgreement
    success_url = reverse_lazy('hrdepartment_app:student_agreement_list')
    permission_required = "hrdepartment_app.delete_studentagreement"


class StudentAgreementListView(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    model = StudentAgreement
    context_object_name = 'student_agreement'
    permission_required = "hrdepartment_app.view_studentagreement"

    def get_queryset(self):
        queryset = super().get_queryset()

        # Сортировка: сначала по полной дате (убывание), затем по номеру (возрастание)
        # Финальная сортировка будет доведена DataTables на фронтенде
        queryset = queryset.order_by('-student_agreement_date', 'student_agreement_number')

        return queryset

    def get(self, request, *args, **kwargs):
        query = Q()
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            search_list = ['student_agreement_number', 'student_agreement_date', 'full_name__title',
                           'training_center_name__short_name',
                           "full_name__user_work_profile__job__type_of_job", None, "training_cost", "signed"]
            context = ajax_search(request, self, search_list, StudentAgreement, query, triger=3)
            return JsonResponse(context, safe=False)
        return super(StudentAgreementListView, self).get(request, *args, **kwargs)


@login_required
def generate_student_agreement(request, pk):
    """
    Генерация ученического договора на основе заполненной модели StudentAgreement.
    """
    try:
        # 1. Получаем объект договора
        agreement = get_object_or_404(StudentAgreement, pk=pk)

        # 2. Получаем данные пользователя (Работник)
        user = agreement.full_name  # ForeignKey к DataBaseUser
        passport_data = get_passport_data(user)

        # 3. Получаем данные АУЦ (Контрагент)
        auc = agreement.training_center_name
        # Предполагаем, что у Counteragent есть поля full_name и short_name
        auc_full = getattr(auc, 'full_name', str(auc))
        auc_short = getattr(auc, 'short_name', str(auc))

        # 4. Получаем модули (НОВОЕ)
        modules = agreement.training_unit.all()
        if modules:
            # Формируем список названий модулей
            modules_list = [str(module.full_unit_name) for module in modules]
            # Объединяем с переносом строки для отображения в Word
            modules_text = '\n'.join(modules_list)
            show_modules = True
        else:
            modules_text = ''
            show_modules = False

        # 5. Формируем контекст для шаблона (ключи должны совпадать с {{ }} в doc файле)
        rubles_word, rubles_suffix, kopecks, kopecks_suffix = number_to_words_rub(agreement.training_cost)
        remotely = '.'
        terms = 'В период обучения Работнику выплачивается заработная плата по среднему заработку.'
        if agreement.form_education == 'distance':
            if agreement.remotely:
                remotely = ' с отрывом от работы.'
            else:
                remotely = ' без отрыва от работы.'
                terms = 'В течение всего срока обучения Работнику выплачивается заработная плата в полном объёме, согласно штатному расписанию и условиям трудового договора.'
        if agreement.work_period_month > 0:
            work_period_month_in_words = f"{agreement.work_period_month} {get_month_suffix(agreement.work_period_month)} "
        else:
            work_period_month_in_words = ""
        if agreement.work_period_years > 0:
            work_period_years_in_words = f"{agreement.work_period_years} ({number_to_words(agreement.work_period_years).split()[0]}) {get_year_suffix(agreement.work_period_years)}"
            if work_period_month_in_words:
                work_period_month_in_words = "и " + work_period_month_in_words
        else:
            work_period_years_in_words = ""
        context = {
            # Реквизиты договора
            'student_agreement_number': agreement.student_agreement_number,
            'data': format_date_rus(agreement.student_agreement_date)['data'],
            'month': format_date_rus(agreement.student_agreement_date)['month'],
            'year': format_date_rus(agreement.student_agreement_date)['year'],

            # Работник
            'full_name': str(user),
            'full_name_short': FIO_format(user, reverse=True),
            'job': passport_data.get('job', ''),
            'series': passport_data.get('series', ''),
            'number': passport_data.get('number', ''),
            'date_of_issue': passport_data.get('date_of_issue', ''),
            'issued_by_whom': passport_data.get('issued_by_whom', ''),
            'division_code': passport_data.get('division_code', ''),
            'full_name_address': passport_data.get('address', ''),
            'full_name_phone': passport_data.get('phone', ''),

            # Обучение
            'auc_full': auc_full,
            'auc_short': auc_short,
            'training_program': str(agreement.training_program),  # program_name
            'hours': agreement.academic_hours,
            'start_data': format_date_rus(agreement.training_start_date)['data'],
            'start_month': format_date_rus(agreement.training_start_date)['month'],
            'start_year': format_date_rus(agreement.training_start_date)['year'],
            'end_data': format_date_rus(agreement.training_end_date)['data'],
            'end_month': format_date_rus(agreement.training_end_date)['month'],
            'end_year': format_date_rus(agreement.training_end_date)['year'],
            'form_education': agreement.get_form_education_display(),
            'remotely': remotely,
            'terms': terms,

            # Модули
            'modules_text': modules_text,
            'show_modules': show_modules,

            # Финансы
            'training_cost': format_currency(agreement.training_cost),
            'training_cost_in_word': rubles_word,
            'training_cost_in_word_suffix': rubles_suffix,
            'cost_kopecks': kopecks,
            'cost_kopecks_suffix': kopecks_suffix,

            # Обязательства
            'work_period_years_in_words': work_period_years_in_words,  # Упрощенно
            'work_period_month_in_words': work_period_month_in_words,

            # Трудовой договор
            'employment_contract': passport_data.get('employment_contract', ''),
            'employment_contract_date': passport_data.get('employment_contract_date', '').strftime('%d.%m.%Y'),
        }

        # 6. Рендеринг документа
        # Путь к шаблону. Убедитесь, что файл student_agreement.docx лежит в доступной папке
        template_path = os.path.join(settings.BASE_DIR, 'static', 'DocxTemplates', 'student_agreement.docx')

        if not os.path.exists(template_path):
            logger.error(f"Файл шаблона не найден по пути: {template_path}")
            raise FileNotFoundError("Шаблон .docx отсутствует")

        doc = DocxTemplate(template_path)
        doc.render(context)

        # 7. Сохранение в буфер для отправки
        buffer = io.BytesIO()
        doc.save(buffer)
        buffer.seek(0)

        filename = f"Договор_{agreement.student_agreement_number}_{agreement.full_name}.docx"

        return FileResponse(
            buffer,
            as_attachment=True,
            filename=filename,
            content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        )

    except Exception as e:
        # exc_info=True добавит в лог полный traceback (строку ошибки и тип)
        logger.error(f"Ошибка при генерации договора ID {pk}: {e}", exc_info=True)
        # Для отладки в консоли можно использовать:
        # print(traceback.format_exc())
        return HttpResponse("Произошла ошибка при генерации документа. Подробности в логах.", status=500)


@login_required
@report_access_required('training_debt')
def training_debt_report(request):
    """
    Отчет о задолженности сотрудника за обучение при увольнении
    Расчет ведется по дням для исключения ошибок округления
    """
    form = TrainingDebtReportForm()
    report_data = None
    employee_name = None
    dismissal_date = None

    if request.method == 'POST':
        form = TrainingDebtReportForm(request.POST)
        if form.is_valid():
            employee = form.cleaned_data['employee']
            dismissal_date = form.cleaned_data['dismissal_date']
            employee_name = f"{employee.last_name} {employee.first_name} {employee.surname or ''}".strip()

            # Получаем все подписанные ученические договоры сотрудника
            agreements = StudentAgreement.objects.filter(
                full_name=employee,
            ).order_by('training_start_date')

            report_rows = []
            total_debt = Decimal('0')

            for agreement in agreements:
                # Дата окончания отработки
                work_off_end_date = agreement.training_end_date + relativedelta(
                    years=agreement.work_period_years, months=agreement.work_period_month
                )

                # Пропускаем договоры с завершённой отработкой
                if dismissal_date >= work_off_end_date:
                    continue

                # Общий срок отработки в днях
                total_work_off_days = (work_off_end_date - agreement.training_end_date).days

                # Стоимость обучения за 1 день (без округления для точности промежуточных расчётов)
                if total_work_off_days > 0:
                    daily_cost = agreement.training_cost / total_work_off_days
                else:
                    daily_cost = Decimal('0')

                # Рассчитываем задолженность
                if dismissal_date <= agreement.training_end_date:
                    # Увольнение до или в день окончания обучения — полный долг
                    remaining_days = total_work_off_days
                    debt = agreement.training_cost
                elif dismissal_date >= work_off_end_date:
                    # Отработка полностью завершена
                    remaining_days = 0
                    debt = Decimal('0')
                else:
                    # Увольнение в период отработки — считаем по дням
                    remaining_days = (work_off_end_date - dismissal_date).days
                    debt = (daily_cost * remaining_days).quantize(
                        Decimal('0.01'), rounding=ROUND_HALF_UP
                    )

                # Стоимость за 1 месяц (для отображения, округляем)
                avg_days_in_month = Decimal('30.44')  # среднее количество дней в месяце
                monthly_cost = (daily_cost * avg_days_in_month).quantize(
                    Decimal('0.01'), rounding=ROUND_HALF_UP
                )

                # Срок отработки в месяцах (для отображения)
                total_work_off_months = (agreement.work_period_years * 12) + agreement.work_period_month

                # Оставшиеся месяцы (для отображения, приблизительно)
                if remaining_days > 0:
                    remaining_months = int(remaining_days / 30.44) + 1
                else:
                    remaining_months = 0

                total_debt += debt

                report_rows.append({
                    'agreement': agreement,
                    'training_start_date': agreement.training_start_date,
                    'training_end_date': agreement.training_end_date,
                    'work_off_end_date': work_off_end_date,
                    'total_work_off_days': total_work_off_days,
                    'total_work_off_months': total_work_off_months,
                    'remaining_days': remaining_days,
                    'remaining_months': remaining_months,
                    'training_cost': agreement.training_cost,
                    'daily_cost': daily_cost.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
                    'monthly_cost': monthly_cost,
                    'dismissal_date': dismissal_date,
                    'debt': debt,
                })

            total_cost = sum((r['training_cost'] for r in report_rows), Decimal('0'))
            total_debt_q = total_debt.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            worked_off_amount = max(Decimal('0'), total_cost - total_debt_q).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            chart_payload = {
                'labels': [
                    f"Договор от {r['training_start_date'].strftime('%d.%m.%Y')}"
                    for r in report_rows
                ],
                'costs': [float(r['training_cost']) for r in report_rows],
                'debts': [float(r['debt']) for r in report_rows],
                'worked': [float(max(Decimal('0'), r['training_cost'] - r['debt'])) for r in report_rows],
            }

            report_data = {
                'rows': report_rows,
                'total_debt': total_debt_q,
                'total_cost': total_cost.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
                'worked_off_amount': worked_off_amount,
                'agreements_count': len(report_rows),
                'dismissal_date': dismissal_date,
                'chart_json': json.dumps(chart_payload, ensure_ascii=False),
            }

    context = {
        'form': form,
        'report_data': report_data,
        'employee_name': employee_name,
        'title': 'Отчет о задолженности за обучение',
    }

    return render(request, 'hrdepartment_app/training_debt_report.html', context)


@login_required
@report_access_required('training_debt', action='export')
def export_training_debt_excel(request):
    """
    Экспорт отчета о задолженности за обучение в Excel
    """
    employee_id = request.GET.get('employee')
    dismissal_date_str = request.GET.get('date')

    if not employee_id or not dismissal_date_str:
        return HttpResponse("Некорректные параметры", status=400)

    # Получаем сотрудника
    employee = get_object_or_404(DataBaseUser, pk=employee_id)
    employee_name = f"{employee.last_name} {employee.first_name} {employee.surname or ''}".strip()

    # Парсим дату увольнения
    dismissal_date = datetime.strptime(dismissal_date_str, '%Y-%m-%d').date()

    # Получаем договоры
    agreements = StudentAgreement.objects.filter(
        full_name=employee,
    ).order_by('training_start_date')

    # Фильтруем договоры с незавершённой отработкой
    active_agreements = []
    for agreement in agreements:
        work_off_end_date = agreement.training_end_date + relativedelta(
            years=agreement.work_period_years, months=agreement.work_period_month
        )
        # Оставляем только договоры, где отработка ещё не завершена
        if dismissal_date < work_off_end_date:
            active_agreements.append(agreement)

    # Если нет активных договоров
    if not active_agreements:
        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response[
            'Content-Disposition'] = f'attachment; filename="Задолженность_{employee.last_name}_{dismissal_date.strftime("%Y%m%d")}.xlsx"'

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Задолженность за обучение"

        ws['A1'] = f"ОТЧЕТ О ЗАДОЛЖЕННОСТИ ЗА ОБУЧЕНИЕ"
        ws['A1'].font = Font(bold=True, size=14)
        ws.merge_cells('A1:C1')

        ws['A3'] = f"ФИО: {employee_name}"
        ws['A4'] = f"Дата увольнения: {dismissal_date.strftime('%d.%m.%Y')}"
        ws['A6'] = "Нет действующих договоров с незавершённой отработкой"
        ws['A6'].font = Font(italic=True, color="FF0000")

        wb.save(response)
        return response

    agreements = active_agreements  # Используем отфильтрованный список

    # Создаем книгу Excel
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Задолженность за обучение"

    # Стили
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    thin_border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin')
    )
    center_alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    right_alignment = Alignment(horizontal='right', vertical='center')

    # Заголовок отчета
    ws.merge_cells('A1:I1')
    ws['A1'] = f"ОТЧЕТ О ЗАДОЛЖЕННОСТИ ЗА ОБУЧЕНИЕ"
    ws['A1'].font = Font(bold=True, size=14)
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')

    # Информация о сотруднике
    ws.merge_cells('A2:I2')
    ws['A2'] = f"ФИО: {employee_name}"
    ws['A2'].font = Font(bold=True, size=11)

    ws.merge_cells('A3:I3')
    ws['A3'] = f"Дата увольнения: {dismissal_date.strftime('%d.%m.%Y')}"
    ws['A3'].font = Font(bold=True, size=11)

    # Заголовки таблицы
    headers = [
        'ДАТА НАЧАЛА ОБУЧЕНИЯ',
        'ДАТА ОКОНЧАНИЯ ОБУЧЕНИЯ',
        'СРОК ОТРАБОТКИ\n(день,месяц,год)',
        'СРОК ОТРАБОТКИ,\nМЕСЯЦ',
        'ОБЩАЯ СТОИМОСТЬ\nОБУЧЕНИЯ',
        '1 МЕСЯЦ',
        'ДАТА УВОЛЬНЕНИЯ',
        'ОСТАЛОСЬ КОЛИЧЕСТВО\nМЕСЯЦЕВ ДО ОТРАБОТКИ',
        'ДОЛГ ПЕРЕД АВИАКОМПАНИЕЙ\nПО КАЖДОМУ ОБУЧЕНИЮ'
    ]

    for col_num, header in enumerate(headers, 1):
        cell = ws.cell(row=5, column=col_num, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.border = thin_border
        cell.alignment = center_alignment

    # Устанавливаем ширину колонок
    column_widths = [15, 15, 18, 12, 18, 15, 15, 18, 22]
    for i, width in enumerate(column_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width

    # Данные
    total_debt = Decimal('0')
    row_num = 6

    for agreement in agreements:
        # Дата окончания отработки
        work_off_end_date = agreement.training_end_date + relativedelta(
            years=agreement.work_period_years, months=agreement.work_period_month
        )

        # Общий срок в днях и месяцах
        total_work_off_days = (work_off_end_date - agreement.training_end_date).days
        total_work_off_months = (agreement.work_period_years * 12) + agreement.work_period_month

        # Стоимость за день
        if total_work_off_days > 0:
            daily_cost = agreement.training_cost / total_work_off_days
        else:
            daily_cost = Decimal('0')

        # Расчет задолженности
        if dismissal_date <= agreement.training_end_date:
            remaining_days = total_work_off_days
            debt = agreement.training_cost
        elif dismissal_date >= work_off_end_date:
            remaining_days = 0
            debt = Decimal('0')
        else:
            remaining_days = (work_off_end_date - dismissal_date).days
            debt = (daily_cost * remaining_days).quantize(
                Decimal('0.01'), rounding=ROUND_HALF_UP
            )

        # Стоимость за месяц (для отображения)
        avg_days_in_month = Decimal('30.44')
        monthly_cost = (daily_cost * avg_days_in_month).quantize(
            Decimal('0.01'), rounding=ROUND_HALF_UP
        )

        # Оставшиеся месяцы
        remaining_months = int(remaining_days / 30.44) + 1 if remaining_days > 0 else 0

        total_debt += debt

        # Записываем строку
        ws.cell(row=row_num, column=1,
                value=format_date_russian(agreement.training_start_date)).alignment = center_alignment
        ws.cell(row=row_num, column=2,
                value=format_date_russian(agreement.training_end_date)).alignment = center_alignment
        ws.cell(row=row_num, column=3,
                value=format_date_russian(work_off_end_date)).alignment = center_alignment
        ws.cell(row=row_num, column=4, value=total_work_off_months).alignment = center_alignment
        ws.cell(row=row_num, column=5, value=float(agreement.training_cost)).number_format = '#,##0.00 ₽'
        ws.cell(row=row_num, column=6, value=float(monthly_cost)).number_format = '#,##0.00 ₽'
        ws.cell(row=row_num, column=7,
                value=format_date_russian(dismissal_date)).alignment = center_alignment
        ws.cell(row=row_num, column=8, value=remaining_months).alignment = center_alignment
        ws.cell(row=row_num, column=9, value=float(debt)).number_format = '#,##0.00 ₽'

        # Применяем границы ко всем ячейкам строки
        for col in range(1, 10):
            ws.cell(row=row_num, column=col).border = thin_border

        row_num += 1

    # Итоговая строка
    ws.merge_cells(f'A{row_num}:H{row_num}')
    total_cell = ws.cell(row=row_num, column=1, value='ОБЩАЯ СУММА К ВОЗВРАТУ НА ДАТУ УВОЛЬНЕНИЯ')
    total_cell.font = Font(bold=True, size=11)
    total_cell.alignment = Alignment(horizontal='right', vertical='center')
    total_cell.border = thin_border

    ws.cell(row=row_num, column=9, value=float(total_debt)).number_format = '#,##0.00 ₽'
    ws.cell(row=row_num, column=9).font = Font(bold=True, size=12)
    ws.cell(row=row_num, column=9).border = thin_border

    # Применяем границы к итоговой строке
    for col in range(1, 10):
        ws.cell(row=row_num, column=col).border = thin_border

    # Автофильтр для заголовков
    ws.auto_filter.ref = 'A5:I5'

    # Подготовка ответа
    filename = f"Задолженность_{employee.last_name}_{dismissal_date.strftime('%Y%m%d')}.xlsx"

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    wb.save(response)
    return response


def load_programs(request):
    """Возвращает программы обучения для выбранного учебного центра."""
    center_id = request.GET.get('center_id')
    programs = TrainingProgram.objects.filter(counteragent_name_id=center_id).order_by('program_name')

    data = [
        {'id': program.id, 'name': program.program_name}
        for program in programs
    ]
    return JsonResponse({'programs': data})


def load_units(request):
    """Возвращает модули для выбранной программы обучения."""
    program_id = request.GET.get('program_id')
    units = TrainingUnit.objects.filter(program_units_id=program_id).order_by('unit_name')

    data = [
        {'id': unit.id, 'name': unit.unit_name_short}
        for unit in units
    ]
    return JsonResponse({'units': data})


@login_required
@require_POST
def ajax_create_program(request):
    """
    AJAX обработчик для создания новой программы обучения.
    Принимает название программы и ID учебного центра.
    """
    if request.headers.get('x-requested-with') != 'XMLHttpRequest':
        return JsonResponse({'error': 'Invalid request'}, status=400)

    form = TrainingProgramQuickForm(request.POST)

    if form.is_valid():
        program = form.save()
        return JsonResponse({
            'success': True,
            'id': program.id,
            'name': program.program_name
        })
    else:
        return JsonResponse({
            'success': False,
            'errors': form.errors
        }, status=400)


def ajax_load_contracts(request):
    """
    Возвращает список договоров для выбранного контрагента.
    Фильтр: только договоры с типом 'Обучение'.
    """
    counteragent_id = request.GET.get('counteragent_id')

    # Уточните название типа договора в вашей базе (например, 'Обучение', 'Training' или ID)
    # Вариант 1: Фильтрация по названию типа договора
    contracts = Contract.objects.filter(
        contract_counteragent_id=counteragent_id,
        type_of_contract__type_contract__icontains='Обучение'  # Проверьте точное название
    ).order_by('-date_conclusion')

    # Вариант 2 (если есть конкретный ID типа договора):
    # training_type_id = 5  # ID типа "Обучение"
    # contracts = Contract.objects.filter(
    #     contract_counteragent_id=counteragent_id,
    #     type_of_contract_id=training_type_id
    # )

    data = [
        {
            'id': contract.id,
            'name': f"№{contract.contract_number} от {contract.date_conclusion.strftime('%d.%m.%Y') if contract.date_conclusion else 'б/д'}"
        }
        for contract in contracts
    ]

    return JsonResponse({'contracts': data})


@login_required
@require_POST
def ajax_create_unit(request):
    """
    AJAX обработчик для создания нового модуля обучения.
    Принимает название модуля и ID программы.
    """
    if request.headers.get('x-requested-with') != 'XMLHttpRequest':
        return JsonResponse({'error': 'Invalid request'}, status=400)

    program_id = request.POST.get('program_id')
    unit_name_short = request.POST.get('unit_name_short', '').strip()
    unit_name = request.POST.get('unit_name', '').strip()

    if not program_id or not unit_name or not unit_name_short:
        return JsonResponse({
            'success': False,
            'errors': {'unit_name': ['Название модуля обязательно']}
        }, status=400)

    try:
        program = TrainingProgram.objects.get(pk=program_id)
        unit = TrainingUnit.objects.create(
            unit_name_short=unit_name_short,
            unit_name=unit_name,
            program_units=program
        )
        return JsonResponse({
            'success': True,
            'id': unit.id,
            'name': unit.unit_name_short
        })
    except TrainingProgram.DoesNotExist:
        return JsonResponse({
            'success': False,
            'errors': {'program': ['Программа не найдена']}
        }, status=400)
    except Exception as e:
        return JsonResponse({
            'success': False,
            'errors': {'error': str(e)}
        }, status=400)


class PoaListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    """Представление для отображения списка доверенностей с разграничением прав доступа."""

    model = PowerOfAttorney
    template_name = 'hrdepartment_app/poa_list.html'
    context_object_name = 'poas'
    permission_required = 'hrdepartment_app.view_powerofattorney'

    def __init__(self, *args, **kwargs):
        """Инициализация представления с кэшем ролей."""
        super().__init__(*args, **kwargs)
        self._user_roles = None

    def get_user_roles(self):
        """Кэширует и возвращает роли пользователя в бизнес-процессе доверенностей.

        Returns:
            dict: Словарь с множествами ID пользователей 'full_access' и 'limited_access'.
        """
        if self._user_roles is None:
            routes = BusinessProcessRoutes.objects.filter(
                business_process_type=3
            ).values_list(
                'person_executor', 'person_agreement', 'person_clerk'
            )

            # Используем генераторы для экономии памяти
            executors_agreements = set()
            clerks = set()

            for executor, agreement, clerk in routes:
                if executor:
                    executors_agreements.add(executor)
                if agreement:
                    executors_agreements.add(agreement)
                if clerk:
                    clerks.add(clerk)

            self._user_roles = {
                'full_access': executors_agreements,
                'limited_access': clerks
            }

        return self._user_roles

    def get_context_data(self, *, object_list=None, **kwargs):
        """Формирует контекст данных для шаблона.

        Args:
            object_list: Список объектов.
            **kwargs: Дополнительные аргументы контекста.

        Returns:
            dict: Контекст шаблона.
        """
        context = super().get_context_data(**kwargs)
        context["title"] = "Доверенности"
        return context

    def get(self, request, *args, **kwargs):
        """Обрабатывает GET-запрос страницы или AJAX-запрос DataTables с учетом прав доступа.

        Args:
            request (HttpRequest): Объект HTTP-запроса.
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы.

        Returns:
            HttpResponse | JsonResponse: Ответ со страницей или JSON-данными для DataTables.
        """
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            search_list = [
                'number', 'issue_date', 'expiry_date',
                'grantee_name_user__title', "organization__short_name",
                "is_received"
            ]
            context = ajax_search(
                request, self, search_list,
                self.get_queryset(), Q(), triger=3
            )
            return JsonResponse(context, safe=False)

        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        """Возвращает отфильтрованный QuerySet доверенностей в зависимости от прав и роли пользователя.

        Returns:
            QuerySet: Отфильтрованный список объектов PowerOfAttorney.
        """
        qs = PowerOfAttorney.objects.all().order_by('-issue_date', '-number')
        user = self.request.user

        if user.is_superuser:
            return qs

        roles = self.get_user_roles()

        if user.pk in roles['full_access']:
            return qs
        elif user.pk in roles['limited_access']:
            # Используем values_list для оптимизации
            persons = BusinessProcessRoutes.objects.filter(
                business_process_type=3
            ).values_list('person_executor', flat=True).distinct()
            # Убираем None
            persons = [p for p in persons if p is not None]
            return qs.filter(initiator_name_user__in=persons)
        else:
            return qs.filter(grantee_name_user=user)


class PoaDetailView(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    """Представление для просмотра детальной информации о доверенности с проверкой прав."""

    model = PowerOfAttorney
    template_name = 'hrdepartment_app/poa_detail.html'
    context_object_name = 'poa'
    permission_required = 'hrdepartment_app.view_powerofattorney'

    def get_queryset(self):
        """Ограничивает доступ к доверенности в соответствии с правами пользователя.

        Returns:
            QuerySet: Допустимые для просмотра объекты PowerOfAttorney.
        """
        qs = super().get_queryset()
        user = self.request.user

        if user.is_superuser:
            return qs

        routes = BusinessProcessRoutes.objects.filter(
            business_process_type=3
        ).values_list('person_executor', 'person_agreement', 'person_clerk')

        full_access = set()
        clerks = set()
        for executor, agreement, clerk in routes:
            if executor:
                full_access.add(executor)
            if agreement:
                full_access.add(agreement)
            if clerk:
                clerks.add(clerk)

        if user.pk in full_access:
            return qs
        elif user.pk in clerks:
            persons = [e for e in BusinessProcessRoutes.objects.filter(
                business_process_type=3
            ).values_list('person_executor', flat=True).distinct() if e is not None]
            return qs.filter(initiator_name_user__in=persons)
        else:
            return qs.filter(grantee_name_user=user)


class PoaCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = PowerOfAttorney
    form_class = PowerOfAttorneyForm
    template_name = 'hrdepartment_app/poa_form.html'
    permission_required = 'hrdepartment_app.add_powerofattorney'
    success_url = reverse_lazy('hrdepartment_app:poa_list')

    def has_permission(self):
        return BusinessProcessRoutes.objects.filter(
            business_process_type=3,
            person_executor=self.request.user
        ).exists()

    def form_valid(self, form):
        form.instance.executor = self.request.user
        return super().form_valid(form)


class PoaUpdateView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    model = PowerOfAttorney
    form_class = PowerOfAttorneyForm
    template_name = 'hrdepartment_app/poa_form.html'
    permission_required = 'hrdepartment_app.change_powerofattorney'
    success_url = reverse_lazy('hrdepartment_app:poa_list')

    def has_permission(self):
        return BusinessProcessRoutes.objects.filter(
            business_process_type=3,
            person_executor=self.request.user
        ).exists()


class PoaMarkReceivedView(LoginRequiredMixin, View):
    success_url = reverse_lazy('hrdepartment_app:poa_list')

    def post(self, request, pk):
        poa = get_object_or_404(PowerOfAttorney, pk=pk)
        if not poa.is_received and request.user == poa.grantee_name_user:
            poa.is_received = True
            poa.received_at = timezone.now()
            poa.received_by_user = request.user
            poa.save()
        return redirect('hrdepartment_app:poa_detail', pk=pk)


class PoaMarkReceivedDeleteView(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):
    model = PowerOfAttorney
    success_url = reverse_lazy('hrdepartment_app:poa_list')
    permission_required = "hrdepartment_app.delete_powerofattorney"

    def has_permission(self):
        return BusinessProcessRoutes.objects.filter(
            business_process_type=3,
            person_executor=self.request.user
        ).exists()


class PSOMemoReportView(LoginRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        month = request.GET.get('month')
        year = request.GET.get('year')

        if not month or not year:
            return render(request, "hrdepartment_app/pso_memo_report.html")

        try:
            month = int(month)
            year = int(year)

            start_date = date(year, month, 1)
            last_day = calendar.monthrange(year, month)[1]
            end_date = date(year, month, last_day)
        except ValueError:
            return HttpResponse("Некорректный формат даты", status=400)

        # Выбираем процессы
        processes = ApprovalOficialMemoProcess.objects.select_related('document', 'document__person').prefetch_related(
            'document__place_production_activity'
        ).filter(
            date_of_arrival__lte=end_date,
            date_of_departure__gte=start_date,
            document__place_production_activity__ticket_control=True,
            document__person__user_work_profile__job__type_of_job='1',
            cancellation=False
        ).distinct().order_by('document__person__last_name', 'document__person__first_name')

        def pluralize_days(count):
            if 11 <= count % 100 <= 19:
                return f"{count} дней"
            if count % 10 == 1:
                return f"{count} день"
            if 2 <= count % 10 <= 4:
                return f"{count} дня"
            return f"{count} дней"

        # Группировка по МПД, затем по сотруднику
        places_dict = {}
        for p in processes:
            if not p.date_of_arrival or not p.date_of_departure:
                continue

            arrival = max(start_date, p.date_of_arrival)
            departure = min(end_date, p.date_of_departure)

            # Подсчет количества дней. Если поездка внутри месяца, считаем дни.
            # Если пользователь просил 7 дней для 13-20, значит это (departure - arrival).days
            # Если 0, то ставим 1.
            days_count = (departure - arrival).days

            date_str = f"с {arrival.strftime('%d.%m.%Y')} по {departure.strftime('%d.%m.%Y')} на {pluralize_days(days_count + 1)}"

            emp = p.document.person
            f_initial = f"{emp.first_name[0]}." if emp.first_name else ""
            s_initial = f"{emp.surname[0]}." if emp.surname else ""
            name = f"{emp.last_name} {f_initial}{s_initial}"

            # Для каждого места назначения, где нужен контроль билетов
            for place in p.document.place_production_activity.all():
                if place.ticket_control:
                    if place.name not in places_dict:
                        places_dict[place.name] = {}
                    if name not in places_dict[place.name]:
                        places_dict[place.name][name] = []
                    places_dict[place.name][name].append(date_str)

        places_list = []
        for place_name, emp_data in places_dict.items():
            emp_list = [{"name": k, "dates": ", ".join(v)} for k, v in emp_data.items()]
            places_list.append({
                "name": place_name,
                "employees": emp_list
            })

        try:
            doc_path = pathlib.Path(settings.BASE_DIR) / "static/DocxTemplates/pso_memo.docx"
            doc = DocxTemplate(doc_path)
            context = {
                "start_date": start_date.strftime('%d.%m.%Y'),
                "end_date": end_date.strftime('%d.%m.%Y'),
                "places": places_list
            }
            doc.render(context)

            file_stream = io.BytesIO()
            doc.save(file_stream)
            file_stream.seek(0)

            response = HttpResponse(
                file_stream.read(),
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            )
            filename = f"Служ.записка ПСО {month}-{year}.docx"
            response['Content-Disposition'] = f"attachment; filename*=UTF-8''{escape_uri_path(filename)}"
            return response
        except Exception as e:
            logger.exception("Ошибка формирования отчета ПСО")
            return HttpResponse(f"Ошибка при формировании отчета: {e}", status=500)


# ==============================================================================
# Справочники регламентных работ: PeriodicWork и OperationalWork
# ==============================================================================


class PeriodicWorkList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """Отображение реестра видов периодических регламентных работ."""

    model = PeriodicWork
    template_name = "hrdepartment_app/periodicwork_list.html"
    permission_required = "hrdepartment_app.view_periodicwork"

    def has_permission(self) -> bool:
        """Проверяет доступ пользователя (суперпользователи и сотрудники имеют доступ)."""
        user = self.request.user
        return user.is_superuser or user.is_staff or super().has_permission()

    def get(self, request, *args, **kwargs):
        """Обрабатывает GET-запрос: JSON для DataTables или HTML-страницу."""
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            items = PeriodicWork.objects.select_related("air_bord_type").all()
            return JsonResponse({"data": [item.get_data() for item in items]})
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст для шаблона реестра."""
        context = super().get_context_data(**kwargs)
        context["title"] = "Периодические работы"
        return context


class PeriodicWorkAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """Создание нового вида периодической регламентной работы."""

    model = PeriodicWork
    form_class = PeriodicWorkForm
    template_name = "hrdepartment_app/periodicwork_form.html"
    permission_required = "hrdepartment_app.add_periodicwork"
    success_url = reverse_lazy("hrdepartment_app:periodic_work_list")

    def has_permission(self) -> bool:
        """Проверяет права на добавление регламентной работы."""
        user = self.request.user
        return user.is_superuser or user.is_staff or super().has_permission()

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст страницы добавления."""
        context = super().get_context_data(**kwargs)
        context["title"] = "Добавить периодическую работу"
        return context


class PeriodicWorkUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """Редактирование параметров периодической регламентной работы."""

    model = PeriodicWork
    form_class = PeriodicWorkForm
    template_name = "hrdepartment_app/periodicwork_form.html"
    permission_required = "hrdepartment_app.change_periodicwork"
    success_url = reverse_lazy("hrdepartment_app:periodic_work_list")

    def has_permission(self) -> bool:
        """Проверяет права на изменение регламентной работы."""
        user = self.request.user
        return user.is_superuser or user.is_staff or super().has_permission()

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст страницы редактирования."""
        context = super().get_context_data(**kwargs)
        obj = self.get_object()
        context["title"] = f"Редактирование: {obj}"
        return context


class PeriodicWorkDelete(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):
    """Удаление периодической регламентной работы."""

    model = PeriodicWork
    template_name = "hrdepartment_app/periodicwork_confirm_delete.html"
    permission_required = "hrdepartment_app.delete_periodicwork"
    success_url = reverse_lazy("hrdepartment_app:periodic_work_list")

    def has_permission(self) -> bool:
        """Проверяет права на удаление регламентной работы."""
        user = self.request.user
        return user.is_superuser or user.is_staff or super().has_permission()

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст диалога подтверждения удаления."""
        context = super().get_context_data(**kwargs)
        context["title"] = "Удаление периодической работы"
        return context


class PeriodicWorkRequirementsView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Управление табелем оснащения оборудованием и СИ для формы периодического ТО (ФАП-145).

    Позволяет инженерам ПТО просматривать состав обязательных приборов и инструментов,
    указывать требуемые типы/модели СИ (EquipmentTypeModel), допустимые аналоги,
    количество и пункт технологической карты регламента.
    """

    permission_required = "hrdepartment_app.change_periodicwork"
    template_name = "hrdepartment_app/periodicwork_requirements.html"

    def has_permission(self) -> bool:
        """Проверяет права доступа: суперпользователь, staff или явное право."""
        user = self.request.user
        return bool(user.is_authenticated and (user.is_superuser or user.is_staff or user.has_perm(self.permission_required)))

    def get(self, request, pk: int, *args, **kwargs) -> HttpResponse:
        """Отображает текущий табель оснащения и форму добавления нового требования."""
        periodic_work = get_object_or_404(PeriodicWork.objects.select_related("air_bord_type"), pk=pk)
        requirements = periodic_work.equipment_requirements.select_related(
            "equipment_name", "required_type"
        ).prefetch_related("allowed_substitutes").all()

        form = MaintenanceWorkEquipmentRequirementForm(periodic_work=periodic_work)
        copy_form = MaintenanceWorkRequirementsCopyForm(current_work=periodic_work)
        context = {
            "periodic_work": periodic_work,
            "requirements": requirements,
            "form": form,
            "copy_form": copy_form,
            "title": f"Табель оснащения СИ: {periodic_work}",
            "return_to": request.GET.get("return_to", ""),
            "target_mpd": request.GET.get("target_mpd", ""),
            "date_start": request.GET.get("date_start", ""),
        }
        return render(request, self.template_name, context)

    def post(self, request, pk: int, *args, **kwargs) -> HttpResponse:
        """Обрабатывает добавление новой позиции в табель оснащения регламента."""
        periodic_work = get_object_or_404(PeriodicWork.objects.select_related("air_bord_type"), pk=pk)
        form = MaintenanceWorkEquipmentRequirementForm(request.POST, periodic_work=periodic_work)

        return_to = request.POST.get("return_to", "")
        target_mpd = request.POST.get("target_mpd", "")
        date_start = request.POST.get("date_start", "")

        if form.is_valid():
            req = form.save()
            messages.success(
                request,
                f"Позиция «{req.equipment_name.name}» (тип: {req.required_type.name if req.required_type else 'любой'}) "
                f"успешно добавлена в табель регламента {periodic_work}."
            )
            redirect_url = reverse("hrdepartment_app:periodic_work_requirements", kwargs={"pk": pk})
            params = []
            if return_to:
                params.append(f"return_to={return_to}")
            if target_mpd:
                params.append(f"target_mpd={target_mpd}")
            if date_start:
                params.append(f"date_start={date_start}")
            if params:
                redirect_url += "?" + "&".join(params)
            return redirect(redirect_url)

        requirements = periodic_work.equipment_requirements.select_related(
            "equipment_name", "required_type"
        ).prefetch_related("allowed_substitutes").all()
        copy_form = MaintenanceWorkRequirementsCopyForm(current_work=periodic_work)

        messages.error(request, "Ошибка при добавлении требования к оборудованию. Пожалуйста, проверьте поля формы.")
        context = {
            "periodic_work": periodic_work,
            "requirements": requirements,
            "form": form,
            "copy_form": copy_form,
            "title": f"Табель оснащения СИ: {periodic_work}",
            "return_to": return_to,
            "target_mpd": target_mpd,
            "date_start": date_start,
        }
        return render(request, self.template_name, context)


class PeriodicWorkRequirementDeleteView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Удаление требования из табеля оснащения регламентной работы."""

    permission_required = "hrdepartment_app.change_periodicwork"

    def has_permission(self) -> bool:
        user = self.request.user
        return bool(user.is_authenticated and (user.is_superuser or user.is_staff or user.has_perm(self.permission_required)))

    def post(self, request, pk: int, *args, **kwargs) -> HttpResponse:
        req = get_object_or_404(MaintenanceWorkEquipmentRequirement, pk=pk)
        work_pk = req.periodic_work_id
        eq_title = str(req.equipment_name)
        req.delete()
        messages.success(request, f"Позиция «{eq_title}» удалена из табеля оснащения.")

        return_to = request.POST.get("return_to", "")
        target_mpd = request.POST.get("target_mpd", "")
        date_start = request.POST.get("date_start", "")

        if work_pk:
            redirect_url = reverse("hrdepartment_app:periodic_work_requirements", kwargs={"pk": work_pk})
            params = []
            if return_to:
                params.append(f"return_to={return_to}")
            if target_mpd:
                params.append(f"target_mpd={target_mpd}")
            if date_start:
                params.append(f"date_start={date_start}")
            if params:
                redirect_url += "?" + "&".join(params)
            return redirect(redirect_url)
        return redirect("hrdepartment_app:periodic_work_list")


class PeriodicWorkRequirementsCopyView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Копирование и тиражирование утвержденного табеля оснащения из другой формы ТО (ФАП-145)."""

    permission_required = "hrdepartment_app.change_periodicwork"

    def has_permission(self) -> bool:
        """Проверяет права доступа к модификации регламентов ТО."""
        user = self.request.user
        return bool(user.is_authenticated and (user.is_superuser or user.is_staff or user.has_perm(self.permission_required)))

    def post(self, request, pk: int, *args, **kwargs) -> HttpResponse:
        """Обрабатывает POST-запрос на копирование табеля оснащения."""
        target_work = get_object_or_404(PeriodicWork.objects.select_related("air_bord_type"), pk=pk)
        form = MaintenanceWorkRequirementsCopyForm(request.POST, current_work=target_work)

        return_to = request.POST.get("return_to", "")
        target_mpd = request.POST.get("target_mpd", "")
        date_start = request.POST.get("date_start", "")

        redirect_url = reverse("hrdepartment_app:periodic_work_requirements", kwargs={"pk": pk})
        params = []
        if return_to:
            params.append(f"return_to={return_to}")
        if target_mpd:
            params.append(f"target_mpd={target_mpd}")
        if date_start:
            params.append(f"date_start={date_start}")
        if params:
            redirect_url += "?" + "&".join(params)

        if form.is_valid():
            source_work = form.cleaned_data["source_work"]
            mode = form.cleaned_data["mode"]
            try:
                created_count, skipped_count = copy_work_equipment_requirements(
                    source_work=source_work,
                    target_work=target_work,
                    mode=mode,
                )
                if mode == "replace":
                    messages.success(
                        request,
                        f"Табель успешно перезаписан: скопировано {created_count} требований из регламента «{source_work}»."
                    )
                else:
                    messages.success(
                        request,
                        f"Табель дополнен: добавлено {created_count} новых требований из «{source_work}» "
                        f"(пропущено {skipped_count} уже имеющихся)."
                    )
            except Exception as e:
                logger.error(f"Error copying requirements: {e}")
                messages.error(request, f"Ошибка при копировании требований: {e}")
        else:
            messages.error(request, "Ошибка валидации формы копирования. Выберите форму ТО-источник.")

        return redirect(redirect_url)



class OperationalWorkList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """Отображение реестра видов оперативных регламентных работ."""

    model = OperationalWork
    template_name = "hrdepartment_app/operationalwork_list.html"
    permission_required = "hrdepartment_app.view_operationalwork"

    def has_permission(self) -> bool:
        """Проверяет доступ пользователя (суперпользователи и сотрудники имеют доступ)."""
        user = self.request.user
        return user.is_superuser or user.is_staff or super().has_permission()

    def get(self, request, *args, **kwargs):
        """Обрабатывает GET-запрос: JSON для DataTables или HTML-страницу."""
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            items = OperationalWork.objects.select_related("air_bord_type").all()
            return JsonResponse({"data": [item.get_data() for item in items]})
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст для шаблона реестра."""
        context = super().get_context_data(**kwargs)
        context["title"] = "Оперативные работы"
        return context


class OperationalWorkAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    """Создание нового вида оперативной работы."""

    model = OperationalWork
    form_class = OperationalWorkForm
    template_name = "hrdepartment_app/operationalwork_form.html"
    permission_required = "hrdepartment_app.add_operationalwork"
    success_url = reverse_lazy("hrdepartment_app:operational_work_list")

    def has_permission(self) -> bool:
        """Проверяет права на добавление оперативной работы."""
        user = self.request.user
        return user.is_superuser or user.is_staff or super().has_permission()

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст страницы добавления."""
        context = super().get_context_data(**kwargs)
        context["title"] = "Добавить оперативную работу"
        return context


class OperationalWorkUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    """Редактирование параметров оперативной работы."""

    model = OperationalWork
    form_class = OperationalWorkForm
    template_name = "hrdepartment_app/operationalwork_form.html"
    permission_required = "hrdepartment_app.change_operationalwork"
    success_url = reverse_lazy("hrdepartment_app:operational_work_list")

    def has_permission(self) -> bool:
        """Проверяет права на изменение оперативной работы."""
        user = self.request.user
        return user.is_superuser or user.is_staff or super().has_permission()

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст страницы редактирования."""
        context = super().get_context_data(**kwargs)
        obj = self.get_object()
        context["title"] = f"Редактирование: {obj}"
        return context


class OperationalWorkDelete(PermissionRequiredMixin, LoginRequiredMixin, DeleteView):
    """Удаление вида оперативной работы."""

    model = OperationalWork
    template_name = "hrdepartment_app/operationalwork_confirm_delete.html"
    permission_required = "hrdepartment_app.delete_operationalwork"
    success_url = reverse_lazy("hrdepartment_app:operational_work_list")

    def has_permission(self) -> bool:
        """Проверяет права на удаление оперативной работы."""
        user = self.request.user
        return user.is_superuser or user.is_staff or super().has_permission()

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст диалога подтверждения удаления."""
        context = super().get_context_data(**kwargs)
        context["title"] = "Удаление оперативной работы"
        return context


# ==============================================================================
# УЧЕТ НАРАБОТКИ ВС И РАСЧЕТ ПОДХОДОВ К РЕГЛАМЕНТАМ ТО (ФАП-367, РАЗД. XIV)
# ==============================================================================


class AircraftHoursListView(LoginRequiredMixin, ListView):
    """Реестр наработки воздушных судов и расчет подходов к регламентному ТО.

    Отображает текущий статус парка ВС (СНЭ, ППР, посадки), ближайшие подходы
    к периодическим регламентам ТО по ФАП-367, историю фиксации наработки,
    а также формы ручного добавления и пакетного импорта из Excel/CSV.
    """

    model = AircraftHoursTracking
    template_name = "hrdepartment_app/aircrafthours_list.html"

    def get(self, request, *args, **kwargs):
        """Обрабатывает запросы реестра: JSON для DataTables или HTML-страницу."""
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            tab = request.GET.get("tab", "approaches")

            if tab == "history":
                records = (
                    AircraftHoursTracking.objects.select_related("air_board", "air_board__type_property", "created_by")
                    .order_by("-record_date", "-created_at")[:1000]
                )
                return JsonResponse({"data": [r.get_data() for r in records]})

            # Режим по умолчанию: сводная таблица парка ВС с подходами к ТО
            active_aircraft = (
                Estate.objects.filter(decommission_date__isnull=True, type_property__isnull=False)
                .select_related("type_property")
                .order_by("type_property__type_property", "registration_number")
            )
            data = []
            for board in active_aircraft:
                latest = get_aircraft_latest_hours(board)
                cur_hours = float(latest.flight_hours) if latest and latest.flight_hours else 0.0
                cur_tsor = float(latest.flight_hours_tsor) if latest and latest.flight_hours_tsor else 0.0
                cur_cycles = latest.flight_cycles if latest and latest.flight_cycles else 0
                last_date = latest.record_date.strftime("%d.%m.%Y г.") if latest else "—"

                nearest = get_nearest_maintenance_approach(board, current_hours=cur_hours)
                nearest_badge = nearest["badge_html"] if nearest else '<span class="badge bg-secondary">Нет регламентов</span>'
                nearest_work = f"{nearest['code']} ({nearest['name']})" if nearest else "—"
                remaining_val = nearest["remaining_hours"] if nearest else 999999.0

                data.append({
                    "pk": board.pk,
                    "registration_number": board.registration_number,
                    "type_property": str(board.type_property) if board.type_property else "—",
                    "factory_number": board.factory_number or "—",
                    "flight_hours": cur_hours,
                    "flight_hours_tsor": cur_tsor,
                    "flight_cycles": cur_cycles,
                    "record_date": last_date,
                    "nearest_work": nearest_work,
                    "nearest_badge": nearest_badge,
                    "remaining_hours": remaining_val,
                })

            return JsonResponse({"data": data})

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст для страницы дашборда и реестра."""
        context = super().get_context_data(**kwargs)
        active_aircraft = (
            Estate.objects.filter(decommission_date__isnull=True, type_property__isnull=False)
            .select_related("type_property")
        )

        total_aircraft = active_aircraft.count()
        overdue_count = 0
        due_count = 0
        ok_count = 0

        for board in active_aircraft:
            nearest = get_nearest_maintenance_approach(board)
            if nearest:
                if nearest["status"] == "overdue":
                    overdue_count += 1
                elif nearest["status"] == "due":
                    due_count += 1
                else:
                    ok_count += 1

        context.update({
            "title": "Учет наработки ВС и подходы к регламентному ТО",
            "tracking_form": AircraftHoursTrackingForm(),
            "import_form": AircraftHoursImportForm(),
            "kpi_total": total_aircraft,
            "kpi_overdue": overdue_count,
            "kpi_due": due_count,
            "kpi_ok": ok_count,
        })
        return context


class AircraftHoursAddView(LoginRequiredMixin, View):
    """Ручная фиксация показателей наработки воздушного судна."""

    def post(self, request, *args, **kwargs):
        """Обрабатывает сохранение записи наработки."""
        form = AircraftHoursTrackingForm(request.POST)
        if form.is_valid():
            record = form.save(commit=False)
            record.source = HoursTrackingSource.MANUAL
            record.created_by = request.user
            record.save()

            if request.headers.get("x-requested-with") == "XMLHttpRequest":
                return JsonResponse({
                    "success": True,
                    "message": f"Наработка для ВС {record.air_board} успешно зафиксирована.",
                })
            messages.success(request, f"Наработка для ВС {record.air_board} успешно зафиксирована.")
            return redirect("hrdepartment_app:aircraft_hours_list")

        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse({"success": False, "errors": form.errors}, status=400)

        messages.error(request, "Пожалуйста, исправьте ошибки в форме.")
        return redirect("hrdepartment_app:aircraft_hours_list")


class AircraftHoursExcelTemplateDownloadView(LoginRequiredMixin, View):
    """Генерация и скачивание эталонного шаблона Excel (.xlsx) с предзаполненными ВС."""

    def get(self, request, *args, **kwargs):
        """Отдает бинарный файл .xlsx с активным парком ВС."""
        content = generate_aircraft_hours_excel_template()
        filename = f"barkol_aircraft_hours_{timezone.now():%Y%m%d}.xlsx"
        response = HttpResponse(
            content,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class AircraftHoursImportView(LoginRequiredMixin, View):
    """Пакетный импорт наработки ВС из загруженного файла Excel (.xlsx) или CSV."""

    def post(self, request, *args, **kwargs):
        """Выполняет валидацию и транзакционный импорт данных."""
        form = AircraftHoursImportForm(request.POST, request.FILES)
        if not form.is_valid():
            err_msg = "Ошибка валидации файла: " + "; ".join(
                f"{k}: {', '.join(v)}" for k, v in form.errors.items()
            )
            if request.headers.get("x-requested-with") == "XMLHttpRequest":
                return JsonResponse({"success": False, "errors": [err_msg]}, status=400)
            messages.error(request, err_msg)
            return redirect("hrdepartment_app:aircraft_hours_list")

        uploaded_file = request.FILES["file"]
        filename = uploaded_file.name.lower()

        if filename.endswith(".xlsx"):
            success, count, errors = import_aircraft_hours_from_excel(
                uploaded_file,
                user=request.user,
            )
        elif filename.endswith(".csv"):
            success, count, errors = import_aircraft_hours_from_csv(
                uploaded_file.read(),
                user=request.user,
            )
        else:
            success, count, errors = False, 0, ["Неподдерживаемый формат файла (требуется .xlsx или .csv)."]

        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse({
                "success": success,
                "count": count,
                "errors": errors,
                "message": f"Успешно импортировано записей: {count}" if success else "Ошибки при импорте",
            })

        if success:
            messages.success(request, f"Пакетный импорт завершен: успешно добавлено {count} записей наработки ВС.")
        else:
            first_errors = "<br>• " + "<br>• ".join(errors[:10])
            if len(errors) > 10:
                first_errors += f"<br>... и еще {len(errors) - 10} ошибок."
            messages.error(request, f"Импорт отклонен из-за ошибок в файле:{first_errors}")

        return redirect("hrdepartment_app:aircraft_hours_list")


class AircraftMaintenanceApproachesAPIView(LoginRequiredMixin, View):
    """REST API получения детального расчета всех подходов к регламентам ТО для выбранного ВС."""

    def get(self, request, pk: int, *args, **kwargs):
        """Возвращает JSON со списком всех регламентов и остатком часов."""
        board = get_object_or_404(Estate, pk=pk)
        latest = get_aircraft_latest_hours(board)
        cur_hours = float(latest.flight_hours) if latest and latest.flight_hours else 0.0
        cur_tsor = float(latest.flight_hours_tsor) if latest and latest.flight_hours_tsor else 0.0
        cur_cycles = latest.flight_cycles if latest and latest.flight_cycles else 0

        approaches = calculate_maintenance_approaches(board, current_hours=cur_hours)

        return JsonResponse({
            "success": True,
            "aircraft": {
                "pk": board.pk,
                "registration_number": board.registration_number,
                "type_property": str(board.type_property) if board.type_property else "—",
                "factory_number": board.factory_number or "—",
                "flight_hours": cur_hours,
                "flight_hours_tsor": cur_tsor,
                "flight_cycles": cur_cycles,
                "record_date": latest.record_date.strftime("%d.%m.%Y г.") if latest else "—",
            },
            "approaches": approaches,
        })


class OutfitCardCRSDownloadView(LoginRequiredMixin, View):
    """Выгрузка Свидетельства о выполнении ТО ВС (CRS) по Приложению № 1 к ФАП-367 в формате Word (.docx)."""

    def get(self, request, pk: int, *args, **kwargs):
        """Генерирует и отдает файл Word Свидетельства CRS для выбранной карты-наряда.

        Args:
            request: HTTP-запрос от пользователя.
            pk: Первичный ключ карты-наряда (OutfitCard).

        Returns:
            HttpResponse с вложенным .docx файлом и заголовком Content-Disposition.
        """
        card = get_object_or_404(OutfitCard, pk=pk)
        try:
            docx_content = generate_crs_docx(card)
        except Exception as exc:
            messages.error(request, f"Ошибка при формировании Свидетельства CRS: {exc}")
            return redirect("hrdepartment_app:outfit_card_detail", pk=pk)

        reg_clean = (
            card.air_board.registration_number.replace("-", "").replace(" ", "")
            if card.air_board and card.air_board.registration_number
            else "AC"
        )
        date_str = (
            card.outfit_card_date.strftime("%Y%m%d")
            if card.outfit_card_date
            else timezone.now().strftime("%Y%m%d")
        )
        num_clean = str(card.outfit_card_number or card.pk).replace("/", "_").replace(" ", "")
        filename = f"CRS_{reg_clean}_{num_clean}_{date_str}.docx"

        response = HttpResponse(
            docx_content,
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class MaintenanceReleaseCertificateListView(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    """Представление реестра Журнала свидетельств о выполнении ТО ВС (CRS).

    Реализует интерактивный реестр в соответствии с графами журнала:
    № п/п, Дата выполнения ТО ВС, Тип ВС, Рег. № ВС, Зав. № ВС,
    Наработка ВС, Вид ТО (выполненные работы), Номер свидетельства,
    Подпись (подтверждающего персонала), Дата.
    Поддерживает AJAX DataTables серверную пагинацию и фильтрацию.
    """

    model = MaintenanceReleaseCertificate
    template_name = "hrdepartment_app/crs_certificate_list.html"
    context_object_name = "certificates"
    permission_required = "hrdepartment_app.view_maintenancereleasecertificate"

    def has_permission(self):
        """Проверяет права: доступ открыт суперпользователям, а также при наличии прав на свидетельства или карты-наряды."""
        user = self.request.user
        if not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        return (
            user.has_perm("hrdepartment_app.view_maintenancereleasecertificate")
            or user.has_perm("hrdepartment_app.view_outfitcard")
        )

    def get(self, request, *args, **kwargs):
        """Обрабатывает GET-запрос: отдает HTML страницу либо JSON для DataTables AJAX."""
        query = Q()
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            search_list = [
                "number_seq",
                "certificate_number",
                "aircraft_type",
                "tail_number",
                "factory_number",
                "maintenance_work_scope",
                "certifying_staff_name",
                "certifying_staff_license",
            ]
            context = ajax_search(request, self, search_list, MaintenanceReleaseCertificate, query)
            return JsonResponse(context, safe=False)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        """Формирует контекст шаблона."""
        context = super().get_context_data(**kwargs)
        context["title"] = "Журнал свидетельств о выполнении ТО ВС (CRS)"
        context["current_year"] = timezone.now().year
        return context


class MaintenanceReleaseCertificateDownloadView(LoginRequiredMixin, View):
    """Выгрузка бланка Свидетельства CRS (.docx) по объекту журнала свидетельств."""

    def get(self, request, pk: int, *args, **kwargs):
        """Генерирует и отдает файл Word Свидетельства CRS для выбранной записи журнала.

        Args:
            request: HTTP-запрос от пользователя.
            pk: Первичный ключ свидетельства (MaintenanceReleaseCertificate).

        Returns:
            HttpResponse с вложенным .docx файлом и заголовком Content-Disposition.
        """
        cert = get_object_or_404(MaintenanceReleaseCertificate, pk=pk)
        if not cert.outfit_card:
            messages.error(request, "Для данного свидетельства не привязана исходная карта-наряд.")
            return redirect("hrdepartment_app:crs_certificate_list")

        try:
            docx_content = generate_crs_docx(cert.outfit_card)
        except Exception as exc:
            messages.error(request, f"Ошибка при формировании Свидетельства CRS: {exc}")
            return redirect("hrdepartment_app:crs_certificate_list")

        reg_clean = cert.tail_number.replace("-", "").replace(" ", "")
        date_str = cert.issue_date.strftime("%Y%m%d") if cert.issue_date else timezone.now().strftime("%Y%m%d")
        num_clean = cert.certificate_number.replace("/", "_").replace(" ", "")
        filename = f"CRS_{reg_clean}_{num_clean}_{date_str}.docx"

        response = HttpResponse(
            docx_content,
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class OutfitCardIssueCRSView(LoginRequiredMixin, View):
    """Выписка Свидетельства о выполнении ТО ВС (CRS) на основании карты-наряда."""

    def post(self, request, pk: int, *args, **kwargs):
        """Оформляет и регистрирует свидетельство в журнале на основании карты-наряда.

        Args:
            request: HTTP-запрос от пользователя.
            pk: Первичный ключ карты-наряда (OutfitCard).

        Returns:
            HttpResponseRedirect на детальный просмотр карты-наряда с уведомлением.
        """
        card = get_object_or_404(OutfitCard, pk=pk)
        staff = card.certifying_staff
        if not staff:
            messages.error(
                request,
                "Невозможно выписать свидетельство: в карте-наряде не указан подтверждающий персонал. "
                "Пожалуйста, выберите специалиста в форме выписки свидетельства или укажите его в карте-наряде."
            )
            return redirect(f"{reverse('hrdepartment_app:crs_certificate_create')}?outfit_card={card.pk}")

        from flight_planning.services import get_certifying_staff_authorization
        target_date = card.outfit_card_date_end or card.outfit_card_date or timezone.now().date()
        aircraft_type = card.air_board.type_property if card.air_board else None
        is_auth, doc_no, _ = get_certifying_staff_authorization(
            employee=staff,
            aircraft_type=aircraft_type,
            target_date=target_date,
        )
        if not is_auth:
            messages.warning(
                request,
                f"Внимание: у специалиста {staff.get_full_name()} отсутствует действующая запись о периодическом тестировании за последние 6 месяцев (ФАП-145). Свидетельство зарегистрировано."
            )

        try:
            cert = MaintenanceReleaseCertificate.create_from_outfit_card(card, certifying_staff=staff)
            messages.success(
                request,
                f"Свидетельство о ТО ВС № {cert.certificate_number} успешно зарегистрировано в журнале!"
            )
        except Exception as exc:
            messages.error(request, f"Ошибка при оформлении свидетельства: {exc}")

        return redirect("hrdepartment_app:outfit_card_detail", pk=pk)


class MaintenanceReleaseCertificateCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    """Представление создания и регистрации Свидетельства о ТО ВС (CRS) на портале."""

    model = MaintenanceReleaseCertificate
    form_class = MaintenanceReleaseCertificateCreateForm
    template_name = "hrdepartment_app/crs_certificate_form.html"
    success_url = reverse_lazy("hrdepartment_app:crs_certificate_list")

    def has_permission(self) -> bool:
        """Проверяет права пользователя на регистрацию свидетельства CRS.

        Returns:
            bool: True, если у пользователя есть доступ.
        """
        user = self.request.user
        return (
            user.is_superuser
            or user.is_staff
            or user.has_perm("hrdepartment_app.add_maintenancereleasecertificate")
            or user.has_perm("hrdepartment_app.change_outfitcard")
            or user.has_perm("hrdepartment_app.view_outfitcard")
        )

    def get_initial(self) -> Dict[str, Any]:
        """Заполняет начальные значения формы при переходе по ссылке из карты-наряда.

        Returns:
            Dict[str, Any]: Начальные значения формы.
        """
        initial = super().get_initial()
        outfit_card_id = self.request.GET.get("outfit_card")
        if outfit_card_id:
            try:
                card = OutfitCard.objects.select_related(
                    "air_board", "air_board__type_property", "certifying_staff"
                ).get(pk=outfit_card_id)
                initial["outfit_card"] = card
                if card.certifying_staff:
                    initial["certifying_staff"] = card.certifying_staff
                    if getattr(card.certifying_staff, "maintenance_staff_certificate", ""):
                        initial["certifying_staff_license"] = card.certifying_staff.maintenance_staff_certificate
                m_date = card.outfit_card_date_end or card.outfit_card_date
                if m_date:
                    initial["maintenance_date"] = m_date
                    initial["issue_date"] = m_date
                if card.air_board:
                    if card.air_board.type_property:
                        initial["aircraft_type"] = card.air_board.type_property.type_property
                    initial["tail_number"] = card.air_board.registration_number
                    initial["factory_number"] = card.air_board.factory_number or ""
                from hrdepartment_app.services.crs_document_service import (
                    build_work_scope_text,
                    format_hours_minutes,
                )
                initial["operating_hours"] = format_hours_minutes(card.flight_hours)
                initial["maintenance_work_scope"] = build_work_scope_text(card)
            except OutfitCard.DoesNotExist:
                pass
        return initial

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        """Добавляет контекст заголовка страницы и выбранной карты-наряда.

        Args:
            **kwargs: Произвольные параметры контекста.

        Returns:
            Dict[str, Any]: Контекст шаблона.
        """
        context = super().get_context_data(**kwargs)
        context["title"] = "Выписка Свидетельства о ТО ВС (CRS)"
        outfit_card_id = self.request.GET.get("outfit_card")
        if outfit_card_id:
            try:
                context["selected_card"] = OutfitCard.objects.get(pk=outfit_card_id)
            except OutfitCard.DoesNotExist:
                pass
        return context

    def form_valid(self, form: MaintenanceReleaseCertificateCreateForm) -> HttpResponse:
        """Сохраняет свидетельство, информирует пользователя и перенаправляет в журнал.

        Args:
            form: Проверенная форма создания свидетельства.

        Returns:
            HttpResponse: Редирект в журнал свидетельств CRS.
        """
        cert = form.save()
        messages.success(
            self.request,
            f"Свидетельство о ТО ВС № {cert.certificate_number} успешно выписано и зарегистрировано в журнале!"
        )
        return redirect("hrdepartment_app:crs_certificate_list")


class OutfitCardCRSDataApiView(LoginRequiredMixin, View):
    """AJAX API для получения параметров карты-наряда при оформлении Свидетельства CRS."""

    def get(self, request, pk: int, *args, **kwargs) -> JsonResponse:
        """Возвращает JSON с данными карты-наряда для автозаполнения формы свидетельства.

        Args:
            request: HTTP-запрос.
            pk: Первичный ключ карты-наряда.

        Returns:
            JsonResponse: Реквизиты борта, выполненных регламентов, наработки и персонала.
        """
        card = get_object_or_404(
            OutfitCard.objects.select_related("air_board", "air_board__type_property", "certifying_staff"),
            pk=pk,
        )
        from hrdepartment_app.services.crs_document_service import (
            build_work_scope_text,
            format_hours_minutes,
        )
        air_board = card.air_board
        m_date = card.outfit_card_date_end or card.outfit_card_date
        staff = card.certifying_staff
        data = {
            "outfit_card_id": card.pk,
            "outfit_card_number": card.outfit_card_number,
            "aircraft_type": air_board.type_property.type_property if air_board and air_board.type_property else "",
            "tail_number": air_board.registration_number if air_board else "",
            "factory_number": air_board.factory_number if air_board else "",
            "operating_hours": format_hours_minutes(card.flight_hours),
            "maintenance_work_scope": build_work_scope_text(card),
            "maintenance_date": m_date.strftime("%Y-%m-%d") if m_date else "",
            "certifying_staff_id": staff.pk if staff else "",
            "certifying_staff_name": staff.get_full_name() if staff else "",
            "certifying_staff_license": getattr(staff, "maintenance_staff_certificate", "") if staff else "",
        }
        return JsonResponse(data)


def filter_maintenance_equipment_queryset(
    request: HttpRequest,
) -> Tuple[QuerySet[MaintenanceEquipment], Dict[str, Any]]:
    """Фильтрует набор оборудования, КПА и инструмента ТО ВС на основе параметров GET-запроса.

    Унифицирует логику отбора для интерактивного веб-реестра и официальной печатной ведомости Excel.

    Args:
        request (HttpRequest): Входящий HTTP-запрос с возможными GET-параметрами фильтрации.

    Returns:
        Tuple[QuerySet[MaintenanceEquipment], Dict[str, Any]]: Кортеж, содержащий:
            - QuerySet[MaintenanceEquipment]: Оптимизированная выборка оборудования;
            - Dict[str, Any]: Словарь разобранных параметров фильтрации и текстовой сводки filter_summary.
    """
    qs = (
        MaintenanceEquipment.objects.select_related(
            "production_place",
            "responsible_person",
            "type_model",
            "type_model__equipment_name",
        )
        .prefetch_related("applicable_aircraft_types")
        .order_by("name")
    )
    today = timezone.now().date()
    warning_date = today + timedelta(days=30)
    filter_descriptions: List[str] = []

    # 1. Текстовый поиск
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(part_number__icontains=q)
            | Q(serial_number__icontains=q)
            | Q(marking_code__icontains=q)
            | Q(arshin_verification_number__icontains=q)
            | Q(type_model__name__icontains=q)
            | Q(type_model__equipment_name__name__icontains=q)
        )
        filter_descriptions.append(f"Поиск: «{q}»")

    # 2. Физический статус (operational_status)
    status_filter = request.GET.get("status", "").strip()
    if status_filter:
        qs = qs.filter(operational_status=status_filter)
        status_label = dict(EquipmentOperationalStatus.choices).get(status_filter, status_filter)
        filter_descriptions.append(f"Статус: {status_label}")

    # 3. МПД базирования (production_place)
    mpd_raw = request.GET.get("mpd", "").strip() or request.GET.get("production_place", "").strip()
    selected_mpd = None
    if mpd_raw and mpd_raw.isdigit():
        selected_mpd = int(mpd_raw)
        qs = qs.filter(production_place_id=selected_mpd)
        place = PlaceProductionActivity.objects.filter(pk=selected_mpd).first()
        if place:
            filter_descriptions.append(f"МПД: {place.name}")

    # 4. Категория оборудования (equipment_type)
    category_filter = request.GET.get("category", "").strip() or request.GET.get("equipment_type", "").strip()
    if category_filter:
        qs = qs.filter(equipment_type=category_filter)
        cat_label = dict(EquipmentType.choices).get(category_filter, category_filter)
        filter_descriptions.append(f"Категория: {cat_label}")

    # 5. Метрологический статус (metrology_status)
    metro_filter = request.GET.get("metrology_status", "").strip()
    if metro_filter == "VALID":
        qs = qs.filter(
            Q(operational_status=EquipmentOperationalStatus.SERVICEABLE)
            & (
                Q(verification_type=EquipmentVerificationType.NOT_REQUIRED)
                | Q(next_verification_date__gte=today)
            )
        )
        filter_descriptions.append("Метрология: Годен к применению")
    elif metro_filter == "EXPIRING":
        qs = qs.filter(
            operational_status=EquipmentOperationalStatus.SERVICEABLE,
            next_verification_date__gte=today,
            next_verification_date__lte=warning_date,
        )
        filter_descriptions.append("Метрология: Истекает поверка (≤30 дн.)")
    elif metro_filter == "EXPIRED":
        qs = qs.filter(
            ~Q(verification_type=EquipmentVerificationType.NOT_REQUIRED)
            & (
                Q(next_verification_date__lt=today)
                | Q(next_verification_date__isnull=True)
                | Q(operational_status__in=[EquipmentOperationalStatus.DEFECTIVE, EquipmentOperationalStatus.QUARANTINED])
            )
        )
        filter_descriptions.append("Метрология: Просрочено / Изолятор брака")
    elif metro_filter == "NOT_REQUIRED":
        qs = qs.filter(verification_type=EquipmentVerificationType.NOT_REQUIRED)
        filter_descriptions.append("Метрология: Контроль не требуется")

    filter_summary = "  |  ".join(filter_descriptions) if filter_descriptions else "Все записи (без ограничений)"

    filter_params = {
        "search_query": q,
        "selected_status": status_filter,
        "selected_mpd": selected_mpd or "",
        "selected_category": category_filter,
        "selected_metrology_status": metro_filter,
        "filter_summary": filter_summary,
    }
    return qs, filter_params


class MaintenanceEquipmentListView(LoginRequiredMixin, ListView):
    """Представление реестра оборудования, средств измерений и специнструмента ТО ВС (ФАП-145).

    Обеспечивает оперативный контроль метрологического состояния (поверка/калибровка),
    фильтрацию по физическому статусу, МПД, категории и поиск по P/N, S/N, кодам маркировки и номерам ФГИС «АРШИН».
    """

    model = MaintenanceEquipment
    template_name = "hrdepartment_app/equipment_list.html"
    context_object_name = "equipments"

    def get_queryset(self) -> QuerySet[MaintenanceEquipment]:
        """Возвращает оптимизированный QuerySet оборудования с учетом примененных фильтров."""
        qs, self.filter_params = filter_maintenance_equipment_queryset(self.request)
        return qs

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        """Формирует контекст с агрегированными метрологическими показателями и справочниками."""
        context = super().get_context_data(**kwargs)
        all_eq = MaintenanceEquipment.objects.all()
        today = timezone.now().date()
        warning_date = today + timedelta(days=30)

        total_count = all_eq.count()
        serviceable_count = all_eq.filter(operational_status=EquipmentOperationalStatus.SERVICEABLE).count()
        quarantined_count = all_eq.filter(
            Q(operational_status=EquipmentOperationalStatus.QUARANTINED)
            | Q(operational_status=EquipmentOperationalStatus.DEFECTIVE)
        ).count()
        expiring_count = all_eq.filter(
            operational_status=EquipmentOperationalStatus.SERVICEABLE,
            next_verification_date__gte=today,
            next_verification_date__lte=warning_date,
        ).count()
        expired_count = all_eq.filter(
            operational_status=EquipmentOperationalStatus.SERVICEABLE,
            next_verification_date__lt=today,
        ).count()

        production_places = PlaceProductionActivity.objects.order_by("name")
        equipment_types = EquipmentType.choices
        operational_statuses = EquipmentOperationalStatus.choices

        filter_params = getattr(self, "filter_params", None)
        if not filter_params:
            _, filter_params = filter_maintenance_equipment_queryset(self.request)

        context.update({
            "title": "Реестр оборудования, КПА и специнструмента ТО ВС (ФАП-145)",
            "total_count": total_count,
            "serviceable_count": serviceable_count,
            "quarantined_count": quarantined_count,
            "expiring_count": expiring_count,
            "expired_count": expired_count,
            "today": today,
            "production_places": production_places,
            "equipment_types": equipment_types,
            "operational_statuses": operational_statuses,
            "search_query": filter_params.get("search_query", ""),
            "selected_status": filter_params.get("selected_status", ""),
            "selected_mpd": filter_params.get("selected_mpd", ""),
            "selected_category": filter_params.get("selected_category", ""),
            "selected_metrology_status": filter_params.get("selected_metrology_status", ""),
            "filter_summary": filter_params.get("filter_summary", ""),
            "filtered_count": self.object_list.count() if hasattr(self, "object_list") else total_count,
        })
        return context


class EquipmentExportExcelView(LoginRequiredMixin, View):
    """Выгрузка ведомости оборудования, КПА и специнструмента ТО в Excel для печати (ФАП-145).

    Генерирует стилизованный Excel-файл (.xlsx) с оптимизацией под печать (A4, альбомная ориентация,
    вписывание по ширине, повторение шапки на каждом листе, колонтитулы с нумерацией страниц,
    цветовая маркировка поверок и блок подписей должностных лиц ИАС).
    """

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Обрабатывает GET-запрос выгрузки ведомости оборудования в Excel.

        Args:
            request (HttpRequest): Входящий HTTP-запрос с фильтрами реестра.

        Returns:
            HttpResponse: Потоковый файл Excel со стилизованной печатной ведомостью.
        """
        qs, filter_params = filter_maintenance_equipment_queryset(request)

        user = request.user
        generated_by = (
            getattr(user, "title", None)
            or user.get_full_name()
            or user.username
        )

        return export_maintenance_equipment_to_excel(
            queryset=qs,
            filters_summary=filter_params.get("filter_summary"),
            generated_by=generated_by,
        )


class MaintenanceEquipmentDetailView(LoginRequiredMixin, DetailView):
    """Детальный просмотр карточки оборудования, паспорта, истории поверок и применения в ТО."""

    model = MaintenanceEquipment
    template_name = "hrdepartment_app/equipment_detail.html"
    context_object_name = "equipment"

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует расширенный контекст с историей поверок и нарядов."""
        context = super().get_context_data(**kwargs)
        eq = self.object
        context["verifications"] = eq.verification_records.select_related("created_by").order_by("-verification_date")
        context["usages"] = (
            OutfitCardEquipmentUsage.objects.filter(equipment=eq)
            .select_related("outfit_card", "attached_by")
            .order_by("-attached_at")[:30]
        )
        context["title"] = f"Карточка оборудования: {eq.name}"
        context["today"] = timezone.now().date()
        return context


class MaintenanceEquipmentCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    """Представление создания нового оборудования/инструмента ТО ВС на портале.

    Доступ регулируется наличием разрешения 'hrdepartment_app.add_maintenanceequipment'
    либо статусом суперпользователя (is_superuser). Статус is_staff недостаточен.
    """

    model = MaintenanceEquipment
    form_class = MaintenanceEquipmentForm
    template_name = "hrdepartment_app/equipment_form.html"
    permission_required = "hrdepartment_app.add_maintenanceequipment"
    success_url = reverse_lazy("hrdepartment_app:equipment_list")

    def has_permission(self) -> bool:
        """Проверяет права доступа: только суперпользователь или наличие явного права."""
        user = self.request.user
        if not user.is_authenticated:
            return False
        return user.is_superuser or user.has_perm(self.permission_required)

    def form_valid(self, form):
        """Обрабатывает успешное сохранение формы и выводит уведомление."""
        response = super().form_valid(form)
        messages.success(
            self.request,
            f"Оборудование «{self.object.name}» (P/N: {self.object.part_number or '—'}) успешно зарегистрировано в реестре ТО!"
        )
        return response

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст формы."""
        context = super().get_context_data(**kwargs)
        context["title"] = "Регистрация нового оборудования ТО (ФАП-145)"
        return context


class MaintenanceEquipmentUpdateView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    """Представление редактирования карточки оборудования ТО ВС на портале.

    Доступ регулируется наличием разрешения 'hrdepartment_app.change_maintenanceequipment'
    либо статусом суперпользователя (is_superuser). Статус is_staff недостаточен.
    """

    model = MaintenanceEquipment
    form_class = MaintenanceEquipmentForm
    template_name = "hrdepartment_app/equipment_form.html"
    permission_required = "hrdepartment_app.change_maintenanceequipment"
    success_url = reverse_lazy("hrdepartment_app:equipment_list")

    def has_permission(self) -> bool:
        """Проверяет права доступа: только суперпользователь или наличие явного права."""
        user = self.request.user
        if not user.is_authenticated:
            return False
        return user.is_superuser or user.has_perm(self.permission_required)

    def form_valid(self, form):
        """Обрабатывает успешное сохранение формы и выводит уведомление."""
        response = super().form_valid(form)
        messages.success(
            self.request,
            f"Карточка оборудования «{self.object.name}» успешно обновлена!"
        )
        return response

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст формы."""
        context = super().get_context_data(**kwargs)
        context["title"] = f"Редактирование оборудования: {self.object.name}"
        return context


class MaintenanceEquipmentDeleteView(LoginRequiredMixin, PermissionRequiredMixin, DeleteView):
    """Представление удаления оборудования из реестра при наличии права delete."""

    model = MaintenanceEquipment
    permission_required = "hrdepartment_app.delete_maintenanceequipment"
    success_url = reverse_lazy("hrdepartment_app:equipment_list")

    def has_permission(self) -> bool:
        """Проверяет права доступа: только суперпользователь или наличие явного права."""
        user = self.request.user
        if not user.is_authenticated:
            return False
        return user.is_superuser or user.has_perm(self.permission_required)

    def form_valid(self, form):
        """Уведомление об успешном удалении."""
        obj_name = self.object.name
        response = super().form_valid(form)
        messages.success(self.request, f"Оборудование «{obj_name}» удалено из реестра.")
        return response


class EquipmentVerificationRecordCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    """Представление регистрации новой поверки/калибровки оборудования на портале (102-ФЗ).

    Доступ регулируется наличием разрешения 'hrdepartment_app.add_equipmentverificationrecord'
    либо статусом суперпользователя (is_superuser). Статус is_staff недостаточен.
    """

    model = EquipmentVerificationRecord
    form_class = EquipmentVerificationRecordForm
    template_name = "hrdepartment_app/equipment_verification_form.html"
    permission_required = "hrdepartment_app.add_equipmentverificationrecord"

    def has_permission(self) -> bool:
        """Проверяет права доступа: только суперпользователь или наличие явного права."""
        user = self.request.user
        if not user.is_authenticated:
            return False
        return user.is_superuser or user.has_perm(self.permission_required)

    def get_initial(self) -> Dict[str, Any]:
        """Предзаполняет связанное оборудование, если передан параметр equipment в GET."""
        initial = super().get_initial()
        eq_id = self.request.GET.get("equipment")
        if eq_id:
            try:
                initial["equipment"] = MaintenanceEquipment.objects.get(pk=eq_id)
            except MaintenanceEquipment.DoesNotExist:
                pass
        return initial

    def form_valid(self, form):
        """Привязывает автора записи и выполняет редирект в карточку оборудования."""
        form.instance.created_by = self.request.user
        response = super().form_valid(form)
        messages.success(
            self.request,
            f"Запись о поверке прибора «{self.object.equipment.name}» успешно внесена. "
            f"Срок действия обновлен до {self.object.valid_until.strftime('%d.%m.%Y') if self.object.valid_until else 'бессрочно'}."
        )
        return response

    def get_success_url(self) -> str:
        """Перенаправляет пользователя в детальный паспорт прибора."""
        if self.object and self.object.equipment_id:
            return reverse("hrdepartment_app:equipment_detail", kwargs={"pk": self.object.equipment_id})
        return reverse("hrdepartment_app:equipment_list")

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекст формы."""
        context = super().get_context_data(**kwargs)
        eq_id = self.request.GET.get("equipment")
        if eq_id:
            context["target_equipment"] = MaintenanceEquipment.objects.filter(pk=eq_id).first()
        context["title"] = "Регистрация свидетельства о поверке/калибровке (102-ФЗ)"
        return context


class EquipmentTypesByNameHTMXView(LoginRequiredMixin, View):
    """HTMX-контроллер зависимого каскадного выбора типов/моделей СИ.

    Принимает GET-параметр `name_id` (ID выбранного EquipmentName) или `name`
    и возвращает список HTML-тегов <option> для элемента выбора типа оборудования (#id_type_model).
    """

    def get(self, request, *args, **kwargs) -> HttpResponse:
        name_id = request.GET.get("name_id") or request.GET.get("equipment_name")
        options = ['<option value="">--- Выберите утвержденный тип/модель СИ ---</option>']

        if name_id:
            qs = EquipmentTypeModel.objects.filter(equipment_name_id=name_id).order_by("name")
            for item in qs:
                options.append(
                    f'<option value="{item.pk}" data-part="{item.part_number}" '
                    f'data-interval="{item.default_interval_months}" '
                    f'data-arshin="{item.arshin_type_number}">{item.name}</option>'
                )
        return HttpResponse("\n".join(options))


class EquipmentAllocationDashboardView(LoginRequiredMixin, TemplateView):
    """Интерактивный дашборд проверки готовности МПД к проведению ТО ВС (ФАП-145).

    Позволяет инженерам ПТО и ведущим инженерам МПД выбрать форму ТО (ПТО / ОТО),
    целевое место базирования и даты проведения для комплексной оценки обеспеченности
    приборами, выявления дефицита и оперативного формирования заявок на перемещение.
    """

    template_name = "hrdepartment_app/equipment_allocation_dashboard.html"

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        form = EquipmentAllocationFilterForm(self.request.GET or None)

        report = None
        work_obj = None
        work_type = None
        if form.is_valid():
            work_type = form.cleaned_data["work_type"]
            target_mpd = form.cleaned_data["target_mpd"]
            date_start = form.cleaned_data["date_start"]
            buffer_days = form.cleaned_data["safety_buffer_days"]

            if work_type == "periodic":
                work_obj = form.cleaned_data.get("periodic_work")
            else:
                work_obj = form.cleaned_data.get("operational_work")

            if work_obj and target_mpd:
                service = EquipmentAllocationService(
                    work_object=work_obj,
                    target_mpd=target_mpd,
                    target_date_start=date_start,
                    safety_buffer_days=buffer_days,
                )
                report = service.calculate_allocation()

        context["form"] = form
        context["report"] = report
        context["selected_work_obj"] = work_obj
        context["work_type"] = work_type
        context["title"] = "Умный подбор оборудования ТО по МПД (ФАП-145)"
        return context


class EquipmentTransferRequestListView(LoginRequiredMixin, ListView):
    """Реестр меж-МПД заявок на перемещение оборудования и специнструмента (ФАП-145)."""

    model = EquipmentTransferRequest
    template_name = "hrdepartment_app/equipment_transfer_list.html"
    context_object_name = "transfers"
    paginate_by = 30

    def get_queryset(self):
        qs = (
            EquipmentTransferRequest.objects.select_related(
                "equipment",
                "equipment__type_model",
                "from_mpd",
                "to_mpd",
                "target_periodic_work",
                "target_operational_work",
                "created_by",
            )
            .order_by("-created_at")
        )
        status_filter = self.request.GET.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)

        from_mpd_id = self.request.GET.get("from_mpd")
        if from_mpd_id:
            qs = qs.filter(from_mpd_id=from_mpd_id)

        to_mpd_id = self.request.GET.get("to_mpd")
        if to_mpd_id:
            qs = qs.filter(to_mpd_id=to_mpd_id)

        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(
                Q(equipment__name__icontains=q)
                | Q(equipment__serial_number__icontains=q)
                | Q(tracking_number__icontains=q)
                | Q(notes__icontains=q)
            )

        return qs

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        all_transfers = EquipmentTransferRequest.objects.all()

        context["title"] = "Реестр перемещений оборудования между МПД"
        context["status_choices"] = EquipmentTransferStatus.choices
        context["selected_status"] = self.request.GET.get("status", "")
        context["selected_from_mpd"] = self.request.GET.get("from_mpd", "")
        context["selected_to_mpd"] = self.request.GET.get("to_mpd", "")
        context["search_query"] = self.request.GET.get("q", "").strip()
        context["mpd_list"] = PlaceProductionActivity.objects.all().order_by("name")

        # KPI-метрики для аналитических карточек
        context["kpi_total"] = all_transfers.count()
        context["kpi_requested"] = all_transfers.filter(status=EquipmentTransferStatus.REQUESTED).count()
        context["kpi_in_transit"] = all_transfers.filter(status=EquipmentTransferStatus.IN_TRANSIT).count()
        context["kpi_delivered"] = all_transfers.filter(status=EquipmentTransferStatus.DELIVERED).count()
        context["kpi_returned"] = all_transfers.filter(status=EquipmentTransferStatus.RETURNED).count()
        return context


class EquipmentTransferRequestCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    """Создание заявки на меж-МПД перемещение инструмента под форму ТО."""

    model = EquipmentTransferRequest
    form_class = EquipmentTransferRequestForm
    template_name = "hrdepartment_app/equipment_transfer_form.html"
    permission_required = "hrdepartment_app.add_equipmenttransferrequest"

    def has_permission(self) -> bool:
        user = self.request.user
        return bool(user.is_superuser or user.has_perm(self.permission_required))

    def get_initial(self) -> Dict[str, Any]:
        initial = super().get_initial()
        eq_id = self.request.GET.get("equipment")
        from_mpd_id = self.request.GET.get("from_mpd")
        to_mpd_id = self.request.GET.get("to_mpd")
        pw_id = self.request.GET.get("periodic_work")
        ow_id = self.request.GET.get("operational_work")
        req_date = self.request.GET.get("required_date")

        if eq_id:
            initial["equipment"] = eq_id
        if from_mpd_id:
            initial["from_mpd"] = from_mpd_id
        if to_mpd_id:
            initial["to_mpd"] = to_mpd_id
        if pw_id:
            initial["target_periodic_work"] = pw_id
        if ow_id:
            initial["target_operational_work"] = ow_id
        if req_date:
            try:
                initial["required_date"] = req_date
            except Exception:
                pass
        return initial

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        response = super().form_valid(form)
        messages.success(
            self.request,
            f"Заявка #{self.object.pk} на перемещение прибора «{self.object.equipment.name}» "
            f"успешно создана в статусе «{self.object.get_status_display()}»."
        )
        return response

    def get_success_url(self) -> str:
        return reverse("hrdepartment_app:equipment_transfer_list")

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context["title"] = "Создание заявки на перемещение оборудования"
        return context


class EquipmentTransferRequestStatusUpdateView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Смена статуса заявки на меж-МПД перемещение инструмента."""

    permission_required = "hrdepartment_app.change_equipmenttransferrequest"

    def has_permission(self) -> bool:
        user = self.request.user
        return bool(user.is_superuser or user.has_perm(self.permission_required))

    def post(self, request, pk: int, *args, **kwargs):
        transfer = get_object_or_404(EquipmentTransferRequest, pk=pk)
        new_status = request.POST.get("status")
        tracking_number = request.POST.get("tracking_number")
        notes = request.POST.get("notes")

        if new_status and new_status in EquipmentTransferStatus.values:
            transfer.status = new_status
            if tracking_number is not None and tracking_number.strip():
                transfer.tracking_number = tracking_number.strip()
            if notes and notes.strip():
                timestamp = timezone.now().strftime("%d.%m.%Y %H:%M")
                author = request.user.title or request.user.username
                new_note = f"[{timestamp} {author}]: {notes.strip()}"
                transfer.notes = f"{transfer.notes}\n{new_note}".strip() if transfer.notes else new_note

            if new_status == EquipmentTransferStatus.DELIVERED:
                transfer.equipment.production_place = transfer.to_mpd
                transfer.equipment.save(update_fields=["production_place"])
            elif new_status == EquipmentTransferStatus.RETURNED:
                transfer.equipment.production_place = transfer.from_mpd
                transfer.equipment.save(update_fields=["production_place"])
            transfer.save()
            messages.success(request, f"Статус заявки #{transfer.pk} обновлен: «{transfer.get_status_display()}».")

        return redirect(reverse("hrdepartment_app:equipment_transfer_list"))


class EquipmentImportExcelView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Представление пакетного импорта реестра оборудования и метрологического графика из Excel.

    Обеспечивает загрузку книг Excel (.xlsx, .xlsm), выбор рабочего листа,
    режим предварительного тестирования (dry-run) и боевой записи с формированием
    интерактивного отчета об изменениях (создано/обновлено/записей поверок).
    Доступ регулируется наличием разрешения 'hrdepartment_app.add_maintenanceequipment'
    либо статусом суперпользователя.

    Attributes:
        permission_required (str): Идентификатор требуемого разрешения Django.
        template_name (str): Путь к шаблону формы и отчета импорта.
    """

    permission_required = "hrdepartment_app.add_maintenanceequipment"
    template_name = "hrdepartment_app/equipment_import_excel.html"

    def has_permission(self) -> bool:
        """Проверяет права доступа текущего пользователя.

        Returns:
            bool: True, если пользователь суперпользователь или обладает правом add_maintenanceequipment.
        """
        user = self.request.user
        if not user.is_authenticated:
            return False
        return bool(user.is_superuser or user.has_perm(self.permission_required))

    def get(self, request, *args, **kwargs) -> HttpResponse:
        """Отображает форму загрузки файла Excel и сводную статистику базы данных.

        Args:
            request (HttpRequest): Объект HTTP-запроса.

        Returns:
            HttpResponse: Отрендеренная HTML-страница с формой загрузки.
        """
        form = EquipmentExcelImportForm()
        context = {
            "title": "Пакетный импорт оборудования и СИ из Excel (ФАП-145)",
            "form": form,
            "total_equipment_count": MaintenanceEquipment.objects.count(),
            "total_types_count": EquipmentTypeModel.objects.count(),
            "total_verifications_count": EquipmentVerificationRecord.objects.count(),
            "report": None,
        }
        return render(request, self.template_name, context)

    def post(self, request, *args, **kwargs) -> HttpResponse:
        """Обрабатывает загруженный файл книги Excel и выполняет импорт.

        Args:
            request (HttpRequest): Объект HTTP-запроса с файлом в request.FILES.

        Returns:
            HttpResponse: Отрендеренная HTML-страница со сводным отчетом об импорте.
        """
        form = EquipmentExcelImportForm(request.POST, request.FILES)
        report = None
        if form.is_valid():
            uploaded_file = form.cleaned_data["excel_file"]
            sheet_name = form.cleaned_data["sheet_name"]
            dry_run = form.cleaned_data["dry_run"]

            service = EquipmentExcelImportService()
            report = service.import_from_excel(
                file_path_or_obj=uploaded_file,
                sheet_name=sheet_name,
                dry_run=dry_run,
            )

            if report.is_success:
                mode_str = "в режиме симуляции (база данных не изменена)" if dry_run else "в боевом режиме (данные записаны)"
                messages.success(
                    request,
                    f"Импорт файла «{uploaded_file.name}» успешно выполнен {mode_str}. "
                    f"Обработано строк: {report.total_rows_read}, создано: {report.created_equipment_count}, "
                    f"обновлено: {report.updated_equipment_count}, записей поверок: {report.verifications_recorded}."
                )
            else:
                messages.error(
                    request,
                    f"При импорте файла «{uploaded_file.name}» возникли ошибки. См. детальный журнал ниже."
                )

        context = {
            "title": "Пакетный импорт оборудования и СИ из Excel (ФАП-145)",
            "form": form,
            "total_equipment_count": MaintenanceEquipment.objects.count(),
            "total_types_count": EquipmentTypeModel.objects.count(),
            "total_verifications_count": EquipmentVerificationRecord.objects.count(),
            "report": report,
        }
        return render(request, self.template_name, context)






