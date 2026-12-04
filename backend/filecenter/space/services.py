# -*- coding: utf-8 -*-
"""归档子域 · 服务层。

归档 = 移走整棵批次子树 + 打包 + 建索引（设计文档 §4.1）。

五条纪律（每条都对应一个曾经会出错的点）：

1. **幂等** —— 归档批次台账（ArchiveBatchLedger）是唯一真相源，
   同一批次重复归档不产生第二个包。
2. **批次键只有一个真相源** —— build_batch_key（filecenter.utils）。
3. **归档单元按 storage_path 实际前缀分组** —— 不硬编码目录模板，
   存量旧布局（mold_files/{年}/{月}/…）也能被归档。
4. **归档包索引是必配项** —— 没有索引，归档过的文件再也拿不出来（§4.3）。
5. **清理判据查 DB 不查磁盘** —— 归档后字节已移走，
   按"磁盘上文件存在"判断会误判为不存在 ⇒ 建出重复记录（§4.6）。

刻意不做（设计文档 §4.7）：
- 不做自动归档 / 自动清理 —— 全库无 celery / apscheduler，无调度基础设施
  ⇒ 归档与清理都只做同步接口触发。
"""
import os
import re
import shutil
import tarfile
import logging
from datetime import datetime, timedelta

from django.conf import settings
from django.db.models import Q

from extensions.exceptions import (
    BizException,
    ERROR_DATA_NOT_FOUND,
    ERROR_ILLEGAL_ARGUMENT,
)
from filecenter.models import (
    ArchiveBatchLedger,
    ArchivePackageIndex,
    DeletionPolicy,
    File,
    UsageKind,
)

logger = logging.getLogger(__name__)

# 归档区（与活跃区分离 ⇒ 不会被再次归档）
ARCHIVE_ROOT = "_archive"
# 取回暂存区（从归档包里提取出来的单文件落在这里，不回批次子树）
EXTRACTED_ROOT = "_extracted"


# ============================================================
# 批次识别
# ============================================================


def _safe_batch_key(batch_key: str) -> str:
    """批次键必须是安全的单层目录名（防目录穿越）。"""
    if not batch_key or not re.fullmatch(r"[A-Za-z0-9_-]+", str(batch_key)):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, f"Invalid batch key: {batch_key!r}")
    return str(batch_key)


def batch_prefixes(batch_key: str) -> list:
    """该批次键在活跃区对应的子树前缀（相对租户根）。

    新布局：``{批次键}/…``
    旧布局：``mold_files/{年}/{月}/…`` 与 ``process_files/{年}/{月}/…``

    ⇒ 按**实际前缀**分组识别，不硬编码目录模板 ⇒ 存量旧布局也能归档。
    """
    batch_key = _safe_batch_key(batch_key)
    prefixes = [batch_key]
    matched = re.fullmatch(r"(\d{4})-(\d{2})", batch_key)
    if matched:
        year, month = matched.groups()
        prefixes.append(f"mold_files/{year}/{month}")
        prefixes.append(f"process_files/{year}/{month}")
    return prefixes


def batch_key_of_path(storage_path: str) -> str:
    """从 storage_path 反推批次键（按批次聚合用量时用）。"""
    parts = [p for p in (storage_path or "").split("/") if p]
    if not parts:
        return ""
    if parts[0] in ("mold_files", "process_files") and len(parts) >= 3:
        return f"{parts[1]}-{parts[2]}"
    return parts[0]


def _tenant_root(tenant_slug: str) -> str:
    return os.path.join(settings.STORE_PATH, tenant_slug)


def _tenant_slug_of(company_id) -> str:
    """按租户 id 取 tenant_slug（清理字节时需要知道字节落在哪）。"""
    from identity.models import Company

    company = Company.objects.filter(id=company_id).first()
    if not company:
        raise BizException(ERROR_DATA_NOT_FOUND, "租户不存在")
    return company.tenant_slug


# ============================================================
# 归档（§4.1 五步）
# ============================================================


