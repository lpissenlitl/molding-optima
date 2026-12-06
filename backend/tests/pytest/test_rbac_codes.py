# -*- coding: utf-8 -*-
r"""RBAC 批次 2b · 权限码重写护栏。

批次 2b 把权限码按两条已拍板的口径重写了全表（147 → 99 条）：

- **D1-B 命名法**：``view_`` / ``create_`` / ``update_`` / ``delete_`` + 领域动作词
- **D2-B 粒度**：**菜单码 + 操作码两层**
  - 菜单码（``type="menu"``）= 页面 / 能力域分组 ⇒ 对应前端路由可见性
  - 操作码（``type="button"``）= 可执行动作 ⇒ 对应后端接口鉴权

本护栏把这两条口径**钉死**，防止后续加码时又滑回「一个大杂烩菜单树」：

- **A 组 · 常量层**：唯一性 / 无孤儿 / 命名规范 / 粒度约束 / module 受控
- **B 组 · 角色清单层**：``init_demo`` 的清单与常量对齐，且操作码必带菜单码
- **C 组 · 前后端一致**：管理域码表一致；前端引用的码必须真实存在
- **D 组 · 迁移脚本**：映射表有效性 + **迁移幂等**（重跑零变更）

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_rbac_codes.py -q
"""
import os
import re
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from bootstrap.management.commands.init_demo import (  # noqa: E402
    DEMO_ROLES,
    DEMO_USERS,
)
from bootstrap.management.commands.migrate_permission_codes import (  # noqa: E402
    DROP_CODES,
    RENAME_MAP,
)
from identity.const import PERMISSIONS  # noqa: E402
from identity.models import Permission, Role, User  # noqa: E402
from identity.models.user import RolePermission  # noqa: E402
from identity.services.role_service import ADMIN_PERMISSION_CODES  # noqa: E402

pytestmark = pytest.mark.django_db

# 项目根目录（backend/tests/pytest/this.py → 上溯三级）
PROJECT_ROOT = Path(__file__).resolve().parents[3]
FRONTEND_SRC = PROJECT_ROOT / "frontend" / "src"
BACKEND_ROOT = Path(__file__).resolve().parents[2]

# ── D1-B：操作码允许的前缀 ───────────────────────────────────────────────
# 标准四件套 + 本项目确实存在的领域动作词
# （archive / feedback / initialize / optimize / promote / approve /
#   reject / save / export / download）
ALLOWED_ACTION_PREFIXES = (
    "view_",
    "create_",
    "update_",
    "delete_",
    "archive_",
    "feedback_",
    "initialize_",
    "optimize_",
    "promote_",
    "approve_",
    "reject_",
    "save_",
    "export_",
    "download_",
)

# 受控的 module 取值（module 只被 init_platform 的游客规则消费）
ALLOWED_MODULES = {
    "",          # 根节点
    "mold",
    "process",
    "tuning",
    "transplant",
    "rule",
    "mining",
    "equipment",
    "material",
    "reporting",
    "admin",
}


def _by_code() -> dict:
    return {perm["code"]: perm for perm in PERMISSIONS}


# ---------------------------------------------------------------------------
# A 组：常量层
# ---------------------------------------------------------------------------


def test_codes_are_unique():
    """code 必须唯一（``Permission.code`` 是 ``unique=True``）。"""
    codes = [perm["code"] for perm in PERMISSIONS]
    duplicates = {code for code in codes if codes.count(code) > 1}
    assert not duplicates, f"PERMISSIONS 常量存在重复 code: {sorted(duplicates)}"


def test_no_orphan_parent():
    """每个 ``parent_code`` 都必须能在常量里找到。"""
    codes = set(_by_code())
    orphans = [
        (p["name"], p["code"], p["parent_code"])
        for p in PERMISSIONS
        if p["parent_code"] and p["parent_code"] not in codes
    ]
    assert not orphans, f"孤儿节点（parent 指向不存在的码）: {orphans}"


def test_action_codes_follow_naming_convention():
    """D1-B：操作码（``type="button"``）必须用受控前缀。"""
    offenders = [
        (p["name"], p["code"])
        for p in PERMISSIONS
        if p["type"] == "button"
        and not p["code"].startswith(ALLOWED_ACTION_PREFIXES)
    ]
    assert not offenders, f"操作码不符合命名规范（D1-B）: {offenders}"


def test_action_codes_have_menu_parent():
    """D2-B：操作码的父级**必须**是菜单码。

    这不是洁癖 —— ``build_permission_tree`` 只把 ``parent_code`` 在可见集合里的
    节点挂到父下；父级不是菜单码时，操作码会在授权界面里变成孤立根节点。
    """
    by_code = _by_code()
    offenders = []
    for perm in PERMISSIONS:
        if perm["type"] != "button":
            continue
        parent = by_code.get(perm["parent_code"])
        if parent is None or parent["type"] != "menu":
            offenders.append(
                (perm["code"], perm["parent_code"],
                 parent["type"] if parent else "缺失")
            )
    assert not offenders, f"操作码的父级不是菜单码（D2-B）: {offenders}"


