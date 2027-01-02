from django.conf import settings
from django.urls import path, include
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from . import views
from . import api_views
from . import webauthn_views
from . import cades_views
from . import views_org_structure
from . import views_onboarding
from . import views_onboarding_docs
from . import views_payroll_reports
from . import views_staff_categories
from . import views_tariffication
from . import views_command_search
from . import views_voice
from . import views_handoff
from . import views_report_access
from .views import lock_screen, DataBaseUserViewSet, ApartmentsUsageReportView, BiometricConsentListView, \
    BiometricConsentDetailView, BiometricConsentCreateView, BiometricConsentUpdateView, BiometricConsentDeleteView, \
    BiometricConsentRevokeView, EmployeeBiometricConsentsListView, ApiGetEmployeeConsentStatusView, \
    GenerateConsentDocumentView, ApartmentOccupancyReportView
from rest_framework.routers import DefaultRouter

router = DefaultRouter()
router.register(r'databaseuser', DataBaseUserViewSet)

# from .views import (
#     AffiliationListView,
#     AffiliationDetailView,
#     AffiliationCreateView,
#     AffiliationUpdateView,
#     AffiliationDeleteView,
# )

app_name = "customers_app"

urlpatterns = [
    path("auth-check/", views.auth_check),
    # PWA Web Push (активно используется pwa_manager.js)
    path('api/push/vapid-key/', api_views.VapidKeyAPIView.as_view(), name='api_push_vapid_key'),
    path('api/push/subscribe/', api_views.PushSubscriptionAPIView.as_view(), name='api_push_subscribe'),
    # Passkeys / WebAuthn Endpoints
    path('api/passkey/register/options/', webauthn_views.webauthn_register_options, name='passkey_register_options'),
    path('api/passkey/register/verify/', webauthn_views.webauthn_register_verify, name='passkey_register_verify'),
    path('api/passkey/login/options/', webauthn_views.webauthn_login_options, name='passkey_login_options'),
    path('api/passkey/login/verify/', webauthn_views.webauthn_login_verify, name='passkey_login_verify'),
    path('api/passkey/list/', webauthn_views.webauthn_passkey_list, name='passkey_list'),
    path('api/passkey/<int:pk>/delete/', webauthn_views.webauthn_passkey_delete, name='passkey_delete'),
    path('api/passkey/<int:pk>/rename/', webauthn_views.webauthn_passkey_rename, name='passkey_rename'),
    # CAdES / ЭЦП (КриптоПро / Рутокен / ГОСТ) Endpoints
    path('api/cert/login/challenge/', cades_views.cades_login_challenge, name='cades_login_challenge'),
    path('api/cert/login/verify/', cades_views.cades_login_verify, name='cades_login_verify'),
    path('api/cert/list/', cades_views.cades_cert_list, name='cades_cert_list'),
    path('api/cert/register/verify/', cades_views.cades_cert_register, name='cades_cert_register'),
    path('api/cert/<int:pk>/delete/', cades_views.cades_cert_delete, name='cades_cert_delete'),
    # Интерактивная ознакомительная экскурсия по порталу (Onboarding Tour)
    path('api/onboarding/complete/', views_onboarding.onboarding_complete_api, name='onboarding_complete'),
    path('api/onboarding/reset/', views_onboarding.onboarding_reset_api, name='onboarding_reset'),
    # Быстрый глобальный поиск (Command Palette Ctrl+K)
    path('api/command-search/', views_command_search.command_search_api, name='command_search_api'),
    # Локальный голосовой ввод (faster-whisper через БАРКОЛ AI)
    path('api/voice/transcribe/', views_voice.voice_transcribe_api, name='voice_transcribe_api'),
    # Мгновенный переход с мобильного на ПК (Portal Handoff)
    path('api/handoff/push/', views_handoff.handoff_push_api, name='handoff_push_api'),
    path('api/handoff/poll/', views_handoff.handoff_poll_api, name='handoff_poll_api'),
    path('api/handoff/ack/', views_handoff.handoff_ack_api, name='handoff_ack_api'),
    path('api/handoff/send-messenger/', views_handoff.handoff_send_messenger_api, name='handoff_send_messenger_api'),
    path("", views.index, name="index"),
    path("login/", views.login, name="login"),
    path("logout/", views.logout, name="logout"),
    path("register/", views.SignUpView.as_view(), name="register"),
    path(
        "profile/<int:pk>/", views.DataBaseUserProfileDetail.as_view(), name="profile"
    ),
    path("post/add/", views.PostsAddView.as_view(), name="post_add"),
    path("post/", views.PostsListView.as_view(), name="post_list"),
    path("post/<int:pk>/", views.PostsDetailView.as_view(), name="post"),
    path("post/<int:pk>/update/", views.PostsUpdateView.as_view(), name="post_update"),
    # path('profile/<int:pk>/update/', views.DataBaseUserUpdate.as_view(), name='profile_update'),
    path(
        "counteragent/", views.CounteragentListView.as_view(), name="counteragent_list"
    ),
    path("counteragent/add/", views.CounteragentAdd.as_view(), name="counteragent_add"),
    path(
        "counteragent/<int:pk>/",
        views.CounteragentDetail.as_view(),
        name="counteragent",
    ),
    path('counteragent/duplicates-report/', views.duplicates_report, name='duplicates_report'),
    path("documents/", views.CounteragentDocumentsList.as_view(), name="documents_list"),
    path("documents/add/", views.CounteragentDocumentsAdd.as_view(), name="documents_add"),
    path("documents/<int:pk>/update/", views.CounteragentDocumentsUpdate.as_view(), name="documents_update"),
    path(
        "counteragent/<int:pk>/update/",
        views.CounteragentUpdate.as_view(),
        name="counteragent_update",
    ),
    path("staff/", views.StaffListView.as_view(), name="staff_list"),
    path("staff/sync/start/", views.StaffSyncStartView.as_view(), name="staff_sync_start"),
    path("staff/sync/status/", views.StaffSyncStatusView.as_view(), name="staff_sync_status"),
    path("staff/sync/export/", views.StaffSyncExportView.as_view(), name="staff_sync_export"),
    path("staff/<int:pk>/", views.StaffDetail.as_view(), name="staff"),
    path("staff/<int:pk>/update/", views.StaffUpdate.as_view(), name="staff_update"),
    path("divisions/", views.DivisionsList.as_view(), name="divisions_list"),
    path("divisions/structure-editor/", views_tariffication.division_structure_editor, name="division_structure_editor"),
    path("divisions/structure-editor/save/", views_tariffication.division_structure_save, name="division_structure_save"),
    path("divisions/add/", views.DivisionsAdd.as_view(), name="divisions_add"),
    path("divisions/<int:pk>/", views.DivisionsDetail.as_view(), name="divisions"),
    path(
        "divisions/<int:pk>/update/",
        views.DivisionsUpdate.as_view(),
        name="divisions_update",
    ),
    path("jobs/", views.JobsList.as_view(), name="jobs_list"),
    path("jobs/add/", views.JobsAdd.as_view(), name="jobs_add"),
    path("jobs/<int:pk>/", views.JobsDetail.as_view(), name="jobs"),
    path("jobs/<int:pk>/update/", views.JobsUpdate.as_view(), name="jobs_update"),
    path(
        "harmful/", views.HarmfulWorkingConditionsList.as_view(), name="harmfuls_list"
    ),
    path("group/", views.GroupListView.as_view(), name="group_list"),
    path("group/add/", views.GroupCreateView.as_view(), name="group_add"),
    path(
        "group/<int:pk>/update/", views.GroupUpdateView.as_view(), name="group_update"
    ),
    path(
        "passphrase/<int:pk>/update/",
        views.ChangePassPraseUpdate.as_view(),
        name="passphrase_update",
    ),
    path(
        "avatar/<int:pk>/update/",
        views.ChangeAvatarUpdate.as_view(),
        name="avatar_update",
    ),
    path('lock-screen/', lock_screen, name='lock_screen'),
    path('generate_qr_code/<path:current_url>/', views.generate_qr_code, name='generate_qr_code'),
    path('auth_with_token/', views.auth_with_token, name='auth_with_token'),
    path('generate-config/', views.generate_config_file, name='generate_config_file'),
    path('generate-employee-file/<int:pk>/', views.generate_employee_file, name='generate_employee_file'),
    path('game/', views.game, name='game'),
    path('save_stats/', views.save_stats, name='save_stats'),
    path('get_leaderboard/', views.get_leaderboard, name='get_leaderboard'),
    path('inactive_users/', views.inactive_users_report, name='inactive_users_report'),
    path('apartments-usage-report/', ApartmentsUsageReportView.as_view(), name='apartments_usage_report'),
    path('apartment-occupancy-report/', ApartmentOccupancyReportView.as_view(), name='apartment_occupancy_report'),

    # Стандартные CRUD и пакетная генерация документов при приёме
    path('biometric/', BiometricConsentListView.as_view(), name='biometric_consent_list'),
    path('biometric/hire-package/', views_onboarding_docs.HirePackageGenerateView.as_view(), name='hire_package_generate'),
    path('biometric/<int:pk>/', BiometricConsentDetailView.as_view(), name='biometric_consent_detail'),
    path('biometric/create/', BiometricConsentCreateView.as_view(), name='biometric_consent_create'),
    path('biometric/<int:pk>/edit/', BiometricConsentUpdateView.as_view(), name='biometric_consent_edit'),
    path('biometric/<int:pk>/delete/', BiometricConsentDeleteView.as_view(), name='biometric_consent_delete'),

    # Специальные действия
    path('biometric/<int:pk>/revoke/', BiometricConsentRevokeView.as_view(), name='biometric_consent_revoke'),

    # Фильтрация по сотруднику
    path('biometric/employee/<int:employee_id>/', EmployeeBiometricConsentsListView.as_view(), name='biometric_consent_employee_consents'),
    path('<int:pk>/generate/', GenerateConsentDocumentView.as_view(), name='generate_document'),

    # API
    path('api/employee/<int:employee_id>/consent-status/', ApiGetEmployeeConsentStatusView.as_view(),
         name='api_consent_status'),
    path('api/signer/<int:signer_id>/poas/', views_onboarding_docs.api_signer_poas, name='api_signer_poas'),

    # Организационная структура компании (Конструктор блок-схемы & API)
    path('org-structure/', views_org_structure.OrgStructureBuilderView.as_view(), name='org_structure_builder'),
    path('api/org-structure/data/', views_org_structure.OrgStructureDataApiView.as_view(), name='api_org_structure_data'),
    path('api/org-structure/save-layout/', views_org_structure.OrgStructureSaveLayoutApiView.as_view(), name='api_org_structure_save_layout'),
    path('api/org-structure/node/save/', views_org_structure.OrgStructureNodeSaveApiView.as_view(), name='api_org_structure_node_save'),
    path('api/org-structure/node/delete/', views_org_structure.OrgStructureNodeDeleteApiView.as_view(), name='api_org_structure_node_delete'),
    path('api/org-structure/node/assign-leader/', views_org_structure.OrgStructureAssignLeaderApiView.as_view(), name='api_org_structure_assign_leader'),
    path('api/org-structure/node/<int:node_id>/history/', views_org_structure.OrgStructureNodeHistoryApiView.as_view(), name='api_org_structure_node_history'),
    path('api/org-structure/create-version/', views_org_structure.OrgStructureCreateVersionApiView.as_view(), name='api_org_structure_create_version'),

    # Аналитика начислений и отчёты (КНД 1151162 + 1С OData read-only)
    path('payroll-reports/', views_payroll_reports.payroll_reports_dashboard, name='payroll_reports_dashboard'),
    path('payroll-reports/upload-xml/', views_payroll_reports.payroll_upload_xml, name='payroll_upload_xml'),
    path('payroll-reports/sync-odata/', views_payroll_reports.payroll_sync_odata, name='payroll_sync_odata'),
    path('payroll-reports/employee/<str:person_key>/', views_payroll_reports.payroll_employee_card, name='payroll_employee_card'),
    path('payroll-reports/export/', views_payroll_reports.payroll_export_excel, name='payroll_export_excel'),
    path('payroll-reports/batch/<int:batch_id>/delete/', views_payroll_reports.payroll_delete_batch, name='payroll_delete_batch'),
    path('payroll-reports/rematch/', views_payroll_reports.payroll_rematch_unmatched, name='payroll_rematch_unmatched'),
    # Тарификация (история снимков, настройка начислений, аналитика и Excel)
    path('tariffication/', views_tariffication.tariff_dashboard, name='tariff_dashboard'),
    path('tariffication/analytics/', views_tariffication.tariff_analytics, name='tariff_analytics'),
    path('tariffication/settings/', views_tariffication.tariff_settings, name='tariff_settings'),
    path('tariffication/<int:pk>/', views_tariffication.tariff_detail, name='tariff_detail'),
    path('tariffication/<int:pk>/export/', views_tariffication.tariff_export_excel, name='tariff_export_excel'),
    path('tariffication/<int:pk>/refresh/', views_tariffication.tariff_refresh, name='tariff_refresh'),
    path('tariffication/<int:pk>/delete/', views_tariffication.tariff_delete, name='tariff_delete'),
    path('tariffication/<int:pk>/lines/<int:line_id>/update/', views_tariffication.tariff_line_update, name='tariff_line_update'),
    path('tariffication/<int:pk>/lines/<int:line_id>/delete/', views_tariffication.tariff_line_delete, name='tariff_line_delete'),
    path('payslip/pdf/', views.payslip_pdf_view, name='payslip_pdf'),

    # Справочник категорий персонала (АУП, ИТП, ЧЛЭ, Прочий персонал)
    path('staff-categories/', views_staff_categories.staff_categories_manage, name='staff_categories_manage'),
    path('staff-categories/save/', views_staff_categories.staff_categories_save_action, name='staff_categories_save'),

    # Управление доступом к отчётам портала
    path('reports-access/', views_report_access.ReportAccessListView.as_view(), name='report_access_list'),
    path('reports-access/add/', views_report_access.ReportAccessCreateView.as_view(), name='report_access_add'),
    path('reports-access/<int:pk>/edit/', views_report_access.ReportAccessUpdateView.as_view(), name='report_access_edit'),
    path('reports-access/<int:pk>/toggle/', views_report_access.ReportAccessToggleView.as_view(), name='report_access_toggle'),
    path('reports-access/<int:pk>/delete/', views_report_access.ReportAccessDeleteView.as_view(), name='report_access_delete'),
    path('reports-access/item/<int:pk>/policy/', views_report_access.ReportItemPolicyUpdateView.as_view(), name='report_item_policy'),
    path('reports-access/items/bulk-policy/', views_report_access.ReportItemsBulkPolicyView.as_view(), name='report_items_bulk_policy'),
    path('reports-access/items/add/', views_report_access.ReportItemCreateView.as_view(), name='report_item_add'),
]

