from datetime import datetime
from io import BytesIO

from django.http import FileResponse
from django.utils.decorators import method_decorator

from extensions.decorators import validate_parameters
from extensions.exceptions import BizException, ERROR_ILLEGAL_ARGUMENT, ERROR_REQUIRED_FIELD
from extensions.schemas import BatchDeleteSchema
from extensions.views import BaseView, PaginationResponse
from identity.audit import audit_action
from identity.decorators import require_login
from masterdata import utils as masterdata_utils
from masterdata.models import Mold
from masterdata.schemas.mold import MoldSchema, MoldListSchema
from masterdata.services import mold_service
from masterdata.services.excel import mold_excel_batch_service
from masterdata.services.excel import mold_excel_service

# 批量导出一次最多处理多少套模具（防止生成超大文件）
MAX_BATCH_EXPORT_COUNT = 1000


class MoldDetailView(BaseView):
    
    @method_decorator(require_login)
    def get(self, request, mold_id):
        """获取模具信息。"""
        return mold_service.get_mold_info(
            company_id=request.user.company_id,
            mold_id=mold_id
        )
    
    @method_decorator(audit_action("update", "mold"))
    @method_decorator(require_login)
    @method_decorator(validate_parameters(MoldSchema, exclude_unset=True))
    def put(self, request, mold_id, cleaned_data):
        """修改模具信息。

        ``exclude_unset=True``：以传入为准 —— 没传的字段不动，显式传 ``null``
        的字段被清空（``gating_systems: []`` 即删光所有射）。
        """
        return mold_service.update_mold_info(
            company_id=request.user.company_id,
            mold_id=mold_id,
            **cleaned_data
        )
    
    @method_decorator(audit_action("delete", "mold"))
    @method_decorator(require_login)
    def delete(self, request, mold_id):
        """删除模具信息。"""
        return mold_service.delete_mold(
            company_id=request.user.company_id,
            mold_id=mold_id
        )
    

class MoldListView(BaseView):

    @method_decorator(audit_action("create", "mold"))
    @method_decorator(require_login)
    @method_decorator(validate_parameters(MoldSchema))
    def post(self, request, cleaned_data):
        """创建模具。"""
        return mold_service.create_mold(
            user=request.user,
            **cleaned_data
        )
    
    @method_decorator(require_login)
    @method_decorator(validate_parameters(MoldListSchema))
    def get(self, request, cleaned_data):
        """获取模具列表。"""
        total, results = mold_service.get_mold_list(
            company_id=request.user.company_id,
            **cleaned_data
        )
        return PaginationResponse(total, results)

    @method_decorator(audit_action("delete", "mold"))
    @method_decorator(require_login)
    @method_decorator(validate_parameters(BatchDeleteSchema))
    def delete(self, request, cleaned_data):
        """批量删除模具。"""
        return mold_service.batch_delete_mold(
            company_id=request.user.company_id,
            **cleaned_data
        )


# ==================== Excel 导入 / 导出 ====================

def _save_error_workbook(tenant_slug: str, data: bytes) -> str:
    """错误清单落盘到导出目录，返回相对路径（前端复用既有下载端点取回）。"""
    return masterdata_utils.save_error_workbook(
        tenant_slug, data, prefix="mold_import_errors"
    )


def _read_import_mode(request) -> str:
    """读取导入模式。

    - ``create``（默认）：模具编号已存在即报错
    - ``update``：已存在则覆盖更新（支撑「导出→改→导回」）
    """
    return masterdata_utils.read_import_mode(request)


class MoldImportTemplateView(BaseView):
    """下载模具导入模板。"""

    @method_decorator(require_login)
    def get(self, request):
        data = mold_excel_service.build_mold_template_bytes()
        return FileResponse(
            BytesIO(data),
            content_type=masterdata_utils.XLSX_CONTENT_TYPE,
            as_attachment=True,
            filename="模具导入模板.xlsx",
        )


class MoldExportView(BaseView):
    """导出单个模具详情（Excel，与导入模板同构，可改后回导）。"""

    @method_decorator(audit_action("export", "mold", description="导出单个模具详情（Excel）"))
    @method_decorator(require_login)
    def get(self, request, mold_id):
        mold_data = mold_service.get_mold_info(
            company_id=request.user.company_id,
            mold_id=mold_id,
        )
        data = mold_excel_service.build_mold_export_bytes(mold_data)
        filename = f"模具_{mold_data.get('mold_no') or mold_id}.xlsx"
        return FileResponse(
            BytesIO(data),
            content_type=masterdata_utils.XLSX_CONTENT_TYPE,
            as_attachment=True,
            filename=filename,
        )


