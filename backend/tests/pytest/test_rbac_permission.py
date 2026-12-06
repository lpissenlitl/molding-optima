# -*- coding: utf-8 -*-
r"""RBAC 批次 1 · 权限码框架护栏。

RBAC 批次 1 只有两个目标，两条都要钉死：

1. **框架建好** —— ``require_permission`` 真的会判权、会拒权；
2. **现在不限制权限** —— **不改变任何现有业务行为**。

分组：

- **A 组**：装饰器机制本身（判权 / 拒权 / 多码 OR / 空参数 / 超管 / 失活码 / 影子模式）；
- **B 组**：``Permission.sync_permissions()`` 的**失活清理**
  （常量里删掉的旧码必须被置 ``is_active=False``，否则库里永久滞留）；
- **C 组**：**「不限制权限」的直接证据** —— 一个没有任何权限码的普通用户，
  依然能正常调用业务接口。这条挂了 = 本批次偷偷启用了限制 = 违约。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_rbac_permission.py -q
"""
import hashlib
import os
import secrets
from datetime import datetime, timedelta
from unittest.mock import patch

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from django.test import Client, RequestFactory  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from extensions.exceptions import BizException  # noqa: E402
from identity.const import PERMISSIONS  # noqa: E402
from identity.decorators import require_permission  # noqa: E402
from identity.exceptions import (  # noqa: E402
    ERROR_USER_PERMISSION_DENIED,
    ERROR_USER_TOKEN_NOT_EXISTS,
)
from identity.models import Company, Permission, Role, Token, User  # noqa: E402

# 本文件所有用例都要真库
pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 测试数据
# ---------------------------------------------------------------------------


def _make_tenant(name="RBAC 测试租户"):
    return Company.objects.create(name=name)


def _make_user(company, username, is_superuser=False, is_tenant_admin=False):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="RBAC 测试",
        is_active=True,
        is_superuser=is_superuser,
        is_tenant_admin=is_tenant_admin,
    )


def _token(user) -> str:
    """签一个可用 token（与 ``Token.create`` 同一口径：raw token + sha256 落库）。"""
    raw = secrets.token_urlsafe(48)
    Token.objects.create(
        user=user,
        token=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        expires_at=datetime.now() + timedelta(hours=6),
    )
    return raw


def _request():
    """带 token 的假 request（装饰器只看 META 里的 token 与 request.user）。"""
    request = RequestFactory().get("/api/probe/")
    request.META["HTTP_X_AUTH_TOKEN"] = "x" * 40
    return request


def _make_permission(code, is_active=True):
    """造一条权限码。

    注意：``Role.get_permissions()`` 用 ``Exists`` 只取「Permission 表里存在且启用」的码
    ⇒ 只造 RolePermission 是不够的，Permission 行必须同时存在。
    """
    return Permission.objects.create(name=f"探针-{code}", code=code, is_active=is_active)


def _grant(user, *codes):
    """给用户配一个持有指定权限码的角色。

    注意两个**都要做**，缺一不可：

    1. ``role.set_permissions()`` —— 建立 ``RolePermission`` 行；
    2. ``user.roles.add(role)`` —— 建立 ``User`` ↔ ``Role`` 的 M2M 关联。

    ``User.get_permissions()`` 走的是 ``self.roles.all()`` ⇒ **只写 RolePermission
    是不够的**：用户与角色没关联时，角色上的权限码永远到不了用户身上，
    表现为「明明授权了却仍被判无权限」。
    """
    role = Role.objects.create(
        company=user.company,
        code=f"rbac_role_{user.username}",
        name="RBAC 测试角色",
        is_active=True,
    )
    role.set_permissions(list(codes))
    user.roles.add(role)
    return role


# ---------------------------------------------------------------------------
# 被测装饰器（模块级装饰，与真实视图的用法一致）
# ---------------------------------------------------------------------------


@require_permission("probe_code")
def _protected(request):
    return "passed"


@require_permission("probe_code_a", "probe_code_b")
def _protected_multi(request):
    return "passed"


@require_permission()
def _protected_no_code(request):
    return "passed"