def test_menu_codes_chain_to_root():
    """菜单码的父级也必须是菜单码（否则菜单树会断链）。"""
    by_code = _by_code()
    offenders = []
    for perm in PERMISSIONS:
        if perm["type"] != "menu" or not perm["parent_code"]:
            continue
        parent = by_code.get(perm["parent_code"])
        if parent is None or parent["type"] != "menu":
            offenders.append((perm["code"], perm["parent_code"]))
    assert not offenders, f"菜单码的父级不是菜单码: {offenders}"


def test_single_root_node():
    """有且只有一个根节点（``parent_code`` 为空）。"""
    roots = [p["code"] for p in PERMISSIONS if not p["parent_code"]]
    assert roots == ["system_permission"], f"根节点应唯一且为 system_permission，实际: {roots}"


def test_module_values_are_controlled():
    """module 取值受控（``init_platform`` 的游客规则按 ``module="admin"`` 排除）。"""
    offenders = [
        (p["code"], p["module"])
        for p in PERMISSIONS
        if p["module"] not in ALLOWED_MODULES
    ]
    assert not offenders, f"出现未登记的 module 取值: {offenders}"


def test_business_domains_are_covered():
    """原先零覆盖的业务域必须补齐（这是批次 2b 的核心价值）。"""
    codes = set(_by_code())
    required = {
        # 工艺档案读写
        "view_process", "create_process", "update_process", "delete_process",
        # 智能调机
        "initialize_process", "optimize_process", "view_position_contract",
        # 工艺移植
        "view_transplant", "save_transplant",
        # 规则中心
        "view_rule_library", "view_rule_method", "view_rule_keyword", "view_expert_rule",
        # 规则挖掘
        "view_mining_rule", "approve_mining_rule", "reject_mining_rule",
        # 填充物（原先整个模块零码）
        "view_filler", "create_filler", "update_filler", "delete_filler",
        # 报表导出
        "export_process", "export_list", "download_file",
    }
    missing = sorted(required - codes)
    assert not missing, f"这些业务动作仍然没有权限码: {missing}"


# ---------------------------------------------------------------------------
# B 组：角色清单层
# ---------------------------------------------------------------------------


def test_demo_role_codes_exist():
    """``init_demo`` 的角色清单里的每个码都必须在常量中存在。"""
    constant_codes = set(_by_code())
    missing = {}
    for role_def in DEMO_ROLES:
        codes = role_def.get("permission_codes")
        if not codes:
            continue
        unknown = sorted(set(codes) - constant_codes)
        if unknown:
            missing[role_def["code"]] = unknown
    assert not missing, f"角色引用了常量里不存在的码: {missing}"


def test_demo_role_action_codes_have_menu_parent():
    """D2-B：角色拿到操作码时，必须同时拿到对应的菜单码。

    否则该角色的操作码在授权界面里会变成孤立节点，
    前端守卫（只认菜单码）也会把整个页面挡掉。
    """
    by_code = _by_code()
    problems = {}
    for role_def in DEMO_ROLES:
        codes = role_def.get("permission_codes")
        if not codes:
            continue
        owned = set(codes)
        missing_menus = []
        for code in codes:
            perm = by_code.get(code)
            if not perm or perm["type"] != "button":
                continue
            parent = by_code.get(perm["parent_code"])
            if parent and parent["code"] not in owned:
                missing_menus.append(f"{code}→{parent['code']}")
        if missing_menus:
            problems[role_def["code"]] = missing_menus
    assert not problems, f"角色持有操作码但缺对应菜单码: {problems}"


def test_demo_roles_are_not_empty():
    """每个演示角色至少保留 1 个权限码。"""
    empty = [
        role_def["code"]
        for role_def in DEMO_ROLES
        if role_def.get("permission_codes") is not None
        and len(role_def["permission_codes"]) == 0
    ]
    assert not empty, f"这些角色被清空了: {empty}"


def test_demo_users_reference_existing_roles():
    """``init_demo`` 的演示账号引用的角色必须存在，且用户名唯一。

    角色加了却没配账号 ⇒ 该角色在演示环境里**没有任何人能用**。
    这类疏漏不会报错，只会让 demo 账号悄悄少一个 ⇒ 必须有护栏。
    """
    role_codes = {role_def["code"] for role_def in DEMO_ROLES}

    problems = {}
    usernames = []
    for user in DEMO_USERS:
        role_code = user.get("role_code")
        if role_code not in role_codes:
            problems[user["username"]] = f"未知角色 {role_code}"
        usernames.append(user["username"])

    duplicates = {name for name in usernames if usernames.count(name) > 1}
    assert not problems, f"演示账号引用了不存在的角色: {problems}"
    assert not duplicates, f"演示账号用户名重复: {sorted(duplicates)}"


