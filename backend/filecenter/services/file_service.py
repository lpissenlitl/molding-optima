from django.http import FileResponse, HttpRequest, HttpResponse, JsonResponse
from django.db import transaction
from django.db.models import Q
from utils.objects import safe_get
from utils.upload import calculate_md5
from utils.http import querydict_to_dict_with_type_convert
from identity.models import User
from filecenter.models import ArchivePackageIndex, BusinessKind, File, UsageKind
from filecenter.space import services as space_service
from filecenter.utils import (
    build_batch_key,
    build_storage_path,
    build_file_path,
    build_legacy_storage_path,
)
from django.conf import settings
from extensions.exceptions import BizException, ERROR_UPLOAD_FILE_FAILED, ERROR_DATA_NOT_FOUND, ERROR_ILLEGAL_ARGUMENT
import re
import os
import json
import hashlib
import mimetypes
import shutil
import time
import logging
from datetime import datetime
from urllib.parse import quote as url_quote

logger = logging.getLogger(__name__)


# ============================================================
# 文件上传
# ============================================================

def upload_file(request: HttpRequest):
    """
    【服务层】处理文件上传（单文件 or 分片）
    
    要求：
      - request.user 必须关联 company.tenant_slug
      - 文件通过 request.FILES['file'] 上传
      - 分片需提供 slice_order/slice_total/finally_md5
    
    返回：
      - 单文件：包含 file_md5, stored_file_id 等
      - 分片：{"status": "chunk_received", "order": N}
      - 合并完成：同单文件结构
    """
    file = request.FILES.get("file")
    if not file:
        raise BizException(ERROR_UPLOAD_FILE_FAILED, "上传文件不存在")
    
    user = request.user
    tenant_slug = safe_get(user, "company.tenant_slug")
    if not tenant_slug:
        raise BizException(ERROR_DATA_NOT_FOUND, "当前用户未关联租户信息")
    
    post = querydict_to_dict_with_type_convert(request.POST)
    business_id = post.get("business_id")
    business_type = post.get("business_type")
    usage_type = post.get("usage_type")
    
    slice_total = post.get("slice_total", 0)
    if slice_total > 0:
        # --- 处理分片上传 ---
        finally_md5 = post.get("finally_md5")
        if not finally_md5:
            raise BizException(ERROR_UPLOAD_FILE_FAILED, "分片上传缺少 finally_md5 参数")
        slice_order = post.get("slice_order")
        slice_md5 = post.get("slice_md5")
        filename = post.get("filename")
        return _handle_chunked_upload(
            tenant_slug=tenant_slug,
            user=user,
            file=file,
            filename=filename,
            slice_order=slice_order,
            slice_md5=slice_md5,
            slice_total=slice_total,
            finally_md5=finally_md5,
            business_id=business_id,
            business_type=business_type,
            usage_type=usage_type,
        )
    else:
        # --- 处理单文件上传 ---
        return _handle_single_file_upload(
            tenant_slug=tenant_slug,
            user=user,
            file=file,
            filename=file.name,
            business_id=business_id,
            business_type=business_type,
            usage_type=usage_type,
        )


def _handle_chunked_upload(
    tenant_slug: str,
    user: User,
    file,
    filename: str,
    slice_order: int,
    slice_md5: str,
    slice_total: int,
    finally_md5: str,
    business_id: str,
    business_type: str,
    usage_type: str = "unknown",
):
    tmp_dir = _build_temp_chunk_dir(tenant_slug, finally_md5)
    manifest_path = os.path.join(tmp_dir, ".manifest.json")
    chunk_path = os.path.join(tmp_dir, slice_md5)

    # --- 保存分片 ---
    if not os.path.exists(chunk_path):
        with open(chunk_path, "wb") as f:
            for chunk in file.chunks():
                f.write(chunk)
    
    # --- 更新 manifest
    manifest = _load_or_create_manifest(manifest_path, filename, slice_total, finally_md5)
    chunk_map = {c["md5"]: c for c in manifest["chunks"]}
    chunk_map[slice_md5] = {"md5": slice_md5, "order": slice_order}
    manifest["chunks"] = list(chunk_map.values())
    
    with open(manifest_path, "w") as f:
        json.dump(manifest, f)

    # --- 检查是否上传完成 ---
    if len(manifest["chunks"]) == slice_total:
        return _finalize_upload(
            tmp_dir=tmp_dir,
            manifest=manifest,
            tenant_slug=tenant_slug,
            user=user,
            business_id=business_id,
            business_type=business_type,
            usage_type=usage_type,
        )
    else:
        return {
            "status": "chunk_received",
            "ready": False,
            "received_chunks": len(manifest["chunks"]),
            "total_chunks": slice_total,
        }


