# -*- coding: utf-8 -*-
"""Сервис единых корпоративных шаблонов писем и AI-поздравлений портала БАРКОЛ."""

import html
import logging
import re
from random import randrange
from typing import Any, Dict, List, Optional, Tuple

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")

import requests
from django.conf import settings
from django.db.models import Q
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)

# Визуальные палитры для 4 категорий единого макета base_corporate_email.html
EMAIL_CATEGORY_THEMES: Dict[str, Dict[str, str]] = {
    "general_holiday": {
        "bg_start": "#00355d",
        "bg_end": "#0284c7",
        "accent": "#fbbf24",
        "button_bg": "#0284c7",
        "soft_bg": "#f0f9ff",
        "icon": "🎉",
        "badge": "Праздничное поздравление",
    },
    "personal_holiday": {
        "bg_start": "#065f46",
        "bg_end": "#0d9488",
        "accent": "#34d399",
        "button_bg": "#0f766e",
        "soft_bg": "#ecfdf5",
        "icon": "🏅",
        "badge": "Профессиональный праздник",
    },
    "birthday": {
        "bg_start": "#003d6b",
        "bg_end": "#0ea5e9",
        "accent": "#f59e0b",
        "button_bg": "#0284c7",
        "soft_bg": "#fffbeb",
        "icon": "🎂",
        "badge": "С Днём рождения!",
    },
    "official_notice": {
        "bg_start": "#002b49",
        "bg_end": "#0f4c81",
        "accent": "#0088cc",
        "button_bg": "#002b49",
        "soft_bg": "#f8fafc",
        "icon": "📄",
        "badge": "Официальное уведомление",
    },
}

DEFAULT_EMAIL_TEMPLATES_SEED: List[Dict[str, Any]] = [
    {
        "slug": "general_holiday_default",
        "name": "Общий праздник (базовый)",
        "category": "general_holiday",
        "subject": "Поздравляем с праздником: {holiday_name}!",
        "headline": "С праздником, уважаемые коллеги!",
        "body_text": (
            "От имени руководства и всего коллектива авиакомпании «БАРКОЛ» поздравляем вас "
            "с праздником **{holiday_name}**!\n\n"
            "Желаем **крепкого здоровья**, **благополучия**, уверенности в завтрашнем дне и **чистого неба** над головой."
        ),
        "button_text": "Открыть портал",
        "button_url": "https://corp.barkol.ru",
        "signature": "С уважением, коллектив авиакомпании «БАРКОЛ»",
        "use_ai_greeting": False,
        "is_active": True,
    },
    {
        "slug": "personal_holiday_default",
        "name": "Персональный / профессиональный праздник",
        "category": "personal_holiday",
        "subject": "{first_name} {surname}, с профессиональным праздником!",
        "headline": "С праздником — {holiday_name}!",
        "body_text": (
            "Уважаемый(-ая) **{first_name} {surname}**!\n\n"
            "Поздравляем вас с праздником **{holiday_name}**! Благодарим за **высокий профессионализм**, "
            "ответственность и вклад в общую работу авиакомпании «БАРКОЛ»."
        ),
        "button_text": "Перейти на портал",
        "button_url": "https://corp.barkol.ru",
        "signature": "С уважением, команда авиакомпании «БАРКОЛ»",
        "use_ai_greeting": False,
        "is_active": True,
    },
    {
        "slug": "birthday_default",
        "name": "День рождения сотрудника",
        "category": "birthday",
        "subject": "{first_name} {surname}, поздравляем Вас с Днём рождения!",
        "headline": "С Днём рождения, {first_name}!",
        "body_text": (
            "От всей души поздравляем Вас с **Днём рождения**!\n\n"
            "Желаем **крепкого здоровья**, неиссякаемой энергии, душевного тепла, "
            "**новых профессиональных успехов** и отличного настроения каждый день."
        ),
        "button_text": "",
        "button_url": "",
        "signature": "С теплом и уважением, коллектив авиакомпании «БАРКОЛ»",
        "use_ai_greeting": True,
        "is_active": True,
    },
    {
        "slug": "official_notice_default",
        "name": "Официальное уведомление портала",
        "category": "official_notice",
        "subject": "Уведомление корпоративного портала БАРКОЛ",
        "headline": "Служебное уведомление",
        "body_text": (
            "Уважаемый(-ая) {first_name} {surname}!\n\n"
            "На корпоративном портале зарегистрировано обновление по рабочему процессу. "
            "Пожалуйста, ознакомьтесь с подробностями по кнопке ниже."
        ),
        "button_text": "Открыть на портале",
        "button_url": "https://corp.barkol.ru",
        "signature": "Корпоративный портал авиакомпании «БАРКОЛ»",
        "use_ai_greeting": False,
        "is_active": True,
    },
]


