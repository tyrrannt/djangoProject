"""Представления (Views) приложения корпоративной веб-почты."""

import email
from email.utils import parseaddr
import html
import imaplib
import io
import json
import logging
import mimetypes
import os
import re
import socket
import ssl
import time
from datetime import datetime
from typing import Optional, List, Dict, Any, Tuple
from urllib.parse import quote
import zipfile

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import models
from django.utils.decorators import method_decorator
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.db.models import Q
from django.http import (
    FileResponse,
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import redirect, render, get_object_or_404
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import DetailView, FormView, ListView, TemplateView, CreateView, UpdateView

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.safestring import mark_safe

from customers_app.models import DataBaseUser
from mailbox_app.forms import (
    KerioUserEditForm,
    KerioUserPasswordResetForm,
    KerioUserProvisionForm,
    MailAccountSettingsForm,
    MailComposeForm,
    MailContactForm,
    MailPrintSettingsForm,
    MailTemplateForm,
    MailboxAdminForm,
    ScheduledEmailEditForm,
)
from mailbox_app.models import (
    MailAccount,
    MailContact,
    MailPrintSettings,
    MailTemplate,
    Mailbox,
    ScheduledEmail,
    ScheduledEmailAttachment,
)
from mailbox_app.services.account_service import get_user_mail_account
from mailbox_app.services.connection_test_service import test_full_mailbox_connection
from mailbox_app.services.kerio import (
    KerioAdminService,
    KerioAPIError,
    KerioAuthenticationError,
    KerioConnectionError,
    KerioObjectNotFoundError,
    KerioValidationError,
)
from mailbox_app.services.kerio.utils import find_portal_user_by_kerio_identity
from mailbox_app.services.imap_service import (
    ImapMailService,
    decode_imap_utf7,
    decode_str,
    invalidate_mailbox_cache,
)
from mailbox_app.services.mailbox_defaults import get_domain_defaults
from mailbox_app.services.smtp_service import SmtpMailService
from mailbox_app.services.htmx_utils import (
    HtmxResponseMixin,
    is_htmx_request,
    render_htmx,
    htmx_redirect,
)

logger = logging.getLogger(__name__)


def is_mailbox_admin(user) -> bool:
    """Проверяет наличие административных прав на корпоративную почту у пользователя.

    Административный доступ (управление корпоративными ящиками, диагностика и профилирование)
    предоставляется:
    1. Суперадминистраторам (is_superuser);
    2. Участникам групп «Администраторы почты», «ИТ», «IT», «password»;
    3. Пользователям с явным разрешением 'mailbox_app.manage_mailboxes'.

    Args:
        user: Экземпляр модели пользователя Django.

    Returns:
        bool: True, если у пользователя есть административные права на почту, иначе False.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    if user.groups.filter(name__in=["Администраторы почты", "ИТ", "IT", "password"]).exists():
        return True
    if user.has_perm("mailbox_app.manage_mailboxes"):
        return True
    return False


class MailboxBaseMixin(LoginRequiredMixin):
    """Базовый миксин для представлений почты: проверка и получение активного почтового аккаунта."""

    def get_available_mailboxes(self) -> List[Dict[str, Any]]:
        """Возвращает список всех доступных текущему пользователю почтовых ящиков.

        Первым элементом всегда идет основной персональный почтовый ящик сотрудника.
        Последующими элементами идут дополнительные корпоративные ящики (Mailbox),
        к которым сотруднику предоставлен доступ (Many-to-Many).

        Returns:
            List[Dict[str, Any]]: Список словарей с описанием доступных ящиков.
        """
        mailboxes: List[Dict[str, Any]] = []
        user = self.request.user
        if not user.is_authenticated:
            return mailboxes

        try:
            primary_account = get_user_mail_account(user)
            if primary_account:
                mailboxes.append({
                    "id": "primary",
                    "name": "Моя почта",
                    "email": primary_account.email,
                    "is_primary": True,
                    "is_active": primary_account.is_active,
                    "account": primary_account,
                })
        except Exception as e:
            logger.debug(f"[Mailbox] Ошибка получения основного ящика: {e}")

        try:
            from mailbox_app.models import Mailbox

            user_mailboxes = Mailbox.objects.filter(is_active=True, users=user).distinct()
            for mb in user_mailboxes:
                mailboxes.append({
                    "id": str(mb.id),
                    "name": mb.name,
                    "email": mb.email,
                    "is_primary": False,
                    "is_active": mb.is_active,
                    "account": mb,
                })
        except Exception as e:
            logger.error(f"[Mailbox] Ошибка получения дополнительных ящиков: {e}")

        return mailboxes

    def get_active_mailbox_id(self) -> str:
        """Определяет идентификатор текущего активного почтового ящика пользователя.

        Проверяет GET/POST параметр 'mailbox', затем сохраненное значение в сессии.
        Проверяет наличие прав доступа у пользователя к запрашиваемому ящику.
        При отсутствии прав или недоступности ящика возвращает 'primary'.

        Returns:
            str: Идентификатор активного ящика ('primary' или строковый ID Mailbox).
        """
        user = self.request.user
        req_mb = self.request.GET.get("mailbox") or self.request.POST.get("mailbox")
        if req_mb:
            req_mb = str(req_mb).strip()
        else:
            req_mb = str(self.request.session.get("active_mailbox_id", "primary")).strip()

        if req_mb == "primary":
            self.request.session["active_mailbox_id"] = "primary"
            return "primary"

        if req_mb.isdigit():
            from mailbox_app.models import Mailbox

            mb_id = int(req_mb)
            has_access = (
                    is_mailbox_admin(user)
                    or Mailbox.objects.filter(id=mb_id, is_active=True, users=user).exists()
            )
            if has_access:
                self.request.session["active_mailbox_id"] = str(mb_id)
                return str(mb_id)

        self.request.session["active_mailbox_id"] = "primary"
        return "primary"

    def get_account(self) -> Optional[Any]:
        """Возвращает или настраивает почтовый аккаунт для активного ящика.

        Returns:
            MailAccount | Mailbox, optional: Объект активного почтового ящика или None.
        """
        active_id = self.get_active_mailbox_id()
        if active_id != "primary":
            try:
                from mailbox_app.models import Mailbox

                return Mailbox.objects.filter(id=int(active_id), is_active=True).first()
            except Exception as e:
                logger.warning(f"[Mailbox] Не удалось получить дополнительный ящик {active_id}: {e}")

        try:
            return get_user_mail_account(self.request.user)
        except Exception as e:
            logger.error(f"[Mailbox] Ошибка получения почтового аккаунта для {self.request.user}: {e}")
            return None

    def get_imap_service(self, account: Any) -> ImapMailService:
        """Создает и возвращает экземпляр IMAP-сервиса.

        Args:
            account (MailAccount | Mailbox): Почтовый аккаунт.

        Returns:
            ImapMailService: Сервис подключения к IMAP.
        """
        return ImapMailService(
            host=account.imap_host,
            port=account.imap_port,
            email_addr=account.email,
            password=account.get_password(),
            use_ssl=account.imap_use_ssl,
        )

    def get_smtp_service(self, account: Any) -> SmtpMailService:
        """Создает и возвращает экземпляр SMTP-сервиса.

        Args:
            account (MailAccount | Mailbox): Почтовый аккаунт.

        Returns:
            SmtpMailService: Сервис отправки почты по SMTP.
        """
        account_pass = (
            account.get_smtp_password()
            if hasattr(account, "get_smtp_password")
            else account.get_password()
        )
        return SmtpMailService(
            smtp_host=account.smtp_host,
            smtp_port=account.smtp_port,
            email_addr=account.email,
            password=account_pass,
            display_name=getattr(account, "display_name", "") or account.email,
            use_ssl=account.smtp_use_ssl,
            use_tls=account.smtp_use_tls,
            imap_host=account.imap_host,
            imap_port=account.imap_port,
            imap_use_ssl=account.imap_use_ssl,
        )

    def get_scheduled_count(self) -> int:
        """Возвращает количество активных запланированных писем текущего пользователя.

        Returns:
            int: Количество писем в статусе 'pending'.
        """
        try:
            from mailbox_app.models import ScheduledEmail

            return ScheduledEmail.objects.filter(
                user=self.request.user,
                status=ScheduledEmail.STATUS_PENDING,
            ).count()
        except Exception:
            return 0

    def get_mailbox_context(self) -> Dict[str, Any]:
        """Формирует контекстные переменные для вкладок и тулбара ящиков.

        Returns:
            Dict[str, Any]: Словарь с данными доступных ящиков и активной вкладки.
        """
        available = self.get_available_mailboxes()
        active_id = self.get_active_mailbox_id()
        account = self.get_account()

        for mb in available:
            mb["is_current"] = (mb["id"] == active_id)

        can_manage = is_mailbox_admin(self.request.user)
        contacts_count = 0
        try:
            contacts_count = MailContact.objects.filter(user=self.request.user).count()
        except Exception:
            pass

        return {
            "account": account,
            "active_mailbox": account,
            "available_mailboxes": available,
            "has_multiple_mailboxes": len(available) > 1,
            "active_mailbox_id": active_id,
            "is_primary_mailbox": (active_id == "primary"),
            "can_manage_mailboxes": can_manage,
            "mailbox_query_param": f"&mailbox={active_id}" if active_id != "primary" else "",
            "mailbox_param": f"?mailbox={active_id}" if active_id != "primary" else "",
            "scheduled_count": self.get_scheduled_count(),
            "contacts_count": contacts_count,
        }

    def get_context_data(self, **kwargs):
        """Дополняет контекст представлений данными активного ящика, папок и списком вкладок."""
        context = super().get_context_data(**kwargs) if hasattr(super(), "get_context_data") else {}
        account = self.get_account()
        folders = []
        if account:
            try:
                with self.get_imap_service(account) as imap_svc:
                    folders = imap_svc.get_folders()
            except Exception as e:
                logger.debug(f"[Mailbox] Ошибка получения папок: {e}")

        context.update(self.get_mailbox_context())
        context.setdefault("account", account)
        context.setdefault("folders", folders)
        context.setdefault("current_folder", "INBOX")
        context.setdefault("scheduled_count", self.get_scheduled_count())
        context["is_htmx"] = is_htmx_request(self.request)
        return context


class MailboxAdminAccessMixin(MailboxBaseMixin, UserPassesTestMixin):
    """Миксин проверки прав доступа к управлению корпоративными почтовыми ящиками."""

    def test_func(self) -> bool:
        """Проверяет наличие прав суперадминистратора, группы «Администраторы почты» или разрешения manage_mailboxes.

        Returns:
            bool: True, если доступ разрешен.
        """
        return is_mailbox_admin(self.request.user)

    def handle_no_permission(self):
        """Обрабатывает отказ в доступе."""
        messages.error(
            self.request,
            "У вас нет прав для управления корпоративными почтовыми ящиками. Доступ разрешен только Администраторам почты.",
        )
        return redirect("mailbox_app:index")


class MailboxFolderView(HtmxResponseMixin, MailboxBaseMixin, TemplateView):
    """Представление для отображения списка писем выбранной папки.

    Поддерживает двухрежимный рендеринг: при HTMX-запросах возвращает только
    частичный шаблон `_folder_content.html` для подмены в `#mailboxMainContent`,
    а при прямых обращениях / F5 — полноценную страницу `folder.html`.

    Attributes:
        template_name (str): Путь к полному шаблону страницы.
        partial_template_name (str): Путь к HTMX-фрагменту таблицы и тулбара папки.
    """

    template_name = "mailbox_app/folder.html"
    partial_template_name = "mailbox_app/partials/_folder_content.html"

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        """Формирует контекст данных для списка писем, дерева папок, фильтрации и пагинации.

        Args:
            **kwargs: Дополнительные параметры маршрутизации.

        Returns:
            Dict[str, Any]: Контекст для рендеринга шаблона папки.
        """
        context = super().get_context_data(**kwargs)
        account = self.get_account()

        current_folder = self.kwargs.get("folder", "INBOX")
        search_query = self.request.GET.get("q", "").strip()
        q_scope = self.request.GET.get("scope", "all").strip().lower()
        date_range = self.request.GET.get("date_range", "all").strip().lower()
        date_from = self.request.GET.get("date_from", "").strip()
        date_to = self.request.GET.get("date_to", "").strip()
        sort_by = self.request.GET.get("sort", "date").strip().lower()
        sort_dir = self.request.GET.get("dir", "desc").strip().lower()
        filter_by = self.request.GET.get("filter", "all").strip().lower()
        page = int(self.request.GET.get("page", 1))
        cache_control = (self.request.headers.get("Cache-Control") or "").lower()
        pragma = (self.request.headers.get("Pragma") or "").lower()
        is_browser_reload = "no-cache" in cache_control or "max-age=0" in cache_control or "no-cache" in pragma
        force_refresh = bool(self.request.GET.get("refresh") in ("1", "true")) or is_browser_reload
        per_page = 25

        folders = []
        email_messages = []
        total_count = 0
        error_message = None

        if account and account.email:
            password = account.get_password()
            if not password:
                error_message = (
                    "Пароль от корпоративной почты не задан в профиле пользователя. "
                    "Пожалуйста, укажите пароль в настройках почты или обратитесь в отдел IT."
                )
            else:
                email_clean = account.email.strip().lower()
                if force_refresh:
                    invalidate_mailbox_cache(email_clean)

                try:
                    with self.get_imap_service(account) as imap_svc:
                        folders = imap_svc.get_folders(force_refresh=force_refresh)
                        email_messages, total_count = imap_svc.get_messages(
                            folder_name=current_folder,
                            page=page,
                            per_page=per_page,
                            query=search_query if search_query else None,
                            sort_by=sort_by,
                            sort_dir=sort_dir,
                            filter_by=filter_by,
                            force_refresh=force_refresh,
                            q_scope=q_scope,
                            date_range=date_range,
                            date_from=date_from,
                            date_to=date_to,
                        )
                except Exception as e:
                    logger.error(f"[Mailbox] Ошибка загрузки писем из {current_folder}: {e}")
                    error_message = f"Не удалось подключиться к серверу IMAP: {e}"
        else:
            error_message = (
                "Корпоративный почтовый ящик не настроен для вашей учетной записи (не указан корпоративный Email адрес). "
                "Пожалуйста, обратитесь к системному администратору или в отдел кадров."
            )

        total_pages = (total_count + per_page - 1) // per_page if total_count > 0 else 1

        current_type = "custom"
        current_folder_display = decode_imap_utf7(current_folder)
        for f in folders:
            if f.get("raw_name") == current_folder:
                current_type = f.get("type", "custom")
                current_folder_display = f.get("full_path_display") or f.get("display_name", current_folder_display)
                break
        is_junk = current_type in ("junk", "spam") or any(s in current_folder.lower() for s in ("junk", "спам", "spam"))

        cf_lower = current_folder.lower()
        is_sent = (
                current_type == "sent"
                or any(f.get("raw_name") == current_folder and f.get("root_type") == "sent" for f in folders)
                or any(s in cf_lower for s in ("sent", "отправленн"))
        )
        is_drafts = (
                current_type == "drafts"
                or any(f.get("raw_name") == current_folder and f.get("root_type") == "drafts" for f in folders)
                or any(s in cf_lower for s in ("draft", "черновик"))
        )
        show_recipient = is_sent or is_drafts

        recipient_label = "получателю" if show_recipient else "автору"
        sort_labels = {
            ("date", "desc"): "По дате (сначала новые)",
            ("date", "asc"): "По дате (сначала старые)",
            ("from", "asc"): f"По {recipient_label} (А → Я)",
            ("from", "desc"): f"По {recipient_label} (Я → А)",
            ("to", "asc"): "По получателю (А → Я)",
            ("to", "desc"): "По получателю (Я → А)",
            ("subject", "asc"): "По теме (А → Я)",
            ("subject", "desc"): "По теме (Я → А)",
            ("size", "desc"): "По размеру (убывание)",
            ("size", "asc"): "По размеру (возрастание)",
            ("flagged", "desc"): "Сначала важные",
            ("flagged", "asc"): "Сначала обычные",
            ("unread", "desc"): "Сначала непрочитанные",
            ("unread", "asc"): "Сначала прочитанные",
            ("attachments", "desc"): "Сначала с вложениями",
            ("attachments", "asc"): "Сначала без вложений",
        }
        current_sort_label = sort_labels.get((sort_by, sort_dir), "По дате (сначала новые)")

        # Формируем query_params без page для корректной пагинации
        query_dict = self.request.GET.copy()
        if "page" in query_dict:
            query_dict.pop("page")
        extra_query = query_dict.urlencode()
        query_prefix = f"&{extra_query}" if extra_query else ""

        # Формируем параметры для сохранения поиска и диапазона дат при переключении сортировки/статусов
        filter_dict = self.request.GET.copy()
        for k in ("page", "refresh", "filter", "sort", "dir"):
            filter_dict.pop(k, None)
        filter_extra = filter_dict.urlencode()
        filter_query_params = f"&{filter_extra}" if filter_extra else ""

        date_range_labels = {
            "all": "",
            "today": "За сегодня",
            "week": "За последнюю неделю",
            "month": "За последний месяц",
            "custom": f"Период: {date_from or '...'} — {date_to or '...'}",
        }
        date_range_display = date_range_labels.get(date_range, "")

        scope_labels = {
            "all": "Везде (тема, автор, текст)",
            "headers": "Тема и автор",
            "body": "Текст сообщения (BODY)",
        }
        scope_display = scope_labels.get(q_scope, "")

        context.update({
            "title": "КОРПОРАТИВНАЯ ПОЧТА",
            "breadcrumbs": [
                {"name": "Корпоративная почта", "url": reverse("mailbox_app:folder", kwargs={"folder": "INBOX"})},
                {"name": current_folder_display},
            ],
            "account": account,
            "folders": folders,
            "current_folder": current_folder,
            "current_folder_display": current_folder_display,
            "current_folder_type": current_type,
            "current_type": current_type,
            "is_junk": is_junk,
            "is_sent": is_sent,
            "is_drafts": is_drafts,
            "show_recipient": show_recipient,
            "scheduled_count": self.get_scheduled_count(),
            "sort_by": sort_by,
            "sort_dir": sort_dir,
            "filter_by": filter_by,
            "current_sort_label": current_sort_label,
            "query_prefix": query_prefix,
            "filter_query_params": filter_query_params,
            "messages_list": email_messages,
            "total_count": total_count,
            "page": page,
            "total_pages": total_pages,
            "has_prev": page > 1,
            "has_next": page < total_pages,
            "prev_page": page - 1,
            "next_page": page + 1,
            "search_query": search_query,
            "q_scope": q_scope,
            "scope_display": scope_display,
            "date_range": date_range,
            "date_range_display": date_range_display,
            "date_from": date_from,
            "date_to": date_to,
            "error_message": error_message,
        })
        return context


class MailboxEmailDetailView(HtmxResponseMixin, MailboxBaseMixin, TemplateView):
    """Представление для детального просмотра электронного письма.

    Поддерживает двухрежимный рендеринг: при HTMX-запросах возвращает только
    частичный фрагмент `_email_detail_content.html` для подмены в `#mailboxMainContent`,
    а при прямых обращениях / F5 — полноценную страницу `email_detail.html`.

    Attributes:
        template_name (str): Путь к полному шаблону страницы.
        partial_template_name (str): Путь к HTMX-фрагменту просмотра письма.
    """

    template_name = "mailbox_app/email_detail.html"
    partial_template_name = "mailbox_app/partials/_email_detail_content.html"

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Обрабатывает GET-запрос детального просмотра письма.

        Если письмо открывается из папки 'Черновики' (Drafts), перенаправляет
        пользователя на страницу редактирования черновика в композере compose
        с поддержкой как обычного редиректа, так и HTMX-редиректа.

        Args:
            request (HttpRequest): Объект входящего HTTP-запроса Django.
            *args (Any): Дополнительные позиционные аргументы.
            **kwargs (Any): Именованные параметры маршрута (folder, uid).

        Returns:
            HttpResponse: Редирект в форму написания письма или отрендеренная страница/partial.
        """
        folder_name = self.kwargs.get("folder", "INBOX")
        uid = int(self.kwargs.get("uid"))
        fn_lower = folder_name.lower()

        # Быстрая проверка по имени папки черновиков
        if any(s in fn_lower for s in ("draft", "черновик")):
            draft_url = f"{reverse('mailbox_app:compose')}?draft_uid={uid}&folder={quote(folder_name)}"
            if is_htmx_request(request):
                return htmx_redirect(draft_url)
            return redirect(draft_url)

        account = self.get_account()
        try:
            with self.get_imap_service(account) as imap_svc:
                folders = imap_svc.get_folders()
                for f in folders:
                    if f.get("raw_name") == folder_name:
                        if f.get("type") == "drafts" or f.get("root_type") == "drafts":
                            draft_url = f"{reverse('mailbox_app:compose')}?draft_uid={uid}&folder={quote(folder_name)}"
                            if is_htmx_request(request):
                                return htmx_redirect(draft_url)
                            return redirect(draft_url)
                        break
        except Exception:
            pass

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        """Загружает полное содержимое письма с сервера IMAP и формирует контекст.

        Args:
            **kwargs (Any): Дополнительные аргументы контекста.

        Returns:
            Dict[str, Any]: Контекст с данными письма, реквизитами отправителя и вложениями.

        Raises:
            Http404: Если письмо с указанным UID не найдено на сервере IMAP.
        """
        context = super().get_context_data(**kwargs)
        account = self.get_account()
        folder_name = self.kwargs.get("folder", "INBOX")
        uid = int(self.kwargs.get("uid"))

        email_data = None
        folders = []
        error_message = None

        try:
            with self.get_imap_service(account) as imap_svc:
                email_data = imap_svc.get_message_detail(folder_name, uid)
                folders = imap_svc.get_folders(force_refresh=True)
                if account and getattr(account, "email", None):
                    invalidate_mailbox_cache(account.email)
        except Exception as e:
            logger.error(f"[Mailbox] Ошибка загрузки письма {uid}: {e}")
            error_message = str(e)

        if not email_data and not error_message:
            raise Http404("Письмо не найдено или было удалено.")

        current_type = "custom"
        current_folder_display = decode_imap_utf7(folder_name)
        for f in folders:
            if f.get("raw_name") == folder_name:
                current_type = f.get("type", "custom")
                current_folder_display = f.get("full_path_display") or f.get("display_name", current_folder_display)
                break
        is_junk = current_type in ("junk", "spam") or any(s in folder_name.lower() for s in ("junk", "спам", "spam"))

        fn_lower = folder_name.lower()
        is_sent = (
                current_type == "sent"
                or any(f.get("raw_name") == folder_name and f.get("root_type") == "sent" for f in folders)
                or any(s in fn_lower for s in ("sent", "отправленн"))
        )
        is_drafts = (
                current_type == "drafts"
                or any(f.get("raw_name") == folder_name and f.get("root_type") == "drafts" for f in folders)
                or any(s in fn_lower for s in ("draft", "черновик"))
        )

        show_recipient = is_sent or is_drafts

        from_email_clean = (email_data.get("from_email") or "").lower().strip() if email_data else ""
        is_in_contacts = False
        if from_email_clean and self.request.user.is_authenticated:
            try:
                is_in_contacts = MailContact.objects.filter(user=self.request.user, email=from_email_clean).exists()
            except Exception:
                pass

        context.update({
            "title": "КОРПОРАТИВНАЯ ПОЧТА",
            "breadcrumbs": [
                {"name": "Корпоративная почта", "url": reverse("mailbox_app:folder", kwargs={"folder": "INBOX"})},
                {"name": current_folder_display, "url": reverse("mailbox_app:folder", kwargs={"folder": folder_name})},
                {"name": "Просмотр письма"},
            ],
            "account": account,
            "folders": folders,
            "current_folder": folder_name,
            "current_folder_display": current_folder_display,
            "current_folder_type": current_type,
            "is_junk": is_junk,
            "is_sent": is_sent,
            "is_drafts": is_drafts,
            "show_recipient": show_recipient,
            "is_in_contacts": is_in_contacts,
            "scheduled_count": self.get_scheduled_count(),
            "email": email_data,
            "error_message": error_message,
        })
        return context


class MailboxComposeView(HtmxResponseMixin, MailboxBaseMixin, FormView):
    """Представление для создания, ответа, пересылки и отправки электронных писем.

    Поддерживает двухрежимный рендеринг: при HTMX-запросах возвращает частичный
    шаблон `_compose_content.html` для подмены в `#mailboxMainContent`,
    а при прямом переходе / F5 — полноценную страницу `compose.html`.
    Интегрирован с CKEditor 5 и системой автосохранения черновиков.

    Attributes:
        template_name (str): Путь к полному шаблону страницы.
        partial_template_name (str): Путь к HTMX-фрагменту формы написания письма.
        form_class (Type[MailComposeForm]): Класс формы написания письма.
    """

    template_name = "mailbox_app/compose.html"
    partial_template_name = "mailbox_app/partials/_compose_content.html"
    form_class = MailComposeForm

    def get_initial(self) -> Dict[str, Any]:
        """Предзаполняет поля формы при обычном создании, ответе (Reply), пересылке (Forward) или редактировании черновика.

        Returns:
            Dict[str, Any]: Словарь с начальными значениями полей формы.
        """
        initial = super().get_initial()
        account = self.get_account()

        reply_all_uid = self.request.GET.get("reply_all_uid")
        reply_uid = self.request.GET.get("reply_uid") or reply_all_uid
        forward_uid = self.request.GET.get("forward_uid")
        draft_uid = self.request.GET.get("draft_uid")
        folder = self.request.GET.get("folder", "INBOX")
        to_param = self.request.GET.get("to", "")

        if to_param:
            initial["to"] = to_param

        # Автоматическая корпоративная подпись
        from mailbox_app.services.mailbox_defaults import generate_corporate_signature
        signature = account.signature_html or ""
        if not signature:
            signature = generate_corporate_signature(self.request.user, account)
        elif "<br" not in signature.lower() and "<p" not in signature.lower():
            signature = signature.replace("\n", "<br>")

        default_paragraph = (
            '<p style="margin: 0; font-family: \'Times New Roman\', Times, serif; font-size: 13pt; color: #000000; line-height: 1.0;"><br></p>'
        )

        if not reply_uid and not forward_uid and not draft_uid:
            initial["body_html"] = f"{default_paragraph}{default_paragraph}{signature}"

        if draft_uid and str(draft_uid).isdigit():
            try:
                target_uid = int(draft_uid)
                with self.get_imap_service(account) as imap_svc:
                    draft_mail = imap_svc.get_message_detail(folder, target_uid)
                    if draft_mail:
                        initial["to"] = draft_mail.get("to_raw") or ""
                        initial["cc"] = draft_mail.get("cc_raw") or ""
                        initial["bcc"] = draft_mail.get("bcc_raw") or ""
                        initial["subject"] = draft_mail.get("subject") or ""
                        initial["body_html"] = draft_mail.get("body_html") or draft_mail.get("body_text") or ""
            except Exception as e:
                logger.warning(f"[Mailbox] Ошибка загрузки черновика: {e}")

        if reply_uid or forward_uid:
            target_uid = int(reply_uid or forward_uid)
            try:
                with self.get_imap_service(account) as imap_svc:
                    original_mail = imap_svc.get_message_detail(folder, target_uid)
                    if original_mail:
                        orig_subj = original_mail["subject"]
                        orig_from = original_mail["from_email"] or original_mail["from_name"]
                        orig_date = original_mail["date_raw"]
                        orig_body = original_mail["body_html"] or html.escape(original_mail["body_text"])

                        quote_block = (
                            f"<br><br><hr><blockquote>"
                            f"<b>От:</b> {html.escape(original_mail['from_raw'])}<br>"
                            f"<b>Дата:</b> {html.escape(orig_date)}<br>"
                            f"<b>Тема:</b> {html.escape(orig_subj)}<br><br>"
                            f"{orig_body}</blockquote>"
                        )

                        if reply_uid:
                            initial["to"] = orig_from
                            initial["subject"] = orig_subj if orig_subj.startswith("Re:") else f"Re: {orig_subj}"
                            initial["body_html"] = f"{default_paragraph}{signature}<br><br>{quote_block}"

                            # Режим «Ответить всем» (Reply All): сбор всех остальных участников в поле Cc
                            if reply_all_uid:
                                from email.utils import formataddr, getaddresses

                                my_emails = set()
                                if account and account.email:
                                    my_emails.add(account.email.strip().lower())
                                if self.request.user and self.request.user.email:
                                    my_emails.add(self.request.user.email.strip().lower())

                                author_email = (original_mail.get("from_email") or "").strip().lower()
                                if author_email:
                                    my_emails.add(author_email)

                                combined_raw = f"{original_mail.get('to_raw', '')}, {original_mail.get('cc_raw', '')}"
                                parsed_addrs = getaddresses([combined_raw])
                                cc_unique = []
                                seen_emails = set()
                                for disp_name, raw_addr in parsed_addrs:
                                    clean_addr = raw_addr.strip().lower()
                                    if (
                                            clean_addr
                                            and "@" in clean_addr
                                            and clean_addr not in my_emails
                                            and clean_addr not in seen_emails
                                    ):
                                        seen_emails.add(clean_addr)
                                        if disp_name and disp_name.strip() and disp_name.strip() != raw_addr.strip():
                                            cc_unique.append(formataddr((disp_name.strip(), raw_addr.strip())))
                                        else:
                                            cc_unique.append(raw_addr.strip())

                                if cc_unique:
                                    initial["cc"] = ", ".join(cc_unique)
                        elif forward_uid:
                            initial["forward_uid"] = forward_uid
                            initial["forward_folder"] = folder
                            initial["subject"] = orig_subj if orig_subj.startswith("Fwd:") else f"Fwd: {orig_subj}"
                            initial["body_html"] = f"{default_paragraph}{signature}<br><br>{quote_block}"
            except Exception as e:
                logger.warning(f"[Mailbox] Ошибка при подготовке ответа: {e}")

        return initial

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        """Формирует контекст страницы написания письма (список папок, шаблоны, корпоративная подпись).

        Args:
            **kwargs (Any): Дополнительные именованные параметры контекста.

        Returns:
            Dict[str, Any]: Словарь с данными для шаблона.
        """
        context = super().get_context_data(**kwargs)
        account = self.get_account()
        folders = []
        forward_attachments = []
        forward_uid = self.request.GET.get("forward_uid") or self.request.POST.get("forward_uid") or ""
        forward_folder = self.request.GET.get("folder") or self.request.POST.get("forward_folder") or "INBOX"

        try:
            with self.get_imap_service(account) as imap_svc:
                folders = imap_svc.get_folders()
                if forward_uid and str(forward_uid).isdigit():
                    try:
                        original_mail = imap_svc.get_message_detail(forward_folder, int(forward_uid))
                        if original_mail:
                            forward_attachments = original_mail.get("attachments", [])
                    except Exception as fwd_err:
                        logger.warning(f"[Mailbox] Ошибка загрузки вложений пересылаемого письма: {fwd_err}")
        except Exception:
            pass

        templates = []
        try:
            templates = list(
                MailTemplate.objects.filter(
                    Q(is_global=True) | Q(user=self.request.user)
                ).values("id", "name", "subject", "body_html", "is_global")
            )
        except Exception as t_err:
            logger.debug(f"[Mailbox] Ошибка загрузки шаблонов писем: {t_err}")

        from mailbox_app.services.mailbox_defaults import generate_corporate_signature
        corp_sig = account.signature_html or generate_corporate_signature(self.request.user, account)

        context.update({
            "title": "КОРПОРАТИВНАЯ ПОЧТА",
            "breadcrumbs": [
                {"name": "Корпоративная почта", "url": reverse("mailbox_app:folder", kwargs={"folder": "INBOX"})},
                {"name": "Новое сообщение"},
            ],
            "account": account,
            "folders": folders,
            "current_folder": "compose",
            "scheduled_count": self.get_scheduled_count(),
            "draft_uid": self.request.GET.get("draft_uid", ""),
            "forward_uid": forward_uid if (forward_uid and str(forward_uid).isdigit()) else "",
            "forward_folder": forward_folder,
            "forward_attachments": forward_attachments,
            "mail_templates": templates,
            "mail_templates_json": json.dumps(templates),
            "corporate_signature": corp_sig,
            "corporate_signature_json": json.dumps(corp_sig),
        })
        return context

    def form_valid(self, form: MailComposeForm) -> HttpResponse:
        """Обрабатывает отправку письма сразу через SMTP или планирует отложенную отправку.

        Args:
            form (MailComposeForm): Валидированный экземпляр формы.

        Returns:
            HttpResponse: Редирект на список писем с сообщением об успехе (с поддержкой HTMX-редиректа).
        """
        account = self.get_account()
        to_raw = form.cleaned_data["to"]
        cc_raw = form.cleaned_data.get("cc", "")
        bcc_raw = form.cleaned_data.get("bcc", "")
        subject = form.cleaned_data.get("subject", "(Без темы)")
        body_html = form.cleaned_data.get("body_html", "")
        send_mode = form.cleaned_data.get("send_mode") or "now"
        scheduled_at = form.cleaned_data.get("scheduled_at")
        is_important = form.cleaned_data.get("is_important", False)
        request_read_receipt = form.cleaned_data.get("request_read_receipt", False)
        draft_uid_val = self.request.POST.get("draft_uid")
        forward_uid_val = form.cleaned_data.get("forward_uid") or self.request.POST.get("forward_uid")
        forward_folder_val = form.cleaned_data.get("forward_folder") or self.request.POST.get(
            "forward_folder") or "INBOX"
        forward_parts_raw = self.request.POST.getlist("forward_parts")

        # Извлечение пересылаемых вложений из оригинального письма на IMAP
        forwarded_attachments = []
        if forward_uid_val and str(forward_uid_val).isdigit() and forward_parts_raw:
            part_indices = [int(p) for p in forward_parts_raw if str(p).isdigit()]
            if part_indices:
                try:
                    with self.get_imap_service(account) as imap_svc:
                        forwarded_attachments = imap_svc.download_multiple_attachments(
                            forward_folder_val, int(forward_uid_val), part_indices
                        )
                except Exception as fwd_dl_err:
                    logger.warning(
                        f"[Mailbox] Не удалось выгрузить вложения пересылаемого письма UID {forward_uid_val}: {fwd_dl_err}"
                    )

        # Если выбрана отправка по расписанию
        if send_mode == "scheduled" and scheduled_at:
            from mailbox_app.services.scheduled_mail_service import create_scheduled_email

            uploaded_files = list(self.request.FILES.getlist("attachments"))
            for fname, ctype, payload in forwarded_attachments:
                if payload is not None:
                    uploaded_files.append(
                        SimpleUploadedFile(
                            name=fname,
                            content=payload,
                            content_type=ctype or "application/octet-stream",
                        )
                    )

            try:
                scheduled_email = create_scheduled_email(
                    user=self.request.user,
                    account=account,
                    to_recipients=to_raw,
                    scheduled_at=scheduled_at,
                    subject=subject,
                    body_html=body_html,
                    body_text="",
                    cc_recipients=cc_raw,
                    bcc_recipients=bcc_raw,
                    uploaded_files=uploaded_files,
                    is_important=is_important,
                    request_read_receipt=request_read_receipt,
                )
                if draft_uid_val and str(draft_uid_val).isdigit():
                    try:
                        with self.get_imap_service(account) as imap_svc:
                            imap_svc.delete_draft(int(draft_uid_val))
                    except Exception as d_err:
                        logger.debug(f"[Mailbox] Ошибка удаления черновика: {d_err}")

                messages.success(
                    self.request,
                    f"Письмо «{subject}» успешно запланировано к отправке на {scheduled_at:%d.%m.%Y %H:%M} (МСК)!",
                )
                target_url = reverse("mailbox_app:scheduled_list")
                if is_htmx_request(self.request):
                    return htmx_redirect(target_url)
                return redirect("mailbox_app:scheduled_list")
            except Exception as e:
                logger.error(f"[Mailbox] Ошибка создания отложенного письма: {e}", exc_info=True)
                messages.error(self.request, f"Не удалось запланировать отправку письма: {e}")
                return self.form_invalid(form)

        to_list = [addr.strip() for addr in to_raw.replace(";", ",").split(",") if addr.strip()]
        cc_list = [addr.strip() for addr in cc_raw.replace(";", ",").split(",") if addr.strip()] if cc_raw else []
        bcc_list = [addr.strip() for addr in bcc_raw.replace(";", ",").split(",") if addr.strip()] if bcc_raw else []

        # Обработка файлов вложений (пересылаемые + новые загруженные)
        uploaded_files = self.request.FILES.getlist("attachments")
        attachments = list(forwarded_attachments)
        for f in uploaded_files:
            attachments.append((f.name, f.content_type, f.read()))

        smtp_service = self.get_smtp_service(account)

        try:
            smtp_service.send_email(
                to_list=to_list,
                subject=subject,
                body_html=body_html,
                cc_list=cc_list,
                bcc_list=bcc_list,
                attachments=attachments,
                is_important=is_important,
                request_read_receipt=request_read_receipt,
            )

            # Если ранее был сохранен черновик — удаляем его из папки черновиков
            if draft_uid_val and str(draft_uid_val).isdigit():
                try:
                    with self.get_imap_service(account) as imap_svc:
                        imap_svc.delete_draft(int(draft_uid_val))
                except Exception as d_err:
                    logger.debug(f"[Mailbox] Ошибка удаления черновика после отправки: {d_err}")

            # Автоматическое сохранение контактов в адресную книгу
            try:
                from email.utils import getaddresses
                from mailbox_app.models import MailContact
                raw_recipients = f"{to_raw}, {cc_raw}, {bcc_raw}"
                for name_part, email_part in getaddresses([raw_recipients]):
                    email_clean = email_part.strip()
                    if email_clean and "@" in email_clean:
                        clean_name = name_part.strip() or email_clean.split("@")[0]
                        MailContact.objects.update_or_create(
                            user=self.request.user,
                            email=email_clean,
                            defaults={
                                "name": clean_name,
                                "source": "auto",
                            },
                        )
            except Exception as ex:
                logger.debug(f"[Mailbox] Ошибка автосохранения контакта: {ex}")

            invalidate_mailbox_cache(account.email)
            messages.success(self.request, f"Письмо «{subject}» успешно отправлено!")
            target_url = reverse("mailbox_app:folder", kwargs={"folder": "INBOX"})
            if is_htmx_request(self.request):
                return htmx_redirect(target_url)
            return redirect("mailbox_app:folder", folder="INBOX")
        except Exception as e:
            logger.error(f"[Mailbox] Ошибка отправки письма: {e}")
            messages.error(self.request, f"Не удалось отправить письмо: {e}")
            return self.form_invalid(form)


class MailboxSaveDraftAPIView(MailboxBaseMixin, View):
    """AJAX API для автосохранения и ручного сохранения черновиков на IMAP сервере."""

    def post(self, request):
        """Сохраняет черновик в папку Черновики и возвращает UID.

        Returns:
            JsonResponse: Результат операции и UID сохраненного черновика.
        """
        account = self.get_account()
        if not account or not account.email or not account.get_password():
            return JsonResponse({"success": False, "error": "Аккаунт не настроен."}, status=400)

        try:
            data = json.loads(request.body.decode("utf-8"))
        except Exception:
            data = request.POST

        to_recipients = data.get("to", "").strip()
        cc_recipients = data.get("cc", "").strip()
        bcc_recipients = data.get("bcc", "").strip()
        subject = data.get("subject", "").strip()
        body_html = data.get("body_html", "")
        old_draft_uid = data.get("draft_uid")
        old_uid_int = int(old_draft_uid) if old_draft_uid and str(old_draft_uid).isdigit() else None

        if not to_recipients and not subject and not body_html:
            return JsonResponse({"success": True, "draft_uid": old_uid_int, "empty": True})

        try:
            with self.get_imap_service(account) as imap_svc:
                new_uid = imap_svc.save_draft(
                    to_recipients=to_recipients,
                    subject=subject,
                    body_html=body_html,
                    cc_recipients=cc_recipients,
                    bcc_recipients=bcc_recipients,
                    old_draft_uid=old_uid_int,
                )
            from django.utils import timezone
            saved_time_str = timezone.now().strftime("%H:%M:%S")
            return JsonResponse({
                "success": True,
                "draft_uid": new_uid,
                "saved_at": saved_time_str,
            })
        except Exception as e:
            logger.error(f"[Mailbox] Ошибка сохранения черновика: {e}")
            return JsonResponse({"success": False, "error": str(e)}, status=500)


@method_decorator(xframe_options_sameorigin, name="dispatch")
class MailboxAttachmentDownloadView(MailboxBaseMixin, View):
    """Представление для безопасного скачивания или инлайн-просмотра файла-вложения."""

    def get(self, request, folder, uid, part_index):
        """Извлекает вложение из письма и отдает бинарным потоком.

        Args:
            request (HttpRequest): Запрос.
            folder (str): Имя папки.
            uid (int): Идентификатор сообщения.
            part_index (int): Индекс части MIME.

        Returns:
            HttpResponse: Файл с заголовком Content-Disposition и X-Frame-Options: SAMEORIGIN.
        """
        account = self.get_account()
        try:
            with self.get_imap_service(account) as imap_svc:
                result = imap_svc.download_attachment(folder, int(uid), int(part_index))
                if not result:
                    raise Http404("Вложение не найдено.")

                filename, content_type, data = result

                # Уточняем content_type при необходимости для корректного отображения в браузере
                if not content_type or content_type == "application/octet-stream":
                    guessed_type, _ = mimetypes.guess_type(filename)
                    if guessed_type:
                        content_type = guessed_type

                response = HttpResponse(data, content_type=content_type or "application/octet-stream")
                # Кодирование имени файла по RFC 5987
                encoded_filename = quote(filename)
                inline = request.GET.get("inline") == "1"
                disposition = "inline" if inline else "attachment"
                response["Content-Disposition"] = f"{disposition}; filename*=UTF-8''{encoded_filename}"
                response["X-Frame-Options"] = "SAMEORIGIN"
                return response
        except Exception as e:
            logger.error(f"[Mailbox] Ошибка скачивания вложения {uid}/{part_index}: {e}")
            raise Http404(f"Ошибка загрузки файла: {e}")


class MailboxActionAPIView(MailboxBaseMixin, View):
    """AJAX API для быстрых и групповых действий над письмами (удаление, отметка прочитанности, перемещение)."""

    def post(self, request):
        """Выполняет операцию над одним или несколькими письмами.

        Поддерживает как групповые операции ('mark_seen', 'mark_unseen', 'delete', 'move', 'not_spam'),
        так и операции над всей папкой ('mark_all_seen') и отдельными флагами ('toggle_flag').
        Автоматически сбрасывает кэш списка сообщений и дерева папок.

        Args:
            request (HttpRequest): Объект HTTP-запроса с параметрами действия в формате JSON или POST.

        Returns:
            JsonResponse: JSON-ответ со статусом операции (success, processed, action) или описанием ошибки.
        """
        try:
            data = json.loads(request.body)
        except Exception:
            data = request.POST

        mailbox_id = data.get("mailbox")
        if mailbox_id:
            request.session["active_mailbox_id"] = str(mailbox_id)

        account = self.get_account()
        if not account or not account.email:
            return JsonResponse({"success": False, "error": "Почтовый ящик не настроен или нет доступа"}, status=400)

        action = data.get("action")
        folder = data.get("folder", "INBOX")
        target_folder = data.get("target_folder", "")
        uids = data.get("uids", [])

        if action == "mark_all_seen":
            try:
                with self.get_imap_service(account) as imap_svc:
                    count = imap_svc.mark_all_read(folder)
                    invalidate_mailbox_cache(account.email)
                    return JsonResponse({"success": True, "processed": count, "action": action})
            except Exception as e:
                logger.error(f"[Mailbox] Ошибка mark_all_seen для папки {folder}: {e}")
                return JsonResponse({"success": False, "error": str(e)}, status=500)

        if isinstance(uids, (int, str)):
            uids = [int(uids)]
        else:
            uids = [int(u) for u in uids if str(u).isdigit()]

        if not action or not uids:
            return JsonResponse({"success": False, "error": "Не указаны параметры action или uids"}, status=400)

        success_count = 0
        try:
            with self.get_imap_service(account) as imap_svc:
                if action == "toggle_flag":
                    for uid in uids:
                        if imap_svc.toggle_flag(folder, uid):
                            success_count += 1
                elif action in ("mark_seen", "mark_unseen", "delete", "move"):
                    if imap_svc.batch_action(folder, uids, action, target_folder):
                        success_count = len(uids)
                elif action in ("not_spam", "unmark_spam"):
                    for uid in uids:
                        ok, sender_info = imap_svc.unmark_spam(folder, uid)
                        if ok:
                            success_count += 1
                            if sender_info:
                                s_name, s_email = sender_info
                                try:
                                    from mailbox_app.models import MailContact
                                    MailContact.objects.update_or_create(
                                        user=request.user,
                                        email=s_email.lower().strip(),
                                        defaults={
                                            "name": s_name.strip() if s_name else s_email.split("@")[0],
                                            "source": "whitelist",
                                        },
                                    )
                                except Exception as c_err:
                                    logger.debug(f"[Mailbox] Ошибка сохранения контакта в whitelist: {c_err}")

                invalidate_mailbox_cache(account.email)

            return JsonResponse({"success": True, "processed": success_count, "action": action})
        except Exception as e:
            logger.error(f"[Mailbox] Ошибка выполнения действия {action}: {e}")
            return JsonResponse({"success": False, "error": str(e)}, status=500)


class MailboxContactsAPIView(LoginRequiredMixin, View):
    """API эндпоинт для быстрого поиска контактов (автодополнение адресатов письма).

    Осуществляет поиск по:
    1. Отдельно подключенным и корпоративным почтовым ящикам (`Mailbox`);
    2. Базе активных сотрудников компании (`DataBaseUser` и `MailAccount`);
    3. Персональной адресной книге пользователя (`MailContact`).
    """

    def get(self, request):
        """Возвращает JSON-список подходящих контактов с дедупликацией по email.

        Args:
            request (HttpRequest): Объект HTTP-запроса, содержащий query-параметр 'q'.

        Returns:
            JsonResponse: JSON-ответ со словарем `{'results': [...]}`.
        """
        from django.db.models import Q
        from mailbox_app.models import Mailbox, MailContact

        q = request.GET.get("q", "").strip()
        results = []
        seen_emails = set()
        q_variants = list(dict.fromkeys([q, q.lower(), q.upper(), q.capitalize(), q.title()])) if q else []

        # 1. Поиск по отдельно подключенным и корпоративным почтовым ящикам (Mailbox)
        mailboxes_qs = Mailbox.objects.filter(is_active=True)
        if q:
            mb_filter = Q()
            for v in q_variants:
                mb_filter |= (
                        Q(name__icontains=v)
                        | Q(email__icontains=v)
                        | Q(display_name__icontains=v)
                        | Q(description__icontains=v)
                )
            mailboxes_qs = mailboxes_qs.filter(mb_filter)

        for mb in mailboxes_qs[:25]:
            mb_email = (mb.email or "").strip()
            if not mb_email or mb_email.lower() in seen_emails:
                continue

            seen_emails.add(mb_email.lower())
            mb_name = (mb.name or mb.display_name or mb_email).strip()
            job_desc = "Корпоративный ящик"
            if mb.description:
                job_desc = f"Ящик: {mb.description[:35]}"

            results.append({
                "id": mb_email,
                "email": mb_email,
                "name": mb_name,
                "job": job_desc,
                "text": f"{mb_name} <{mb_email}>" if mb_name else mb_email,
            })

        # 2. Поиск по сотрудникам компании и их персональным почтовым ящикам
        users_qs = DataBaseUser.objects.filter(is_active=True).select_related(
            "user_work_profile", "user_work_profile__job", "mail_account"
        )
        if q:
            user_filter = Q()
            for v in q_variants:
                user_filter |= (
                        Q(last_name__icontains=v)
                        | Q(first_name__icontains=v)
                        | Q(surname__icontains=v)
                        | Q(email__icontains=v)
                        | Q(username__icontains=v)
                        | Q(mail_account__email__icontains=v)
                        | Q(mail_account__display_name__icontains=v)
                )
            users_qs = users_qs.filter(user_filter)

        for u in users_qs[:35]:
            user_email = (u.email or "").strip()
            if not user_email and hasattr(u, "mail_account") and u.mail_account and u.mail_account.email:
                user_email = u.mail_account.email.strip()
            if not user_email and "@" in u.username:
                user_email = u.username.strip()
            if not user_email or user_email.lower() in seen_emails:
                continue

            full_name = f"{u.last_name} {u.first_name} {u.surname or ''}".strip()
            job_title = (
                u.user_work_profile.job.name
                if hasattr(u, "user_work_profile") and u.user_work_profile and u.user_work_profile.job
                else "Сотрудник"
            )

            seen_emails.add(user_email.lower())
            results.append({
                "id": user_email,
                "email": user_email,
                "name": full_name or u.username,
                "job": job_title,
                "text": f"{full_name} <{user_email}>" if full_name else user_email,
            })

        # 3. Поиск по персональной адресной книге (MailContact)
        if request.user.is_authenticated:
            contacts_qs = MailContact.objects.filter(user=request.user)
            if q:
                contact_filter = Q()
                for v in q_variants:
                    contact_filter |= (
                            Q(name__icontains=v) | Q(email__icontains=v)
                    )
                contacts_qs = contacts_qs.filter(contact_filter)

            for c in contacts_qs[:30]:
                c_email = (c.email or "").strip()
                if not c_email or c_email.lower() in seen_emails:
                    continue

                seen_emails.add(c_email.lower())
                results.append({
                    "id": c_email,
                    "email": c_email,
                    "name": c.name or c_email,
                    "job": "Адресная книга",
                    "text": f"{c.name} <{c_email}>" if c.name else c_email,
                })

        return JsonResponse({"results": results})


class MailboxDownloadAttachmentsZipView(MailboxBaseMixin, View):
    """Скачивание всех вложений письма единым ZIP-архивом с оригинальными именами файлов."""

    def get(self, request, folder: str, uid: int):
        """Формирует и отдает ZIP-архив всех вложений сообщения.

        Args:
            request (HttpRequest): Объект HTTP-запроса.
            folder (str): Имя папки IMAP.
            uid (int): Уникальный номер сообщения в папке.

        Returns:
            HttpResponse: Поток бинарных данных архива или редирект с ошибкой.
        """
        account = self.get_account()
        try:
            with self.get_imap_service(account) as imap_svc:
                msg_data = imap_svc.get_message_detail(folder, int(uid))
                if not msg_data or not msg_data.get("attachments"):
                    messages.warning(request, "В данном сообщении отсутствуют прикрепленные файлы.")
                    return redirect("mailbox_app:email_detail", folder=folder, uid=uid)

                attachments = msg_data["attachments"]
                buffer = io.BytesIO()
                files_added = 0

                with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
                    used_filenames = set()
                    for att in attachments:
                        part_idx = att.get("part_index")
                        raw_name = att.get("filename") or (
                            f"attachment_{part_idx}" if part_idx is not None else "attachment"
                        )
                        data = None

                        if part_idx is not None:
                            att_result = imap_svc.download_attachment(folder, int(uid), int(part_idx))
                            if att_result:
                                fname_from_part, _, payload_bytes = att_result
                                data = payload_bytes
                                if fname_from_part:
                                    raw_name = fname_from_part
                        elif att.get("data"):
                            raw_data = att.get("data")
                            if isinstance(raw_data, tuple) and len(raw_data) >= 3:
                                raw_name = raw_data[0] or raw_name
                                data = raw_data[2]
                            elif isinstance(raw_data, (bytes, bytearray)):
                                data = raw_data

                        if not data:
                            continue

                        # Предотвращение коллизий одинаковых имен
                        filename = raw_name
                        counter = 1
                        while filename in used_filenames:
                            name_part, ext_part = os.path.splitext(raw_name)
                            filename = f"{name_part}_{counter}{ext_part}"
                            counter += 1
                        used_filenames.add(filename)

                        zinfo = zipfile.ZipInfo(filename)
                        zinfo.date_time = datetime.now().timetuple()[:6]
                        zinfo.compress_type = zipfile.ZIP_DEFLATED
                        zip_file.writestr(zinfo, data)
                        files_added += 1

                if files_added == 0:
                    messages.warning(request, "Не удалось извлечь файлы вложений из сообщения.")
                    return redirect("mailbox_app:email_detail", folder=folder, uid=uid)

                buffer.seek(0)
                subj_clean = re.sub(r'[\\/*?:"<>|]', "", msg_data.get("subject", "письмо") or "письмо").strip()
                if not subj_clean:
                    subj_clean = "письмо"
                zip_filename = f"Вложения_{subj_clean[:35]}_UID{uid}.zip"
                safe_encoded = quote(zip_filename)
                ascii_fallback = f"attachments_UID{uid}.zip"

                response = HttpResponse(buffer.getvalue(), content_type="application/zip")
                response[
                    "Content-Disposition"] = f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{safe_encoded}'
                return response
        except Exception as e:
            logger.error(f"[Mailbox] Ошибка упаковки вложений в ZIP для UID {uid}: {e}", exc_info=True)
            messages.error(request, f"Не удалось сформировать архив вложений: {e}")
            return redirect("mailbox_app:email_detail", folder=folder, uid=uid)


class MailboxContactsListView(HtmxResponseMixin, MailboxBaseMixin, ListView):
    """Представление реестра персональной адресной книги сотрудника."""

    template_name = "mailbox_app/contacts_list.html"
    partial_template_name = "mailbox_app/partials/_contacts_list_content.html"
    context_object_name = "contacts"
    paginate_by = 30

    def get_queryset(self):
        """Возвращает контакты пользователя с фильтрацией по поисковому запросу.

        Returns:
            QuerySet: Список объектов MailContact.
        """
        qs = MailContact.objects.filter(user=self.request.user).order_by("name", "email")
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(email__icontains=q))
        return qs

    def get_context_data(self, **kwargs):
        """Формирует контекст данных адресной книги с формой и поиском."""
        context = super().get_context_data(**kwargs)
        context.update({
            "title": "КОРПОРАТИВНАЯ ПОЧТА — АДРЕСНАЯ КНИГА",
            "breadcrumbs": [
                {"name": "Корпоративная почта", "url": reverse("mailbox_app:folder", kwargs={"folder": "INBOX"})},
                {"name": "Адресная книга"},
            ],
            "current_folder": "contacts",
            "contact_form": MailContactForm(),
            "search_query": self.request.GET.get("q", "").strip(),
        })
        return context


