from django.urls import path
from masterdata import views

urlpatterns = [
    # --- 项目管理 ---
    path("projects/<int:project_id>/", views.ProjectDetailView.as_view()),
    path("projects/", views.ProjectListView.as_view()),
    path("projects/actions/batch-delete/", views.ProjectListView.as_view()),
    # --- 模具管理 ---
    path("molds/<int:mold_id>/", views.MoldDetailView.as_view()),
    path("molds/", views.MoldListView.as_view()),
    path("molds/actions/batch-delete/", views.MoldListView.as_view()),
    # --- 模具 Excel 导入 / 导出 ---
    path("molds/actions/import-template/", views.MoldImportTemplateView.as_view()),
    path("molds/actions/import-validate/", views.MoldImportValidateView.as_view()),
    path("molds/actions/import-commit/", views.MoldImportCommitView.as_view()),
    path("molds/actions/export/<int:mold_id>/", views.MoldExportView.as_view()),
    # --- 模具 Excel 批量导入 / 导出（宽表：一张表放多套模具） ---
    path("molds/actions/import-template/batch/", views.MoldBatchImportTemplateView.as_view()),
    path("molds/actions/import-validate/batch/", views.MoldBatchImportValidateView.as_view()),
    path("molds/actions/import-commit/batch/", views.MoldBatchImportCommitView.as_view()),
    path("molds/actions/export/batch/", views.MoldBatchExportView.as_view()),
    # --- 材料管理 ---
    path("polymers/<int:polymer_id>/", views.PolymerDetailView.as_view()),
    path("polymers/", views.PolymerListView.as_view()),
    path("polymers/actions/batch-delete/", views.PolymerListView.as_view()),
    # --- 材料 Excel 导入 / 导出（宽表：一张表放多条材料） ---
    path("polymers/actions/import-template/", views.PolymerImportTemplateView.as_view()),
    path("polymers/actions/import-validate/", views.PolymerImportValidateView.as_view()),
    path("polymers/actions/import-commit/", views.PolymerImportCommitView.as_view()),
    path("polymers/actions/export/", views.PolymerExportView.as_view()),
    # --- 填充物管理 ---
    path("fillers/<int:filler_id>/", views.FillerDetailView.as_view()),
    path("fillers/", views.FillerListView.as_view()),
    path("fillers/actions/batch-delete/", views.FillerListView.as_view()),
    # --- 填充物 Excel 导入 / 导出（宽表：一张表放多条填充物） ---
    path("fillers/actions/import-template/", views.FillerImportTemplateView.as_view()),
    path("fillers/actions/import-validate/", views.FillerImportValidateView.as_view()),
    path("fillers/actions/import-commit/", views.FillerImportCommitView.as_view()),
    path("fillers/actions/export/", views.FillerExportView.as_view()),
    # --- 注塑机管理 ---
    path("injection-machines/<int:injection_machine_id>/", views.InjectionMachineDetailView.as_view()),
    path("injection-machines/", views.InjectionMachineListView.as_view()),
    path("injection-machines/actions/batch-delete/", views.InjectionMachineListView.as_view()),
    # --- 注塑机 Excel 导入 / 导出（宽表：一张表放多台注塑机） ---
    path("injection-machines/actions/import-template/", views.InjectionMachineImportTemplateView.as_view()),
    path("injection-machines/actions/import-validate/", views.InjectionMachineImportValidateView.as_view()),
    path("injection-machines/actions/import-commit/", views.InjectionMachineImportCommitView.as_view()),
    path("injection-machines/actions/export/", views.InjectionMachineExportView.as_view()),
    # --- 辅助设备管理 ---
    path("auxiliary-equipments/<int:auxiliary_equipment_id>/", views.AuxiliaryEquipmentDetailView.as_view()),
    path("auxiliary-equipments/", views.AuxiliaryEquipmentListView.as_view()),
    path("auxiliary-equipments/actions/batch-delete/", views.AuxiliaryEquipmentListView.as_view()),
    # --- 远程搜索建议（autocomplete 候选值）---
    path("selection-options/", views.SelectionOptionsView.as_view()),
]