def _text_to_safe_html(text: str, is_festive: bool = False) -> str:
    clean = (text or "").strip()
    if not clean:
        return ""
    paragraphs = [p.strip() for p in clean.split("\n\n") if p.strip()]
    parts: List[str] = []
    p_style = (
        "margin:0 0 16px 0; font-size:16px; line-height:1.75; color:#1e293b; text-align:center;"
        if is_festive
        else "margin:0 0 14px 0;"
    )
    for p in paragraphs:
        escaped_lines: List[str] = []
        for ln in p.splitlines():
            stripped = ln.strip()
            if not stripped:
                continue
            safe_ln = html.escape(stripped)
            safe_ln = _BOLD_RE.sub(r'<strong style="color:#002b49; font-weight:700;">\1</strong>', safe_ln)
            escaped_lines.append(safe_ln)
        if escaped_lines:
            joined = "<br>".join(escaped_lines)
            parts.append(f'<p style="{p_style}">{joined}</p>')
    return "".join(parts)


def apply_template_vars(text: str, variables: Dict[str, str]) -> str:
    """Безопасно подставляет переменные {fio}, {first_name}, {surname}, {job}, {division}, {holiday_name}."""
    res = str(text or "")
    for key, val in variables.items():
        res = res.replace("{" + key + "}", str(val or ""))
    return res


def render_corporate_email(
    *,
    category: str = "official_notice",
    subject: str = "",
    headline: str = "",
    body_text: str = "",
    button_text: str = "",
    button_url: str = "",
    signature: str = "С уважением, коллектив авиакомпании «БАРКОЛ»",
    badge_label: str = "",
    icon: str = "",
) -> str:
    """Рендерит письмо в едином корпоративном макете base_corporate_email.html."""
    theme = EMAIL_CATEGORY_THEMES.get(category, EMAIL_CATEGORY_THEMES["official_notice"])
    is_festive = category in ("birthday", "personal_holiday", "general_holiday")
    context = {
        "subject": subject,
        "headline": headline,
        "body_html": _text_to_safe_html(body_text, is_festive=is_festive),
        "button_text": button_text,
        "button_url": button_url,
        "signature": signature,
        "badge_label": badge_label or theme["badge"],
        "is_festive": is_festive,
        "theme_bg_start": theme["bg_start"],
        "theme_bg_end": theme["bg_end"],
        "theme_accent": theme["accent"],
        "theme_button_bg": theme["button_bg"],
        "theme_soft_bg": theme.get("soft_bg", "#f8fafc"),
        "theme_icon": icon or theme["icon"],
    }
    return render_to_string("administration_app/emails/base_corporate_email.html", context)


def request_ai_greeting(
    *,
    kind: str = "birthday",
    holiday_name: str = "",
    recipient_name: str = "",
    job_title: str = "",
    division: str = "",
    gender: str = "",
    tone: str = "warm",
    channel: str = "email",
    timeout: float = 15.0,
) -> Optional[Dict[str, Any]]:
    """Запрашивает поздравление у локального AI-сервера; при ошибке возвращает None."""
    base = getattr(settings, "AI_DOCSEARCH_URL", "http://127.0.0.1:8765").rstrip("/")
    try:
        resp = requests.post(
            f"{base}/api/holidays/generate-greeting",
            json={
                "kind": kind,
                "holiday_name": holiday_name,
                "recipient_name": recipient_name,
                "job_title": job_title,
                "division": division,
                "gender": gender,
                "tone": tone,
                "channel": channel,
            },
            timeout=(3, timeout),
        )
        if resp.status_code != 200:
            logger.warning("[HolidayAI] HTTP %s при генерации поздравления", resp.status_code)
            return None
        data = resp.json()
        if not isinstance(data, dict) or not str(data.get("body_text") or "").strip():
            return None
        return data
    except Exception as exc:
        logger.warning("[HolidayAI] AI-сервер недоступен для поздравления: %s", exc)
        return None


def _get_user_job_and_div(person: Any) -> Tuple[str, str]:
    job_name = ""
    div_name = ""
    try:
        wp = getattr(person, "user_work_profile", None)
        if wp:
            if getattr(wp, "job", None):
                job_name = str(wp.job.name or "").strip()
            if getattr(wp, "divisions", None):
                div_name = str(wp.divisions.name or "").strip()
    except Exception:
        pass
    return job_name, div_name