class MailboxContactCreateOrUpdateView(MailboxBaseMixin, View):
    """AJAX и стандартный обработчик создания/обновления контакта в адресной книге."""

    def post(self, request):
        """Сохраняет контакт пользователя.

        Returns:
            JsonResponse | HttpResponseRedirect: Результат сохранения.
        """
        try:
            data = json.loads(request.body)
        except Exception:
            data = request.POST

        name = (data.get("name") or "").strip()
        email_addr = (data.get("email") or "").strip().lower()

        if not email_addr:
            if request.headers.get("x-requested-with") == "XMLHttpRequest" or "application/json" in request.headers.get(
                    "Content-Type", ""):
                return JsonResponse({"success": False, "error": "Email адрес обязателен для заполнения"}, status=400)
            messages.error(request, "Email адрес обязателен для заполнения.")
            return redirect("mailbox_app:contacts_list")

        contact, created = MailContact.objects.update_or_create(
            user=request.user,
            email=email_addr,
            defaults={
                "name": name or email_addr.split("@")[0],
                "source": "manual",
            },
        )

        if request.headers.get("x-requested-with") == "XMLHttpRequest" or "application/json" in request.headers.get(
                "Content-Type", ""):
            return JsonResponse({
                "success": True,
                "created": created,
                "contact": {"id": contact.id, "name": contact.name, "email": contact.email},
            })

        msg_text = f"Контакт «{contact.name}» успешно сохранен!"
        messages.success(request, msg_text)
        if is_htmx_request(request):
            return htmx_redirect(reverse("mailbox_app:contacts_list"))
        return redirect("mailbox_app:contacts_list")