# Нативное мобильное REST API (Android/iOS) и JWT — подключается только при ENABLE_MOBILE_API=True
if getattr(settings, "ENABLE_MOBILE_API", False):
    urlpatterns += [
        path('api/', include(router.urls)),
        path('api/v1/profile/', api_views.UserProfileAPIView.as_view(), name='api_profile'),
        path('api/profile/payroll/', api_views.PayrollAPIView.as_view(), name='api_payroll'),
        path('api/profile/work-time/', api_views.WorkTimeAPIView.as_view(), name='api_work_time'),
        path('api/profile/report-card/add/', api_views.ReportCardManualCreateAPIView.as_view(), name='api_report_card_add'),
        path('api/profile/report-card/', api_views.ReportCardManualListAPIView.as_view(), name='api_report_card_list'),
        path('api/profile/report-card/<int:pk>/', api_views.ReportCardManualDetailAPIView.as_view(), name='api_report_card_detail'),
        path('api/token/', TokenObtainPairView.as_view(), name='token_obtain_pair'),
        path('api/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    ]

    # path(
    #     "password/<int:pk>/update/",
    #     views.ChangeAvatarUpdate.as_view(),
    #     name="avatar_update",
    # ),
    # path("affiliation/", AffiliationListView.as_view(), name="affiliation-list"),
    # path(
    #     "affiliation/<int:pk>",
    #     AffiliationDetailView.as_view(),
    #     name="affiliation-detail",
    # ),
    # path(
    #     "affiliation/create/",
    #     AffiliationCreateView.as_view(),
    #     name="affiliation-create",
    # ),
    # path(
    #     "affiliation/<int:pk>/update/",
    #     AffiliationUpdateView.as_view(),
    #     name="affiliation-update",
    # ),
    # path(
    #     "affiliation/<int:pk>/delete/",
    #     AffiliationDeleteView.as_view(),
    #     name="affiliation-delete",
    # ),