def archive_batch(company_id: int, tenant_slug: str, batch_key: str) -> dict:
    """归档一个批次。

    五步（设计文档 §4.1）：
    1. 按批次键定位子树
    2. 整棵子树打包（tar + gzip）
    3. 移入归档区，原路径移除
    4. 建归档包索引（文件 → 包路径 + 包内位置）
    5. 记归档批次台账（幂等的依据）

    重复触发同一批次 ⇒ 幂等（不产生第二个包）。
    """
    batch_key = _safe_batch_key(batch_key)
    tenant_root = _tenant_root(tenant_slug)

    # --- 幂等：台账里已归档 ⇒ 直接返回 ---
    ledger = ArchiveBatchLedger.objects.filter(
        company_id=company_id, batch_key=batch_key
    ).first()
    if ledger and ledger.status == "done":
        return {
            "batch_key": batch_key,
            "status": "done",
            "idempotent": True,
            "package_path": ledger.package_path,
            "file_count": ledger.file_count,
            "total_size": ledger.total_size,
        }

    # --- 台账先落一行（pending → archiving）⇒ 中途失败可追 ---
    ledger = ledger or ArchiveBatchLedger(company_id=company_id, batch_key=batch_key)
    ledger.status = "archiving"
    ledger.started_at = datetime.now()
    ledger.error_msg = ""
    ledger.save()

    try:
        result = _do_archive(ledger, company_id, tenant_slug, tenant_root, batch_key)
    except Exception as exc:
        ledger.status = "failed"
        ledger.error_msg = str(exc)
        ledger.finished_at = datetime.now()
        ledger.save()
        raise
    return result


def _do_archive(ledger, company_id, tenant_slug, tenant_root, batch_key) -> dict:
    prefixes = batch_prefixes(batch_key)

    # --- 1. 定位子树：DB 记录 + 磁盘上的实际文件 ---
    records = _batch_records(company_id, prefixes)
    disk_files = _walk_subtrees(tenant_root, prefixes)

    # --- 2. 打包（tar + gzip）：成员名 = 租户内相对路径 ---
    package_dir = os.path.join(tenant_root, ARCHIVE_ROOT, batch_key)
    os.makedirs(package_dir, exist_ok=True)
    package_rel = f"{ARCHIVE_ROOT}/{batch_key}/{batch_key}.tar.gz"
    package_abs = os.path.join(tenant_root, *package_rel.split("/"))
    tmp_abs = package_abs + ".tmp"

    total_size = 0
    member_paths = set()
    with tarfile.open(tmp_abs, "w:gz") as tar:
        for abs_path, rel_path in disk_files:
            tar.add(abs_path, arcname=rel_path)
            total_size += os.path.getsize(abs_path)
            member_paths.add(rel_path)
    os.replace(tmp_abs, package_abs)

    # --- 3. 移入归档区：活跃区子树移除（原路径不再有字节）---
    for prefix in prefixes:
        subtree = os.path.join(tenant_root, *prefix.split("/"))
        if os.path.isdir(subtree):
            shutil.rmtree(subtree, ignore_errors=True)

    # --- 4. 建归档包索引（必配项：没有索引就再也拿不出单个文件）---
    indexed = 0
    for record in records:
        if record.storage_path not in member_paths:
            # 字节已不在磁盘上（物理写失败的孤儿）⇒ 不建索引，不谎报已归档
            continue
        ArchivePackageIndex.objects.create(
            file=record,
            package_path=package_rel,
            member_path=record.storage_path,
        )
        indexed += 1

    # --- 5. 记台账 ---
    ledger.status = "done"
    ledger.package_path = package_rel
    ledger.file_count = indexed
    ledger.total_size = total_size
    ledger.finished_at = datetime.now()
    ledger.save()

    return {
        "batch_key": batch_key,
        "status": "done",
        "idempotent": False,
        "package_path": package_rel,
        "file_count": indexed,
        "total_size": total_size,
    }


def _batch_records(company_id, prefixes) -> list:
    """该批次在 DB 里的全部记录（含软删 —— 字节还在磁盘上就要一起归档）。"""
    query = Q()
    for prefix in prefixes:
        query |= Q(storage_path__startswith=prefix + "/")
    return list(
        File.all_objects.filter(company_id=company_id).filter(query).order_by("id")
    )


