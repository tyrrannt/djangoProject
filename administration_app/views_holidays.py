# -*- coding: utf-8 -*-
"""Веб-интерфейс и JSON API управления праздничным оформлением портала БАРКОЛ."""

import datetime
import json
import uuid
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core import mail as django_mail
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import strip_tags
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from administration_app.email_templates_service import (
    apply_template_vars,
    render_corporate_email,
    request_ai_greeting,
)
from administration_app.models import PortalEmailTemplate, PortalHoliday


SYSTEM_EMAIL_TEMPLATES: List[Dict[str, Any]] = [
    {
        "key": "hr_trip",
        "name": "Направление / служебная записка",
        "module": "Служебные записки",
        "template_name": "hrdepartment_app/email_template.html",
        "file_path": "hrdepartment_app/templates/hrdepartment_app/email_template.html",
        "variants": [],
    },
    {
        "key": "hr_cancel",
        "name": "Отмена служебной записки",
        "module": "Служебные записки",
        "template_name": "hrdepartment_app/email_cancel_bpmemo.html",
        "file_path": "hrdepartment_app/templates/hrdepartment_app/email_cancel_bpmemo.html",
        "variants": [],
    },
    {
        "key": "hr_change",
        "name": "Изменение служебной записки",
        "module": "Служебные записки",
        "template_name": "hrdepartment_app/email_change_bpmemo.html",
        "file_path": "hrdepartment_app/templates/hrdepartment_app/email_change_bpmemo.html",
        "variants": [],
    },
    {
        "key": "hr_team",
        "name": "Приказ о назначении бригады",
        "module": "Бригады (ИАС)",
        "template_name": "hrdepartment_app/creatingteam_email.html",
        "file_path": "hrdepartment_app/templates/hrdepartment_app/creatingteam_email.html",
        "variants": [],
    },
    {
        "key": "tasks_notify",
        "name": "Уведомления по поручениям",
        "module": "Поручения",
        "template_name": "tasks_app/emails/task_notification.html",
        "file_path": "tasks_app/templates/tasks_app/emails/task_notification.html",
        "variants": [
            {"value": "assigned", "label": "Новое поручение"},
            {"value": "deadline_reminder_24h", "label": "Напоминание за 24 ч"},
            {"value": "overdue", "label": "Просрочено"},
            {"value": "completed", "label": "Завершено"},
        ],
    },
    {
        "key": "tickets_notify",
        "name": "Уведомления СДС",
        "module": "СДС",
        "template_name": "tickets_app/email_notification.html",
        "file_path": "tickets_app/templates/tickets_app/email_notification.html",
        "variants": [
            {"value": "new", "label": "Новое обращение"},
            {"value": "assigned", "label": "Назначен ответственный"},
            {"value": "resolved", "label": "Обращение решено"},
            {"value": "message", "label": "Новый комментарий"},
        ],
    },
    {
        "key": "hr_birthday_legacy",
        "name": "День рождения (резервный HTML-шаблон)",
        "module": "Кадры (legacy)",
        "template_name": "hrdepartment_app/happy_birthday.html",
        "file_path": "hrdepartment_app/templates/hrdepartment_app/happy_birthday.html",
        "variants": [],
    },
]


def _get_system_template_meta(key: str) -> Optional[Dict[str, Any]]:
    for item in SYSTEM_EMAIL_TEMPLATES:
        if item["key"] == key:
            return item
    return None