class MailboxContactDeleteView(MailboxBaseMixin, View):
    """Удаление контакта из адресной книги."""

    def post(self, request, pk: int):
        """Удаляет контакт текущего пользователя."""
        contact = get_object_or_404(MailContact, pk=pk, user=request.user)
        contact_name = contact.name or contact.email
        contact.delete()
        messages.success(request, f"Контакт «{contact_name}» успешно удален из адресной книги.")
        if is_htmx_request(request):
            return htmx_redirect(reverse("mailbox_app:contacts_list"))
        return redirect("mailbox_app:contacts_list")


class MailboxTemplatesAPIView(MailboxBaseMixin, View):
    """API для получения, создания и удаления шаблонов ответов / писем."""

    def get(self, request):
        """Возвращает доступные пользователю шаблоны (корпоративные и персональные)."""
        templates = list(
            MailTemplate.objects.filter(
                Q(is_global=True) | Q(user=request.user)
            ).values("id", "name", "subject", "body_html", "is_global")
        )
        return JsonResponse({"success": True, "templates": templates})

    def post(self, request):
        """Создает новый шаблон письма."""
        try:
            data = json.loads(request.body)
        except Exception:
            data = request.POST

        name = (data.get("name") or "").strip()
        subject = (data.get("subject") or "").strip()
        body_html = (data.get("body_html") or "").strip()
        is_global = bool(data.get("is_global", False))

        # Сделать общекорпоративным разрешено только администраторам почты
        if is_global and not is_mailbox_admin(request.user):
            is_global = False

        if not name or not body_html:
            return JsonResponse({"success": False, "error": "Название и текст шаблона обязательны"}, status=400)

        tmpl = MailTemplate.objects.create(
            name=name,
            subject=subject,
            body_html=body_html,
            is_global=is_global,
            user=request.user if not is_global else None,
        )
        return JsonResponse({
            "success": True,
            "template": {
                "id": tmpl.id,
                "name": tmpl.name,
                "subject": tmpl.subject,
                "body_html": tmpl.body_html,
                "is_global": tmpl.is_global,
            },
        })

    def delete(self, request, pk: int):
        """Удаляет шаблон (только свой либо любой для администратора почты)."""
        qs = MailTemplate.objects.filter(pk=pk)
        if not is_mailbox_admin(request.user):
            qs = qs.filter(user=request.user)

        tmpl = qs.first()
        if not tmpl:
            return JsonResponse({"success": False, "error": "Шаблон не найден или нет прав на удаление"}, status=404)

        tmpl.delete()
        return JsonResponse({"success": True})


