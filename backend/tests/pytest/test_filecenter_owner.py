# -*- coding: utf-8 -*-
r"""文件归属三元组 · 护栏用例。

背景：归属 = 这份资料是为谁而创建的（唯一、不可变）。
归属三元组（business_type / business_id / usage_type）已经从「老引用表」
搬到「File 行上的三个字段」，老引用表已删除。

口径（逐条钉住）：
1. 归属三元组必填且受控：
   - business_id 必须能归一成整数
   - business_type 必须是已启用的 BusinessKind（归属对象类型受控枚举）
   - usage_type 必须是已启用的 UsageKind（业务种类受控枚举）
   - business_type 必须是该种类允许的归属对象类型
2. 上传：File 行上带齐归属三元组，接口返回体不再有 type
3. 列表：只按 File 上的归属字段查（三个维度全等才命中）
4. 租户隔离：列表只返回本租户的文件

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_filecenter_owner.py -q

【注意】**用例连真实库** ⇒ 打 ``@pytest.mark.django_db``：
pytest-django 会建 test 库，并把每个用例包在事务里（用例结束回滚）⇒ 不污染开发库。
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from extensions.exceptions import BizException  # noqa: E402
from filecenter.models import File  # noqa: E402
from filecenter.services import file_service  # noqa: E402
from identity.models import Company, User  # noqa: E402

# 本文件所有用例都要真库
pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 测试数据
# ---------------------------------------------------------------------------


def _make_tenant(name="归属测试租户"):
    """建一个租户 + 一个租户内用户。"""
    company = Company.objects.create(name=name)
    user = User.objects.create(
        username=f"u_{company.id}",
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="归属测试",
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


def _make_file(company, filename="legacy.pdf", **fields):
    """直接建一条 File（用于造存量数据）。"""
    defaults = {
        "company_id": company.id,
        "filename": filename,
        "mime_type": "application/pdf",
        "size": 3,
        "md5": "a" * 32,
        "storage_path": "legacy/x.pdf",
        "owner_business_type": "mold",
        "owner_business_id": 9,
        "usage_type": "process",
    }
    defaults.update(fields)
    return File.objects.create(**defaults)


# ---------------------------------------------------------------------------
# 1. 归属三元组受控
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "business_type,business_id,usage_type,expect",
    [
        ("mold", "not-a-number", "process", "business_id"),
        ("mold", 1, "no_such_kind", "未知业务种类"),
        ("mold", 1, "unknown", "未启用"),
        ("filler", 1, "process", "不接受归属对象类型"),
        ("", 1, "process", "business_type"),
        ("no_such_owner", 1, "process", "未知归属对象类型"),
    ],
)
def test_resolve_owner_rejects_invalid_triple(business_type, business_id, usage_type, expect):
    """非法归属三元组一律拒绝，不猜、不落库。"""
    with pytest.raises(BizException) as exc:
        file_service._resolve_owner(business_type, business_id, usage_type)
    assert expect in exc.value.detail_message


def test_resolve_owner_normalizes_business_id():
    """business_id 归一成整数（请求参数可能是字符串）。"""
    owner = file_service._resolve_owner("mold", "42", "process")
    assert owner == {
        "owner_business_type": "mold",
        "owner_business_id": 42,
        "usage_type": "process",
    }


# ---------------------------------------------------------------------------
# 2. 上传写归属
# ---------------------------------------------------------------------------


def test_upload_writes_owner_fields(settings, tmp_path):
    """新上传的文件：File 行上带齐归属三元组。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    result = _upload(user, company, business_id=7)
    record = File.objects.get(uuid=result["uuid"])

    assert record.owner_business_type == "mold"
    assert record.owner_business_id == 7
    assert record.usage_type == "process"
    # 归属收口后没有别的列承载归属
    assert "type" not in result


def test_upload_rejects_invalid_owner_without_creating_record(settings, tmp_path):
    """归属不合法 ⇒ 直接拒绝，不留 File 记录。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    with pytest.raises(BizException):
        _upload(user, company, business_type="filler", usage_type="process")

    assert File.objects.filter(company_id=company.id).count() == 0


# ---------------------------------------------------------------------------
# 3. 列表按归属查
# ---------------------------------------------------------------------------


def test_list_reads_owner_fields(settings, tmp_path):
    """按归属字段命中 ⇒ 直接返回。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()

    _upload(user, company, filename="a.txt", content=b"alpha bytes", business_id=7)
    _upload(user, company, filename="b.txt", content=b"beta bytes", business_id=7)

    result = file_service.get_file_list_by_business(
        company_id=company.id,
        business_id=7,
        business_type="mold",
        usage_type="process",
    )
    assert len(result["files"]) == 2
    assert len({f["uuid"] for f in result["files"]}) == 2


def test_list_returns_empty_for_unowned_file():
    """没有归属的文件不会被列表命中（归属已是必填）。"""
    company, _user = _make_tenant()
    _make_file(company, owner_business_id=999)

    result = file_service.get_file_list_by_business(
        company_id=company.id,
        business_id=9,
        business_type="mold",
        usage_type="process",
    )
    assert result["files"] == []


def test_list_ignores_other_owner_dimension(settings, tmp_path):
    """归属三元组任一维度不同 ⇒ 不命中。"""
    settings.STORE_PATH = str(tmp_path)
    company, user = _make_tenant()
    _upload(user, company, business_id=7)

    assert file_service.get_file_list_by_business(
        company_id=company.id, business_id=8,
        business_type="mold", usage_type="process",
    )["files"] == []
    assert file_service.get_file_list_by_business(
        company_id=company.id, business_id=7,
        business_type="project", usage_type="process",
    )["files"] == []
    assert file_service.get_file_list_by_business(
        company_id=company.id, business_id=7,
        business_type="mold", usage_type="mold",
    )["files"] == []


def test_list_is_tenant_scoped():
    """跨租户不可达：按 company_id 过滤。"""
    company_a, _user_a = _make_tenant("租户甲")
    company_b, _user_b = _make_tenant("租户乙")

    _make_file(company_a, filename="a.pdf", owner_business_id=5)
    _make_file(
        company_b,
        filename="b.pdf",
        md5="b" * 32,
        storage_path="legacy/b.pdf",
        owner_business_id=5,
    )

    for company in (company_a, company_b):
        result = file_service.get_file_list_by_business(
            company_id=company.id,
            business_id=5,
            business_type="mold",
            usage_type="process",
        )
        assert len(result["files"]) == 1