def _render_system_email_sample(
    key: str,
    variant: str,
    user,
) -> Optional[Tuple[str, str, Dict[str, Any]]]:
    meta = _get_system_template_meta(key)
    if not meta:
        return None

    vars_map = _sample_vars_for_user(user)
    now = datetime.datetime.now()
    today_str = now.strftime("%d.%m.%Y")
    year_val = now.year
    fio = vars_map["fio"]
    first_name = vars_map["first_name"]
    surname = vars_map["surname"]

    if key == "hr_trip":
        subject = "Направление · Приказ № 125-К"
        ctx: Dict[str, Any] = {
            "greetings": "Уважаемый",
            "person": fio,
            "type_trip": "Командировка",
            "place": "г. Тюмень",
            "purpose_trip": "Техническое обслуживание ВС",
            "type_trip_variant": "командировке",
            "order_number": "125-К",
            "order_date": today_str,
            "delta": "5 дней",
            "period_from": today_str,
            "period_for": (now + datetime.timedelta(days=4)).strftime("%d.%m.%Y"),
            "accommodation": "Гостиница «Восток»",
            "type_trip_variant_second": "командировку",
            "person_executor": "Петрова А.А.",
            "person_distributor": "Сидоров В.В.",
            "type_trip_extension": "Продление согласовано в установленном порядке",
            "mail_to_copy": "hr@barkol.ru",
            "Year": year_val,
        }
    elif key == "hr_cancel":
        subject = "Отмена служебной записки · Приказ № 125-К"
        ctx = {
            "title": "Служебная записка № 42 (командировка)",
            "order_number": "125-К",
            "order_date": today_str,
            "reason_cancellation": "Перенос сроков плановых работ",
            "person_executor": "Петрова А.А.",
            "person_distributor": "Сидоров В.В.",
            "person_department_staff": "Кузнецова М.В.",
            "mail_to_copy": "hr@barkol.ru",
            "Year": year_val,
        }
    elif key == "hr_change":
        subject = "Изменение служебной записки · Приказ № 126-К"
        ctx = {
            "title": "Служебная записка № 43 (командировка)",
            "order_number": "126-К",
            "order_date": today_str,
            "message": "Изменена дата возвращения на <b>"
            + (now + datetime.timedelta(days=6)).strftime("%d.%m.%Y")
            + " г.</b>",
            "person_distributor": "Сидоров В.В.",
            "person_department_staff": "Кузнецова М.В.",
            "person_executor": "Петрова А.А.",
            "mail_to_copy": "hr@barkol.ru",
            "Year": year_val,
        }
    elif key == "hr_team":
        subject = "Официальное уведомление · Бригады"
        ctx = {
            "name": first_name,
            "surname": surname,
            "text": "Вы назначены старшим бригады на <b>ВС Ми-8Т</b> с " + today_str + ".",
            "sign": "С уважением, <i>Инженерно-авиационная служба</i>",
            "color": "#0284c7",
        }
    elif key == "tasks_notify":
        allowed = {"assigned", "deadline_reminder_24h", "overdue", "completed"}
        ev_type = variant if variant in allowed else "assigned"
        title_map = {
            "assigned": "Новое поручение",
            "deadline_reminder_24h": "Напоминание о сроке исполнения (24 ч)",
            "overdue": "Поручение просрочено",
            "completed": "Поручение выполнено",
        }
        status_map = {
            "assigned": "Назначено",
            "deadline_reminder_24h": "В работе",
            "overdue": "Просрочено",
            "completed": "Завершено",
        }
        task_user = SimpleNamespace(
            first_name=first_name,
            username=getattr(user, "username", "user"),
            title=fio,
            get_full_name=lambda: fio,
        )
        task_obj = SimpleNamespace(
            id=77,
            title="Подготовить сводку по готовности ВС",
            description="Сверить данные с отделами\nи загрузить итоговый отчёт на портал.",
            user=task_user,
            responsible=task_user,
            get_status_display=lambda: status_map.get(ev_type, "В работе"),
            get_priority_display=lambda: "Высокий",
            is_overdue=(ev_type == "overdue"),
            end_date=now + datetime.timedelta(days=2),
        )
        subject = title_map.get(ev_type, "Уведомление по поручению")
        ctx = {
            "event_type": ev_type,
            "event_title": subject,
            "user": task_user,
            "task": task_obj,
            "comment": "Просьба уделить повышенное внимание к сроку.",
            "task_url": "https://corp.barkol.ru/tasks/77/",
        }
    elif key == "tickets_notify":
        allowed = {"new", "assigned", "resolved", "message"}
        ev_type = variant if variant in allowed else "new"
        subj_map = {
            "new": "СДС #15 · Новое обращение",
            "assigned": "СДС #15 · Назначен ответственный",
            "resolved": "СДС #15 · Обращение решено",
            "message": "СДС #15 · Новый комментарий",
        }
        subject = subj_map.get(ev_type, "Уведомление СДС")
        ctx = {
            "event_type": ev_type,
            "ticket_pk": 15,
            "ticket_title": "Предложение по улучшению регламента",
            "author_name": fio,
            "sender_name": "Петрова А.А.",
            "new_message_text": "Обращение принято в работу, уточним детали до конца недели." if ev_type == "message" else "",
            "ticket_description": "Подробное описание добровольного сообщения для демонстрации вёрстки уведомления.",
            "ticket_url": "https://corp.barkol.ru/tickets/15/",
            "year": year_val,
        }
    else:
        subject = f"С днём рождения, {first_name} {surname}!"
        ctx = {
            "name": first_name,
            "surname": surname,
            "text": "Желаем крепкого здоровья, отличного настроения, чистого неба и новых профессиональных успехов!",
            "sign": "С уважением, коллектив авиакомпании «БАРКОЛ»",
        }

    html_out = render_to_string(meta["template_name"], ctx)
    return subject, html_out, meta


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