def _walk_subtrees(tenant_root, prefixes) -> list:
    """扫出批次子树在磁盘上的全部文件 ⇒ [(绝对路径, 租户内相对路径)]。"""
    files = []
    for prefix in prefixes:
        root = os.path.join(tenant_root, *prefix.split("/"))
        if not os.path.isdir(root):
            continue
        for dir_path, _dir_names, file_names in os.walk(root):
            for name in file_names:
                abs_path = os.path.join(dir_path, name)
                rel_path = os.path.relpath(abs_path, tenant_root).replace("\\", "/")
                files.append((abs_path, rel_path))
    return files


# ============================================================
# 期次封存（§4.4）
# ============================================================


def is_batch_sealed(company_id, batch_key: str) -> bool:
    """该批次是否已归档封存（封存后不再接受新文件上传）。"""
    if not batch_key:
        return False
    return ArchiveBatchLedger.objects.filter(
        company_id=company_id, batch_key=batch_key, status="done"
    ).exists()


def ensure_batch_open(company_id, batch_key: str):
    """批次已封存 ⇒ 拒绝（否则该批次目录"复活"，归档的完整性被破坏）。"""
    if is_batch_sealed(company_id, batch_key):
        raise BizException(
            ERROR_ILLEGAL_ARGUMENT,
            f"批次 {batch_key} 已归档封存，不再接受新文件上传；补传历史资料请归到当前批次",
        )


# ============================================================
# 取回（§4.3）
# ============================================================


def retrieve_file(file: File, tenant_slug: str) -> str:
    """从归档包里按成员提取单个文件（不全解），返回可访问的绝对路径。

    提取物落在归档区的暂存目录里，**不回批次子树** ——
    否则批次目录会"复活"，封存的完整性又被破坏。
    """
    if not file.pk:
        raise BizException(ERROR_DATA_NOT_FOUND, "文件未落库，无法取回")

    entry = (
        ArchivePackageIndex.objects.filter(file=file)
        .order_by("-archived_at")
        .first()
    )
    if not entry:
        raise BizException(ERROR_DATA_NOT_FOUND, "文件未归档，无法取回")

    package_abs = os.path.join(
        settings.STORE_PATH, tenant_slug, *entry.package_path.split("/")
    )
    if not os.path.exists(package_abs):
        raise BizException(ERROR_DATA_NOT_FOUND, "归档包不存在，无法取回")

    filename = os.path.basename(file.filename or "file.bin")
    target_abs = os.path.join(
        settings.STORE_PATH,
        tenant_slug,
        ARCHIVE_ROOT,
        EXTRACTED_ROOT,
        str(file.uuid),
        filename,
    )
    os.makedirs(os.path.dirname(target_abs), exist_ok=True)

    with tarfile.open(package_abs, "r:gz") as tar:
        try:
            member = tar.getmember(entry.member_path)
        except KeyError:
            raise BizException(ERROR_DATA_NOT_FOUND, "归档包内找不到该文件")
        source = tar.extractfile(member)
        if source is None:
            raise BizException(ERROR_DATA_NOT_FOUND, "归档包内找不到该文件")
        with source, open(target_abs, "wb") as target:
            shutil.copyfileobj(source, target)

    return target_abs


def resolve_archived_path(file: File, tenant_slug: str) -> str:
    """取回并返回绝对路径；取不回返回空串（调用方据此继续回落）。"""
    try:
        return retrieve_file(file, tenant_slug)
    except BizException:
        return ""


# ============================================================
# 删除策略（§4.5）
# ============================================================


def resolve_deletion_policy(company_id) -> dict:
    """删除策略：租户策略优先，系统级兜底（未分配 = 默认 archive_only）。"""
    policy = DeletionPolicy.objects.filter(company_id=company_id).first()
    if policy:
        return {
            "allow_mode": policy.allow_mode or "archive_only",
            "min_retention_days": policy.min_retention_days or 0,
        }
    return {
        "allow_mode": getattr(settings, "FILE_DELETION_ALLOW_MODE", "archive_only"),
        "min_retention_days": getattr(settings, "FILE_MIN_RETENTION_DAYS", 0) or 0,
    }


def compute_purge_at(file: File, policy: dict, deleted_at=None) -> datetime:
    """保留期与档位**正交**：

        purge_at = max(删除时刻, 创建时刻 + min_retention_days)
    """
    deleted_at = deleted_at or datetime.now()
    retention = max(0, int(policy.get("min_retention_days") or 0))
    created_at = file.created_at or deleted_at
    return max(deleted_at, created_at + timedelta(days=retention))