def build_birthday_email(person: Any, age: int) -> Tuple[str, str]:
    """Собирает тему и единый HTML для поздравительного письма с ДР (AI + фоллбэк)."""
    from administration_app.models import PortalEmailTemplate
    from customers_app.models import HappyBirthdayGreetings

    first_name = (getattr(person, "first_name", "") or "").strip()
    surname = (getattr(person, "surname", "") or "").strip()
    fio = (getattr(person, "title", "") or f"{first_name} {surname}").strip()
    gender = (getattr(person, "gender", "") or "").strip()
    job_name, div_name = _get_user_job_and_div(person)

    tpl = PortalEmailTemplate.objects.filter(slug="birthday_default", is_active=True).first()
    vars_map = {
        "fio": fio,
        "first_name": first_name,
        "surname": surname,
        "job": job_name,
        "division": div_name,
        "holiday_name": "День рождения",
    }

    default_subject = f"{first_name} {surname} поздравляем Вас с Днём рождения!".strip()
    default_headline = f"С Днём рождения, {first_name}!" if first_name else "С Днём рождения!"
    default_body = (
        "От всей души поздравляем Вас с Днём рождения!\n\n"
        "Желаем крепкого здоровья, отличного настроения и новых профессиональных успехов."
    )
    signature = "С теплом и уважением, коллектив авиакомпании «БАРКОЛ»"
    button_text = ""
    button_url = ""
    use_ai = True

    if tpl:
        default_subject = apply_template_vars(tpl.subject, vars_map) or default_subject
        default_headline = apply_template_vars(tpl.headline, vars_map) or default_headline
        default_body = apply_template_vars(tpl.body_text, vars_map) or default_body
        signature = tpl.signature or signature
        button_text = tpl.button_text or ""
        button_url = tpl.button_url or ""
        use_ai = bool(tpl.use_ai_greeting)

    subject = default_subject
    headline = default_headline
    body_text = default_body

    # 1. Пробуем AI-поздравление, если тумблер включён
    ai_data = None
    if use_ai:
        recipient_call = f"{first_name} {surname}".strip() or fio
        ai_data = request_ai_greeting(
            kind="birthday",
            holiday_name="День рождения",
            recipient_name=recipient_call,
            job_title=job_name,
            division=div_name,
            gender=gender,
            tone="warm",
            channel="email",
        )

    if ai_data:
        body_text = str(ai_data.get("body_text") or body_text).strip()
        if str(ai_data.get("headline") or "").strip():
            headline = str(ai_data["headline"]).strip()
        if str(ai_data.get("subject") or "").strip():
            subject = str(ai_data["subject"]).strip()
    else:
        # 2. Надёжный фоллбэк на базу HappyBirthdayGreetings (без ошибки randrange(0))
        try:
            greet_qs = list(
                HappyBirthdayGreetings.objects.filter(
                    Q(gender=gender) & Q(age_from__lte=age) & Q(age_to__gte=age)
                )
            )
            if greet_qs:
                picked = greet_qs[randrange(len(greet_qs))]
                if (picked.greetings or "").strip():
                    body_text = picked.greetings.strip()
                if (picked.sign or "").strip():
                    signature = picked.sign.strip()
        except Exception as exc:
            logger.warning("[BirthdayEmail] Ошибка выборки HappyBirthdayGreetings: %s", exc)

    html_content = render_corporate_email(
        category="birthday",
        subject=subject,
        headline=headline,
        body_text=body_text,
        button_text=button_text,
        button_url=button_url,
        signature=signature,
        badge_label="С Днём рождения!",
        icon="🎂",
    )
    return subject, html_content


def build_birthday_telegram_wish(person: Any) -> str:
    """Возвращает короткое (1–2 предложения) пожелание от AI для Telegram-канала или ''."""
    first_name = (getattr(person, "first_name", "") or "").strip()
    surname = (getattr(person, "surname", "") or "").strip()
    gender = (getattr(person, "gender", "") or "").strip()
    job_name, div_name = _get_user_job_and_div(person)

    ai_data = request_ai_greeting(
        kind="birthday",
        holiday_name="День рождения",
        recipient_name=f"{first_name} {surname}".strip(),
        job_title=job_name,
        division=div_name,
        gender=gender,
        tone="short",
        channel="telegram",
        timeout=10.0,
    )
    if not ai_data:
        return ""
    return str(ai_data.get("body_text") or "").strip()
