from django.contrib import messages
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import CreateView, ListView, UpdateView

from contracts_app.forms import ContractUserAccessForm
from contracts_app.models import Contract, ContractUserAccess, TypeContract
from contracts_app.services.access import ContractAccessMixin, ContractAccessService
from core import logger
from customers_app.models import AccessLevel, Counteragent


class ContractAccessListView(ContractAccessMixin, ListView):
    """Панель настройки персонального доступа к договорам и уровней по типам (Настройки портала)."""

    model = ContractUserAccess
    template_name = 'contracts_app/access_manage.html'
    context_object_name = 'access_profiles'
    contract_action = 'manage'

    def get_queryset(self):
        qs = (
            ContractUserAccess.objects.select_related(
                'user',
                'user__user_work_profile',
                'user__user_work_profile__job',
                'max_access_level',
                'updated_by',
            )
            .prefetch_related(
                'allowed_types',
                'allowed_counteragents',
                'denied_types',
                'denied_counteragents',
            )
            .order_by('-is_active', 'user__last_name', 'user__first_name')
        )
        q_str = (self.request.GET.get('q') or '').strip()
        if q_str:
            qs = qs.filter(
                Q(user__last_name__icontains=q_str)
                | Q(user__first_name__icontains=q_str)
                | Q(user__username__icontains=q_str)
                | Q(comment__icontains=q_str)
            )
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        all_profiles = ContractUserAccess.objects.all()
        type_contracts = (
            TypeContract.objects.select_related('default_access')
            .annotate(contracts_count=Count('contract'))
            .order_by('type_contract')
        )
        context.update(
            {
                'title': 'Настройка доступа к договорам',
                'search_query': (self.request.GET.get('q') or '').strip(),
                'type_contracts': type_contracts,
                'access_levels': AccessLevel.objects.all().order_by('level'),
                'stats': {
                    'total_profiles': all_profiles.count(),
                    'active_profiles': all_profiles.filter(is_active=True).count(),
                    'edit_profiles': all_profiles.filter(is_active=True, can_edit=True).count(),
                    'delete_profiles': all_profiles.filter(is_active=True, can_delete=True).count(),
                },
            }
        )
        return context


class ContractAccessCreateView(ContractAccessMixin, CreateView):
    """Добавление персонального профиля доступа к договорам."""

    model = ContractUserAccess
    form_class = ContractUserAccessForm
    template_name = 'contracts_app/access_form.html'
    contract_action = 'manage'
    success_url = reverse_lazy('contracts_app:access_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Добавить доступ к договорам'
        context['is_edit'] = False
        return context

    def form_valid(self, form):
        obj = form.save(commit=False)
        obj.updated_by = self.request.user
        obj.save()
        form.save_m2m()
        ContractAccessService.clear_cache(obj.user)
        logger.info(f'{self.request.user} выдал доступ к договорам сотруднику {obj.user}')
        messages.success(self.request, f'Доступ к договорам для {obj.user} успешно настроен.')
        return redirect(self.success_url)


class ContractAccessUpdateView(ContractAccessMixin, UpdateView):
    """Редактирование персонального профиля доступа к договорам."""

    model = ContractUserAccess
    form_class = ContractUserAccessForm
    template_name = 'contracts_app/access_form.html'
    contract_action = 'manage'
    success_url = reverse_lazy('contracts_app:access_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = f'Доступ к договорам: {self.object.user}'
        context['is_edit'] = True
        return context

    def form_valid(self, form):
        obj = form.save(commit=False)
        obj.updated_by = self.request.user
        obj.save()
        form.save_m2m()
        ContractAccessService.clear_cache(obj.user)
        logger.info(f'{self.request.user} обновил доступ к договорам для {obj.user}')
        messages.success(self.request, f'Права доступа для {obj.user} обновлены.')
        return redirect(self.success_url)


class ContractAccessToggleView(ContractAccessMixin, View):
    """Быстрое включение/отключение доступа сотрудника к договорам."""

    contract_action = 'manage'

    def post(self, request, pk):
        profile = get_object_or_404(ContractUserAccess, pk=pk)
        profile.is_active = not profile.is_active
        profile.updated_by = request.user
        profile.save(update_fields=['is_active', 'updated_by', 'updated_at'])
        ContractAccessService.clear_cache(profile.user)
        logger.info(f'{request.user} переключил доступ к договорам для {profile.user} -> {profile.is_active}')
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'ok': True, 'is_active': profile.is_active})
        state_label = 'активирован' if profile.is_active else 'приостановлен'
        messages.success(request, f'Доступ для {profile.user} {state_label}.')
        return redirect(reverse('contracts_app:access_list'))


