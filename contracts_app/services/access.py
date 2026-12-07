from django.contrib.auth.views import redirect_to_login
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render

from contracts_app.models import Contract, ContractUserAccess
from core import logger
from customers_app.models import AccessLevel


_PROFILE_CACHE_ATTR = '_contract_access_profile_cache'


class ContractAccessService:
    """Единая точка расчёта и проверки прав доступа сотрудников к договорам."""

    @classmethod
    def clear_cache(cls, user):
        """Сбрасывает кэш профиля доступа на объекте пользователя."""
        if user is not None and hasattr(user, _PROFILE_CACHE_ATTR):
            delattr(user, _PROFILE_CACHE_ATTR)

    @classmethod
    def get_profile(cls, user):
        """Возвращает активный профиль ContractUserAccess пользователя или None."""
        if not user or getattr(user, 'is_anonymous', True):
            return None
        if hasattr(user, _PROFILE_CACHE_ATTR):
            return getattr(user, _PROFILE_CACHE_ATTR)
        profile = (
            ContractUserAccess.objects.select_related('max_access_level')
            .prefetch_related(
                'allowed_types',
                'allowed_counteragents',
                'denied_types',
                'denied_counteragents',
            )
            .filter(user_id=user.pk, is_active=True)
            .first()
        )
        setattr(user, _PROFILE_CACHE_ATTR, profile)
        return profile

    @classmethod
    def get_default_fallback_level(cls) -> int:
        """Возвращает числовое значение самого открытого уровня (по умолчанию 4)."""
        level_val = AccessLevel.objects.order_by('-level').values_list('level', flat=True).first()
        return level_val if level_val is not None else 4

    @classmethod
    def can_manage_access(cls, user) -> bool:
        return bool(user and getattr(user, 'is_authenticated', False) and user.is_superuser)

    @classmethod
    def can_view_contracts(cls, user) -> bool:
        if not user or not getattr(user, 'is_authenticated', False):
            return False
        if user.is_superuser:
            return True
        profile = cls.get_profile(user)
        return bool(profile and profile.can_view)

    @classmethod
    def can_add_contract(cls, user) -> bool:
        if not user or not getattr(user, 'is_authenticated', False):
            return False
        if user.is_superuser:
            return True
        profile = cls.get_profile(user)
        return bool(profile and profile.can_add)

    @classmethod
    def can_edit_contracts(cls, user) -> bool:
        if not user or not getattr(user, 'is_authenticated', False):
            return False
        if user.is_superuser:
            return True
        profile = cls.get_profile(user)
        return bool(profile and profile.can_view and profile.can_edit)

    @classmethod
    def can_delete_contracts(cls, user) -> bool:
        if not user or not getattr(user, 'is_authenticated', False):
            return False
        if user.is_superuser:
            return True
        profile = cls.get_profile(user)
        return bool(profile and profile.can_view and profile.can_delete)

    @classmethod
    def can_view_reports(cls, user) -> bool:
        if not user or not getattr(user, 'is_authenticated', False):
            return False
        if user.is_superuser:
            return True
        profile = cls.get_profile(user)
        return bool(profile and profile.can_view and profile.can_report)

    @classmethod
    def build_contract_q(cls, user) -> Q:
        """Строит Q-объект фильтрации договоров на основании ContractUserAccess."""
        if not user or not getattr(user, 'is_authenticated', False):
            return Q(pk__in=[])
        if user.is_superuser:
            return Q()

        profile = cls.get_profile(user)
        if not profile or not profile.can_view:
            return Q(pk__in=[])

        allowed_type_ids = list(profile.allowed_types.values_list('pk', flat=True))
        allowed_ca_ids = list(profile.allowed_counteragents.values_list('pk', flat=True))
        denied_type_ids = list(profile.denied_types.values_list('pk', flat=True))
        denied_ca_ids = list(profile.denied_counteragents.values_list('pk', flat=True))

        if profile.access_scope == ContractUserAccess.SCOPE_ALL:
            scope_q = Q()
        elif profile.access_scope == ContractUserAccess.SCOPE_ONLY_SELECTED:
            scope_q = Q()
            has_selector = False
            if allowed_type_ids:
                scope_q |= Q(type_of_contract_id__in=allowed_type_ids)
                has_selector = True
            if allowed_ca_ids:
                scope_q |= Q(contract_counteragent_id__in=allowed_ca_ids)
                has_selector = True
            if not has_selector:
                return Q(pk__in=[])
        else:
            # SCOPE_BY_LEVEL: уровень договора >= max_access_level + точечные расширения
            min_level = (
                profile.max_access_level.level
                if profile.max_access_level_id is not None
                else cls.get_default_fallback_level()
            )
            scope_q = Q(access__level__gte=min_level)
            if allowed_type_ids:
                scope_q |= Q(type_of_contract_id__in=allowed_type_ids)
            if allowed_ca_ids:
                scope_q |= Q(contract_counteragent_id__in=allowed_ca_ids)

        q = scope_q
        if not profile.can_view_unpublished:
            q = q & Q(allowed_placed=True)

        if denied_type_ids:
            q = q & ~Q(type_of_contract_id__in=denied_type_ids)
        if denied_ca_ids:
            q = q & ~Q(contract_counteragent_id__in=denied_ca_ids)

        return q

    @classmethod
    def filter_queryset(cls, qs, user):
        """Фильтрует QuerySet договоров по правам пользователя."""
        return qs.filter(cls.build_contract_q(user))

    @classmethod
    def can_view_contract(cls, user, contract) -> bool:
        if not contract or not cls.can_view_contracts(user):
            return False
        if user.is_superuser:
            return True
        return Contract.objects.filter(cls.build_contract_q(user), pk=contract.pk).exists()

    @classmethod
    def can_edit_contract(cls, user, contract) -> bool:
        return cls.can_edit_contracts(user) and cls.can_view_contract(user, contract)

    @classmethod
    def can_delete_contract(cls, user, contract) -> bool:
        return cls.can_delete_contracts(user) and cls.can_view_contract(user, contract)

    @classmethod
    def get_permissions_context(cls, user, contract=None) -> dict:
        if contract is not None:
            can_view_obj = cls.can_view_contract(user, contract)
            return {
                'can_view': can_view_obj,
                'can_add': cls.can_add_contract(user),
                'can_edit': cls.can_edit_contracts(user) and can_view_obj,
                'can_delete': cls.can_delete_contracts(user) and can_view_obj,
                'can_report': cls.can_view_reports(user),
                'can_manage_access': cls.can_manage_access(user),
            }
        return {
            'can_view': cls.can_view_contracts(user),
            'can_add': cls.can_add_contract(user),
            'can_edit': cls.can_edit_contracts(user),
            'can_delete': cls.can_delete_contracts(user),
            'can_report': cls.can_view_reports(user),
            'can_manage_access': cls.can_manage_access(user),
        }


class ContractAccessMixin:
    """Миксин проверки персонального доступа к разделу договоров."""

    contract_action = 'view'

    def _has_action_permission(self, user) -> bool:
        action = self.contract_action
        if action == 'view':
            return ContractAccessService.can_view_contracts(user)
        if action == 'add':
            return ContractAccessService.can_add_contract(user)
        if action == 'edit':
            return ContractAccessService.can_edit_contracts(user)
        if action == 'delete':
            return ContractAccessService.can_delete_contracts(user)
        if action == 'report':
            return ContractAccessService.can_view_reports(user)
        if action == 'manage':
            return ContractAccessService.can_manage_access(user)
        return False

    def handle_no_contract_access(self, request):
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'error': 'Доступ к разделу договоров ограничен.'}, status=403)
        return render(request, 'library_app/403.html', {'title': 'Доступ ограничен'}, status=403)

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not self._has_action_permission(request.user):
            logger.warning(
                f'Пользователь {request.user} получил отказ в доступе к договорам (действие: {self.contract_action})'
            )
            return self.handle_no_contract_access(request)
        return super().dispatch(request, *args, **kwargs)
