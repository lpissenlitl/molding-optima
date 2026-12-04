import os
import re
import time
from datetime import datetime

from django.conf import settings

from extensions.exceptions import BizException, ERROR_REQUIRED_FIELD, ERROR_ILLEGAL_ARGUMENT
from filecenter.exceptions import ERROR_FOLDER_NAME_NOT_ALLOWED
from filecenter.models import ArchivePolicy, UsageKind
from masterdata.models import Mold

# ============================================================
# 路径层
#
# 目标形态（设计文档 §3.3）：
#     {tenant_slug}/{批次键}/{usage_type}/{归属}/{md5}.{ext}
# 例：tn_xK9m/2026-04/mold/MOLD-001/a3f5...9c2e.pdf
#
# 三条纪律：
# 1. 批次键只有一个真相源 —— build_batch_key
# 2. 目录规则来自数据（UsageKind）—— 新增业务种类不改代码
# 3. 存量文件的 storage_path 与字节一律不动 —— 下载走 DB 里的原路径
# ============================================================


def build_mold_dir(mold: Mold):
    """【存量路径解析用】构建模具相关文件的旧目录。

    根据模具的创建日期，模具编号 生成文件存储目录

    新路径不再用这个形态，但它仍用于回落解析历史文件。
    
    Args:
        mold (Mold): 模具对象
    
    Returns:
        str: 相对文件路径
    
    Raises:
        ValueError: 输入参数非法或包含危险字符
    """
    if not mold:
        raise BizException(ERROR_REQUIRED_FIELD, "mold must not be empty")
    create_date = mold.created_at
    if not create_date: 
        raise BizException(ERROR_REQUIRED_FIELD, "mold created_at must not be empty")
    safe_mold_no = sanitize_folder_name(mold.mold_no)
    if not safe_mold_no: 
        raise BizException(ERROR_FOLDER_NAME_NOT_ALLOWED, "mold_no illegal")
    return f"mold_files/{create_date:%Y}/{create_date:%m}/{safe_mold_no}"    
    

def build_batch_key(uploaded_at=None, granularity=None, company_id=None) -> str:
    """生成批次键 —— **批次键的唯一真相源**。

    批次键 = 上传期次（上传时刻所在的年/月），不是模具创建期
    ⇒ 容量归因与归档粒度用同一口径。

    粒度来源：租户的归档策略优先，没配策略则用系统级兜底
    （settings.BATCH_GRANULARITY）。

    Args:
        uploaded_at (datetime): 上传时刻，None 表示取当前时间
        granularity (str): 粒度覆盖值（month / quarter / year），None 表示按租户策略
        company_id (int): 租户 id，用于查该租户的归档策略

    Returns:
        str: 批次键，如 "2026-04" / "2026-Q2" / "2026"

    Raises:
        BizException: 粒度取值非法
    """
    if granularity is None:
        granularity = resolve_batch_granularity(company_id)

    moment = uploaded_at or datetime.now()
    if granularity == "month":
        return moment.strftime("%Y-%m")
    if granularity == "quarter":
        return f"{moment.year}-Q{(moment.month - 1) // 3 + 1}"
    if granularity == "year":
        return moment.strftime("%Y")
    raise BizException(ERROR_ILLEGAL_ARGUMENT, f"Invalid batch granularity: {granularity!r}")


def resolve_batch_granularity(company_id=None) -> str:
    """批次粒度：租户归档策略优先，系统级兜底。"""
    if company_id:
        policy = ArchivePolicy.objects.filter(company_id=company_id).first()
        if policy and policy.batch_granularity:
            return policy.batch_granularity
    return getattr(settings, "BATCH_GRANULARITY", "month")


def _mold_no(owner_id) -> str:
    """归属对象（模具）的业务编号 —— 人类可读。"""
    mold = Mold.objects.filter(id=owner_id).first()
    if not mold:
        raise BizException(ERROR_REQUIRED_FIELD, f"mold not found: {owner_id}")
    return mold.mold_no


# 归属对象类型 → 业务编号取值器
# 新增归属对象类型时登记一行（业务种类本身不需要改代码）
OWNER_NO_RESOLVERS = {
    "mold": _mold_no,
}