class MailboxPrintLetterheadView(MailboxBaseMixin, TemplateView):
    """Представление официального типографского бланка электронного письма для архива и печати."""

    template_name = "mailbox_app/print_letterhead.html"

    def get_context_data(self, **kwargs):
        """Загружает данные письма и настройки бланка печати."""
        context = super().get_context_data(**kwargs)
        account = self.get_account()
        folder_name = self.kwargs.get("folder", "INBOX")
        uid = int(self.kwargs.get("uid"))

        email_data = None
        try:
            with self.get_imap_service(account) as imap_svc:
                email_data = imap_svc.get_message_detail(folder_name, uid)
        except Exception as e:
            logger.error(f"[Mailbox] Ошибка загрузки письма для печати UID {uid}: {e}")

        if not email_data:
            raise Http404("Письмо не найдено для печати.")

        print_settings = MailPrintSettings.get_settings()

        context.update({
            "email": email_data,
            "folder": folder_name,
            "folder_display": decode_imap_utf7(folder_name),
            "print_settings": print_settings,
            "print_timestamp": datetime.now(),
        })
        return context


class MailboxPrintSettingsAdminView(MailboxAdminAccessMixin, FormView):
    """Представление настройки официального бланка печати для администраторов почты."""

    template_name = "mailbox_app/admin/print_settings.html"
    form_class = MailPrintSettingsForm
    success_url = reverse_lazy("mailbox_app:admin_print_settings")

    def get_form_kwargs(self):
        """Передает инстанс настроек в форму."""
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = MailPrintSettings.get_settings()
        return kwargs

    def get_context_data(self, **kwargs):
        """Формирует контекст страницы настроек бланка."""
        context = super().get_context_data(**kwargs)
        context.update({
            "title": "НАСТРОЙКИ ПЕЧАТНОГО БЛАНКА ПОЧТЫ",
            "breadcrumbs": [
                {"name": "Корпоративная почта", "url": reverse("mailbox_app:folder", kwargs={"folder": "INBOX"})},
                {"name": "Управление ящиками", "url": reverse("mailbox_app:mailbox_admin_list")},
                {"name": "Настройки бланка печати"},
            ],
            "print_settings": MailPrintSettings.get_settings(),
        })
        return context

    def form_valid(self, form):
        """Сохраняет настройки бланка с фиксацией автора изменений."""
        instance = form.save(commit=False)
        instance.updated_by = self.request.user
        instance.save()
        messages.success(self.request, "Настройки официального печатного бланка успешно сохранены!")
        return super().form_valid(form)


class MailboxUnreadCountAPIView(MailboxBaseMixin, View):
    """Легковесный AJAX эндпоинт для проверки непрочитанных входящих писем и пуш-уведомлений."""

    def get(self, request):
        """Возвращает статус непрочитанных писем и данные последнего письма.

        Проверяет активный ящик пользователя (персональный MailAccount либо корпоративный Mailbox).
        При обнаружении изменений обновляет количество непрочитанных в кэше дерева папок.

        Args:
            request: Входящий HTTP-запрос.

        Returns:
            JsonResponse: Словарь с количеством непрочитанных, данными последнего письма и диагностикой.
        """
        account = self.get_account()
        if not account or not getattr(account, "email", None):
            return JsonResponse({
                "success": False,
                "unread_count": 0,
                "has_new": False,
                "error": "Почтовый ящик не настроен для вашей учетной записи (отсутствует адрес почты).",
            })

        password = account.get_password()
        if not password:
            return JsonResponse({
                "success": False,
                "unread_count": 0,
                "has_new": False,
                "mailbox_email": account.email,
                "mailbox_name": getattr(account, "name", account.email),
                "error": "Пароль почтового ящика не задан в профиле пользователя или настройках почты.",
            })

        email_clean = account.email.strip().lower()
        force_refresh = request.GET.get("force") in ("1", "true")
        cache_key = f"mailbox_unread_status_{email_clean}"

        if not force_refresh:
            cached_status = cache.get(cache_key)
            if cached_status is not None:
                return JsonResponse(cached_status)

        t_start = time.perf_counter()
        try:
            with self.get_imap_service(account) as imap_svc:
                # 1. Быстрая проверка количества UNSEEN через команду STATUS
                unseen_count = 0
                status_ok = False
                try:
                    status_res, status_data = imap_svc.client.status('INBOX', "(UNSEEN)")
                    if status_res != "OK":
                        status_res, status_data = imap_svc.client.status('"INBOX"', "(UNSEEN)")
                    if status_res == "OK" and status_data:
                        stat_line = status_data[0].decode("latin-1", errors="ignore")
                        m = re.search(r"UNSEEN\s+(\d+)", stat_line)
                        if m:
                            unseen_count = int(m.group(1))
                            status_ok = True
                except Exception as status_ex:
                    logger.debug(f"[Mailbox] Ошибка команды STATUS INBOX: {status_ex}")

                # 1b. Fallback через SELECT + SEARCH UNSEEN при сбое STATUS
                if not status_ok:
                    imap_svc.client.select('INBOX', readonly=True)
                    s_status, s_data = imap_svc.client.search(None, "UNSEEN")
                    if s_status == "OK" and s_data and s_data[0]:
                        unseen_count = len([u for u in s_data[0].split() if u])

                latest_mail = None
                if unseen_count > 0:
                    # 2. Если есть непрочитанные, извлекаем заголовок последнего письма
                    imap_svc.client.select('INBOX', readonly=True)
                    s_status, s_data = imap_svc.client.search(None, "UNSEEN")
                    if s_status == "OK" and s_data and s_data[0]:
                        uids = [u for u in s_data[0].split() if u]
                        if uids:
                            last_num = uids[-1]
                            f_status, f_data = imap_svc.client.fetch(
                                last_num, "(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])"
                            )
                            if f_status == "OK" and f_data:
                                raw_uid = None
                                raw_hdr = b""
                                for item in f_data:
                                    if isinstance(item, tuple):
                                        raw_hdr = item[1]
                                        m_uid = re.search(rb"UID\s+(\d+)", item[0])
                                        if m_uid:
                                            raw_uid = int(m_uid.group(1))

                                msg_obj = email.message_from_bytes(raw_hdr)
                                from_val = decode_str(msg_obj.get("From", ""))
                                from_name, from_email = parseaddr(from_val)
                                from_name = from_name or from_email or "Новый отправитель"
                                subj_val = decode_str(msg_obj.get("Subject", "Без темы"))

                                mailbox_param = self.get_mailbox_context().get("mailbox_query_param", "")
                                detail_url = (
                                    reverse("mailbox_app:email_detail", kwargs={"folder": "INBOX", "uid": raw_uid})
                                    if raw_uid
                                    else reverse("mailbox_app:index")
                                )
                                if mailbox_param and "?" not in detail_url:
                                    detail_url += "?" + mailbox_param.lstrip("&")

                                latest_mail = {
                                    "uid": raw_uid,
                                    "from_name": from_name,
                                    "from_email": from_email,
                                    "subject": subj_val,
                                    "url": detail_url,
                                }

                # 3. Синхронизируем счетчик и гарантированно инвалидируем кэш писем при любых новых поступлениях
                snapshot_key = f"mailbox_last_unread_snapshot_{email_clean}"
                prev_snapshot = cache.get(snapshot_key) or {}
                prev_unseen = prev_snapshot.get("unseen", 0)
                prev_latest_uid = prev_snapshot.get("uid")

                curr_latest_uid = latest_mail.get("uid") if latest_mail else None
                has_new_incoming = (
                        (unseen_count > prev_unseen)
                        or (curr_latest_uid and curr_latest_uid != prev_latest_uid)
                        or (unseen_count > 0 and not prev_snapshot)
                        or force_refresh
                )

                if has_new_incoming:
                    logger.info(
                        f"[Mailbox API] Обнаружено новое входящее письмо для {email_clean} "
                        f"(unseen: {prev_unseen} -> {unseen_count}, UID: {curr_latest_uid}). Сброс кэша."
                    )
                    invalidate_mailbox_cache(email_clean)

                cache.set(
                    snapshot_key,
                    {"unseen": unseen_count, "uid": curr_latest_uid},
                    timeout=86400,
                )

                cache_key_folders = f"mailbox_folders_{email_clean}"
                cached_folders = cache.get(cache_key_folders)
                if cached_folders and isinstance(cached_folders, list):
                    folder_updated = False
                    for f in cached_folders:
                        if (f.get("type") == "inbox" and f.get("level") == 0) or f.get("raw_name",
                                                                                       "").upper() == "INBOX":
                            if f.get("unseen") != unseen_count:
                                f["unseen"] = unseen_count
                                folder_updated = True
                            break
                    if folder_updated:
                        cache.set(cache_key_folders, cached_folders, timeout=1800)

                elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
                res_data = {
                    "success": True,
                    "unread_count": unseen_count,
                    "has_new": unseen_count > 0,
                    "latest": latest_mail,
                    "mailbox_email": account.email,
                    "mailbox_name": getattr(account, "name", account.email),
                    "response_time_ms": elapsed_ms,
                }
                cache.set(cache_key, res_data, timeout=20)
                return JsonResponse(res_data)
        except Exception as e:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
            logger.warning(f"[Mailbox] Ошибка проверки непрочитанных писем для {request.user}: {e}")
            return JsonResponse({
                "success": False,
                "unread_count": 0,
                "has_new": False,
                "error": f"Ошибка IMAP: {e}",
                "mailbox_email": getattr(account, "email", ""),
                "mailbox_name": getattr(account, "name", ""),
                "response_time_ms": elapsed_ms,
            })


class MailboxSettingsView(HtmxResponseMixin, MailboxBaseMixin, FormView):
    """Представление для редактирования настроек почты и подписи пользователя.

    Поддерживает двухрежимный рендеринг: при HTMX-запросах возвращает частичный
    шаблон `_settings_content.html` для бесшовной подмены в `#mailboxMainContent`,
    а при прямом заходе — полную страницу `settings.html`.

    Attributes:
        template_name (str): Путь к полному шаблону страницы.
        partial_template_name (str): Путь к HTMX-фрагменту настроек.
        form_class (Type[MailAccountSettingsForm]): Класс формы настроек аккаунта.
    """

    template_name = "mailbox_app/settings.html"
    partial_template_name = "mailbox_app/partials/_settings_content.html"
    form_class = MailAccountSettingsForm

    def get_form_kwargs(self) -> Dict[str, Any]:
        """Передает текущий инстанс MailAccount и права администратора почты в форму.

        Returns:
            Dict[str, Any]: Словарь аргументов для инициализации формы.
        """
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = self.get_account()
        kwargs["is_superuser"] = is_mailbox_admin(self.request.user)
        return kwargs

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        """Формирует контекст данных для страницы настроек почты.

        Args:
            **kwargs (Any): Дополнительные аргументы контекста.

        Returns:
            Dict[str, Any]: Контекст шаблона с учетной записью и списком папок.
        """
        context = super().get_context_data(**kwargs)
        account = self.get_account()
        folders = []
        try:
            with self.get_imap_service(account) as imap_svc:
                folders = imap_svc.get_folders()
        except Exception as e:
            logger.debug(f"[Mailbox] Ошибка загрузки папок в настройках: {e}")

        context.update({
            "title": "КОРПОРАТИВНАЯ ПОЧТА",
            "breadcrumbs": [
                {"name": "Корпоративная почта", "url": reverse("mailbox_app:folder", kwargs={"folder": "INBOX"})},
                {"name": "Настройки"},
            ],
            "account": account,
            "folders": folders,
            "current_folder": "settings",
        })
        return context

    def form_valid(self, form: MailAccountSettingsForm) -> HttpResponse:
        """Сохраняет обновленные настройки почты.

        Args:
            form (MailAccountSettingsForm): Валидированная форма настроек.

        Returns:
            HttpResponse: Редирект на страницу настроек с уведомлением (поддерживает HTMX-редирект).
        """
        form.save()
        invalidate_mailbox_cache(self.get_account().email)
        messages.success(self.request, "Настройки почтового ящика успешно сохранены!")
        target_url = reverse("mailbox_app:settings")
        if is_htmx_request(self.request):
            return htmx_redirect(target_url)
        return redirect("mailbox_app:settings")


