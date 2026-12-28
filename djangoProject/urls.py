"""djangoProject URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.0/topics/http/urls/
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import JsonResponse
from django.urls import path, include
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

from django.views.generic import RedirectView, TemplateView

import library_app.views as library_views
import administration_app.views as administration_views
from customers_app import views_org_structure
from djangoProject.protected_media import protected_media_view

handler400 = library_views.show_400
handler403 = library_views.show_403
handler404 = library_views.show_404
handler500 = library_views.show_500

urlpatterns = [
    # Favicon redirect
    path('favicon.ico', RedirectView.as_view(url='/static/favicon.png', permanent=True), name='favicon'),

    # PWA Service Worker & Offline Fallback
    path('sw.js', TemplateView.as_view(
        template_name='customers_app/sw.js',
        content_type='application/javascript'
    ), name='service_worker'),
    path('offline/', TemplateView.as_view(
        template_name='customers_app/offline.html'
    ), name='pwa_offline'),

    # Chrome DevTools workspace probe handler
    path('.well-known/appspecific/com.chrome.devtools.json', lambda request: JsonResponse({})),

    path('', include('library_app.urls')),
    path('bklproxmoxadmin/', admin.site.urls),
    path('my-ip/', administration_views.check_my_ip, name='direct_my_ip'),

    # Direct Org Structure API Routes
    path('api/org-structure/data/', views_org_structure.OrgStructureDataApiView.as_view(), name='api_org_structure_data_direct'),
    path('api/org-structure/save-layout/', views_org_structure.OrgStructureSaveLayoutApiView.as_view(), name='api_org_structure_save_layout_direct'),
    path('api/org-structure/node/save/', views_org_structure.OrgStructureNodeSaveApiView.as_view(), name='api_org_structure_node_save_direct'),
    path('api/org-structure/node/delete/', views_org_structure.OrgStructureNodeDeleteApiView.as_view(), name='api_org_structure_node_delete_direct'),
    path('api/org-structure/node/assign-leader/', views_org_structure.OrgStructureAssignLeaderApiView.as_view(), name='api_org_structure_assign_leader_direct'),
    path('api/org-structure/node/<int:node_id>/history/', views_org_structure.OrgStructureNodeHistoryApiView.as_view(), name='api_org_structure_node_history_direct'),
    path('api/org-structure/create-version/', views_org_structure.OrgStructureCreateVersionApiView.as_view(), name='api_org_structure_create_version_direct'),

    path('users/', include('customers_app.urls')),
    path('contracts/', include('contracts_app.urls')),
    path('hr/', include('hrdepartment_app.urls')),
    path('logistics/', include('logistics_app.urls')),
    path('chat/', include('chat_app.urls')),
    path('portal/', include('administration_app.urls')),
    path('mirage/', include('telegram_app.urls')),
    path('max/', include('max_app.urls')),
    path('tasks/', include('tasks_app.urls')),
    path('tickets/', include('tickets_app.urls')),
    path('equipment/', include('ppequipment_app.urls')),
    path('pass/', include('password_manager.urls')),
    path('map/', include('map_viewer.urls')),
    path('flight/', include('flight_planning.urls')),
    path('finance/', include('finance_app.urls')),
    path('mail/', include('mailbox_app.urls')),
    path('testing/', include('testing_app.urls')),
    path('surveys/', include('surveys_app.urls')),
    path('ckeditor5/', include('django_ckeditor_5.urls'), name="ck_editor_5_upload_file"),
    path('media/<path:path>', protected_media_view, name='protected_media'),
]

# Нативное мобильное REST API и Swagger UI подключаются только при ENABLE_MOBILE_API=True
if getattr(settings, "ENABLE_MOBILE_API", False):
    urlpatterns += [
        path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
        path('api/schema/swagger-ui/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
        path('api/schema/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
        path('api/chat/', include('chat_app.api_urls')),
        path('api/', include('tickets_app.api_urls')),
        path('api/passwords/', include('password_manager.api_urls')),
        path('api/maps/', include('map_viewer.api_urls')),
        path('api/finance/', include('finance_app.api_urls')),
    ]

if settings.DEBUG:
    urlpatterns += [
        path('__debug__/', include('debug_toolbar.urls')),
    ]
