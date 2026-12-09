"""Сервис корпоративных HTML-уведомлений и напоминаний по опросам."""

import html
import logging
import re
from typing import Dict

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from surveys_app.models import Survey, SurveyNotificationLog, SurveyParticipation

logger = logging.getLogger(__name__)


def _get_portal_base_url(base_url: str = "") -> str:
    if base_url:
        return base_url.rstrip("/")
    return getattr(settings, "PORTAL_BASE_URL", "https://corp.barkol.ru").rstrip("/")


def _format_description_for_email(raw_html: str) -> str:
    """Подготавливает HTML-описание из CKEditor 5 для корректного отображения абзацев в почтовых клиентах."""
    content = (raw_html or "").strip()
    if not content:
        return ""
    content = re.sub(
        r"<(script|style)\b[^>]*>.*?</\1>", "", content, flags=re.IGNORECASE | re.DOTALL
    )
    content = re.sub(
        r"<p(\s[^>]*)?>",
        lambda m: (
            m.group(0)
            if m.group(1) and "style=" in m.group(1).lower()
            else f'<p{m.group(1) or ""} style="margin: 0 0 10px 0;">'
        ),
        content,
        flags=re.IGNORECASE,
    )
    return content


def build_survey_email_html(
    survey: Survey, user, survey_url: str, is_reminder: bool = False
) -> str:
    """Рендерит красивое корпоративное HTML-письмо с приглашением на опрос."""
    description_html = _format_description_for_email(survey.description)

    full_name = (
        f"{getattr(user, 'first_name', '')} {getattr(user, 'surname', '')}".strip()
        or str(user)
    )
    context = {
        "survey": survey,
        "recipient_name": full_name,
        "survey_url": survey_url,
        "is_reminder": is_reminder,
        "description_html": description_html,
        "starts_at_local": timezone.localtime(survey.starts_at).strftime("%d.%m.%Y %H:%M"),
        "ends_at_local": timezone.localtime(survey.ends_at).strftime("%d.%m.%Y %H:%M"),
        "questions_count": survey.questions.count(),
    }
    return render_to_string("surveys_app/emails/survey_invitation.html", context)


def send_survey_invitations(
    survey: Survey, only_pending: bool = False, base_url: str = ""
) -> Dict[str, int]:
    """Отправляет приглашения или напоминания аудитории опроса.

    Args:
        survey: Экземпляр Survey.
        only_pending: True -> напоминание только тем, кто ещё не прошёл опрос.
            False -> первичное приглашение тем, кому invite ещё не отправлялся успешно.
        base_url: Базовый URL портала (например, https://corp.barkol.ru).

    Returns:
        dict: Статистика отправки (sent, skipped, failed, total_target).
    """
    audience_qs = survey.get_audience_queryset()
    notif_type = (
        SurveyNotificationLog.TYPE_REMINDER
        if only_pending
        else SurveyNotificationLog.TYPE_INVITE
    )

    if only_pending:
        participated_ids = set(
            SurveyParticipation.objects.filter(survey=survey).values_list(
                "user_id", flat=True
            )
        )
        targets = [u for u in audience_qs if u.pk not in participated_ids]
        already_invited_ids = set()
    else:
        already_invited_ids = set(
            SurveyNotificationLog.objects.filter(
                survey=survey,
                notification_type=SurveyNotificationLog.TYPE_INVITE,
                is_success=True,
            ).values_list("user_id", flat=True)
        )
        targets = list(audience_qs)

    portal_base = _get_portal_base_url(base_url)
    survey_url = f"{portal_base}{reverse('surveys_app:survey_detail', kwargs={'pk': survey.pk})}"
    from_email = getattr(settings, "EMAIL_HOST_USER", "ias@barkol.ru")

    subject_prefix = "Напоминание об опросе" if only_pending else "Приглашение к участию в опросе"
    subject = f"ООО Авиакомпания «БАРКОЛ» — {subject_prefix}: {survey.title}"

    sent = 0
    skipped = 0
    failed = 0

    for user in targets:
        if not only_pending and user.pk in already_invited_ids:
            skipped += 1
            continue

        email = (getattr(user, "email", "") or "").strip()
        if not email or "@" not in email:
            skipped += 1
            continue

        html_content = build_survey_email_html(
            survey, user, survey_url=survey_url, is_reminder=only_pending
        )
        plain_raw = re.sub(
            r"<br\s*/?>|</p>|</div>|</li>|</h[1-6]>",
            "\n",
            html_content,
            flags=re.IGNORECASE,
        )
        plain_message = re.sub(
            r"\n{3,}", "\n\n", html.unescape(strip_tags(plain_raw))
        ).strip()

        try:
            send_mail(
                subject=subject,
                message=plain_message,
                from_email=from_email,
                recipient_list=[email],
                fail_silently=False,
                html_message=html_content,
            )
            SurveyNotificationLog.objects.create(
                survey=survey,
                user=user,
                notification_type=notif_type,
                email=email,
                is_success=True,
            )
            sent += 1
        except Exception as exc:
            logger.error(
                "Ошибка отправки приглашения на опрос #%s для %s: %s",
                survey.pk,
                email,
                exc,
                exc_info=True,
            )
            SurveyNotificationLog.objects.create(
                survey=survey,
                user=user,
                notification_type=notif_type,
                email=email,
                is_success=False,
                error_message=str(exc)[:290],
            )
            failed += 1

    if not only_pending and (sent > 0 or not survey.invitations_sent_at):
        survey.invitations_sent_at = timezone.now()
        survey.save(update_fields=["invitations_sent_at"])

    return {
        "sent": sent,
        "skipped": skipped,
        "failed": failed,
        "total_target": len(targets),
    }