class MailboxDiagnosticView(MailboxAdminAccessMixin, TemplateView):
    """Представление для детального пошагового профилирования и диагностики почтового сервера.

    Доступно исключительно суперадминистраторам и участникам группы «Администраторы почты».
    """

    template_name = "mailbox_app/diagnostic.html"

    def handle_no_permission(self):
        """Обрабатывает отказ в доступе к диагностике."""
        messages.error(
            self.request,
            "У вас нет прав для доступа к диагностике почтового сервера. Доступ разрешен только Администраторам почты.",
        )
        return redirect("mailbox_app:index")

    def get_context_data(self, **kwargs):
        """Выполняет серию пошаговых тестов скорости сетевого взаимодействия и команд Kerio Connect.

        Returns:
            dict: Контекст шаблона с хронометражем операций и JSON-отчетом.
        """
        context = super().get_context_data(**kwargs)
        account = self.get_account()
        email_addr = account.email if account else ""
        password = account.get_password() if account else ""
        host = account.imap_host if account else "192.168.10.242"
        port = account.imap_port if account else 993
        use_ssl = account.imap_use_ssl if account else True

        steps = []
        error_message = None

        def record(step_name: str, duration_ms: float, details: str = "", status: str = "OK"):
            steps.append({
                "step": step_name,
                "ms": round(duration_ms, 2),
                "details": details,
                "status": status,
            })

        total_start = time.perf_counter()

        if not email_addr or not password:
            error_message = "Почтовый аккаунт или пароль не настроены для текущего пользователя."
        else:
            # 1. DNS Resolution
            t0 = time.perf_counter()
            ip_address = host
            try:
                ip_address = socket.gethostbyname(host)
                dns_ms = (time.perf_counter() - t0) * 1000
                record("1. DNS Resolution (Резолв хоста)", dns_ms, f"IP: {ip_address}")
            except Exception as e:
                dns_ms = (time.perf_counter() - t0) * 1000
                record("1. DNS Resolution (Резолв хоста)", dns_ms, f"Ошибка: {e}", status="ERR")

            # 2. TCP Socket Connect
            t0 = time.perf_counter()
            sock = None
            try:
                sock = socket.create_connection((host, port), timeout=5)
                tcp_ms = (time.perf_counter() - t0) * 1000
                record("2. TCP Socket Connect (Сетевой пинг/коннект)", tcp_ms, f"Подключено к {ip_address}:{port}")
            except Exception as e:
                tcp_ms = (time.perf_counter() - t0) * 1000
                record("2. TCP Socket Connect (Сетевой пинг/коннект)", tcp_ms, f"Ошибка TCP: {e}", status="ERR")
                error_message = f"Не удалось установить TCP-соединение с {host}:{port}: {e}"
            finally:
                if sock:
                    sock.close()

            # 2.1 Тест порта 143 (Plain IMAP в локальной сети)
            try:
                t0 = time.perf_counter()
                p_sock = socket.create_connection((host, 143), timeout=3)
                p_conn_ms = (time.perf_counter() - t0) * 1000
                t0 = time.perf_counter()
                p_banner = p_sock.recv(1024).decode("latin-1", errors="ignore").strip()
                p_banner_ms = (time.perf_counter() - t0) * 1000
                p_sock.close()
                record("2.1 Тест порта 143 (Plain IMAP)", p_conn_ms + p_banner_ms,
                       f"Коннект: {p_conn_ms:.1f}мс, Баннер: {p_banner_ms:.1f}мс ({p_banner[:40]})")
            except Exception as e:
                record("2.1 Тест порта 143 (Plain IMAP)", 0.0, f"Порт 143 закрыт или недоступен ({e})", status="INFO")

            # 3. IMAP Connect + SSL Handshake
            if not error_message:
                ssl_ctx = ssl.create_default_context()
                if host.strip().replace(".", "").isdigit():
                    ssl_ctx.check_hostname = False
                    ssl_ctx.verify_mode = ssl.CERT_NONE

                # 3a. Замер чистого SSL Handshake
                try:
                    t0 = time.perf_counter()
                    raw_s = socket.create_connection((host, port), timeout=5)
                    ssl_s = ssl_ctx.wrap_socket(raw_s, server_hostname=None if host.strip().replace(".",
                                                                                                    "").isdigit() else host)
                    pure_ssl_ms = (time.perf_counter() - t0) * 1000

                    # 3b. Ожидание приветственного баннера от сервера
                    t0 = time.perf_counter()
                    server_banner = ssl_s.recv(1024).decode("latin-1", errors="ignore").strip()
                    banner_ms = (time.perf_counter() - t0) * 1000
                    ssl_s.close()

                    record("3a. Чистый SSL Handshake (TLS crypto)", pure_ssl_ms,
                           f"Шифр: {ssl_s.cipher()[0] if hasattr(ssl_s, 'cipher') else 'TLS'}")
                    record("3b. Ожидание баннера сервера (Reverse DNS/Kerio)", banner_ms,
                           f"Баннер: {server_banner[:60]}")
                except Exception as e:
                    record("3a. Проверка сокета SSL", 0.0, f"Ошибка: {e}", status="WARN")

                client = None
                t0 = time.perf_counter()
                try:
                    if use_ssl:
                        client = imaplib.IMAP4_SSL(host, port, ssl_context=ssl_ctx)
                    else:
                        client = imaplib.IMAP4(host, port)
                    ssl_ms = (time.perf_counter() - t0) * 1000
                    cipher_info = ""
                    if use_ssl and hasattr(client, "ssl") and client.ssl:
                        cipher_info = f"Cipher: {client.ssl.cipher()[0]}, TLS: {client.ssl.version()}"
                    record("3. Полная инициализация IMAP4_SSL", ssl_ms, cipher_info)
                except Exception as e:
                    ssl_ms = (time.perf_counter() - t0) * 1000
                    record("3. Полная инициализация IMAP4_SSL", ssl_ms, f"Ошибка SSL: {e}", status="ERR")
                    error_message = f"Ошибка SSL-рукопожатия: {e}"

                # 4. IMAP Login
                if client and not error_message:
                    t0 = time.perf_counter()
                    try:
                        login_status, login_res = client.login(email_addr, password)
                        login_ms = (time.perf_counter() - t0) * 1000
                        record("4. IMAP Login (Авторизация)", login_ms, f"Ответ сервера: {login_status}")
                    except Exception as e:
                        login_ms = (time.perf_counter() - t0) * 1000
                        record("4. IMAP Login (Авторизация)", login_ms, f"Ошибка входа: {e}", status="ERR")
                        error_message = f"Ошибка авторизации IMAP: {e}"

                # 5. IMAP Capability
                if client and not error_message:
                    try:
                        caps_status, caps_data = client.capability()
                        caps_str = caps_data[0].decode("latin-1") if caps_data and caps_data[0] else ""
                        record("5. IMAP CAPABILITY (Возможности сервера)", 0.1, f"EXT: {caps_str[:60]}...")
                    except Exception:
                        pass

                # 6. IMAP LIST Folders
                folder_count = 0
                if client and not error_message:
                    t0 = time.perf_counter()
                    try:
                        status, folder_list = client.list()
                        list_ms = (time.perf_counter() - t0) * 1000
                        if folder_list:
                            folder_count = len([f for f in folder_list if f])
                        record("6. IMAP LIST (Получение списка папок)", list_ms, f"Папок: {folder_count}")
                    except Exception as e:
                        list_ms = (time.perf_counter() - t0) * 1000
                        record("6. IMAP LIST (Получение списка папок)", list_ms, f"Ошибка: {e}", status="ERR")

                # 7. IMAP SELECT INBOX
                inbox_msgs = 0
                if client and not error_message:
                    t0 = time.perf_counter()
                    try:
                        status, select_data = client.select('"INBOX"', readonly=True)
                        select_ms = (time.perf_counter() - t0) * 1000
                        if select_data and select_data[0]:
                            inbox_msgs = int(select_data[0].decode("ascii", errors="ignore") or 0)
                        record("7. IMAP SELECT 'INBOX' (Открытие папки)", select_ms, f"Сообщений в INBOX: {inbox_msgs}")
                    except Exception as e:
                        select_ms = (time.perf_counter() - t0) * 1000
                        record("7. IMAP SELECT 'INBOX' (Открытие папки)", select_ms, f"Ошибка: {e}", status="ERR")

                # 8. IMAP UID SEARCH ALL
                uids = []
                if client and not error_message:
                    t0 = time.perf_counter()
                    try:
                        status, search_data = client.uid("search", None, "ALL")
                        search_ms = (time.perf_counter() - t0) * 1000
                        if search_data and search_data[0]:
                            uids = [u for u in search_data[0].split() if u and u != b"0"]
                        record("8. IMAP UID SEARCH ALL (Поиск всех UIDs)", search_ms, f"Всего писем: {len(uids)}")
                    except Exception as e:
                        search_ms = (time.perf_counter() - t0) * 1000
                        record("8. IMAP UID SEARCH ALL (Поиск всех UIDs)", search_ms, f"Ошибка: {e}", status="ERR")

                # 8b. IMAP UID SORT (REVERSE DATE)
                sorted_uids = []
                if client and not error_message:
                    t0 = time.perf_counter()
                    try:
                        status, sort_data = client.uid("sort", "(REVERSE DATE)", "UTF-8", "ALL")
                        sort_ms = (time.perf_counter() - t0) * 1000
                        if sort_data and sort_data[0]:
                            sorted_uids = [u for u in sort_data[0].split() if u and u != b"0"]
                        record("8b. IMAP UID SORT (REVERSE DATE)", sort_ms,
                               f"Отсортировано по реальной дате: {len(sorted_uids)}")
                    except Exception as e:
                        sort_ms = (time.perf_counter() - t0) * 1000
                        record("8b. IMAP UID SORT (REVERSE DATE)", sort_ms, f"Ошибка/Fallback: {e}", status="WARN")

                # 9. IMAP UID SEARCH UNSEEN
                unseen_uids = []
                if client and not error_message:
                    t0 = time.perf_counter()
                    try:
                        status, unseen_data = client.uid("search", None, "UNSEEN")
                        unseen_ms = (time.perf_counter() - t0) * 1000
                        if unseen_data and unseen_data[0]:
                            unseen_uids = [u for u in unseen_data[0].split() if u and u != b"0"]
                        record("9. IMAP UID SEARCH UNSEEN (Непрочитанные)", unseen_ms,
                               f"Непрочитанных: {len(unseen_uids)}")
                    except Exception as e:
                        unseen_ms = (time.perf_counter() - t0) * 1000
                        record("9. IMAP UID SEARCH UNSEEN (Непрочитанные)", unseen_ms, f"Ошибка: {e}", status="ERR")

                # 10. IMAP Batch FETCH 25
                batch_uids = uids[-25:] if len(uids) >= 25 else uids
                batch_bytes = 0
                fetch_data = None
                if client and not error_message and batch_uids:
                    batch_uids_rev = list(reversed(batch_uids))
                    uids_seq = ",".join(u.decode("ascii") if isinstance(u, bytes) else str(u) for u in batch_uids_rev)
                    t0 = time.perf_counter()
                    try:
                        status, fetch_data = client.uid(
                            "fetch",
                            uids_seq,
                            "(FLAGS INTERNALDATE RFC822.SIZE BODY.PEEK[HEADER.FIELDS (SUBJECT FROM TO DATE MESSAGE-ID CONTENT-TYPE)])"
                        )
                        fetch_ms = (time.perf_counter() - t0) * 1000
                        if fetch_data:
                            for item in fetch_data:
                                if isinstance(item, tuple) and len(item) > 1 and isinstance(item[1], bytes):
                                    batch_bytes += len(item[1])
                        record("10. IMAP Batch FETCH (25 заголовков)", fetch_ms,
                               f"Объем данных: {batch_bytes / 1024:.1f} KB")
                    except Exception as e:
                        fetch_ms = (time.perf_counter() - t0) * 1000
                        record("10. IMAP Batch FETCH (25 заголовков)", fetch_ms, f"Ошибка FETCH: {e}", status="ERR")

                # 11. Python Parsing of 25 headers
                if fetch_data:
                    t0 = time.perf_counter()
                    parsed_count = 0
                    for item in fetch_data:
                        if isinstance(item, tuple) and len(item) > 1 and isinstance(item[1], bytes):
                            msg = email.message_from_bytes(item[1])
                            _subj = msg.get("Subject") or ""
                            _fn, _fe = parseaddr(msg.get("From") or "")
                            parsed_count += 1
                    parse_ms = (time.perf_counter() - t0) * 1000
                    record("11. Python Parsing (Парсинг 25 писем)", parse_ms, f"Обработано сообщений: {parsed_count}")

                # 12. IMAP Logout
                if client:
                    t0 = time.perf_counter()
                    try:
                        client.logout()
                        logout_ms = (time.perf_counter() - t0) * 1000
                        record("12. IMAP Logout / Закрытие сессии", logout_ms, "Соединение корректно закрыто")
                    except Exception:
                        pass

        total_time_ms = (time.perf_counter() - total_start) * 1000

        diag_report = {
            "target": f"{host}:{port}",
            "ssl": use_ssl,
            "account": email_addr,
            "total_ms": round(total_time_ms, 2),
            "steps": steps,
            "error": error_message,
        }
        json_report_str = json.dumps(diag_report, ensure_ascii=False, indent=2)

        context.update({
            "email_addr": email_addr,
            "host": host,
            "port": port,
            "use_ssl": use_ssl,
            "has_password": bool(password),
            "mailbox_type": "Корпоративный (общий)" if (account and hasattr(account, "is_active")) else "Персональный",
            "account_name": getattr(account, "name", account.email) if account else "",
            "steps": steps,
            "total_time_ms": total_time_ms,
            "total_time_sec": total_time_ms / 1000.0,
            "error_message": error_message,
            "json_report": json_report_str,
        })
        return context


class MailboxScheduledListView(HtmxResponseMixin, MailboxBaseMixin, ListView):
    """Представление для просмотра и управления письмами, запланированными к отправке."""

    template_name = "mailbox_app/scheduled_list.html"
    partial_template_name = "mailbox_app/partials/_scheduled_list_content.html"
    context_object_name = "scheduled_emails"
    paginate_by = 25

    def get_queryset(self):
        """Возвращает запланированные письма текущего пользователя с фильтрацией по статусу.

        Returns:
            QuerySet[ScheduledEmail]: Запланированные письма пользователя.
        """
        status_filter = self.request.GET.get("status", "")
        qs = (
            ScheduledEmail.objects.filter(user=self.request.user)
            .select_related("account")
            .prefetch_related("attachments")
        )
        if status_filter in dict(ScheduledEmail.STATUS_CHOICES):
            qs = qs.filter(status=status_filter)

        if status_filter in ("sent", "cancelled", "failed"):
            return qs.order_by("-scheduled_at")
        elif status_filter == "pending":
            return qs.order_by("scheduled_at")
        else:
            from django.db.models import Case, When, Value, IntegerField
            return qs.annotate(
                status_priority=Case(
                    When(status=ScheduledEmail.STATUS_PENDING, then=Value(1)),
                    When(status=ScheduledEmail.STATUS_PROCESSING, then=Value(2)),
                    default=Value(3),
                    output_field=IntegerField(),
                )
            ).order_by("status_priority", "scheduled_at", "-created_at")

    def get_context_data(self, **kwargs):
        """Формирует контекст шаблона для страницы запланированных писем.

        Returns:
            dict: Данные контекста шаблона.
        """
        context = super().get_context_data(**kwargs)
        account = self.get_account()
        folders = []
        if account:
            try:
                with self.get_imap_service(account) as imap_svc:
                    folders = imap_svc.get_folders()
            except Exception:
                pass

        status_filter = self.request.GET.get("status", "")
        counts = {
            "all": ScheduledEmail.objects.filter(user=self.request.user).count(),
            "pending": ScheduledEmail.objects.filter(
                user=self.request.user, status=ScheduledEmail.STATUS_PENDING
            ).count(),
            "sent": ScheduledEmail.objects.filter(
                user=self.request.user, status=ScheduledEmail.STATUS_SENT
            ).count(),
            "failed": ScheduledEmail.objects.filter(
                user=self.request.user, status=ScheduledEmail.STATUS_FAILED
            ).count(),
            "cancelled": ScheduledEmail.objects.filter(
                user=self.request.user, status=ScheduledEmail.STATUS_CANCELLED
            ).count(),
        }

        context.update({
            "title": "КОРПОРАТИВНАЯ ПОЧТА",
            "breadcrumbs": [
                {
                    "name": "Корпоративная почта",
                    "url": reverse("mailbox_app:folder", kwargs={"folder": "INBOX"}),
                },
                {"name": "Запланированные письма"},
            ],
            "account": account,
            "folders": folders,
            "current_folder": "scheduled",
            "current_folder_display": "Запланированные",
            "scheduled_count": self.get_scheduled_count(),
            "status_filter": status_filter,
            "status_counts": counts,
            "status_choices": ScheduledEmail.STATUS_CHOICES,
        })
        return context


class MailboxScheduledActionAPIView(MailboxBaseMixin, View):
    """AJAX API контроллер для управления отложенными письмами."""

    def post(self, request, *args, **kwargs):
        """Обрабатывает запросы на отмену, отправку сейчас или перенос письма.

        Args:
            request (HttpRequest): Запрос с параметрами действия.

        Returns:
            JsonResponse: Результат выполнения операции в формате JSON.
        """
        import json
        from django.http import JsonResponse
        from django.utils.dateparse import parse_datetime
        from mailbox_app.services.scheduled_mail_service import (
            cancel_scheduled_email,
            reschedule_email,
            send_single_scheduled_email,
        )

        try:
            if request.content_type == "application/json":
                data = json.loads(request.body.decode("utf-8"))
            else:
                data = request.POST

            action = data.get("action")
            email_id_raw = data.get("email_id")
            if not email_id_raw or not action:
                return JsonResponse(
                    {"success": False, "error": "Некорректные параметры запроса."},
                    status=400,
                )

            email_id = int(email_id_raw)

            if action == "cancel":
                cancel_scheduled_email(email_id, request.user)
                return JsonResponse(
                    {"success": True, "message": "Отправка письма успешно отменена."}
                )

            elif action == "send_now":
                from mailbox_app.tasks import send_scheduled_email_task

                try:
                    send_single_scheduled_email(email_id)
                    return JsonResponse(
                        {"success": True, "message": "Письмо успешно отправлено!"}
                    )
                except Exception as e:
                    logger.warning(
                        f"[Mailbox] Прямая отправка не удалась, ставим в Celery: {e}"
                    )
                    send_scheduled_email_task.delay(email_id)
                    return JsonResponse(
                        {"success": True, "message": "Письмо поставлено в очередь на отправку."}
                    )

            elif action == "reschedule":
                new_dt_raw = data.get("new_scheduled_at", "")
                if not new_dt_raw:
                    return JsonResponse(
                        {"success": False, "error": "Не указана новая дата отправки."},
                        status=400,
                    )
                new_dt = parse_datetime(new_dt_raw)
                if not new_dt:
                    return JsonResponse(
                        {"success": False, "error": "Неверный формат даты и времени."},
                        status=400,
                    )
                if timezone.is_naive(new_dt):
                    new_dt = timezone.make_aware(new_dt, timezone.get_current_timezone())
                reschedule_email(email_id, new_dt, request.user)
                return JsonResponse({
                    "success": True,
                    "message": f"Время отправки изменено на {new_dt:%d.%m.%Y %H:%M} (МСК).",
                })

            elif action == "delete":
                scheduled_email = ScheduledEmail.objects.get(id=email_id)
                if scheduled_email.user != request.user and not request.user.is_superuser:
                    return JsonResponse(
                        {"success": False, "error": "Доступ запрещен."},
                        status=403,
                    )
                if scheduled_email.status == ScheduledEmail.STATUS_PROCESSING:
                    return JsonResponse(
                        {"success": False, "error": "Нельзя удалить письмо в процессе отправки."},
                        status=400,
                    )
                scheduled_email.delete()
                return JsonResponse(
                    {"success": True, "message": "Запись успешно удалена."}
                )

            return JsonResponse(
                {"success": False, "error": f"Неизвестное действие '{action}'."},
                status=400,
            )

        except Exception as err:
            logger.error(f"[Mailbox] Ошибка в MailboxScheduledActionAPIView: {err}", exc_info=True)
            return JsonResponse({"success": False, "error": str(err)}, status=400)


class MailboxScheduledDetailView(HtmxResponseMixin, MailboxBaseMixin, DetailView):
    """Представление для детального просмотра параметров и содержимого отложенного письма."""

    model = ScheduledEmail
    template_name = "mailbox_app/scheduled_detail.html"
    partial_template_name = "mailbox_app/partials/_scheduled_detail_content.html"
    context_object_name = "scheduled_email"
    pk_url_kwarg = "pk"

    def get_queryset(self):
        """Ограничивает выборку только письмами текущего пользователя или администратора.

        Returns:
            QuerySet[ScheduledEmail]: Запрос отложенных писем с предзагрузкой связей.
        """
        qs = (
            ScheduledEmail.objects.select_related("account", "user")
            .prefetch_related("attachments")
        )
        if not self.request.user.is_superuser:
            qs = qs.filter(user=self.request.user)
        return qs

    def get_context_data(self, **kwargs):
        """Формирует контекст детального просмотра запланированного письма.

        Returns:
            dict: Словарь с данными для шаблона.
        """
        context = super().get_context_data(**kwargs)
        account = self.get_account()
        folders = []
        if account:
            try:
                with self.get_imap_service(account) as imap_svc:
                    folders = imap_svc.get_folders()
            except Exception:
                pass

        obj = self.get_object()
        context.update({
            "title": "КОРПОРАТИВНАЯ ПОЧТА",
            "breadcrumbs": [
                {
                    "name": "Корпоративная почта",
                    "url": reverse("mailbox_app:folder", kwargs={"folder": "INBOX"}),
                },
                {
                    "name": "Запланированные письма",
                    "url": reverse("mailbox_app:scheduled_list"),
                },
                {"name": obj.subject or "(Без темы)"},
            ],
            "account": account,
            "folders": folders,
            "current_folder": "scheduled",
            "current_folder_display": "Запланированные",
            "scheduled_count": self.get_scheduled_count(),
            "can_edit": obj.can_reschedule,
            "can_cancel": obj.can_cancel,
            "can_send_now": obj.can_send_now,
        })
        return context