def delete_by_policy(file: File, company_id) -> dict:
    """按租户删除档位处置删除请求。

    - archive_only ⇒ 拒绝（只能走归档流程）
    - delete_soft  ⇒ 软删 + 算 purge_at（保留期到点才清字节）
    - delete_hard  ⇒ 软删 + 到期清字节（保留期为 0 ⇒ 立即清）
    """
    policy = resolve_deletion_policy(company_id)
    mode = policy["allow_mode"]

    if mode == "archive_only":
        raise BizException(
            ERROR_ILLEGAL_ARGUMENT,
            "当前租户删除档位为「仅归档」，不允许删除文件；请改走归档流程",
        )

    now = datetime.now()
    file.soft_delete()
    purge_at = compute_purge_at(file, policy, now)
    file.purge_at = purge_at
    file.save(update_fields=["purge_at", "updated_at"])

    result = {
        "uuid": str(file.uuid),
        "is_deleted": True,
        "allow_mode": mode,
        "purge_at": purge_at.isoformat(),
    }

    if mode == "delete_hard" and policy["min_retention_days"] <= 0:
        # 不可恢复删除 ⇒ 立即清字节
        purged = purge_paths(company_id, [file.storage_path])
        result["purged"] = purged["removed"]

    return result


# ============================================================
# 清理（§4.6）
# ============================================================


def purge_expired(company_id, tenant_slug=None) -> dict:
    """清理保留期已到的软删文件。

    判据（局部）：同一个 storage_path 下还有没有**活跃**（未软删）的 File 记录？
    - 有 ⇒ 字节仍被需要 ⇒ 不动
    - 没有 ⇒ 整组走（不出现坏链）
    """
    now = datetime.now()
    expired = File.all_objects.filter(
        company_id=company_id, is_deleted=True, purge_at__lte=now
    )
    paths = sorted({p for p in expired.values_list("storage_path", flat=True) if p})
    return purge_paths(company_id, paths, tenant_slug=tenant_slug)


def purge_paths(company_id, storage_paths, tenant_slug=None) -> dict:
    """按 storage_path 整组清理字节与 DB 记录。"""
    if tenant_slug is None:
        tenant_slug = _tenant_slug_of(company_id)

    removed = []
    skipped = []
    for path in storage_paths:
        if not path:
            continue
        # 判据：同 storage_path 还有没有活跃记录？
        if File.objects.filter(
            company_id=company_id, storage_path=path, is_deleted=False
        ).exists():
            skipped.append(path)
            continue

        records = list(
            File.all_objects.filter(company_id=company_id, storage_path=path)
        )
        if not records:
            continue

        # 归档过的文件：字节在归档包里，归档包按 package_retention_days 另行保留
        archived = ArchivePackageIndex.objects.filter(file__in=records).exists()
        if not archived:
            _remove_bytes(tenant_slug, path)

        File.all_objects.filter(company_id=company_id, storage_path=path).delete()
        removed.append(path)

    return {"removed": removed, "skipped": skipped}


def _remove_bytes(tenant_slug: str, relative_path: str):
    """删字节并顺手清掉空目录（最多清到租户根）。"""
    tenant_root = os.path.normpath(_tenant_root(tenant_slug))
    abs_path = os.path.normpath(
        os.path.join(settings.STORE_PATH, tenant_slug, *relative_path.split("/"))
    )
    # 安全兜底：只动租户目录下的东西
    if not abs_path.startswith(tenant_root + os.sep):
        return
    if os.path.isfile(abs_path):
        try:
            os.remove(abs_path)
        except OSError:
            pass
    parent = os.path.dirname(abs_path)
    while parent != tenant_root and parent.startswith(tenant_root):
        try:
            os.rmdir(parent)
        except OSError:
            break
        parent = os.path.dirname(parent)


# ============================================================
# 查询：台账 / 用量
# ============================================================


def list_batches(company_id) -> dict:
    """归档批次台账列表。"""
    ledgers = ArchiveBatchLedger.objects.filter(company_id=company_id).order_by(
        "-batch_key"
    )
    return {"batches": [ledger.to_dict() for ledger in ledgers]}