# ---------------------------------------------------------------------------
# A 组：装饰器机制本身
# ---------------------------------------------------------------------------


def test_missing_token_is_rejected():
    """无 token ⇒ 报「请重新登录」，不是权限不足，更不是 500。"""
    request = RequestFactory().get("/api/probe/")
    with pytest.raises(BizException) as exc:
        _protected(request)
    assert exc.value.code == ERROR_USER_TOKEN_NOT_EXISTS.code


def test_permission_granted_passes(settings):
    """持有该权限码 ⇒ 放行（开关开着也放行）。"""
    settings.RBAC_ENFORCEMENT_ENABLED = True
    company = _make_tenant("授权通过租户")
    user = _make_user(company, "rbac_granted")
    _make_permission("probe_code")
    _grant(user, "probe_code")

    with patch("identity.decorators.get_user_by_token", return_value=user):
        assert _protected(_request()) == "passed"


def test_permission_denied_when_enforced(settings):
    """开关打开 + 无权限码 ⇒ 拒绝（ERROR_USER_PERMISSION_DENIED）。"""
    settings.RBAC_ENFORCEMENT_ENABLED = True
    company = _make_tenant("拒绝租户")
    user = _make_user(company, "rbac_denied")

    with patch("identity.decorators.get_user_by_token", return_value=user):
        with pytest.raises(BizException) as exc:
            _protected(_request())
    assert exc.value.code == ERROR_USER_PERMISSION_DENIED.code


def test_shadow_mode_passes_but_logs(settings, caplog):
    """开关关闭 ⇒ 放行，**但必须留下 warning 日志**（否则影响面看不见）。"""
    settings.RBAC_ENFORCEMENT_ENABLED = False
    company = _make_tenant("影子模式租户")
    user = _make_user(company, "rbac_shadow")

    with patch("identity.decorators.get_user_by_token", return_value=user):
        with caplog.at_level("WARNING", logger="identity.decorators"):
            assert _protected(_request()) == "passed"

    assert any("RBAC 影子模式" in rec.message for rec in caplog.records), (
        "影子模式必须记录「本应被拦截」的 warning 日志"
    )


def test_any_of_multiple_codes_passes(settings):
    """多码是 OR 语义：命中任一即放行。"""
    settings.RBAC_ENFORCEMENT_ENABLED = True
    company = _make_tenant("多码租户")
    user = _make_user(company, "rbac_multi")
    _make_permission("probe_code_b")
    _grant(user, "probe_code_b")

    with patch("identity.decorators.get_user_by_token", return_value=user):
        assert _protected_multi(_request()) == "passed"


def test_empty_codes_falls_back_to_login_only(settings):
    """空参数 ⇒ 只校验登录态，不做权限判定。

    漏写权限码时的失败方向应是「不限制」而非「全员 403」。
    """
    settings.RBAC_ENFORCEMENT_ENABLED = True
    company = _make_tenant("空参租户")
    user = _make_user(company, "rbac_empty")

    with patch("identity.decorators.get_user_by_token", return_value=user):
        assert _protected_no_code(_request()) == "passed"

    # 空参数仍然要求登录
    with pytest.raises(BizException) as exc:
        _protected_no_code(RequestFactory().get("/api/probe/"))
    assert exc.value.code == ERROR_USER_TOKEN_NOT_EXISTS.code


def test_superuser_passes_any_code(settings):
    """超管天然拥有全部启用中的权限码 ⇒ 任意目标码都放行。

    （超管 / 租户管理员的展开逻辑在 ``User.get_permissions()`` 里，
      本装饰器不特判这两种身份。）
    """
    settings.RBAC_ENFORCEMENT_ENABLED = True
    _make_permission("probe_code")
    superuser = User.objects.create(
        username="rbac_super",
        password=hash_pwd("test-pass"),
        engineer_name="超管",
        is_active=True,
        is_superuser=True,
    )

    with patch("identity.decorators.get_user_by_token", return_value=superuser):
        assert _protected(_request()) == "passed"


