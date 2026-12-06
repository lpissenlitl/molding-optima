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
from masterdata.models import Filler
from masterdata.schemas.material import FillerSchema, FillerListSchema
from masterdata.services import filler_service
from masterdata.services.excel import filler_excel_service


class FillerDetailView(BaseView):
    
    @method_decorator(require_login)
    def get(self, request, filler_id):
        """获取填充物详情。"""
        return filler_service.get_filler_info(
            company_id=request.user.company_id,
            filler_id=filler_id
        )

    @method_decorator(audit_action("update", "filler"))
    @method_decorator(require_login)
    @method_decorator(validate_parameters(FillerSchema))
    def put(self, request, filler_id, cleaned_data):
        """修改填充物信息。"""
        return filler_service.update_filler_info(
            company_id=request.user.company_id,
            filler_id=filler_id,
            **cleaned_data
        )

    @method_decorator(audit_action("delete", "filler"))
    @method_decorator(require_login)
    def delete(self, request, filler_id):
        """删除填充物信息。"""
        return filler_service.delete_filler(
            company_id=request.user.company_id,
            filler_id=filler_id
        )


class FillerListView(BaseView):
    
    @method_decorator(audit_action("create", "filler"))
    @method_decorator(require_login)
    @method_decorator(validate_parameters(FillerSchema))
    def post(self, request, cleaned_data):
        """创建填充物。"""
        return filler_service.create_filler(
            company_id=request.user.company_id,
            organization_id=request.user.organization_id,
            **cleaned_data
        )

    @method_decorator(require_login)
    @method_decorator(validate_parameters(FillerListSchema))
    def get(self, request, cleaned_data):
        """获取填充物列表。"""
        total, results = filler_service.get_filler_list(
            company_id=request.user.company_id,
            **cleaned_data
        )
        return PaginationResponse(total, results)

    @method_decorator(audit_action("delete", "filler"))
    @method_decorator(require_login)
    @method_decorator(validate_parameters(BatchDeleteSchema))
    def delete(self, request, cleaned_data):
        """批量删除填充物。"""
        return filler_service.batch_delete_filler(
            company_id=request.user.company_id,
            **cleaned_data
        )


# ==================== Excel 导入 / 导出（宽表） ====================

# 批量导出一次最多处理多少条填充物（防止生成超大文件）
MAX_BATCH_EXPORT_COUNT = 1000


def _read_filler_ids(request) -> list:
    """读取要导出的填充物 id 列表；未指定时导出本公司全部填充物。"""
    default_ids = list(
        Filler.objects.filter(company_id=request.user.company_id)
        .order_by("id")
        .values_list("id", flat=True)[:MAX_BATCH_EXPORT_COUNT]
    )
    return masterdata_utils.read_export_ids(request, "filler_ids", default_ids)


class FillerImportTemplateView(BaseView):
    """下载填充物导入模板（宽表：一张表放多条填充物）。"""

    @method_decorator(require_login)
    def get(self, request):
        data = filler_excel_service.build_template_bytes()
        return FileResponse(
            BytesIO(data),
            content_type=masterdata_utils.XLSX_CONTENT_TYPE,
            as_attachment=True,
            filename="填充物导入模板.xlsx",
        )


class FillerExportView(BaseView):
    """导出填充物（宽表，与导入模板同构，可改后原样导回）。"""

    @method_decorator(audit_action("export", "filler", description="批量导出填充物（宽表 Excel）"))
    @method_decorator(require_login)
    def get(self, request):
        filler_data_list = [
            filler_service.get_filler_info(
                company_id=request.user.company_id,
                filler_id=filler_id,
            )
            for filler_id in _read_filler_ids(request)
        ]
        data = filler_excel_service.build_export_bytes(filler_data_list)
        filename = f"填充物导出_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        return FileResponse(
            BytesIO(data),
            content_type=masterdata_utils.XLSX_CONTENT_TYPE,
            as_attachment=True,
            filename=filename,
        )


class FillerImportValidateView(BaseView):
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
        records, errors = filler_excel_service.parse_workbook(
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
                    filler_excel_service.build_error_workbook_bytes(errors, len(records)),
                    prefix="filler_import_errors",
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
            "fillers": [
                {"filler_name": r["name"], "row": r["row"]}
                for r in records
            ],
        }


class FillerImportCommitView(BaseView):
    """确认导入：重新解析暂存文件 → 事务入库。"""

    @method_decorator(audit_action("import", "filler", description="填充物 Excel 导入确认入库"))
    @method_decorator(require_login)
    def post(self, request):
        import_id = str(request.DATA.get("import_id") or "").strip()
        if not import_id:
            raise BizException(ERROR_REQUIRED_FIELD, "缺少 import_id")

        tenant_slug = request.user.company.tenant_slug
        data = masterdata_utils.load_import_staging(tenant_slug, import_id)

        # 重新解析：校验到入库之间唯一键可能被占用，须再校验一次
        records, errors = filler_excel_service.parse_workbook(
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
                    filler_excel_service.build_error_workbook_bytes(errors, len(records)),
                    prefix="filler_import_errors",
                ),
                "errors": errors[:20],
            }

        result = filler_excel_service.import_fillers(request.user, records)
        masterdata_utils.clear_import_staging(tenant_slug, import_id)
        return {"status": "ok", **result}