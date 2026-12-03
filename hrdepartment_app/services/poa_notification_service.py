# -*- coding: utf-8 -*-
"""Сервис email-оповещений сотрудников о выданных на их имя доверенностях."""

import html
import logging
from typing import Optional

from django.conf import settings
from django.urls import reverse

from hrdepartment_app.models import PowerOfAttorney
from mailbox_app.services.email_service import UniversalEmailService

logger = logging.getLogger(__name__)


def build_poa_detail_url(poa_pk: int) -> str:
    """Формирует абсолютную ссылку на карточку доверенности на корпоративном портале."""
    base_url = getattr(settings, "BASE_URL", "https://corp.barkol.ru") or "https://corp.barkol.ru"
    path = reverse("hrdepartment_app:poa_detail", kwargs={"pk": poa_pk})
    return f"{base_url.rstrip('/')}{path}"


def send_poa_issued_notification(poa: PowerOfAttorney) -> bool:
    """Отправляет email поверенному с приглашением ознакомиться с доверенностью и подтвердить получение.

    Args:
        poa: Экземпляр ``PowerOfAttorney``.

    Returns:
        bool: ``True``, если задача отправки успешно поставлена в очередь Celery.
    """
    grantee = getattr(poa, "grantee_name_user", None)
    if not grantee or not getattr(grantee, "email", None):
        logger.debug(
            "[POA Notify] Пропуск отправки для доверенности #%s: у поверенного отсутствует email.",
            poa.pk,
        )
        return False

    if poa.is_received or poa.cancellation_date is not None:
        return False

    issue_str = poa.issue_date.strftime("%d.%m.%Y") if poa.issue_date else "—"
    expiry_str = poa.expiry_date.strftime("%d.%m.%Y") if poa.expiry_date else "—"
    org_name = str(poa.organization.short_name or poa.organization) if poa.organization else "—"
    grantee_name = grantee.get_title() if hasattr(grantee, "get_title") else str(grantee)
    poa_url = build_poa_detail_url(poa.pk)
    mchd_badge = (
        '<span style="display:inline-block;padding:2px 8px;border-radius:4px;'
        'background:#e0f2fe;color:#0369a1;font-weight:600;font-size:12px;">'
        'МЧД (прикреплен архив)</span>'
        if poa.mchd_file
        else ""
    )

    subject = f"Выдана доверенность №{poa.number} от {issue_str} — требуется ознакомление и подтверждение"

    html_message = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; color: #1e293b; max-width: 640px; margin: 0 auto; border: 1px solid #e2e8f0; border-radius: 10px; overflow: hidden;">
        <div style="background-color: #002b49; color: #ffffff; padding: 16px 24px;">
            <h2 style="margin: 0; font-size: 18px; font-weight: 600;">Уведомление о выдаче доверенности</h2>
        </div>
        <div style="padding: 24px; background-color: #ffffff; line-height: 1.55; font-size: 14px;">
            <p style="margin-top: 0;">Здравствуйте, <strong>{html.escape(grantee_name)}</strong>!</p>
            <p>На ваше имя оформлена и выдана доверенность {mchd_badge}:</p>
            <table style="width: 100%; border-collapse: collapse; margin: 16px 0; font-size: 14px;">
                <tr>
                    <td style="padding: 8px 10px; border: 1px solid #e2e8f0; background: #f8fafc; width: 40%; color: #475569;">Номер доверенности</td>
                    <td style="padding: 8px 10px; border: 1px solid #e2e8f0; font-weight: 600;">№ {html.escape(str(poa.number))}</td>
                </tr>
                <tr>
                    <td style="padding: 8px 10px; border: 1px solid #e2e8f0; background: #f8fafc; color: #475569;">Дата выдачи</td>
                    <td style="padding: 8px 10px; border: 1px solid #e2e8f0;">{issue_str}</td>
                </tr>
                <tr>
                    <td style="padding: 8px 10px; border: 1px solid #e2e8f0; background: #f8fafc; color: #475569;">Срок действия до</td>
                    <td style="padding: 8px 10px; border: 1px solid #e2e8f0;">{expiry_str}</td>
                </tr>
                <tr>
                    <td style="padding: 8px 10px; border: 1px solid #e2e8f0; background: #f8fafc; color: #475569;">Организация / Орган</td>
                    <td style="padding: 8px 10px; border: 1px solid #e2e8f0;">{html.escape(org_name)}</td>
                </tr>
            </table>
            <p>Пожалуйста, перейдите в карточку доверенности на корпоративном портале, ознакомьтесь с документом и нажмите кнопку <strong>«Подтвердить получение»</strong>.</p>
            <div style="margin: 24px 0; text-align: center;">
                <a href="{html.escape(poa_url)}"
                   style="display: inline-block; padding: 12px 24px; background-color: #198754; color: #ffffff; text-decoration: none; border-radius: 6px; font-weight: 600; font-size: 14px;">
                    Ознакомиться и подтвердить получение
                </a>
            </div>
            <p style="font-size: 12px; color: #64748b; margin-bottom: 0;">
                Если кнопка не открывается, скопируйте ссылку в браузер:<br>
                <a href="{html.escape(poa_url)}" style="color: #0284c7;">{html.escape(poa_url)}</a>
            </p>
        </div>
    </div>
    """

    return UniversalEmailService.send_async_email(
        subject=subject,
        recipient_list=[grantee.email],
        html_message=html_message,
    )


def dispatch_poa_issued_notification_by_pk(poa_pk: int) -> Optional[bool]:
    """Загружает доверенность по PK после коммита транзакции и отправляет уведомление."""
    poa = (
        PowerOfAttorney.objects.select_related("grantee_name_user", "organization")
        .filter(pk=poa_pk)
        .first()
    )
    if not poa:
        return None
    return send_poa_issued_notification(poa)
