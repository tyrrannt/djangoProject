from django.urls import path
from hrdepartment_app.views_quarterly_bonus import (
    QuarterlyBonusCreateView,
    QuarterlyBonusDetailView,
    QuarterlyBonusSaveSeniorityDateApiView,
    QuarterlyBonusUpdateView,
)
from . import views
from . import views_jobdescription_report
from .views import MedicalExamination, MedicalExaminationAdd, MedicalExaminationUpdate, OfficialMemoList, \
    OfficialMemoAdd, OfficialMemoUpdate, ApprovalOficialMemoProcessList, ApprovalOficialMemoProcessAdd, \
    ApprovalOficialMemoProcessUpdate, BusinessProcessDirectionList, BusinessProcessDirectionAdd, \
    BusinessProcessDirectionUpdate, ReportApprovalOficialMemoProcessList, MedicalOrganisationList, \
    MedicalOrganisationAdd, MedicalOrganisationUpdate, PurposeList, PurposeAdd, PurposeUpdate, \
    DocumentsJobDescriptionList, DocumentsJobDescriptionAdd, DocumentsJobDescriptionDetail, \
    DocumentsJobDescriptionUpdate, DocumentsOrderList, DocumentsOrderAdd, DocumentsOrderDetail, DocumentsOrderUpdate, \
    PlaceProductionActivityList, PlaceProductionActivityAdd, PlaceProductionActivityDetail, \
    PlaceProductionActivityUpdate, ReportCardList, OfficialMemoDetail, \
    ApprovalOficialMemoProcessCancel, ReportCardDetail, ReportCardAdd, ReportCardUpdate, ReportCardDetailFact, \
    ReportCardListManual, ProvisionsList, ProvisionsAdd, ProvisionsDetail, ProvisionsUpdate, ReportCardListAdmin, \
    ReportCardDelete, ApprovalOficialMemoProcessReportList, OfficialMemoCancel, GuidanceDocumentsList, \
    GuidanceDocumentsAdd, GuidanceDocumentsDetail, GuidanceDocumentsUpdate, CreatingTeamList, CreatingTeamAdd, \
    CreatingTeamDetail, CreatingTeamUpdate, CreatingTeamAgreed, CreatingTeamSetNumber, ExpensesList, expenses_update, \
    ReportCardDetailYear, ReportCardDetailYearXLS, TimeSheetCreateView, TimeSheetDetailView, TimeSheetUpdateView, \
    TimeSheetDeleteView, TimeSheetListView, OutfitCardListView, OutfitCardCreateView, OutfitCardDetailView, \
    OutfitCardUpdateView, OutfitCardDeleteView, OutfitCardCRSDownloadView, OutfitCardIssueCRSView, \
    MaintenanceReleaseCertificateListView, MaintenanceReleaseCertificateDownloadView, \
    MaintenanceReleaseCertificateCreateView, OutfitCardCRSDataApiView, \
    MaintenanceEquipmentListView, MaintenanceEquipmentDetailView, \
    MaintenanceEquipmentCreateView, MaintenanceEquipmentUpdateView, MaintenanceEquipmentDeleteView, \
    EquipmentImportExcelView, EquipmentExportExcelView, \
    EquipmentVerificationRecordCreateView, EquipmentTypesByNameHTMXView, EquipmentAllocationDashboardView, \
    EquipmentTransferRequestListView, EquipmentTransferRequestCreateView, EquipmentTransferRequestStatusUpdateView, \
    ReportCardDetailIAS, filter_outfit_cards, acknowledge_document, \
    unacknowledge_document, seasonality_report, export_seasonality_data, absence_analysis, export_absence_data, \
    employee_absence_details, weekday_analysis, time_distribution, export_time_distribution, \
    ApprovalOficialMemoProcessDetail, management_dashboard, export_trips_csv, BriefingsList, BriefingsAdd, \
    BriefingsDetail, BriefingsUpdate, OperationalList, OperationalAdd, OperationalDetail, OperationalUpdate, \
    GetUserEventsView, GetTeamMembersView, BriefingsDelete, DataBaseUserEventList, DataBaseUserEventAdd, DataBaseUserEventDetail, \
    DataBaseUserEventUpdate, DataBaseUserEventDelete, BusinessProcessRoutesList, BusinessProcessRoutesAdd, \
    BusinessProcessRoutesUpdate, LaborProtectionList, LaborProtectionAdd, LaborProtectionDetail, LaborProtectionDelete, \
    LaborProtectionUpdate, LaborProtectionInstructionsDelete, LaborProtectionInstructionsUpdate, \
    LaborProtectionInstructionsDetail, LaborProtectionInstructionsAdd, LaborProtectionInstructionsList, \
    ExpenseReportView, ExportExpenseReportView, PSOMemoReportView, StudentAgreementListView, StudentAgreementCreateView, \
    StudentAgreementDetailView, StudentAgreementUpdateView, StudentAgreementDeleteView, generate_student_agreement, \
    PoaListView, PoaCreateView, PoaDetailView, PoaUpdateView, PoaMarkReceivedView, PoaMarkReceivedDeleteView, \
    PeriodicWorkList, PeriodicWorkAdd, PeriodicWorkUpdate, PeriodicWorkDelete, \
    PeriodicWorkRequirementsView, PeriodicWorkRequirementDeleteView, PeriodicWorkRequirementsCopyView, \
    OperationalWorkList, OperationalWorkAdd, OperationalWorkUpdate, OperationalWorkDelete, \
    AircraftHoursListView, AircraftHoursAddView, AircraftHoursExcelTemplateDownloadView, \
    AircraftHoursImportView, AircraftMaintenanceApproachesAPIView

