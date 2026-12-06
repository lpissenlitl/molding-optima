"""masterdata 通用工具：导入文件暂存。

导入分两阶段（校验 → 入库）。第二阶段必须**重新解析原文件**而不是信任前端
回传的数据，因此校验通过后把原文件暂存到租户目录，入库时再读一次。
暂存文件名由服务端生成（uuid），不接受外部路径，无目录穿越风险。
"""
import os
import re
import uuid
from datetime import datetime

from django.conf import settings

from extensions.exceptions import BizException, ERROR_DATA_NOT_FOUND, ERROR_ILLEGAL_ARGUMENT

# 导入原文件暂存目录（相对 {STORE_PATH}/{tenant_slug}），仅后端读写，不对外暴露
IMPORT_STAGING_DIR = "archives/imports"

# Excel 文件 MIME 类型
XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# 单次上传文件大小上限
MAX_IMPORT_FILE_SIZE = 20 * 1024 * 1024


def _check_tenant_slug(tenant_slug: str) -> str:
    if not tenant_slug or not re.fullmatch(r"[a-zA-Z0-9_-]+", tenant_slug):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"Invalid tenant_slug: {tenant_slug!r}")
    return tenant_slug


def save_import_staging(tenant_slug: str, data: bytes, ext: str = "xlsx") -> str:
    """暂存上传的导入文件，返回 import_id（32 位十六进制）。"""
    _check_tenant_slug(tenant_slug)
    import_id = uuid.uuid4().hex
    full_path = os.path.join(
        settings.STORE_PATH,
        tenant_slug,
        *IMPORT_STAGING_DIR.split("/"),
        f"{import_id}.{ext}",
    )
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    with open(full_path, "wb") as handle:
        handle.write(data)
    return import_id


def load_import_staging(tenant_slug: str, import_id: str) -> bytes:
    """读取暂存的导入文件；import_id 必须形如 32 位十六进制。"""
    _check_tenant_slug(tenant_slug)
    if not import_id or not re.fullmatch(r"[0-9a-f]{32}", import_id):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "import_id 非法")
    full_path = os.path.join(
        settings.STORE_PATH,
        tenant_slug,
        *IMPORT_STAGING_DIR.split("/"),
        f"{import_id}.xlsx",
    )
    if not os.path.isfile(full_path):
        raise BizException(ERROR_DATA_NOT_FOUND, "导入文件已失效，请重新上传")
    with open(full_path, "rb") as handle:
        return handle.read()


def clear_import_staging(tenant_slug: str, import_id: str) -> None:
    """删除暂存文件（入库成功后清理）。"""
    _check_tenant_slug(tenant_slug)
    if not import_id or not re.fullmatch(r"[0-9a-f]{32}", import_id):
        return
    full_path = os.path.join(
        settings.STORE_PATH,
        tenant_slug,
        *IMPORT_STAGING_DIR.split("/"),
        f"{import_id}.xlsx",
    )
    if os.path.isfile(full_path):
        os.remove(full_path)


def save_error_workbook(tenant_slug: str, data: bytes, prefix: str = "import_errors") -> str:
    """错误清单落盘到导出目录，返回相对路径（前端复用既有下载端点取回）。"""
    from reporting.utils import build_export_list_path

    name = f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    full_path, relative_path = build_export_list_path(tenant_slug, name, "xlsx")
    with open(full_path, "wb") as handle:
        handle.write(data)
    return relative_path


def read_import_mode(request) -> str:
    """读取导入模式。

    - ``create``（默认）：唯一键已存在即报错
    - ``update``：已存在则覆盖更新（支撑「导出→改→导回」）
    """
    raw = str(request.DATA.get("mode") or "").strip().lower()
    return raw if raw in ("create", "update") else "create"


def read_export_ids(request, param: str, default_ids: list) -> list:
    """读取批量导出的 id 列表。

    - URL 传了 ``param``（逗号分隔）⇒ 只导出这些；
    - 没传 ⇒ 用 ``default_ids``（一般是本公司全部记录的 id）。

    非数字片段直接忽略（不报错）—— 导出是尽力而为的操作，
    关键错误（如记录不存在）在后续按 id 取详情时才暴露。
    """
    raw = str(request.GET.get(param) or "").strip()
    if not raw:
        return list(default_ids)

    ids = []
    for token in raw.replace("，", ",").split(","):
        token = token.strip()
        if token.isdigit():
            ids.append(int(token))
    return ids
