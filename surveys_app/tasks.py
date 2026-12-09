"""Celery-задачи для автоматической рассылки приглашений при старте опросов."""

import logging

from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=2, default_retry_delay=120)
def dispatch_scheduled_survey_invitations_task(self):
    """Находит начавшиеся опубликованные опросы с auto_notify=True и рассылает приглашения."""
    from surveys_app.models import Survey
    from surveys_app.services.notification_service import send_survey_invitations

    now = timezone.now()
    surveys = Survey.objects.filter(
        is_published=True,
        auto_notify=True,
        invitations_sent_at__isnull=True,
        starts_at__lte=now,
        ends_at__gt=now,
    )
    total_dispatched = 0
    for survey in surveys:
        stats = send_survey_invitations(survey, only_pending=False)
        logger.info(
            "Авторассылка приглашений по опросу #%s (%s): %s",
            survey.pk,
            survey.title,
            stats,
        )
        total_dispatched += 1
    return {"surveys_processed": total_dispatched}
