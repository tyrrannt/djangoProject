from django.urls import path

from surveys_app import views

app_name = "surveys_app"

urlpatterns = [
    path("", views.survey_list, name="survey_list"),
    path("create/", views.survey_create, name="survey_create"),
    path("<int:pk>/", views.survey_detail, name="survey_detail"),
    path("<int:pk>/edit/", views.survey_edit, name="survey_edit"),
    path("<int:pk>/vote/", views.survey_vote, name="survey_vote"),
    path("<int:pk>/results-data/", views.survey_results_json, name="survey_results_json"),
    path("<int:pk>/adjust-results/", views.survey_adjust_results, name="survey_adjust_results"),
    path("<int:pk>/export-excel/", views.survey_export_excel, name="survey_export_excel"),
    path("<int:pk>/notify/", views.survey_send_notifications, name="survey_send_notifications"),
    path("<int:pk>/delete/", views.survey_delete, name="survey_delete"),
]