def render_owner_dir(dir_template: str, owner_business_type: str, owner_id) -> str:
    """按业务种类的目录模板渲染归属目录名。

    模板占位符：
    - {owner_id}  归属对象 id
    - {owner_no}  归属对象业务编号（人类可读，取不到则回落为 id）

    Args:
        dir_template (str): UsageKind.dir_template
        owner_business_type (str): 归属对象类型
        owner_id: 归属对象 id

    Returns:
        str: 归属目录名（已做安全清洗）

    Raises:
        BizException: 模板为空 / 占位符不认识 / 渲染结果非法
    """
    if not dir_template:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "dir_template is empty")

    context = {"owner_id": str(owner_id)}
    if "{owner_no}" in dir_template:
        resolver = OWNER_NO_RESOLVERS.get(owner_business_type)
        context["owner_no"] = resolver(owner_id) if resolver else str(owner_id)

    try:
        rendered = dir_template.format(**context)
    except (KeyError, IndexError, ValueError) as exc:
        raise BizException(
            ERROR_ILLEGAL_ARGUMENT, f"Invalid dir_template: {dir_template!r}"
        ) from exc

    return _safe_path_segment(rendered, "owner directory")


def _safe_path_segment(value: str, label: str) -> str:
    """把任意字符串清洗成安全的单层目录名（目录穿越防护）。"""
    segment = sanitize_folder_name(value)
    if segment in (".", ".."):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"Invalid {label}: {value!r}")
    return segment


def build_storage_path(
    tenant_slug: str,
    file_md5: str,
    ext: str,
    business_id,
    usage_type: str = "unknown",
    owner_business_type: str = "",
    uploaded_at=None,
    company_id=None,
):
    """
    构建多租户隔离的文件存储绝对路径，并自动创建所需目录。

    路径形态（数据驱动）：
        {tenant_slug}/{批次键}/{usage_type}/{归属}/{file_md5}.{ext}

    目录规则来自数据：
    - 批次键     —— build_batch_key（唯一真相源）
    - usage_type —— 业务种类代码
    - 归属       —— UsageKind.dir_template 渲染结果

    Args:
        tenant_slug (str): 租户唯一标识（如 'tn_xK9m2QzLpR7vNwEa'）
        file_md5 (str): 文件内容的 MD5 哈希（32位小写十六进制）
        ext (str): 文件扩展名（包含字母、数字、下划线，如 'pdf', 'jpg', 'mp4'）
        business_id: 归属对象 id
        usage_type (str): 业务种类，决定目录规则
        owner_business_type (str): 归属对象类型（渲染 {owner_no} 时用）
        uploaded_at (datetime): 上传时刻（批次键取上传期次，不是模具创建期）
        company_id (int): 租户 id（查归档策略定批次粒度）

    Returns:
        str: 完整的绝对文件路径
        str: 文件存储的相对路径

    Raises:
        BizException: 输入参数非法或包含危险字符
    """
    # --- 输入校验和清理 ---
    if not tenant_slug or not file_md5 or not ext:
        raise BizException(ERROR_REQUIRED_FIELD, "tenant_slug, file_md5 and ext must not be empty")

    # 1. 校验 tenant_slug：字母、数字、下划线、短横线
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", tenant_slug):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"Invalid tenant_slug: {tenant_slug!r}")

    # 2. 校验 file_md5：32位小写十六进制
    if not re.fullmatch(r"[a-f0-9]{32}", file_md5):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"Invalid file_md5 (expected 32 hex lowercase): {file_md5!r}")

    # 3. 校验 ext：宽松，包含小写字母、数字、-_
    if not re.fullmatch(r"[a-z0-9_-]+", ext):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"Invalid file extension (lowercase letters only): {ext!r}")

    # 4. 校验 usage_type：业务种类必须已登记且启用（受控枚举）
    kind = UsageKind.objects.filter(code=usage_type).first() if usage_type else None
    if not kind:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"Unknown usage_type: {usage_type!r}")
    if not kind.enabled:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"usage_type '{usage_type}' not enabled")

    # 5. 校验 usage_type 目录名（业务种类代码）
    if not re.fullmatch(r"[A-Za-z0-9_-]+", kind.code):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"Invalid usage_type code: {kind.code!r}")

    # --- 拼装相对路径 ---
    batch_key = build_batch_key(uploaded_at=uploaded_at, company_id=company_id)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", batch_key):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"Invalid batch key: {batch_key!r}")
    owner_dir = render_owner_dir(kind.dir_template, owner_business_type, business_id)

    relative_path = f"{batch_key}/{kind.code}/{owner_dir}/{file_md5}.{ext}"

    # --- 目录穿越校验：拼装后不得越出租户目录 ---
    if ".." in relative_path.split("/"):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "Invalid storage path")

    # --- 构建路径 ---
    full_path = os.path.join(settings.STORE_PATH, tenant_slug, relative_path)

    # --- 确保目录存在 ---
    os.makedirs(os.path.dirname(full_path), exist_ok=True)

    return full_path, relative_path