def _build_temp_chunk_dir(tenant_slug: str, finally_md5: str) -> str:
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

    
def _load_or_create_manifest(path: str, filename: str, total: int, finally_md5: str) -> dict:
    if os.path.exists(path):
        with open(path, "r") as f:
            data = json.load(f)
            # 兼容旧格式
            if "chunks" not in data:
                data["chunks"] = []
            return data
    else:
        return {
            "filename": filename,
            "slice_total": total,
            "finally_md5": finally_md5,
            "chunks": [],
        }


def _finalize_upload(
    tmp_dir: str,
    manifest: dict,
    tenant_slug: str,
    user: User,
    business_id: int,
    business_type: str,
    usage_type: str,
):
    try:
        # --- 归属三元组先校验：归属是「这份资料为谁而创建」，必填且受控 ---
        owner = _resolve_owner(business_type, business_id, usage_type)
        uploaded_at = datetime.now()

        # --- 期次封存：批次已归档就不再接受新文件上传 ---
        batch_key = build_batch_key(
            uploaded_at=uploaded_at, company_id=user.company_id
        )
        space_service.ensure_batch_open(user.company_id, batch_key)

        # --- 按 order 排序 ---
        chunks = sorted(manifest["chunks"], key=lambda x: x["order"])
        
        # --- 合并分片 ---
        merged_md5 = hashlib.md5()
        finally_md5 = manifest["finally_md5"]
        filename = manifest["filename"]
        ext = _extract_ext(filename)
        abs_path, rel_path = build_storage_path(
            tenant_slug,
            finally_md5,
            ext,
            owner["owner_business_id"],
            owner["usage_type"],
            owner_business_type=owner["owner_business_type"],
            uploaded_at=uploaded_at,
            company_id=user.company_id,
        )
        with open(abs_path, "wb") as f:
            for chunk in chunks:
                chunk_path = os.path.join(tmp_dir, chunk["md5"])
                with open(chunk_path, "rb") as f_chunk:
                    while True:
                        data = f_chunk.read(1024 * 1024) # 1M buffer
                        if not data:
                            break
                        f.write(data)
                        merged_md5.update(data)
        
        # --- 验证文件 MD5 ---
        if merged_md5.hexdigest() != finally_md5:
            os.remove(abs_path)
            raise BizException(ERROR_UPLOAD_FILE_FAILED, "分片上传文件合并失败")

        # --- 创建文件记录 ---
        file_size = os.path.getsize(abs_path)
        # --- 配额校验（超限软拒 + 引导归档，仍允许上传）---
        quota = _check_quota(user, owner, file_size)
        with transaction.atomic():
            # 批内去重：路径含 (批次键, usage_type, 归属, md5) ⇒ 同路径即同一份
            existing = File.objects.filter(
                storage_path=rel_path, company_id=user.company_id
            ).first()
            if existing:
                file = existing
            else:
                file = File.objects.create(
                    company_id=user.company_id,
                    organization_id=user.organization_id,
                    filename=filename,
                    size=file_size,
                    md5=finally_md5,
                    storage_path=rel_path,
                    uploaded_by_id=user.id,
                    owner_business_type=owner["owner_business_type"],
                    owner_business_id=owner["owner_business_id"],
                    usage_type=owner["usage_type"],
                )
        
        # --- 清理临时目录 ---
        shutil.rmtree(tmp_dir, ignore_errors=True)

        return {
            **_attach_quota_warning(file.to_dict(), quota),
            "is_completed": True
        }
    except Exception as e:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise e


