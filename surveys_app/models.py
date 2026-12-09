import hashlib
import hmac

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django_ckeditor_5.fields import CKEditor5Field

from customers_app.models import DataBaseUser, Division


class Survey(models.Model):
    """Корпоративный опрос с гибкой настройкой аудитории, сроков, условий и вопросов."""

    STATUS_DRAFT = "draft"
    STATUS_SCHEDULED = "scheduled"
    STATUS_ACTIVE = "active"
    STATUS_COMPLETED = "completed"

    STATUS_LABELS = {
        STATUS_DRAFT: "Черновик",
        STATUS_SCHEDULED: "Запланирован",
        STATUS_ACTIVE: "Идёт сейчас",
        STATUS_COMPLETED: "Завершён",
    }

    created_date = models.DateField("Дата опроса", default=timezone.localdate)
    title = models.CharField("Заголовок опроса", max_length=255)
    description = CKEditor5Field(
        "Текст опроса", config_name="extends", blank=True, default=""
    )
    initiator = models.ForeignKey(
        DataBaseUser,
        verbose_name="Инициатор",
        on_delete=models.PROTECT,
        related_name="initiated_surveys",
    )
    responsibles = models.ManyToManyField(
        DataBaseUser,
        verbose_name="Ответственные лица",
        blank=True,
        related_name="responsible_surveys",
    )

    # Аудитория
    all_employees = models.BooleanField("Для всех сотрудников", default=False)
    audience_divisions = models.ManyToManyField(
        Division,
        verbose_name="Подразделения аудитории",
        blank=True,
        related_name="division_surveys",
    )
    audience_users = models.ManyToManyField(
        DataBaseUser,
        verbose_name="Сотрудники аудитории",
        blank=True,
        related_name="participant_surveys",
    )

    # Сроки проведения
    starts_at = models.DateTimeField("Дата и время начала")
    ends_at = models.DateTimeField("Дата и время окончания")

    # Условия прохождения и рассылка
    is_anonymous = models.BooleanField(
        "Анонимный опрос",
        default=False,
        help_text="Ответы сохраняются без привязки к ФИО сотрудника. Система фиксирует только факт участия для контроля явки.",
    )
    allow_revote = models.BooleanField(
        "Разрешить изменение ответа до окончания",
        default=False,
    )
    show_results_to_participants = models.BooleanField(
        "Показывать итоги участникам после завершения",
        default=True,
    )
    auto_notify = models.BooleanField(
        "Отправлять приглашения при начале опроса",
        default=True,
    )
    allow_result_adjustment = models.BooleanField(
        "Разрешить корректировку итогов",
        default=False,
        help_text="Позволяет инициатору опроса вручную корректировать итоговые показатели на вкладке результатов.",
    )
    adjusted_participated_count = models.PositiveIntegerField(
        "Скорректированное число участников",
        null=True,
        blank=True,
    )
    is_published = models.BooleanField("Опубликован", default=True)

    invitations_sent_at = models.DateTimeField(
        "Приглашения отправлены", null=True, blank=True
    )
    created_at = models.DateTimeField("Создан", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлён", auto_now=True)

    class Meta:
        verbose_name = "Опрос"
        verbose_name_plural = "Опросы"
        ordering = ["-created_date", "-created_at"]

    def __str__(self) -> str:
        return self.title

    def get_absolute_url(self) -> str:
        return reverse("surveys_app:survey_detail", kwargs={"pk": self.pk})

    @property
    def status(self) -> str:
        if not self.is_published:
            return self.STATUS_DRAFT
        now = timezone.now()
        if now < self.starts_at:
            return self.STATUS_SCHEDULED
        if now < self.ends_at:
            return self.STATUS_ACTIVE
        return self.STATUS_COMPLETED

    @property
    def status_label(self) -> str:
        return self.STATUS_LABELS.get(self.status, self.status)

    def get_audience_queryset(self):
        """Возвращает QuerySet активных сотрудников, входящих в аудиторию опроса."""
        base_qs = DataBaseUser.objects.filter(is_active=True).exclude(username="proxmox")
        if self.all_employees:
            return base_qs.filter(type_users="staff_member")

        div_ids = list(self.audience_divisions.values_list("pk", flat=True))
        user_ids = list(self.audience_users.values_list("pk", flat=True))
        if not div_ids and not user_ids:
            return DataBaseUser.objects.none()

        cond = Q()
        if user_ids:
            cond |= Q(pk__in=user_ids)
        if div_ids:
            cond |= Q(user_work_profile__divisions_id__in=div_ids)
        return base_qs.filter(cond).distinct()

    def is_manager(self, user) -> bool:
        if not user or not user.is_authenticated:
            return False
        if user.is_superuser or user.pk == self.initiator_id:
            return True
        return self.responsibles.filter(pk=user.pk).exists()

    def is_in_audience(self, user) -> bool:
        if not user or not user.is_authenticated:
            return False
        return self.get_audience_queryset().filter(pk=user.pk).exists()

    def can_view(self, user) -> bool:
        if not user or not user.is_authenticated:
            return False
        if self.is_manager(user):
            return True
        if not self.is_published:
            return False
        if timezone.now() < self.starts_at:
            return False
        return self.is_in_audience(user)

    def can_vote(self, user) -> bool:
        if not user or not user.is_authenticated:
            return False
        return self.status == self.STATUS_ACTIVE and self.is_in_audience(user)

    def can_view_results(self, user) -> bool:
        if not user or not user.is_authenticated:
            return False
        if self.is_manager(user):
            return True
        return (
            self.status == self.STATUS_COMPLETED
            and self.show_results_to_participants
            and self.is_in_audience(user)
        )

    def can_adjust_results(self, user) -> bool:
        if not user or not user.is_authenticated or not self.allow_result_adjustment:
            return False
        return user.is_superuser or user.pk == self.initiator_id

    def make_anonymous_token(self, user) -> str:
        """Генерирует необратимый HMAC-токен для переголосования в анонимном опросе."""
        key = str(settings.SECRET_KEY).encode("utf-8")
        msg = f"survey:{self.pk}:user:{user.pk}".encode("utf-8")
        return hmac.new(key, msg, hashlib.sha256).hexdigest()


class SurveyQuestion(models.Model):
    """Вопрос опроса с индивидуальным типом выбора и настройками."""

    TYPE_SINGLE = "single"
    TYPE_MULTIPLE = "multiple"
    TYPE_TEXT = "text"

    TYPE_CHOICES = [
        (TYPE_SINGLE, "Один вариант"),
        (TYPE_MULTIPLE, "Несколько вариантов"),
        (TYPE_TEXT, "Свободный ответ"),
    ]

    survey = models.ForeignKey(
        Survey,
        verbose_name="Опрос",
        on_delete=models.CASCADE,
        related_name="questions",
    )
    order = models.PositiveIntegerField("Порядок", default=0)
    text = models.CharField("Текст вопроса", max_length=500)
    question_type = models.CharField(
        "Тип вопроса", max_length=16, choices=TYPE_CHOICES, default=TYPE_SINGLE
    )
    is_required = models.BooleanField("Обязательный вопрос", default=True)
    allow_other = models.BooleanField("Разрешить «Свой вариант»", default=False)

    class Meta:
        verbose_name = "Вопрос опроса"
        verbose_name_plural = "Вопросы опроса"
        ordering = ["order", "id"]

    def __str__(self) -> str:
        return f"{self.order + 1}. {self.text[:80]}"


class SurveyChoice(models.Model):
    """Вариант ответа на вопрос опроса."""

    question = models.ForeignKey(
        SurveyQuestion,
        verbose_name="Вопрос",
        on_delete=models.CASCADE,
        related_name="choices",
    )
    order = models.PositiveIntegerField("Порядок", default=0)
    text = models.CharField("Вариант ответа", max_length=300)

    class Meta:
        verbose_name = "Вариант ответа"
        verbose_name_plural = "Варианты ответов"
        ordering = ["order", "id"]

    def __str__(self) -> str:
        return self.text


class SurveyParticipation(models.Model):
    """Факт участия сотрудника в опросе (отделён от ответов для обеспечения анонимности)."""

    survey = models.ForeignKey(
        Survey,
        verbose_name="Опрос",
        on_delete=models.CASCADE,
        related_name="participations",
    )
    user = models.ForeignKey(
        DataBaseUser,
        verbose_name="Сотрудник",
        on_delete=models.CASCADE,
        related_name="survey_participations",
    )
    submitted_at = models.DateTimeField("Дата прохождения", auto_now_add=True)
    updated_at = models.DateTimeField("Дата изменения", auto_now=True)

    class Meta:
        verbose_name = "Участие в опросе"
        verbose_name_plural = "Участия в опросах"
        unique_together = ("survey", "user")
        ordering = ["-submitted_at"]

    def __str__(self) -> str:
        return f"{self.user} — {self.survey}"


class SurveySubmission(models.Model):
    """Отправленный набор ответов. При анонимном опросе поле user всегда NULL."""

    survey = models.ForeignKey(
        Survey,
        verbose_name="Опрос",
        on_delete=models.CASCADE,
        related_name="submissions",
    )
    user = models.ForeignKey(
        DataBaseUser,
        verbose_name="Сотрудник",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="survey_submissions",
    )
    anonymous_token = models.CharField(
        "Токен переголосования", max_length=64, blank=True, default=""
    )
    submitted_at = models.DateTimeField("Отправлено", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлено", auto_now=True)

    class Meta:
        verbose_name = "Заполненная анкета"
        verbose_name_plural = "Заполненные анкеты"
        ordering = ["-submitted_at"]

    def __str__(self) -> str:
        author = str(self.user) if self.user else "Анонимно"
        return f"Анкета #{self.pk} ({author}) — {self.survey}"


class SurveyAnswer(models.Model):
    """Ответ на конкретный вопрос внутри заполненной анкеты."""

    submission = models.ForeignKey(
        SurveySubmission,
        verbose_name="Анкета",
        on_delete=models.CASCADE,
        related_name="answers",
    )
    question = models.ForeignKey(
        SurveyQuestion,
        verbose_name="Вопрос",
        on_delete=models.CASCADE,
        related_name="answers",
    )
    selected_choices = models.ManyToManyField(
        SurveyChoice,
        verbose_name="Выбранные варианты",
        blank=True,
        related_name="answers",
    )
    text_answer = models.TextField(
        "Текстовый ответ / Свой вариант", blank=True, default=""
    )

    class Meta:
        verbose_name = "Ответ на вопрос"
        verbose_name_plural = "Ответы на вопросы"
        unique_together = ("submission", "question")

    def __str__(self) -> str:
        return f"Ответ на вопрос #{self.question_id} (анкета #{self.submission_id})"


class SurveyNotificationLog(models.Model):
    """Журнал почтовых уведомлений и напоминаний по опросам."""

    TYPE_INVITE = "invite"
    TYPE_REMINDER = "reminder"

    TYPE_CHOICES = [
        (TYPE_INVITE, "Приглашение"),
        (TYPE_REMINDER, "Напоминание"),
    ]

    survey = models.ForeignKey(
        Survey,
        verbose_name="Опрос",
        on_delete=models.CASCADE,
        related_name="notification_logs",
    )
    user = models.ForeignKey(
        DataBaseUser,
        verbose_name="Сотрудник",
        on_delete=models.CASCADE,
        related_name="survey_notification_logs",
    )
    notification_type = models.CharField(
        "Тип уведомления", max_length=20, choices=TYPE_CHOICES, default=TYPE_INVITE
    )
    email = models.EmailField("Email", blank=True, default="")
    sent_at = models.DateTimeField("Отправлено", auto_now_add=True)
    is_success = models.BooleanField("Успешно", default=True)
    error_message = models.CharField("Ошибка", max_length=300, blank=True, default="")

    class Meta:
        verbose_name = "Лог уведомления об опросе"
        verbose_name_plural = "Логи уведомлений об опросах"
        ordering = ["-sent_at"]

    def __str__(self) -> str:
        return f"{self.get_notification_type_display()} -> {self.email} ({self.survey})"


class SurveyResultAdjustment(models.Model):
    """Опциональная ручная корректировка итоговых показателей по вариантам ответа (инициатор / администратор)."""

    survey = models.ForeignKey(
        Survey,
        verbose_name="Опрос",
        on_delete=models.CASCADE,
        related_name="result_adjustments",
    )
    question = models.ForeignKey(
        SurveyQuestion,
        verbose_name="Вопрос",
        on_delete=models.CASCADE,
        related_name="result_adjustments",
    )
    choice = models.ForeignKey(
        SurveyChoice,
        verbose_name="Вариант ответа",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="result_adjustments",
    )
    is_other = models.BooleanField("Для поля «Свой вариант»", default=False)
    adjusted_count = models.PositiveIntegerField(
        "Скорректированное количество голосов", default=0
    )
    updated_at = models.DateTimeField("Обновлено", auto_now=True)

    class Meta:
        verbose_name = "Корректировка итогов"
        verbose_name_plural = "Корректировки итогов"
        constraints = [
            models.UniqueConstraint(
                fields=["question", "choice"],
                condition=Q(is_other=False),
                name="uniq_survey_adj_question_choice",
            ),
            models.UniqueConstraint(
                fields=["question"],
                condition=Q(is_other=True),
                name="uniq_survey_adj_question_other",
            ),
        ]

    def __str__(self) -> str:
        target = "Свой вариант" if self.is_other else str(self.choice)
        return f"Корректировка #{self.survey_id} / {target}: {self.adjusted_count}"
