from datetime import datetime
from io import BytesIO

from django.http import FileResponse
from extensions.views import BaseView, PaginationResponse
from extensions.schemas import BatchDeleteSchema
from django.utils.decorators import method_decorator
from extensions.decorators import validate_parameters
from extensions.exceptions import BizException, ERROR_ILLEGAL_ARGUMENT, ERROR_REQUIRED_FIELD
from identity.audit import audit_action
from identity.decorators import require_login
from masterdata import utils as masterdata_utils
from masterdata.models import InjectionMoldingMachine
from masterdata.schemas.injection import InjectionMoldingMachineSchema, InjectionMachineListSchema
from masterdata.services import injection_service
from masterdata.services.excel import injection_excel_service


class InjectionMachineDetailView(BaseView):
    
    @method_decorator(require_login)
    def get(self, request, injection_machine_id):
        """获取注塑机详情。"""
        return injection_service.get_injection_machine_info(
            company_id=request.user.company_id,
            injection_machine_id=injection_machine_id
        )

    @method_decorator(audit_action("update", "injection_machine"))
    @method_decorator(require_login)
    @method_decorator(validate_parameters(InjectionMoldingMachineSchema))
    def put(self, request, injection_machine_id, cleaned_data):
        """更新注塑机。"""
        return injection_service.update_injection_machine(
            company_id=request.user.company_id,
            injection_machine_id=injection_machine_id,
            **cleaned_data
        )
    
    @method_decorator(audit_action("delete", "injection_machine"))
    @method_decorator(require_login)
    def delete(self, request, injection_machine_id):
        """删除注塑机。"""
        return injection_service.delete_injection_machine(
            company_id=request.user.company_id,
            injection_machine_id=injection_machine_id
        )


class InjectionMachineListView(BaseView):
    
    @method_decorator(audit_action("create", "injection_machine"))
    @method_decorator(require_login)
    @method_decorator(validate_parameters(InjectionMoldingMachineSchema))
    def post(self, request, cleaned_data):
        """创建注塑机。"""
        return injection_service.create_injection_machine(
            company_id=request.user.company_id,
            organization_id=request.user.organization_id,
            **cleaned_data
        )
    
    @method_decorator(require_login)
    @method_decorator(validate_parameters(InjectionMachineListSchema))
    def get(self, request, cleaned_data):
        """获取注塑机列表。"""
        total, items = injection_service.get_injection_machine_list(
            company_id=request.user.company_id,
            **cleaned_data
        )
        return PaginationResponse(total, items)
    
    @method_decorator(audit_action("delete", "injection_machine"))
    @method_decorator(require_login)
    @method_decorator(validate_parameters(BatchDeleteSchema))
    def delete(self, request, cleaned_data):
        """批量删除注塑机。"""
        return injection_service.batch_delete_injection_machine(
            company_id=request.user.company_id,
            **cleaned_data
        )


# ==================== Excel 导入 / 导出（宽表） ====================

# 批量导出一次最多处理多少台注塑机（防止生成超大文件）
MAX_BATCH_EXPORT_COUNT = 1000


def _read_machine_ids(request) -> list:
    """读取要导出的注塑机 id 列表；未指定时导出本公司全部注塑机。"""
    default_ids = list(
        InjectionMoldingMachine.objects.filter(company_id=request.user.company_id)
        .order_by("id")
        .values_list("id", flat=True)[:MAX_BATCH_EXPORT_COUNT]
    )
    return masterdata_utils.read_export_ids(request, "machine_ids", default_ids)


class InjectionMachineImportTemplateView(BaseView):
    """下载注塑机导入模板（宽表：一张表放多台注塑机）。"""

    @method_decorator(require_login)
    def get(self, request):
        data = injection_excel_service.build_template_bytes()
        return FileResponse(
            BytesIO(data),
            content_type=masterdata_utils.XLSX_CONTENT_TYPE,
            as_attachment=True,
            filename="注塑机导入模板.xlsx",
        )


class InjectionMachineExportView(BaseView):
    """导出注塑机（宽表，与导入模板同构，可改后原样导回）。"""

    @method_decorator(audit_action("export", "injection_machine", description="批量导出注塑机（宽表 Excel）"))
    @method_decorator(require_login)
    def get(self, request):
        machine_data_list = [
            injection_service.get_injection_machine_info(
                company_id=request.user.company_id,
                injection_machine_id=machine_id,
            )
            for machine_id in _read_machine_ids(request)
        ]
        data = injection_excel_service.build_export_bytes(machine_data_list)
        filename = f"注塑机导出_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        return FileResponse(
            BytesIO(data),
            content_type=masterdata_utils.XLSX_CONTENT_TYPE,
            as_attachment=True,
            filename=filename,
        )


class InjectionMachineImportValidateView(BaseView):
    """上传宽表 → 全量校验（不写库）→ 返回错误清单或待导入摘要。"""

    @method_decorator(require_login)
    def post(self, request):
        uploaded = request.FILES.get("file")
        if uploaded is None:
            raise BizException(ERROR_REQUIRED_FIELD, "请选择要上传的 Excel 文件")
        if uploaded.size > masterdata_utils.MAX_IMPORT_FILE_SIZE:
            limit_mb = masterdata_utils.MAX_IMPORT_FILE_SIZE // 1024 // 1024
            raise BizException(ERROR_ILLEGAL_ARGUMENT, f"文件过大（上限 {limit_mb}MB）")

        mode = masterdata_utils.read_import_mode(request)
        data = uploaded.read()
        records, errors = injection_excel_service.parse_workbook(
            data,
            company_id=request.user.company_id,
            mode=mode,
        )

        if errors:
            return {
                "status": "error",
                "error_count": len(errors),
                "error_file_url": masterdata_utils.save_error_workbook(
                    request.user.company.tenant_slug,
                    injection_excel_service.build_error_workbook_bytes(errors, len(records)),
                    prefix="injection_import_errors",
                ),
                "errors": errors[:20],
            }

        import_id = masterdata_utils.save_import_staging(
            request.user.company.tenant_slug,
            data,
        )
        return {
            "status": "ok",
            "mode": mode,
            "count": len(records),
            "import_id": import_id,
            "machines": [
                {"device_no": r["device_no"], "row": r["row"]}
                for r in records
            ],
        }


class InjectionMachineImportCommitView(BaseView):
    """确认导入：重新解析暂存文件 → 事务入库。"""

    @method_decorator(audit_action("import", "injection_machine", description="注塑机 Excel 导入确认入库"))
    @method_decorator(require_login)
    def post(self, request):
        import_id = str(request.DATA.get("import_id") or "").strip()
        if not import_id:
            raise BizException(ERROR_REQUIRED_FIELD, "缺少 import_id")

        tenant_slug = request.user.company.tenant_slug
        data = masterdata_utils.load_import_staging(tenant_slug, import_id)

        # 重新解析：校验到入库之间唯一键可能被占用，须再校验一次
        records, errors = injection_excel_service.parse_workbook(
            data,
            company_id=request.user.company_id,
            mode=masterdata_utils.read_import_mode(request),
        )
        if errors:
            return {
                "status": "error",
                "error_count": len(errors),
                "error_file_url": masterdata_utils.save_error_workbook(
                    tenant_slug,
                    injection_excel_service.build_error_workbook_bytes(errors, len(records)),
                    prefix="injection_import_errors",
                ),
                "errors": errors[:20],
            }

        result = injection_excel_service.import_machines(request.user, records)
        masterdata_utils.clear_import_staging(tenant_slug, import_id)
        return {"status": "ok", **result}