app_name = 'hrdepartment_app'

urlpatterns = [
    # path('', views.index, name='index'),
    path('medical/', MedicalExamination.as_view(), name='medical_list'),
    path('medical/add/', MedicalExaminationAdd.as_view(), name='medical_add'),
    path('medical/<int:pk>/update/', MedicalExaminationUpdate.as_view(), name='medical_update'),
    path('medicalorg/', MedicalOrganisationList.as_view(), name='medicalorg_list'),
    path('medicalorg/add/', MedicalOrganisationAdd.as_view(), name='medicalorg_add'),
    path('medicalorg/<int:pk>/update/', MedicalOrganisationUpdate.as_view(), name='medicalorg_update'),
    path('memo/', OfficialMemoList.as_view(), name='memo_list'),
    path('memo/add/', OfficialMemoAdd.as_view(), name='memo_add'),
    path('memo/<int:pk>/', OfficialMemoDetail.as_view(), name='memo'),
    path('memo/<int:pk>/detail/', OfficialMemoDetail.as_view(), name='memo_detail'),
    path('memo/<int:pk>/update/', OfficialMemoUpdate.as_view(), name='memo_update'),
    path('memo/<int:pk>/cancel/', OfficialMemoCancel.as_view(), name='memo_cancel'),
    path("memo/get_extension_data/", views.get_extension_data, name="get_extension_data"),
    path('bpmemo/', ApprovalOficialMemoProcessList.as_view(), name='bpmemo_list'),
    path('bpmemo/add/', ApprovalOficialMemoProcessAdd.as_view(), name='bpmemo_add'),
    path('bpmemo/<int:pk>/update/', ApprovalOficialMemoProcessUpdate.as_view(), name='bpmemo_update'),
    path('bpmemo/<int:pk>/', ApprovalOficialMemoProcessDetail.as_view(), name='bpmemo'),
    path('bpmemo/report/', ReportApprovalOficialMemoProcessList.as_view(), name='bpmemo_report'),
    path('bpmemo/month-report/', ApprovalOficialMemoProcessReportList.as_view(), name='bpmemo_month_report'),
    path('bpmemo/<int:pk>/cancel/', ApprovalOficialMemoProcessCancel.as_view(), name='bpmemo_cancel'),
    path('bpmemo/expense/', ExpenseReportView.as_view(), name='expense_report'),
    path('bpmemo/expense/export/', ExportExpenseReportView.as_view(), name='expense_report_export'),
    path('bpmemo/pso-memo-report/', PSOMemoReportView.as_view(), name='pso_memo_report'),
    path('bptrip/', BusinessProcessDirectionList.as_view(), name='bptrip_list'),
    path('bptrip/add/', BusinessProcessDirectionAdd.as_view(), name='bptrip_add'),
    path('bptrip/<int:pk>/update/', BusinessProcessDirectionUpdate.as_view(), name='bptrip_update'),
    path('business_process_routes/', BusinessProcessRoutesList.as_view(), name='business_process_routes_list'),
    path('business_process_routes/add/', BusinessProcessRoutesAdd.as_view(), name='business_process_routes_add'),
    path('business_process_routes/<int:pk>/update/', BusinessProcessRoutesUpdate.as_view(),
         name='business_process_routes_update'),
    path('purpose/', PurposeList.as_view(), name='purpose_list'),
    path('purpose/add/', PurposeAdd.as_view(), name='purpose_add'),
    path('purpose/<int:pk>/update/', PurposeUpdate.as_view(), name='purpose_update'),
    path('jobdescription/', DocumentsJobDescriptionList.as_view(), name='jobdescription_list'),
    path('jobdescription/add/', DocumentsJobDescriptionAdd.as_view(), name='jobdescription_add'),
    path('jobdescription/<int:pk>/', DocumentsJobDescriptionDetail.as_view(), name='jobdescription'),
    path('jobdescription/<int:pk>/', DocumentsJobDescriptionDetail.as_view(), name='jobdescription_detail'),
    path('jobdescription/<int:pk>/detail/', DocumentsJobDescriptionDetail.as_view()),
    path('jobdescription/<int:pk>/update/', DocumentsJobDescriptionUpdate.as_view(), name='jobdescription_update'),
    path('jobdescription/structure-report/', views_jobdescription_report.jobdescription_structure_report, name='jobdescription_structure_report'),
    path('jobdescription/structure-report/export/', views_jobdescription_report.jobdescription_structure_report_export, name='jobdescription_structure_report_export'),
    path('order/', DocumentsOrderList.as_view(), name='order_list'),
    path('order/add/', DocumentsOrderAdd.as_view(), name='order_add'),
    path('order/quarterly-bonus/', QuarterlyBonusCreateView.as_view(), name='quarterly_bonus_create'),
    path('order/quarterly-bonus/save-seniority-date/', QuarterlyBonusSaveSeniorityDateApiView.as_view(), name='quarterly_bonus_save_seniority_date'),
    path('order/quarterly-bonus/<int:pk>/', QuarterlyBonusDetailView.as_view(), name='quarterly_bonus_detail'),
    path('order/quarterly-bonus/<int:pk>/edit/', QuarterlyBonusUpdateView.as_view(), name='quarterly_bonus_edit'),
    path('order/<int:pk>/', DocumentsOrderDetail.as_view(), name='order'),
    path('order/<int:pk>/', DocumentsOrderDetail.as_view(), name='order_detail'),
    path('order/<int:pk>/detail/', DocumentsOrderDetail.as_view()),
    path('order/<int:pk>/update/', DocumentsOrderUpdate.as_view(), name='order_update'),
    path('place/', PlaceProductionActivityList.as_view(), name='place_list'),
    path('place/add/', PlaceProductionActivityAdd.as_view(), name='place_add'),
    path('place/<int:pk>/', PlaceProductionActivityDetail.as_view(), name='place'),
    path('place/<int:pk>/detail/', PlaceProductionActivityDetail.as_view(), name='place_detail'),
    path('place/<int:pk>/update/', PlaceProductionActivityUpdate.as_view(), name='place_update'),
    path('periodicwork/', PeriodicWorkList.as_view(), name='periodic_work_list'),
    path('periodicwork/add/', PeriodicWorkAdd.as_view(), name='periodic_work_add'),
    path('periodicwork/<int:pk>/update/', PeriodicWorkUpdate.as_view(), name='periodic_work_update'),
    path('periodicwork/<int:pk>/delete/', PeriodicWorkDelete.as_view(), name='periodic_work_delete'),
    path('periodicwork/<int:pk>/requirements/', PeriodicWorkRequirementsView.as_view(), name='periodic_work_requirements'),
    path('periodicwork/<int:pk>/requirements/copy/', PeriodicWorkRequirementsCopyView.as_view(), name='periodic_work_requirements_copy'),
    path('periodicwork/requirements/<int:pk>/delete/', PeriodicWorkRequirementDeleteView.as_view(), name='periodic_work_requirement_delete'),
    path('operationalwork/', OperationalWorkList.as_view(), name='operational_work_list'),
    path('operationalwork/add/', OperationalWorkAdd.as_view(), name='operational_work_add'),
    path('operationalwork/<int:pk>/update/', OperationalWorkUpdate.as_view(), name='operational_work_update'),
    path('operationalwork/<int:pk>/delete/', OperationalWorkDelete.as_view(), name='operational_work_delete'),
    path('aircraft-hours/', AircraftHoursListView.as_view(), name='aircraft_hours_list'),
    path('aircraft-hours/add/', AircraftHoursAddView.as_view(), name='aircraft_hours_add'),
    path('aircraft-hours/template/', AircraftHoursExcelTemplateDownloadView.as_view(), name='aircraft_hours_template'),
    path('aircraft-hours/import/', AircraftHoursImportView.as_view(), name='aircraft_hours_import'),
    path('api/aircraft-hours/<int:pk>/approaches/', AircraftMaintenanceApproachesAPIView.as_view(), name='api_aircraft_hours_approaches'),
    path('report/', ReportCardList.as_view(), name='reportcard_list'),
    path('report/list/', ReportCardListManual.as_view(), name='reportcard_listmanual'),
    path('report/admin/', ReportCardListAdmin.as_view(), name='reportcard_listadmin'),
    path('report/detail/', ReportCardDetail.as_view(), name='reportcard_detail'),
    path('report/fact/', ReportCardDetailFact.as_view(), name='reportcard_detail_fact'),
    path('report/ias/', ReportCardDetailIAS.as_view(), name='reportcard_detail_ias'),
    path('report/year/', ReportCardDetailYear.as_view(), name='reportcard_detail_year'),
    path('report/year-xls/<int:year>/', ReportCardDetailYearXLS.as_view(), name='reportcard_detail_year_xls'),
    path('report/<int:pk>/update/', ReportCardUpdate.as_view(), name='reportcard_update'),
    path('report/<int:pk>/delete/', ReportCardDelete.as_view(), name='reportcard_delete'),
    path('report/add/', ReportCardAdd.as_view(), name='reportcard_add'),
    path('provisions/', ProvisionsList.as_view(), name='provisions_list'),
    path('provisions/add/', ProvisionsAdd.as_view(), name='provisions_add'),
    path('provisions/<int:pk>/', ProvisionsDetail.as_view(), name='provisions'),
    path('provisions/<int:pk>/', ProvisionsDetail.as_view(), name='provisions_detail'),
    path('provisions/<int:pk>/detail/', ProvisionsDetail.as_view()),
    path('provisions/<int:pk>/update/', ProvisionsUpdate.as_view(), name='provisions_update'),
    path('provisions/<int:pk>/delete/', views.ProvisionsDelete.as_view(), name='provisions_delete'),

    path('briefings/', BriefingsList.as_view(), name='briefings_list'),
    path('briefings/add/', BriefingsAdd.as_view(), name='briefings_add'),
    path('briefings/<int:pk>/', BriefingsDetail.as_view(), name='briefings'),
    path('briefings/<int:pk>/', BriefingsDetail.as_view(), name='briefings_detail'),
    path('briefings/<int:pk>/detail/', BriefingsDetail.as_view()),
    path('briefings/<int:pk>/update/', BriefingsUpdate.as_view(), name='briefings_update'),
    path('briefings/<int:pk>/delete/', BriefingsDelete.as_view(), name='briefings_delete'),

    path('labor_protection/', LaborProtectionList.as_view(), name='labor_protection_list'),
    path('labor_protection/add/', LaborProtectionAdd.as_view(), name='labor_protection_add'),
    path('labor_protection/<int:pk>/', LaborProtectionDetail.as_view(), name='labor_protection'),
    path('labor_protection/<int:pk>/', LaborProtectionDetail.as_view(), name='labor_protection_detail'),
    path('labor_protection/<int:pk>/detail/', LaborProtectionDetail.as_view()),
    path('labor_protection/<int:pk>/update/', LaborProtectionUpdate.as_view(), name='labor_protection_update'),
    path('labor_protection/<int:pk>/delete/', LaborProtectionDelete.as_view(), name='labor_protection_delete'),

    path('labor_protection_instructions/', LaborProtectionInstructionsList.as_view(), name='lpi_list'),
    path('labor_protection_instructions/', LaborProtectionInstructionsList.as_view(), name='laborprotectioninstructions_list'),
    path('labor_protection_instructions/add/', LaborProtectionInstructionsAdd.as_view(), name='lpi_add'),
    path('labor_protection_instructions/<int:pk>/', LaborProtectionInstructionsDetail.as_view(), name='lpi'),
    path('labor_protection_instructions/<int:pk>/', LaborProtectionInstructionsDetail.as_view(), name='lpi_detail'),
    path('labor_protection_instructions/<int:pk>/detail/', LaborProtectionInstructionsDetail.as_view()),
    path('labor_protection_instructions/<int:pk>/update/', LaborProtectionInstructionsUpdate.as_view(),
         name='lpi_update'),
    path('labor_protection_instructions/<int:pk>/delete/', LaborProtectionInstructionsDelete.as_view(),
         name='lpi_delete'),

    path('operational/', OperationalList.as_view(), name='operational_list'),
    path('operational/add/', OperationalAdd.as_view(), name='operational_add'),
    path('operational/<int:pk>/', OperationalDetail.as_view(), name='operational'),
    path('operational/<int:pk>/', OperationalDetail.as_view(), name='operational_detail'),
    path('operational/<int:pk>/detail/', OperationalDetail.as_view()),
    path('operational/<int:pk>/update/', OperationalUpdate.as_view(), name='operational_update'),

    path('guidance_documents/', GuidanceDocumentsList.as_view(), name='guidance_documents_list'),
    path('guidance_documents/add/', GuidanceDocumentsAdd.as_view(), name='guidance_documents_add'),
    path('guidance_documents/<int:pk>/', GuidanceDocumentsDetail.as_view(), name='guidance_documents'),
    path('guidance_documents/<int:pk>/', GuidanceDocumentsDetail.as_view(), name='guidance_documents_detail'),
    path('guidance_documents/<int:pk>/detail/', GuidanceDocumentsDetail.as_view()),
    path('guidance_documents/<int:pk>/update/', GuidanceDocumentsUpdate.as_view(), name='guidance_documents_update'),
    path('team/', CreatingTeamList.as_view(), name='team_list'),
    path('team/add/', CreatingTeamAdd.as_view(), name='team_add'),
    path('team/<int:pk>/', CreatingTeamDetail.as_view(), name='team'),
    path('team/<int:pk>/', CreatingTeamDetail.as_view(), name='team_detail'),
    path('team/<int:pk>/detail/', CreatingTeamDetail.as_view()),
    path('team/<int:pk>/update/', CreatingTeamUpdate.as_view(), name='team_update'),
    path('team/<int:pk>/agreed/', CreatingTeamAgreed.as_view(), name='team_agreed'),
    path('team/<int:pk>/number/', CreatingTeamSetNumber.as_view(), name='team_number'),
    path('expenses/', ExpensesList.as_view(), name='expenses_list'),
    path('expenses/<int:pk>/update/', expenses_update, name='expenses_update'),
    path('timesheet/add/', TimeSheetCreateView.as_view(), name='timesheet_add'),
    path('timesheet/get-user-events/', GetUserEventsView.as_view(), name='get_user_events'),
    path('timesheet/get-team-members/', GetTeamMembersView.as_view(), name='get_team_members'),
    path('timesheet/<int:pk>/', TimeSheetDetailView.as_view(), name='timesheet'),
    path('timesheet/<int:pk>/update/', TimeSheetUpdateView.as_view(), name='timesheet_update'),
    path('timesheet/<int:pk>/delete/', TimeSheetDeleteView.as_view(), name='timesheet_delete'),
    path('timesheet/', TimeSheetListView.as_view(), name='timesheet_list'),  # Добавляем маршрут для списка табелей
    path('timesheet/filter-outfit-cards/', filter_outfit_cards, name='filter_outfit_cards'),
    path('outfit_cards/', OutfitCardListView.as_view(), name='outfit_card_list'),
    path('outfit_cards/create/', OutfitCardCreateView.as_view(), name='outfit_card_add'),
    path('outfit_cards/<int:pk>/', OutfitCardDetailView.as_view(), name='outfit_card'),
    path('outfit_cards/<int:pk>/detail/', OutfitCardDetailView.as_view(), name='outfit_card_detail'),
    path('outfit_cards/<int:pk>/update/', OutfitCardUpdateView.as_view(), name='outfit_card_update'),
    path('outfit_cards/<int:pk>/delete/', OutfitCardDeleteView.as_view(), name='outfit_card_delete'),
    path('outfit_cards/<int:pk>/crs-download/', OutfitCardCRSDownloadView.as_view(), name='outfit_card_crs_download'),
    path('outfit_cards/<int:pk>/issue-crs/', OutfitCardIssueCRSView.as_view(), name='outfit_card_issue_crs'),
    path('crs-certificates/', MaintenanceReleaseCertificateListView.as_view(), name='crs_certificate_list'),
    path('crs-certificates/create/', MaintenanceReleaseCertificateCreateView.as_view(), name='crs_certificate_create'),
    path('crs-certificates/<int:pk>/download/', MaintenanceReleaseCertificateDownloadView.as_view(), name='crs_certificate_download'),
    path('api/outfit-card/<int:pk>/crs-data/', OutfitCardCRSDataApiView.as_view(), name='api_outfit_card_crs_data'),
    path('equipment/', MaintenanceEquipmentListView.as_view(), name='equipment_list'),
    path('equipment/create/', MaintenanceEquipmentCreateView.as_view(), name='equipment_create'),
    path('equipment/import-excel/', EquipmentImportExcelView.as_view(), name='equipment_import_excel'),
    path('equipment/export-excel/', EquipmentExportExcelView.as_view(), name='equipment_export_excel'),
    path('equipment/<int:pk>/', MaintenanceEquipmentDetailView.as_view(), name='equipment_detail'),
    path('equipment/<int:pk>/update/', MaintenanceEquipmentUpdateView.as_view(), name='equipment_update'),
    path('equipment/<int:pk>/delete/', MaintenanceEquipmentDeleteView.as_view(), name='equipment_delete'),
    path('equipment/verification/create/', EquipmentVerificationRecordCreateView.as_view(), name='equipment_verification_create'),
    path('equipment/types-by-name/', EquipmentTypesByNameHTMXView.as_view(), name='equipment_types_by_name'),
    path('equipment/allocation/', EquipmentAllocationDashboardView.as_view(), name='equipment_allocation_dashboard'),
    path('equipment/transfers/', EquipmentTransferRequestListView.as_view(), name='equipment_transfer_list'),
    path('equipment/transfers/create/', EquipmentTransferRequestCreateView.as_view(), name='equipment_transfer_create'),
    path('equipment/transfers/<int:pk>/status/', EquipmentTransferRequestStatusUpdateView.as_view(), name='equipment_transfer_status_update'),
    path('acknowledge/', acknowledge_document, name='acknowledge_document'),
    path('unacknowledge/', unacknowledge_document, name='unacknowledge_document'),
    path("seasonality-report/", seasonality_report, name="seasonality-report"),
    path("seasonality_report/", seasonality_report, name="seasonality_report"),
    path("export-seasonality-data/", export_seasonality_data, name="export-seasonality-data"),
    path("export_seasonality_data/", export_seasonality_data, name="export_seasonality_data"),
    path('absence-analysis/', absence_analysis, name='absence_analysis'),
    path('absence_analysis/', absence_analysis, name='absence-analysis'),
    path('export-absence-data/', export_absence_data, name='export_absence_data'),
    path('export_absence_data/', export_absence_data, name='export-absence-data'),
    path('employee-absence-details/<str:username>/', employee_absence_details, name='employee_absence_details'),
    path('employee_absence_details/<str:username>/', employee_absence_details, name='employee-absence-details'),
    path("weekday-analysis/", weekday_analysis, name="weekday-analysis"),
    path("weekday_analysis/", weekday_analysis, name="weekday_analysis"),
    path('time-distribution/', time_distribution, name='time_distribution'),
    path('time_distribution/', time_distribution, name='time-distribution'),
    path("export-time-distribution/", export_time_distribution, name="export-time-distribution"),
    path("export_time_distribution/", export_time_distribution, name="export_time_distribution"),
    path('dashboard/', management_dashboard, name='management_dashboard'),
    path('dashboard/export/', export_trips_csv, name='export_trips'),

    path('users_events/', DataBaseUserEventList.as_view(), name='users_events_list'),
    path('users_events/add/', DataBaseUserEventAdd.as_view(), name='users_events_add'),
    path('users_events/<int:pk>/', DataBaseUserEventDetail.as_view(), name='users_events'),
    path('users_events/<int:pk>/update/', DataBaseUserEventUpdate.as_view(), name='users_events_update'),
    path('users_events/<int:pk>/delete/', DataBaseUserEventDelete.as_view(), name='users_events_delete'),
    # Ученические договора
    path('student_agreement/', StudentAgreementListView.as_view(), name='student_agreement_list'),
    path('student_agreement/create/', StudentAgreementCreateView.as_view(), name='student_agreement_add'),
    path('student_agreement/<int:pk>/', StudentAgreementDetailView.as_view(), name='student_agreement_card'),
    path('student_agreement/<int:pk>/update/', StudentAgreementUpdateView.as_view(), name='student_agreement_update'),
    path('student_agreement/<int:pk>/delete/', StudentAgreementDeleteView.as_view(), name='student_agreement_delete'),
    path('student_agreement/<int:pk>/download/', generate_student_agreement, name='download_agreement'),
    path('training-debt-report/', views.training_debt_report, name='training_debt_report'),
    path('training-debt-report/export/', views.export_training_debt_excel, name='export_training_debt_excel'),

    # Доверенности
    path('poa/', PoaListView.as_view(), name='poa_list'),
    path('poa/add/', PoaCreateView.as_view(), name='poa_add'),
    path('poa/<int:pk>/', PoaDetailView.as_view(), name='poa_detail'),
    path('poa/<int:pk>/update/', PoaUpdateView.as_view(), name='poa_update'),
    path('poa/<int:pk>/mark_received/', PoaMarkReceivedView.as_view(), name='poa_mark_received'),
    path('poa/<int:pk>/delete/', PoaMarkReceivedDeleteView.as_view(), name='poa_delete'),

    # AJAX эндпоинты для каскадных списков
    path('ajax/load-contracts/', views.ajax_load_contracts, name='ajax_load_contracts'),
    path('ajax/load-programs/', views.load_programs, name='ajax_load_programs'),
    path('ajax/load-units/', views.load_units, name='ajax_load_units'),
    path('ajax/create-program/', views.ajax_create_program, name='ajax_create_program'),
    path('ajax/create-unit/', views.ajax_create_unit, name='ajax_create_unit'),  # НОВОЕ
]