def _handle_single_file_upload(
    tenant_slug: str,
    user: User,
    file,
    filename: str,
    business_id: int,
    business_type: str,
    usage_type: str = "unknown",
):
    # --- 归属三元组先校验：归属是「这份资料为谁而创建」，必填且受控 ---
    owner = _resolve_owner(business_type, business_id, usage_type)
    uploaded_at = datetime.now()

    # --- 期次封存：批次已归档就不再接受新文件上传 ---
    batch_key = build_batch_key(uploaded_at=uploaded_at, company_id=user.company_id)
    space_service.ensure_batch_open(user.company_id, batch_key)

    ext = _extract_ext(filename)
    md5 = calculate_md5(file)

    abs_path, rel_path = build_storage_path(
        tenant_slug,
        md5,
        ext,
        owner["owner_business_id"],
        owner["usage_type"],
        owner_business_type=owner["owner_business_type"],
        uploaded_at=uploaded_at,
        company_id=user.company_id,
    )

    # --- 配额校验（超限软拒 + 引导归档，仍允许上传）---
    quota = _check_quota(user, owner, file.size)

    # --- 保存文件 ---
    with open(abs_path, "wb") as f:
        for chunk in file.chunks():
            f.write(chunk)

    # --- 批内去重：路径含 (批次键, usage_type, 归属, md5) ⇒ 同路径即同一份 ---
    existing = File.objects.filter(
        storage_path=rel_path, company_id=user.company_id
    ).first()
    if existing:
        return _attach_quota_warning(existing.to_dict(), quota)

    file = File.objects.create(
        company_id=user.company_id,
        organization_id=user.organization_id,
        filename=filename,
        size=file.size,
        md5=md5,
        storage_path=rel_path,
        uploaded_by_id=user.id,
        owner_business_type=owner["owner_business_type"],
        owner_business_id=owner["owner_business_id"],
        usage_type=owner["usage_type"],
    )

    return _attach_quota_warning(file.to_dict(), quota)


def _check_quota(user, owner: dict, incoming_size: int) -> dict:
    """配额校验（三个维度，设计文档 §4.8）。

    **在落库前算** —— 否则新文件已计入用量，会把「刚好到顶」误判成超限。
    """
    return space_service.check_quota(
        company_id=user.company_id,
        owner_business_type=owner["owner_business_type"],
        owner_business_id=owner["owner_business_id"],
        incoming_size=incoming_size or 0,
    )


def _attach_quota_warning(result: dict, quota: dict) -> dict:
    """配额超限 ⇒ **软拒 + 引导归档**（仍允许上传，只给提示）。"""
    if quota.get("exceeded"):
        message = quota.get("message") or "配额将满"
        if quota.get("suggestion"):
            message = f"{message}；{quota['suggestion']}"
        result["quota_warning"] = message
    return result


def _resolve_owner(business_type: str, business_id, usage_type: str) -> dict:
    """解析并校验归属三元组。

    归属 = 这份资料是为谁而创建的（唯一、不可变），因此四条约束钉在入口：
    1. business_id 归一为整数（请求参数可能是字符串）
    2. business_type 必须是已启用的归属对象类型（BusinessKind 受控枚举）
    3. usage_type 必须是已启用的业务种类（UsageKind 受控枚举）
    4. business_type 必须是该种类允许的归属对象类型

    Returns:
        dict: 可直接展开进 File 创建参数的归属字段
    """
    owner_id = _safe_int(business_id)
    if owner_id is None:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "business_id 必须为整数")

    if not business_type:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "business_type 不能为空")

    business_kind = (
        BusinessKind.objects.filter(code=business_type).first()
        if business_type
        else None
    )
    if not business_kind:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"未知归属对象类型: {business_type}")
    if not business_kind.enabled:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"归属对象类型未启用: {business_type}")

    kind = UsageKind.objects.filter(code=usage_type).first() if usage_type else None
    if not kind:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"未知业务种类: {usage_type}")
    if not kind.enabled:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"业务种类未启用: {usage_type}")

    allowed = [
        t.strip() for t in (kind.allowed_owner_types or "").split(",") if t.strip()
    ]
    if business_type not in allowed:
        raise BizException(
            ERROR_ILLEGAL_ARGUMENT,
            f"业务种类 {kind.code} 不接受归属对象类型 {business_type}",
        )

    return {
        "owner_business_type": business_kind.code,
        "owner_business_id": owner_id,
        "usage_type": kind.code,
    }