class ContractAccessDeleteView(ContractAccessMixin, View):
    """Удаление персонального профиля доступа сотрудника."""

    contract_action = 'manage'

    def post(self, request, pk):
        profile = get_object_or_404(ContractUserAccess, pk=pk)
        target_user = profile.user
        profile.delete()
        ContractAccessService.clear_cache(target_user)
        logger.info(f'{request.user} удалил профиль доступа к договорам для {target_user}')
        messages.success(request, f'Доступ к договорам для {target_user} удалён.')
        return redirect(reverse('contracts_app:access_list'))


class TypeContractAccessBulkSaveView(ContractAccessMixin, View):
    """Сохранение уровня доступа по умолчанию для всех типов договоров."""

    contract_action = 'manage'

    def post(self, request):
        valid_level_ids = set(AccessLevel.objects.values_list('pk', flat=True))
        updated_count = 0
        for tc in TypeContract.objects.all():
            raw_val = request.POST.get(f'type_access_{tc.pk}', '')
            new_access_id = int(raw_val) if raw_val.isdigit() and int(raw_val) in valid_level_ids else None
            if tc.default_access_id != new_access_id:
                tc.default_access_id = new_access_id
                tc.save(update_fields=['default_access'])
                updated_count += 1
        logger.info(f'{request.user} обновил уровни по умолчанию для типов договоров (изменено: {updated_count})')
        messages.success(request, f'Уровни доступа по типам договоров сохранены (обновлено типов: {updated_count}).')
        return redirect(f"{reverse('contracts_app:access_list')}?tab=types")


class TypeContractSyncExistingView(ContractAccessMixin, View):
    """Массовое применение уровня доступа типа к уже существующим договорам этого типа."""

    contract_action = 'manage'

    def post(self, request, pk):
        tc = get_object_or_404(TypeContract, pk=pk)
        if not tc.default_access_id:
            messages.warning(request, f'Для типа «{tc.type_contract}» не задан уровень доступа по умолчанию.')
            return redirect(f"{reverse('contracts_app:access_list')}?tab=types")
        updated = Contract.objects.filter(
            Q(type_of_contract_id=tc.pk) | Q(parent_category__type_of_contract_id=tc.pk)
        ).update(access_id=tc.default_access_id)
        logger.info(
            f'{request.user} применил уровень «{tc.default_access}» к {updated} договорам типа «{tc.type_contract}»'
        )
        messages.success(
            request,
            f'Уровень «{tc.default_access.name}» применён к существующим договорам типа «{tc.type_contract}» ({updated} шт.).',
        )
        return redirect(f"{reverse('contracts_app:access_list')}?tab=types")


class CounteragentAutocompleteView(ContractAccessMixin, View):
    """JSON-поиск контрагентов для Select2 AJAX в настройках доступа."""

    contract_action = 'manage'

    def get(self, request):
        q = (request.GET.get('q') or '').strip()
        qs = Counteragent.objects.all().order_by('short_name', 'pk')
        if q:
            qs = qs.filter(
                Q(short_name__icontains=q) | Q(full_name__icontains=q) | Q(inn__icontains=q)
            )
        results = []
        for item in qs[:30]:
            label = item.short_name or item.full_name or f'Контрагент #{item.pk}'
            if item.inn:
                label = f'{label} (ИНН {item.inn})'
            results.append({'id': item.pk, 'text': label})
        return JsonResponse({'results': results})
