# -*- coding: utf-8 -*-
r"""RBAC 批次 2a · 模板残留码清理护栏。

批次 2a 只做一件事：**清掉 90 条「上游模板残留」权限码**，
不新增码、不改名、不动任何现存的、有效码。

背景：``identity/const.py::PERMISSIONS`` 曾包含四个**本项目从未实现**的模块
（``reservation`` 约机 / ``inventory`` 领料 / ``trial`` 试模 / ``cost`` 成本），
共 90 条。它们在授权界面里表现为「一堆点进去是空的菜单」。

分组：

- **A 组 · 常量层**：常量里不再有这四个 module 的码；code 唯一；parent 无孤儿。
- **B 组 · 角色清单层**：``init_demo`` 的角色授权清单与常量对齐
  （引用不存在的码 ⇒ 角色静默少权限，这是最容易漏的一处）。
- **C 组 · 数据层**：残留码被 ``sync_permissions()`` 失活后，
  既不再授予用户，也不再出现在授权界面的数据源里。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_rbac_cleanup.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from bootstrap.management.commands.init_demo import DEMO_ROLES  # noqa: E402
from identity.const import PERMISSIONS  # noqa: E402
from identity.models import Company, Permission, Role, User  # noqa: E402
from identity.services import role_service  # noqa: E402

# 本文件所有用例都要真库
pytestmark = pytest.mark.django_db

# ── 批次 2a 删除的四个 module ────────────────────────────────────────────
REMOVED_MODULE_NAMES = {"reservation", "inventory", "trial", "cost"}

# 抽样硬编码：即使有人重新引入同名 module 但改了 module 字段，也会被这些拦住
KNOWN_REMOVED_CODES = {
    "reservation_manage", "reservation_board", "review_reservation",
    "inventory_manage", "material_list", "review_material",
    "trial_manage", "trial_dashboard", "check_report",
    "cost_manage", "time_standard_list", "trail_costing_list",
    "review_standard_list",   # 历史上还与「查看试模工时」重复
}


def _constant_codes() -> set:
    return {perm["code"] for perm in PERMISSIONS}


# ---------------------------------------------------------------------------
# A 组：常量层
# ---------------------------------------------------------------------------


def test_constant_has_no_removed_module_codes():
    """常量里不再有四个已删除 module 的码。"""
    offenders = [
        (p["name"], p["code"], p["module"])
        for p in PERMISSIONS
        if p["module"] in REMOVED_MODULE_NAMES
    ]
    assert not offenders, f"残留码仍在常量中: {offenders}"


def test_constant_has_no_known_removed_codes():
    """抽样码确实不在常量里（防止有人换 module 字段绕过去）。"""
    present = sorted(KNOWN_REMOVED_CODES & _constant_codes())
    assert not present, f"已删除的码又回来了: {present}"


def test_permission_codes_are_unique():
    """code 必须唯一。

    ``Permission.code`` 是 ``unique=True`` ⇒ 常量里重复的 code 会被后一条覆盖，
    前一条在权限表里直接消失（历史上「查看试模工时」就是这样没的）。
    """
    codes = [perm["code"] for perm in PERMISSIONS]
    duplicates = {code for code in codes if codes.count(code) > 1}
    assert not duplicates, f"PERMISSIONS 常量存在重复 code: {sorted(duplicates)}"


def test_constant_has_no_orphan_parent():
    """每个 parent_code 都必须能在常量里找到 —— 否则菜单树挂不上去。"""
    codes = _constant_codes()
    orphans = [
        (p["name"], p["code"], p["parent_code"])
        for p in PERMISSIONS
        if p["parent_code"] and p["parent_code"] not in codes
    ]
    assert not orphans, f"孤儿节点（parent 指向不存在的码）: {orphans}"


# ---------------------------------------------------------------------------
# B 组：init_demo 角色清单与常量对齐
# ---------------------------------------------------------------------------


def test_demo_roles_reference_existing_codes():
    """角色授权清单里的每个码都必须在常量中存在。

    这是最容易漏的一处：``init_demo`` 的 ``permission_codes`` 写的是**字符串**，
    常量里删了码而这里没改 ⇒ 该码不会落库 ⇒ 角色静默少权限（不报错!).
    """
    constant_codes = _constant_codes()
    missing = {}
    for role_def in DEMO_ROLES:
        codes = role_def.get("permission_codes")
        if not codes:
            continue  # all_active 策略的角色不走清单
        unknown = sorted(set(codes) - constant_codes)
        if unknown:
            missing[role_def["code"]] = unknown
    assert not missing, f"角色引用了常量里不存在的码: {missing}"


def test_demo_roles_have_no_removed_module_codes():
    """角色清单里不再残留已删除 module 的码。"""
    by_code = {p["code"]: p for p in PERMISSIONS}
    offenders = {}
    for role_def in DEMO_ROLES:
        codes = role_def.get("permission_codes") or []
        stale = sorted(
            code for code in codes
            if code in by_code and by_code[code]["module"] in REMOVED_MODULE_NAMES
        )
        if stale:
            offenders[role_def["code"]] = stale
    assert not offenders, f"角色仍持有已删除模块的码: {offenders}"


def test_demo_roles_are_not_empty():
    """每个演示角色至少保留 1 个权限码（防止清理过头把角色清空）。"""
    empty = [
        role_def["code"]
        for role_def in DEMO_ROLES
        if role_def.get("permission_codes") is not None
        and len(role_def["permission_codes"]) == 0
    ]
    assert not empty, f"这些角色被清空了: {empty}"


# ---------------------------------------------------------------------------
# C 组：数据层
# ---------------------------------------------------------------------------


def test_sync_deactivates_removed_codes():
    """库里若残留已删除的码，``sync_permissions()`` 会把它置为失活。"""
    Permission.objects.create(name="残留-约机", code="reservation_manage", is_active=True)

    Permission.sync_permissions()

    stale = Permission.objects.get(code="reservation_manage")
    assert stale.is_active is False, "常量里已删除的码必须被失活"
    assert Permission.objects.filter(code="reservation_manage").exists(), (
        "旧码应保留记录（可追溯），只是不再参与鉴权"
    )


def test_deactivated_code_is_not_granted_to_user():
    """失活码不再授予用户（授权行为层的最终效果）。"""
    from identity.models.user import RolePermission

    Permission.sync_permissions()
    Permission.objects.create(name="残留-试模", code="trial_manage", is_active=True)

    tenant = Company.objects.create(name="清理护栏租户")
    user = User.objects.create(
        username="cleanup_user",
        password="x",
        company=tenant,
        engineer_name="清理护栏",
        is_active=True,
    )
    role = Role.objects.create(
        company=tenant, code="cleanup_role", name="清理护栏角色", is_active=True
    )
    RolePermission.objects.create(role=role, permission_code="trial_manage")

    assert "trial_manage" in role.get_permissions(), "失活前应能取到"

    Permission.sync_permissions()

    assert Permission.objects.get(code="trial_manage").is_active is False
    assert "trial_manage" not in role.get_permissions(), "失活码不应再授予"
    assert not user.has_permission("trial_manage"), "失活码不应再授予用户"


def test_permission_index_has_no_removed_module_codes():
    """授权界面的数据源里不再出现「空菜单」模块。

    ``role_service.get_permission_index_map_cache()`` 是授权页的数据源，
    它只取 ``is_active=True`` 的权限 ⇒ 失活即隐藏。
    """
    Permission.sync_permissions()
    role_service.ALL_PERMISSION_CACHE = None  # 清全局缓存再取
    try:
        index = role_service.get_permission_index_map_cache()
    finally:
        role_service.ALL_PERMISSION_CACHE = None

    stale = [
        (item.get("code"), item.get("name"))
        for item in index
        if item.get("module") in REMOVED_MODULE_NAMES
    ]
    assert not stale, f"授权界面仍会出现空菜单: {stale}"
    assert index, "权限索引不应为空"
