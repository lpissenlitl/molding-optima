# -*- coding: utf-8 -*-
r"""文件路径层 · 护栏用例。

背景：路径层从「硬编码 if/elif 分支」改成「数据驱动」：
    {tenant_slug}/{批次键}/{usage_type}/{归属}/{md5}.{ext}

口径（逐条钉住）：
1. 批次键只有一个真相源 —— build_batch_key
   - 默认粒度 month ⇒ "2026-04"；quarter ⇒ "2026-Q2"；year ⇒ "2026"
   - 租户归档策略优先于系统级兜底
   - 批次键取**上传时刻**，不是模具创建期
2. 目录规则来自 UsageKind：归属层由 dir_template 渲染
   - mold    ⇒ {owner_no} ⇒ 模具编号（MOLD-001）
   - process ⇒ {owner_id} ⇒ 归属业务 id
3. 批内去重：同归属 + 同批次 + 同 md5 重复上传 ⇒ 合并为一条
4. 目录穿越：归属目录名里的特殊字符被清洗，不得越出租户目录
5. 存量文件不动：storage_path 保持原样，下载照常

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_filecenter_storage_path.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from datetime import datetime  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from extensions.exceptions import BizException  # noqa: E402
from filecenter.models import ArchivePolicy, DeletionPolicy, File, UsageKind  # noqa: E402
from filecenter.services import file_service  # noqa: E402
from filecenter.utils import (  # noqa: E402
    build_batch_key,
    build_mold_dir,
    build_storage_path,
    render_owner_dir,
)
from identity.models import Company, User  # noqa: E402
from masterdata.models import Mold  # noqa: E402

# 本文件所有用例都要真库
pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 测试数据
# ---------------------------------------------------------------------------


def _make_tenant(name="路径测试租户"):
    company = Company.objects.create(name=name)
    user = User.objects.create(
        username=f"u_{company.id}",
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="路径测试",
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


# ---------------------------------------------------------------------------
# 1. 批次键（唯一真相源）
# ---------------------------------------------------------------------------


def test_batch_key_by_granularity():
    """粒度决定批次键的形态。"""
    moment = datetime(2026, 4, 15, 10, 30)
    assert build_batch_key(moment, granularity="month") == "2026-04"
    assert build_batch_key(moment, granularity="quarter") == "2026-Q2"
    assert build_batch_key(moment, granularity="year") == "2026"


def test_batch_key_rejects_unknown_granularity():
    with pytest.raises(BizException):
        build_batch_key(datetime(2026, 4, 15), granularity="decade")


def test_batch_key_falls_back_to_system_default():
    """没配租户策略 ⇒ 用系统级兜底。"""
    assert build_batch_key(datetime(2026, 4, 15)) == "2026-04"


def test_batch_key_prefers_tenant_policy():
    """租户归档策略优先于系统级兜底。"""
    company, _user = _make_tenant()
    ArchivePolicy.objects.create(company_id=company.id, batch_granularity="year")

    assert build_batch_key(datetime(2026, 4, 15), company_id=company.id) == "2026"


# ---------------------------------------------------------------------------
# 2. 路径形态（数据驱动）
# ---------------------------------------------------------------------------


def test_storage_path_process_shape(settings, tmp_path):
    """process 种类 ⇒ {tenant}/{YYYY-MM}/process/{业务 id}/{md5}.{ext}。"""
    settings.STORE_PATH = str(tmp_path)
    company, _user = _make_tenant()

    abs_path, rel_path = build_storage_path(
        company.tenant_slug,
        "a" * 32,
        "pdf",
        42,
        "process",
        owner_business_type="mold",
        uploaded_at=datetime(2026, 4, 15),
    )

    assert rel_path == f"2026-04/process/42/{'a' * 32}.pdf"
    assert abs_path == os.path.join(str(tmp_path), company.tenant_slug, rel_path)
    assert os.path.isdir(os.path.dirname(abs_path))


def test_storage_path_mold_owner_is_mold_no(settings, tmp_path):
    """mold 种类 ⇒ 归属层渲染成模具编号。"""
    settings.STORE_PATH = str(tmp_path)
    company, _user = _make_tenant()
    mold = _make_mold(company, mold_no="MOLD-001")

    _abs_path, rel_path = build_storage_path(
        company.tenant_slug,
        "b" * 32,
        "pdf",
        mold.id,
        "mold",
        owner_business_type="mold",
        uploaded_at=datetime(2026, 4, 15),
    )

    assert rel_path == f"2026-04/mold/MOLD-001/{'b' * 32}.pdf"


def test_storage_path_batch_key_uses_upload_time_not_mold_created_at(settings, tmp_path):
    """批次键取上传时刻，不是模具创建期。"""
    settings.STORE_PATH = str(tmp_path)
    company, _user = _make_tenant()
    mold = _make_mold(company, mold_no="MOLD-002")
    # 模具创建于 2020 年，上传发生在 2026 年 4 月
    Mold.objects.filter(id=mold.id).update(created_at=datetime(2020, 1, 1))

    _abs_path, rel_path = build_storage_path(
        company.tenant_slug,
        "c" * 32,
        "pdf",
        mold.id,
        "mold",
        owner_business_type="mold",
        uploaded_at=datetime(2026, 4, 15),
    )

    assert rel_path.startswith("2026-04/")


def test_storage_path_rejects_unregistered_usage_type(settings, tmp_path):
    """业务种类必须已登记且启用（受控枚举）。"""
    settings.STORE_PATH = str(tmp_path)
    company, _user = _make_tenant()

    with pytest.raises(BizException):
        build_storage_path(company.tenant_slug, "d" * 32, "pdf", 1, "no_such_kind")

    with pytest.raises(BizException):
        build_storage_path(company.tenant_slug, "d" * 32, "pdf", 1, "unknown")


def test_storage_path_blocks_directory_traversal(settings, tmp_path):
    """归属目录名里的穿越字符被清洗，不得越出租户目录。"""
    settings.STORE_PATH = str(tmp_path)
    company, _user = _make_tenant()

    _abs_path, rel_path = build_storage_path(
        company.tenant_slug,
        "e" * 32,
        "pdf",
        "../../etc",
        "process",
        owner_business_type="mold",
        uploaded_at=datetime(2026, 4, 15),
    )

    assert ".." not in rel_path.split("/")
    assert rel_path.startswith("2026-04/process/")


def test_render_owner_dir_rejects_unknown_placeholder():
    """模板占位符不认识 ⇒ 报错，不猜。"""
    with pytest.raises(BizException):
        render_owner_dir("{no_such_placeholder}", "process", 1)


# ---------------------------------------------------------------------------
# 3. 批内去重
# ---------------------------------------------------------------------------


def test_duplicate_upload_merges_into_one_record(settings, tmp_path):
    """同归属 + 同批次 + 同 md5 重复上传 ⇒ 合并为一条。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    first = _upload(user, company, filename="a.txt", content=b"same bytes")
    second = _upload(user, company, filename="a.txt", content=b"same bytes")

    assert first["uuid"] == second["uuid"]
    assert File.objects.filter(company_id=company.id).count() == 1
    assert first["storage_path"] == second["storage_path"]


