"""Централизованный сервис проверки прав доступа к отчётам портала."""

from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.http import JsonResponse
from django.shortcuts import render

from core import logger
from customers_app.models import ReportAccessItem, ReportUserAccess


_PROFILE_CACHE_ATTR = "_report_access_profile_cache"
_CATALOG_CACHE_ATTR = "_report_access_catalog_cache"
_GROUPS_CACHE_ATTR = "_report_access_group_ids_cache"


class ReportAccessService:
    """Единая точка расчёта и проверки прав доступа сотрудников к отчётам."""

    @classmethod
    def clear_cache(cls, user) -> None:
        """Сбрасывает кэш профиля и каталога доступа на объекте пользователя."""
        if user is None:
            return
        for attr in (_PROFILE_CACHE_ATTR, _CATALOG_CACHE_ATTR, _GROUPS_CACHE_ATTR):
            if hasattr(user, attr):
                delattr(user, attr)

    @classmethod
    def get_profile(cls, user):
        """Возвращает активный профиль ReportUserAccess пользователя или None."""
        if not user or getattr(user, "is_anonymous", True):
            return None
        if hasattr(user, _PROFILE_CACHE_ATTR):
            return getattr(user, _PROFILE_CACHE_ATTR)
        profile = (
            ReportUserAccess.objects.prefetch_related(
                "allowed_reports",
                "denied_reports",
            )
            .filter(user_id=user.pk, is_active=True)
            .first()
        )
        setattr(user, _PROFILE_CACHE_ATTR, profile)
        return profile

    @classmethod
    def _get_catalog(cls, user) -> dict:
        """Загружает активный реестр отчётов (code -> dict) с кэшированием на user."""
        if user is not None and hasattr(user, _CATALOG_CACHE_ATTR):
            return getattr(user, _CATALOG_CACHE_ATTR)

        catalog = {}
        try:
            items = ReportAccessItem.objects.filter(is_active=True).prefetch_related("default_groups")
            for item in items:
                catalog[item.code] = {
                    "id": item.pk,
                    "default_policy": item.default_policy,
                    "group_ids": set(g.pk for g in item.default_groups.all()),
                }
        except Exception:
            # Безопасный fallback, если миграции ещё не применены
            catalog = {}

        if user is not None:
            setattr(user, _CATALOG_CACHE_ATTR, catalog)
        return catalog

    @classmethod
    def _get_user_group_ids(cls, user) -> set:
        """Возвращает множество ID групп пользователя с кэшированием на user."""
        if not user or getattr(user, "is_anonymous", True):
            return set()
        if hasattr(user, _GROUPS_CACHE_ATTR):
            return getattr(user, _GROUPS_CACHE_ATTR)
        group_ids = set(user.groups.values_list("pk", flat=True))
        setattr(user, _GROUPS_CACHE_ATTR, group_ids)
        return group_ids

    @classmethod
    def can_manage_access(cls, user) -> bool:
        """Право на управление матрицей доступа к отчётам (только суперпользователь)."""
        return bool(user and getattr(user, "is_authenticated", False) and user.is_superuser)

    @classmethod
    def can_view_report(cls, user, report_code: str) -> bool:
        """Проверяет право просмотра отчёта по его коду в реестре."""
        if not user or not getattr(user, "is_authenticated", False):
            return False
        if user.is_superuser:
            return True

        catalog = cls._get_catalog(user)
        item = catalog.get(report_code)
        profile = cls.get_profile(user)

        # 1. Явный запрет в персональном профиле имеет наивысший приоритет
        if profile is not None:
            denied_codes = {r.code for r in profile.denied_reports.all()}
            if report_code in denied_codes:
                return False

            # 2. Персональный доступ: все отчёты или явно выбранный отчёт
            if profile.access_scope == ReportUserAccess.SCOPE_ALL:
                return True
            allowed_codes = {r.code for r in profile.allowed_reports.all()}
            if report_code in allowed_codes:
                return True

        # 3. Если отчёт не зарегистрирован в реестре — закрыт по умолчанию (политика Б)
        if item is None:
            return False

        # 4. Политика отчёта по умолчанию: открыт всем авторизованным
        if item["default_policy"] == ReportAccessItem.POLICY_ALL:
            return True

        # 5. Доступ через разрешённые группы отчёта
        if item["group_ids"]:
            user_groups = cls._get_user_group_ids(user)
            if user_groups & item["group_ids"]:
                return True

        return False

    @classmethod
    def can_export_report(cls, user, report_code: str) -> bool:
        """Проверяет право экспорта (Excel / CSV) данных отчёта."""
        if not cls.can_view_report(user, report_code):
            return False
        if user.is_superuser:
            return True
        profile = cls.get_profile(user)
        if profile is not None:
            return bool(profile.can_export)
        # Если доступ выдан через политику POLICY_ALL или группу без персонального профиля — экспорт разрешён
        return True

    @classmethod
    def deny_response(cls, request, report_code: str = ""):
        """Формирует корректный ответ 403 Forbidden для HTML и AJAX/JSON запросов."""
        is_ajax = (
            request.headers.get("x-requested-with") == "XMLHttpRequest"
            or "application/json" in (request.headers.get("accept") or "")
        )
        if is_ajax:
            return JsonResponse(
                {"error": "Доступ к данному отчёту ограничен.", "report_code": report_code},
                status=403,
            )
        return render(
            request,
            "library_app/403.html",
            {"title": "Доступ к отчёту ограничен"},
            status=403,
        )


class ReportAccessMixin:
    """Миксин CBV для проверки прав доступа к отчёту (просмотр, экспорт или управление)."""

    report_code = None
    report_action = "view"  # 'view' | 'export' | 'manage'

    def _has_report_permission(self, user) -> bool:
        if self.report_action == "manage":
            return ReportAccessService.can_manage_access(user)
        if not self.report_code:
            return bool(user and getattr(user, "is_superuser", False))
        if self.report_action == "export":
            return ReportAccessService.can_export_report(user, self.report_code)
        return ReportAccessService.can_view_report(user, self.report_code)

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not self._has_report_permission(request.user):
            logger.warning(
                f"Пользователь {request.user} получил отказ в доступе к отчёту "
                f"'{self.report_code}' (действие: {self.report_action})"
            )
            return ReportAccessService.deny_response(request, self.report_code or "")
        return super().dispatch(request, *args, **kwargs)


def report_access_required(report_code: str, action: str = "view"):
    """Декоратор FBV для проверки прав доступа к отчёту (view / export)."""

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if action == "export":
                allowed = ReportAccessService.can_export_report(request.user, report_code)
            else:
                allowed = ReportAccessService.can_view_report(request.user, report_code)
            if not allowed:
                logger.warning(
                    f"Пользователь {request.user} получил отказ в доступе к отчёту "
                    f"'{report_code}' (действие: {action})"
                )
                return ReportAccessService.deny_response(request, report_code)
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