def test_inactive_permission_code_is_not_granted(settings):
    """权限码被置 ``is_active=False`` ⇒ 不再授予（失活清理的鉴权侧效果）。"""
    settings.RBAC_ENFORCEMENT_ENABLED = True
    company = _make_tenant("失活码租户")
    user = _make_user(company, "rbac_inactive")
    _make_permission("probe_code", is_active=False)
    _grant(user, "probe_code")

    with patch("identity.decorators.get_user_by_token", return_value=user):
        with pytest.raises(BizException) as exc:
            _protected(_request())
    assert exc.value.code == ERROR_USER_PERMISSION_DENIED.code


# ---------------------------------------------------------------------------
# B 组：sync_permissions 的失活清理
# ---------------------------------------------------------------------------


def test_sync_deactivates_codes_removed_from_constant():
    """常量里已删除的旧码 ⇒ ``is_active=False``；**记录保留**，不物理删。"""
    _make_permission("legacy_removed_code", is_active=True)

    Permission.sync_permissions()

    stale = Permission.objects.get(code="legacy_removed_code")
    assert stale.is_active is False
    assert Permission.objects.filter(code="legacy_removed_code").exists(), (
        "旧码应保留记录（可追溯），只是不再参与鉴权"
    )


def test_sync_keeps_constant_codes_active():
    """常量里的码 sync 之后全部启用。

    注意：``PERMISSIONS`` 常量里存在**重复 code**（``review_standard_list``
    同时挂在「试模工时」和「试模成本」两个菜单下）⇒ 列表长度 ≠ 唯一码数量。
    这里按**唯一 code** 断言（常量本身不动，重复码归批次 2 清理）。
    """
    Permission.sync_permissions()

    codes = [perm["code"] for perm in PERMISSIONS]
    unique_codes = set(codes)
    active = Permission.objects.filter(code__in=unique_codes, is_active=True).count()
    assert active == len(unique_codes), (
        f"常量的 {len(unique_codes)} 个唯一码应全部启用，实际启用 {active} 个"
    )


def test_permission_constant_has_no_duplicate_codes():
    """常量里的 code 必须唯一。

    历史上 ``review_standard_list`` 同时用于「查看试模工时」与「查看试模成本」，
    而 ``Permission.code`` 是 ``unique=True`` ⇒ 后者覆盖前者，
    「查看试模工时」在权限表里直接消失。

    RBAC 批次 2a 删除了整个 ``cost`` 模块（上游模板残留，本项目从未实现），
    该重复码随之消失 ⇒ 本用例从 ``xfail`` 转为正式断言。
    """
    codes = [perm["code"] for perm in PERMISSIONS]
    duplicates = {code for code in codes if codes.count(code) > 1}
    assert not duplicates, f"PERMISSIONS 常量存在重复 code: {sorted(duplicates)}"


def test_sync_reactivates_manually_deactivated_constant_code():
    """常量是真相源：常量里还在的码，即使被手动失活也会被拉回。"""
    code = PERMISSIONS[0]["code"]
    Permission.objects.create(name="临时", code=code, is_active=False)

    Permission.sync_permissions()

    assert Permission.objects.get(code=code).is_active is True


def test_sync_is_idempotent():
    """重复 sync 不产生重复行（闸门里会反复跑播种链）。"""
    Permission.sync_permissions()
    first = Permission.objects.count()

    Permission.sync_permissions()

    assert Permission.objects.count() == first


# ---------------------------------------------------------------------------
# C 组：「现在不限制权限」的直接证据
# ---------------------------------------------------------------------------


def test_any_logged_in_user_still_reaches_business_api(settings):
    """一个**没有任何权限码**的普通用户，依然能正常调用业务接口。

    这是 RBAC 批次 1「现在不限制权限」的直接证据：
    开关默认关闭 ⇒ 装饰器即便挂在视图上也只记日志、不拦截。
    """
    settings.RBAC_ENFORCEMENT_ENABLED = False
    company = _make_tenant("业务可达租户")
    user = _make_user(company, "rbac_open_user")
    assert user.get_permissions() == [], "该用户不应持有任何权限码"

    client = Client()
    client.defaults["HTTP_X_AUTH_TOKEN"] = _token(user)
    response = client.get("/api/molds/")

    assert response.status_code == 200, response.content