def get_usage(company_id, include_historical: bool = False) -> dict:
    """租户用量统计（DB 累加口径）。

    默认**不含历史留存**（归属对象退场后已归档/退场的文件不再占活跃配额）。
    """
    queryset = File.objects.filter(company_id=company_id)
    if not include_historical:
        queryset = queryset.filter(is_historical=False)
    rows = queryset.values_list("storage_path", "size")
    total_size = 0
    file_count = 0
    batches = {}
    for path, size in rows:
        file_count += 1
        size = size or 0
        total_size += size
        batch_key = batch_key_of_path(path)
        bucket = batches.setdefault(
            batch_key, {"batch_key": batch_key, "file_count": 0, "total_size": 0}
        )
        bucket["file_count"] += 1
        bucket["total_size"] += size

    return {
        "company_id": company_id,
        "file_count": file_count,
        "total_size": total_size,
        "batch_count": len(batches),
        "batches": sorted(batches.values(), key=lambda item: item["batch_key"]),
    }


def get_tenant_file(uuid, company_id) -> File:
    """按租户取文件（跨租户不可达）。"""
    file = File.objects.filter(uuid=uuid, company_id=company_id).first()
    if not file:
        raise BizException(ERROR_DATA_NOT_FOUND, "文件不存在或无权访问")
    return file


# ============================================================
# 配额（§4.8）
# ============================================================


def resolve_quota(company_id) -> dict:
    """租户配额（**未分配 = 无限制**，空值即不限）。"""
    from identity.models import Company

    company = Company.objects.filter(id=company_id).first()
    if not company:
        return {
            "storage_quota_bytes": None,
            "file_count_quota": None,
            "owner_file_count_quota": None,
        }
    return {
        "storage_quota_bytes": company.storage_quota_bytes,
        "file_count_quota": company.file_count_quota,
        "owner_file_count_quota": company.owner_file_count_quota,
    }


def check_quota(
    company_id,
    owner_business_type=None,
    owner_business_id=None,
    incoming_size: int = 0,
) -> dict:
    """三个维度的配额校验（设计文档 §4.8）。

    维度：单租户总容量 / 单租户文件数 / 单归属文件数。

    **超限不拒绝**（软拒 + 引导归档）：返回提示，由上传接口透传给调用方。
    """
    quota = resolve_quota(company_id)
    result = {
        "exceeded": False,
        "dimension": "",
        "limit": None,
        "used": 0,
        "message": "",
        "suggestion": "",
    }
    if not any(value is not None for value in quota.values()):
        return result

    usage = get_usage(company_id)

    # --- 维度 1：单租户总容量 ---
    limit = quota["storage_quota_bytes"]
    if limit is not None and usage["total_size"] + (incoming_size or 0) > limit:
        result.update(
            exceeded=True,
            dimension="storage",
            limit=limit,
            used=usage["total_size"],
            message=f"存储容量配额将满（{usage['total_size']}/{limit} 字节）",
        )

    # --- 维度 2：单租户文件数 ---
    limit = quota["file_count_quota"]
    if (
        not result["exceeded"]
        and limit is not None
        and usage["file_count"] + 1 > limit
    ):
        result.update(
            exceeded=True,
            dimension="file_count",
            limit=limit,
            used=usage["file_count"],
            message=f"文件数配额将满（{usage['file_count']}/{limit} 个）",
        )

    # --- 维度 3：单归属文件数 ---
    limit = quota["owner_file_count_quota"]
    if (
        not result["exceeded"]
        and limit is not None
        and owner_business_type
        and owner_business_id is not None
    ):
        used = File.objects.filter(
            company_id=company_id,
            owner_business_type=owner_business_type,
            owner_business_id=owner_business_id,
        ).count()
        if used + 1 > limit:
            result.update(
                exceeded=True,
                dimension="owner_file_count",
                limit=limit,
                used=used,
                message=f"该归属的文件数配额将满（{used}/{limit} 个）",
            )

    if result["exceeded"]:
        result["suggestion"] = _suggest_archive_batch(usage)
    return result


def _suggest_archive_batch(usage: dict) -> str:
    """引导归档：挑占用最大的批次建议先归档。"""
    batches = [b for b in usage.get("batches", []) if b.get("file_count")]
    if not batches:
        return ""
    target = max(batches, key=lambda item: (item["total_size"], item["batch_key"]))
    return f"建议先归档 {target['batch_key']} 批次"