def test_every_demo_role_has_a_user():
    """每个演示角色至少配一个演示账号。"""
    used_roles = {user.get("role_code") for user in DEMO_USERS}
    missing = sorted({role_def["code"] for role_def in DEMO_ROLES} - used_roles)
    assert not missing, f"这些演示角色没有对应账号: {missing}"


# ---------------------------------------------------------------------------
# C 组：前后端一致
# ---------------------------------------------------------------------------


def test_admin_permission_codes_match_constant():
    """``ADMIN_PERMISSION_CODES`` 必须与常量的 admin 分段**完全一致**。

    两边不一致的后果：管理域的码会漏进业务权限树（用户能勾到管理权限），
    或者管理域的码在授权界面里消失了。
    """
    by_code = _by_code()
    constant_admin = {
        code for code, perm in by_code.items() if perm["module"] == "admin"
    }
    declared = set(ADMIN_PERMISSION_CODES)

    only_in_constant = sorted(constant_admin - declared)
    only_in_declared = sorted(declared - constant_admin)
    assert not only_in_constant, f"常量里的 admin 码未登记到 ADMIN_PERMISSION_CODES: {only_in_constant}"
    assert not only_in_declared, f"ADMIN_PERMISSION_CODES 里的码在常量中不存在: {only_in_declared}"


