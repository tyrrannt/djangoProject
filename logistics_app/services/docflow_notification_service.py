"""Сервис оповещений и почтовых уведомлений подсистемы СЭД (logistics_app)."""

import logging
from datetime import timedelta
from typing import Any, Dict, List, Optional

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.html import strip_tags

from customers_app.models import DataBaseUser
from logistics_app.models import (
    DocFlowApprovalLog,
    DocFlowDocument,
    DocFlowRouteStep,
)

logger = logging.getLogger(__name__)


class DocFlowNotificationService:
    """Сервис формирования и отправки email и внутрипортальных уведомлений СЭД.

    Обеспечивает своевременное информирование участников о поступлении документов на согласование,
    возвратах на доработку, целевых откатах на предыдущие шаги, успешном финальном согласовании
    и контроле соблюдения сроков по SLA.
    """

    @classmethod
    def send_html_notification_email(
        cls,
        subject: str,
        html_content: str,
        recipient_emails: List[str],
    ) -> int:
        """Безопасно отправляет стилизованное HTML-письмо списку адресатов в фоновом режиме через Celery.

        Делегирует отправку универсальной задаче `send_universal_email_task` в приложении `mailbox_app`,
        что полностью исключает блокировку веб-потока и зависание интерфейса пользователя.

        Args:
            subject (str): Тема электронного письма.
            html_content (str): HTML-разметка тела письма.
            recipient_emails (List[str]): Список адресов получателей.

        Returns:
            int: Количество адресатов, поставленных в очередь на отправку.
        """
        valid_recipients = [
            email.strip()
            for email in recipient_emails
            if email and "@" in email and "." in email
        ]

        if not valid_recipients:
            logger.debug("DocFlowNotification: список получателей пуст, отправка отменена.")
            return 0

        plain_message = strip_tags(
            html_content.replace("<br>", "\n").replace("<br/>", "\n").replace("</p>", "\n")
        )
        from_email = getattr(settings, "EMAIL_HOST_USER", "office@barkol.ru")

        try:
            from mailbox_app.services.email_service import UniversalEmailService

            queued = UniversalEmailService.send_async_email(
                subject=subject,
                recipient_list=valid_recipients,
                html_message=html_content,
                plain_message=plain_message,
                from_email=from_email,
            )
            if queued:
                logger.info(
                    "DocFlowNotification: задача отправки email на %d адресатов успешно передана в Celery.",
                    len(valid_recipients),
                )
                return len(valid_recipients)
        except Exception as exc:
            logger.warning("DocFlowNotification: не удалось передать задачу в Celery (%s), пропуск.", exc)

        return len(valid_recipients)

    @classmethod
    def _build_email_template(
        cls,
        header_title: str,
        greeting_text: str,
        document_info_rows: str,
        action_button_url: str,
        action_button_text: str = "Открыть документ в СЭД",
        footer_note: str = "",
        event_kind: str = "info",
    ) -> str:
        """Формирует HTML-письмо СЭД на базе единого корпоративного шаблона БАРКОЛ."""
        portal_url = getattr(settings, "PORTAL_URL", "https://corp.barkol.ru").rstrip("/")
        full_button_url = f"{portal_url}{action_button_url}" if action_button_url.startswith("/") else action_button_url

        themes = {
            "info": ("#002b49", "#0f4c81", "#0284c7", "#0f4c81", "СЭД БАРКОЛ", "📄"),
            "warning": ("#78350f", "#b45309", "#f59e0b", "#b45309", "ТРЕБУЕТ ВНИМАНИЯ", "⚠️"),
            "success": ("#065f46", "#059669", "#10b981", "#059669", "СОГЛАСОВАНО", "✅"),
            "danger": ("#7f1d1d", "#b91c1c", "#ef4444", "#b91c1c", "СРОЧНО", "⛔"),
        }
        bg_start, bg_end, accent, btn_bg, badge, icon = themes.get(event_kind, themes["info"])

        return render_to_string(
            "logistics_app/emails/docflow_notification.html",
            {
                "subject": header_title,
                "headline": header_title,
                "badge_label": badge,
                "theme_bg_start": bg_start,
                "theme_bg_end": bg_end,
                "theme_accent": accent,
                "theme_button_bg": btn_bg,
                "theme_icon": icon,
                "greeting_html": greeting_text,
                "rows_html": document_info_rows,
                "button_url": full_button_url,
                "button_text": action_button_text,
                "footer_note": footer_note,
            },
        )

    @classmethod
    def _send_messenger_notifications(
        cls,
        recipients: List[DataBaseUser],
        text_tg_html: str,
        text_max_md: str,
        document: DocFlowDocument,
        buttons_mode: str = "link_only",
    ) -> int:
        """Отправляет уведомления СЭД в Telegram и MAX (безопасно, без прерывания транзакции)."""
        portal_url = getattr(settings, "PORTAL_URL", "https://corp.barkol.ru").rstrip("/")
        doc_url = f"{portal_url}/logistics/docflow/{document.id}/"
        doc_id = str(document.id)
        sent = 0

        tg_rows: List[List[Dict[str, str]]] = []
        max_rows: List[List[Dict[str, Any]]] = []

        if buttons_mode == "approve":
            tg_rows.append([
                {"text": "✅ Согласовать (ПЭП)", "callback_data": f"docflow_ok:{doc_id}"},
                {"text": "↩️ На доработку", "callback_data": f"docflow_rw:{doc_id}"},
            ])
            max_rows.append([
                {"type": "callback", "text": "✅ Согласовать (ПЭП)", "payload": f"docflow_ok:{doc_id}", "intent": "positive"},
                {"type": "callback", "text": "↩️ На доработку", "payload": f"docflow_rw:{doc_id}", "intent": "negative"},
            ])
        elif buttons_mode == "acquaintance":
            tg_rows.append([
                {"text": "👁️ Ознакомлен (ПЭП)", "callback_data": f"docflow_ack:{doc_id}"},
            ])
            max_rows.append([
                {"type": "callback", "text": "👁️ Ознакомлен (ПЭП)", "payload": f"docflow_ack:{doc_id}", "intent": "positive"},
            ])

        tg_rows.append([{"text": "🌐 Открыть в СЭД", "url": doc_url}])
        max_rows.append([{"type": "link", "text": "🌐 Открыть в СЭД", "url": doc_url}])

        seen_ids = set()
        for user in recipients:
            if not user or user.id in seen_ids:
                continue
            seen_ids.add(user.id)

            tg_id = getattr(user, "telegram_id", None)
            if tg_id:
                try:
                    from telegram_app.services.telegram_service import UniversalTelegramService
                    reply_markup = {"inline_keyboard": tg_rows}
                    if UniversalTelegramService.send_message_sync(
                        chat_id=tg_id,
                        text=text_tg_html,
                        parse_mode="HTML",
                        reply_markup=reply_markup,
                    ):
                        sent += 1
                except Exception as exc:
                    logger.warning("DocFlowNotification: ошибка отправки Telegram пользователю %s: %s", user.id, exc)

            max_id = getattr(user, "max_id", None)
            if max_id:
                try:
                    from max_app.services.max_service import UniversalMaxService
                    attachments = [{"type": "inline_keyboard", "payload": {"buttons": max_rows}}]
                    if UniversalMaxService.send_to_user_sync(
                        user_id=max_id,
                        text=text_max_md,
                        attachments=attachments,
                        format_type="markdown",
                    ):
                        sent += 1
                except Exception as exc:
                    logger.warning("DocFlowNotification: ошибка отправки MAX пользователю %s: %s", user.id, exc)

        return sent

    @classmethod
    def get_step_recipients(cls, step: DocFlowRouteStep) -> List[DataBaseUser]:
        """Возвращает список сотрудников, назначенных на данный этап маршрута.

        Args:
            step (DocFlowRouteStep): Экземпляр шага маршрута.

        Returns:
            List[DataBaseUser]: Список пользователей-согласующих.
        """
        recipients = set()

        if step.assigned_user:
            recipients.add(step.assigned_user)

        for user in step.assigned_users.all():
            recipients.add(user)

        if step.assigned_division:
            division_users = DataBaseUser.objects.filter(
                user_work_profile__divisions=step.assigned_division,
                is_active=True,
            )
            for user in division_users:
                recipients.add(user)

        return list(recipients)

    @classmethod
    def notify_step_assigned(
        cls,
        step: DocFlowRouteStep,
        is_rollback: bool = False,
        rollback_comment: str = "",
    ) -> int:
        """Отправляет уведомление согласующим лицам о поступлении документа на этап.

        Args:
            step (DocFlowRouteStep): Шаг маршрута согласования.
            is_rollback (bool): Является ли назначение результатом отката шага.
            rollback_comment (str): Комментарий причины отката. Defaults to "".

        Returns:
            int: Количество отправленных писем.
        """
        document = step.document
        recipients = cls.get_step_recipients(step)
        emails = [u.email for u in recipients if u.email]

        doc_title = document.title
        reg_num = document.reg_number or f"UUID:{str(document.id)[:8]}"
        is_acq = getattr(step, "is_acquaintance", False)
        deadline_str = step.due_date.strftime("%d.%m.%Y %H:%M") if step.due_date else "Не установлен"
        author_str = document.initiator.title or document.initiator.get_full_name() or document.initiator.username

        if is_acq:
            subject = f"СЭД БАРКОЛ: Документ {reg_num} на ознакомление"
            header = "Документ на ознакомление"
            greeting = f"Вам направлен на ознакомление документ <strong>«{doc_title}»</strong> (Этап: {step.step_name})."
            btn_text = "Открыть и ознакомиться"
            event_kind = "info"
            bot_mode = "acquaintance"
        elif is_rollback:
            subject = f"СЭД БАРКОЛ: Повторное рассмотрение документа {reg_num} (Откат шага)"
            header = "Повторное согласование документа"
            greeting = f"Вам повторно поступил на рассмотрение документ <strong>«{doc_title}»</strong> в связи с возвратом на этап №{step.step_order}."
            btn_text = "Рассмотреть и согласовать"
            event_kind = "warning"
            bot_mode = "approve"
        else:
            subject = f"СЭД БАРКОЛ: Вам на согласование поступил документ {reg_num}"
            header = "Новый документ на согласовании"
            greeting = f"Вам на согласование поступил документ <strong>«{doc_title}»</strong> (Этап: {step.step_name})."
            btn_text = "Рассмотреть и согласовать"
            event_kind = "info"
            bot_mode = "approve"

        tg_text = (
            f"📑 <b>СЭД БАРКОЛ — {header}</b>\n"
            f"<b>№:</b> {reg_num}\n"
            f"<b>Тема:</b> {doc_title}\n"
            f"<b>Автор:</b> {author_str}\n"
            f"<b>Этап:</b> {step.step_order}. {step.step_name}\n"
            f"<b>Срок:</b> до {deadline_str}"
        )
        max_text = (
            f"📑 **СЭД БАРКОЛ — {header}**\n"
            f"**№:** {reg_num}\n"
            f"**Тема:** {doc_title}\n"
            f"**Автор:** {author_str}\n"
            f"**Этап:** {step.step_order}. {step.step_name}\n"
            f"**Срок:** до {deadline_str}"
        )
        if is_rollback and rollback_comment:
            tg_text += f"\n<b>Причина возврата:</b> {rollback_comment}"
            max_text += f"\n**Причина возврата:** {rollback_comment}"

        cls._send_messenger_notifications(recipients, tg_text, max_text, document, buttons_mode=bot_mode)

        if not emails:
            return 0

        rows = f"""
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b; width: 35%;">Рег. номер:</td>
                <td style="padding: 10px 0; font-weight: 600; color: #0f172a;">{reg_num}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b;">Тип документа:</td>
                <td style="padding: 10px 0; color: #0f172a;">{document.doc_type.name}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b;">Инициатор (Автор):</td>
                <td style="padding: 10px 0; color: #0f172a;">{author_str}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b;">Текущий этап:</td>
                <td style="padding: 10px 0; font-weight: 600; color: #0284c7;">Шаг {step.step_order}: {step.step_name}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b;">Срок рассмотрения (SLA):</td>
                <td style="padding: 10px 0; font-weight: 600; color: #e11d48;">до {deadline_str}</td>
            </tr>
        """
        if is_rollback and rollback_comment:
            rows += f"""
            <tr style="border-bottom: 1px solid #e2e8f0; background-color: #fff1f2;">
                <td style="padding: 10px 8px; color: #be123c; font-weight: 600;">Причина возврата:</td>
                <td style="padding: 10px 8px; color: #881337;">{rollback_comment}</td>
            </tr>
            """

        html = cls._build_email_template(
            header_title=header,
            greeting_text=greeting,
            document_info_rows=rows,
            action_button_url=f"/logistics/docflow/{document.id}/",
            action_button_text=btn_text,
            footer_note="Пожалуйста, соблюдайте нормативный регламент времени рассмотрения документа.",
            event_kind=event_kind,
        )

        return cls.send_html_notification_email(subject, html, emails)

    @classmethod
    def notify_document_returned(
        cls,
        document: DocFlowDocument,
        reviewer: DataBaseUser,
        comment: str,
    ) -> int:
        """Уведомляет автора и ответственного о возврате документа на доработку.

        Args:
            document (DocFlowDocument): Документ СЭД.
            reviewer (DataBaseUser): Согласующий, вернувший документ.
            comment (str): Замечания и перечень необходимых правок.

        Returns:
            int: Количество отправленных писем.
        """
        recipients = {document.initiator}
        if document.responsible:
            recipients.add(document.responsible)

        reg_num = document.reg_number or f"UUID:{str(document.id)[:8]}"
        subject = f"СЭД БАРКОЛ: Документ {reg_num} возвращен на доработку"
        reviewer_name = reviewer.title or reviewer.get_full_name() or reviewer.username

        cls._send_messenger_notifications(
            list(recipients),
            f"↩️ <b>СЭД: Документ возвращён на доработку</b>\n<b>№:</b> {reg_num}\n<b>Тема:</b> {document.title}\n<b>От:</b> {reviewer_name}\n<b>Замечания:</b> {comment or '—'}",
            f"↩️ **СЭД: Документ возвращён на доработку**\n**№:** {reg_num}\n**Тема:** {document.title}\n**От:** {reviewer_name}\n**Замечания:** {comment or '—'}",
            document,
            buttons_mode="link_only",
        )

        emails = [u.email for u in recipients if u.email]
        if not emails:
            return 0

        greeting = f"Документ <strong>«{document.title}»</strong> возвращен на доработку согласующим лицом <strong>{reviewer_name}</strong>."

        rows = f"""
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b; width: 35%;">Рег. номер:</td>
                <td style="padding: 10px 0; font-weight: 600; color: #0f172a;">{reg_num}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b;">Тип документа:</td>
                <td style="padding: 10px 0; color: #0f172a;">{document.doc_type.name}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0; background-color: #fff7ed;">
                <td style="padding: 10px 8px; color: #c2410c; font-weight: 600;">Замечания:</td>
                <td style="padding: 10px 8px; color: #7c2d12; line-height: 1.5;">{comment or 'Требуется устранение замечаний перед повторным согласованием.'}</td>
            </tr>
        """

        html = cls._build_email_template(
            header_title="Документ возвращен на доработку",
            greeting_text=greeting,
            document_info_rows=rows,
            action_button_url=f"/logistics/docflow/{document.id}/",
            action_button_text="Внести правки и загрузить версию",
            footer_note="После внесения правок загрузите новую версию файла и возобновите согласование.",
            event_kind="warning",
        )

        return cls.send_html_notification_email(subject, html, emails)

    @classmethod
    def notify_approval_complete(cls, document: DocFlowDocument) -> int:
        """Отправляет уведомление об успешном полном согласовании документа всем участникам.

        Args:
            document (DocFlowDocument): Успешно согласованный документ СЭД.

        Returns:
            int: Количество отправленных писем.
        """
        recipients = {document.initiator}
        if document.responsible:
            recipients.add(document.responsible)

        # Добавляем всех, кто визировал документ
        log_users = DataBaseUser.objects.filter(
            docflow_action_logs__document=document,
            docflow_action_logs__action__in=[
                DocFlowApprovalLog.Action.APPROVED,
                DocFlowApprovalLog.Action.APPROVED_WITH_COMMENTS,
            ],
        ).distinct()

        for u in log_users:
            recipients.add(u)

        reg_num = document.reg_number or f"UUID:{str(document.id)[:8]}"
        subject = f"СЭД БАРКОЛ: Документ {reg_num} успешно согласован"

        cls._send_messenger_notifications(
            list(recipients),
            f"✅ <b>СЭД: Документ полностью согласован</b>\n<b>№:</b> {reg_num}\n<b>Тема:</b> {document.title}",
            f"✅ **СЭД: Документ полностью согласован**\n**№:** {reg_num}\n**Тема:** {document.title}",
            document,
            buttons_mode="link_only",
        )

        emails = [u.email for u in recipients if u.email]
        if not emails:
            return 0

        greeting = f"Документ <strong>«{document.title}»</strong> успешно прошел все этапы согласования и получил итоговую визу одобрения."

        rows = f"""
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b; width: 35%;">Рег. номер:</td>
                <td style="padding: 10px 0; font-weight: 600; color: #059669;">{reg_num}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b;">Тип документа:</td>
                <td style="padding: 10px 0; color: #0f172a;">{document.doc_type.name}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b;">Итоговый статус:</td>
                <td style="padding: 10px 0; font-weight: 700; color: #059669;">СОГЛАСОВАН / ПРИНЯТ</td>
            </tr>
        """

        html = cls._build_email_template(
            header_title="Документ успешно согласован",
            greeting_text=greeting,
            document_info_rows=rows,
            action_button_url=f"/logistics/docflow/{document.id}/",
            action_button_text="Просмотреть Лист согласования",
            footer_note="Сформирован электронный Лист согласования со штампами Простой Электронной Подписи (ПЭП).",
            event_kind="success",
        )

        return cls.send_html_notification_email(subject, html, emails)

    @classmethod
    def notify_rejection(
        cls,
        document: DocFlowDocument,
        reviewer: DataBaseUser,
        comment: str,
    ) -> int:
        """Отправляет уведомление об отклонении документа.

        Args:
            document (DocFlowDocument): Отклоненный документ СЭД.
            reviewer (DataBaseUser): Согласующий, отклонивший документ.
            comment (str): Причина отклонения.

        Returns:
            int: Количество отправленных писем.
        """
        recipients = {document.initiator}
        if document.responsible:
            recipients.add(document.responsible)

        reg_num = document.reg_number or f"UUID:{str(document.id)[:8]}"
        subject = f"СЭД БАРКОЛ: Документ {reg_num} отклонен"
        reviewer_name = reviewer.title or reviewer.get_full_name() or reviewer.username

        cls._send_messenger_notifications(
            list(recipients),
            f"⛔ <b>СЭД: Документ отклонён</b>\n<b>№:</b> {reg_num}\n<b>Тема:</b> {document.title}\n<b>От:</b> {reviewer_name}\n<b>Причина:</b> {comment or '—'}",
            f"⛔ **СЭД: Документ отклонён**\n**№:** {reg_num}\n**Тема:** {document.title}\n**От:** {reviewer_name}\n**Причина:** {comment or '—'}",
            document,
            buttons_mode="link_only",
        )

        emails = [u.email for u in recipients if u.email]
        if not emails:
            return 0

        greeting = f"Документ <strong>«{document.title}»</strong> был отклонен сотрудником <strong>{reviewer_name}</strong>."

        rows = f"""
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b; width: 35%;">Рег. номер:</td>
                <td style="padding: 10px 0; font-weight: 600; color: #dc2626;">{reg_num}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b;">Тип документа:</td>
                <td style="padding: 10px 0; color: #0f172a;">{document.doc_type.name}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0; background-color: #fef2f2;">
                <td style="padding: 10px 8px; color: #991b1b; font-weight: 600;">Причина отказа:</td>
                <td style="padding: 10px 8px; color: #7f1d1d; line-height: 1.5;">{comment or 'Причина не указана.'}</td>
            </tr>
        """

        html = cls._build_email_template(
            header_title="Документ отклонен",
            greeting_text=greeting,
            document_info_rows=rows,
            action_button_url=f"/logistics/docflow/{document.id}/",
            action_button_text="Открыть карточку документа",
            event_kind="danger",
        )

        return cls.send_html_notification_email(subject, html, emails)

    @classmethod
    def send_sla_warning_email(
        cls,
        recipient_email: str,
        step: DocFlowRouteStep,
        hours_remaining: float,
    ) -> int:
        """Отправляет персональное предупреждение о приближении дедлайна или просрочке SLA.

        Args:
            recipient_email (str): Email адрес получателя.
            step (DocFlowRouteStep): Этап согласования.
            hours_remaining (float): Количество оставшихся часов до дедлайна (отрицательное при просрочке).

        Returns:
            int: Количество успешно отправленных писем (1 или 0).
        """
        if not recipient_email:
            return 0

        is_overdue = hours_remaining <= 0
        due_str = step.due_date.strftime("%d.%m.%Y %H:%M") if step.due_date else "Не установлен"

        if is_overdue:
            subject = f"Срочно: Просрочено согласование документа {step.document.reg_number or step.document.title}"
            greeting = (
                f"Внимание: Превышен нормативный срок рассмотрения этапа "
                f"<strong>«{step.step_name}»</strong> по документу <strong>«{step.document.title}»</strong> (дедлайн был {due_str})."
            )
            header_title = "Просрочка согласования документа"
        else:
            subject = f"Внимание: До истечения срока согласования документа {step.document.reg_number or step.document.title} осталось менее 24 часов"
            greeting = (
                f"Напоминаем, что срок рассмотрения этапа <strong>«{step.step_name}»</strong> "
                f"по документу <strong>«{step.document.title}»</strong> истекает <strong>{due_str}</strong>."
            )
            header_title = "Приближение дедлайна SLA"

        rows = f"""
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b;">Документ:</td>
                <td style="padding: 10px 0; font-weight: 600;">{step.document.reg_number or step.document.title}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; color: #64748b;">Срок (дедлайн):</td>
                <td style="padding: 10px 0; font-weight: 600; color: {'#dc2626' if is_overdue else '#d97706'};">{due_str}</td>
            </tr>
        """

        html = cls._build_email_template(
            header_title=header_title,
            greeting_text=greeting,
            document_info_rows=rows,
            action_button_url=f"/logistics/docflow/{step.document.id}/",
            action_button_text="Рассмотреть документ",
        )

        return cls.send_html_notification_email(subject, html, [recipient_email])

    @classmethod
    def check_sla_deadlines(cls) -> Dict[str, Any]:
        """Мониторинг соблюдения SLA: выявление приближающихся дедлайнов и просрочек.

        Returns:
            Dict[str, Any]: Сводка по обработанным напоминаниям и просрочкам.
        """
        now = timezone.now()
        approaching_threshold = now + timedelta(hours=4)

        # 1. Шаги с приближающимся дедлайном (осталось < 4ч, но дедлайн еще не наступил)
        approaching_steps = DocFlowRouteStep.objects.filter(
            status=DocFlowRouteStep.Status.IN_PROGRESS,
            due_date__gt=now,
            due_date__lte=approaching_threshold,
        ).select_related("document", "document__initiator", "assigned_user", "assigned_division")

        # 2. Просроченные шаги (дедлайн уже истек)
        overdue_steps = DocFlowRouteStep.objects.filter(
            status=DocFlowRouteStep.Status.IN_PROGRESS,
            due_date__lt=now,
        ).select_related("document", "document__initiator", "assigned_user", "assigned_division")

        approaching_sent = 0
        overdue_sent = 0

        for step in approaching_steps:
            recipients = cls.get_step_recipients(step)
            emails = [u.email for u in recipients if u.email]
            if emails:
                subject = f"Внимание: До истечения срока согласования документа {step.document.reg_number} осталось менее 4 часов"
                greeting = f"Напоминаем, что срок рассмотрения этапа <strong>«{step.step_name}»</strong> по документу <strong>«{step.document.title}»</strong> истекает <strong>{step.due_date.strftime('%d.%m.%Y %H:%M')}</strong>."
                rows = f"""
                    <tr style="border-bottom: 1px solid #e2e8f0;">
                        <td style="padding: 10px 0; color: #64748b;">Документ:</td>
                        <td style="padding: 10px 0; font-weight: 600;">{step.document.reg_number or step.document.title}</td>
                    </tr>
                    <tr style="border-bottom: 1px solid #e2e8f0;">
                        <td style="padding: 10px 0; color: #64748b;">Дедлайн:</td>
                        <td style="padding: 10px 0; font-weight: 600; color: #d97706;">{step.due_date.strftime('%d.%m.%Y %H:%M')}</td>
                    </tr>
                """
                html = cls._build_email_template(
                    header_title="Приближение дедлайна SLA",
                    greeting_text=greeting,
                    document_info_rows=rows,
                    action_button_url=f"/logistics/docflow/{step.document.id}/",
                    action_button_text="Срочно рассмотреть документ",
                )
                approaching_sent += cls.send_html_notification_email(subject, html, emails)

        for step in overdue_steps:
            recipients = cls.get_step_recipients(step)
            # При просрочке добавляем также автора документа для контроля
            recipients.append(step.document.initiator)
            emails = list({u.email for u in recipients if u.email})
            if emails:
                subject = f"Срочно: Просрочено согласование документа {step.document.reg_number}"
                greeting = f"Внимание: Превышен нормативный срок рассмотрения этапа <strong>«{step.step_name}»</strong> по документу <strong>«{step.document.title}»</strong> (дедлайн был {step.due_date.strftime('%d.%m.%Y %H:%M')})."
                rows = f"""
                    <tr style="border-bottom: 1px solid #e2e8f0;">
                        <td style="padding: 10px 0; color: #64748b;">Документ:</td>
                        <td style="padding: 10px 0; font-weight: 600;">{step.document.reg_number or step.document.title}</td>
                    </tr>
                    <tr style="border-bottom: 1px solid #e2e8f0; background-color: #fef2f2;">
                        <td style="padding: 10px 8px; color: #991b1b; font-weight: 600;">Просрочено с:</td>
                        <td style="padding: 10px 8px; color: #7f1d1d; font-weight: 700;">{step.due_date.strftime('%d.%m.%Y %H:%M')}</td>
                    </tr>
                """
                html = cls._build_email_template(
                    header_title="Просрочка согласования документа",
                    greeting_text=greeting,
                    document_info_rows=rows,
                    action_button_url=f"/logistics/docflow/{step.document.id}/",
                    action_button_text="Немедленно согласовать",
                    event_kind="danger",
                )
                overdue_sent += cls.send_html_notification_email(subject, html, emails)
            cls._send_messenger_notifications(
                recipients,
                f"⏰ <b>СЭД: Просрочено согласование</b>\n<b>№:</b> {step.document.reg_number or step.document.title}\n<b>Этап:</b> {step.step_name}\n<b>Просрочено с:</b> {step.due_date.strftime('%d.%m.%Y %H:%M')}",
                f"⏰ **СЭД: Просрочено согласование**\n**№:** {step.document.reg_number or step.document.title}\n**Этап:** {step.step_name}\n**Просрочено с:** {step.due_date.strftime('%d.%m.%Y %H:%M')}",
                step.document,
                buttons_mode="acquaintance" if getattr(step, "is_acquaintance", False) else "approve",
            )

        return {
            "approaching_count": approaching_steps.count(),
            "approaching_emails_sent": approaching_sent,
            "overdue_count": overdue_steps.count(),
            "overdue_emails_sent": overdue_sent,
        }
