# -*- coding: utf-8 -*-
r"""归档子域（filecenter/space）· 护栏用例。

背景：归档 = 移走整棵批次子树 + 打包 + 建索引 + 记台账（设计文档 §4.1）。

口径（逐条钉住）：
1. 归档一个批次 ⇒ 活跃区该子树消失、归档包生成、索引行数 = 被归档文件数、台账有记录
2. 归档后单文件**仍可下载**（从包内提取，校验 md5 一致）⇒ 归档 ≠ 不可用
3. 重复触发同一批次归档 ⇒ **幂等**（不产生第二个包）
4. 归档后上传同批次文件 ⇒ **被拒绝**（期次封存 §4.4）
5. 清理：同 storage_path 一组记录**整组走**，不出现坏链（§4.6）
6. 删除三档 + 保留期正交（§4.5）：archive_only 拒绝 / delete_soft 软删 / delete_hard 立即清
7. 存量旧布局也能归档（按 storage_path 实际前缀分组，不硬编码目录模板）

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_filecenter_archive.py -q
"""
import hashlib
import os
from datetime import datetime, timedelta

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from extensions.exceptions import BizException  # noqa: E402
from filecenter.models import (  # noqa: E402
    ArchiveBatchLedger,
    ArchivePackageIndex,
    DeletionPolicy,
    File,
)
from filecenter.services import file_service  # noqa: E402
from filecenter.space import services as space_service  # noqa: E402
from filecenter.utils import build_batch_key  # noqa: E402
from identity.models import Company, User  # noqa: E402

# 本文件所有用例都要真库
pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 测试数据
# ---------------------------------------------------------------------------


def _make_tenant(name="归档测试租户"):
    """建一个租户 + 一个租户内用户。"""
    company = Company.objects.create(name=name)
    user = User.objects.create(
        username=f"u_{company.id}",
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="归档测试",
    )
    return company, user


def _upload(user, company, filename="note.txt", content=b"hello file domain", **owner):
    """走单文件上传（service 层入口）。"""
    owner.setdefault("business_id", 7)
    owner.setdefault("business_type", "mold")
    owner.setdefault("usage_type", "process")
    uploaded = SimpleUploadedFile(filename, content, content_type="text/plain")
    return file_service._handle_single_file_upload(
        tenant_slug=company.tenant_slug,
        user=user,
        file=uploaded,
        filename=filename,
        **owner,
    )


def _abs_path(tmp_path, company, storage_path):
    return os.path.join(str(tmp_path), company.tenant_slug, *storage_path.split("/"))


def _packages(archive_dir):
    """归档区里的包文件列表。"""
    if not os.path.isdir(archive_dir):
        return []
    return sorted(name for name in os.listdir(archive_dir) if name.endswith(".tar.gz"))


# ---------------------------------------------------------------------------
# 1. 归档：五步
# ---------------------------------------------------------------------------


def test_archive_batch_moves_subtree_and_writes_ledger(settings, tmp_path):
    """归档一个批次：活跃区子树消失、归档包生成、索引行数 = 文件数、台账有记录。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    created = _upload(user, company, filename="a.txt", content=b"alpha bytes")
    record = File.objects.get(uuid=created["uuid"])
    batch_key = build_batch_key(record.created_at)

    # 归档前：字节在活跃区
    assert os.path.exists(_abs_path(tmp_path, company, record.storage_path))

    result = space_service.archive_batch(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        batch_key=batch_key,
    )

    # 归档后：活跃区子树消失
    assert not os.path.exists(_abs_path(tmp_path, company, record.storage_path))
    assert not os.path.isdir(
        os.path.join(str(tmp_path), company.tenant_slug, batch_key)
    )

    # 归档包生成
    archive_dir = os.path.join(
        str(tmp_path), company.tenant_slug, "_archive", batch_key
    )
    assert _packages(archive_dir) == [f"{batch_key}.tar.gz"]

    # 索引行数 = 被归档文件数
    index_rows = list(ArchivePackageIndex.objects.filter(file=record))
    assert len(index_rows) == 1
    assert index_rows[0].member_path == record.storage_path
    assert index_rows[0].package_path == f"_archive/{batch_key}/{batch_key}.tar.gz"

    # 台账有记录
    ledger = ArchiveBatchLedger.objects.get(
        company_id=company.id, batch_key=batch_key
    )
    assert ledger.status == "done"
    assert ledger.file_count == 1
    assert result["file_count"] == 1
    assert result["idempotent"] is False


def test_archive_batch_indexes_every_file(settings, tmp_path):
    """一个批次多个文件 ⇒ 索引行数 = 被归档文件数。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    _upload(user, company, filename="a.txt", content=b"alpha")
    _upload(user, company, filename="b.txt", content=b"beta")
    records = list(File.objects.filter(company_id=company.id))
    batch_key = build_batch_key(records[0].created_at)

    result = space_service.archive_batch(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        batch_key=batch_key,
    )

    assert result["file_count"] == 2
    assert ArchivePackageIndex.objects.filter(
        file__in=records
    ).count() == 2


