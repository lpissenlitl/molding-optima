from datetime import datetime
from io import BytesIO

from django.http import FileResponse
from django.utils.decorators import method_decorator

from extensions.decorators import validate_parameters
from extensions.exceptions import BizException, ERROR_ILLEGAL_ARGUMENT, ERROR_REQUIRED_FIELD
from extensions.schemas import BatchDeleteSchema
from extensions.views import BaseView, PaginationResponse
from identity.audit import audit_action, result_fields
from identity.decorators import require_login
from masterdata import utils as masterdata_utils
from masterdata.models import Polymer
from masterdata.schemas.material import PolymerSchema, PolymerListSchema
from masterdata.services import polymer_service
from masterdata.services.excel import polymer_excel_service


# 批量导出一次最多处理多少条材料（防止生成超大文件）
MAX_BATCH_EXPORT_COUNT = 1000


class PolymerDetailView(BaseView):
    
    @method_decorator(require_login)
    def get(self, request, polymer_id):
        """获取单个聚合物信息。"""
        return polymer_service.get_polymer_info(
            company_id=request.user.company_id,
            polymer_id=polymer_id
        )
    
    @method_decorator(
        audit_action(
            "update",
            "polymer",
            target_name=result_fields("abbreviation", "grade", sep=" "),
        )
    )
    @method_decorator(require_login)
    @method_decorator(validate_parameters(PolymerSchema, exclude_unset=True))
    def put(self, request, polymer_id, cleaned_data):
        """更新单个聚合物信息。

        ``exclude_unset=True``：以传入为准 —— 没传的字段不动，显式传 ``null``
        的字段被清空（``rheology: {}`` 即删掉该类参数）。
        """
        return polymer_service.update_polymer_info(
            company_id=request.user.company_id,
            polymer_id=polymer_id,
            **cleaned_data
        )

    @method_decorator(audit_action("delete", "polymer"))
    @method_decorator(require_login)
    def delete(self, request, polymer_id):
        """删除单个聚合物。"""
        return polymer_service.delete_polymer(
            company_id=request.user.company_id,
            polymer_id=polymer_id
        )


class PolymerListView(BaseView, PaginationResponse):
    
    @method_decorator(
        audit_action(
            "create",
            "polymer",
            target_name=result_fields("abbreviation", "grade", sep=" "),
        )
    )
    @method_decorator(require_login)
    @method_decorator(validate_parameters(PolymerSchema))
    def post(self, request, cleaned_data):
        """创建单个聚合物信息。"""
        return polymer_service.create_polymer(
            company_id=request.user.company_id,
            organization_id=request.user.organization_id,
            **cleaned_data
        )

    @method_decorator(require_login)
    @method_decorator(validate_parameters(PolymerListSchema))
    def get(self, request, cleaned_data):
        """获取聚合物列表信息。"""
        total, results = polymer_service.get_polymer_list(
            company_id=request.user.company_id,
            **cleaned_data
        )
        return PaginationResponse(total, results)

    @method_decorator(audit_action("delete", "polymer"))
    @method_decorator(require_login)
    @method_decorator(validate_parameters(BatchDeleteSchema))
    def delete(self, request, cleaned_data):
        """批量删除聚合物信息。"""
        return polymer_service.batch_delete_polymer(
            company_id=request.user.company_id,
            **cleaned_data
        )


# ==================== Excel 导入 / 导出（宽表） ====================

def _save_error_workbook(tenant_slug: str, data: bytes) -> str:
    """错误清单落盘到导出目录，返回相对路径（前端复用既有下载端点取回）。"""
    return masterdata_utils.save_error_workbook(
        tenant_slug, data, prefix="polymer_import_errors"
    )


def _read_import_mode(request) -> str:
    """读取导入模式。

    - ``create``（默认）：唯一键（缩写 + 牌号）已存在即报错
    - ``update``：已存在则覆盖更新（支撑「导出→改→导回」）
    """
    return masterdata_utils.read_import_mode(request)


def _read_polymer_ids(request) -> list:
    """读取要导出的材料 id 列表；未指定时导出本公司全部材料。"""
    raw = str(request.GET.get("polymer_ids") or "").strip()
    if raw:
        polymer_ids = []
        for token in raw.replace("，", ",").split(","):
            token = token.strip()
            if token.isdigit():
                polymer_ids.append(int(token))
        return polymer_ids
    return list(
        Polymer.objects.filter(company_id=request.user.company_id)
        .order_by("id")
        .values_list("id", flat=True)[:MAX_BATCH_EXPORT_COUNT]
    )


def _material_key(fields: dict) -> str:
    """材料的唯一键展示文案（缩写 / 牌号）。"""
    abbreviation = str(fields.get("abbreviation") or "").strip()
    grade = str(fields.get("grade") or "").strip()
    return " / ".join(part for part in (abbreviation, grade) if part)


class PolymerImportTemplateView(BaseView):
    """下载材料导入模板（宽表：一张表放多条材料）。"""

    @method_decorator(require_login)
    def get(self, request):
        data = polymer_excel_service.build_template_bytes()
        return FileResponse(
            BytesIO(data),
            content_type=masterdata_utils.XLSX_CONTENT_TYPE,
            as_attachment=True,
            filename="材料导入模板.xlsx",
        )


class PolymerExportView(BaseView):
    """导出材料（宽表，与导入模板同构，可改后原样导回）。"""

    @method_decorator(audit_action("export", "polymer", description="批量导出材料（宽表 Excel）"))
    @method_decorator(require_login)
    def get(self, request):
        polymer_data_list = [
            polymer_service.get_polymer_info(
                company_id=request.user.company_id,
                polymer_id=polymer_id,
            )
            for polymer_id in _read_polymer_ids(request)
        ]
        data = polymer_excel_service.build_export_bytes(polymer_data_list)
        filename = f"材料导出_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        return FileResponse(
            BytesIO(data),
            content_type=masterdata_utils.XLSX_CONTENT_TYPE,
            as_attachment=True,
            filename=filename,
        )


class PolymerImportValidateView(BaseView):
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
        records, errors = polymer_excel_service.parse_workbook(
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
                    polymer_excel_service.build_error_workbook_bytes(errors, len(records)),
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
            "materials": [
                {"material_key": _material_key(r["fields"]), "row": r["row"]}
                for r in records
            ],
        }


class PolymerImportCommitView(BaseView):
    """确认导入：重新解析暂存文件 → 事务入库。"""

    @method_decorator(audit_action("import", "polymer", description="材料 Excel 导入确认入库"))
    @method_decorator(require_login)
    def post(self, request):
        import_id = str(request.DATA.get("import_id") or "").strip()
        if not import_id:
            raise BizException(ERROR_REQUIRED_FIELD, "缺少 import_id")

        tenant_slug = request.user.company.tenant_slug
        data = masterdata_utils.load_import_staging(tenant_slug, import_id)

        # 重新解析：校验到入库之间唯一键可能被占用，须再校验一次
        records, errors = polymer_excel_service.parse_workbook(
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
                    polymer_excel_service.build_error_workbook_bytes(errors, len(records)),
                ),
                "errors": errors[:20],
            }

        result = polymer_excel_service.import_polymers(request.user, records)
        masterdata_utils.clear_import_staging(tenant_slug, import_id)
        return {"status": "ok", **result}