def test_frontend_permission_codes_exist():
    """前端引用的权限码必须在常量里真实存在。

    前端 ``hasPermission('xxx')`` 拿到的是**字符串** —— 码写错不会报错，
    只会让按钮永远处于 disabled。所以这一条必须有护栏。
    """
    constant_codes = set(_by_code())
    pattern = re.compile(r"hasPermission\(\s*['\"]([a-z_]+)['\"]")

    referenced = set()
    for path in FRONTEND_SRC.rglob("*"):
        if path.suffix not in (".ts", ".vue", ".js"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        referenced.update(pattern.findall(text))

    unknown = sorted(referenced - constant_codes)
    assert not unknown, f"前端引用了不存在的权限码: {unknown}"
    assert referenced, "应至少扫到一处前端权限码引用（否则扫描逻辑失效）"


def test_frontend_route_permissions_exist():
    """路由 ``meta.permission`` 声明的码也必须在常量里。"""
    constant_codes = set(_by_code())
    router_file = FRONTEND_SRC / "router" / "index.ts"
    assert router_file.exists(), f"未找到路由文件: {router_file}"

    text = router_file.read_text(encoding="utf-8", errors="ignore")
    pattern = re.compile(r"permission:\s*['\"]([a-z_]+)['\"]")
    referenced = set(pattern.findall(text))

    unknown = sorted(referenced - constant_codes)
    assert not unknown, f"路由 meta.permission 引用了不存在的码: {unknown}"


# ---------------------------------------------------------------------------
# E 组：旧码残留与角色语义
# ---------------------------------------------------------------------------

# 旧权限码全集（迁移表里的源码 + 待解绑码）
#
# 注：``process_transplant`` **不纳入扫描** —— 它既是旧权限码，
# 也是业务模型 / 字段名（``process.models.condition`` 的 ``process_transplant``
# 字段、``process.services.parameter_transplant`` 模块等），
# 字符串匹配必然大面积误报。它由「旧码不得留在常量表」+
# 「角色清单里的码必须在常量里」两条护栏间接覆盖。
LEGACY_CODES = (set(RENAME_MAP.keys()) | set(DROP_CODES)) - {
    "process_transplant"
}

# 扫描时跳过的路径（相对 BACKEND_ROOT）：迁移表本身与测试数据
_SCAN_EXCLUDE = (
    "bootstrap/management/commands/migrate_permission_codes.py",
    "tests",
)


def test_no_legacy_codes_in_business_code():
    """旧权限码不得残留在业务代码里（迁移表与测试数据除外）。

    残留的后果是**静默失效**：绑一个库里不存在的码 ⇒ 角色少权限，
    但**没有任何报错**。批次 2b 就抓到了两处：

    - ``role_service.create_role`` 的 ``basic_permission_codes``
      （绑了 ``review_department`` / ``review_role``）
    - ``init_platform`` 游客规则的 ``code__startswith="review_"``
      （改名后筛不到任何查看码，游客只剩菜单入口）
    """
    backend_root = BACKEND_ROOT
    offenders = []
    for path in backend_root.rglob("*.py"):
        rel = path.relative_to(backend_root).as_posix()
        if any(rel == skip or rel.startswith(skip + "/") for skip in _SCAN_EXCLUDE):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for code in LEGACY_CODES:
            for quote in ('"', "'"):
                if f"{quote}{code}{quote}" in text:
                    offenders.append(f"{rel} -> {code}")
    assert not offenders, f"业务代码里残留旧权限码: {sorted(set(offenders))}"


def test_guest_role_can_view_but_not_modify():
    """游客角色：**能看不能改**，且不碰 admin 模块。

    这是 ``init_platform`` 的语义护栏 —— 游客角色的筛选规则
    （菜单码 + ``view_`` 前缀，排除 admin）写错时不会报错，
    只表现为「游客点得进页面却什么都看不到」。
    """
    from django.core.management import call_command

    call_command("init_platform", "--skip-superuser", verbosity=0)

    guest = Role.objects.filter(code="guest").first()
    assert guest is not None, "init_platform 未创建游客角色"

    codes = set(
        RolePermission.objects.filter(role=guest).values_list(
            "permission_code", flat=True
        )
    )
    assert "view_mold" in codes, f"游客应能查看业务数据，实际: {sorted(codes)}"
    assert "create_mold" not in codes, "游客不应有新建权限"
    assert not any(
        code.startswith(("create_", "update_", "delete_")) for code in codes
    ), f"游客不应持有任何写操作码: {sorted(codes)}"

    admin_codes = set(
        Permission.objects.filter(module="admin").values_list("code", flat=True)
    )
    leaked = codes & admin_codes
    assert not leaked, f"游客不应持有 admin 模块权限: {sorted(leaked)}"


# ---------------------------------------------------------------------------
# D 组：迁移脚本
# ---------------------------------------------------------------------------


def test_rename_map_targets_exist():
    """映射表的目标码必须在常量里存在。"""
    constant_codes = set(_by_code())
    bad_targets = sorted(
        f"{old}→{new}"
        for old, new in RENAME_MAP.items()
        if new not in constant_codes
    )
    assert not bad_targets, f"迁移映射的目标码不在常量里: {bad_targets}"


def test_rename_map_sources_are_legacy():
    """映射表的源码必须**已经不在**常量里（否则说明映射表过期了）。"""
    constant_codes = set(_by_code())
    stale_sources = sorted(
        old for old in RENAME_MAP if old in constant_codes
    )
    assert not stale_sources, f"映射表的源码仍在常量里（映射已过期）: {stale_sources}"


def test_drop_codes_are_legacy():
    """待解绑的码必须不在常量里。"""
    constant_codes = set(_by_code())
    stale = sorted(code for code in DROP_CODES if code in constant_codes)
    assert not stale, f"待解绑的码仍在常量里: {stale}"


def test_migration_is_idempotent():
    """迁移脚本**幂等**：跑第二遍必须零变更。"""
    from django.core.management import call_command

    Permission.sync_permissions()

    tenant = Role.objects.create(
        company=None, code="migration_probe_role", name="迁移探针角色"
    )
    RolePermission.objects.create(role=tenant, permission_code="review_mold")
    RolePermission.objects.create(role=tenant, permission_code="review_moldflow")

    call_command("migrate_permission_codes", "--skip-permission-sync", verbosity=0)

    codes = set(
        RolePermission.objects.filter(role=tenant).values_list(
            "permission_code", flat=True
        )
    )
    assert "review_mold" not in codes, "旧码应已改写"
    assert "view_mold" in codes, "新码应已就位"
    assert "review_moldflow" not in codes, "废弃码应已解绑"

    # 第二遍：零变更
    before = set(
        RolePermission.objects.filter(role=tenant).values_list(
            "permission_code", flat=True
        )
    )
    call_command("migrate_permission_codes", "--skip-permission-sync", verbosity=0)
    after = set(
        RolePermission.objects.filter(role=tenant).values_list(
            "permission_code", flat=True
        )
    )
    assert before == after, f"迁移不幂等：{before} → {after}"


def test_migration_handles_target_already_present():
    """目标码已存在时，脚本应**删旧行**而不是改写（避免唯一约束冲突）。"""
    from django.core.management import call_command

    Permission.sync_permissions()

    tenant = Role.objects.create(
        company=None, code="migration_probe_role2", name="迁移探针角色2"
    )
    RolePermission.objects.create(role=tenant, permission_code="review_mold")
    RolePermission.objects.create(role=tenant, permission_code="view_mold")

    call_command("migrate_permission_codes", "--skip-permission-sync", verbosity=0)

    codes = list(
        RolePermission.objects.filter(role=tenant).values_list(
            "permission_code", flat=True
        )
    )
    assert sorted(codes) == ["view_mold"], f"应只剩一条 view_mold，实际: {codes}"