class MailboxScheduledEditView(HtmxResponseMixin, MailboxBaseMixin, FormView):
    """Представление для редактирования параметров и текста запланированного письма."""

    form_class = ScheduledEmailEditForm
    template_name = "mailbox_app/scheduled_edit.html"
    partial_template_name = "mailbox_app/partials/_scheduled_edit_content.html"

    def dispatch(self, request, *args, **kwargs):
        """Проверяет права доступа и допустимость редактирования письма.

        Args:
            request (HttpRequest): Текущий HTTP-запрос.

        Returns:
            HttpResponse: Ответ сервера.
        """
        self.scheduled_email = self.get_scheduled_email()
        if not self.scheduled_email.can_reschedule:
            messages.warning(
                request,
                f"Письмо в статусе «{self.scheduled_email.get_status_display()}» нельзя редактировать.",
            )
            target_url = reverse("mailbox_app:scheduled_detail", kwargs={"pk": self.scheduled_email.id})
            if is_htmx_request(request):
                return htmx_redirect(target_url)
            return redirect("mailbox_app:scheduled_detail", pk=self.scheduled_email.id)
        return super().dispatch(request, *args, **kwargs)

    def get_scheduled_email(self) -> ScheduledEmail:
        """Получает объект запланированного письма с проверкой прав.

        Returns:
            ScheduledEmail: Экземпляр письма.

        Raises:
            Http404: Если письмо не найдено или нет прав доступа.
        """
        pk = self.kwargs.get("pk")
        from mailbox_app.services.scheduled_mail_service import get_scheduled_email_for_user

        try:
            return get_scheduled_email_for_user(pk, self.request.user)
        except Exception:
            raise Http404("Запланированное письмо не найдено.")

    def get_initial(self):
        """Заполняет начальные значения формы данными из существующего письма.

        Returns:
            dict: Начальные данные формы.
        """
        initial = super().get_initial()
        email_obj = self.scheduled_email
        initial.update({
            "to": email_obj.to_recipients,
            "cc": email_obj.cc_recipients,
            "bcc": email_obj.bcc_recipients,
            "subject": email_obj.subject,
            "body_html": email_obj.body_html,
            "scheduled_at": email_obj.scheduled_at,
            "send_mode": "scheduled",
        })
        return initial

    def get_context_data(self, **kwargs):
        """Формирует контекст шаблона редактирования отложенного письма.

        Returns:
            dict: Контекст шаблона.
        """
        context = super().get_context_data(**kwargs)
        account = self.get_account()
        folders = []
        if account:
            try:
                with self.get_imap_service(account) as imap_svc:
                    folders = imap_svc.get_folders()
            except Exception:
                pass

        context.update({
            "title": "КОРПОРАТИВНАЯ ПОЧТА",
            "breadcrumbs": [
                {
                    "name": "Корпоративная почта",
                    "url": reverse("mailbox_app:folder", kwargs={"folder": "INBOX"}),
                },
                {
                    "name": "Запланированные письма",
                    "url": reverse("mailbox_app:scheduled_list"),
                },
                {
                    "name": self.scheduled_email.subject or "(Без темы)",
                    "url": reverse("mailbox_app:scheduled_detail", kwargs={"pk": self.scheduled_email.id}),
                },
                {"name": "Редактирование"},
            ],
            "account": account,
            "folders": folders,
            "current_folder": "scheduled",
            "current_folder_display": "Запланированные",
            "scheduled_count": self.get_scheduled_count(),
            "scheduled_email": self.scheduled_email,
            "existing_attachments": self.scheduled_email.attachments.all(),
        })
        return context

    def form_valid(self, form):
        """Сохраняет обновленные данные запланированного письма или отправляет его немедленно.

        Args:
            form (ScheduledEmailEditForm): Валидированная форма.

        Returns:
            HttpResponse: Редирект на детальный просмотр или в реестр.
        """
        from mailbox_app.services.scheduled_mail_service import (
            send_single_scheduled_email,
            update_scheduled_email,
        )

        send_mode = form.cleaned_data.get("send_mode") or "scheduled"
        scheduled_at = form.cleaned_data.get("scheduled_at") or self.scheduled_email.scheduled_at
        new_files = self.request.FILES.getlist("attachments")

        # Проверяем, какие из старых вложений были отмечены для удаления
        delete_ids_raw = self.request.POST.getlist("delete_attachment_ids")
        delete_ids = [int(i) for i in delete_ids_raw if i.isdigit()]

        try:
            updated_email = update_scheduled_email(
                scheduled_email_id=self.scheduled_email.id,
                user=self.request.user,
                to_recipients=form.cleaned_data["to"],
                subject=form.cleaned_data.get("subject", "(Без темы)"),
                body_html=form.cleaned_data.get("body_html", ""),
                scheduled_at=scheduled_at,
                cc_recipients=form.cleaned_data.get("cc", ""),
                bcc_recipients=form.cleaned_data.get("bcc", ""),
                new_files=new_files,
                delete_attachment_ids=delete_ids,
            )

            # Если пользователь нажал "Отправить сейчас"
            if send_mode == "now":
                try:
                    send_single_scheduled_email(updated_email.id)
                    messages.success(self.request, "Письмо успешно отправлено адресатам!")
                    target_url = reverse("mailbox_app:scheduled_list")
                    if is_htmx_request(self.request):
                        return htmx_redirect(target_url)
                    return redirect("mailbox_app:scheduled_list")
                except Exception as e:
                    from mailbox_app.tasks import send_scheduled_email_task

                    logger.warning(f"[Mailbox] Ошибка немедленной отправки: {e}, ставим в очередь Celery")
                    send_scheduled_email_task.delay(updated_email.id)
                    messages.info(self.request, "Письмо сохранено и поставлено в очередь отправки Celery.")
                    target_url = reverse("mailbox_app:scheduled_detail", kwargs={"pk": updated_email.id})
                    if is_htmx_request(self.request):
                        return htmx_redirect(target_url)
                    return redirect("mailbox_app:scheduled_detail", pk=updated_email.id)

            messages.success(
                self.request,
                f"Запланированное письмо успешно обновлено! Отправка запланирована на {scheduled_at:%d.%m.%Y %H:%M} (МСК).",
            )
            target_url = reverse("mailbox_app:scheduled_detail", kwargs={"pk": updated_email.id})
            if is_htmx_request(self.request):
                return htmx_redirect(target_url)
            return redirect("mailbox_app:scheduled_detail", pk=updated_email.id)

        except Exception as err:
            logger.error(f"[Mailbox] Ошибка обновления отложенного письма: {err}", exc_info=True)
            messages.error(self.request, f"Ошибка при сохранении изменений: {err}")
            return self.form_invalid(form)


@method_decorator(xframe_options_sameorigin, name="dispatch")
class MailboxScheduledAttachmentDownloadView(MailboxBaseMixin, View):
    """Контроллер для безопасного скачивания или инлайн-просмотра файла-вложения запланированного письма."""

    def get(self, request, pk: int, att_id: int, *args, **kwargs):
        """Отдает бинарный файл вложения с проверкой прав доступа.

        Args:
            request (HttpRequest): Запрос пользователя.
            pk (int): ID запланированного письма.
            att_id (int): ID файла-вложения.

        Returns:
            FileResponse: Ответ с файлом для скачивания или инлайн-просмотра с X-Frame-Options: SAMEORIGIN.

        Raises:
            Http404: Если файл или письмо не найдены.
        """
        from mailbox_app.services.scheduled_mail_service import get_scheduled_email_for_user

        try:
            scheduled_email = get_scheduled_email_for_user(pk, request.user)
            attachment = scheduled_email.attachments.get(id=att_id)
            if not attachment.file or not attachment.file.storage.exists(attachment.file.name):
                raise Http404("Файл не найден на диске сервера.")

            content_type = attachment.content_type
            if not content_type or content_type == "application/octet-stream":
                guessed_type, _ = mimetypes.guess_type(attachment.filename)
                if guessed_type:
                    content_type = guessed_type

            response = FileResponse(
                attachment.file.open("rb"),
                content_type=content_type or "application/octet-stream",
            )
            safe_filename = quote(attachment.filename)
            inline = request.GET.get("inline") == "1"
            disposition = "inline" if inline else "attachment"
            response["Content-Disposition"] = f"{disposition}; filename*=UTF-8''{safe_filename}"
            response["X-Frame-Options"] = "SAMEORIGIN"
            return response
        except Exception as e:
            logger.warning(f"[Mailbox] Ошибка отдачи вложения отложенного письма: {e}")
            raise Http404("Вложение не найдено.")


class MailboxAdminListView(MailboxAdminAccessMixin, ListView):
    """Список корпоративных почтовых ящиков для администрирования."""

    template_name = "mailbox_app/admin/mailbox_list.html"
    context_object_name = "mailboxes"
    paginate_by = 20

    def get_queryset(self):
        """Возвращает отфильтрованный список ящиков с подсчетом сотрудников.

        Returns:
            QuerySet: Список ящиков Mailbox.
        """
        from mailbox_app.models import Mailbox

        qs = Mailbox.objects.prefetch_related("users").order_by("name", "email")
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(
                models.Q(name__icontains=q)
                | models.Q(email__icontains=q)
                | models.Q(domain__icontains=q)
            )
        status_filter = self.request.GET.get("status")
        if status_filter == "active":
            qs = qs.filter(is_active=True)
        elif status_filter == "inactive":
            qs = qs.filter(is_active=False)
        return qs

    def get_context_data(self, **kwargs):
        """Формирует контекст для страницы администрирования ящиков.

        Returns:
            dict: Контекст шаблона.
        """
        context = super().get_context_data(**kwargs)
        from mailbox_app.models import Mailbox

        context.update({
            "title": "УПРАВЛЕНИЕ ПОЧТОВЫМИ ЯЩИКАМИ",
            "search_query": self.request.GET.get("q", ""),
            "status_filter": self.request.GET.get("status", "all"),
            "total_count": Mailbox.objects.count(),
            "active_count": Mailbox.objects.filter(is_active=True).count(),
        })
        return context


class MailboxAdminCreateView(MailboxAdminAccessMixin, CreateView):
    """Создание нового корпоративного почтового ящика."""

    template_name = "mailbox_app/admin/mailbox_form.html"
    form_class = MailboxAdminForm
    success_url = reverse_lazy("mailbox_app:mailbox_admin_list")

    def get_context_data(self, **kwargs):
        """Контекст формы создания ящика.

        Returns:
            dict: Контекст шаблона.
        """
        context = super().get_context_data(**kwargs)
        context.update({
            "title": "ДОБАВЛЕНИЕ ПОЧТОВОГО ЯЩИКА",
            "is_create": True,
        })
        return context

    def form_valid(self, form):
        """Сохраняет ящик и выводит сообщение об успехе.

        Args:
            form (MailboxAdminForm): Валидированная форма.

        Returns:
            HttpResponse: Редирект на список ящиков.
        """
        response = super().form_valid(form)
        messages.success(self.request, f"Почтовый ящик «{self.object.name}» ({self.object.email}) успешно создан!")
        return response


class MailboxAdminUpdateView(MailboxAdminAccessMixin, UpdateView):
    """Редактирование параметров корпоративного почтового ящика."""

    template_name = "mailbox_app/admin/mailbox_form.html"
    form_class = MailboxAdminForm
    context_object_name = "mailbox"
    success_url = reverse_lazy("mailbox_app:mailbox_admin_list")

    def get_queryset(self):
        """Возвращает queryset редактируемых ящиков."""
        from mailbox_app.models import Mailbox

        return Mailbox.objects.all()

    def get_context_data(self, **kwargs):
        """Контекст формы редактирования ящика.

        Returns:
            dict: Контекст шаблона.
        """
        context = super().get_context_data(**kwargs)
        context.update({
            "title": f"РЕДАКТИРОВАНИЕ: {self.object.name}",
            "is_create": False,
            "mailbox": self.object,
        })
        return context

    def form_valid(self, form):
        """Сохраняет обновленный ящик и выводит уведомление.

        Args:
            form (MailboxAdminForm): Валидированная форма.

        Returns:
            HttpResponse: Редирект на список ящиков.
        """
        response = super().form_valid(form)
        messages.success(self.request, f"Параметры ящика «{self.object.name}» успешно сохранены!")
        return response


class MailboxAdminToggleActiveView(MailboxAdminAccessMixin, View):
    """Переключение статуса активности почтового ящика."""

    def post(self, request, pk, *args, **kwargs):
        """Инвертирует признак is_active для ящика.

        Args:
            request: HTTP-запрос.
            pk (int): Первичный ключ ящика.

        Returns:
            HttpResponse: Редирект в список ящиков.
        """
        from mailbox_app.models import Mailbox

        mailbox = get_object_or_404(Mailbox, pk=pk)
        mailbox.is_active = not mailbox.is_active
        mailbox.save(update_fields=["is_active", "updated_at"])
        status_text = "активирован" if mailbox.is_active else "деактивирован"
        messages.info(request, f"Почтовый ящик «{mailbox.name}» {status_text}.")
        return redirect("mailbox_app:mailbox_admin_list")


class MailboxAdminDeleteView(MailboxAdminAccessMixin, View):
    """Удаление корпоративного почтового ящика."""

    def post(self, request, pk, *args, **kwargs):
        """Удаляет ящик из базы данных.

        Args:
            request: HTTP-запрос.
            pk (int): Первичный ключ ящика.

        Returns:
            HttpResponse: Редирект в список ящиков.
        """
        from mailbox_app.models import Mailbox

        mailbox = get_object_or_404(Mailbox, pk=pk)
        name = mailbox.name
        email_addr = mailbox.email
        mailbox.delete()
        messages.warning(request, f"Почтовый ящик «{name}» ({email_addr}) удален.")
        return redirect("mailbox_app:mailbox_admin_list")


class MailboxTestConnectionAPIView(MailboxAdminAccessMixin, View):
    """AJAX API проверки подключения к IMAP и SMTP."""

    def post(self, request, *args, **kwargs):
        """Выполняет проверку соединения с серверами IMAP и SMTP.

        Args:
            request: HTTP POST запрос с параметрами подключения.

        Returns:
            JsonResponse: Результаты проверки с текстовыми отчетами.
        """
        import json
        from mailbox_app.models import Mailbox
        from mailbox_app.services.connection_test_service import test_full_mailbox_connection

        if request.content_type == "application/json":
            try:
                data = json.loads(request.body)
            except Exception:
                data = {}
        else:
            data = request.POST

        mailbox_id = data.get("mailbox_id")
        if mailbox_id and str(mailbox_id).isdigit():
            try:
                mb = Mailbox.objects.get(id=int(mailbox_id))
                imap_host = mb.imap_host
                imap_port = mb.imap_port
                imap_security = mb.imap_security
                imap_username = mb.imap_username or mb.email
                imap_password = mb.get_password()
                smtp_host = mb.smtp_host
                smtp_port = mb.smtp_port
                smtp_security = mb.smtp_security
                smtp_username = mb.smtp_username or imap_username
                smtp_password = mb.get_smtp_password()
            except Mailbox.DoesNotExist:
                return JsonResponse({"success": False, "message": "Ящик не найден."}, status=404)
        else:
            imap_host = data.get("imap_host", "").strip()
            imap_port = int(data.get("imap_port") or 993)
            imap_security = data.get("imap_security", "ssl").strip()
            imap_username = data.get("imap_username", "").strip()
            imap_password = data.get("imap_password", "").strip()
            smtp_host = data.get("smtp_host", "").strip()
            smtp_port = int(data.get("smtp_port") or 465)
            smtp_security = data.get("smtp_security", "ssl").strip()
            smtp_username = data.get("smtp_username", "").strip() or imap_username
            smtp_password = data.get("smtp_password", "").strip() or imap_password

        res = test_full_mailbox_connection(
            imap_host=imap_host,
            imap_port=imap_port,
            imap_security=imap_security,
            imap_username=imap_username,
            imap_password=imap_password,
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            smtp_security=smtp_security,
            smtp_username=smtp_username,
            smtp_password=smtp_password,
        )
        return JsonResponse(res)


class MailboxDomainPresetAPIView(MailboxAdminAccessMixin, View):
    """AJAX API получения параметров подключения по умолчанию для почтового домена."""

    def get(self, request, *args, **kwargs):
        """Возвращает настройки по умолчанию для домена.

        Args:
            request: HTTP GET запрос с параметром domain.

        Returns:
            JsonResponse: Параметры серверов по умолчанию.
        """
        from mailbox_app.services.mailbox_defaults import get_domain_defaults

        domain = request.GET.get("domain", "").strip()
        defaults = get_domain_defaults(domain)
        return JsonResponse(defaults)


class MailboxServerPollerRunAPIView(MailboxAdminAccessMixin, View):
    """AJAX API эндпоинт для запуска серверного поллера всех почтовых ящиков."""

    def post(self, request, *args, **kwargs):
        """Запускает опрос всех активных ящиков компании и возвращает сводный отчет.

        Доступно только пользователям с правами Администратора почты.

        Args:
            request: Входящий HTTP POST запрос.
            *args: Дополнительные позиционные аргументы.
            **kwargs: Дополнительные именованные аргументы.

        Returns:
            JsonResponse: Сводный JSON отчет работы серверного поллера.
        """
        from mailbox_app.services.mail_poller_service import poll_all_active_mailboxes

        try:
            summary = poll_all_active_mailboxes()
            return JsonResponse({"success": True, "summary": summary})
        except Exception as e:
            logger.error(f"[Mailbox] Ошибка ручного запуска серверного поллера: {e}", exc_info=True)
            return JsonResponse({"success": False, "error": str(e)})


