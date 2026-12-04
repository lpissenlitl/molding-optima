# -*- coding: utf-8 -*-
r"""对象退场回调 + 配额 · 护栏用例。

背景（设计文档 §4.8 / §4.9）：

1. **对象退场 ⇒ 走租户删除策略**
   - ``archive_only``（默认）⇒ 随对象归档：字节进归档包，DB 留索引，仍可取回
   - ``delete_soft`` ⇒ 级联软删 + 按保留期清字节
   - ``delete_hard`` ⇒ 级联软删 + 到期即清
   - **豁免种类**（UsageKind.archive_exempt=True）⇒ 保留为历史（字节留存、可下载、默认列表不展示）
   - 回调失败**不阻断**主数据软删
2. **配额三维度**：单租户总容量 / 单租户文件数 / 单归属文件数
   - 未分配 = 无限制
   - 超限 = **软拒 + 引导归档**（仍允许上传，只给提示）

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_filecenter_owner_exit_quota.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from filecenter.models import (  # noqa: E402
    ArchivePackageIndex,
    DeletionPolicy,
    File,
    UsageKind,
)
from filecenter.services import file_service  # noqa: E402
from filecenter.space import services as space_service  # noqa: E402
from identity.models import Company, User  # noqa: E402
from identity.services import company_service  # noqa: E402
from masterdata.models import Mold  # noqa: E402
from masterdata.services import mold_service  # noqa: E402

# 本文件所有用例都要真库
pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 测试数据
# ---------------------------------------------------------------------------


def _make_tenant(name="退场测试租户"):
    company = Company.objects.create(name=name)
    user = User.objects.create(
        username=f"u_{company.id}",
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="退场测试",
    )
    return company, user


def _make_mold(company, mold_no="MOLD-001"):
    return Mold.objects.create(company_id=company.id, mold_no=mold_no)


def _upload(user, company, filename="note.txt", content=b"hello file domain", **owner):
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


def _make_exempt_kind(code="exempt_demo"):
    """登记一个豁免种类（退场时豁免清理）。"""
    return UsageKind.objects.create(
        code=code,
        label="豁免示例",
        dir_template="{owner_id}",
        allowed_owner_types="mold",
        archive_exempt=True,
        enabled=True,
        order=50,
    )


# ---------------------------------------------------------------------------
# 1. 对象退场 ⇒ 走租户删除策略
# ---------------------------------------------------------------------------


def test_owner_exit_archives_files_under_archive_only(settings, tmp_path):
    """默认档位 archive_only ⇒ 字节进归档包、DB 留索引、仍可取回。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    mold = _make_mold(company)

    created = _upload(
        user,
        company,
        filename="mold.txt",
        content=b"mold attachment",
        business_type="mold",
        business_id=mold.id,
        usage_type="mold",
    )
    record = File.objects.get(uuid=created["uuid"])
    abs_path = _abs_path(tmp_path, company, record.storage_path)
    assert os.path.exists(abs_path)

    mold_service.delete_mold(company_id=company.id, mold_id=mold.id)

    record.refresh_from_db()
    # 字节已进归档包（活跃区不再有）
    assert not os.path.exists(abs_path)
    assert ArchivePackageIndex.objects.filter(file=record).count() == 1

    # 仍可取回（归档 ≠ 不可用）
    extracted = space_service.retrieve_file(record, company.tenant_slug)
    assert os.path.exists(extracted)
    with open(extracted, "rb") as handle:
        assert handle.read() == b"mold attachment"

    # 默认列表不展示（归属对象已退场）
    assert file_service.get_file_list_by_business(
        company_id=company.id,
        business_id=mold.id,
        business_type="mold",
        usage_type="mold",
    )["files"] == []
    # 显式要历史才带上
    assert len(
        file_service.get_file_list_by_business(
            company_id=company.id,
            business_id=mold.id,
            business_type="mold",
            usage_type="mold",
            include_history=True,
        )["files"]
    ) == 1


def test_owner_exit_cascades_soft_delete(settings, tmp_path):
    """delete_soft ⇒ 级联软删 + 算 purge_at。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    mold = _make_mold(company)
    DeletionPolicy.objects.create(
        company_id=company.id, allow_mode="delete_soft", min_retention_days=0
    )

    created = _upload(
        user,
        company,
        content=b"mold attachment",
        business_type="mold",
        business_id=mold.id,
        usage_type="mold",
    )
    record = File.objects.get(uuid=created["uuid"])

    mold_service.delete_mold(company_id=company.id, mold_id=mold.id)

    record.refresh_from_db()
    assert record.is_deleted is True
    assert record.purge_at is not None
    # 字节还在（保留期 0 ⇒ 到期清，由清理流程触发）
    assert os.path.exists(_abs_path(tmp_path, company, record.storage_path))


def test_owner_exit_cascades_hard_delete(settings, tmp_path):
    """delete_hard + 保留期 0 ⇒ 级联软删并立即清字节。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    mold = _make_mold(company)
    DeletionPolicy.objects.create(
        company_id=company.id, allow_mode="delete_hard", min_retention_days=0
    )

    created = _upload(
        user,
        company,
        content=b"mold attachment",
        business_type="mold",
        business_id=mold.id,
        usage_type="mold",
    )
    record = File.objects.get(uuid=created["uuid"])

    mold_service.delete_mold(company_id=company.id, mold_id=mold.id)

    assert File.all_objects.filter(uuid=record.uuid).count() == 0
    assert not os.path.exists(_abs_path(tmp_path, company, record.storage_path))


