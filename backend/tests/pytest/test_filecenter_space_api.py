# -*- coding: utf-8 -*-
r"""归档子域 · **HTTP 边界**护栏。

服务层用例（``test_filecenter_archive.py`` / ``test_filecenter_owner_exit_quota.py``）
钉的是**业务逻辑**；本文件钉的是**接口层**——那些「服务层全绿也发现不了」的接线错误：

1. **路由可达** —— ``include("filecenter.space.urls")`` 挂错 / 路径写错 ⇒ 404
2. **鉴权** —— 无 token 一律拒绝（业务错误 ⇒ 400 + 业务码，不是 500）
3. **跨租户不可达** —— 租户 B 取回租户 A 的文件 ⇒ 拒绝
4. **幂等** —— 重复触发归档不产生第二个包
5. **配额入口** —— 管理员读写租户配额（未分配 = 无限制）

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_filecenter_space_api.py -q
"""
import hashlib
import os
import secrets
from datetime import datetime, timedelta

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.test import Client  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from filecenter.models import ArchiveBatchLedger, ArchivePackageIndex, File  # noqa: E402
from filecenter.services import file_service  # noqa: E402
from identity.models import Company, Token, User  # noqa: E402

# 本文件所有用例都要真库
pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 测试数据
# ---------------------------------------------------------------------------


def _make_tenant(name="接口测试租户", is_admin=False):
    company = Company.objects.create(name=name)
    user = User.objects.create(
        username=f"u_{company.id}",
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="接口测试",
        is_superuser=is_admin,
    )
    return company, user


def _token(user) -> str:
    """签一个可用 token（与 ``Token.create`` 同一口径：raw token + sha256 落库）。"""
    raw = secrets.token_urlsafe(48)
    Token.objects.create(
        user=user,
        token=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        expires_at=datetime.now() + timedelta(hours=6),
    )
    return raw


def _client(user) -> Client:
    client = Client()
    client.defaults["HTTP_X_AUTH_TOKEN"] = _token(user)
    return client


def _upload(user, company, filename="api.txt", content=b"api bytes"):
    """走服务层落一个文件（不依赖 HTTP 上传接口）。"""
    uploaded = SimpleUploadedFile(filename, content, content_type="text/plain")
    return file_service._handle_single_file_upload(
        tenant_slug=company.tenant_slug,
        user=user,
        file=uploaded,
        filename=filename,
        business_id=7,
        business_type="mold",
        usage_type="process",
    )


def _batch_key_of(created: dict) -> str:
    """批次键 = storage_path 的第一层（路径层唯一真相源的产物）。"""
    record = File.objects.get(uuid=created["uuid"])
    return record.storage_path.split("/")[0]


# ---------------------------------------------------------------------------
# 1. 路由可达 + 鉴权
# ---------------------------------------------------------------------------


def test_space_endpoints_require_login(settings, tmp_path):
    """无 token ⇒ 一律 400（业务错误），不是 500，也不是"碰巧能过"。"""
    settings.STORE_PATH = str(tmp_path)
    client = Client()

    endpoints = [
        ("get", "/api/space/batches/"),
        ("get", "/api/space/usage/"),
        ("post", "/api/space/calibrate/"),
        ("post", "/api/space/batches/2026-04/archive/"),
        ("post", "/api/space/files/00000000-0000-0000-0000-000000000000/retrieve/"),
    ]
    for method, url in endpoints:
        response = getattr(client, method)(url)
        assert response.status_code == 400, f"{method.upper()} {url} ⇒ {response.status_code}"
        assert response.json()["status"] != 0


def test_space_endpoints_are_routed(settings, tmp_path):
    """带 token ⇒ 路由可达（404 就是 include 挂错 / 路径写错）。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    client = _client(user)

    for method, url in [
        ("get", "/api/space/batches/"),
        ("get", "/api/space/usage/"),
        ("post", "/api/space/calibrate/"),
        ("post", "/api/space/batches/2026-04/archive/"),
    ]:
        response = getattr(client, method)(url)
        assert response.status_code == 200, f"{method.upper()} {url} ⇒ {response.status_code}"
        assert response.json()["status"] == 0


# ---------------------------------------------------------------------------
# 2. 归档 / 台账 / 用量 / 取回
# ---------------------------------------------------------------------------


def test_archive_endpoint_archives_batch_and_is_idempotent(settings, tmp_path):
    """归档接口幂等：重复触发不产生第二个包，台账只一行。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    client = _client(user)

    created = _upload(user, company)
    batch_key = _batch_key_of(created)

    first = client.post(f"/api/space/batches/{batch_key}/archive/").json()["data"]
    assert first["status"] == "done"
    assert first["idempotent"] is False
    assert first["file_count"] == 1

    second = client.post(f"/api/space/batches/{batch_key}/archive/").json()["data"]
    assert second["idempotent"] is True
    assert second["package_path"] == first["package_path"]

    # 台账只一行、索引只一条
    assert ArchiveBatchLedger.objects.filter(
        company_id=company.id, batch_key=batch_key
    ).count() == 1
    assert ArchivePackageIndex.objects.count() == 1


