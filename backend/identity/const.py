
def make_perm(
    name: str,
    code: str,
    parent_code: str = "",
    type: str = "button",
    sort_order: int = 0,
    module: str = "",
    tier_level: int = 1,
    description: str = "",
    is_active: bool = True,
) -> dict:
    """构建权限项，提供清晰接口和合理默认值。"""
    return {
        "name": name,
        "code": code,
        "parent_code": parent_code or "",
        "type": type,
        "sort_order": sort_order,
        "module": module,
        "tier_level": tier_level,
        "description": description,
        "is_active": is_active,
    }


# =============================================================================
# 权限码清单（真相源）
# =============================================================================
# 同步入口：``Permission.sync_permissions()``（见 identity/models/user.py）
#   - 常量里有的码 ⇒ 落库并保持 is_active=True
#   - 常量里删掉的码 ⇒ 自动置 is_active=False（**不物理删**，保留可追溯）
#   ⇒ **改这个列表 = 改权限体系**，请同步核对 init_demo.py 的角色授权清单。
#
# ── 命名与粒度口径（RBAC 批次 2b 起）──────────────────────────────────────
# **命名（D1-B）**：``view_`` / ``create_`` / ``update_`` / ``delete_`` + 领域动作词。
#   读 ⇒ view_*；新建 ⇒ create_*；改 ⇒ update_*；删 ⇒ delete_*。
#
# **粒度（D2-B）**：菜单码 + 操作码 **两层**。
#   - **菜单码（type="menu"）** = 一个「页面 / 能力域」的分组节点，
#     对应前端路由的可见性（前端守卫只认菜单码）。
#   - **操作码（type="button"）** = 一个「可执行的动作」，
#     对应后端接口鉴权与前端按钮显隐（后端只认操作码）。
#   ⇒ 一个操作码**必须**与它的菜单码同时授予，否则授权界面里会变成孤立节点
#     （``build_permission_tree`` 只挂 parent 在可见集合里的码）。
#
#   菜单码**不会**变成前端菜单 —— 侧边栏只从 ``frontend/src/router`` 生成，
#   权限表里的 type 只用于**授权界面的树形分组**。
#
# ── 清理历史 ──────────────────────────────────────────────────────────────
#   - RBAC 批次 2a：移除 90 条「上游模板残留」码
#     （module = reservation / inventory / trial / cost）——
#     这四个模块本项目**从未实现**（前端无路由、后端无视图），
#     留着只会让授权界面出现一堆点进去是空的菜单。
#     连带删除 11 条已注释的死码。
#   - RBAC 批次 2b：按上述命名与粒度口径重写全表（147 → 99 条）：
#     * ``review_*`` → ``view_*``，``add_*`` → ``create_*``（``update_`` / ``delete_`` 不变）
#     * 设备域拆出「注塑机 / 辅机」对称命名（``machine_*`` → ``injection_*``）
#     * 材料域 ``polymer_*`` 提升为 ``material_manage`` + 新增 ``filler_*`` 子树
#     * 补齐原先零覆盖的业务域：工艺档案读写、智能调机、工艺移植、
#       规则中心、规则挖掘、报表导出
#     * 删除 3 条**后端无端点、前端无入口**的空码：
#       ``review_moldflow`` / ``review_trial_resume`` / ``review_problem_resume``
#
#   码名变更走 ``manage.py migrate_permission_codes``（幂等可重放）。
#
PERMISSIONS = [
    # ─────────────── 系统根节点 ───────────────
    make_perm("系统权限", "system_permission", type="menu", sort_order=1),

    # ═══════════════ 模具管理 module=mold ═══════════════
    make_perm("模具管理", "mold_manage", parent_code="system_permission", type="menu", sort_order=1, module="mold"),
    make_perm("模具列表", "mold_list", parent_code="mold_manage", type="menu", sort_order=1, module="mold"),
    make_perm("查看模具", "view_mold", parent_code="mold_list", sort_order=1, module="mold"),
    make_perm("新建模具", "create_mold", parent_code="mold_list", sort_order=2, module="mold"),
    make_perm("修改模具", "update_mold", parent_code="mold_list", sort_order=3, module="mold"),
    make_perm("删除模具", "delete_mold", parent_code="mold_list", sort_order=4, module="mold"),
    make_perm("项目列表", "project_list", parent_code="mold_manage", type="menu", sort_order=2, module="mold"),
    make_perm("查看项目", "view_project", parent_code="project_list", sort_order=1, module="mold"),
    make_perm("新建项目", "create_project", parent_code="project_list", sort_order=2, module="mold"),
    make_perm("修改项目", "update_project", parent_code="project_list", sort_order=3, module="mold"),
    make_perm("删除项目", "delete_project", parent_code="project_list", sort_order=4, module="mold"),

    # ═══════════════ 工艺管理 module=process ═══════════════
    make_perm("工艺管理", "process_manage", parent_code="system_permission", type="menu", sort_order=2, module="process"),

    # 工艺档案
    make_perm("工艺档案", "process_library", parent_code="process_manage", type="menu", sort_order=1, module="process"),
    make_perm("查看工艺档案", "view_process", parent_code="process_library", sort_order=1, module="process"),
    make_perm("新建工艺档案", "create_process", parent_code="process_library", sort_order=2, module="process"),
    make_perm("修改工艺档案", "update_process", parent_code="process_library", sort_order=3, module="process"),
    make_perm("删除工艺档案", "delete_process", parent_code="process_library", sort_order=4, module="process"),
    make_perm("归档调机结果", "archive_process", parent_code="process_library", sort_order=5, module="process"),
    make_perm("提交调机反馈", "feedback_process", parent_code="process_library", sort_order=6, module="process"),

    # 智能调机
    make_perm("智能调机", "tuning_manage", parent_code="process_manage", type="menu", sort_order=3, module="tuning"),
    make_perm("查看调机过程", "view_tuning", parent_code="tuning_manage", sort_order=1, module="tuning"),
    make_perm("初始化工艺参数", "initialize_process", parent_code="tuning_manage", sort_order=2, module="tuning"),
    make_perm("执行优化推理", "optimize_process", parent_code="tuning_manage", sort_order=3, module="tuning"),
    make_perm("查看缺陷位置契约", "view_position_contract", parent_code="tuning_manage", sort_order=4, module="tuning"),

    # 调机记录
    make_perm("调机记录", "tuning_history", parent_code="process_manage", type="menu", sort_order=2, module="tuning"),
    make_perm("查看调机记录", "view_tuning_record", parent_code="tuning_history", sort_order=1, module="tuning"),

    # 工艺移植
    make_perm("工艺移植", "transplant_manage", parent_code="process_manage", type="menu", sort_order=4, module="transplant"),
    make_perm("移植试算预览", "view_transplant", parent_code="transplant_manage", sort_order=1, module="transplant"),
    make_perm("移植结果落库", "save_transplant", parent_code="transplant_manage", sort_order=2, module="transplant"),

    # 规则中心（规则库 / 规则方法 / 规则关键字 / 专家规则 同属一个前端页面）
    make_perm("规则中心", "rule_manage", parent_code="process_manage", type="menu", sort_order=5, module="rule"),
    make_perm("查看规则库", "view_rule_library", parent_code="rule_manage", sort_order=1, module="rule"),
    make_perm("新建规则库", "create_rule_library", parent_code="rule_manage", sort_order=2, module="rule"),
    make_perm("修改规则库", "update_rule_library", parent_code="rule_manage", sort_order=3, module="rule"),
    make_perm("删除规则库", "delete_rule_library", parent_code="rule_manage", sort_order=4, module="rule"),
    make_perm("查看规则方法", "view_rule_method", parent_code="rule_manage", sort_order=5, module="rule"),
    make_perm("新建规则方法", "create_rule_method", parent_code="rule_manage", sort_order=6, module="rule"),
    make_perm("修改规则方法", "update_rule_method", parent_code="rule_manage", sort_order=7, module="rule"),
    make_perm("删除规则方法", "delete_rule_method", parent_code="rule_manage", sort_order=8, module="rule"),
    make_perm("查看规则关键字", "view_rule_keyword", parent_code="rule_manage", sort_order=9, module="rule"),
    make_perm("新建规则关键字", "create_rule_keyword", parent_code="rule_manage", sort_order=10, module="rule"),
    make_perm("修改规则关键字", "update_rule_keyword", parent_code="rule_manage", sort_order=11, module="rule"),
    make_perm("删除规则关键字", "delete_rule_keyword", parent_code="rule_manage", sort_order=12, module="rule"),
    make_perm("查看专家规则", "view_expert_rule", parent_code="rule_manage", sort_order=13, module="rule"),
    make_perm("新建专家规则", "create_expert_rule", parent_code="rule_manage", sort_order=14, module="rule"),
    make_perm("修改专家规则", "update_expert_rule", parent_code="rule_manage", sort_order=15, module="rule"),
    make_perm("删除专家规则", "delete_expert_rule", parent_code="rule_manage", sort_order=16, module="rule"),
    make_perm("规则晋升到公共库", "promote_rule", parent_code="rule_manage", sort_order=17, module="rule"),

    # 规则挖掘
    make_perm("规则挖掘", "mining_manage", parent_code="process_manage", type="menu", sort_order=6, module="mining"),
    make_perm("查看候选规则", "view_mining_rule", parent_code="mining_manage", sort_order=1, module="mining"),
    make_perm("审核通过候选规则", "approve_mining_rule", parent_code="mining_manage", sort_order=2, module="mining"),
    make_perm("驳回候选规则", "reject_mining_rule", parent_code="mining_manage", sort_order=3, module="mining"),

    # ═══════════════ 设备管理 module=equipment ═══════════════
    make_perm("设备管理", "equipment_manage", parent_code="system_permission", type="menu", sort_order=3, module="equipment"),
    make_perm("注塑机列表", "injection_list", parent_code="equipment_manage", type="menu", sort_order=1, module="equipment"),
    make_perm("查看注塑机", "view_injection", parent_code="injection_list", sort_order=1, module="equipment"),
    make_perm("新建注塑机", "create_injection", parent_code="injection_list", sort_order=2, module="equipment"),
    make_perm("修改注塑机", "update_injection", parent_code="injection_list", sort_order=3, module="equipment"),
    make_perm("删除注塑机", "delete_injection", parent_code="injection_list", sort_order=4, module="equipment"),
    make_perm("辅机列表", "auxiliary_list", parent_code="equipment_manage", type="menu", sort_order=2, module="equipment"),
    make_perm("查看辅机", "view_auxiliary", parent_code="auxiliary_list", sort_order=1, module="equipment"),
    make_perm("新建辅机", "create_auxiliary", parent_code="auxiliary_list", sort_order=2, module="equipment"),
    make_perm("修改辅机", "update_auxiliary", parent_code="auxiliary_list", sort_order=3, module="equipment"),
    make_perm("删除辅机", "delete_auxiliary", parent_code="auxiliary_list", sort_order=4, module="equipment"),

    # ═══════════════ 材料管理 module=material ═══════════════
    make_perm("材料管理", "material_manage", parent_code="system_permission", type="menu", sort_order=4, module="material"),
    make_perm("塑料列表", "polymer_list", parent_code="material_manage", type="menu", sort_order=1, module="material"),
    make_perm("查看塑料", "view_polymer", parent_code="polymer_list", sort_order=1, module="material"),
    make_perm("新建塑料", "create_polymer", parent_code="polymer_list", sort_order=2, module="material"),
    make_perm("修改塑料", "update_polymer", parent_code="polymer_list", sort_order=3, module="material"),
    make_perm("删除塑料", "delete_polymer", parent_code="polymer_list", sort_order=4, module="material"),
    make_perm("填充物列表", "filler_list", parent_code="material_manage", type="menu", sort_order=2, module="material"),
    make_perm("查看填充物", "view_filler", parent_code="filler_list", sort_order=1, module="material"),
    make_perm("新建填充物", "create_filler", parent_code="filler_list", sort_order=2, module="material"),
    make_perm("修改填充物", "update_filler", parent_code="filler_list", sort_order=3, module="material"),
    make_perm("删除填充物", "delete_filler", parent_code="filler_list", sort_order=4, module="material"),

    # ═══════════════ 报表导出 module=reporting ═══════════════
    make_perm("报表导出", "reporting_manage", parent_code="system_permission", type="menu", sort_order=5, module="reporting"),
    make_perm("导出工艺报表", "export_process", parent_code="reporting_manage", sort_order=1, module="reporting"),
    make_perm("导出列表数据", "export_list", parent_code="reporting_manage", sort_order=2, module="reporting"),
    make_perm("下载导出文件", "download_file", parent_code="reporting_manage", sort_order=3, module="reporting"),

    # ═══════════════ 权限管理 module=admin ═══════════════
    make_perm("权限管理", "permission_manage", parent_code="system_permission", type="menu", sort_order=6, module="admin"),

    # 公司管理
    make_perm("公司管理", "company_manage", parent_code="permission_manage", type="menu", sort_order=1, module="admin"),
    make_perm("查看公司", "view_company", parent_code="company_manage", sort_order=1, module="admin"),
    make_perm("新建公司", "create_company", parent_code="company_manage", sort_order=2, module="admin"),
    make_perm("修改公司", "update_company", parent_code="company_manage", sort_order=3, module="admin"),
    make_perm("删除公司", "delete_company", parent_code="company_manage", sort_order=4, module="admin"),

    # 部门管理
    make_perm("部门管理", "department_manage", parent_code="permission_manage", type="menu", sort_order=2, module="admin"),
    make_perm("查看部门", "view_department", parent_code="department_manage", sort_order=1, module="admin"),
    make_perm("新建部门", "create_department", parent_code="department_manage", sort_order=2, module="admin"),
    make_perm("修改部门", "update_department", parent_code="department_manage", sort_order=3, module="admin"),
    make_perm("删除部门", "delete_department", parent_code="department_manage", sort_order=4, module="admin"),

    # 角色管理
    make_perm("角色管理", "role_manage", parent_code="permission_manage", type="menu", sort_order=3, module="admin"),
    make_perm("查看角色", "view_role", parent_code="role_manage", sort_order=1, module="admin"),
    make_perm("新建角色", "create_role", parent_code="role_manage", sort_order=2, module="admin"),
    make_perm("修改角色", "update_role", parent_code="role_manage", sort_order=3, module="admin"),
    make_perm("删除角色", "delete_role", parent_code="role_manage", sort_order=4, module="admin"),

    # 用户管理
    make_perm("用户管理", "user_manage", parent_code="permission_manage", type="menu", sort_order=4, module="admin"),
    make_perm("查看用户", "view_user", parent_code="user_manage", sort_order=1, module="admin"),
    make_perm("新建用户", "create_user", parent_code="user_manage", sort_order=2, module="admin"),
    make_perm("修改用户", "update_user", parent_code="user_manage", sort_order=3, module="admin"),
    make_perm("删除用户", "delete_user", parent_code="user_manage", sort_order=4, module="admin"),
]


# =============================================================================
# 平台级公司常量
# =============================================================================
# 系统演示公司（用于产品试用/演示）
# - 所有游客/试用账号归属此公司
# - 超级管理员可通过「接管」操作其数据
# - 前端应在公司选择列表中过滤掉此公司（不要让用户切换到它）
SYSTEM_DEMO_COMPANY_CODE = "system_demo"
SYSTEM_DEMO_COMPANY_NAME = "系统演示"
