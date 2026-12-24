from django.urls import path
from . import views
from .views import contract_report_view, export_contracts_excel
from .views_ai import (
    ContractAIExtractView,
    ContractAICompareView,
    ContractAIStatusView,
    ContractAISummarizeFieldView,
    ContractApplyAIUpdatesView,
    ContractQuickAddDocsView,
    ContractSlaveAIExtractView,
    ContractSlavesBulkUpdateView,
)
from .views_access import (
    ContractAccessCreateView,
    ContractAccessDeleteView,
    ContractAccessListView,
    ContractAccessToggleView,
    ContractAccessUpdateView,
    CounteragentAutocompleteView,
    TypeContractAccessBulkSaveView,
    TypeContractSyncExistingView,
)

app_name = 'contracts_app'

urlpatterns = [
    path('', views.ContractList.as_view(), name='index'),
    path('admin/', views.ContractListAdmin.as_view(), name='index-admin'),
    # path(r'^pdf', views.pdf, name='pdf'),
    path('search/', views.ContractSearch.as_view(), name='search'),
    path('create/', views.ContractAdd.as_view(), name='create'),
    path('<int:pk>/', views.ContractDetail.as_view(), name='detail'),
    path('<int:pk>/update/', views.ContractUpdate.as_view(), name='update'),
    path('<int:pk>/delete/', views.ContractDelete.as_view(), name='delete'),
    path('<int:pk>/postadd/', views.ContractPostAdd.as_view(), name='post_add'),
    path('<int:pk>/posts/', views.ContractPostList.as_view(), name='post_list'),
    path('posts/del/<int:pk>/', views.ContractPostDelete.as_view(), name='post_del'),
    path('typedocuments/', views.TypeDocumentsList.as_view(), name='typedocuments_list'),
    path('typedocuments/add/', views.TypeDocumentsAdd.as_view(), name='typedocuments_add'),
    path('typedocuments/<int:pk>/', views.TypeDocumentsDetail.as_view(), name='typedocuments'),
    path('typedocuments/<int:pk>/update/', views.TypeDocumentsUpdate.as_view(), name='typedocuments_update'),
    path('typecontracts/', views.TypeContractsList.as_view(), name='typecontracts_list'),
    path('typecontracts/add/', views.TypeContractsAdd.as_view(), name='typecontracts_add'),
    path('typecontracts/<int:pk>/', views.TypeContractsDetail.as_view(), name='typecontracts'),
    path('typecontracts/<int:pk>/update/', views.TypeContractsUpdate.as_view(), name='typecontracts_update'),
    path('typepropertys/', views.TypePropertysList.as_view(), name='typepropertys_list'),
    path('typepropertys/add/', views.TypePropertysAdd.as_view(), name='typepropertys_add'),
    path('typepropertys/<int:pk>/', views.TypePropertysDetail.as_view(), name='typepropertys'),
    path('typepropertys/<int:pk>/update/', views.TypePropertysUpdate.as_view(), name='typepropertys_update'),
    path('estate/', views.EstateList.as_view(), name='estate_list'),
    path('estate/add/', views.EstateAdd.as_view(), name='estate_add'),
    path('estate/<int:pk>/', views.EstateDetail.as_view(), name='estate'),
    path('estate/<int:pk>/update/', views.EstateUpdate.as_view(), name='estate_update'),
    path('check/', views.counteragent_check, name='counteragent_check'),
    path('check/add-counteragent/', views.counteragent_add_from_dadata, name='counteragent_add_from_dadata'),
    path('api/counteragents/', views.ContractCounteragentSearchView.as_view(), name='counteragents_api'),
    path('api/ai/status/', ContractAIStatusView.as_view(), name='ai_status'),
    path('api/ai/extract/', ContractAIExtractView.as_view(), name='ai_extract'),
    path('<int:pk>/quick-add-docs/', ContractQuickAddDocsView.as_view(), name='quick_add_docs'),
    path('<int:pk>/compare/<int:slave_pk>/', ContractAICompareView.as_view(), name='ai_compare'),
    path('<int:pk>/apply-ai-updates/', ContractApplyAIUpdatesView.as_view(), name='apply_ai_updates'),
    path('<int:pk>/ai-field/', ContractAISummarizeFieldView.as_view(), name='ai_field'),
    path('<int:pk>/slaves/<int:slave_pk>/ai-extract/', ContractSlaveAIExtractView.as_view(), name='slave_ai_extract'),
    path('<int:pk>/slaves/bulk-update/', ContractSlavesBulkUpdateView.as_view(), name='slaves_bulk_update'),
    path("report/", contract_report_view, name="contract_report"),
    path("report/export/", export_contracts_excel, name="export_contracts_excel"),

    # Настройка персонального доступа к договорам (раздел Настройки)
    path("access/", ContractAccessListView.as_view(), name="access_list"),
    path("access/add/", ContractAccessCreateView.as_view(), name="access_add"),
    path("access/<int:pk>/edit/", ContractAccessUpdateView.as_view(), name="access_edit"),
    path("access/<int:pk>/toggle/", ContractAccessToggleView.as_view(), name="access_toggle"),
    path("access/<int:pk>/delete/", ContractAccessDeleteView.as_view(), name="access_delete"),
    path("access/types/save/", TypeContractAccessBulkSaveView.as_view(), name="access_types_save"),
    path("access/types/<int:pk>/sync/", TypeContractSyncExistingView.as_view(), name="access_type_sync"),
    path("access/api/counteragents/", CounteragentAutocompleteView.as_view(), name="access_counteragents_api"),

]