def test_batch_list_endpoint_returns_ledger(settings, tmp_path):
    """台账接口能查到刚归档的批次。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    client = _client(user)

    created = _upload(user, company)
    batch_key = _batch_key_of(created)
    client.post(f"/api/space/batches/{batch_key}/archive/")

    batches = client.get("/api/space/batches/").json()["data"]["batches"]
    assert len(batches) == 1
    assert batches[0]["batch_key"] == batch_key
    assert batches[0]["status"] == "done"


def test_usage_endpoint_reports_totals(settings, tmp_path):
    """用量接口按租户口径统计（文件数 / 总字节 / 批次数）。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    client = _client(user)

    content = b"api bytes"
    _upload(user, company, content=content)

    usage = client.get("/api/space/usage/").json()["data"]
    assert usage["company_id"] == company.id
    assert usage["file_count"] == 1
    assert usage["total_size"] == len(content)
    assert usage["batch_count"] == 1


def test_retrieve_endpoint_extracts_from_package(settings, tmp_path):
    """归档后从包内取回（按成员提取，不全解）。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    client = _client(user)

    content = b"retrieve me"
    created = _upload(user, company, content=content)
    batch_key = _batch_key_of(created)
    client.post(f"/api/space/batches/{batch_key}/archive/")

    response = client.post(f"/api/space/files/{created['uuid']}/retrieve/")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["retrieved"] is True
    assert os.path.exists(data["path"])
    with open(data["path"], "rb") as handle:
        assert handle.read() == content


def test_calibrate_endpoint_reports_orphans(settings, tmp_path):
    """磁盘校准接口顺带暴露孤儿文件（磁盘有、DB 没有）。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    client = _client(user)

    _upload(user, company)

    orphan_rel = "2026-04/process/999/" + ("0" * 32) + ".txt"
    orphan_abs = os.path.join(str(tmp_path), company.tenant_slug, *orphan_rel.split("/"))
    os.makedirs(os.path.dirname(orphan_abs), exist_ok=True)
    with open(orphan_abs, "wb") as handle:
        handle.write(b"orphan bytes")

    result = client.post("/api/space/calibrate/").json()["data"]
    assert result["orphan_count"] == 1
    assert orphan_rel in result["orphans"]


# ---------------------------------------------------------------------------
# 3. 跨租户不可达
# ---------------------------------------------------------------------------


def test_retrieve_endpoint_rejects_cross_tenant(settings, tmp_path):
    """租户 B 取回租户 A 的文件 ⇒ 拒绝（按「不存在」语义）。"""
    settings.STORE_PATH = str(tmp_path)
    company_a, user_a = _make_tenant(name="甲租户")
    company_b, user_b = _make_tenant(name="乙租户")

    created = _upload(user_a, company_a)
    batch_key = _batch_key_of(created)
    _client(user_a).post(f"/api/space/batches/{batch_key}/archive/")

    response = _client(user_b).post(f"/api/space/files/{created['uuid']}/retrieve/")
    assert response.status_code == 400
    assert response.json()["status"] != 0


def test_usage_endpoint_is_tenant_scoped(settings, tmp_path):
    """用量接口只看自己租户的文件。"""
    settings.STORE_PATH = str(tmp_path)
    company_a, user_a = _make_tenant(name="甲租户")
    company_b, user_b = _make_tenant(name="乙租户")

    _upload(user_a, company_a)

    usage = _client(user_b).get("/api/space/usage/").json()["data"]
    assert usage["company_id"] == company_b.id
    assert usage["file_count"] == 0
    assert usage["total_size"] == 0


# ---------------------------------------------------------------------------
# 4. 配额管理入口
# ---------------------------------------------------------------------------


def test_quota_endpoint_requires_admin(settings, tmp_path):
    """普通用户读配额 ⇒ 拒绝。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    response = _client(user).get(f"/api/companies/{company.id}/quota/")
    assert response.status_code == 400
    assert response.json()["status"] != 0


def test_quota_endpoint_roundtrip(settings, tmp_path):
    """管理员读 / 写租户配额（未分配 = 无限制）。"""
    settings.STORE_PATH = str(tmp_path)
    company, _user = _make_tenant()
    admin_company, admin = _make_tenant(name="平台租户", is_admin=True)
    client = _client(admin)

    quota = client.get(f"/api/companies/{company.id}/quota/").json()["data"]
    assert quota["storage_quota_bytes"] is None
    assert quota["file_count_quota"] is None
    assert quota["owner_file_count_quota"] is None

    updated = client.put(
        f"/api/companies/{company.id}/quota/",
        data={"file_count_quota": 42},
        content_type="application/json",
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["file_count_quota"] == 42

    quota = client.get(f"/api/companies/{company.id}/quota/").json()["data"]
    assert quota["file_count_quota"] == 42
    # 没传的维度保持不变
    assert quota["storage_quota_bytes"] is None