class KerioAdminUsersListView(MailboxAdminAccessMixin, View):
    """Представление реестра пользователей почтового сервера Kerio Connect 9.4.1."""

    def get(self, request, *args, **kwargs):
        """Отображает список пользователей Kerio с фильтрацией, пагинацией и статусами POP3 сборщика.

        Args:
            request: Входящий HTTP GET запрос.
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы.

        Returns:
            HttpResponse: Отрендеренная страница реестра пользователей Kerio.
        """
        search_query = request.GET.get("q", "").strip()
        domain = request.GET.get("domain", "barkol.ru").strip()
        if domain == "all":
            domain_filter = None
        else:
            domain_filter = domain or "barkol.ru"

        service = KerioAdminService()
        error_message = None
        users_list = []
        total_items = 0
        domains = []

        try:
            domains_data = service.get_domains_list()
            domains = [d.get("name", "") for d in domains_data if d.get("name")]
        except Exception as err:
            logger.warning(f"[KerioAdmin] Не удалось получить список доменов: {err}")
            domains = ["barkol.ru"]

        try:
            res = service.get_users_list(
                domain_name=domain_filter,
                search_query=search_query or None,
                start=0,
                limit=1000,
            )
            users_list = res.get("list", [])
            total_items = res.get("totalItems", len(users_list))
        except KerioAuthenticationError as err:
            logger.error(f"[KerioAdmin] Ошибка аутентификации Kerio Connect: {err}")
            error_message = f"{err} Проверьте переменные KERIO_API_USER и KERIO_API_PASSWORD в файле .env."
        except KerioConnectionError as err:
            logger.error(f"[KerioAdmin] Ошибка сетевого соединения с Kerio Connect: {err}")
            error_message = f"{err} Проверьте доступность сервера 192.168.10.242:4040."
        except Exception as err:
            logger.error(f"[KerioAdmin] Ошибка загрузки списка пользователей Kerio: {err}")
            error_message = f"Не удалось связаться с сервером Kerio Connect: {err}"

        emails_list = [u.get("email", "").lower() for u in users_list if u.get("email")]
        login_list = [u.get("loginName", "").lower() for u in users_list if u.get("loginName")]

        user_model = get_user_model()
        django_users_by_email = {}
        if emails_list or login_list:
            for du in user_model.objects.filter(
                    models.Q(email__in=emails_list) | models.Q(username__in=login_list)
            ):
                if du.email:
                    django_users_by_email[du.email.lower()] = du
                if du.username:
                    django_users_by_email[du.username.lower()] = du

        django_mailaccounts_by_email = {}
        if emails_list:
            for ma in MailAccount.objects.filter(email__in=emails_list).select_related("user"):
                django_mailaccounts_by_email[ma.email.lower()] = ma

        for u in users_list:
            u_email = u.get("email", "").lower()
            u_login = u.get("loginName", "").lower()
            matched_user = django_users_by_email.get(u_email) or django_users_by_email.get(u_login)
            if not matched_user and u_login:
                matched_user = find_portal_user_by_kerio_identity(
                    login_name=u_login,
                    domain_name=domain if domain != "all" else "barkol.ru",
                    email=u_email,
                    full_name=u.get("fullName"),
                )
                if matched_user:
                    if u_email:
                        django_users_by_email[u_email] = matched_user
                    if u_login:
                        django_users_by_email[u_login] = matched_user

            u["django_user"] = matched_user
            u["mail_account"] = django_mailaccounts_by_email.get(u_email) or (
                getattr(matched_user, "mail_account", None) if matched_user else None
            )

        # Алфавитная сортировка пользователей по ФИО / профилю портала / логину / email
        users_list.sort(
            key=lambda u: (
                (
                        u.get("fullName")
                        or (u.get("django_user") and u["django_user"].get_full_name())
                        or u.get("loginName")
                        or u.get("email")
                        or ""
                )
                .strip()
                .casefold()
            )
        )

        active_users_count = sum(1 for u in users_list if u.get("isEnabled", True))

        context = self.get_context_data(**kwargs)
        context.update({
            "title": "ПОЛЬЗОВАТЕЛИ ПОЧТОВОГО СЕРВЕРА KERIO CONNECT",
            "users": users_list,
            "total_items": total_items,
            "active_users_count": active_users_count,
            "domains": domains,
            "current_domain": domain,
            "search_query": search_query,
            "error_message": error_message,
        })
        return render(request, "mailbox_app/admin/kerio_users_list.html", context)


class KerioAdminUserCreateView(MailboxAdminAccessMixin, View):
    """Представление создания нового пользователя почты в Kerio Connect с POP3 сборщиком и аккаунтом портала."""

    def _get_employees_json(self) -> str:
        """Формирует JSON словарь активных сотрудников портала для быстрого автозаполнения на клиенте.

        Returns:
            str: JSON строка со структурой {user_id: {id, username, fio, first_name, last_name, middle_name, job, division, phone, mobile_phone, description}}.
        """
        User = get_user_model()
        users_qs = (
            User.objects.filter(is_active=True)
            .select_related("user_work_profile__job", "user_work_profile__divisions")
            .only(
                "id",
                "username",
                "first_name",
                "last_name",
                "title",
                "personal_phone",
                "user_work_profile__internal_phone",
                "user_work_profile__job__name",
                "user_work_profile__divisions__name",
            )
            .order_by("last_name", "first_name", "username")
        )
        from mailbox_app.services.kerio.utils import (
            generate_corporate_mailbox_login,
            get_all_existing_logins_set,
            parse_fio_components,
        )

        occupied_logins = get_all_existing_logins_set()
        employees_data: Dict[str, Any] = {}
        for u in users_qs:
            fio = getattr(u, "title", "") or u.get_full_name() or u.username
            fn, ln, mn = parse_fio_components(u)
            suggested_login = generate_corporate_mailbox_login(
                first_name=fn,
                last_name=ln,
                middle_name=mn,
                existing_logins=occupied_logins,
            )

            job_name = ""
            division_name = ""
            internal_phone = ""
            if hasattr(u, "user_work_profile") and u.user_work_profile:
                wp = u.user_work_profile
                if wp.job:
                    job_name = wp.job.name
                if wp.divisions:
                    division_name = wp.divisions.name
                if wp.internal_phone:
                    internal_phone = wp.internal_phone

            personal_phone = getattr(u, "personal_phone", "") or ""
            phone = internal_phone or personal_phone

            desc_parts = [
                p
                for p in [
                    job_name,
                    division_name,
                    f"вн. {phone}" if internal_phone else (f"тел. {phone}" if phone else ""),
                ]
                if p
            ]

            employees_data[str(u.id)] = {
                "id": u.id,
                "username": u.username,
                "fio": fio,
                "first_name": fn,
                "last_name": ln,
                "middle_name": mn,
                "suggested_login": suggested_login,
                "suggested_email": f"{suggested_login}@barkol.ru",
                "job": job_name,
                "division": division_name,
                "phone": internal_phone,
                "mobile_phone": personal_phone,
                "company": "Авиакомпания БАРКОЛ",
                "description": " / ".join(desc_parts),
            }
        return json.dumps(employees_data, ensure_ascii=False)

    def get(self, request, *args, **kwargs):
        """Отображает мастер добавления почтового ящика.

        Поддерживает автоматический предвыбор сотрудника портала при передаче
        GET-параметра ?user=<id>, ?user_id=<id> или ?employee_id=<id>.

        Args:
            request: Входящий HTTP GET запрос.
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы.

        Returns:
            HttpResponse: Страница формы создания.
        """
        user_param = request.GET.get("user") or request.GET.get("user_id") or request.GET.get("employee_id")
        initial_data: Dict[str, Any] = {"can_change_password": False}
        if user_param:
            try:
                User = get_user_model()
                selected_user = User.objects.filter(pk=int(user_param), is_active=True).first()
                if selected_user:
                    initial_data["link_django_user"] = selected_user.pk
            except (ValueError, TypeError):
                pass

        service = KerioAdminService()
        mailing_lists = []
        ml_choices: List[Tuple[str, str]] = []
        try:
            with service.client:
                mailing_lists = service.get_mailing_lists()
                ml_choices = [(str(ml.get("id")), f"{ml.get('name')} ({ml.get('email')})") for ml in mailing_lists if
                              ml.get("id")]
        except Exception as err:
            logger.warning(f"[KerioAdminUserCreateView] Не удалось загрузить списки рассылки: {err}")

        form = KerioUserProvisionForm(initial=initial_data, mailing_lists_choices=ml_choices)
        context = self.get_context_data(**kwargs)
        context.update({
            "title": "СОЗДАНИЕ ПОЧТОВОГО ЯЩИКА СОТРУДНИКА",
            "form": form,
            "is_create": True,
            "employees_json": self._get_employees_json(),
            "mailing_lists": mailing_lists,
        })
        return render(request, "mailbox_app/admin/kerio_user_form.html", context)

    def post(self, request, *args, **kwargs):
        """Обрабатывает отправку формы создания почтового ящика.

        Args:
            request: Входящий HTTP POST запрос.
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы.

        Returns:
            HttpResponse: Редирект в реестр пользователей при успехе или форма с ошибками.
        """
        service = KerioAdminService()
        mailing_lists = []
        ml_choices: List[Tuple[str, str]] = []
        try:
            with service.client:
                mailing_lists = service.get_mailing_lists()
                ml_choices = [(str(ml.get("id")), f"{ml.get('name')} ({ml.get('email')})") for ml in mailing_lists if
                              ml.get("id")]
        except Exception as err:
            logger.warning(f"[KerioAdminUserCreateView] Не удалось загрузить списки рассылки: {err}")

        form = KerioUserProvisionForm(request.POST, mailing_lists_choices=ml_choices)
        if form.is_valid():
            login_name = form.cleaned_data["login_name"]
            domain_name = form.cleaned_data["domain_name"]
            password = form.cleaned_data["password"]
            full_name = form.cleaned_data.get("full_name", "")
            first_name = form.cleaned_data.get("first_name", "")
            middle_name = form.cleaned_data.get("middle_name", "")
            last_name = form.cleaned_data.get("last_name", "")
            job_title = form.cleaned_data.get("job_title", "")
            department = form.cleaned_data.get("department", "")
            company = form.cleaned_data.get("company", "Авиакомпания БАРКОЛ")
            phone = form.cleaned_data.get("phone", "")
            mobile_phone = form.cleaned_data.get("mobile_phone", "")
            can_change_password = form.cleaned_data.get("can_change_password", False)
            selected_ml_ids = form.cleaned_data.get("mailing_lists") or []
            description = form.cleaned_data.get("description", "")
            quota_mb = form.cleaned_data.get("quota_mb")
            configure_pop3 = form.cleaned_data.get("configure_pop3_download", True)
            configure_smtp = form.cleaned_data.get("configure_smtp_delivery", True)
            ext_host = form.cleaned_data.get("external_pop3_host", "mail.barkol.ru")
            ext_port = form.cleaned_data.get("external_pop3_port", 995)
            ext_ssl = form.cleaned_data.get("external_pop3_ssl", True)
            ext_leave = form.cleaned_data.get("external_leave_messages", False)
            ext_smtp_host = form.cleaned_data.get("external_smtp_host", "smtp.barkol.ru")
            ext_smtp_port = form.cleaned_data.get("external_smtp_port", 587)
            link_user = form.cleaned_data.get("link_django_user")
            create_django = form.cleaned_data.get("create_django_account", True)
            save_email_to_user = form.cleaned_data.get("save_email_to_user", True)
            sync_1c = form.cleaned_data.get("sync_1c", True)
            isp_password = form.cleaned_data.get("isp_password") or None

            if not full_name and link_user:
                full_name = getattr(link_user, "title", "") or link_user.get_full_name() or link_user.username

            try:
                report = service.provision_full_mailbox(
                    login_name=login_name,
                    password=password,
                    domain_name=domain_name,
                    full_name=full_name,
                    description=description,
                    django_user_id=link_user.pk if link_user else None,
                    quota_mb=quota_mb,
                    external_pop3_host=ext_host,
                    external_pop3_port=ext_port,
                    external_pop3_ssl=ext_ssl,
                    external_leave_messages=ext_leave,
                    create_django_account=create_django,
                    configure_smtp_delivery=configure_smtp,
                    external_smtp_host=ext_smtp_host,
                    external_smtp_port=ext_smtp_port,
                    save_email_to_user=save_email_to_user,
                    sync_1c=sync_1c,
                    isp_password=isp_password,
                    can_change_password=can_change_password,
                    first_name=first_name,
                    middle_name=middle_name,
                    last_name=last_name,
                    job_title=job_title,
                    department=department,
                    company=company,
                    phone=phone,
                    mobile_phone=mobile_phone,
                    mailing_list_ids=selected_ml_ids,
                )
                full_email = f"{login_name}@{domain_name}"
                extra_notes = []
                if configure_pop3:
                    extra_notes.append("сборщик POP3")
                if configure_smtp:
                    extra_notes.append("SMTP Relay")
                if selected_ml_ids:
                    extra_notes.append(f"рассылки: {len(selected_ml_ids)}")
                if save_email_to_user and link_user:
                    extra_notes.append("email записан в модель пользователя")

                sync_1c_step = report.get("steps", {}).get("sync_1c", {})
                if sync_1c and sync_1c_step:
                    if sync_1c_step.get("status") == "ok":
                        extra_notes.append("1С ЗУП синхронизирована")
                    elif sync_1c_step.get("status") == "warning":
                        extra_notes.append(f"1С замечание: {sync_1c_step.get('message', '')}")
                    elif sync_1c_step.get("status") == "skipped":
                        extra_notes.append("1С пропущена (нет GUID)")

                notes_str = f" ({', '.join(extra_notes)})" if extra_notes else ""
                pdf_btn_html = ""
                if link_user:
                    pdf_url = reverse("customers_app:generate_employee_file", args=[link_user.pk])
                    pdf_btn_html = (
                        f' <a href="{pdf_url}" target="_blank" class="btn btn-sm btn-outline-success ms-2 py-0 px-2 font-size-12 fw-semibold" '
                        f'title="Открыть памятку с учетными данными сотрудника для печати"><i class="bx bx-printer"></i> Распечатать памятку (PDF)</a>'
                    )

                messages.success(
                    request,
                    mark_safe(f"Почтовый ящик «{full_email}» успешно создан в Kerio Connect{notes_str}!{pdf_btn_html}")
                )
                return redirect("mailbox_app:kerio_admin_users")
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка создания пользователя: {err}", exc_info=True)
                messages.error(request, f"Ошибка создания пользователя в Kerio Connect: {err}")

        context = self.get_context_data(**kwargs)
        context.update({
            "title": "СОЗДАНИЕ ПОЧТОВОГО ЯЩИКА СОТРУДНИКА",
            "form": form,
            "is_create": True,
            "employees_json": self._get_employees_json(),
            "mailing_lists": mailing_lists,
        })
        return render(request, "mailbox_app/admin/kerio_user_form.html", context)


class KerioAdminUserUpdateView(MailboxAdminAccessMixin, View):
    """Представление редактирования параметров пользователя в Kerio Connect."""

    def get(self, request, user_id, *args, **kwargs):
        """Отображает форму редактирования пользователя.

        Args:
            request: Входящий HTTP GET запрос.
            user_id (str): Логин (loginName) или системный ID пользователя в Kerio Connect.
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы.

        Returns:
            HttpResponse: Страница редактирования.
        """
        service = KerioAdminService()
        k_user = None
        mailing_lists = []
        ml_choices: List[Tuple[str, str]] = []
        user_ml_ids: List[str] = []
        try:
            with service.client:
                k_user = service.users.get_user_by_id_or_login(user_id)
                actual_id = k_user.get("id", user_id)
                login_name = k_user.get("loginName", user_id)
                clean_login = login_name.split("@")[0].lower()
                full_email = f"{clean_login}@barkol.ru"

                mailing_lists = service.get_mailing_lists()
                ml_choices = [(str(ml.get("id")), f"{ml.get('name')} ({ml.get('email')})") for ml in mailing_lists if
                              ml.get("id")]
                user_ml_ids = service.get_user_mailing_lists(user_id=actual_id, email=full_email,
                                                             domain_name="barkol.ru")
        except Exception as err:
            logger.error(f"[KerioAdmin] Не удалось найти пользователя '{user_id}': {err}", exc_info=True)
            messages.error(request, f"Не удалось найти пользователя «{user_id}» в Kerio Connect: {err}")
            return redirect("mailbox_app:kerio_admin_users")

        item_box = k_user.get("itemBox", {})
        quota_mb = item_box.get("limit") if item_box.get("isEnabled") else None
        contact = k_user.get("contact", {}) or {}

        first_name = contact.get("firstName", "")
        last_name = contact.get("lastName", "")
        middle_name = contact.get("middleName", "")
        if not first_name and not last_name and k_user.get("fullName"):
            from mailbox_app.services.kerio.utils import parse_fio_components
            p_fn, p_ln, p_mn = parse_fio_components(k_user.get("fullName"))
            first_name = p_fn
            last_name = p_ln
            middle_name = p_mn

        initial_data = {
            "full_name": k_user.get("fullName", ""),
            "first_name": first_name,
            "last_name": last_name,
            "middle_name": middle_name,
            "job_title": contact.get("jobTitle", ""),
            "department": contact.get("department", ""),
            "company": contact.get("company", "Авиакомпания БАРКОЛ"),
            "phone": contact.get("businessPhone", ""),
            "mobile_phone": contact.get("mobilePhone", ""),
            "description": k_user.get("description", ""),
            "quota_mb": quota_mb,
            "can_change_password": k_user.get("canChangePassword", False),
            "is_enabled": k_user.get("isEnabled", True),
            "mailing_lists": user_ml_ids,
        }
        form = KerioUserEditForm(initial=initial_data, mailing_lists_choices=ml_choices)

        user_display_name = k_user.get("fullName") or k_user.get("loginName") or user_id

        context = self.get_context_data(**kwargs)
        context.update({
            "title": f"РЕДАКТИРОВАНИЕ: {user_display_name}",
            "form": form,
            "k_user": k_user,
            "user_id": user_id,
            "actual_user_id": k_user.get("id", user_id),
            "mailing_lists": mailing_lists,
            "user_ml_ids": user_ml_ids,
        })
        return render(request, "mailbox_app/admin/kerio_user_edit.html", context)

    def post(self, request, user_id, *args, **kwargs):
        """Сохраняет измененные параметры пользователя в Kerio Connect.

        Args:
            request: Входящий HTTP POST запрос.
            user_id (str): Логин или системный ID пользователя в Kerio.
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы.

        Returns:
            HttpResponse: Редирект в реестр пользователей.
        """
        service = KerioAdminService()
        mailing_lists = []
        ml_choices: List[Tuple[str, str]] = []
        try:
            with service.client:
                mailing_lists = service.get_mailing_lists()
                ml_choices = [(str(ml.get("id")), f"{ml.get('name')} ({ml.get('email')})") for ml in mailing_lists if
                              ml.get("id")]
        except Exception as err:
            logger.warning(f"[KerioAdminUserUpdateView] Не удалось загрузить списки рассылки: {err}")

        form = KerioUserEditForm(request.POST, mailing_lists_choices=ml_choices)
        if form.is_valid():
            try:
                with service.client:
                    k_user = service.users.get_user_by_id_or_login(user_id)
                    actual_id = k_user.get("id", user_id)
                    is_enabled_val = form.cleaned_data["is_enabled"]
                    full_name_val = form.cleaned_data["full_name"]
                    login_name = k_user.get("loginName", user_id)
                    clean_login = login_name.split("@")[0].lower()
                    full_email = f"{clean_login}@barkol.ru"

                    first_name_val = form.cleaned_data.get("first_name", "")
                    last_name_val = form.cleaned_data.get("last_name", "")
                    middle_name_val = form.cleaned_data.get("middle_name", "")
                    job_title_val = form.cleaned_data.get("job_title", "")
                    department_val = form.cleaned_data.get("department", "")
                    company_val = form.cleaned_data.get("company", "Авиакомпания БАРКОЛ")
                    phone_val = form.cleaned_data.get("phone", "")
                    mobile_phone_val = form.cleaned_data.get("mobile_phone", "")
                    can_change_pwd = form.cleaned_data.get("can_change_password", False)
                    selected_mls = form.cleaned_data.get("mailing_lists") or []

                    service.users.update_user(
                        user_id=actual_id,
                        full_name=full_name_val,
                        description=form.cleaned_data["description"],
                        is_enabled=is_enabled_val,
                        quota_mb=form.cleaned_data["quota_mb"],
                        can_change_password=can_change_pwd,
                        first_name=first_name_val,
                        middle_name=middle_name_val,
                        last_name=last_name_val,
                        job_title=job_title_val,
                        department=department_val,
                        company=company_val,
                        phone=phone_val,
                        mobile_phone=mobile_phone_val,
                    )

                    # Синхронизируем подписки на списки рассылки Kerio
                    ml_sync_res = service.mailing_lists.set_user_memberships(
                        user_id=actual_id,
                        email=full_email,
                        selected_mailing_list_ids=selected_mls,
                    )

                    # Синхронизируем активность в правиле POP3 и MailAccount
                    pop3_rule = service.pop3.get_account_for_user(clean_login)
                    if pop3_rule and "id" in pop3_rule:
                        try:
                            service.pop3.update_pop3_account(pop3_rule["id"], is_enabled=is_enabled_val)
                        except Exception as pop_err:
                            logger.warning(f"[KerioAdmin] Не удалось обновить статус POP3 правила: {pop_err}")

                    MailAccount.objects.filter(email__iexact=full_email).update(
                        is_active=is_enabled_val,
                        display_name=full_name_val or clean_login,
                    )

                    do_sync_1c = form.cleaned_data.get("sync_1c", False)
                    sync_1c_note = ""
                    if do_sync_1c:
                        sync_res = service.sync_user_email_to_portal_and_1c(
                            login_name=login_name,
                            domain_name="barkol.ru",
                        )
                        if sync_res.get("one_c_synced"):
                            sync_1c_note = " (email сохранен в профиле портала и синхронизирован с 1С ЗУП)"
                        elif sync_res.get("portal_synced"):
                            sync_1c_note = f" (email сохранен на портале; 1С: {sync_res.get('one_c_message', '')})"
                        else:
                            sync_1c_note = f" (замечание синхронизации: {sync_res.get('message', '')})"

                messages.success(request,
                                 f"Параметры пользователя «{login_name}» успешно обновлены в Kerio Connect!{sync_1c_note}")
                return redirect("mailbox_app:kerio_admin_users")
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка обновления пользователя '{user_id}': {err}", exc_info=True)
                messages.error(request, f"Ошибка обновления данных в Kerio Connect: {err}")

        context = self.get_context_data(**kwargs)
        context.update({
            "title": "РЕДАКТИРОВАНИЕ ПОЛЬЗОВАТЕЛЯ",
            "form": form,
            "user_id": user_id,
            "mailing_lists": mailing_lists,
        })
        return render(request, "mailbox_app/admin/kerio_user_edit.html", context)