def _safe_int(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def _extract_ext(filename: str) -> str:
    if "." in filename:
        ext = filename.rsplit(".", 1)[-1].lower()
        return ext if re.fullmatch(r"[a-z0-9_-]+", ext) else "bin"
    return "bin"


def _get_file_by_uuid(uuid: str) -> File | None:
    """获取文件。"""
    file = File.objects.filter(uuid=uuid).first()
    if not file:
        raise BizException(ERROR_DATA_NOT_FOUND, "文件信息不存在")
    return file
    

def _get_owned_file(uuid: str, company_id: int | None, user_id: int) -> File:
    """获取归属当前操作者的文件。

    归属判定：本公司（租户内）文件，或本人上传的文件。
    超管未接管（company_id 为空）时没有租户上下文，只允许取本人上传的文件，
    否则未接管状态下上传的文件将无人能管理。
    """
    files = File.objects.filter(uuid=uuid)
    if company_id is not None:
        files = files.filter(Q(company_id=company_id) | Q(uploaded_by_id=user_id))
    else:
        files = files.filter(uploaded_by_id=user_id)
    file = files.first()
    if not file:
        raise BizException(ERROR_DATA_NOT_FOUND, "文件信息不存在")
    return file


# ============================================================
# 文件查询 / 删除
# ============================================================

def get_file_info(uuid: str, company_id: int | None, user_id: int) -> dict:
    """获取文件信息（仅限归属当前操作者的文件）。"""
    file = _get_owned_file(uuid, company_id, user_id)
    return file.to_dict()


def delete_file(uuid: str, company_id: int | None, user_id: int) -> dict:
    """删除文件（仅限归属当前操作者的文件）。

    删除走租户删除策略（设计文档 §4.5）：
    - archive_only ⇒ 拒绝，提示改走归档流程
    - delete_soft  ⇒ 软删 + 算 purge_at（保留期到点才清字节）
    - delete_hard  ⇒ 软删 + 到期清字节（保留期为 0 ⇒ 立即清）
    """
    file = _get_owned_file(uuid, company_id, user_id)
    return space_service.delete_by_policy(file, company_id)


def get_file_list_by_business(
    company_id: int,
    business_id: str,
    business_type: str,
    usage_type: str,
    include_history: bool = False,
):
    """获取文件列表。

    归属在 File 行上（owner_business_type / owner_business_id / usage_type），
    租户隔离用 File.company_id 过滤。

    - 归档过的文件仍可查（默认列表标注为「已归档」）
    - 历史留存（归属对象已退场）的文件默认不展示，``include_history=True`` 才带上
    """
    if not business_id or not business_type or not usage_type:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "参数错误")

    owner_id = _safe_int(business_id)
    if owner_id is None:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "business_id 必须为整数")

    files = File.objects.filter(
        company_id=company_id,
        owner_business_type=business_type,
        owner_business_id=owner_id,
        usage_type=usage_type,
        is_deleted=False,
    )
    if not include_history:
        files = files.filter(is_historical=False)
    files = files.order_by("id")

    archived_ids = _archived_file_ids([f.id for f in files])
    result = []
    for f in files:
        data = f.to_dict()
        data["is_archived"] = f.id in archived_ids
        result.append(data)

    return {"files": result}


def _archived_file_ids(file_ids) -> set:
    """哪些文件已进归档包（有归档包索引 ⇒ 已归档）。"""
    if not file_ids:
        return set()
    return set(
        ArchivePackageIndex.objects.filter(file_id__in=list(file_ids)).values_list(
            "file_id", flat=True
        )
    )


# ============================================================
# 文件下载
# ============================================================

def download_file(company_id: int, tenant_slug: str, uuid: str, dispose_type: str) -> dict:
    """下载文件（代理）- 需要登录。"""
    file = _get_file_by_uuid(uuid)
    
    # 租户隔离验证
    if file.company_id != company_id:
        raise BizException(ERROR_DATA_NOT_FOUND, "文件不存在或无权访问")
    
    return _serve_file(file, tenant_slug, dispose_type)


def download_file_by_token(tenant_slug: str, uuid: str, dispose_type: str = "attachment"):
    """下载文件（通过 Token 验证）- 无需登录。
    
    Args:
        tenant_slug: 租户标识（从 Token 解密获得）
        uuid: 文件 UUID
        dispose_type: 处置类型（attachment=下载, inline=预览）
        
    Returns:
        FileResponse 或 HttpResponse
        
    Raises:
        BizException: 文件不存在或无权访问
    """
    from identity.models import Company
    
    # 验证租户是否存在
    try:
        company = Company.objects.get(tenant_slug=tenant_slug)
    except Company.DoesNotExist:
        raise BizException(ERROR_DATA_NOT_FOUND, "租户不存在")
    
    # 获取文件
    file = _get_file_by_uuid(uuid)
    
    # 验证文件归属（租户隔离）
    if file.company_id != company.id:
        raise BizException(ERROR_DATA_NOT_FOUND, "文件不存在或无权访问")
    
    return _serve_file(file, tenant_slug, dispose_type)


