# -*- coding: utf-8 -*-
r"""材料 API 写入语义护栏（「以传入为准」）。

- **不传**：字段保持原值不动；
- **显式 null**：字段被清空；
- **嵌套参数组传 {}**：该类参数被删除；组内显式 null ⇒ 该字段清空；
- **唯一键（缩写 + 牌号）**：公司内唯一，冲突即报错。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_polymer_api_semantics.py -q
"""
import hashlib
import json
import os
import secrets
from datetime import datetime, timedelta

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from django.test import RequestFactory  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from extensions.exceptions import BizException  # noqa: E402
from identity.models import Company, Token, User  # noqa: E402
from masterdata.models import Polymer  # noqa: E402
from masterdata.views import polymers as polymers_views  # noqa: E402

pytestmark = pytest.mark.django_db

FACTORY = RequestFactory()


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _make_tenant(name="材料语义租户", slug="polymer-semantics"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="polymer_semantics_user"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="材料语义测试",
        is_active=True,
    )


def _token(user) -> str:
    raw = secrets.token_urlsafe(48)
    Token.objects.create(
        user=user,
        token=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        expires_at=datetime.now() + timedelta(hours=6),
    )
    return raw


def _put(token, polymer_id, payload):
    """构造一个带 JSON body 的 PUT 请求。"""
    request = FACTORY.put(
        f"/api/polymers/{polymer_id}/",
        data=json.dumps(payload),
        content_type="application/json",
    )
    request.META["HTTP_X_AUTH_TOKEN"] = token
    return request


def _create_polymer(company, abbreviation="PP", grade="PP-H040", **kwargs):
    return Polymer.objects.create(
        company=company,
        abbreviation=abbreviation,
        grade=grade,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# 不传 ⇒ 不动
# ---------------------------------------------------------------------------

def test_未传的字段保持原值不动():
    company = _make_tenant()
    token = _token(_make_user(company))
    polymer = _create_polymer(company, manufacturer="某化工", category="结晶型")

    response = polymers_views.PolymerDetailView.as_view()(
        _put(token, polymer.id, {"grade": "PP-H040A"}), polymer.id
    )

    assert response.status_code == 200
    polymer.refresh_from_db()
    assert polymer.grade == "PP-H040A"
    assert polymer.manufacturer == "某化工"
    assert polymer.category == "结晶型"


# ---------------------------------------------------------------------------
# 显式 null ⇒ 清空
# ---------------------------------------------------------------------------

def test_显式null清空字段():
    company = _make_tenant()
    token = _token(_make_user(company))
    polymer = _create_polymer(company, manufacturer="某化工", category="结晶型")

    polymers_views.PolymerDetailView.as_view()(
        _put(token, polymer.id, {"manufacturer": None}), polymer.id
    )

    polymer.refresh_from_db()
    assert polymer.manufacturer is None
    # 同批次里没提到的字段不受影响
    assert polymer.category == "结晶型"


def test_显式null清空嵌套参数字段():
    company = _make_tenant()
    token = _token(_make_user(company))
    polymer = _create_polymer(company)
    polymer.rheology_set.create(model_type="cross_wlf", cross_wlf_n=0.72)

    polymers_views.PolymerDetailView.as_view()(
        _put(token, polymer.id, {"rheology": {"model_type": "cross_wlf", "cross_wlf_n": None}}),
        polymer.id,
    )

    rheology = polymer.rheology_set.first()
    assert rheology is not None
    assert rheology.cross_wlf_n is None
    # 组内没提到的字段保持原值
    assert rheology.model_type == "cross_wlf"


def test_嵌套参数组整块无有效值则删除():
    """与模具的冷却 / 顶出系统同口径：整块没有有效值 ⇒ 这个参数不存在。"""
    company = _make_tenant()
    token = _token(_make_user(company))
    polymer = _create_polymer(company)
    polymer.rheology_set.create(model_type="cross_wlf", cross_wlf_n=0.72)

    polymers_views.PolymerDetailView.as_view()(
        _put(token, polymer.id, {"rheology": {"cross_wlf_n": None}}), polymer.id
    )

    assert polymer.rheology_set.count() == 0


# ---------------------------------------------------------------------------
# 空 dict ⇒ 删除该类参数
# ---------------------------------------------------------------------------

def test_嵌套参数组传空dict则删除():
    company = _make_tenant()
    token = _token(_make_user(company))
    polymer = _create_polymer(company)
    polymer.rheology_set.create(model_type="cross_wlf", cross_wlf_n=0.72)

    polymers_views.PolymerDetailView.as_view()(
        _put(token, polymer.id, {"rheology": {}}), polymer.id
    )

    assert polymer.rheology_set.count() == 0


# ---------------------------------------------------------------------------
# 唯一键
# ---------------------------------------------------------------------------

def test_唯一键冲突时报错():
    company = _make_tenant()
    token = _token(_make_user(company))
    _create_polymer(company, "PP", "PP-H040")
    other = _create_polymer(company, "ABS", "ABS-750")

    with pytest.raises(BizException):
        polymers_views.PolymerDetailView.as_view()(
            _put(token, other.id, {"abbreviation": "PP", "grade": "PP-H040"}), other.id
        )

    assert Polymer.objects.get(company=company, abbreviation="ABS").grade == "ABS-750"


def test_唯一键不变时不重复校验():
    """只改其它字段时，唯一键没变 ⇒ 不应被自己挡住。"""
    company = _make_tenant()
    token = _token(_make_user(company))
    polymer = _create_polymer(company, "PP", "PP-H040")

    response = polymers_views.PolymerDetailView.as_view()(
        _put(token, polymer.id, {"abbreviation": "PP", "grade": "PP-H040", "manufacturer": "某化工"}),
        polymer.id,
    )

    assert response.status_code == 200
    polymer.refresh_from_db()
    assert polymer.manufacturer == "某化工"


# ---------------------------------------------------------------------------
# 填充物组成：字段名与模型一致，同时兼容历史复数写法
# ---------------------------------------------------------------------------

def test_填充物组成用单数字段名可保存():
    company = _make_tenant()
    token = _token(_make_user(company))
    polymer = _create_polymer(company)

    polymers_views.PolymerDetailView.as_view()(
        _put(
            token,
            polymer.id,
            {"polymer_filler_composition": [{"filler_id": 1, "percentage": 30, "note": "玻纤"}]},
        ),
        polymer.id,
    )

    polymer.refresh_from_db()
    assert polymer.polymer_filler_composition == [
        {"filler_id": 1, "percentage": 30, "note": "玻纤"}
    ]


def test_填充物组成兼容历史复数字段名():
    company = _make_tenant()
    token = _token(_make_user(company))
    polymer = _create_polymer(company)

    polymers_views.PolymerDetailView.as_view()(
        _put(
            token,
            polymer.id,
            {"polymer_filler_compositions": [{"filler_id": 2, "percentage": 20, "note": None}]},
        ),
        polymer.id,
    )

    polymer.refresh_from_db()
    assert polymer.polymer_filler_composition == [
        {"filler_id": 2, "percentage": 20, "note": None}
    ]