def test_archive_batch_keeps_archived_file_listed(settings, tmp_path):
    """归档 ≠ 不可用：文件仍在列表里，只是标注为「已归档」。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    created = _upload(user, company, content=b"alpha")
    record = File.objects.get(uuid=created["uuid"])
    batch_key = build_batch_key(record.created_at)
    space_service.archive_batch(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        batch_key=batch_key,
    )

    listed = file_service.get_file_list_by_business(
        company_id=company.id,
        business_id=7,
        business_type="mold",
        usage_type="process",
    )
    assert len(listed["files"]) == 1
    assert listed["files"][0]["is_archived"] is True


# ---------------------------------------------------------------------------
# 2. 归档后仍可下载（从包里按成员提取）
# ---------------------------------------------------------------------------


def test_archived_file_is_still_downloadable(settings, tmp_path):
    """归档后单文件仍可下载，字节与 md5 一致。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    content = b"download me after archive"
    created = _upload(user, company, filename="d.txt", content=content)
    record = File.objects.get(uuid=created["uuid"])
    batch_key = build_batch_key(record.created_at)
    space_service.archive_batch(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        batch_key=batch_key,
    )

    response = file_service.download_file(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        uuid=str(record.uuid),
        dispose_type="attachment",
    )
    assert response is not None
    payload = b"".join(response.streaming_content)
    assert payload == content
    assert hashlib.md5(payload).hexdigest() == record.md5


def test_retrieve_file_extracts_member(settings, tmp_path):
    """取回：从归档包里按成员提取（不全解）。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    content = b"retrieve me"
    created = _upload(user, company, filename="r.txt", content=content)
    record = File.objects.get(uuid=created["uuid"])
    batch_key = build_batch_key(record.created_at)
    space_service.archive_batch(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        batch_key=batch_key,
    )

    path = space_service.retrieve_file(record, company.tenant_slug)
    assert os.path.exists(path)
    with open(path, "rb") as handle:
        assert handle.read() == content
    # 提取物不回批次子树（否则批次目录"复活"，封存完整性被破坏）
    assert batch_key not in path.replace("\\", "/").split("/")


# ---------------------------------------------------------------------------
# 3. 幂等
# ---------------------------------------------------------------------------


def test_archive_batch_is_idempotent(settings, tmp_path):
    """重复触发同一批次归档 ⇒ 不产生第二个包。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    _upload(user, company, content=b"alpha")
    record = File.objects.filter(company_id=company.id).first()
    batch_key = build_batch_key(record.created_at)

    first = space_service.archive_batch(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        batch_key=batch_key,
    )
    second = space_service.archive_batch(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        batch_key=batch_key,
    )

    assert first["idempotent"] is False
    assert second["idempotent"] is True
    assert second["file_count"] == first["file_count"]

    archive_dir = os.path.join(
        str(tmp_path), company.tenant_slug, "_archive", batch_key
    )
    assert len(_packages(archive_dir)) == 1
    assert ArchiveBatchLedger.objects.filter(
        company_id=company.id, batch_key=batch_key
    ).count() == 1