def _serialize_email_template(obj: PortalEmailTemplate) -> Dict[str, Any]:
    return {
        "id": obj.pk,
        "slug": obj.slug,
        "name": obj.name,
        "category": obj.category,
        "category_label": obj.get_category_display(),
        "subject": obj.subject,
        "headline": obj.headline,
        "body_text": obj.body_text,
        "button_text": obj.button_text or "",
        "button_url": obj.button_url or "",
        "signature": obj.signature or "",
        "use_ai_greeting": bool(obj.use_ai_greeting),
        "is_active": bool(obj.is_active),
    }


def _sample_vars_for_user(user) -> Dict[str, str]:
    first_name = (getattr(user, "first_name", "") or "Иван").strip()
    surname = (getattr(user, "surname", "") or "Иванович").strip()
    fio = (getattr(user, "title", "") or f"{first_name} {surname}").strip()
    job_name = "Специалист"
    div_name = "Авиакомпания «БАРКОЛ»"
    try:
        wp = getattr(user, "user_work_profile", None)
        if wp:
            if getattr(wp, "job", None) and wp.job.name:
                job_name = str(wp.job.name)
            if getattr(wp, "divisions", None) and wp.divisions.name:
                div_name = str(wp.divisions.name)
    except Exception:
        pass
    return {
        "fio": fio,
        "first_name": first_name,
        "surname": surname,
        "job": job_name,
        "division": div_name,
        "holiday_name": "День работника гражданской авиации",
    }