def test_exempt_kind_is_kept_as_history(settings, tmp_path):
    """豁免种类 ⇒ 保留为历史：字节留存、可下载、默认列表不展示。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    _make_exempt_kind()

    created = _upload(user, company, content=b"history bytes", usage_type="exempt_demo")
    record = File.objects.get(uuid=created["uuid"])

    space_service.handle_owner_exit(
        company_id=company.id, owner_business_type="mold", owner_business_id=7
    )

    record.refresh_from_db()
    assert record.is_historical is True
    assert record.is_deleted is False
    # 字节留存
    assert os.path.exists(_abs_path(tmp_path, company, record.storage_path))
    # 可下载
    response = file_service.download_file(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        uuid=str(record.uuid),
        dispose_type="attachment",
    )
    assert response is not None
    # 默认列表不展示
    assert file_service.get_file_list_by_business(
        company_id=company.id,
        business_id=7,
        business_type="mold",
        usage_type="exempt_demo",
    )["files"] == []


def test_owner_exit_callback_failure_does_not_break_masterdata(monkeypatch):
    """回调失败**不阻断**主数据软删（降级策略）。"""
    company, _user = _make_tenant()
    mold = _make_mold(company)

    def boom(**_kwargs):
        raise RuntimeError("回调炸了")

    monkeypatch.setattr(space_service, "handle_owner_exit", boom)

    result = space_service.notify_owner_exit(
        company_id=company.id, owner_business_type="mold", owner_business_id=mold.id
    )
    assert result["ok"] is False

    # 主数据软删照常完成
    mold_service.delete_mold(company_id=company.id, mold_id=mold.id)
    mold.refresh_from_db()
    assert mold.is_deleted is True


# ---------------------------------------------------------------------------
# 2. 配额三维度
# ---------------------------------------------------------------------------


def test_no_quota_means_no_warning(settings, tmp_path):
    """未分配 = 无限制 ⇒ 不给提示。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    result = _upload(user, company, content=b"alpha")
    assert "quota_warning" not in result


def test_storage_quota_warns_but_does_not_block(settings, tmp_path):
    """总容量超限 ⇒ 提示但不拒绝。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    Company.objects.filter(id=company.id).update(storage_quota_bytes=5)

    result = _upload(user, company, content=b"0123456789")

    assert "quota_warning" in result
    assert "配额" in result["quota_warning"]
    # 仍然允许上传
    assert File.objects.filter(company_id=company.id).count() == 1


def test_file_count_quota_warns_on_exceed(settings, tmp_path):
    """文件数超限 ⇒ 提示但不拒绝。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    Company.objects.filter(id=company.id).update(file_count_quota=1)

    first = _upload(user, company, filename="a.txt", content=b"alpha")
    second = _upload(user, company, filename="b.txt", content=b"beta")

    assert "quota_warning" not in first
    assert "quota_warning" in second
    assert File.objects.filter(company_id=company.id).count() == 2


def test_owner_file_count_quota_warns_on_exceed(settings, tmp_path):
    """单归属文件数超限 ⇒ 提示但不拒绝。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    Company.objects.filter(id=company.id).update(owner_file_count_quota=1)

    first = _upload(user, company, filename="a.txt", content=b"alpha")
    second = _upload(user, company, filename="b.txt", content=b"beta")

    assert "quota_warning" not in first
    assert "quota_warning" in second
    # 别的归属不受影响
    other = _upload(user, company, filename="c.txt", content=b"gamma", business_id=8)
    assert "quota_warning" not in other


def test_quota_suggests_archiving_batch(settings, tmp_path):
    """超限提示引导归档（建议先归档哪个批次）。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    Company.objects.filter(id=company.id).update(file_count_quota=1)

    _upload(user, company, filename="a.txt", content=b"alpha")
    second = _upload(user, company, filename="b.txt", content=b"beta")

    assert "建议先归档" in second["quota_warning"]


def test_company_quota_admin_roundtrip():
    """管理员分配配额（未分配 = 无限制；置空 = 取消限制）。"""
    company = Company.objects.create(name="配额租户")

    assert company_service.get_company_quota(company.id) == {
        "company_id": company.id,
        "storage_quota_bytes": None,
        "file_count_quota": None,
        "owner_file_count_quota": None,
    }

    company_service.update_company_quota(
        company.id, storage_quota_bytes=100, file_count_quota=10
    )
    quota = company_service.get_company_quota(company.id)
    assert quota["storage_quota_bytes"] == 100
    assert quota["file_count_quota"] == 10
    assert quota["owner_file_count_quota"] is None


# ---------------------------------------------------------------------------
# 3. 用量统计与磁盘校准
# ---------------------------------------------------------------------------


def test_calibration_exposes_orphan_files(settings, tmp_path):
    """磁盘校准 ⇒ 暴露孤儿文件（磁盘有、DB 没有）。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    _upload(user, company, content=b"alpha")

    orphan_rel = "2026-04/process/999/" + ("0" * 32) + ".txt"
    orphan_abs = _abs_path(tmp_path, company, orphan_rel)
    os.makedirs(os.path.dirname(orphan_abs), exist_ok=True)
    with open(orphan_abs, "wb") as handle:
        handle.write(b"orphan bytes")

    result = space_service.calibrate_usage(
        company_id=company.id, tenant_slug=company.tenant_slug
    )
    assert result["orphan_count"] == 1
    assert orphan_rel in result["orphans"]
    assert result["missing_count"] == 0
    assert result["disk_total"] >= len(b"alpha") + len(b"orphan bytes")