class MoldImportValidateView(BaseView):
    """上传 Excel → 全量校验（不写库）→ 返回错误清单或待导入摘要。"""

    @method_decorator(require_login)
    def post(self, request):
        uploaded = request.FILES.get("file")
        if uploaded is None:
            raise BizException(ERROR_REQUIRED_FIELD, "请选择要上传的 Excel 文件")
        if uploaded.size > masterdata_utils.MAX_IMPORT_FILE_SIZE:
            limit_mb = masterdata_utils.MAX_IMPORT_FILE_SIZE // 1024 // 1024
            raise BizException(ERROR_ILLEGAL_ARGUMENT, f"文件过大（上限 {limit_mb}MB）")

        mode = _read_import_mode(request)
        data = uploaded.read()
        records, errors = mold_excel_service.parse_mold_workbook(
            data,
            company_id=request.user.company_id,
            mode=mode,
        )

        if errors:
            return {
                "status": "error",
                "error_count": len(errors),
                "error_file_url": _save_error_workbook(
                    request.user.company.tenant_slug,
                    mold_excel_service.build_error_workbook_bytes(errors, len(records)),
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
            "molds": [{"mold_no": r["mold_no"], "row": r["row"]} for r in records],
        }


class MoldImportCommitView(BaseView):
    """确认导入：重新解析暂存文件 → 事务入库。"""

    @method_decorator(audit_action("import", "mold", description="Excel 导入确认入库"))
    @method_decorator(require_login)
    def post(self, request):
        import_id = str(request.DATA.get("import_id") or "").strip()
        if not import_id:
            raise BizException(ERROR_REQUIRED_FIELD, "缺少 import_id")

        tenant_slug = request.user.company.tenant_slug
        data = masterdata_utils.load_import_staging(tenant_slug, import_id)

        # 重新解析：校验到入库之间编号可能被占用，须再校验一次
        records, errors = mold_excel_service.parse_mold_workbook(
            data,
            company_id=request.user.company_id,
            mode=_read_import_mode(request),
        )
        if errors:
            return {
                "status": "error",
                "error_count": len(errors),
                "error_file_url": _save_error_workbook(
                    tenant_slug,
                    mold_excel_service.build_error_workbook_bytes(errors, len(records)),
                ),
                "errors": errors[:20],
            }

        result = mold_excel_service.import_molds(request.user, records)
        masterdata_utils.clear_import_staging(tenant_slug, import_id)
        return {"status": "ok", **result}


# ==================== 批量 Excel 导入 / 导出（宽表） ====================


def _read_mold_ids(request) -> list:
    """读取要导出的模具 id 列表；未指定时导出本公司全部模具。"""
    raw = str(request.GET.get("mold_ids") or "").strip()
    if raw:
        mold_ids = []
        for token in raw.replace("，", ",").split(","):
            token = token.strip()
            if token.isdigit():
                mold_ids.append(int(token))
        return mold_ids
    return list(
        Mold.objects.filter(company_id=request.user.company_id)
        .order_by("id")
        .values_list("id", flat=True)[:MAX_BATCH_EXPORT_COUNT]
    )


class MoldBatchImportTemplateView(BaseView):
    """下载批量模具导入模板（宽表：一张表放多套模具）。"""

    @method_decorator(require_login)
    def get(self, request):
        data = mold_excel_batch_service.build_batch_template_bytes()
        return FileResponse(
            BytesIO(data),
            content_type=masterdata_utils.XLSX_CONTENT_TYPE,
            as_attachment=True,
            filename="模具批量导入模板.xlsx",
        )


class MoldBatchExportView(BaseView):
    """批量导出模具（一张宽表，与批量模板同构，可改后原样导回）。"""

    @method_decorator(audit_action("export", "mold", description="批量导出模具（宽表 Excel）"))
    @method_decorator(require_login)
    def get(self, request):
        mold_data_list = [
            mold_service.get_mold_info(
                company_id=request.user.company_id,
                mold_id=mold_id,
            )
            for mold_id in _read_mold_ids(request)
        ]
        data = mold_excel_batch_service.build_batch_export_bytes(mold_data_list)
        filename = f"模具批量导出_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        return FileResponse(
            BytesIO(data),
            content_type=masterdata_utils.XLSX_CONTENT_TYPE,
            as_attachment=True,
            filename=filename,
        )


class MoldBatchImportValidateView(BaseView):
    """上传宽表 → 全量校验（不写库）→ 返回错误清单或待导入摘要。"""

    @method_decorator(require_login)
    def post(self, request):
        uploaded = request.FILES.get("file")
        if uploaded is None:
            raise BizException(ERROR_REQUIRED_FIELD, "请选择要上传的 Excel 文件")
        if uploaded.size > masterdata_utils.MAX_IMPORT_FILE_SIZE:
            limit_mb = masterdata_utils.MAX_IMPORT_FILE_SIZE // 1024 // 1024
            raise BizException(ERROR_ILLEGAL_ARGUMENT, f"文件过大（上限 {limit_mb}MB）")

        mode = _read_import_mode(request)
        data = uploaded.read()
        records, errors = mold_excel_batch_service.parse_batch_workbook(
            data,
            company_id=request.user.company_id,
            mode=mode,
        )

        if errors:
            return {
                "status": "error",
                "error_count": len(errors),
                "error_file_url": _save_error_workbook(
                    request.user.company.tenant_slug,
                    mold_excel_batch_service.build_error_workbook_bytes(errors, len(records)),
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
            "molds": [{"mold_no": r["mold_no"], "row": r["row"]} for r in records],
        }


class MoldBatchImportCommitView(BaseView):
    """确认批量导入：重新解析暂存文件 → 事务入库。"""

    @method_decorator(audit_action("import", "mold", description="批量 Excel 导入确认入库"))
    @method_decorator(require_login)
    def post(self, request):
        import_id = str(request.DATA.get("import_id") or "").strip()
        if not import_id:
            raise BizException(ERROR_REQUIRED_FIELD, "缺少 import_id")

        tenant_slug = request.user.company.tenant_slug
        data = masterdata_utils.load_import_staging(tenant_slug, import_id)

        # 重新解析：校验到入库之间编号可能被占用，须再校验一次
        records, errors = mold_excel_batch_service.parse_batch_workbook(
            data,
            company_id=request.user.company_id,
            mode=_read_import_mode(request),
        )
        if errors:
            return {
                "status": "error",
                "error_count": len(errors),
                "error_file_url": _save_error_workbook(
                    tenant_slug,
                    mold_excel_batch_service.build_error_workbook_bytes(errors, len(records)),
                ),
                "errors": errors[:20],
            }

        result = mold_excel_batch_service.import_batch_molds(request.user, records)
        masterdata_utils.clear_import_staging(tenant_slug, import_id)
        return {"status": "ok", **result}