def test_different_owner_yields_different_record(settings, tmp_path):
    """归属不同 ⇒ 不同文件（去重只在同归属内）。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    first = _upload(user, company, business_id=7)
    second = _upload(user, company, business_id=8)

    assert first["uuid"] != second["uuid"]
    assert File.objects.filter(company_id=company.id).count() == 2


# ---------------------------------------------------------------------------
# 4. 全链路烟测
# ---------------------------------------------------------------------------


def test_upload_list_download_delete_chain(settings, tmp_path):
    """上传 → 列表 → 下载 → 删除 全链路跑通。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    created = _upload(user, company, filename="chain.txt", content=b"chain bytes")
    record = File.objects.get(uuid=created["uuid"])

    # 字节真的落在磁盘上
    abs_path = os.path.join(str(tmp_path), company.tenant_slug, record.storage_path)
    assert os.path.exists(abs_path)

    # 列表能查到
    listed = file_service.get_file_list_by_business(
        company_id=company.id,
        business_id=7,
        business_type="mold",
        usage_type="process",
    )
    assert [f["uuid"] for f in listed["files"]] == [record.uuid]

    # 下载能拿到
    response = file_service.download_file(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        uuid=str(record.uuid),
        dispose_type="attachment",
    )
    assert response is not None

    # 删除（软删）后列表不再有
    # 注：删除走租户删除策略（设计文档 §4.5），默认档位是「仅归档」⇒ 拒绝删除，
    #     这里显式给租户分配「可恢复删除」档位。
    DeletionPolicy.objects.create(
        company_id=company.id, allow_mode="delete_soft", min_retention_days=0
    )
    file_service.delete_file(
        uuid=str(record.uuid), company_id=company.id, user_id=user.id
    )
    listed = file_service.get_file_list_by_business(
        company_id=company.id,
        business_id=7,
        business_type="mold",
        usage_type="process",
    )
    assert listed["files"] == []


# ---------------------------------------------------------------------------
# 5. 存量文件不动
# ---------------------------------------------------------------------------


def test_legacy_file_download_still_works(settings, tmp_path):
    """存量文件的 storage_path 不动 ⇒ 下载照常。"""
    settings.STORE_PATH = str(tmp_path)
    company, _user = _make_tenant()

    legacy_rel = "mold_files/2026/04/MOLD-001/legacy.txt"
    abs_path = os.path.join(str(tmp_path), company.tenant_slug, legacy_rel)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, "wb") as f:
        f.write(b"legacy bytes")

    record = File.objects.create(
        company_id=company.id,
        filename="legacy.txt",
        mime_type="text/plain",
        size=12,
        md5="f" * 32,
        storage_path=legacy_rel,
        owner_business_type="mold",
        owner_business_id=1,
        usage_type="process",
    )

    response = file_service.download_file(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        uuid=str(record.uuid),
        dispose_type="attachment",
    )
    assert response is not None
    assert record.storage_path == legacy_rel  # 存量路径不动


def test_legacy_file_falls_back_to_old_layout(settings, tmp_path):
    """DB 里的路径找不到 ⇒ 回落旧布局再试一次。"""
    settings.STORE_PATH = str(tmp_path)
    company, _user = _make_tenant()
    mold = _make_mold(company, mold_no="MOLD-003")

    # 旧布局的字节位置（mold_files/{年}/{月}/{mold_no}/{md5}.{ext}）
    legacy_rel = f"{build_mold_dir(mold)}/{'1' * 32}.pdf"
    abs_path = os.path.join(str(tmp_path), company.tenant_slug, legacy_rel)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, "wb") as f:
        f.write(b"legacy bytes")

    # DB 里的路径指向新形态（字节还没迁过去）
    record = File.objects.create(
        company_id=company.id,
        filename="legacy.pdf",
        mime_type="application/pdf",
        size=12,
        md5="1" * 32,
        storage_path=f"2026-04/mold/MOLD-003/{'1' * 32}.pdf",
        owner_business_type="mold",
        owner_business_id=mold.id,
        usage_type="mold",
    )

    response = file_service.download_file(
        company_id=company.id,
        tenant_slug=company.tenant_slug,
        uuid=str(record.uuid),
        dispose_type="attachment",
    )
    assert response is not None