@login_required
def holidays_list_view(request):
    """Страница управления праздничным оформлением и шаблонами писем (только superuser)."""
    if not request.user.is_superuser:
        raise PermissionDenied("Доступ разрешён только администраторам портала.")

    qs = list(PortalHoliday.objects.all().order_by("-priority", "start_month", "start_day", "name"))
    holidays: List[Dict[str, Any]] = [_serialize_holiday(h) for h in qs]

    tpl_qs = list(PortalEmailTemplate.objects.all().order_by("category", "name"))
    email_templates: List[Dict[str, Any]] = [_serialize_email_template(t) for t in tpl_qs]

    total_count = len(holidays)
    active_count = sum(1 for h in holidays if h["is_active"])
    pro_count = sum(1 for h in holidays if h["is_personal"])
    general_count = total_count - pro_count

    context = {
        "title": "Праздники и шаблоны писем",
        "holidays": holidays,
        "holidays_json": json.dumps(holidays, ensure_ascii=False),
        "email_templates": email_templates,
        "email_templates_json": json.dumps(email_templates, ensure_ascii=False),
        "system_email_templates": SYSTEM_EMAIL_TEMPLATES,
        "system_email_templates_json": json.dumps(SYSTEM_EMAIL_TEMPLATES, ensure_ascii=False),
        "email_templates_total_count": len(email_templates) + len(SYSTEM_EMAIL_TEMPLATES),
        "email_category_choices": PortalEmailTemplate.CATEGORY_CHOICES,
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


@login_required
@require_POST
def email_templates_save_api(request):
    """Создаёт или обновляет корпоративный шаблон письма."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "detail": "Доступ запрещён."}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"ok": False, "detail": "Некорректный JSON."}, status=400)

    name = str(payload.get("name") or "").strip()[:150]
    subject = str(payload.get("subject") or "").strip()[:200]
    headline = str(payload.get("headline") or "").strip()[:200]
    body_text = str(payload.get("body_text") or "").strip()
    if not name or not subject or not body_text:
        return JsonResponse({"ok": False, "detail": "Заполните название, тему и текст письма."}, status=400)

    pk = _to_opt_int(payload.get("id"))
    if pk:
        obj = get_object_or_404(PortalEmailTemplate, pk=pk)
    else:
        obj = PortalEmailTemplate()

    raw_slug = str(payload.get("slug") or "").strip()
    if raw_slug:
        slug_val = slugify(raw_slug)[:64]
    elif obj.slug:
        slug_val = obj.slug
    else:
        base_slug = slugify(name)[:50] or "tpl"
        slug_val = f"{base_slug}-{uuid.uuid4().hex[:6]}"

    dup_qs = PortalEmailTemplate.objects.filter(slug=slug_val)
    if obj.pk:
        dup_qs = dup_qs.exclude(pk=obj.pk)
    if dup_qs.exists():
        return JsonResponse({"ok": False, "detail": f"Шаблон с кодом «{slug_val}» уже существует."}, status=400)

    category = str(payload.get("category") or "official_notice")
    if category not in dict(PortalEmailTemplate.CATEGORY_CHOICES):
        category = "official_notice"

    obj.name = name
    obj.slug = slug_val
    obj.category = category
    obj.subject = subject
    obj.headline = headline or subject
    obj.body_text = body_text
    obj.button_text = str(payload.get("button_text") or "").strip()[:80]
    obj.button_url = str(payload.get("button_url") or "").strip()[:255]
    obj.signature = str(payload.get("signature") or "").strip()[:200]
    obj.use_ai_greeting = bool(payload.get("use_ai_greeting", False))
    obj.is_active = bool(payload.get("is_active", True))
    obj.save()
    return JsonResponse({"ok": True, "template": _serialize_email_template(obj)})


@login_required
@require_POST
def email_templates_toggle_ai_api(request, pk: int):
    """Переключает флаг AI-генерации для шаблона письма."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "detail": "Доступ запрещён."}, status=403)

    obj = get_object_or_404(PortalEmailTemplate, pk=pk)
    obj.use_ai_greeting = not obj.use_ai_greeting
    obj.save(update_fields=["use_ai_greeting", "updated_at"])
    return JsonResponse({"ok": True, "id": obj.pk, "use_ai_greeting": obj.use_ai_greeting})


@login_required
@require_POST
def email_templates_preview_api(request):
    """Возвращает HTML-превью письма в едином корпоративном макете."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "detail": "Доступ запрещён."}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"ok": False, "detail": "Некорректный JSON."}, status=400)

    vars_map = _sample_vars_for_user(request.user)
    category = str(payload.get("category") or "official_notice")
    subject = apply_template_vars(str(payload.get("subject") or ""), vars_map)
    headline = apply_template_vars(str(payload.get("headline") or ""), vars_map)
    body_text = apply_template_vars(str(payload.get("body_text") or ""), vars_map)
    button_text = str(payload.get("button_text") or "").strip()
    button_url = str(payload.get("button_url") or "").strip()
    signature = str(payload.get("signature") or "").strip()

    html_out = render_corporate_email(
        category=category,
        subject=subject,
        headline=headline,
        body_text=body_text,
        button_text=button_text,
        button_url=button_url,
        signature=signature,
    )
    return JsonResponse({"ok": True, "subject": subject, "html": html_out})


@login_required
@require_POST
def email_templates_ai_generate_api(request):
    """Генерирует черновик темы, заголовка и текста письма через локальный AI."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "detail": "Доступ запрещён."}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"ok": False, "detail": "Некорректный JSON."}, status=400)

    category = str(payload.get("category") or "general_holiday")
    tone = str(payload.get("tone") or "warm")
    holiday_name = str(payload.get("name") or payload.get("holiday_name") or "").strip()
    vars_map = _sample_vars_for_user(request.user)

    kind_map = {
        "birthday": "birthday",
        "personal_holiday": "professional",
        "general_holiday": "general",
        "official_notice": "official",
    }
    res = request_ai_greeting(
        kind=kind_map.get(category, "general"),
        holiday_name=holiday_name,
        recipient_name="{first_name} {surname}" if category in ("birthday", "personal_holiday") else "коллеги",
        job_title=vars_map["job"] if category in ("birthday", "personal_holiday") else "",
        division=vars_map["division"] if category in ("birthday", "personal_holiday") else "",
        tone=tone,
        channel="email",
        timeout=30.0,
    )
    if not res:
        return JsonResponse(
            {"ok": False, "detail": "Локальный AI-сервер сейчас недоступен. Попробуйте позже."},
            status=503,
        )
    return JsonResponse({"ok": True, "generated": res})


@login_required
@require_POST
def email_templates_send_test_api(request, pk: int):
    """Отправляет тестовое письмо по шаблону на почту текущего администратора."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "detail": "Доступ запрещён."}, status=403)

    to_email = (getattr(request.user, "email", "") or "").strip()
    if not to_email:
        return JsonResponse({"ok": False, "detail": "У вашего профиля не указан email."}, status=400)

    obj = get_object_or_404(PortalEmailTemplate, pk=pk)
    vars_map = _sample_vars_for_user(request.user)
    subject = "[ТЕСТ] " + apply_template_vars(obj.subject, vars_map)
    headline = apply_template_vars(obj.headline, vars_map)
    body_text = apply_template_vars(obj.body_text, vars_map)

    html_out = render_corporate_email(
        category=obj.category,
        subject=subject,
        headline=headline,
        body_text=body_text,
        button_text=obj.button_text,
        button_url=obj.button_url,
        signature=obj.signature,
    )
    try:
        django_mail.send_mail(
            subject,
            strip_tags(html_out),
            settings.EMAIL_HOST_USER,
            [to_email],
            html_message=html_out,
        )
    except Exception as exc:
        return JsonResponse({"ok": False, "detail": f"Ошибка отправки: {exc}"}, status=500)
    return JsonResponse({"ok": True, "email": to_email})


@login_required
@require_POST
def system_email_preview_api(request):
    """Возвращает HTML-превью системного шаблона письма с тестовыми данными."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "detail": "Доступ запрещён."}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"ok": False, "detail": "Некорректный JSON."}, status=400)

    key = str(payload.get("key") or "").strip()
    variant = str(payload.get("variant") or "").strip()
    rendered = _render_system_email_sample(key, variant, request.user)
    if not rendered:
        return JsonResponse({"ok": False, "detail": "Системный шаблон не найден."}, status=404)

    subject, html_out, meta = rendered
    return JsonResponse({
        "ok": True,
        "key": meta["key"],
        "name": meta["name"],
        "file_path": meta["file_path"],
        "variants": meta["variants"],
        "subject": subject,
        "html": html_out,
    })


@login_required
@require_POST
def system_email_send_test_api(request):
    """Отправляет тестовое письмо по системному шаблону на почту администратора."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "detail": "Доступ запрещён."}, status=403)

    to_email = (getattr(request.user, "email", "") or "").strip()
    if not to_email:
        return JsonResponse({"ok": False, "detail": "У вашего профиля не указан email."}, status=400)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"ok": False, "detail": "Некорректный JSON."}, status=400)

    key = str(payload.get("key") or "").strip()
    variant = str(payload.get("variant") or "").strip()
    rendered = _render_system_email_sample(key, variant, request.user)
    if not rendered:
        return JsonResponse({"ok": False, "detail": "Системный шаблон не найден."}, status=404)

    subject, html_out, _meta = rendered
    full_subject = "[ТЕСТ] " + subject
    try:
        django_mail.send_mail(
            full_subject,
            strip_tags(html_out),
            settings.EMAIL_HOST_USER,
            [to_email],
            html_message=html_out,
        )
    except Exception as exc:
        return JsonResponse({"ok": False, "detail": f"Ошибка отправки: {exc}"}, status=500)
    return JsonResponse({"ok": True, "email": to_email})
