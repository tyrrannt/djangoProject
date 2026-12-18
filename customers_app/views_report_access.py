"""Представления управления правами доступа к отчётам портала."""

from django import forms
from django.contrib import messages
from django.contrib.auth.models import Group
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import CreateView, ListView, UpdateView

from core import logger
from customers_app.models import DataBaseUser, ReportAccessItem, ReportUserAccess
from customers_app.services.report_access import ReportAccessMixin, ReportAccessService


class ReportUserAccessForm(forms.ModelForm):
    """Форма создания/редактирования персонального профиля доступа к отчётам."""

    class Meta:
        model = ReportUserAccess
        fields = [
            "user",
            "is_active",
            "access_scope",
            "can_export",
            "allowed_reports",
            "denied_reports",
            "comment",
        ]
        widgets = {
            "user": forms.Select(attrs={"class": "form-select"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "access_scope": forms.Select(attrs={"class": "form-select"}),
            "can_export": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "allowed_reports": forms.CheckboxSelectMultiple(),
            "denied_reports": forms.CheckboxSelectMultiple(),
            "comment": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Основание выдачи прав (приказ, должность, задача...)",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        active_reports = ReportAccessItem.objects.filter(is_active=True).order_by(
            "sort_order", "category", "name"
        )
        self.fields["allowed_reports"].queryset = active_reports
        self.fields["denied_reports"].queryset = active_reports
        if self.instance and self.instance.pk:
            self.fields["user"].queryset = DataBaseUser.objects.filter(pk=self.instance.user_id)
            self.fields["user"].disabled = True
        else:
            existing_user_ids = ReportUserAccess.objects.values_list("user_id", flat=True)
            self.fields["user"].queryset = (
                DataBaseUser.objects.filter(is_active=True)
                .exclude(pk__in=existing_user_ids)
                .order_by("last_name", "first_name", "surname")
            )


class ReportAccessListView(ReportAccessMixin, ListView):
    """Панель настройки доступа к отчётам: персональные профили и реестр отчётов."""

    model = ReportUserAccess
    template_name = "customers_app/report_access_manage.html"
    context_object_name = "access_profiles"
    report_action = "manage"

    def get_queryset(self):
        qs = (
            ReportUserAccess.objects.select_related(
                "user",
                "user__user_work_profile",
                "user__user_work_profile__job",
                "updated_by",
            )
            .prefetch_related("allowed_reports", "denied_reports")
            .order_by("-is_active", "user__last_name", "user__first_name")
        )
        q_str = (self.request.GET.get("q") or "").strip()
        if q_str:
            qs = qs.filter(
                Q(user__last_name__icontains=q_str)
                | Q(user__first_name__icontains=q_str)
                | Q(user__surname__icontains=q_str)
                | Q(user__username__icontains=q_str)
                | Q(comment__icontains=q_str)
            )
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        all_profiles = ReportUserAccess.objects.all()
        report_items = (
            ReportAccessItem.objects.prefetch_related("default_groups")
            .order_by("sort_order", "category", "name")
        )
        all_groups = Group.objects.all().order_by("name")
        active_tab = self.request.GET.get("tab") or "profiles"
        total_reports = report_items.filter(is_active=True).count()
        open_reports = report_items.filter(
            is_active=True, default_policy=ReportAccessItem.POLICY_ALL
        ).count()
        context.update(
            {
                "title": "Настройка доступа к отчётам",
                "search_query": (self.request.GET.get("q") or "").strip(),
                "active_tab": active_tab,
                "report_items": report_items,
                "all_groups": all_groups,
                "policy_choices": ReportAccessItem.POLICY_CHOICES,
                "stats": {
                    "total_profiles": all_profiles.count(),
                    "active_profiles": all_profiles.filter(is_active=True).count(),
                    "total_reports": total_reports,
                    "open_reports": open_reports,
                    "restricted_reports": total_reports - open_reports,
                },
            }
        )
        return context


def _extract_selected_ids(raw_value):
    """Извлекает множество int-идентификаторов из значения поля ManyToMany формы."""
    if not raw_value:
        return set()
    result = set()
    for v in raw_value:
        try:
            result.add(int(getattr(v, "pk", v)))
        except (TypeError, ValueError):
            continue
    return result


def _build_grouped_report_items(form):
    """Группирует активные отчёты по категориям с сохранением порядка и выбранных значений."""
    active_reports = list(
        ReportAccessItem.objects.filter(is_active=True).order_by(
            "sort_order", "category", "name"
        )
    )
    grouped = {}
    for item in active_reports:
        cat = (item.category or "Прочие").strip()
        grouped.setdefault(cat, []).append(item)

    grouped_reports = [{"category": cat, "items": items} for cat, items in grouped.items()]
    return {
        "grouped_reports": grouped_reports,
        "selected_allowed_ids": _extract_selected_ids(form["allowed_reports"].value()),
        "selected_denied_ids": _extract_selected_ids(form["denied_reports"].value()),
        "total_reports_count": len(active_reports),
    }


class ReportAccessCreateView(ReportAccessMixin, CreateView):
    """Добавление персонального профиля доступа к отчётам."""

    model = ReportUserAccess
    form_class = ReportUserAccessForm
    template_name = "customers_app/report_access_form.html"
    report_action = "manage"
    success_url = reverse_lazy("customers_app:report_access_list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = "Добавить доступ к отчётам"
        context["is_edit"] = False
        context.update(_build_grouped_report_items(context["form"]))
        return context

    def form_valid(self, form):
        obj = form.save(commit=False)
        obj.updated_by = self.request.user
        obj.save()
        form.save_m2m()
        ReportAccessService.clear_cache(obj.user)
        logger.info(f"{self.request.user} настроил доступ к отчётам для {obj.user}")
        messages.success(self.request, f"Доступ к отчётам для {obj.user} успешно настроен.")
        return redirect(self.success_url)


class ReportAccessUpdateView(ReportAccessMixin, UpdateView):
    """Редактирование персонального профиля доступа к отчётам."""

    model = ReportUserAccess
    form_class = ReportUserAccessForm
    template_name = "customers_app/report_access_form.html"
    report_action = "manage"
    success_url = reverse_lazy("customers_app:report_access_list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = f"Доступ к отчётам: {self.object.user}"
        context["is_edit"] = True
        context.update(_build_grouped_report_items(context["form"]))
        return context

    def form_valid(self, form):
        obj = form.save(commit=False)
        obj.updated_by = self.request.user
        obj.save()
        form.save_m2m()
        ReportAccessService.clear_cache(obj.user)
        logger.info(f"{self.request.user} обновил доступ к отчётам для {obj.user}")
        messages.success(self.request, f"Права доступа для {obj.user} обновлены.")
        return redirect(self.success_url)


class ReportAccessToggleView(ReportAccessMixin, View):
    """Быстрое включение/отключение персонального профиля доступа."""

    report_action = "manage"

    def post(self, request, pk):
        profile = get_object_or_404(ReportUserAccess, pk=pk)
        profile.is_active = not profile.is_active
        profile.updated_by = request.user
        profile.save(update_fields=["is_active", "updated_by", "updated_at"])
        ReportAccessService.clear_cache(profile.user)
        logger.info(
            f"{request.user} переключил доступ к отчётам для {profile.user} -> {profile.is_active}"
        )
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse({"ok": True, "is_active": profile.is_active})
        state_label = "активирован" if profile.is_active else "приостановлен"
        messages.success(request, f"Доступ к отчётам для {profile.user} {state_label}.")
        return redirect(reverse("customers_app:report_access_list"))


class ReportAccessDeleteView(ReportAccessMixin, View):
    """Удаление персонального профиля доступа к отчётам."""

    report_action = "manage"

    def post(self, request, pk):
        profile = get_object_or_404(ReportUserAccess, pk=pk)
        target_user = profile.user
        profile.delete()
        ReportAccessService.clear_cache(target_user)
        logger.info(f"{request.user} удалил профиль доступа к отчётам для {target_user}")
        messages.success(request, f"Персональный профиль доступа для {target_user} удалён.")
        return redirect(reverse("customers_app:report_access_list"))


class ReportItemPolicyUpdateView(ReportAccessMixin, View):
    """Обновление политики по умолчанию и разрешённых групп для одного отчёта."""

    report_action = "manage"

    def post(self, request, pk):
        item = get_object_or_404(ReportAccessItem, pk=pk)
        policy = request.POST.get("default_policy", ReportAccessItem.POLICY_DENIED)
        if policy in (ReportAccessItem.POLICY_DENIED, ReportAccessItem.POLICY_ALL):
            item.default_policy = policy
        item.save(update_fields=["default_policy", "updated_at"])

        group_ids = [int(gid) for gid in request.POST.getlist("default_groups") if str(gid).isdigit()]
        item.default_groups.set(Group.objects.filter(pk__in=group_ids))
        logger.info(
            f"{request.user} обновил политику отчёта '{item.code}': policy={item.default_policy}, groups={group_ids}"
        )
        messages.success(request, f"Настройки доступа для отчёта «{item.name}» сохранены.")
        return redirect(f"{reverse('customers_app:report_access_list')}?tab=catalog")


class ReportItemsBulkPolicyView(ReportAccessMixin, View):
    """Массовое открытие всех отчётов всем или возврат к политике по умолчанию (denied)."""

    report_action = "manage"

    def post(self, request):
        policy = request.POST.get("default_policy", "")
        if policy not in (ReportAccessItem.POLICY_DENIED, ReportAccessItem.POLICY_ALL):
            messages.error(request, "Указана некорректная политика доступа.")
            return redirect(f"{reverse('customers_app:report_access_list')}?tab=catalog")

        updated = ReportAccessItem.objects.filter(is_active=True).update(default_policy=policy)
        logger.info(
            f"{request.user} массово применил политику '{policy}' к {updated} отчётам"
        )
        if policy == ReportAccessItem.POLICY_ALL:
            messages.success(
                request,
                f"Все активные отчёты ({updated}) открыты всем авторизованным сотрудникам.",
            )
        else:
            messages.success(
                request,
                f"Все активные отчёты ({updated}) переведены в режим доступа по назначению.",
            )
        return redirect(f"{reverse('customers_app:report_access_list')}?tab=catalog")


class ReportItemCreateView(ReportAccessMixin, View):
    """Добавление нового отчёта в реестр доступа."""

    report_action = "manage"

    def post(self, request):
        code = (request.POST.get("code") or "").strip().lower()
        name = (request.POST.get("name") or "").strip()
        category = (request.POST.get("category") or "Прочие отчёты").strip()
        url_name = (request.POST.get("url_name") or "").strip()
        policy = request.POST.get("default_policy", ReportAccessItem.POLICY_DENIED)
        if policy not in (ReportAccessItem.POLICY_DENIED, ReportAccessItem.POLICY_ALL):
            policy = ReportAccessItem.POLICY_DENIED

        if not code or not name:
            messages.error(request, "Укажите код и наименование отчёта.")
            return redirect(f"{reverse('customers_app:report_access_list')}?tab=catalog")

        if ReportAccessItem.objects.filter(code=code).exists():
            messages.error(request, f"Отчёт с кодом «{code}» уже существует в реестре.")
            return redirect(f"{reverse('customers_app:report_access_list')}?tab=catalog")

        ReportAccessItem.objects.create(
            code=code,
            name=name,
            category=category,
            url_name=url_name,
            default_policy=policy,
            sort_order=200,
        )
        logger.info(f"{request.user} добавил отчёт '{code}' ({name}) в реестр доступа")
        messages.success(request, f"Отчёт «{name}» ({code}) добавлен в реестр.")
        return redirect(f"{reverse('customers_app:report_access_list')}?tab=catalog")