# ---------------------------------------------------------------------------
# 4. 期次封存
# ---------------------------------------------------------------------------


def test_upload_to_archived_batch_is_rejected(settings, tmp_path):
    """批次归档后 ⇒ 拒绝同批次新上传。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    _upload(user, company, content=b"alpha")
    record = File.objects.filter(company_id=company.id).first()
    batch_key = build_batch_key(record.created_at)
    space_service.archive_batch(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        batch_key=batch_key,
    )

    with pytest.raises(BizException) as exc:
        _upload(user, company, filename="late.txt", content=b"too late")
    assert "封存" in exc.value.detail_message


# ---------------------------------------------------------------------------
# 5. 清理（判据：同 storage_path 还有没有活跃记录）
# ---------------------------------------------------------------------------


def _twin_record(company, record):
    """造一条同 storage_path 的软删记录（保留期已到）。"""
    return File.objects.create(
        company_id=company.id,
        filename=record.filename,
        mime_type=record.mime_type,
        size=record.size,
        md5=record.md5,
        storage_path=record.storage_path,
        owner_business_type=record.owner_business_type,
        owner_business_id=record.owner_business_id,
        usage_type=record.usage_type,
        is_deleted=True,
        deleted_at=datetime.now() - timedelta(days=10),
        purge_at=datetime.now() - timedelta(days=1),
    )


def test_purge_skips_path_with_active_record(settings, tmp_path):
    """同 storage_path 还有活跃记录 ⇒ 字节不能清（否则坏链）。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    _upload(user, company, content=b"purge bytes")
    record = File.objects.filter(company_id=company.id).first()
    _twin_record(company, record)

    result = space_service.purge_expired(
        company_id=company.id, tenant_slug=company.tenant_slug
    )

    assert record.storage_path in result["skipped"]
    assert File.all_objects.filter(storage_path=record.storage_path).count() == 2
    assert os.path.exists(_abs_path(tmp_path, company, record.storage_path))


def test_purge_removes_whole_group(settings, tmp_path):
    """没有活跃记录 ⇒ 同 storage_path 一组记录整组走。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    _upload(user, company, content=b"purge bytes")
    record = File.objects.filter(company_id=company.id).first()
    _twin_record(company, record)
    # 活跃那条也软删并到期
    File.all_objects.filter(id=record.id).update(
        is_deleted=True,
        deleted_at=datetime.now() - timedelta(days=10),
        purge_at=datetime.now() - timedelta(days=1),
    )

    result = space_service.purge_expired(
        company_id=company.id, tenant_slug=company.tenant_slug
    )

    assert record.storage_path in result["removed"]
    assert File.all_objects.filter(storage_path=record.storage_path).count() == 0
    assert not os.path.exists(_abs_path(tmp_path, company, record.storage_path))


# ---------------------------------------------------------------------------
# 6. 删除三档 + 保留期正交
# ---------------------------------------------------------------------------


def test_delete_rejected_under_archive_only(settings, tmp_path):
    """默认档位是「仅归档」⇒ 拒绝删除。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    created = _upload(user, company, content=b"alpha")
    record = File.objects.get(uuid=created["uuid"])

    with pytest.raises(BizException) as exc:
        file_service.delete_file(
            uuid=str(record.uuid), company_id=company.id, user_id=user.id
        )
    assert "仅归档" in exc.value.detail_message
    assert File.objects.filter(uuid=record.uuid).count() == 1


