import csv
import datetime
import hashlib
import json
import uuid
from collections import defaultdict
from io import BytesIO
from itertools import chain
from urllib.parse import urlencode

import pandas as pd
import qrcode
from dateutil.rrule import rrule, DAILY
from django.apps import apps
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import transaction, OperationalError
from django.template.loader import render_to_string
from django.utils.crypto import get_random_string
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin, UserPassesTestMixin
from django.db.models import Q, F, ForeignKey, Count, Prefetch
from django.http import JsonResponse, QueryDict, HttpResponse, FileResponse
from django.shortcuts import render, HttpResponseRedirect, redirect, get_object_or_404
from django.views.generic import DetailView, UpdateView, CreateView, ListView, TemplateView, DeleteView
from qrcode.image.styledpil import StyledPilImage
from qrcode.image.styles.moduledrawers import CircleModuleDrawer
from typing import Dict, Any, List, Optional, Tuple, Union
from django.core.validators import validate_email, ValidationError as DjangoValidationError
from rest_framework import viewsets

from administration_app.models import PortalProperty
from administration_app.security_service import record_security_event
from administration_app.services import TemplateService
from administration_app.utils import boolean_return, get_jsons_data, \
    change_session_context, format_name_initials, get_year_interval, get_client_ip, adjust_time, \
    process_group, process_group_interval, seconds_to_hhmm, get_active_user, get_today_data_delta, \
    get_jsons_data_filter, get_task_title_with_icon
from contracts_app.models import TypeDocuments, Contract, TypeProperty
from contracts_app.templatetags.custom import FIO_format
from customers_app.customers_util import get_database_user_work_profile, get_database_user, get_identity_documents, \
    get_settlement_sheet, get_vacation_days, prepare_consent_context
from customers_app.models import DataBaseUser, Posts, Counteragent, Division, Job, AccessLevel, \
    DataBaseUserWorkProfile, Citizenships, IdentityDocuments, HarmfulWorkingConditions, Groups, CounteragentDocuments, \
    UserStats, Apartments, ApartmentBooking, BiometricConsent, sync_missing_groups
from customers_app.services.report_access import ReportAccessMixin, ReportAccessService, report_access_required
from customers_app.models import DataBaseUserProfile as UserProfile
from customers_app.forms import DataBaseUserLoginForm, DataBaseUserRegisterForm, PostsAddForm, \
    CounteragentUpdateForm, StaffUpdateForm, DivisionsAddForm, DivisionsUpdateForm, JobsAddForm, JobsUpdateForm, \
    CounteragentAddForm, PostsUpdateForm, GroupAddForm, GroupUpdateForm, ChangePassPraseUpdateForm, \
    ChangeAvatarUpdateForm, CounteragentDocumentsAddForm, CounteragentDocumentsUpdateForm, BiometricConsentFilterForm, \
    BiometricConsentForm
from django.contrib import auth, messages
from django.urls import reverse, reverse_lazy
from django.contrib.auth.decorators import login_required

from customers_app.serializers import DataBaseUserSerializer
from customers_app.services.pdf_service import generate_employee_credentials_pdf
from hrdepartment_app.models import OfficialMemo, ApprovalOficialMemoProcess, ReportCard, ProductionCalendar, \
    get_norm_time_at_custom_day, PlaceProductionActivity
from hrdepartment_app.tasks import send_email_single_notification
from tasks_app.models import Task

from core import logger

from django.http import HttpResponse


def check_access(user, path):
    """
    Проверяет доступ пользователя к указанному пути.

    Если путь содержит '/private/', доступ разрешается только для персонала (staff).
    В остальных случаях доступ разрешается всем пользователям.

    Параметры:
        user (User): Объект пользователя, для которого проверяется доступ.
        path (str): Путь, к которому запрашивается доступ.

    Возвращает:
        bool: True, если доступ разрешён, иначе False.
    """
    if "/private/" in path:
        return user.is_staff
    return True


def auth_check(request):
    """
    Проверяет аутентификацию и доступ пользователя к запрошенному ресурсу.

    Функция проверяет, авторизован ли пользователь. Если нет — возвращается статус 401.
    Затем из заголовка 'X-Original-URI' извлекается путь и с помощью функции `check_access`
    проверяется доступ к нему. При отсутствии доступа возвращается статус 403.
    В случае успешной аутентификации и наличии прав — возвращается статус 200.

    Параметры:
        request (HttpRequest): Объект HTTP-запроса, содержащий информацию о пользователе и заголовки.

    Возвращает:
        HttpResponse: Ответ с кодом состояния:
            - 200 OK — пользователь авторизован и имеет доступ;
            - 401 Unauthorized — пользователь не авторизован;
            - 403 Forbidden — доступ запрещён.
    """
    if not request.user.is_authenticated:
        return HttpResponse(status=401)

    path = request.headers.get("X-Original-URI")

    # TODO: Дописать логику проверки
    # if not check_access(request.user, path):
    #     return HttpResponse(status=403)

    return HttpResponse(status=200)


@login_required
def lock_screen(request):
    if request.method == 'POST':
        password = request.POST.get('pwd')
        user = auth.authenticate(username=request.user.username, password=password)
        # user = authenticate(request, username=request.user.username, password=password)
        if user is not None:
            auth.login(request, user)
            request.session['locked'] = False  # Снимаем блокировку
            return redirect('customers_app:profile', pk=request.user.pk)  # Перенаправляем на страницу профиля
        else:
            return render(request, 'customers_app/lock_screen.html', {'error': 'Неверный пароль'})
    request.session['locked'] = True  # Устанавливаем блокировку
    return render(request, 'customers_app/lock_screen.html')


@login_required
def generate_qr_code(request, current_url):
    # Генерируем уникальный токен для авторизации
    token = get_random_string(length=32)

    # Сохраняем токен в кеше с изолированным префиксом и привязкой к пользователю
    cache.set(f"qr_auth_token:{token}", request.user.id, timeout=30)

    # Создаем параметры для URL
    params = {
        'token': token,
        'next': current_url,
    }

    # Получаем полный URL для авторизации с токеном и текущим URL
    auth_url_string = reverse('customers_app:auth_with_token')
    auth_url = request.build_absolute_uri(auth_url_string) + '?' + urlencode(params)

    # Создаем QR-код
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        # box_size=10,
        border=4,
    )
    qr.add_data(auth_url)
    qr.make(fit=True)

    # Создаем изображение QR-кода
    img = qr.make_image(
        image_factory=StyledPilImage,
        module_drawer=CircleModuleDrawer(radius_factor=0.5),
        fill_color=(0, 0, 0),
        back_color=(255, 255, 255),
    )

    # Сохраняем изображение в буфер
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)

    # Возвращаем изображение в ответе
    return HttpResponse(buffer.getvalue(), content_type="image/png")


def auth_with_token(request):
    """Авторизует пользователя по одноразовому QR-токену с защитой от Open Redirect.

    Проверяет префикс ключа кэша ``qr_auth_token:<token>``, активность учётной
    записи (``is_active=True``) и безопасность целевого URL перенаправления
    через ``url_has_allowed_host_and_scheme``.

    Args:
        request (HttpRequest): Входящий HTTP GET-запрос с параметрами ``token`` и ``next``.

    Returns:
        HttpResponseRedirect: Перенаправление на безопасный внутренний URL или страницу входа.
    """
    from django.utils.http import url_has_allowed_host_and_scheme

    token = request.GET.get('token')
    next_url = request.GET.get('next') or '/'
    if token:
        cache_key = f"qr_auth_token:{token}"
        user_id = cache.get(cache_key)
        if user_id:
            cache.delete(cache_key)  # Удаляем одноразовый токен сразу после чтения
            try:
                user = DataBaseUser.objects.get(id=user_id, is_active=True)
                user.backend = 'django.contrib.auth.backends.ModelBackend'
                auth.login(request, user)
                if not url_has_allowed_host_and_scheme(
                    url=next_url,
                    allowed_hosts={request.get_host()},
                    require_https=request.is_secure(),
                ):
                    next_url = '/'
                return redirect(next_url)
            except DataBaseUser.DoesNotExist:
                pass
    return redirect('customers_app:login')


class GroupListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    model = Groups
    template_name = 'customers_app/group_list.html'
    success_url = reverse_lazy('customers_app:group_list')
    permission_required = 'customers_app.view_groups'

    def get(self, request, *args, **kwargs):
        """Обрабатывает GET-запрос страницы реестра групп или AJAX-запрос DataTables.

        Перед отдачей данных автоматически выполняет синхронизацию групп из auth_group
        в таблицу customers_app_groups, гарантируя отображение всех групп, созданных
        через стандартную панель Django Admin (/admin/auth/group/).

        Args:
            request (HttpRequest): Объект HTTP-запроса.
            *args: Позиционные аргументы маршрута.
            **kwargs: Именованные аргументы маршрута.

        Returns:
            HttpResponse | JsonResponse: HTML-страница реестра либо JSON-пакет данных для DataTables.
        """
        # Гарантируем актуальность всех групп auth_group в customers_app_groups
        sync_missing_groups()
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            group_list = Groups.objects.all()
            data = [group_item.get_data() for group_item in group_list]
            response = {'data': data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context['title'] = f'Группы'
        return context


class GroupCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Groups
    form_class = GroupAddForm
    template_name = 'customers_app/group_form.html'
    success_url = reverse_lazy('customers_app:group_list')
    permission_required = 'customers_app.add_groups'


class GroupUpdateView(LoginRequiredMixin, UpdateView):
    model = Groups
    form_class = GroupUpdateForm
    template_name = 'customers_app/group_form.html'
    success_url = reverse_lazy('customers_app:group_list')


def get_model_fields(model_object):
    return model_object._meta.fields


@logger.catch
def get_profile_fill(self, context, object):
    profile_info = 0
    user_object = object
    user_private = user_object.user_profile
    user_work = user_object.user_work_profile
    user_object_list = ['first_name', 'last_name', 'email', 'surname', 'avatar', 'birthday', 'address',
                        'personal_phone', 'gender']
    user_private_list = ['citizenship', 'passport', 'snils', 'oms', 'inn']
    user_work_list = ['date_of_employment', 'internal_phone', 'job', 'divisions']
    for item in get_model_fields(user_object):
        if str(item).split('.')[2] in user_object_list:
            if getattr(user_object, str(item).split('.')[2]):
                profile_info += 5.555555556
    try:
        for item in get_model_fields(user_private):
            if str(item).split('.')[2] in user_private_list:
                if getattr(user_private, str(item).split('.')[2]):
                    profile_info += 5.555555556
                    context['user_private'] = True
    except Exception as _ex:
        logger.info(f'{_ex}: Отсутствует блок личной информации')
    try:
        for item in get_model_fields(user_work):
            if str(item).split('.')[2] in user_work_list:
                if getattr(user_work, str(item).split('.')[2]):
                    profile_info += 5.555555556
                    context['user_work'] = True
    except Exception as _ex:
        logger.info(f'{_ex}: Отсутствует блок рабочей информации')
    context['profile_info'] = f"{profile_info:.0f}"


@login_required
def index(request):
    document_types = TypeDocuments.objects.all()
    category = list()
    for item in document_types:
        category.append(item.type_document)
    values = list()
    for item in document_types:
        values.append(Contract.objects.filter(type_of_document=item).count())
    types_count = dict(zip(category, values))
    return render(request, 'customers_app/customers.html', context={'types_count': types_count})


class DataBaseUserProfileDetail(LoginRequiredMixin, DetailView):
    """Детальное представление личного профиля сотрудника и интерактивного календаря.

    Отображает персональные данные, рабочую информацию, служебные записки,
    договоры, а также единый агрегированный календарь FullCalendar (посты,
    задачи с поддержкой повторений rrule и назначенные мероприятия тестирования).
    """

    context = {}
    model = DataBaseUser
    template_name = 'customers_app/user_profile.html'

    def get_queryset(self, *args, **kwargs):
        """Ограничивает доступ к профилям для обычных пользователей (только свой профиль)."""
        qs = super().get_queryset(*args, **kwargs)
        if not self.request.user.is_superuser:
            qs = qs.filter(pk=self.request.user.pk)
        return qs

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует расширенный контекст страницы профиля и календарных событий.

        Агрегирует статистику документов, личные и трудовые показатели,
        а также формирует единый список `calendar_events` для FullCalendar
        (мероприятия портала, задачи, посты подразделения и назначенные тестирования/обучение).

        Args:
            **kwargs: Дополнительные именованные аргументы контекста.

        Returns:
            Dict[str, Any]: Словарь контекста для шаблона user_profile.html.
        """
        context = super(DataBaseUserProfileDetail, self).get_context_data(**kwargs)
        user_obj = self.object
        today = datetime.datetime.today()

        try:
            division_pk = user_obj.user_work_profile.divisions.pk
            posts = Posts.objects.filter(
                post_date_end__gte=today,
                post_divisions__pk=division_pk
            ).order_by('-post_date_start')

            context['post_high'] = posts.filter(post_date_start__gt=today)
            context['post_low'] = posts.filter(post_date_start__lte=today)

        except Exception as ex:
            logger.debug(f'{user_obj}, нет подразделения: {ex}')

        portal = PortalProperty.objects.only("portal_name").last()
        month_dict, year_dict = get_year_interval(2020)

        # ===== counts =====
        context.update({
            'title': f'{portal.portal_name} // Профиль {format_name_initials(user_obj)}',
            'sp': OfficialMemo.objects.filter(cancellation=False).count(),
            'spf': OfficialMemo.objects.filter(cancellation=True).count(),
            'bp': ApprovalOficialMemoProcess.objects.filter(cancellation=False).count(),
            'bpf': ApprovalOficialMemoProcess.objects.filter(cancellation=True).count(),
            'current_year': today.year,
            'current_month': str(today.month),
            'year_dict': year_dict,
            'month_dict': month_dict,
            'contract': Contract.objects.filter(
                parent_category=None,
                allowed_placed=True,
                type_of_document__type_document='Договор'
            ).count(),
        })

        if user_obj.birthday:
            context['birthday_difference'] = get_today_data_delta(user_obj.birthday, 1)
        else:
            context['birthday_difference'] = None

        if hasattr(user_obj,
                   'user_work_profile') and user_obj.user_work_profile and user_obj.user_work_profile.date_of_employment:
            context['employment_difference'] = get_today_data_delta(user_obj.user_work_profile.date_of_employment, 0)
        else:
            context['employment_difference'] = None

        get_profile_fill(self, context, user_obj)

        # ----- 3. ГРАФИК ПЛАНИРОВАНИЯ (для пилотов) -----
        from flight_planning.selectors import get_pilot_assignments_for_month
        from flight_planning.services import (
            get_grouped_pilot_schedule,
            get_latest_approved_document,
            get_pilot_schedule_from_snapshot
        )
        from flight_planning.permissions import is_flight_planner
        try:
            is_planner = is_flight_planner(user_obj)
            latest_approved_doc = get_latest_approved_document(today.year, today.month)
            if not is_planner and latest_approved_doc:
                grouped_schedule = get_pilot_schedule_from_snapshot(
                    latest_approved_doc.snapshot_data,
                    user_obj.id,
                    today.year,
                    today.month
                )
            else:
                assignments = get_pilot_assignments_for_month(
                    pilot_id=user_obj.id,
                    year=today.year,
                    month=today.month
                )
                grouped_schedule = get_grouped_pilot_schedule(list(assignments), today.year, today.month)
            if grouped_schedule and len(grouped_schedule) > 1:
                context['grouped_schedule'] = grouped_schedule
            elif grouped_schedule and len(grouped_schedule) == 1 and grouped_schedule[0].get('mpd_name') != 'Пропуск':
                context['grouped_schedule'] = grouped_schedule
            else:
                context['grouped_schedule'] = None
        except Exception as e:
            logger.debug(f"Error getting pilot schedule for {user_obj}: {e}")
        # ============================================
        # КАЛЕНДАРНЫЕ СОБЫТИЯ: ЗАДАЧИ + ПОСТЫ
        # Унифицированный формат для FullCalendar
        # ============================================
        calendar_events = []
        current_user = self.request.user

        # ----- 1. ПОСТЫ (мероприятия) -----
        posts_qs = Posts.objects.only(
            "id", "post_title", "post_date_start", "post_date_end"
        )

        for item in posts_qs:
            # Преобразуем date в datetime с UTC
            start = datetime.datetime.combine(
                item.post_date_start,
                datetime.datetime.min.time(),
                tzinfo=datetime.timezone.utc
            )
            end = datetime.datetime.combine(
                item.post_date_end,
                datetime.datetime.min.time(),
                tzinfo=datetime.timezone.utc
            )

            event_data = {
                'id': f'post_{item.id}',  # Уникальный ID с префиксом
                'title': item.post_title,
                'url': reverse('customers_app:post', args=[item.pk]),
                'color': 'info',  # Посты - синим цветом
                'className': 'fc-event-info',
                'rrule': {
                    'freq': 'daily',
                    'dtstart': start.isoformat(),
                    'until': end.isoformat(),
                }
            }

            calendar_events.append(event_data)

        # ----- 2. ЗАДАЧИ (с полной поддержкой повторений) -----
        # Оптимизированный запрос задач
        tasks_qs = Task.objects.select_related('user', 'category').prefetch_related(
            'shared_with', 'files'
        ).filter(
            Q(user=current_user) | Q(shared_with=current_user)
        ).distinct()

        for task in tasks_qs:
            if not task.start_date:
                continue

            # Базовые поля для всех событий
            event_data = {
                'id': f'task_{task.id}',  # Уникальный ID с префиксом
                'title': get_task_title_with_icon(self, task),
                'url': reverse('tasks_app:task-detail', args=[task.pk]),
                'color': task.priority,
                'className': f'fc-event-{task.priority}',
            }

            # Добавляем дату окончания если есть
            if task.end_date:
                event_data['end'] = task.end_date.isoformat()

            # Для повторяющихся задач используем rrule
            if task.repeat != 'none':
                freq_map = {
                    'daily': 'daily',
                    'weekly': 'weekly',
                    'monthly': 'monthly',
                    'yearly': 'yearly',
                }
                freq = freq_map.get(task.repeat, 'daily')

                rrule_obj = {
                    'freq': freq,
                    'dtstart': task.start_date.isoformat(),
                    'interval': task.repeat_interval or 1,
                }

                # Добавляем дни недели для еженедельных задач
                if task.repeat == 'weekly' and task.repeat_days and task.repeat_days not in ('', '[]', 'null', 'None'):
                    try:
                        days_map = ['mo', 'tu', 'we', 'th', 'fr', 'sa', 'su']
                        if task.repeat_days.startswith('['):
                            import json
                            days_list = json.loads(task.repeat_days)
                            byweekday = [days_map[int(d)] for d in days_list if d is not None]
                        else:
                            byweekday = [days_map[int(day.strip())] for day in task.repeat_days.split(',') if
                                         day.strip()]
                        if byweekday:
                            rrule_obj['byweekday'] = byweekday
                    except (ValueError, json.JSONDecodeError, IndexError, TypeError):
                        pass

                # Добавляем дату окончания повторений
                if task.repeat_end_date:
                    rrule_obj['until'] = task.repeat_end_date.isoformat()

                event_data['rrule'] = rrule_obj
            else:
                # Для обычных задач используем start/end
                event_data['start'] = task.start_date.isoformat()
                if task.end_date:
                    event_data['end'] = task.end_date.isoformat()

            calendar_events.append(event_data)

        # ----- 3. ПОСТЫ ПОДРАЗДЕЛЕНИЯ (если нужно) -----
        # Здесь можно добавить посты текущего подразделения пользователя
        if division_pk:
            division_posts = Posts.objects.filter(
                post_divisions__pk=division_pk,
                post_date_end__gte=today
            ).only("id", "post_title", "post_date_start", "post_date_end")

            for item in division_posts:
                # Проверяем, не добавлен ли уже этот пост
                if f'post_{item.id}' not in [e['id'] for e in calendar_events]:
                    start = datetime.datetime.combine(
                        item.post_date_start,
                        datetime.datetime.min.time(),
                        tzinfo=datetime.timezone.utc
                    )
                    end = datetime.datetime.combine(
                        item.post_date_end,
                        datetime.datetime.min.time(),
                        tzinfo=datetime.timezone.utc
                    ) + datetime.timedelta(days=1)

                    calendar_events.append({
                        'id': f'post_{item.id}',
                        'title': item.post_title,
                        'url': reverse('customers_app:post', args=[item.pk]),
                        'color': 'secondary',
                        'className': 'fc-event-secondary',
                        'rrule': {
                            'freq': 'daily',
                            'dtstart': start.isoformat(),
                            'until': end.isoformat(),
                        }
                    })

        # ----- 4. МЕРОПРИЯТИЯ ТЕСТИРОВАНИЯ И ОБУЧЕНИЯ СОТРУДНИКА -----
        try:
            from testing_app.models import Testing, TestingAssignment
            user_testings_qs = TestingAssignment.objects.select_related('testing', 'group').filter(
                employee=current_user,
                testing__status__in=[
                    Testing.Status.SCHEDULED,
                    Testing.Status.ACTIVE,
                    Testing.Status.COMPLETED,
                ]
            )

            for assignment in user_testings_qs:
                testing_obj = assignment.testing

                # Цветовая индикация и текст бейджа в календаре
                if assignment.status == TestingAssignment.Status.PASSED:
                    color = 'success'
                    badge_title = f"✓ Аттестация: {testing_obj.title} ({assignment.best_score:.0f}%)"
                elif assignment.status in [
                    TestingAssignment.Status.FAILED,
                    TestingAssignment.Status.ATTEMPTS_EXHAUSTED,
                    TestingAssignment.Status.OVERDUE,
                ]:
                    color = 'danger'
                    badge_title = f"⚠ Пересдача: {testing_obj.title}"
                elif testing_obj.is_training_active_now:
                    color = 'warning'
                    badge_title = f"📖 Обучение: {testing_obj.title}"
                elif testing_obj.status == Testing.Status.SCHEDULED:
                    color = 'info'
                    badge_title = f"📅 Запланировано: {testing_obj.title}"
                else:
                    color = 'primary'
                    badge_title = f"📝 Тестирование: {testing_obj.title}"

                start_dt = testing_obj.actual_event_start_datetime
                end_dt = testing_obj.end_datetime

                event_data = {
                    'id': f'testing_{assignment.id}',
                    'title': badge_title,
                    'url': reverse('testing_app:my_tests'),
                    'color': color,
                    'className': f'fc-event-{color}',
                    'start': start_dt.isoformat() if start_dt else None,
                    'end': end_dt.isoformat() if end_dt else None,
                }
                calendar_events.append(event_data)
        except Exception as exc:
            logger.warning(
                "Ошибка загрузки мероприятий тестирования для календаря пользователя %s: %s",
                current_user,
                exc,
            )

        context['repeat_tasks'] = calendar_events
        context['users'] = DataBaseUser.objects.filter(is_active=True).order_by('last_name').exclude(is_superuser=True)

        # Отладка (можно убрать в production)
        logger.debug(f"Calendar events count: {len(calendar_events)}")

        return context

    def get(self, request, *args, **kwargs):

        if self.request.GET:
            current_year = self.request.GET.get('CY')
            current_month = self.request.GET.get('CM')
            report_year = self.request.GET.get('RY')
            report_month = self.request.GET.get('RM')
            current_passphrase = self.request.GET.get('PX')
            get_date = self.request.GET.get('GD')
            if current_month and current_year:
                try:
                    if len(current_month) == 1:
                        current_month = '0' + current_month
                    get_user_obj = self.get_object()
                except TypeError:
                    logger.error(f'Ошибка передачи запроса, curent_month не содержит значение!')
                    # ToDo: Пришел запрос с поисковой строки
                    # print(self.request.GET.get('q'))
                    return super().get(request, *args, **kwargs)
                hash_pass = hashlib.sha256(current_passphrase.encode()).hexdigest()
                hash_null = hashlib.sha256(''.encode()).hexdigest()
                if hash_pass == request.user.passphrase and hash_pass != hash_null:
                    from customers_app.services_payslip import render_payslip_html
                    request.session["payslip_unlocked_user"] = request.user.pk
                    payslip_html = render_payslip_html(current_month, current_year, get_user_obj)
                    return JsonResponse({"ok": True, "html": payslip_html})
                return JsonResponse({"ok": False, "error": "Неверная кодовая фраза."})
            if report_year and report_month:
                """
                # Получение отработанных дней
                # data_dict, total_score, first_day, last_day, user_start_time, user_end_time = get_report_card(self.request.user.pk, RY=report_year, RM=report_month)
                data_dict, total_score, first_day, last_day, user_start, user_end = get_working_hours(
                    self.request.user.pk, datetime.datetime(year=int(report_year), month=int(report_month), day=1))

                # print(data_dict, total_score, first_day, last_day, user_start_time, user_end_time)
                return JsonResponse(
                    get_report_card_table(data_dict, total_score, first_day, last_day, user_start, user_end),
                    safe=False)
                """
                try:
                    # Валидация входных параметров
                    year = int(report_year)
                    month = int(report_month)

                    if not (1 <= month <= 12):
                        raise ValueError("Месяц должен быть от 1 до 12")
                    if not (2020 <= year <= 2100):  # Реалистичный диапазон
                        raise ValueError("Некорректный год")

                    # Определяем текущую дату
                    current_date = datetime.datetime.today()  # - datetime.timedelta(days=1)

                    # Определяем начальную дату как первый день текущего месяца
                    start_date = current_date.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

                    # Создание даты для запроса
                    target_month = datetime.date(year, month, 1)

                    # Получение данных календаря
                    norm_time_date = ProductionCalendar.objects.get(calendar_month=target_month)
                except ValueError as e:
                    logger.error(f"Некорректные параметры даты: {e}")
                    html = """
                        <div class="alert alert-danger alert-dismissible fade show" role="alert">
                            <i class="bi bi-exclamation-triangle-fill me-2"></i>
                            <strong>Ошибка валидации!</strong> Некорректные параметры даты: {error}
                            <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
                        </div>
                        """.format(error=str(e))
                    return JsonResponse(html, safe=False)

                except ProductionCalendar.DoesNotExist:
                    logger.warning(f"Данные календаря не найдены для {year}-{month}")
                    html = """
                        <div class="alert alert-warning alert-dismissible fade show" role="alert">
                            <i class="bi bi-calendar-x me-2"></i>
                            <strong>Данные не найдены!</strong> Производственный календарь для {year}-{month} не найден.
                            <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
                        </div>
                        """.format(year=year, month=month)
                    return JsonResponse(html, safe=False)

                except Exception as e:
                    logger.error(f"Ошибка при обработке дат: {e}")
                    html = """
                        <div class="alert alert-danger alert-dismissible fade show" role="alert">
                            <i class="bi bi-bug-fill me-2"></i>
                            <strong>Внутренняя ошибка!</strong> Произошла непредвиденная ошибка при обработке дат.
                            <div class="mt-2 small">Детали: {error}</div>
                            <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
                        </div>
                        """.format(error=str(e))
                    return JsonResponse(html, safe=False)

                if int(report_month) == current_date.month and int(report_year) == current_date.year:
                    # Если текущий месяц и текущая дата совпадают, то диапазон дат с начала месяца до текущего дня.
                    dates = list(rrule(DAILY, dtstart=start_date, until=current_date))
                    norm_time = norm_time_date.get_norm_time_on_day()
                else:
                    # Создаем конечную дату (последний день месяца)
                    # Мы вычисляем его, переходя на следующий месяц и вычитая один день.
                    norm_time = norm_time_date.get_norm_time()
                    # print(report_month)
                    if int(report_month) == 12:
                        end_date = datetime.datetime(int(report_year), 12, 31)
                    else:
                        end_date = datetime.datetime(int(report_year), int(report_month) + 1, 1) - datetime.timedelta(
                            days=1)
                    dates = list(rrule(DAILY,
                                       dtstart=datetime.datetime(year=int(report_year), month=int(report_month), day=1,
                                                                 hour=0, minute=0, second=0), until=end_date))
                report_card_list = []

                # for report_record in ReportCard.objects.filter(
                #         Q(employee=self.request.user) & Q(report_card_day__in=dates)):
                #     report_card_list.append(
                #         [report_record.report_card_day, report_record.start_time,
                #          report_record.end_time, report_record.record_type])
                report_card_list = list(
                    ReportCard.objects.filter(Q(employee=self.request.user) & Q(report_card_day__in=dates)).values_list(
                        'report_card_day', 'start_time', 'end_time', 'record_type'
                    ).exclude(record_type=18))
                # field names
                fields = ["Дата", "Start", "End", "Type"]

                # Создание DataFrame
                df = pd.DataFrame(report_card_list, columns=fields)
                # Преобразование столбцов в нужные типы данных
                df["Дата"] = pd.to_datetime(df["Дата"], format="%d.%m.%Y")
                df["Start"] = pd.to_datetime(df["Start"], format="%H:%M:%S")
                df["End"] = pd.to_datetime(df["End"], format="%H:%M:%S")
                df["Type"] = df["Type"].astype(int)

                # Группируем по FIO и Date и применяем функцию
                df = df.groupby(["Дата"]).apply(adjust_time).reset_index(drop=True)

                # Вычисление разности между End и Start и сохранение в новом столбце Time

                df["Time"] = (df["End"] - df["Start"]).apply(
                    lambda x: x.total_seconds() if x.total_seconds() > 0 else 0)  # В часах
                # Группируем по дате и применяем функцию

                df = df.groupby('Дата').apply(process_group_interval).reset_index(drop=True)
                # Группируем по FIO и Date и применяем функцию

                # df = df.groupby(["Дата", "Интервал"]).apply(process_group).reset_index(name="Time")
                df = df.groupby(["Дата", "Интервал"]).apply(process_group).reset_index(drop=True)

                # Вычисление разности между End и Start и сохранение в новом столбце Time
                type_of_report = {
                    1: "Явка",
                    2: "Отпуск",
                    3: "Дополнительный ежегодный отпуск",
                    4: "Отпуск за свой счет",
                    5: "Дополнительный учебный отпуск",
                    6: "Отпуск по уходу за ребенком",
                    7: "Дополнительный неоплачиваемый отпуск",
                    8: "Отпуск по беременности и родам",
                    9: "Отпуск без оплаты согласно ТК РФ",
                    10: "Дополнительный отпуск",
                    11: "Дополнительный оплачиваемый отпуск",
                    12: "Основной",
                    13: "Ручной ввод",
                    14: "Служебная поездка",
                    15: "Командировка",
                    16: "Больничный",
                    17: "Мед осмотр",
                    # 18: "График отпусков",
                    19: "Отпуск на санаторно курортное лечение",
                    20: "Отгул",
                }
                df['Тип'] = df['Type'].map(type_of_report)

                # Генерация полного диапазона дат за месяц
                full_date_range = pd.date_range(start=dates[0], end=dates[-1], freq='D')

                # Создание DataFrame с полным диапазоном дат
                full_df = pd.DataFrame({'Дата': full_date_range})

                # Объединение существующих данных с полным диапазоном дат
                df = pd.merge(full_df, df, on='Дата', how='outer')
                # Заполнение недостающих данных

                df['Интервал'] = df['Интервал'].fillna('0:00-0:00')
                df['Time'] = df['Time'].fillna(0)
                df['Type'] = df['Type'].fillna(100).astype(int)

                # Фильтрация DataFrame по условию Тип = NaN
                filtered_df = df[df['Тип'].isna()]

                # Применение функции get_norm_time_at_custom_day к каждой строке
                filtered_df['Тип'] = filtered_df['Дата'].apply(
                    lambda day: get_norm_time_at_custom_day(day, True))

                # Обновление поля Тип в исходном DataFrame
                df.update(filtered_df)

                # Проверяем корректность заполнения столбца 'Time', если 14, 15, 16, 17, 20, то устанавливаем время согласно производственному календарю.
                df['Time'] = df.apply(
                    lambda row: row['Time'] if row['Type'] not in [14, 15, 16, 17, 20] else get_norm_time_at_custom_day(
                        row['Дата'], type_of_day=row['Type']), axis=1)
                # Вычисление разности между временем введенным и временем по производственному календарю
                df['+/-'] = df.apply(lambda row: row['Time'] - get_norm_time_at_custom_day(row['Дата']), axis=1)
                # Получение общей суммы времени за все дни
                total_time = df['Time'].sum()
                # Применяем функцию seconds_to_hhmm к колонке '+/-' для приведения к нужному формату: hh:mm
                df['+/-'] = df['+/-'].apply(seconds_to_hhmm)
                delta = (total_time - norm_time * 3600)
                total_time_hhmm = seconds_to_hhmm(delta)

                # Блок для ввода в таблицу строки за текущий день. Если дата равна текущей, то добавляем в dataframe строку с текущей датой
                if int(report_month) == current_date.month and int(report_year) == current_date.year:
                    report_card_day = ReportCard.objects.filter(
                        Q(employee=self.request.user) & Q(report_card_day=datetime.datetime.today())).values_list(
                        'report_card_day', 'start_time',
                        'end_time', 'record_type')
                    if len(report_card_day) > 0:
                        end_time = 'по н.в.'
                        current_df = pd.DataFrame(report_card_day, columns=fields)
                        current_df["Дата"] = pd.to_datetime(current_df["Дата"], format="%d.%m.%Y")
                        current_df["Start"] = pd.to_datetime(current_df["Start"], format="%H:%M:%S")
                        current_df["End"] = pd.to_datetime(current_df["End"], format="%H:%M:%S")
                        current_df["Type"] = current_df["Type"].astype(int)
                        current_df["Time"] = (current_df["End"] - current_df["Start"]).dt.total_seconds()
                        # Группируем по дате и применяем функцию
                        current_df = current_df.groupby('Дата').apply(process_group_interval).reset_index(drop=True)
                        current_df = current_df.groupby(["Дата", "Интервал"]).apply(process_group).reset_index(
                            drop=True)
                        start_interval = (current_df["Интервал"][0].split('-'))[0]
                        total_row = pd.DataFrame({
                            'Дата': [current_df["Дата"][0].strftime('%d.%m.%Y')],
                            'Интервал': [f"{start_interval} - {end_time}"],
                            '+/-': ['--//--']
                        })
                        total_row["Дата"] = pd.to_datetime(total_row["Дата"], format="%d.%m.%Y")
                        # df = pd.concat([df, total_row], ignore_index=True)
                    else:
                        total_row = pd.DataFrame({
                            'Дата': [datetime.datetime.today()],
                            'Интервал': ["Нет отметки"],
                            '+/-': ['--//--']
                        })
                        total_row["Дата"] = pd.to_datetime(total_row["Дата"], format="%d.%m.%Y")
                        # df = pd.concat([df, total_row], ignore_index=True)

                # Добавляем новую строку с суммой в конец DataFrame
                total_row = pd.DataFrame({
                    'Дата': ['Итого'],
                    'Интервал': [''],
                    '+/-': [total_time_hhmm]
                })
                df["Дата"] = df["Дата"].dt.strftime("%d")
                df = pd.concat([df, total_row], ignore_index=True)
                df['Тип'] = df['Тип'].fillna(' ')
                # Выводим строковое представление интервала
                # df = df.sort_values(by=['Дата'])
                # print(df.head(31), '\n')
                df.style.background_gradient(cmap='viridis')
                html = df[["Дата", "Интервал", "+/-", "Тип"]].to_html(
                    classes='table table-light table-striped-columns table-hover table-bordered mb-0',
                    table_id='my_table_id',
                    index=False,
                    header=True,
                    formatters={'Time': '{:.2f}'.format, },
                    border=1,
                    # attrs={'style': 'border-collapse: collapse;'},
                    # caption='Моя таблица',
                    justify='right',
                )
                return JsonResponse(html, safe=False)

            if get_date:
                # Получение остатка отпусков
                html = f"<label class='form-control form-control-modern'>Остаток отпуска: {get_vacation_days(self, get_date)} дн.</label>"

                return JsonResponse(html, safe=False)
        return super().get(request, *args, **kwargs)


class ChangePassPraseUpdate(LoginRequiredMixin, UpdateView):
    model = DataBaseUser
    form_class = ChangePassPraseUpdateForm
    template_name = 'customers_app/change_passphrase.html'


class ChangeAvatarUpdate(LoginRequiredMixin, UpdateView):
    model = DataBaseUser
    form_class = ChangeAvatarUpdateForm
    template_name = 'customers_app/change_avatar.html'


# def change_password(request):
#
#     if request.method == 'POST':
#         form = ChangePasswordForm(request.POST)
#         if form.is_valid():
#             user = request.user
#             user.set_password(form.cleaned_data['new_password'])
#             user.save()
#             update_session_auth_hash(request, user)
#             return redirect('customers_app:profile')
#     else:
#         form = ChangePasswordForm()
#     return render(request, 'customers_app/change_password.html', {'form': form})

# class DataBaseUserUpdate(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
#     model = DataBaseUser
#     template_name = 'customers_app/user_profile_update.html'
#     form_class = DataBaseUserUpdateForm
#     permission_required = 'customers_app.change_databaseuser'
#
#     def get_context_data(self, **kwargs):
#         context = super(DataBaseUserUpdate, self).get_context_data(**kwargs)
#         user_obj = DataBaseUser.objects.get(pk=self.request.user.pk)
#         try:
#             post = Posts.objects.filter(post_divisions__pk=user_obj.user_work_profile.divisions.pk).order_by(
#                 'creation_date').reverse()
#             context['posts'] = post
#         except Exception as _ex:
#             message = f'{user_obj}, Ошибка получения записей. У пользователя |{user_obj.username}| отсутствует подразделение!!!: {_ex}'
#             logger.error(message)
#
#         context['title'] = f'Профиль пользователя'
#
#         context['sp'] = OfficialMemo.objects.all().count()
#         context['bp'] = ApprovalOficialMemoProcess.objects.all().count()
#         context['contract'] = Contract.objects.all().count()
#         get_profile_fill(self, context)
#         return context
#
#     def get_success_url(self):
#         pk = self.request.user.pk
#         return reverse("customers_app:profile", kwargs={"pk": pk})
#
#     def get(self, request, *args, **kwargs):
#         """
#         Проверка пользователя, при попытке отредактировать профиль другого пользователя путем подстановки в адресной
#         строке чужого ID, будет произведено перенаправление пользователя на свою страницу с профилем.
#         :param request: Передаваемый запрос
#         :param kwargs: Получаем передаваемый ID пользователя из строки в браузере
#         :return: В случае подмены ID выполняет редирект 302
#         """
#         if self.request.user.pk != self.kwargs['pk']:
#             url_match = reverse('customers_app:profile', kwargs={"pk": self.request.user.pk})
#             return redirect(url_match)
#         return super(DataBaseUserUpdate, self).get(request, *args, **kwargs)


# def login(request):
#     content = {'title': 'вход'}
#     login_form = DataBaseUserLoginForm(data=request.POST)
#     content['login_form'] = login_form
#     logger.info(get_client_ip(request))
#     if request.method == 'POST' and login_form.is_valid():
#         username = request.POST['username']
#         password = request.POST['password']
#         user = auth.authenticate(username=username, password=password)
#         portal = PortalProperty.objects.all()
#         if user and user.is_active:
#             auth.login(request, user)
#             logger.info(f'Успешный вход. {user}')
#             try:
#                 portal_session = portal.first().portal_session
#             except Exception as _ex:
#                 portal_session = 3600
#                 logger.info(f'{_ex}: Не заданы базовые параметры длительности сессии пользователя')
#             try:
#                 portal_paginator = portal.first().portal_paginator
#             except Exception as _ex:
#                 portal_paginator = 10
#                 logger.info(f'{_ex}: Не заданы базовые параметры пагинации страниц')
#             request.session.set_expiry(portal_session)
#             request.session['portal_paginator'] = portal_paginator
#             request.session['current_month'] = int(datetime.datetime.today().month)
#             request.session['current_year'] = int(datetime.datetime.today().year)
#             # return HttpResponseRedirect(reverse('customers_app:index'))  # , args=(user,))
#             return HttpResponseRedirect(reverse_lazy('customers_app:profile', args=(user.pk,)))  # , args=(user,))
#     else:
#         try:
#             logger.error(f'Ошибка авторизации!!! {request.POST["username"]}, IP: {get_client_ip(request)}')
#         except Exception as _ex:
#             logger.error(f'Ошибка!!! {_ex}')
#     # else:
#     #     content['errors'] = login_form.get_invalid_login_error()
#     return render(request, 'customers_app/login.html', content)


def login(request):
    """Аутентификация пользователя в корпоративном портале с защитой от брутфорса.

    Проверяет учетные данные пользователя. Ограничивает количество неудачных
    попыток входа с одного IP-адреса (максимум 5 попыток за 15 минут). При превышении
    лимита IP-адрес временно блокируется на уровне кэша на 15 минут и формируется
    структурированная запись в журнале для интеграции с fail2ban. При успешном входе
    счетчик попыток для данного IP сбрасывается.

    Args:
        request: Входящий объект HTTP-запроса (HttpRequest).

    Returns:
        HttpResponse: Перенаправление в профиль / по параметру 'next' при успехе,
        либо HTML-страница формы входа с выводом сообщений об ошибках и предупреждений.
    """
    content = {'title': 'Вход в систему'}
    next_url = request.GET.get('next', '') or request.POST.get('next', '')
    content['next'] = next_url
    client_ip = get_client_ip(request)
    lock_key = f"login_lock_{client_ip}"
    attempts_key = f"login_attempts_{client_ip}"

    if request.method == 'POST':
        login_form = DataBaseUserLoginForm(data=request.POST)
        content['login_form'] = login_form

        # Проверка временной блокировки IP-адреса
        if cache.get(lock_key):
            username_attempt = request.POST.get('username', '')
            logger.warning(
                f"SECURITY: Blocked attempt from locked IP {client_ip} for username '{username_attempt}'"
            )
            record_security_event(
                ip=client_ip,
                username=username_attempt,
                event_type="blocked",
                attempts=5,
                details="Попытка обращения с временно заблокированного IP",
            )
            content['errors'] = (
                "Слишком много неудачных попыток входа с вашего IP-адреса. "
                "Доступ временно заблокирован на 15 минут в целях безопасности."
            )
            return render(request, 'customers_app/login.html', content)

        if login_form.is_valid():
            username = login_form.cleaned_data['username']
            password = login_form.cleaned_data['password']
            user = auth.authenticate(username=username, password=password)
            portal = PortalProperty.objects.all()

            if user and user.is_active:
                auth.login(request, user)
                # Сбрасываем счетчик неудачных попыток для IP
                had_prior_failures = bool(cache.get(attempts_key))
                cache.delete(attempts_key)
                cache.delete(lock_key)
                logger.info(f"SECURITY: Successful login for user '{user.username}' from IP {client_ip}")
                if had_prior_failures:
                    record_security_event(
                        ip=client_ip,
                        username=user.username,
                        event_type="success",
                        attempts=0,
                        details="Успешный вход после предыдущих сбоев",
                    )

                try:
                    portal_session = portal.first().portal_session
                except Exception as _ex:
                    portal_session = 3600
                    logger.info(f'{_ex}: Не заданы базовые параметры длительности сессии пользователя')
                try:
                    portal_paginator = portal.first().portal_paginator
                except Exception as _ex:
                    portal_paginator = 10
                    logger.info(f'{_ex}: Не заданы базовые параметры пагинации страниц')

                remember_me = request.POST.get('remember_me')
                user_agent = request.META.get('HTTP_USER_AGENT', '').lower()
                is_mobile = any(m in user_agent for m in ['mobile', 'android', 'iphone', 'ipad'])

                if remember_me or is_mobile:
                    # Длительная сессия для мобильных устройств и доверенных сессий (30 дней)
                    session_expiry = 60 * 60 * 24 * 30
                else:
                    session_expiry = portal_session

                request.session.set_expiry(session_expiry)
                request.session['portal_paginator'] = portal_paginator
                request.session['current_month'] = int(datetime.datetime.today().month)
                request.session['current_year'] = int(datetime.datetime.today().year)

                if next_url and url_has_allowed_host_and_scheme(url=next_url, allowed_hosts={request.get_host()}):
                    return HttpResponseRedirect(next_url)

                return HttpResponseRedirect(reverse_lazy('customers_app:profile', args=(user.pk,)))
            else:
                # Фиксация неудачной попытки и расчет оставшегося лимита
                attempts = (cache.get(attempts_key) or 0) + 1
                cache.set(attempts_key, attempts, timeout=900)  # Окно 15 минут
                remaining = max(0, 5 - attempts)

                if attempts >= 5:
                    cache.set(lock_key, True, timeout=900)  # Блокировка на 15 минут
                    logger.warning(
                        f"SECURITY: Rate limit exceeded for IP {client_ip}. IP locked for 15 minutes. Failed login for username '{username}'"
                    )
                    record_security_event(
                        ip=client_ip,
                        username=username,
                        event_type="lock",
                        attempts=attempts,
                        details="Превышен лимит 5 попыток ввода пароля. IP заблокирован на 15 минут.",
                    )
                    content['errors'] = (
                        "Превышено максимальное количество попыток входа (5). "
                        "Ваш IP-адрес временно заблокирован на 15 минут."
                    )
                else:
                    logger.warning(
                        f"SECURITY: Failed login attempt {attempts}/5 from IP {client_ip} for username '{username}'"
                    )
                    record_security_event(
                        ip=client_ip,
                        username=username,
                        event_type="failed",
                        attempts=attempts,
                        details=f"Неверный логин или пароль (попытка {attempts}/5)",
                    )
                    content['errors'] = (
                        f"Неверный логин или пароль. Осталось попыток до временной блокировки: {remaining}."
                    )
        else:
            content['errors'] = login_form.errors
            username_attempt = request.POST.get('username', '')
            record_security_event(
                ip=client_ip,
                username=username_attempt,
                event_type="failed",
                attempts=1,
                details="Ошибка валидации формы при авторизации",
            )
            try:
                logger.warning(f"SECURITY: Login form validation error from IP {client_ip}. Data: {request.POST}")
            except Exception as _ex:
                logger.error(f"Ошибка при логировании ошибки валидации: {_ex}")
    else:
        content['login_form'] = DataBaseUserLoginForm()
    return render(request, 'customers_app/login.html', content)


def logout(request):
    auth.logout(request)
    return HttpResponseRedirect(reverse('customers_app:login'))


class SignUpView(CreateView):
    template_name = 'customers_app/register.html'
    form_class = DataBaseUserRegisterForm
    model = DataBaseUser
    success_url = reverse_lazy('customers_app:login')

    def form_valid(self, form):
        valid = super().form_valid(form)
        login(self.request)
        return valid


def validate_username(request):
    """Проверка доступности логина"""
    username = request.GET.get('username', None)
    response = {
        'is_taken': DataBaseUser.objects.filter(username__iexact=username).exists()
    }
    return JsonResponse(response)


class PostsAddView(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    template_name = 'customers_app/posts_add.html'
    form_class = PostsAddForm
    model = Posts
    permission_required = 'customers_app_posts.add_posts'

    def get_context_data(self, **kwargs):
        context = super(PostsAddView, self).get_context_data()
        context['users'] = DataBaseUser.objects.get(pk=self.request.user.pk)
        return context

    def get_success_url(self):
        """
        Получение URL при удачном добавлении нового сообщения. Получаем ID пользователя из request, и передача его
        в качестве параметра
        :return: Возвращает URL адрес страницы, с которой создавалось сообщение.
        """
        pk = self.request.user.pk
        return reverse("customers_app:profile", kwargs={"pk": pk})


class PostsListView(LoginRequiredMixin, ListView):
    template_name = 'customers_app/posts_list.html'
    model = Posts
    paginate_by = 6

    def get_queryset(self):
        user_obj = DataBaseUser.objects.get(pk=self.request.user.pk)
        qs = Posts.objects.filter(post_divisions__pk=user_obj.user_work_profile.divisions.pk).order_by('pk').reverse()
        return qs


class PostsDetailView(LoginRequiredMixin, DetailView):
    template_name = 'customers_app/posts_detail.html'
    model = Posts

    def get_success_url(self):
        return reverse('customers_app:profile', kwargs={'pk': self.request.user.pk})


class PostsUpdateView(LoginRequiredMixin, UpdateView):
    template_name = 'customers_app/posts_detail_update.html'
    model = Posts
    form_class = PostsUpdateForm

    def get_success_url(self):
        """
               Получение URL при удачном добавлении нового сообщения. Получаем ID пользователя из request, и передача
               его в качестве параметра
               :return: Возвращает URL адрес страницы, с которой создавалось сообщение.
               """
        # pk = self.request.user.pk
        return reverse("customers_app:post_list")


class CounteragentListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    # template_name = 'customers_app/counteragent_list.html'  # Совпадает с именем по умолчании
    model = Counteragent
    paginate_by = 6
    permission_required = 'customers_app.view_counteragent'

    def get_queryset(self):
        qs = Counteragent.objects.all().order_by('pk')
        return qs

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            counteragent_list = Counteragent.objects.all()
            data = [counteragent_item.get_data() for counteragent_item in counteragent_list]
            response = {'data': data}
            return JsonResponse(response)
        count = 0
        if self.request.GET.get('update') == '0':
            todos = get_jsons_data("Catalog", "Контрагенты", 1)
            # ToDo: Счетчик добавленных контрагентов из 1С. Подумать как передать его значение
            for item in todos['value']:
                if not item['IsFolder']:
                    divisions_kwargs = {
                        'ref_key': item['Ref_Key'],
                        'short_name': item['Description'],
                        'full_name': item['НаименованиеПолное'],
                        'inn': item['ИНН'],
                        'kpp': item['КПП'],
                        'ogrn': item['РегистрационныйНомер'],
                        'base_counteragent': False,
                    }
                    Counteragent.objects.update_or_create(ref_key=item['Ref_Key'], defaults={**divisions_kwargs})
                    # Counteragent.objects.update_or_create(
                    #     inn=item['ИНН'],  # поле ИНН
                    #     kpp=item['КПП'] or None,  # поле КПП
                    #     defaults={**divisions_kwargs}
                    # )
                    count += 1
            url_match = reverse_lazy('customers_app:counteragent_list')
            return redirect(url_match)
        # change_session_get(self.request, self)
        return super(CounteragentListView, self).get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super(CounteragentListView, self).get_context_data(**kwargs)
        context['title'] = f'Список контрагентов'
        change_session_context(context, self)
        return context


class CounteragentAdd(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Counteragent
    form_class = CounteragentAddForm
    template_name = 'customers_app/counteragent_add.html'
    permission_required = 'customers_app.add_counteragent'

    def get_context_data(self, **kwargs):
        context = super(CounteragentAdd, self).get_context_data(**kwargs)
        # context['counteragent_users'] = DataBaseUser.objects.all().exclude(username='proxmox').exclude(is_active=False)
        # context['type_counteragent'] = Counteragent.type_of
        return context

    def post(self, request, *args, **kwargs):
        content = QueryDict.copy(self.request.POST)
        # if content['director'] == 'none':
        #     content.setlist('director', '')
        # if content['accountant'] == 'none':
        #     content.setlist('accountant', '')
        # if content['contact_person'] == 'none':
        #     content.setlist('contact_person', '')
        self.request.POST = content
        return super(CounteragentAdd, self).post(request, *args, **kwargs)

    def form_valid(self, form):
        if form.is_valid():
            refreshed_form = form.save(commit=False)
            refreshed_form.ref_key = uuid.uuid4()
            refreshed_form.save()
        return HttpResponseRedirect(reverse('customers_app:counteragent_list'))

    def form_invalid(self, form):
        return self.render_to_response(self.get_context_data(form=form))


class CounteragentDetail(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    # template_name = 'customers_app/counteragent_detail.html'  # Совпадает с именем по умолчании
    model = Counteragent
    permission_required = 'customers_app.view_counteragent'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        counteragent = self.get_object()

        # Получаем все связанные документы
        related_documents = self.get_related_documents(counteragent)

        context['related_documents'] = related_documents
        context['title'] = f'Контрагент — {counteragent.short_name or counteragent.full_name or counteragent.pk}'
        return context

    def get_related_documents(self, counteragent):
        """
        Возвращает сгруппированный список связанных документов
        """
        related_docs = {}

        all_models = apps.get_models()

        for model in all_models:
            # Пропускаем саму модель Counteragent
            if model == Counteragent:
                continue

            for field in model._meta.get_fields():
                if (isinstance(field, ForeignKey) and
                        field.related_model == Counteragent):

                    try:
                        # Получаем все объекты этой модели
                        related_objects = model.objects.filter(**{field.name: counteragent})
                        if related_objects.exists():
                            model_info = {
                                'verbose_name': model._meta.verbose_name,
                                'verbose_name_plural': model._meta.verbose_name_plural,
                                'model_name': model._meta.model_name,
                                'objects': related_objects,
                                'count': related_objects.count(),
                                'field_name': field.verbose_name if field.verbose_name else field.name
                            }

                            # Группируем по модели
                            key = f"{model._meta.app_label}.{model._meta.model_name}"
                            related_docs[key] = model_info
                    except OperationalError:
                        print('Ошибка')

        return related_docs


class CounteragentUpdate(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    # template_name = 'customers_app/counteragent_form.html'  # Совпадает с именем по умолчании
    model = Counteragent
    form_class = CounteragentUpdateForm
    permission_required = 'customers_app.change_counteragent'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_anonymous:
            return redirect(reverse('customers_app:login'))
        return super(CounteragentUpdate, self).dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super(CounteragentUpdate, self).get_context_data(**kwargs)
        context['counteragent_docs'] = CounteragentDocuments.objects.filter(package=self.object)
        counteragent = self.get_object()

        # Получаем все связанные документы
        related_documents = self.get_related_documents(counteragent)

        context['related_documents'] = related_documents
        context['title'] = f'Редактирование контрагента — {counteragent.short_name or counteragent.full_name or counteragent.pk}'
        return context

    def get_related_documents(self, counteragent):
        """
        Возвращает сгруппированный список связанных документов
        """
        related_docs = {}

        all_models = apps.get_models()

        for model in all_models:
            # Пропускаем саму модель Counteragent
            if model == Counteragent:
                continue

            for field in model._meta.get_fields():
                if (isinstance(field, ForeignKey) and
                        field.related_model == Counteragent):

                    try:
                        # Получаем все объекты этой модели
                        related_objects = model.objects.filter(**{field.name: counteragent})
                        if related_objects.exists():
                            model_info = {
                                'verbose_name': model._meta.verbose_name,
                                'verbose_name_plural': model._meta.verbose_name_plural,
                                'model_name': model._meta.model_name,
                                'objects': related_objects,
                                'count': related_objects.count(),
                                'field_name': field.verbose_name if field.verbose_name else field.name
                            }

                            # Группируем по модели
                            key = f"{model._meta.app_label}.{model._meta.model_name}"
                            related_docs[key] = model_info
                    except OperationalError:
                        print('Ошибка')

        return related_docs

    def post(self, request, *args, **kwargs):
        content = QueryDict.copy(self.request.POST)
        # if content['director'] == 'none':
        #     content.setlist('director', '')
        # if content['accountant'] == 'none':
        #     content.setlist('accountant', '')
        # if content['contact_person'] == 'none':
        #     content.setlist('contact_person', '')
        self.request.POST = content
        return super(CounteragentUpdate, self).post(request, *args, **kwargs)

    def form_valid(self, form):
        if form.is_valid():
            refreshed_form = form.save(commit=False)
            if refreshed_form.ref_key == "":
                refreshed_form.ref_key = uuid.uuid4()
            refreshed_form.save()
        return HttpResponseRedirect(reverse('customers_app:counteragent', args=[self.object.pk]))

    def form_invalid(self, form):
        return self.render_to_response(self.get_context_data(form=form))


@login_required
def duplicates_report(request):
    """
    Отчет о дубликатах контрагентов
    """
    # Вариант 1: Дубликаты по ИНН и КПП
    duplicates_inn_kpp = Counteragent.objects.values('inn', 'kpp') \
        .exclude(inn='') \
        .annotate(
        total=Count('id'),
        ids=Count('id', distinct=True)
    ) \
        .filter(total__gt=1) \
        .order_by('-total')

    # Вариант 2: Дубликаты только по ИНН
    duplicates_inn = Counteragent.objects.values('inn') \
        .exclude(inn='') \
        .annotate(
        total=Count('id'),
        distinct_kpp=Count('kpp', distinct=True)
    ) \
        .filter(total__gt=1) \
        .order_by('-total')

    # Получаем детальную информацию для каждого дубликата
    detailed_duplicates = []
    for dup in duplicates_inn_kpp:
        inn = dup['inn']
        kpp = dup['kpp']
        count = dup['total']

        objects = Counteragent.objects.filter(inn=inn, kpp=kpp)

        detailed_duplicates.append({
            'inn': inn,
            'kpp': kpp,
            'count': count,
            'objects': objects,
            'object_ids': [obj.id for obj in objects]
        })

    context = {
        'duplicates_inn_kpp': detailed_duplicates,
        'duplicates_inn': duplicates_inn,
        'total_duplicates': len(detailed_duplicates),
    }

    return render(request, 'customers_app/duplicates_report.html', context)


class StaffListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    template_name = 'customers_app/staff_list.html'
    model = DataBaseUser
    sorted_list = ['pk', 'last_name', 'user_work_profile__divisions__code', 'user_work_profile__job__name']
    permission_required = 'customers_app.view_databaseuser'

    def get_context_data(self, **kwargs):
        context = super(StaffListView, self).get_context_data(**kwargs)
        context['title'] = f'Список пользователей'
        return context

    def _can_view_dismissed(self) -> bool:
        user = self.request.user
        return bool(user.is_superuser or user.has_perm('customers_app.change_databaseuser'))

    def _show_dismissed(self) -> bool:
        return self._can_view_dismissed() and self.request.GET.get('show_dismissed') == '1'

    def get_queryset(self):
        qs = DataBaseUser.objects.all().order_by('pk').exclude(username='proxmox').exclude(is_ppa=True)
        if not self._show_dismissed():
            qs = qs.exclude(is_active=False)
        return qs

    def get(self, request, *args, **kwargs):
        update_mode = self.request.GET.get('update')
        if update_mode in ('0', '1', '2', '3'):
            if update_mode == '3':
                from hrdepartment_app.services.celery_services import sync_dismissals_from_1c
                sync_dismissals_from_1c()
            elif update_mode == '2':
                get_identity_documents()
            elif update_mode == '1':
                get_database_user_work_profile()
            elif update_mode == '0':
                # Загрузка сотрудников, договоров и увольнений из базы 1С
                get_database_user()
            return redirect(reverse_lazy('customers_app:staff_list'))

        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            baseusers = (
                DataBaseUser.objects.select_related('user_work_profile', 'user_work_profile__divisions', 'user_work_profile__job')
                .order_by('last_name')
                .exclude(username='proxmox')
                .exclude(is_ppa=True)
            )
            if not self._show_dismissed():
                baseusers = baseusers.exclude(is_active=False)

            data = []
            for baseuser in baseusers:
                row = baseuser.get_data()
                wp = baseuser.user_work_profile
                row['is_active'] = baseuser.is_active
                row['date_of_dismissal'] = (
                    wp.date_of_dismissal.strftime('%d.%m.%Y')
                    if (wp and wp.date_of_dismissal)
                    else ''
                )
                data.append(row)
            return JsonResponse({'data': data})

        return super(StaffListView, self).get(request, *args, **kwargs)


class StaffSyncStaffOnlyMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Доступ к синхронизации сотрудников из 1С только для персонала (is_staff)."""

    def test_func(self):
        return bool(self.request.user.is_authenticated and self.request.user.is_staff)


class StaffSyncStartView(StaffSyncStaffOnlyMixin, View):
    """Запускает полную фоновую синхронизацию сотрудников из 1С (Celery или фоновый поток)."""

    def post(self, request, *args, **kwargs):
        import threading
        import uuid
        from django.core.cache import cache
        from hrdepartment_app.services.celery_services import run_full_staff_sync
        from hrdepartment_app.tasks import sync_all_staff_from_1c_task

        report_id = uuid.uuid4().hex
        initial_state = {
            "ok": True,
            "report_id": report_id,
            "status": "running",
            "stage": 1,
            "total_stages": 3,
            "stage_label": "Запуск синхронизации с 1С...",
        }
        cache.set(f"staff_sync_report:{report_id}", initial_state, timeout=86400)

        used_celery = False
        try:
            from djangoProject.celery import app as celery_app
            if celery_app.control.inspect(timeout=0.4).ping():
                sync_all_staff_from_1c_task.delay(report_id)
                used_celery = True
        except Exception as exc:
            logger.debug(f"Celery inspect unavailable, fallback to thread: {exc}")

        if not used_celery:
            t = threading.Thread(target=run_full_staff_sync, args=(report_id,), daemon=True)
            t.start()

        return JsonResponse({"ok": True, "report_id": report_id, "mode": "celery" if used_celery else "thread"})


class StaffSyncStatusView(StaffSyncStaffOnlyMixin, View):
    """Возвращает текущий прогресс и детальный diff-отчёт синхронизации сотрудников."""

    def get(self, request, *args, **kwargs):
        from django.core.cache import cache

        report_id = (request.GET.get("report_id") or "latest").strip() or "latest"
        state = cache.get(f"staff_sync_report:{report_id}")
        if not state:
            return JsonResponse(
                {"ok": False, "error": "Отчёт синхронизации не найден. Запустите синхронизацию."},
                status=404,
            )
        return JsonResponse(state)


class StaffSyncExportView(StaffSyncStaffOnlyMixin, View):
    """Выгружает результат синхронизации сотрудников в Excel (.xlsx)."""

    def get(self, request, *args, **kwargs):
        from django.core.cache import cache
        from hrdepartment_app.services.celery_services import build_staff_sync_excel

        report_id = (request.GET.get("report_id") or "latest").strip() or "latest"
        state = cache.get(f"staff_sync_report:{report_id}")
        if not state or state.get("status") != "finished":
            return HttpResponse("Отчёт синхронизации ещё не готов или не найден.", status=404)

        xlsx_bytes = build_staff_sync_excel(state)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M")
        response = HttpResponse(
            xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="staff_sync_report_{stamp}.xlsx"'
        return response


class StaffDetail(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    """Детальный просмотр профиля сотрудника на корпоративном портале.

    Отображает структурированные данные сотрудника: личные данные,
    контактную информацию, паспортные и учетные данные, рабочий профиль,
    а также квалификационные свидетельства и допущенные типы ВС (ФАП-145 / ФАП-147).
    """

    template_name = 'customers_app/staff_detail.html'  # Совпадает с именем по умолчанию
    model = DataBaseUser
    permission_required = 'customers_app.view_databaseuser'

    def get_queryset(self):
        """Оптимизирует выборку сотрудника с предзагрузкой связанных типов ВС.

        Returns:
            QuerySet[DataBaseUser]: Оптимизированная выборка пользователей.
        """
        return super().get_queryset().prefetch_related('allowed_aircraft_types')

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_anonymous:
            return redirect(reverse('customers_app:login'))
        user_object = self.get_object()

        # Проверяем несколько условий доступа
        has_access = (
                request.user.pk == user_object.pk or  # Пользователь смотрит свой профиль
                request.user.is_superuser or  # Суперпользователь
                request.user.is_staff  # Персонал
            # request.user.has_perm('customers_app.view_databaseuser')  # Право на просмотр
        )

        if has_access:
            return super().dispatch(request, *args, **kwargs)
        else:
            logger.warning(f'Пользователь {request.user} хотел получить доступ к пользователю {user_object.username}')
            raise PermissionDenied

    # def get(self, request, *args, **kwargs):
    #     if self.request.GET.get('update') == '0':
    #         user_object = self.get_object()
    #         if user_object.user_work_profile.work_email_password:
    #             user_object.set_password(user_object.user_work_profile.work_email_password)
    #             user_object.save()
    #             print(f'changed to <<{user_object.user_work_profile.work_email_password}>> successfully')
    #         else:
    #             context = {
    #                 'error': 'Не смог изменить пароль'
    #             }
    #             self.get_context_data(context)
    #     return super(StaffDetail, self).get(request, *args, **kwargs)

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекстные данные детальной карточки сотрудника.

        Args:
            **kwargs: Дополнительные именованные аргументы контекста.

        Returns:
            Dict[str, Any]: Контекст шаблона staff_detail.html.
        """
        context = super().get_context_data(**kwargs)
        user_object = self.get_object()
        context['birthday_difference'] = get_today_data_delta(user_object.birthday, 1) if user_object.birthday else ""
        context['employment_difference'] = (
            get_today_data_delta(user_object.user_work_profile.date_of_employment, 0)
            if (user_object.user_work_profile and user_object.user_work_profile.date_of_employment)
            else ""
        )
        # Получаем параметр запроса 'value'
        value = self.request.GET.get('update')

        if value == '0':
            try:

                if user_object.user_work_profile.work_email_password != '':
                    user_object.set_password(user_object.user_work_profile.work_email_password)
                    user_object.save()
                    pk = user_object.pk
                    send_email_single_notification.delay(pk)
                    context[
                        'pass_change'] = f'Для сотрудника: {FIO_format(user_object.title)} изменен пароль для входа на корпоративный сайт, на: {user_object.user_work_profile.work_email_password}, успешно. Письмо с учетными данными отправлено сотруднику на почту.'
                else:
                    context['pass_change'] = 'Отсутствует пароль!'

            except ValueError:
                context['pass_change'] = "Invalid value"

        return context


class StaffUpdate(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    """Редактирование профиля сотрудника на корпоративном портале.

    Предоставляет веб-интерфейс обновления персональных, контактных,
    трудовых данных и квалификационных отметок ТО ВС (ФАП-145 / ФАП-147)
    без перехода в панель Django Unfold Admin.
    """

    template_name = 'customers_app/staff_form.html'
    model = DataBaseUser
    form_class = StaffUpdateForm
    permission_required = 'customers_app.change_databaseuser'

    def get_queryset(self):
        """Оптимизирует выборку сотрудника с предзагрузкой связанных типов ВС.

        Returns:
            QuerySet[DataBaseUser]: Оптимизированная выборка пользователей.
        """
        return super().get_queryset().prefetch_related('allowed_aircraft_types')

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_anonymous:
            return redirect(reverse('customers_app:login'))

        user_object = self.get_object()

        # Проверяем несколько условий доступа
        has_access = (
                request.user.pk == user_object.pk or  # Пользователь смотрит свой профиль
                request.user.is_superuser or  # Суперпользователь
                request.user.is_staff  # Персонал
            # request.user.has_perm('customers_app.view_databaseuser')  # Право на просмотр
        )

        if has_access:
            return super().dispatch(request, *args, **kwargs)
        else:
            logger.warning(
                f'Пользователь {request.user} хотел получить доступ к пользователю {user_object.username}')
            raise PermissionDenied

        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        if form.is_valid():
            form.save()
        return HttpResponseRedirect(reverse('customers_app:staff', args=[self.object.pk]))

    def get_context_data(self, **kwargs) -> Dict[str, Any]:
        """Формирует контекстные данные формы редактирования сотрудника.

        Args:
            **kwargs: Дополнительные именованные аргументы контекста.

        Returns:
            Dict[str, Any]: Контекст шаблона staff_form.html со справочниками.
        """
        context = super(StaffUpdate, self).get_context_data(**kwargs)
        context['all_gender'] = DataBaseUser.type_of_gender
        context['all_type_user'] = DataBaseUser.type_of
        context['all_division'] = Division.objects.all()
        context['all_job'] = Job.objects.all()
        context['all_access'] = AccessLevel.objects.all().reverse()
        context['all_citizenship'] = Citizenships.objects.all()
        context['all_aircraft_types'] = TypeProperty.objects.all().order_by('type_property')
        return context

    def post(self, request, *args, **kwargs):
        content = QueryDict.copy(self.request.POST)

        if content['type_users'] == 'none':
            content.setlist('type_users', '')
        if content['gender'] == 'none':
            content.setlist('gender', '')

        self.request.POST = content
        if self.form_valid:
            obj_user = DataBaseUser.objects.get(pk=kwargs['pk'])
            # Формируем словарь записей, которые будем записывать, поля job и division обрабатываем отдельно
            work_kwargs = {
                'date_of_employment': content['date_of_employment'] if content.get('date_of_employment') else None,
                'date_of_dismissal': content['date_of_dismissal'] if content.get('date_of_dismissal') else None,
                'seniority_start_date': content['seniority_start_date'] if content.get('seniority_start_date') else None,
                'internal_phone': content.get('internal_phone', ''),
            }
            if 'employment_contract' in content:
                obj_user.employment_contract = (content.get('employment_contract') or '').strip()[:15]
            if 'employment_contract_date' in content:
                obj_user.employment_contract_date = (
                    content['employment_contract_date'] if content.get('employment_contract_date') else None
                )
            if content.get('personal_work_schedule_start'):
                work_kwargs['personal_work_schedule_start'] = content['personal_work_schedule_start']
            if content.get('personal_work_schedule_end'):
                work_kwargs['personal_work_schedule_end'] = content['personal_work_schedule_end']
            # ПАРОЛИ: обновляем ТОЛЬКО если поле явно пришло в запросе
            if 'work_email_password' in content:
                work_kwargs['work_email_password'] = content['work_email_password']
            # Если поля нет в content — просто не добавляем его в kwargs, и оно не изменится при update()
            if 'work_application_password' in content:
                work_kwargs['work_application_password'] = content['work_application_password']

            # Формируем словарь записей, которые будем записывать, поля citizenship и passport обрабатываем отдельно
            personal_kwargs = {
                'snils': content['snils'],
                'oms': content['oms'],
                'inn': content['inn'],
            }
            identity_documents_kwargs = {
                'series': content['series'],
                'number': content['number'],
                'issued_by_whom': content['issued_by_whom'],
                'date_of_issue': content['date_of_issue'] if content['date_of_issue'] != '' else None,
                'division_code': content['division_code'],
            }
            # Если поле job не является пустым, расширяем словарь. То же самое делем с division
            if content['job'] != 'none':
                work_kwargs['job'] = Job.objects.get(pk=content['job'])
            if content['divisions'] != 'none':
                work_kwargs['divisions'] = Division.objects.get(pk=content['divisions'])
            if content['citizenship'] != 'none':
                personal_kwargs['citizenship'] = Citizenships.objects.get(pk=content['citizenship'])
            if not obj_user.user_work_profile:
                obj_work_profile = DataBaseUserWorkProfile(**work_kwargs)
                with transaction.atomic():
                    obj_work_profile.save()
                obj_user.user_work_profile = obj_work_profile
            else:
                obj_work_profile = DataBaseUserWorkProfile.objects.get(pk=obj_user.user_work_profile.pk)
                # Если поле job или division пришли пустыми, присваиваем None значению поля и сохраняем
                if content['job'] == 'none':
                    obj_work_profile.job = None
                    with transaction.atomic():
                        obj_work_profile.save()
                if content['divisions'] == 'none':
                    obj_work_profile.divisions = None
                    with transaction.atomic():
                        obj_work_profile.save()
                obj_work_profile = DataBaseUserWorkProfile.objects.filter(pk=obj_user.user_work_profile.pk)
                obj_work_profile.update(**work_kwargs)

            if not obj_user.user_profile:
                obj_personal_profile_identity_documents = IdentityDocuments(**identity_documents_kwargs)
                with transaction.atomic():
                    obj_personal_profile_identity_documents.save()
                personal_kwargs['passport'] = obj_personal_profile_identity_documents
                obj_personal_profile = UserProfile(**personal_kwargs)
                with transaction.atomic():
                    obj_personal_profile.save()
                obj_user.user_profile = obj_personal_profile
            else:
                try:
                    obj_personal_profile = UserProfile.objects.get(pk=obj_user.user_profile.pk)
                    try:
                        obj_personal_profile_identity_documents = IdentityDocuments.objects.filter(
                            pk=obj_personal_profile.passport.pk)
                        obj_personal_profile_identity_documents.update(**identity_documents_kwargs)
                    except Exception as _ex:
                        message = f'Ошибка сохранения профиля. У пользователя |{obj_user.username}| отсутствует данные паспорта!!!: {_ex}'
                        logger.error(message)
                    if content['citizenship'] == 'none':
                        obj_personal_profile.citizenship = None
                        with transaction.atomic():
                            obj_personal_profile.save()
                    obj_personal_profile = UserProfile.objects.filter(pk=obj_user.user_profile.pk)
                    obj_personal_profile.update(**personal_kwargs)
                except Exception as _ex:
                    message = f'Ошибка сохранения профиля. У пользователя |{obj_user.username}| отсутствует личный профиль!!!: {_ex}'
                    logger.error(message)
            with transaction.atomic():
                obj_user.save()
        return super(StaffUpdate, self).post(request, *args, **kwargs)

    def form_invalid(self, form):
        return self.render_to_response(self.get_context_data(form=form))


"""
Подразделения: Список, Добавление, Детализация, Обновление
"""


class DivisionsList(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    model = Division
    template_name = 'customers_app/divisions_list.html'
    permission_required = 'customers_app.view_division'

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            divisions_list = Division.objects.filter(active=True)
            data = [divisions_item.get_data() for divisions_item in divisions_list]
            response = {'data': data}
            return JsonResponse(response)
        if self.request.GET:
            from hrdepartment_app.services.celery_services import sync_divisions_from_1c
            sync_divisions_from_1c()
            url_match = reverse_lazy('customers_app:divisions_list')
            return redirect(url_match)

        return super(DivisionsList, self).get(request, *args, **kwargs)

    def get_queryset(self):
        qs = Division.objects.filter(active=True).order_by('code')
        return qs

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context['title'] = f'Подразделения'
        return context


class DivisionsAdd(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Division
    form_class = DivisionsAddForm
    template_name = 'customers_app/divisions_add.html'
    permission_required = 'customers_app.add_division'

    def get_context_data(self, **kwargs):
        content = super(DivisionsAdd, self).get_context_data(**kwargs)
        content['all_divisions'] = Division.objects.all()
        return content

    def get(self, request, *args, **kwargs):
        return super(DivisionsAdd, self).get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        if request.method == 'POST':
            content = QueryDict.copy(self.request.POST)
            content['history'] = datetime.datetime.now()
            if content['parent_category'] == 'none':
                content.setlist('parent_category', '')
            self.request.POST = content
        return super(DivisionsAdd, self).post(request, *args, **kwargs)

    def form_valid(self, form):
        if form.is_valid():
            form.save()
        return HttpResponseRedirect(reverse('customers_app:divisions_list'))

    def form_invalid(self, form):
        return self.render_to_response(self.get_context_data(form=form))


class DivisionsDetail(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    model = Division
    template_name = 'customers_app/divisions_detail.html'
    permission_required = 'customers_app.view_division'


class DivisionsUpdate(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    model = Division
    template_name = 'customers_app/divisions_update.html'
    form_class = DivisionsUpdateForm
    permission_required = 'customers_app.change_division'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_anonymous:
            return redirect(reverse('customers_app:login'))
        return super(DivisionsUpdate, self).dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        return super(DivisionsUpdate, self).get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        if request.method == 'POST':
            content = QueryDict.copy(self.request.POST)
            content['active'] = boolean_return(request, 'active')
            if content['parent_category'] == 'none':
                content.setlist('parent_category', '')
            self.request.POST = content
        return super(DivisionsUpdate, self).post(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        content = super(DivisionsUpdate, self).get_context_data(**kwargs)
        content['all_divisions'] = Division.objects.all()
        return content

    def form_valid(self, form):
        if form.is_valid():
            form.save()
        return HttpResponseRedirect(reverse('customers_app:divisions', args=[self.object.pk]))

    def form_invalid(self, form):
        return self.render_to_response(self.get_context_data(form=form))


"""
Должности: Список, Добавление, Детализация, Обновление
"""


class JobsList(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    model = Job
    template_name = 'customers_app/jobs_list.html'
    item_sorted = 'pk'
    sorted_list = ['pk', 'code', 'name', 'date_entry']
    permission_required = 'customers_app.view_job'

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            job_list = Job.objects.filter(excluded_standard_spelling=False)
            data = [job_item.get_data() for job_item in job_list]
            response = {'data': data}
            return JsonResponse(response)
        if self.request.GET.get('update') == '0':
            from hrdepartment_app.services.celery_services import sync_jobs_from_1c
            sync_jobs_from_1c()
            url_match = reverse_lazy('customers_app:jobs_list')
            return redirect(url_match)

        return super(JobsList, self).get(request, *args, **kwargs)

    def get_queryset(self):
        qs = Job.objects.filter(excluded_standard_spelling=False).order_by(self.item_sorted)
        return qs

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super(JobsList, self).get_context_data(**kwargs)
        context['title'] = f'Должности'
        return context


class JobsAdd(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Job
    form_class = JobsAddForm
    template_name = 'customers_app/jobs_add.html'
    permission_required = 'customers_app.add_job'

    def get_context_data(self, **kwargs):
        content = super(JobsAdd, self).get_context_data(**kwargs)
        content['harmful'] = HarmfulWorkingConditions.objects.all()
        return content

    def get(self, request, *args, **kwargs):
        return super(JobsAdd, self).get(request, *args, **kwargs)

    def form_valid(self, form):
        if form.is_valid():
            form.save()
        return HttpResponseRedirect(reverse('customers_app:jobs_list'))

    def form_invalid(self, form):
        return self.render_to_response(self.get_context_data(form=form))


class JobsDetail(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    model = Job
    template_name = 'customers_app/jobs_detail.html'
    permission_required = 'customers_app.view_job'


class JobsUpdate(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    model = Job
    template_name = 'customers_app/jobs_update.html'
    form_class = JobsUpdateForm
    permission_required = 'customers_app.change_job'
    success_url = 'customers_app:jobs_list'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_anonymous:
            return redirect(reverse('customers_app:login'))
        return super(JobsUpdate, self).dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        content = super(JobsUpdate, self).get_context_data(**kwargs)
        content['harmful'] = HarmfulWorkingConditions.objects.all()
        return content

    def get(self, request, *args, **kwargs):
        return super(JobsUpdate, self).get(request, *args, **kwargs)

    def form_valid(self, form):
        if form.is_valid():
            form.save()
        return HttpResponseRedirect(reverse('customers_app:jobs', args=[self.object.pk]))

    def form_invalid(self, form):
        return self.render_to_response(self.get_context_data(form=form))


"""
Вредные условия труда: Список, Добавление, Детализация, Обновление
"""


class HarmfulWorkingConditionsList(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    model = HarmfulWorkingConditions
    permission_required = 'customers_app.view_harmfulworkingconditions'

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            harmful_list = HarmfulWorkingConditions.objects.all()
            data = [harmful_item.get_data() for harmful_item in harmful_list]
            response = {'data': data}
            return JsonResponse(response)
        if self.request.GET:
            from hrdepartment_app.services.celery_services import sync_harmful_conditions_from_1c
            sync_harmful_conditions_from_1c()
            url_match = reverse_lazy('customers_app:harmfuls_list')
            return redirect(url_match)
        return super(HarmfulWorkingConditionsList, self).get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context['title'] = f'Вредные условия труда'
        return context


class CounteragentDocumentsList(PermissionRequiredMixin, LoginRequiredMixin, ListView):
    model = CounteragentDocuments
    permission_required = "customers_app.view_counteragentdocuments"

    def get(self, request, *args, **kwargs):
        # Определяем, пришел ли запрос как JSON? Если да, то возвращаем JSON ответ
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            purpose_list = CounteragentDocuments.objects.all()
            data = [purpose_item.get_data() for purpose_item in purpose_list]
            response = {"data": data}
            return JsonResponse(response)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Документы контрагентов"
        return context


class CounteragentDocumentsAdd(PermissionRequiredMixin, LoginRequiredMixin, CreateView):
    model = CounteragentDocuments
    form_class = CounteragentDocumentsAddForm
    permission_required = "customers_app.add_counteragentdocuments"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"Добавить документ контрагента"
        return context

    def form_valid(self, form):
        if form.is_valid():
            refresh_form = form.save(commit=False)
            if refresh_form.description == '':
                filename = str(refresh_form.document)
                refresh_form.description = filename.split('/')[-1]
            refresh_form.save()
        return super().form_valid(form)


class CounteragentDocumentsUpdate(PermissionRequiredMixin, LoginRequiredMixin, UpdateView):
    model = CounteragentDocuments
    form_class = CounteragentDocumentsUpdateForm
    permission_required = "customers_app.change_counteragentdocuments"
    template_name = 'customers_app/counteragentdocuments_form_update.html'

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(object_list=None, **kwargs)
        context["title"] = f"{self.get_object()}"
        return context

    def form_valid(self, form):
        if form.is_valid():
            refresh_form = form.save(commit=False)
            if refresh_form.description == '':
                filename = str(refresh_form.document)
                refresh_form.description = filename.split('/')[-1]
            refresh_form.save()
        return super().form_valid(form)


@login_required
def generate_config_file(request):
    try:
        user = request.user  # Получаем текущего пользователя

        # Если ваш пользователь не связан напрямую с базовой моделью пользователя Django,
        # вам нужно будет получить его через связь, например:
        # db_user = get_object_or_404(DataBaseUser, ref_key=user.ref_key)

        db_user = get_object_or_404(DataBaseUser, pk=user.pk)  # Пример получения объекта по email

        # Определите контекст для замены плейсхолдеров
        context = {
            'ref_key': db_user.ref_key,
            'email': db_user.email,
            'title': db_user.title,
            'job': db_user.user_work_profile.job.name,
            'sign': FIO_format(db_user.title),
        }

        # Загрузите шаблон XML
        xml_content = render_to_string('customers_app/k9settings_template.xml', context)

        # Сформируйте имя файла на основе ref_key
        filename = f'thunderbird_settings_{db_user.ref_key}.k9s'

        # Создайте ответ для скачивания файла
        response = HttpResponse(xml_content, content_type='application/xml')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
    except Exception as e:
        logger.error(f'Error generating K9 settings file: {e}')
        return HttpResponse(status=404, content=f'Error generating K9 settings file: {e}')
    return response


@login_required
def generate_employee_file(request, pk: int) -> HttpResponse:
    """Формирует и отдает официальную памятку сотрудника с учетными данными в формате PDF.

    Генерирует структурированный документ формата A4 с реквизитами доступа к
    корпоративному порталу, корпоративной почте, параметрами подключения
    почтовых клиентов (IMAP/SMTP) и правилами безопасности.

    Args:
        request (HttpRequest): Объект входящего HTTP-запроса.
        pk (int): Первичный ключ сотрудника (DataBaseUser.pk).

    Returns:
        HttpResponse: HTTP-ответ с содержимым PDF ('application/pdf') для просмотра и печати.

    Raises:
        Http404: Если пользователь с указанным pk не найден.
        PermissionDenied: Если у текущего пользователя нет прав на просмотр учетных данных.
    """
    db_user = get_object_or_404(DataBaseUser, pk=pk)

    # Проверка прав доступа: суперпользователь, сотрудники группы password/ИТ или просмотр собственной памятки
    is_allowed = (
            request.user.is_superuser
            or request.user.is_staff
            or request.user.pk == db_user.pk
            or request.user.groups.filter(
        name__in=["password", "Администраторы почты", "ИТ", "IT"]
    ).exists()
    )
    if not is_allowed:
        raise PermissionDenied("У вас нет прав для просмотра учетных данных сотрудника.")

    try:
        pdf_bytes = generate_employee_credentials_pdf(db_user)
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{db_user.username}_credentials.pdf"'
        return response
    except Exception as e:
        logger.error(f"Ошибка при генерации PDF памятки сотрудника {db_user.username}: {e}")
        return HttpResponse(
            f"Ошибка при формировании PDF документа: {e}",
            status=500,
            content_type="text/plain; charset=utf-8",
        )


@login_required
def game(request):
    return render(request, 'customers_app/tetris.html')


@login_required
def save_stats(request):
    """Сохраняет результат мини-игры авторизованного сотрудника с проверкой CSRF."""
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            score = data.get('score')
            level = data.get('level')
            lines_cleared = data.get('lines_cleared')

            if score is None or level is None or lines_cleared is None:
                return JsonResponse({'status': 'error', 'message': 'Missing data'}, status=400)

            score = max(0, int(score))
            level = max(1, int(level))
            lines_cleared = max(0, int(lines_cleared))

            prev_best = (
                UserStats.objects.filter(user=request.user)
                .order_by('-score')
                .values_list('score', flat=True)
                .first()
            )
            is_new_record = score > 0 and (prev_best is None or score > prev_best)

            UserStats.objects.create(
                user=request.user,
                score=score,
                level=level,
                lines_cleared=lines_cleared,
            )

            return JsonResponse({
                'status': 'success',
                'is_new_record': is_new_record,
                'best_score': max(score, prev_best or 0),
            })
        except (ValueError, TypeError, json.JSONDecodeError) as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=400)
    return JsonResponse({'status': 'error', 'message': 'Invalid request method'}, status=400)


@login_required
def get_leaderboard(request):
    """Возвращает таблицу лидеров мини-игры только для авторизованных пользователей."""
    if request.method == 'GET':
        try:
            def _display_name(u):
                title = (getattr(u, 'title', '') or '').strip()
                if title:
                    return title
                parts = [getattr(u, 'last_name', '') or '', getattr(u, 'first_name', '') or '']
                fio = ' '.join(p for p in parts if p).strip()
                return fio or u.username

            # Топ-10 уникальных сотрудников по максимальному счёту
            best_by_user = {}
            for st in (
                UserStats.objects.select_related('user')
                .filter(score__gt=0)
                .order_by('-score', '-lines_cleared', 'created_at')
            ):
                if st.user_id not in best_by_user:
                    best_by_user[st.user_id] = st
                if len(best_by_user) >= 10:
                    break

            top_players = []
            for idx, st in enumerate(best_by_user.values(), 1):
                top_players.append({
                    'rank': idx,
                    'username': _display_name(st.user),
                    'score': st.score,
                    'level': st.level,
                    'lines_cleared': st.lines_cleared,
                    'is_me': request.user.is_authenticated and st.user_id == request.user.pk,
                })

            overall_winner = next(iter(best_by_user.values()), None)
            overall_winner_data = {
                'username': _display_name(overall_winner.user) if overall_winner else None,
                'score': overall_winner.score if overall_winner else 0,
            }

            user_best = None
            user_games_count = 0
            if request.user.is_authenticated:
                user_qs = UserStats.objects.filter(user=request.user)
                user_games_count = user_qs.count()
                user_best = user_qs.order_by('-score', '-lines_cleared').first()

            user_best_data = {
                'score': user_best.score if user_best else 0,
                'level': user_best.level if user_best else 1,
                'lines_cleared': user_best.lines_cleared if user_best else 0,
                'games_count': user_games_count,
            }

            return JsonResponse({
                'overall_winner': overall_winner_data,
                'user_best': user_best_data,
                'top_players': top_players,
            })
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)
    return JsonResponse({'status': 'error', 'message': 'Invalid request method'}, status=400)


@login_required
@report_access_required('inactive_users')
def inactive_users_report(request):
    """
    Генерирует отчет о пользователях, которые никогда не входили в систему.
    """
    JOB_TYPE_DISPLAY = dict(Job.job_type)

    queryset = (
        DataBaseUser.objects
        .filter(last_login__isnull=True, is_active=True)
        .select_related('user_work_profile__job')
        .annotate(
            job_name=F('user_work_profile__job__name'),
            job_type=F('user_work_profile__job__type_of_job'),
            registration_date=F('date_joined')
        )
        .order_by('last_name', 'first_name')
    )

    report_data = defaultdict(list)
    flat_rows = []
    without_job_count = 0

    for user in queryset:
        job_type_key = user.job_type
        job_type_display = JOB_TYPE_DISPLAY.get(job_type_key, 'Не указано')
        full_name = " ".join(p for p in [user.last_name, user.first_name, user.surname] if p).strip() or user.username
        job_name = user.job_name or '—'
        if not user.job_name:
            without_job_count += 1

        row = {
            'full_name': full_name,
            'username': user.username,
            'registration_date': user.registration_date,
            'job_name': job_name,
            'job_type': job_type_display,
        }
        report_data[job_type_display].append(row)
        flat_rows.append(row)

    sorted_groups = sorted(report_data.items(), key=lambda kv: len(kv[1]), reverse=True)
    chart_payload = {
        'labels': [k for k, _ in sorted_groups],
        'counts': [len(v) for _, v in sorted_groups],
    }

    context = {
        'report': dict(sorted_groups),
        'flat_rows': flat_rows,
        'total_inactive': len(flat_rows),
        'categories_count': len(sorted_groups),
        'without_job_count': without_job_count,
        'chart_json': json.dumps(chart_payload, ensure_ascii=False),
    }
    return render(request, 'customers_app/inactive_users.html', context)


class ApartmentsUsageReportView(ReportAccessMixin, LoginRequiredMixin, TemplateView):
    """
    Отчет использования квартир за период (с Prefetch бронирований и экспортом CSV).
    """
    report_code = 'apartments_usage'
    template_name = 'customers_app/apartments_usage_report.html'

    def _build_report_payload(self):
        date_start_str = self.request.GET.get('date_start')
        date_end_str = self.request.GET.get('date_end')
        place_id = self.request.GET.get('place')

        today = datetime.date.today()
        date_start = today.replace(day=1) if not date_start_str else self._parse_date(date_start_str)
        date_end = (
            (today.replace(day=1) + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)
            if not date_end_str else self._parse_date(date_end_str)
        )

        bookings_qs = (
            ApartmentBooking.objects.filter(
                is_active=True,
                date_start__lt=date_end,
                date_end__gt=date_start,
            )
            .select_related(
                'process',
                'process__document',
                'process__document__person',
                'process__document__person__user_work_profile',
                'process__document__person__user_work_profile__job',
            )
            .order_by('date_start')
        )

        apartments_query = (
            Apartments.objects.select_related('place', 'contracts')
            .prefetch_related(Prefetch('bookings', queryset=bookings_qs, to_attr='period_bookings'))
            .order_by('place__name', 'title')
        )
        if place_id and str(place_id).isdigit():
            apartments_query = apartments_query.filter(place_id=int(place_id))

        apartments_list = list(apartments_query)
        apartments_data = []
        total_beds = 0
        total_occupied = 0
        place_stats = defaultdict(lambda: {'beds': 0, 'occupied': 0})

        for apartment in apartments_list:
            active_bookings = getattr(apartment, 'period_bookings', [])
            occupied_beds = len(active_bookings)
            available_beds = max(0, apartment.beds_number - occupied_beds)

            busy_periods = []
            bookings_detail = []
            for booking in active_bookings:
                busy_periods.append({
                    'start': max(booking.date_start, date_start),
                    'end': min(booking.date_end, date_end),
                })
                employee = None
                if booking.process and booking.process.document:
                    employee = booking.process.document.person
                job_str = '—'
                if employee and getattr(employee, 'user_work_profile', None) and employee.user_work_profile.job:
                    job_str = str(employee.user_work_profile.job)
                bookings_detail.append({
                    'date_start': booking.date_start,
                    'date_end': booking.date_end,
                    'employee_fio': employee.get_full_name() if employee else '—',
                    'employee_position': job_str,
                })

            occ_rate = (occupied_beds / apartment.beds_number * 100) if apartment.beds_number > 0 else 0
            place_label = apartment.place.name if apartment.place else 'Без МПД'
            place_stats[place_label]['beds'] += apartment.beds_number
            place_stats[place_label]['occupied'] += occupied_beds

            apartments_data.append({
                'id': apartment.id,
                'title': apartment.title,
                'address': apartment.address,
                'place': apartment.place,
                'contracts': apartment.contracts,
                'beds_number': apartment.beds_number,
                'occupied_beds': occupied_beds,
                'available_beds': available_beds,
                'occupancy_rate': occ_rate,
                'busy_periods': busy_periods,
                'bookings_detail': bookings_detail,
            })
            total_beds += apartment.beds_number
            total_occupied += occupied_beds

        total_apartments = len(apartments_list)
        occupancy_rate = (total_occupied / total_beds * 100) if total_beds > 0 else 0

        sorted_places = sorted(place_stats.items(), key=lambda kv: kv[1]['beds'], reverse=True)
        chart_payload = {
            'place_labels': [k for k, _ in sorted_places],
            'place_beds': [v['beds'] for _, v in sorted_places],
            'place_occupied': [v['occupied'] for _, v in sorted_places],
        }

        return {
            'apartments': apartments_data,
            'total_apartments': total_apartments,
            'total_beds': total_beds,
            'total_occupied': total_occupied,
            'total_available': max(0, total_beds - total_occupied),
            'occupancy_rate': occupancy_rate,
            'date_start': date_start,
            'date_end': date_end,
            'place_id': int(place_id) if place_id and str(place_id).isdigit() else None,
            'places': PlaceProductionActivity.objects.all().order_by('name'),
            'chart_json': json.dumps(chart_payload, ensure_ascii=False),
        }

    def get(self, request, *args, **kwargs):
        if request.GET.get('export') == 'csv':
            if not ReportAccessService.can_export_report(request.user, self.report_code):
                return ReportAccessService.deny_response(request, self.report_code)
            payload = self._build_report_payload()
            return self.export_to_csv(payload['apartments'], payload['date_start'], payload['date_end'])
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        is_submitted = (
            self.request.GET.get('run') == '1'
            or any(self.request.GET.get(k) for k in ('date_start', 'date_end', 'place'))
        )
        if not is_submitted:
            today = datetime.date.today()
            date_start = today.replace(day=1)
            date_end = (today.replace(day=1) + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)
            context.update({
                'is_submitted': False,
                'apartments': [],
                'total_apartments': 0,
                'total_beds': 0,
                'total_occupied': 0,
                'total_available': 0,
                'occupancy_rate': 0,
                'date_start': date_start,
                'date_end': date_end,
                'place_id': None,
                'places': PlaceProductionActivity.objects.all().order_by('name'),
                'chart_json': '{}',
            })
            return context
        payload = self._build_report_payload()
        payload['is_submitted'] = True
        context.update(payload)
        return context

    def _parse_date(self, date_str):
        """Парсинг строки даты в формат date"""
        try:
            # Добавляем .date() в конце, чтобы отсечь время
            return datetime.datetime.strptime(date_str, '%Y-%m-%d').date()
        except (ValueError, TypeError):
            logger.error('Ошибка даты.')
            # Возвращаем сегодня как date, а не datetime
            return datetime.date.today()

    def export_to_csv(self, apartments_data, date_start, date_end):
        """
        Экспорт отчета в CSV формат
        """
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="apartments_report_{date_start}_{date_end}.csv"'

        # Добавляем BOM для корректного отображения кириллицы в Excel
        response.write('\ufeff')

        writer = csv.writer(response, delimiter=';')

        # Заголовок отчета
        writer.writerow([f'Отчет использования квартир'])
        writer.writerow([f'Период: {date_start} - {date_end}'])
        writer.writerow([])

        # Заголовки столбцов
        writer.writerow([
            'Наименование',
            'Адрес',
            'Место',
            'Договор',
            'Всего мест',
            'Занято',
            'Свободно',
            'Загруженность, %',
        ])

        # Данные
        for apt in apartments_data:
            writer.writerow([
                apt['title'] or 'Без названия',
                apt['address'] or '',
                str(apt['place']) if apt['place'] else '',
                str(apt['contracts']) if apt['contracts'] else '',
                apt['beds_number'],
                apt['occupied_beds'],
                apt['available_beds'],
                f'{apt["occupancy_rate"]:.1f}',
            ])

        # Итоговая строка
        total_occupied = sum(apt['occupied_beds'] for apt in apartments_data)
        total_beds = sum(apt['beds_number'] for apt in apartments_data)
        total_available = sum(apt['available_beds'] for apt in apartments_data)
        avg_occupancy = (total_occupied / total_beds * 100) if total_beds > 0 else 0

        writer.writerow([])
        writer.writerow([
            'ИТОГО',
            '',
            '',
            '',
            total_beds,
            total_occupied,
            total_available,
            f'{avg_occupancy:.1f}',
        ])

        return response


# Функция-представление (альтернативный вариант)
def apartments_usage_report(request):
    """
    Функция представления для отчета использования квартир.
    Альтернатива классу ApartmentsUsageReportView.
    """

    # Получаем параметры фильтрации
    date_start_str = request.GET.get('date_start')
    date_end_str = request.GET.get('date_end')
    place_id = request.GET.get('place')

    # Даты по умолчанию
    today = datetime.datetime.today()
    date_start = today.replace(day=1) if date_start_str is None else \
        datetime.datetime.strptime(date_start_str, '%Y-%m-%d')
    date_end = (today.replace(day=1) + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1) \
        if date_end_str is None else \
        datetime.datetime.strptime(date_end_str, '%Y-%m-%d')

    # Queryset квартир
    apartments_query = Apartments.objects.select_related('place', 'contracts').all()

    if place_id:
        apartments_query = apartments_query.filter(place_id=place_id)

    # Обработка данных
    apartments_data = []
    total_beds = 0
    total_occupied = 0

    for apartment in apartments_query:
        # Получаем активные бронирования на период
        active_bookings = apartment.bookings.filter(
            is_active=True,
            date_start__lt=date_end,
            date_end__gt=date_start
        ).select_related(
            'process',
            'process__document',
            'process__document__person',
            'process__document__person__user_work_profile',
            'process__document__person__user_work_profile__job'
        )

        # Считаем количество занятых мест на период (кол-во бронирований)
        occupied_beds = active_bookings.count()

        # Доступные места = всего мест - занято на период
        available_beds = max(0, apartment.beds_number - occupied_beds)

        # Получаем периоды занятости для отображения
        busy_periods = apartment.get_busy_periods(date_start, date_end)

        # Формируем детализацию по бронированиям
        bookings_detail = []
        for booking in active_bookings:
            employee = None
            if booking.process and booking.process.document:
                employee = booking.process.document.person

            bookings_detail.append({
                'date_start': booking.date_start,
                'date_end': booking.date_end,
                'employee_fio': employee.get_full_name() if employee else '—',
                'employee_position': str(
                    employee.user_work_profile.job) if employee and employee.user_work_profile and employee.user_work_profile.job else '—',
            })

        # Рассчитываем загруженность на период
        occupancy_rate = (occupied_beds / apartment.beds_number * 100) \
            if apartment.beds_number > 0 else 0

        apartments_data.append({
            'id': apartment.id,
            'title': apartment.title,
            'address': apartment.address,
            'place': apartment.place,
            'contracts': apartment.contracts,
            'beds_number': apartment.beds_number,
            'occupied_beds': occupied_beds,  # Занято на выбранный период
            'available_beds': available_beds,
            'occupancy_rate': occupancy_rate,
            'busy_periods': busy_periods,
            'bookings_detail': bookings_detail,
        })

        total_beds += apartment.beds_number
        total_occupied += occupied_beds

    # Сводка
    total_apartments = apartments_query.count()
    occupancy_rate = (total_occupied / total_beds * 100) if total_beds > 0 else 0
    places = PlaceProductionActivity.objects.all()

    # Экспорт в CSV
    if request.GET.get('export') == 'csv':
        return _export_report_csv(apartments_data, date_start, date_end)

    context = {
        'apartments': apartments_data,
        'total_apartments': total_apartments,
        'total_beds': total_beds,
        'total_occupied': total_occupied,
        'occupancy_rate': occupancy_rate,
        'date_start': date_start,
        'date_end': date_end,
        'place_id': int(place_id) if place_id else None,
        'places': places,
    }

    return render(request, 'customers_app/apartments_usage_report.html', context)


def _export_report_csv(apartments_data, date_start, date_end):
    """Вспомогательная функция для экспорта в CSV"""
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="apartments_report_{date_start}_{date_end}.csv"'
    response.write('\ufeff')

    writer = csv.writer(response, delimiter=';')
    writer.writerow(['Отчет использования квартир'])
    writer.writerow([f'Период: {date_start} - {date_end}'])
    writer.writerow([])
    writer.writerow(['Наименование', 'Адрес', 'Место', 'Договор', 'Всего мест',
                     'Занято', 'Свободно', 'Загруженность, %'])

    for apt in apartments_data:
        writer.writerow([
            apt['title'] or 'Без названия',
            apt['address'] or '',
            str(apt['place']) if apt['place'] else '',
            str(apt['contracts']) if apt['contracts'] else '',
            apt['beds_number'],
            apt['occupied_beds'],
            apt['available_beds'],
            f'{apt["occupancy_rate"]:.1f}',
        ])

    return response


############## Согласия на ПНД и БД #############################

class BiometricConsentListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    """
    Список всех согласий на биометрию
    """
    model = BiometricConsent
    context_object_name = 'consents'
    paginate_by = 20
    permission_required = 'customers_app.view_biometricconsent'

    def get_queryset(self):
        queryset = super().get_queryset()

        # Фильтрация по сотруднику
        employee_id = self.request.GET.get('employee_id')
        if employee_id:
            queryset = queryset.filter(employee_id=employee_id)

        # Фильтрация по статусу
        is_active = self.request.GET.get('is_active')
        if is_active in ['True', 'False']:
            queryset = queryset.filter(is_active=is_active == 'True')

        # Поиск по номеру или ФИО
        search = self.request.GET.get('search')
        if search:
            queryset = queryset.filter(
                Q(consent_number__icontains=search) |
                Q(employee_full_name__icontains=search) |
                Q(employee__last_name__icontains=search) |
                Q(employee__first_name__icontains=search)
            )

        # Сортировка
        order_by = self.request.GET.get('order_by', '-consent_date')
        if order_by:
            queryset = queryset.order_by(order_by)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['filter_form'] = BiometricConsentFilterForm(self.request.GET)

        # Передаем ID сотрудника для фильтрации в шаблоне
        employee_id = self.request.GET.get('employee_id')
        if employee_id:
            context['current_employee'] = get_object_or_404(
                DataBaseUser,
                id=employee_id
            )

        return context


class BiometricConsentDetailView(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    """
    Просмотр деталей согласия
    """
    model = BiometricConsent
    context_object_name = 'consent'
    permission_required = 'customers_app.view_biometricconsent'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Проверяем, есть ли шаблон для генерации
        context['has_template'] = self.object.consent_type and self.object.consent_type.template
        return context


class GenerateConsentDocumentView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Генерирует и отдаёт заполненный Word/Excel-документ по записи согласия/документа."""

    permission_required = 'customers_app.view_biometricconsent'

    def get(self, request, pk):
        """Формирует заполненный шаблон и возвращает его вложением."""
        from customers_app.services_onboarding_docs import render_consent_document

        consent = get_object_or_404(
            BiometricConsent.objects.select_related('employee', 'consent_type', 'consent_type__template', 'signer')
            .prefetch_related('powers_of_attorney'),
            pk=pk,
        )

        if not consent.consent_type or not consent.consent_type.template:
            messages.error(request, 'Для этого типа документа не настроен шаблон')
            return redirect('customers_app:biometric_consent_detail', pk=consent.pk)

        try:
            buffer, filename, content_type = render_consent_document(consent)
            return FileResponse(
                buffer,
                as_attachment=True,
                filename=filename,
                content_type=content_type,
            )
        except Exception as e:
            messages.error(request, f'Ошибка при генерации документа: {str(e)}')
            return redirect('customers_app:biometric_consent_detail', pk=consent.pk)


class BiometricConsentCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    """
    Создание нового согласия
    """
    model = BiometricConsent
    form_class = BiometricConsentForm
    permission_required = 'customers_app.add_biometricconsent'

    def get_initial(self):
        initial = super().get_initial()

        # Если передан ID сотрудника в GET параметре
        employee_id = self.request.GET.get('employee_id')
        if employee_id:
            try:
                employee = DataBaseUser.objects.get(id=employee_id)
                initial['employee'] = employee
                initial['employee_full_name'] = employee.get_title()

                # Подставляем должность, если есть
                if employee.user_work_profile and employee.user_work_profile.job:
                    initial['employee_position'] = str(employee.user_work_profile.job)
            except DataBaseUser.DoesNotExist:
                pass

        return initial

    def form_valid(self, form):
        # Автоматически устанавливаем создателя
        form.instance.created_by = self.request.user

        # Генерация номера согласия, если не заполнен
        if not form.instance.consent_number:
            from customers_app.services_onboarding_docs import generate_consent_number
            form.instance.consent_number = generate_consent_number(
                consent_type=form.instance.consent_type,
                target_date=form.instance.consent_date,
            )

        response = super().form_valid(form)
        messages.success(self.request, f'Согласие №{form.instance.consent_number} успешно создано')
        return response

    def generate_consent_number(self):
        """
        Генерация уникального номера согласия
        Формат: БС-ГГГГММДД-XXX
        """
        from datetime import datetime

        date_str = datetime.now().strftime('%Y%m%d')
        prefix = f"БС-{date_str}"

        # Находим последний номер с таким префиксом
        last_consent = BiometricConsent.objects.filter(
            consent_number__startswith=prefix
        ).order_by('-consent_number').first()

        if last_consent:
            last_num = int(last_consent.consent_number.split('-')[-1])
            new_num = last_num + 1
        else:
            new_num = 1

        return f"{prefix}-{new_num:03d}"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from customers_app.models import ConsentType
        context['title'] = 'Создание документа / согласия сотрудника'
        context['button_text'] = 'Создать'
        context['signer_required_type_ids'] = list(
            ConsentType.objects.filter(is_active=True, requires_signer=True).values_list('pk', flat=True)
        )
        return context

    def get_success_url(self):
        return reverse_lazy('customers_app:biometric_consent_detail', kwargs={'pk': self.object.pk})


class BiometricConsentUpdateView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    """
    Редактирование согласия
    """
    model = BiometricConsent
    form_class = BiometricConsentForm
    permission_required = 'customers_app.change_biometricconsent'

    def form_valid(self, form):
        response = super().form_valid(form)

        # Обновляем ФИО и должность, если они не были изменены вручную
        if not form.cleaned_data.get('employee_full_name'):
            form.instance.employee_full_name = form.instance.employee.get_title()

        if not form.cleaned_data.get('employee_position') and form.instance.employee.user_work_profile:
            if form.instance.employee.user_work_profile.job:
                form.instance.employee_position = str(form.instance.employee.user_work_profile.job)

        form.instance.save()
        messages.success(self.request, f'Согласие №{form.instance.consent_number} успешно обновлено')
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from customers_app.models import ConsentType
        context['title'] = 'Редактирование документа / согласия'
        context['button_text'] = 'Сохранить'
        context['signer_required_type_ids'] = list(
            ConsentType.objects.filter(is_active=True, requires_signer=True).values_list('pk', flat=True)
        )
        return context

    def get_success_url(self):
        return reverse_lazy('customers_app:biometric_consent_detail', kwargs={'pk': self.object.pk})


class BiometricConsentDeleteView(LoginRequiredMixin, PermissionRequiredMixin, DeleteView):
    """
    Удаление согласия
    """
    model = BiometricConsent
    permission_required = 'customers_app.delete_biometricconsent'
    success_url = reverse_lazy('customers_app:biometric_consent_list')

    def delete(self, request, *args, **kwargs):
        consent = self.get_object()
        consent_number = consent.consent_number
        response = super().delete(request, *args, **kwargs)
        messages.success(request, f'Согласие №{consent_number} успешно удалено')
        return response


class EmployeeBiometricConsentsListView(BiometricConsentListView):
    """
    Список согласий конкретного сотрудника (для встраивания в профиль)
    """
    template_name = 'customers_app/employee_consents_list.html'

    def dispatch(self, request, *args, **kwargs):
        self.employee = get_object_or_404(DataBaseUser, id=kwargs.get('employee_id'))
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return super().get_queryset().filter(employee=self.employee)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['employee'] = self.employee
        return context


class BiometricConsentRevokeView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    """
    Отзыв согласия (специальное действие)
    """
    model = BiometricConsent
    fields = ['revocation_date']
    template_name = 'customers_app/revoke_form.html'
    permission_required = 'customers_app.change_biometricconsent'

    def get_initial(self):
        initial = super().get_initial()
        from datetime import date
        initial['revocation_date'] = date.today()
        return initial

    def form_valid(self, form):
        form.instance.is_active = False
        if not form.instance.revocation_date:
            from datetime import date
            form.instance.revocation_date = date.today()

        response = super().form_valid(form)
        messages.success(self.request, f'Согласие №{form.instance.consent_number} отозвано')
        return response

    def get_success_url(self):
        return reverse_lazy('customers_app:biometric_consent_detail', kwargs={'pk': self.object.pk})


class ApiGetEmployeeConsentStatusView(LoginRequiredMixin, View):
    """
    API для получения статуса согласия сотрудника (для AJAX)
    """

    def get(self, request, employee_id):
        try:
            employee = DataBaseUser.objects.get(id=employee_id)
            last_active_consent = employee.biometric_consents.filter(
                is_active=True
            ).first()

            return JsonResponse({
                'has_active_consent': bool(last_active_consent),
                'consent_number': last_active_consent.consent_number if last_active_consent else None,
                'consent_date': last_active_consent.consent_date if last_active_consent else None,
            })
        except DataBaseUser.DoesNotExist:
            return JsonResponse({'error': 'Сотрудник не найден'}, status=404)


class ApartmentOccupancyReportView(ReportAccessMixin, LoginRequiredMixin, TemplateView):
    """
    Отчет занятости квартир на выбранную дату (оптимизирован через Prefetch без N+1).
    """
    report_code = 'apartment_occupancy'
    template_name = 'customers_app/apartment_occupancy_report.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        date_str = self.request.GET.get('date')
        try:
            selected_date = (
                datetime.datetime.strptime(date_str, '%Y-%m-%d').date()
                if date_str else datetime.datetime.now().date()
            )
        except (ValueError, TypeError):
            selected_date = datetime.datetime.now().date()

        is_submitted = self.request.GET.get('run') == '1' or bool(date_str)
        if not is_submitted:
            context.update({
                'is_submitted': False,
                'report_data': [],
                'selected_date': selected_date,
                'total_beds': 0,
                'total_occupied': 0,
                'total_free': 0,
                'avg_occupancy': 0,
                'chart_json': '{}',
            })
            return context

        upcoming_qs = (
            ApartmentBooking.objects.filter(
                is_active=True,
                date_end__gt=selected_date,
            )
            .select_related('process', 'process__document', 'process__document__person')
            .order_by('date_end')
        )

        apartments = (
            Apartments.objects.select_related('place')
            .prefetch_related(Prefetch('bookings', queryset=upcoming_qs, to_attr='upcoming_bookings'))
            .order_by('place__name', 'title')
        )

        report_data = []
        total_beds = 0
        total_occupied = 0
        place_stats = defaultdict(lambda: {'occupied': 0, 'free': 0})

        for apt in apartments:
            upcoming = getattr(apt, 'upcoming_bookings', [])
            active_bookings = [b for b in upcoming if b.date_start <= selected_date < b.date_end]

            occupied_count = len(active_bookings)
            free_beds = max(0, apt.beds_number - occupied_count)

            closest_release_date = upcoming[0].date_end if upcoming else None
            release_count = (
                sum(1 for b in upcoming if b.date_end == closest_release_date)
                if closest_release_date else 0
            )

            current_tenants = []
            for b in active_bookings:
                if b.process and b.process.document and b.process.document.person:
                    current_tenants.append(b.process.document.person.get_title())

            place_label = apt.place.name if apt.place else 'Без МПД'
            place_stats[place_label]['occupied'] += occupied_count
            place_stats[place_label]['free'] += free_beds

            report_data.append({
                'apartment': apt,
                'total_beds': apt.beds_number,
                'occupied_count': occupied_count,
                'free_beds': free_beds,
                'closest_release_date': closest_release_date,
                'next_release_date': closest_release_date,
                'release_count': release_count,
                'beds_to_release': release_count,
                'current_tenants': current_tenants,
                'current_guests': ", ".join(current_tenants) if current_tenants else "—",
                'occupancy_rate': (occupied_count / apt.beds_number * 100) if apt.beds_number > 0 else 0,
            })

            total_beds += apt.beds_number
            total_occupied += occupied_count

        sorted_places = sorted(place_stats.items(), key=lambda kv: kv[1]['occupied'] + kv[1]['free'], reverse=True)
        chart_payload = {
            'labels': [k for k, _ in sorted_places],
            'occupied': [v['occupied'] for _, v in sorted_places],
            'free': [v['free'] for _, v in sorted_places],
        }

        context.update({
            'is_submitted': True,
            'report_data': report_data,
            'selected_date': selected_date,
            'total_beds': total_beds,
            'total_occupied': total_occupied,
            'total_free': max(0, total_beds - total_occupied),
            'avg_occupancy': (total_occupied / total_beds * 100) if total_beds > 0 else 0,
            'chart_json': json.dumps(chart_payload, ensure_ascii=False),
        })
        return context


# ----------------------------------------- DRF -----------------------------------------
class DataBaseUserViewSet(viewsets.ReadOnlyModelViewSet):
    """Ограниченный read-only ViewSet справочника пользователей (только для администраторов).

    Доступ разрешён исключительно администраторам (``IsAdminUser``),
    операции создания, модификации и удаления отключены.
    """

    from rest_framework import permissions as drf_permissions

    queryset = DataBaseUser.objects.all()
    serializer_class = DataBaseUserSerializer
    permission_classes = [drf_permissions.IsAdminUser]


@login_required
def payslip_pdf_view(request):
    """Формирует и отдаёт PDF-файл расчётного листка сотрудника в формате 1С."""
    if request.session.get("payslip_unlocked_user") != request.user.pk:
        return HttpResponse("Сначала сформируйте расчётный листок с вводом кодовой фразы.", status=403)
    year = (request.GET.get("CY") or "").strip()
    month = (request.GET.get("CM") or "").strip()
    if not year or not month:
        return HttpResponse("Не указан месяц или год.", status=400)
    if len(month) == 1:
        month = "0" + month
    from customers_app.services_payslip import build_payslip_pdf_bytes
    pdf_bytes = build_payslip_pdf_bytes(month, year, request.user)
    resp = HttpResponse(pdf_bytes, content_type="application/pdf")
    disp = "inline" if request.GET.get("inline") == "1" else "attachment"
    resp["Content-Disposition"] = f'{disp}; filename="payslip_{year}_{month}.pdf"'
    return resp
