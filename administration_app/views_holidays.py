# -*- coding: utf-8 -*-
"""Веб-интерфейс и JSON API управления праздничным оформлением портала БАРКОЛ."""

import json
import uuid
from typing import Any, Dict, List, Optional

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from administration_app.models import PortalHoliday


def _format_rule_label(obj: PortalHoliday) -> str:
    if obj.date_rule == "fixed" and obj.start_month and obj.start_day:
        return f"{obj.start_day:02d}.{obj.start_month:02d}"
    if obj.date_rule == "range" and obj.start_month and obj.start_day and obj.end_month and obj.end_day:
        return f"{obj.start_day:02d}.{obj.start_month:02d} — {obj.end_day:02d}.{obj.end_month:02d}"
    if obj.date_rule == "nth_weekday" and obj.start_month and obj.weekday is not None and obj.nth_week:
        wd_name = dict(PortalHoliday.WEEKDAY_CHOICES).get(obj.weekday, str(obj.weekday))
        week_lbl = "посл." if obj.nth_week == -1 else f"{obj.nth_week}-й"
        return f"{week_lbl} {wd_name.lower()} ({obj.start_month:02d})"
    if obj.date_rule == "day_of_year" and obj.day_of_year_num:
        return f"{obj.day_of_year_num}-й день года"
    return obj.get_date_rule_display()


def _serialize_holiday(obj: PortalHoliday) -> Dict[str, Any]:
    return {
        "id": obj.pk,
        "name": obj.name,
        "slug": obj.slug,
        "badge_text": obj.badge_text,
        "icon": obj.icon,
        "is_active": bool(obj.is_active),
        "date_rule": obj.date_rule,
        "rule_label": _format_rule_label(obj),
        "start_month": obj.start_month,
        "start_day": obj.start_day,
        "end_month": obj.end_month,
        "end_day": obj.end_day,
        "weekday": obj.weekday,
        "nth_week": obj.nth_week,
        "day_of_year_num": obj.day_of_year_num,
        "effect": obj.effect,
        "effect_label": obj.get_effect_display(),
        "intensity": obj.intensity,
        "intensity_label": obj.get_intensity_display(),
        "has_garland": bool(obj.has_garland),
        "has_victory_ribbon": bool(obj.has_victory_ribbon),
        "accent": obj.accent,
        "target_keywords": obj.target_keywords or "",
        "is_personal": bool((obj.target_keywords or "").strip()),
        "priority": obj.priority,
    }


def _to_opt_int(val: Any) -> Optional[int]:
    if val is None or str(val).strip() == "":
        return None
    return int(str(val).strip())


@login_required
def holidays_list_view(request):
    """Страница управления праздничным оформлением и спецэффектами (только superuser)."""
    if not request.user.is_superuser:
        raise PermissionDenied("Доступ разрешён только администраторам портала.")

    qs = list(PortalHoliday.objects.all().order_by("-priority", "start_month", "start_day", "name"))
    holidays: List[Dict[str, Any]] = [_serialize_holiday(h) for h in qs]

    total_count = len(holidays)
    active_count = sum(1 for h in holidays if h["is_active"])
    pro_count = sum(1 for h in holidays if h["is_personal"])
    general_count = total_count - pro_count

    context = {
        "title": "Праздничное оформление портала",
        "holidays": holidays,
        "holidays_json": json.dumps(holidays, ensure_ascii=False),
        "total_count": total_count,
        "active_count": active_count,
        "general_count": general_count,
        "pro_count": pro_count,
        "date_rule_choices": PortalHoliday.DATE_RULE_CHOICES,
        "weekday_choices": PortalHoliday.WEEKDAY_CHOICES,
        "effect_choices": PortalHoliday.EFFECT_CHOICES,
        "intensity_choices": PortalHoliday.INTENSITY_CHOICES,
        "accent_choices": PortalHoliday.ACCENT_CHOICES,
    }
    return render(request, "administration_app/holidays_list.html", context)