# ============================================================
# 归属对象退场（§4.9）
# ============================================================


def notify_owner_exit(
    company_id, owner_business_type: str, owner_business_id
) -> dict:
    """主数据退场回调（降级策略：**回调失败不阻断主数据软删**）。"""
    try:
        return handle_owner_exit(
            company_id=company_id,
            owner_business_type=owner_business_type,
            owner_business_id=owner_business_id,
        )
    except Exception as exc:  # noqa: BLE001 —— 回调失败只记日志
        logger.exception(
            "归属对象退场回调失败：company_id=%s type=%s id=%s",
            company_id,
            owner_business_type,
            owner_business_id,
        )
        return {"ok": False, "error": str(exc)}


def handle_owner_exit(
    company_id, owner_business_type: str, owner_business_id, tenant_slug=None
) -> dict:
    """归属对象退场 ⇒ 走租户删除策略（设计文档 §4.9）。

    | 租户删除档位 | 对象退场时文件 |
    |---|---|
    | ``archive_only``（默认）| 随对象归档 —— 字节进归档包，DB 留索引，仍可取回 |
    | ``delete_soft`` | 级联软删 —— 按保留期清字节 |
    | ``delete_hard`` | 级联软删 —— 到期即清 |

    **豁免种类**（UsageKind.archive_exempt=True）⇒ 保留为历史：
    字节留存、可下载、默认列表不展示。
    """
    files = list(
        File.objects.filter(
            company_id=company_id,
            owner_business_type=owner_business_type,
            owner_business_id=owner_business_id,
        )
    )
    summary = {
        "total": len(files),
        "exempt": 0,
        "archived": 0,
        "deleted": 0,
        "packages": [],
    }
    if not files:
        return summary

    policy = resolve_deletion_policy(company_id)
    mode = policy["allow_mode"]
    exempt_codes = set(
        UsageKind.objects.filter(archive_exempt=True).values_list("code", flat=True)
    )
    exempt_files = [f for f in files if f.usage_type in exempt_codes]
    normal_files = [f for f in files if f.usage_type not in exempt_codes]
    summary["exempt"] = len(exempt_files)

    # --- 豁免种类：保留为历史（字节不动，仍可下载，默认列表不展示）---
    for item in exempt_files:
        _mark_historical(item)

    if not normal_files:
        return summary

    if mode == "archive_only":
        # --- 随对象归档：字节进归档包，DB 留索引，仍可取回 ---
        tenant_slug = tenant_slug or _tenant_slug_of(company_id)
        summary["packages"] = archive_owner_files(
            company_id=company_id,
            tenant_slug=tenant_slug,
            owner_business_type=owner_business_type,
            owner_business_id=owner_business_id,
            files=normal_files,
        )
        summary["archived"] = len(normal_files)
        for item in normal_files:
            _mark_historical(item)
    else:
        # --- 级联软删 + 算 purge_at ---
        for item in normal_files:
            item.soft_delete()
            item.purge_at = compute_purge_at(item, policy)
            item.save(update_fields=["purge_at", "updated_at"])
        summary["deleted"] = len(normal_files)
        if mode == "delete_hard" and policy["min_retention_days"] <= 0:
            purge_paths(
                company_id, [item.storage_path for item in normal_files]
            )

    return summary


def _mark_historical(file: File):
    """标记为历史留存（字节留存、可下载、默认列表不展示）。"""
    if file.is_historical:
        return
    file.is_historical = True
    file.save(update_fields=["is_historical", "updated_at"])


