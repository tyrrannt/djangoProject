from django.contrib import admin

try:
    from unfold.admin import ModelAdmin, TabularInline
except ImportError:
    from django.contrib.admin import ModelAdmin, TabularInline

from surveys_app.models import (
    Survey,
    SurveyNotificationLog,
    SurveyParticipation,
    SurveyQuestion,
)


class SurveyQuestionInline(TabularInline):
    model = SurveyQuestion
    extra = 0
    fields = ("order", "text", "question_type", "is_required", "allow_other")


@admin.register(Survey)
class SurveyAdmin(ModelAdmin):
    list_display = (
        "title",
        "created_date",
        "initiator",
        "starts_at",
        "ends_at",
        "is_anonymous",
        "is_published",
    )
    list_filter = ("is_published", "is_anonymous", "all_employees", "auto_notify", "allow_result_adjustment")
    search_fields = ("title", "initiator__last_name", "initiator__first_name")
    filter_horizontal = ("responsibles", "audience_divisions", "audience_users")
    inlines = [SurveyQuestionInline]


@admin.register(SurveyParticipation)
class SurveyParticipationAdmin(ModelAdmin):
    list_display = ("survey", "user", "submitted_at", "updated_at")
    list_filter = ("survey",)
    search_fields = ("survey__title", "user__last_name", "user__first_name")


@admin.register(SurveyNotificationLog)
class SurveyNotificationLogAdmin(ModelAdmin):
    list_display = ("survey", "user", "notification_type", "email", "is_success", "sent_at")
    list_filter = ("notification_type", "is_success")
    search_fields = ("survey__title", "email", "user__last_name")