class KerioAdminPop3ListView(MailboxAdminAccessMixin, View):
    """Представление реестра правил сбора почты «Загрузка POP3» (Панель «Доставка» Kerio Connect)."""

    def get(self, request, *args, **kwargs):
        """Отображает список правил загрузки POP3.

        Args:
            request: Входящий HTTP GET запрос.
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы.

        Returns:
            HttpResponse: Страница списка правил POP3.
        """
        service = KerioAdminService()
        pop3_accounts = []
        error_message = None

        try:
            pop3_accounts = service.pop3.get_accounts()
            # Алфавитная сортировка правил POP3 по получателю в Kerio / внешнему логину
            pop3_accounts.sort(
                key=lambda p: (
                    str(p.get("targetUser") or p.get("userName") or p.get("deliveryAddress") or "")
                    .strip()
                    .casefold()
                )
            )
        except Exception as err:
            logger.error(f"[KerioAdmin] Ошибка загрузки правил POP3: {err}")
            error_message = f"Не удалось получить список правил «Загрузка POP3» из Kerio Connect: {err}"

        active_count = sum(1 for p in pop3_accounts if p.get("isEnabled", True))

        context = self.get_context_data(**kwargs)
        context.update({
            "title": "СБОРЩИК ПОЧТЫ (ЗАГРУЗКА POP3)",
            "pop3_accounts": pop3_accounts,
            "total_count": len(pop3_accounts),
            "active_count": active_count,
            "error_message": error_message,
        })
        return render(request, "mailbox_app/admin/kerio_pop3_list.html", context)


class KerioAdminActionAPIView(MailboxAdminAccessMixin, View):
    """AJAX API выполнения административных действий с Kerio Connect."""

    def post(self, request, *args, **kwargs):
        """Обрабатывает AJAX запросы управления пользователями и службами Kerio Connect.

        Поддерживаемые действия:
        - `test_connection`: Тестирование соединения и авторизации в Kerio API.
        - `reset_password`: Смена/сброс пароля в Kerio, POP3 правиле и Django MailAccount.
        - `toggle_active`: Блокировка/разблокировка учетной записи.
        - `delete_user`: Удаление пользователя и правила POP3 из Kerio Connect.
        - `download_now`: Запуск немедленного сбора почты по правилу POP3.
        - `audit_sync`: Сверка ящиков Kerio Connect и ISPmanager (Reg.ru).
        - `create_isp_mailbox`: Создание отсутствующего ящика в ISPmanager.
        - `sync_smtp_route`: Создание/проверка правила исходящей ретрансляции Доставка SMTP.
        - `sync_1c`: Синхронизация email адреса пользователя с моделью DataBaseUser и 1С (ЗУП).
        - `change_isp_password`: Одиночная смена внешнего пароля ISPManager, POP3 и Доставка SMTP.
        - `batch_change_isp_passwords`: Синхронная пакетная смена паролей ISPManager и Доставка SMTP.
        - `start_batch_password_change`: Запуск асинхронной Celery-задачи пакетной смены паролей.
        - `get_batch_password_task_status`: Получение статуса, прогресса и логов запущенной Celery-задачи.

        Args:
            request: Входящий HTTP POST запрос с JSON или form payload.
            *args: Позиционные аргументы.
            **kwargs: Именованные аргументы.

        Returns:
            JsonResponse: Результат выполнения операции.
        """
        import json

        if request.content_type == "application/json":
            try:
                data = json.loads(request.body)
            except Exception:
                data = {}
        else:
            data = request.POST

        action = data.get("action", "").strip()
        service = KerioAdminService()

        if action == "test_connection":
            report = service.test_admin_connection()
            return JsonResponse(report)

        elif action == "reset_password":
            login_name = data.get("login_name", "").strip()
            new_password = data.get("new_password", "").strip()
            domain_name = data.get("domain_name", "barkol.ru").strip()
            if not login_name or not new_password:
                return JsonResponse({"success": False, "message": "Логин и новый пароль обязательны."}, status=400)
            try:
                res = service.update_user_password(
                    login_name=login_name,
                    new_password=new_password,
                    domain_name=domain_name,
                )
                return JsonResponse(
                    {"success": True, "message": f"Пароль для '{login_name}' успешно обновлен!", "details": res})
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка сброса пароля: {err}", exc_info=True)
                return JsonResponse({"success": False, "message": str(err)}, status=500)

        elif action == "toggle_active":
            login_name = data.get("login_name", "").strip()
            is_enabled_raw = data.get("is_enabled")
            is_enabled = is_enabled_raw in (True, "true", "True", "1", 1)
            domain_name = data.get("domain_name", "barkol.ru").strip()
            if not login_name:
                return JsonResponse({"success": False, "message": "Логин пользователя обязателен."}, status=400)
            try:
                res = service.toggle_user_active(
                    login_name=login_name,
                    is_enabled=is_enabled,
                    domain_name=domain_name,
                )
                return JsonResponse({"success": True, "is_enabled": is_enabled,
                                     "message": f"Статус пользователя '{login_name}' обновлен."})
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка переключения статуса: {err}", exc_info=True)
                return JsonResponse({"success": False, "message": str(err)}, status=500)

        elif action == "delete_user":
            login_name = data.get("login_name", "").strip()
            domain_name = data.get("domain_name", "barkol.ru").strip()
            delete_external_raw = data.get("delete_external", True)
            delete_external = delete_external_raw in (True, "true", "True", "1", 1)
            if not login_name:
                return JsonResponse({"success": False, "message": "Логин пользователя обязателен."}, status=400)
            try:
                res = service.delete_user(
                    login_name=login_name,
                    domain_name=domain_name,
                    delete_external=delete_external,
                )
                return JsonResponse({
                    "success": True,
                    "message": f"Пользователь '{login_name}' успешно удален из Kerio Connect и внешнего сервера (ISPmanager).",
                    "details": res,
                })
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка удаления пользователя: {err}", exc_info=True)
                return JsonResponse({"success": False, "message": str(err)}, status=500)

        elif action == "download_now":
            account_id = data.get("account_id")
            try:
                res = service.pop3.download_now(account_id=account_id)
                return JsonResponse(
                    {"success": True, "message": "Запрос немедленной загрузки POP3 успешно отправлен в Kerio Connect."})
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка вызова downloadNow: {err}", exc_info=True)
                return JsonResponse({"success": False, "message": str(err)}, status=500)

        elif action == "audit_sync":
            domain_name = data.get("domain_name", "barkol.ru").strip()
            try:
                res = service.audit_mailboxes_sync(domain_name=domain_name)
                return JsonResponse(res)
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка аудита синхронизации Kerio Connect и ISPmanager: {err}",
                             exc_info=True)
                return JsonResponse({"success": False, "message": f"Ошибка проведения аудита: {err}"}, status=500)

        elif action == "create_isp_mailbox":
            login_name = data.get("login_name", "").strip()
            domain_name = data.get("domain_name", "barkol.ru").strip()
            password = data.get("password", "").strip() or None
            full_name = data.get("full_name", "").strip() or None
            quota_mb_raw = data.get("quota_mb")
            quota_mb = int(quota_mb_raw) if quota_mb_raw and str(quota_mb_raw).isdigit() else None
            if not login_name:
                return JsonResponse({"success": False, "message": "Логин пользователя обязателен."}, status=400)
            try:
                res = service.create_external_mailbox_for_user(
                    login_name=login_name,
                    domain_name=domain_name,
                    password=password,
                    full_name=full_name,
                    quota_mb=quota_mb,
                )
                if not res.get("success"):
                    return JsonResponse({
                        "success": False,
                        "message": res.get("error") or "Не удалось создать ящик в ISPmanager.",
                        "details": res,
                    }, status=400)
                return JsonResponse({
                    "success": True,
                    "message": f"Почтовый ящик для '{login_name}' успешно создан в ISPmanager на Reg.ru!",
                    "details": res,
                })
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка создания ящика в ISPmanager: {err}", exc_info=True)
                return JsonResponse({"success": False, "message": str(err)}, status=400)

        elif action == "sync_smtp_route":
            login_name = data.get("login_name", "").strip()
            password = data.get("password", "").strip() or None
            domain_name = data.get("domain_name", "barkol.ru").strip()
            if not login_name:
                return JsonResponse({"success": False, "message": "Логин пользователя обязателен."}, status=400)
            try:
                res = service.ensure_user_smtp_delivery_route(
                    login_name=login_name,
                    password=password,
                    domain_name=domain_name,
                )
                action_type = res.get("action")
                if action_type == "updated":
                    action_text = "обновлено"
                elif action_type == "verified":
                    action_text = "подтверждено"
                else:
                    action_text = "настроено"

                msg = res.get(
                    "message") or f"Правило ретрансляции «Доставка SMTP» для '{login_name}' успешно {action_text}!"
                return JsonResponse({
                    "success": True,
                    "message": msg,
                    "details": res,
                })
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка настройки правила Доставка SMTP: {err}", exc_info=True)
                return JsonResponse({"success": False, "message": str(err)}, status=400)

        elif action == "sync_1c":
            login_name = data.get("login_name", "").strip()
            domain_name = data.get("domain_name", "barkol.ru").strip()
            email = data.get("email", "").strip() or None
            django_user_id = data.get("user_id") or data.get("django_user_id")
            full_name = data.get("full_name") or data.get("fullName")
            if not login_name:
                return JsonResponse({"success": False, "message": "Логин пользователя обязателен."}, status=400)
            try:
                res = service.sync_user_email_to_portal_and_1c(
                    login_name=login_name,
                    domain_name=domain_name,
                    email=email,
                    django_user_id=int(django_user_id) if django_user_id else None,
                    full_name=full_name,
                )
                return JsonResponse(res)
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка синхронизации с 1С/порталом: {err}", exc_info=True)
                return JsonResponse({"success": False, "message": str(err)}, status=500)

        elif action == "change_isp_password":
            login_name = data.get("login_name", "").strip()
            new_password = data.get("new_password", "").strip()
            domain_name = data.get("domain_name", "barkol.ru").strip()
            if not login_name or not new_password:
                return JsonResponse({"success": False, "message": "Логин и новый пароль ISP обязательны."}, status=400)
            try:
                res = service.change_user_isp_password(
                    login_name=login_name,
                    new_password=new_password,
                    domain_name=domain_name,
                )
                return JsonResponse({
                    "success": True,
                    "message": f"Пароль ISPManager и Доставки SMTP для '{login_name}' успешно обновлен!",
                    "details": res,
                })
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка смены пароля ISPManager: {err}", exc_info=True)
                return JsonResponse({"success": False, "message": str(err)}, status=500)

        elif action == "batch_change_isp_passwords":
            domain_name = data.get("domain_name", "barkol.ru").strip()
            logins = data.get("logins")
            explicit_password = data.get("explicit_password", "").strip() or None
            generate_passwords_raw = data.get("generate_passwords", True)
            generate_passwords = generate_passwords_raw in (True, "true", "True", "1", 1)
            password_length = int(data.get("password_length", 16) or 16)
            use_lowercase = data.get("use_lowercase", True) in (True, "true", "True", "1", 1)
            use_uppercase = data.get("use_uppercase", True) in (True, "true", "True", "1", 1)
            use_digits = data.get("use_digits", True) in (True, "true", "True", "1", 1)
            use_special = data.get("use_special", True) in (True, "true", "True", "1", 1)
            special_chars = data.get("special_chars", "!@#$%&*-_=+") or "!@#$%&*-_=+"
            try:
                res = service.batch_change_isp_passwords(
                    logins_or_emails=logins,
                    domain_name=domain_name,
                    explicit_password=explicit_password,
                    generate_passwords=generate_passwords,
                    password_length=password_length,
                    use_lowercase=use_lowercase,
                    use_uppercase=use_uppercase,
                    use_digits=use_digits,
                    use_special=use_special,
                    special_chars=special_chars,
                )
                return JsonResponse(res)
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка пакетной смены паролей ISPManager: {err}", exc_info=True)
                return JsonResponse({"success": False, "message": str(err)}, status=500)

        elif action == "start_batch_password_change":
            domain_name = data.get("domain_name", "barkol.ru").strip()
            logins = data.get("logins")
            explicit_password = data.get("explicit_password", "").strip() or None
            generate_passwords_raw = data.get("generate_passwords", True)
            generate_passwords = generate_passwords_raw in (True, "true", "True", "1", 1)
            password_length = int(data.get("password_length", 16) or 16)
            use_lowercase = data.get("use_lowercase", True) in (True, "true", "True", "1", 1)
            use_uppercase = data.get("use_uppercase", True) in (True, "true", "True", "1", 1)
            use_digits = data.get("use_digits", True) in (True, "true", "True", "1", 1)
            use_special = data.get("use_special", True) in (True, "true", "True", "1", 1)
            special_chars = data.get("special_chars", "!@#$%&*-_=+") or "!@#$%&*-_=+"

            try:
                from mailbox_app.tasks import batch_change_isp_passwords_task

                task = batch_change_isp_passwords_task.delay(
                    logins_or_emails=logins,
                    domain_name=domain_name,
                    explicit_password=explicit_password,
                    generate_passwords=generate_passwords,
                    password_length=password_length,
                    use_lowercase=use_lowercase,
                    use_uppercase=use_uppercase,
                    use_digits=use_digits,
                    use_special=use_special,
                    special_chars=special_chars,
                )
                return JsonResponse({
                    "success": True,
                    "task_id": task.id,
                    "message": "Фоновая задача пакетной смены паролей успешно запущена в Celery.",
                })
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка запуска Celery-задачи пакетной смены паролей: {err}", exc_info=True)
                return JsonResponse({"success": False, "message": f"Ошибка запуска фоновой задачи: {err}"}, status=500)

        elif action == "get_batch_password_task_status":
            task_id = data.get("task_id", "").strip()
            if not task_id:
                return JsonResponse({"success": False, "message": "Параметр task_id обязателен."}, status=400)

            try:
                from celery.result import AsyncResult

                task_result = AsyncResult(task_id)
                state = task_result.state
                if state == "PROGRESS":
                    meta = task_result.info or {}
                    return JsonResponse({
                        "success": True,
                        "state": "PROGRESS",
                        "progress": meta,
                    })
                elif state == "SUCCESS":
                    res = task_result.result or {}
                    return JsonResponse({
                        "success": True,
                        "state": "SUCCESS",
                        "result": res,
                        "message": res.get("message", "Пакетная смена паролей успешно завершена."),
                    })
                elif state == "FAILURE":
                    return JsonResponse({
                        "success": False,
                        "state": "FAILURE",
                        "error": str(task_result.result or "Сбой выполнения фоновой задачи Celery"),
                    })
                else:
                    return JsonResponse({
                        "success": True,
                        "state": state,
                        "progress": {"percent": 0, "message": "Ожидание выполнения задачи воркером Celery..."},
                    })
            except Exception as err:
                logger.error(f"[KerioAdmin] Ошибка проверки статуса задачи Celery {task_id}: {err}", exc_info=True)
                return JsonResponse({"success": False, "message": f"Ошибка проверки статуса: {err}"}, status=500)

        return JsonResponse({"success": False, "message": f"Неизвестное действие: '{action}'"}, status=400)