def test_delete_soft_marks_purge_at(settings, tmp_path):
    """delete_soft ⇒ 软删 + 算 purge_at。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    created = _upload(user, company, content=b"alpha")
    record = File.objects.get(uuid=created["uuid"])
    DeletionPolicy.objects.create(
        company_id=company.id, allow_mode="delete_soft", min_retention_days=0
    )

    result = file_service.delete_file(
        uuid=str(record.uuid), company_id=company.id, user_id=user.id
    )

    record.refresh_from_db()
    assert record.is_deleted is True
    assert record.purge_at is not None
    assert result["allow_mode"] == "delete_soft"
    # 字节还在（保留期 0 ⇒ 到期才清，清理由 purge 触发）
    assert os.path.exists(_abs_path(tmp_path, company, record.storage_path))


def test_delete_hard_purges_bytes_immediately(settings, tmp_path):
    """delete_hard + 保留期 0 ⇒ 立即清字节。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    created = _upload(user, company, content=b"alpha")
    record = File.objects.get(uuid=created["uuid"])
    DeletionPolicy.objects.create(
        company_id=company.id, allow_mode="delete_hard", min_retention_days=0
    )

    file_service.delete_file(
        uuid=str(record.uuid), company_id=company.id, user_id=user.id
    )

    assert File.all_objects.filter(uuid=record.uuid).count() == 0
    assert not os.path.exists(_abs_path(tmp_path, company, record.storage_path))


def test_retention_is_orthogonal_to_mode(settings, tmp_path):
    """保留期与档位正交：purge_at = max(删除时刻, 创建时刻 + 保留天数)。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    created = _upload(user, company, content=b"alpha")
    record = File.objects.get(uuid=created["uuid"])
    DeletionPolicy.objects.create(
        company_id=company.id, allow_mode="delete_soft", min_retention_days=30
    )

    file_service.delete_file(
        uuid=str(record.uuid), company_id=company.id, user_id=user.id
    )

    record.refresh_from_db()
    expected = record.created_at + timedelta(days=30)
    assert abs((record.purge_at - expected).total_seconds()) < 5


# ---------------------------------------------------------------------------
# 7. 存量旧布局也能归档（按实际前缀分组）
# ---------------------------------------------------------------------------


def test_legacy_layout_batch_can_be_archived(settings, tmp_path):
    """旧布局（mold_files/{年}/{月}/…）也能被归档。"""
    settings.STORE_PATH = str(tmp_path)
    company, _user = _make_tenant()

    legacy_rel = "mold_files/2026/04/MOLD-001/legacy.txt"
    abs_path = _abs_path(tmp_path, company, legacy_rel)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, "wb") as handle:
        handle.write(b"legacy bytes")

    record = File.objects.create(
        company_id=company.id,
        filename="legacy.txt",
        mime_type="text/plain",
        size=12,
        md5="a" * 32,
        storage_path=legacy_rel,
        owner_business_type="mold",
        owner_business_id=1,
        usage_type="mold",
    )

    result = space_service.archive_batch(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        batch_key="2026-04",
    )

    assert result["file_count"] == 1
    assert not os.path.exists(abs_path)
    assert ArchivePackageIndex.objects.filter(file=record).count() == 1


# ---------------------------------------------------------------------------
# 8. 台账 / 用量
# ---------------------------------------------------------------------------


def test_batch_ledger_listing(settings, tmp_path):
    """台账列表能查到归档记录。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    _upload(user, company, content=b"alpha")
    record = File.objects.filter(company_id=company.id).first()
    batch_key = build_batch_key(record.created_at)
    space_service.archive_batch(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        batch_key=batch_key,
    )

    listing = space_service.list_batches(company_id=company.id)
    assert len(listing["batches"]) == 1
    assert listing["batches"][0]["batch_key"] == batch_key
    assert listing["batches"][0]["status"] == "done"


def test_usage_stats_group_by_batch(settings, tmp_path):
    """用量统计：文件数 / 总字节 / 按批次分布。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    _upload(user, company, filename="a.txt", content=b"alpha")
    _upload(user, company, filename="b.txt", content=b"beta beta")

    usage = space_service.get_usage(company_id=company.id)
    assert usage["file_count"] == 2
    assert usage["total_size"] == len(b"alpha") + len(b"beta beta")
    assert usage["batch_count"] == 1
    assert usage["batches"][0]["file_count"] == 2


def test_archive_rejects_invalid_batch_key(settings, tmp_path):
    """非法批次键 ⇒ 拒绝，不做目录穿越。"""
    settings.STORE_PATH = str(tmp_path)
    company, _user = _make_tenant()

    with pytest.raises(BizException):
        space_service.archive_batch(
            company_id=company.id,
            tenant_slug=company.tenant_slug,
            batch_key="../etc",
        )