def _serve_file(file: File, tenant_slug: str, dispose_type: str, mime_type: str = None):
    """
    提供文件服务（核心方法）
    
    根据环境自动选择返回方式：
    - DEBUG=True: 使用 Django FileResponse（开发环境）
    - DEBUG=False: 使用 Nginx X-Accel-Redirect（生产环境）
    
    Args:
        file: File 对象
        tenant_slug: 租户标识
        dispose_type: 处置类型（attachment=下载, inline=预览）
        mime_type: 可选，覆盖文件的 Content-Type
        
    Returns:
        FileResponse 或 HttpResponse
        
    Raises:
        BizException: 文件不存在
    """
    from django.utils.encoding import escape_uri_path
    
    # 构建文件路径
    direct_path = build_file_path(tenant_slug, file.storage_path)
    file_path = direct_path
    if not os.path.exists(file_path):
        # 回落 1：按旧布局再试一次（存量文件字节未迁移时的保险）
        legacy_rel = build_legacy_storage_path(
            file.md5,
            _extract_ext(file.filename),
            file.owner_business_id,
            file.usage_type,
        )
        if legacy_rel:
            legacy_path = build_file_path(tenant_slug, legacy_rel)
            if os.path.exists(legacy_path):
                file_path = legacy_path
    if not os.path.exists(file_path):
        # 回落 2：从归档包里取回（归档 ≠ 不可用，设计文档 §4.3）
        archived_path = space_service.resolve_archived_path(file, tenant_slug)
        if archived_path:
            file_path = archived_path
    if not os.path.exists(file_path):
        raise BizException(ERROR_DATA_NOT_FOUND, "文件不存在")
    
    content_type = mime_type or file.mime_type or "application/octet-stream"

    # 根据环境选择返回方式
    # 回落路径（旧布局 / 归档包）不在 DB 的 storage_path 上 ⇒ 不能走 Nginx 代理，必须直吐字节
    if settings.DEBUG or file_path != direct_path:
        # 开发环境：Django 直接返回文件
        return FileResponse(
            open(file_path, "rb"),
            content_type=content_type,
            as_attachment=(dispose_type == "attachment"),
            filename=file.filename
        )
    else:
        # 生产环境：Nginx X-Accel-Redirect 代理
        response = HttpResponse()
        response['Content-Type'] = content_type
        response['Content-Disposition'] = f'{dispose_type}; filename="{escape_uri_path(file.filename)}"'
        
        # Nginx X-Accel-Redirect 路径
        # 注意：必须对路径做 URL 编码，确保值全为 ASCII 字符
        # 否则 Django 会对含中文的 header 值做 RFC 2047 编码，导致 Nginx 无法匹配 location
        encoded_path = url_quote(file.storage_path, safe='/')
        response['X-Accel-Redirect'] = f"/files/{tenant_slug}/{encoded_path}"
        
        # 可选：设置 Nginx 缓冲相关 Header
        response['X-Accel-Buffering'] = 'yes'  # 启用缓冲
        response['X-Accel-Limit-Rate'] = '0'   # 不限速（0表示不限制）
        
        return response


def serve_file_by_path(tenant_slug: str, storage_path: str, dispose_type: str = "attachment"):
    """
    根据路径提供文件服务（临时文件/报告等无 File 记录的场景）
    
    先验证文件存在，再委托给 _serve_file 处理
    
    Args:
        tenant_slug: 租户标识
        storage_path: 相对于租户根目录的存储路径
        dispose_type: 处置类型（attachment=下载, inline=预览）
        
    Returns:
        FileResponse 或 HttpResponse
        
    Raises:
        BizException: 文件不存在
    """
    # 构建文件路径，验证存在性
    file_path = build_file_path(tenant_slug, storage_path)
    if not os.path.exists(file_path):
        raise BizException(ERROR_DATA_NOT_FOUND, "文件不存在")
    
    filename = os.path.basename(file_path)
    mime_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    
    # 构建轻量对象，委托核心方法处理
    file = File(filename=filename, storage_path=storage_path)
    return _serve_file(file, tenant_slug, dispose_type, mime_type=mime_type)