def build_legacy_storage_path(file_md5: str, ext: str, business_id, usage_type: str) -> str:
    """按**旧布局**还原相对路径（下载回落解析用）。

    旧布局：
    - mold    → mold_files/{YYYY}/{MM}/{mold_no}/{md5}.{ext}
    - process → process_files/{YYYY}/{MM}/{business_id}/{md5}.{ext}

    其它业务种类没有旧布局 ⇒ 返回空串。

    Args:
        file_md5 (str): 文件 MD5
        ext (str): 文件扩展名
        business_id: 归属对象 id
        usage_type (str): 业务种类

    Returns:
        str: 相对路径（空串表示无旧布局可回落）
    """
    if usage_type == "mold":
        mold = Mold.objects.filter(id=business_id).first()
        if not mold:
            return ""
        return f"{build_mold_dir(mold)}/{file_md5}.{ext}"
    if usage_type == "process":
        date_dir = datetime.now().strftime("%Y/%m")
        return f"process_files/{date_dir}/{business_id}/{file_md5}.{ext}"
    return ""


def build_file_path(tenant_slug: str, relative_path: str) -> str:
    """
    构建文件访问 path：
        {STORE_URL}/{tenant_slug}/{relative_path}
    """
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", tenant_slug):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "Invalid tenant_slug")
    
    return f"{settings.STORE_PATH}/{tenant_slug}/{relative_path}"


def build_temp_chunk_dir(tenant_slug: str, finally_md5: str) -> str:
    """
    构建分片临时存储路径：
        {STORE_PATH}/{tenant_slug}/temp/{YYYY-MM}/{finally_md5}
    """
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", tenant_slug):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "Invalid tenant_slug")
    if not re.fullmatch(r"[a-f0-9]{32}", finally_md5):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "Invalid finally_md5")
    
    # --- 构建路径 ---
    date_dir = time.strftime("%Y-%m")
    rel_dir = f"temp/{date_dir}/{finally_md5}"
    full_dir = os.path.join(settings.STORE_PATH, tenant_slug, rel_dir)

    # --- 确保目录存在 ---
    os.makedirs(full_dir, exist_ok=True)

    return full_dir


def sanitize_folder_name(name: str, max_length: int = 50) -> str:
    """
    将任意字符串转换为安全的文件/文件夹名片段。
    """
    if not isinstance(name, str):
        name = str(name)
    
    # 1. 去除首尾空白
    name = name.strip()
    
    # 2. 空值处理
    if not name:
        raise BizException(ERROR_FOLDER_NAME_NOT_ALLOWED, "Folder name cannot be empty")
    
    # 3. 移除或替换非法字符（保留字母、数字、中文、下划线、连字符、点）
    # 注意：文件夹名一般不建议用点（.），但可保留
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name)  # 替换 Windows 非法字符
    
    # 4. 处理 Windows 保留名（不区分大小写）
    reserved_names = {
        'CON', 'PRN', 'AUX', 'NUL',
        *(f'COM{i}' for i in range(1, 10)),
        *(f'LPT{i}' for i in range(1, 10))
    }
    if name.upper() in reserved_names:
        name = f"_{name}_"
    
    # 5. 限制长度
    name = name[:max_length].rstrip(' .')  # 避免以空格或点结尾
    
    # 6. 再次检查是否为空
    if not name:
        raise BizException(ERROR_FOLDER_NAME_NOT_ALLOWED, "Folder name invalid")
    
    return name