def archive_owner_files(
    company_id,
    tenant_slug: str,
    owner_business_type: str,
    owner_business_id,
    files,
) -> list:
    """把某个归属对象的文件打包进归档包（字节进包、DB 留索引、仍可取回）。

    包落在该对象所属**批次的归档区**下：
        ``_archive/{批次键}/_exited/{归属类型}-{归属 id}.tar.gz``

    **不封存批次** —— 批次封存会让该批次不再接受新上传（§4.4），
    而对象退场是日常操作，不能因此挡住整批上传。
    """
    tenant_root = _tenant_root(tenant_slug)
    grouped = {}
    for item in files:
        grouped.setdefault(batch_key_of_path(item.storage_path), []).append(item)

    packages = []
    for batch_key, batch_files in grouped.items():
        # 已经进过归档包的 ⇒ 不重复处理（幂等）
        pending = [
            item
            for item in batch_files
            if not ArchivePackageIndex.objects.filter(file=item).exists()
        ]
        if not pending:
            continue

        package_rel = (
            f"{ARCHIVE_ROOT}/{batch_key}/_exited/"
            f"{owner_business_type}-{owner_business_id}.tar.gz"
        )
        package_abs = os.path.join(tenant_root, *package_rel.split("/"))
        os.makedirs(os.path.dirname(package_abs), exist_ok=True)
        # 包已存在 ⇒ 另起一个（覆盖会丢数据）
        suffix = 1
        while os.path.exists(package_abs):
            package_rel = (
                f"{ARCHIVE_ROOT}/{batch_key}/_exited/"
                f"{owner_business_type}-{owner_business_id}-{suffix}.tar.gz"
            )
            package_abs = os.path.join(tenant_root, *package_rel.split("/"))
            suffix += 1

        members = []
        seen = set()
        for item in pending:
            if item.storage_path in seen:
                continue
            seen.add(item.storage_path)
            abs_path = os.path.join(tenant_root, *item.storage_path.split("/"))
            if os.path.exists(abs_path):
                members.append((abs_path, item.storage_path))

        total_size = 0
        tmp_abs = package_abs + ".tmp"
        with tarfile.open(tmp_abs, "w:gz") as tar:
            for abs_path, rel_path in members:
                tar.add(abs_path, arcname=rel_path)
                total_size += os.path.getsize(abs_path)
        os.replace(tmp_abs, package_abs)

        # 活跃区字节移除（已进归档包）
        for abs_path, _rel_path in members:
            try:
                os.remove(abs_path)
            except OSError:
                pass

        member_paths = {rel_path for _abs_path, rel_path in members}
        for item in pending:
            if item.storage_path in member_paths:
                ArchivePackageIndex.objects.create(
                    file=item,
                    package_path=package_rel,
                    member_path=item.storage_path,
                )

        packages.append(
            {
                "batch_key": batch_key,
                "package_path": package_rel,
                "file_count": len(pending),
                "total_size": total_size,
            }
        )
    return packages


# ============================================================
# 磁盘校准（du 口径，顺带暴露孤儿文件）
# ============================================================


def calibrate_usage(company_id, tenant_slug=None) -> dict:
    """磁盘校准：DB 累加 vs 磁盘实际。

    顺带暴露**孤儿文件**（磁盘上有、DB 里没有）与**字节丢失**（DB 有、磁盘没有）
    ⇒ 补上设计文档 §七 落差 #12。
    """
    tenant_slug = tenant_slug or _tenant_slug_of(company_id)
    tenant_root = _tenant_root(tenant_slug)

    known = set(
        File.all_objects.filter(company_id=company_id).values_list(
            "storage_path", flat=True
        )
    )
    archived_ids = set(
        ArchivePackageIndex.objects.filter(file__company_id=company_id).values_list(
            "file_id", flat=True
        )
    )
    archived_paths = set(
        File.all_objects.filter(id__in=archived_ids).values_list(
            "storage_path", flat=True
        )
    )

    disk_total = 0
    orphans = []
    for dir_path, dir_names, file_names in os.walk(tenant_root):
        # 归档区与临时目录不计入活跃用量
        dir_names[:] = [name for name in dir_names if name not in (ARCHIVE_ROOT, "temp")]
        rel_dir = os.path.relpath(dir_path, tenant_root).replace("\\", "/")
        if rel_dir == ".":
            rel_dir = ""
        for name in file_names:
            rel_path = f"{rel_dir}/{name}" if rel_dir else name
            abs_path = os.path.join(dir_path, name)
            try:
                disk_total += os.path.getsize(abs_path)
            except OSError:
                continue
            if rel_path not in known:
                orphans.append(rel_path)

    missing = []
    for path in known - archived_paths:
        abs_path = os.path.join(tenant_root, *path.split("/"))
        if not os.path.exists(abs_path):
            missing.append(path)

    return {
        "company_id": company_id,
        "disk_total": disk_total,
        "orphan_count": len(orphans),
        "orphans": sorted(orphans)[:100],
        "missing_count": len(missing),
        "missing": sorted(missing)[:100],
    }