@login_required
@require_POST
def holidays_save_api(request):
    """Создаёт или обновляет запись праздничного оформления (JSON API)."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "detail": "Доступ запрещён."}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"ok": False, "detail": "Некорректный JSON."}, status=400)

    name = str(payload.get("name") or "").strip()[:150]
    badge_text = str(payload.get("badge_text") or "").strip()[:60]
    if not name or not badge_text:
        return JsonResponse({"ok": False, "detail": "Заполните название и короткий текст на пилюле."}, status=400)

    pk = _to_opt_int(payload.get("id"))
    if pk:
        obj = get_object_or_404(PortalHoliday, pk=pk)
    else:
        obj = PortalHoliday()

    raw_slug = str(payload.get("slug") or "").strip()
    if raw_slug:
        slug_val = slugify(raw_slug)[:64]
    elif obj.slug:
        slug_val = obj.slug
    else:
        base_slug = slugify(name)[:50] or "holiday"
        slug_val = f"{base_slug}-{uuid.uuid4().hex[:6]}"

    if not slug_val:
        return JsonResponse({"ok": False, "detail": "Некорректный код (slug)."}, status=400)

    dup_qs = PortalHoliday.objects.filter(slug=slug_val)
    if obj.pk:
        dup_qs = dup_qs.exclude(pk=obj.pk)
    if dup_qs.exists():
        return JsonResponse({"ok": False, "detail": f"Праздник с кодом «{slug_val}» уже существует."}, status=400)

    date_rule = str(payload.get("date_rule") or "fixed")
    if date_rule not in dict(PortalHoliday.DATE_RULE_CHOICES):
        return JsonResponse({"ok": False, "detail": "Некорректное правило даты."}, status=400)

    effect = str(payload.get("effect") or "sparkles")
    if effect not in dict(PortalHoliday.EFFECT_CHOICES):
        effect = "sparkles"

    intensity = str(payload.get("intensity") or "medium")
    if intensity not in dict(PortalHoliday.INTENSITY_CHOICES):
        intensity = "medium"

    accent = str(payload.get("accent") or "sky")
    if accent not in dict(PortalHoliday.ACCENT_CHOICES):
        accent = "sky"

    try:
        start_month = _to_opt_int(payload.get("start_month"))
        start_day = _to_opt_int(payload.get("start_day"))
        end_month = _to_opt_int(payload.get("end_month"))
        end_day = _to_opt_int(payload.get("end_day"))
        weekday = _to_opt_int(payload.get("weekday"))
        nth_week = _to_opt_int(payload.get("nth_week"))
        day_of_year_num = _to_opt_int(payload.get("day_of_year_num"))
        priority = _to_opt_int(payload.get("priority"))
    except ValueError:
        return JsonResponse({"ok": False, "detail": "Числовые поля должны содержать целые числа."}, status=400)

    obj.name = name
    obj.slug = slug_val
    obj.badge_text = badge_text
    obj.icon = (str(payload.get("icon") or "🎉").strip() or "🎉")[:16]
    obj.is_active = bool(payload.get("is_active", True))
    obj.date_rule = date_rule
    obj.start_month = start_month
    obj.start_day = start_day
    obj.end_month = end_month
    obj.end_day = end_day
    obj.weekday = weekday
    obj.nth_week = nth_week
    obj.day_of_year_num = day_of_year_num
    obj.effect = effect
    obj.intensity = intensity
    obj.accent = accent
    obj.has_garland = bool(payload.get("has_garland", False))
    obj.has_victory_ribbon = bool(payload.get("has_victory_ribbon", False))
    obj.target_keywords = str(payload.get("target_keywords") or "").strip()
    obj.priority = max(0, min(999, priority if priority is not None else 50))
    obj.save()

    return JsonResponse({"ok": True, "holiday": _serialize_holiday(obj)})


@login_required
@require_POST
def holidays_toggle_api(request, pk: int):
    """Мгновенно включает/выключает праздник."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "detail": "Доступ запрещён."}, status=403)

    obj = get_object_or_404(PortalHoliday, pk=pk)
    obj.is_active = not obj.is_active
    obj.save(update_fields=["is_active", "updated_at"])
    return JsonResponse({"ok": True, "id": obj.pk, "is_active": obj.is_active})


@login_required
def holidays_preview_redirect(request, slug: str):
    """Перенаправляет на страницу профиля текущего пользователя с параметром предпросмотра."""
    if not request.user.is_superuser:
        raise PermissionDenied("Доступ разрешён только администраторам портала.")
    profile_url = reverse("customers_app:profile", args=[request.user.pk])
    return redirect(f"{profile_url}?holiday_preview={slug}")


@login_required
@require_POST
def holidays_delete_api(request, pk: int):
    """Удаляет праздник из базы."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "detail": "Доступ запрещён."}, status=403)

    obj = get_object_or_404(PortalHoliday, pk=pk)
    obj.delete()
    return JsonResponse({"ok": True, "id": pk})
