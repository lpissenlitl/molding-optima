# RBAC 权限码清单（草案 · 待拍板）

> **状态**：草案，未拍板。**本文件不改变任何运行时代码**，只定义口径与清单。
> **拍板前不要按本文批量改 `identity/const.py`** —— 改权限码会连带影响已入库的 `Permission` / `RolePermission` 绑定。
>
> **生成日期**：2026-12-04
> **代码基线**：`d2360a2` + A 批（CI 闸门）未提交改动
> **配套报告**：[product-maturity-report.md](./product-maturity-report.md) P0-4 条

---

## 一、现状事实（三侧核对，均已落到代码行）

### 1.1 后端：只有 3 个装饰器，**没有细粒度权限码入口**

`backend/identity/decorators.py`：

| 装饰器 | 判定依据 | 使用范围 |
|---|---|---|
| `require_login` | token 有效 | **绝大多数业务视图**（masterdata 全部、process 大部分、reporting） |
| `require_admin` | `is_superuser or is_tenant_admin` | identity 的 admin_* 视图、process 的 mining 视图 |
| `require_superuser` | `is_superuser` | process 的 rule-promotions、expert-rules |

**没有 `require_permission(permission_code)`。**

### 1.2 权限判定能力**已存在但零消费**（最关键的断裂）

`backend/identity/models/user.py`：

- `User.get_permissions()`（L91）—— 汇总用户直授 + 角色继承的权限码
- `User.has_permission(permission_code)`（L138）—— `permission_code in self.get_permissions()`

全项目 grep `has_permission(` 的结果：**只有定义，零调用点**。

⇒ 结论：**当前任何登录用户都能调用全部业务 API**，包括删除模具、改工艺档案、导出数据。租户隔离（`scope_by_tenant`）挡住了跨公司，但**没有挡住同一公司内的越权**。

### 1.3 前端：`meta.permission` 已声明但**守卫不读**

- `frontend/src/router/index.ts` 全文 366 行，**只有 `admin` 分组 5 条**声明了 `meta.permission`
  （`permission_manage` / `company_manage` / `department_manage` / `role_manage` / `user_manage`）
- 业务路由（模具 / 工艺 / 设备 / 材料）**零 permission 声明**
- `frontend/src/permission.ts` L56：守卫**只判断 `to.meta?.adminOnly === true`**
  （`adminOnly` 仅用于 `mining-rules` 2 条）

⇒ 结论：**菜单不按权限过滤**，只有"规则挖掘"这一个菜单靠 `adminOnly` 挡着。

### 1.4 权限码表：148 条中 **90 条是上游模板残留**（已于批次 2a 清理，详见 §6.3）

`backend/identity/const.py::PERMISSIONS`（L27-217）按 `module` 字段统计：

| module | 条数 | 状态 |
|---|---|---|
| system_permission（根） | 1 | 保留 |
| mold | 9 | 有效 |
| mold / project_list | 5 | 有效（项目归属在模具下） |
| **reservation（约机）** | **39** | **模板残留 —— 前端无路由、后端无视图** |
| **inventory（领料）** | **29** | **模板残留 —— 同上** |
| **trial（试模）** | **13** | **模板残留 —— 同上** |
| **cost（成本）** | **9** | **模板残留 —— 同上** |
| process | 4 | **严重不足**（见 §3） |
| machine（含 auxiliary） | 11 | 有效 |
| polymer | 6 | 有效 |
| **admin** | 21 | 有效（前端已声明 permission） |
| （已注释） | 11 | 死码 |

> **批次 2a 后的现状**：上表四个残留模块（90 条）与 11 条死码**已全部删除**，
> `PERMISSIONS` 从 147 条 → **57 条（57 个唯一码）**。上表保留为历史对照。

**核心业务动作零覆盖清单**：

- **填充物（filler）整个模块** —— 前端有 `material/filler/*` 4 个页面 + 后端 `fillers/` 3 个 URL，权限码 **0 条**
- **智能调机 / 优化** —— `process_optimize` 被注释掉
- **规则库 / 规则方法 / 专家规则 / 规则晋升 / 挖掘审核** —— `process_rule` 被注释掉，其余无码
- **工艺档案 CRUD** —— 只有 `process_list` / `process_entry` / `process_transplant` 3 条，无读/改/删分离
- **导出 / 报表** —— 无码（后端 `reporting/` 3 个导出端点）
- **文件中心** —— 无码

> **批次 2b 后的现状**：上列零覆盖项**已全部补齐**（除文件中心外）——
> 填充物 / 智能调机 / 规则中心四类资源 / 规则挖掘 / 工艺档案读写删分离 / 报表导出
> 均有对应的菜单码 + 操作码，详见 §6.4.2。
>
> **文件中心为何不设码**：`filecenter` 有后端 API 但**无前端页面**
> （前端没有文件中心入口）⇒ 按 §3.12「无入口不建码」处理，跟随登录态即可。

### 1.5 `Permission.sync_permissions()` 只增不删（批次 1 已修复）

`backend/identity/models/user.py` L288-298：只用 `update_or_create`，**从不删除**。

⇒ 一旦把 90 条残留码从 `PERMISSIONS` 里删掉，**数据库里的旧码会永久滞留**，角色授权界面仍会显示它们。

> **现状（批次 1 起）**：`sync_permissions()` 已补上失活清理段 ——
> 常量里删掉的码自动置 `is_active=False`（不物理删，保留可追溯），
> 授权界面数据源只取 `is_active=True` ⇒ 失活即隐藏。
> 本节保留为**问题背景**。

---

## 二、待拍板决策点（5 条）

> 这 5 条决定后，§3 的清单才能落地。**每条都给了推荐值**，不认可可改。
>
> **拍板进度**：D1 / D2 / D3 **已拍板**（见各条下方），D4 / D5 **仍待定**。

### D1. 权限码命名法

| 选项 | 说明 | 推荐 |
|---|---|---|
| **A. 沿用模板** `review_/add_/update_/delete_` + 现有码 | 改动最小，但 `review_` 语义模糊（"评审"还是"查看"？） | |
| **B. 规范化** `view_/create_/update_/delete_` | 语义清晰、与 HTTP 方法一一对应 | **✅ 推荐** |
| **C. 资源动词式** `mold:read` / `mold:create` | 表达力最强，但与现有 `parent_code` 树形结构不兼容 | |

> **影响**：选 B 意味着 `review_mold → view_mold` 等 ~57 条要重命名 ⇒ 需要一条迁移脚本改 `RolePermission` 绑定。
> **建议**：选 B，**一次性迁移**（见 §6 批次 2）。

> ✅ **已拍板：D1-B（规范化 `view_/create_/update_/delete_`）**。
> **实施批次：2b**（本轮 2a 不动任何现存码，故不在 2a 实施）。

### D2. 粒度：菜单码 + 操作码 两层？

| 选项 | 说明 | 推荐 |
|---|---|---|
| **A. 只有操作码** | 最简，但菜单可见性需要"能读列表"的代理判断，逻辑绕 | |
| **B. 菜单码 + 操作码** | 菜单码 = 路由可见性；操作码 = 按钮/接口鉴权。**前端守卫只认菜单码**，后端只认操作码 | **✅ 推荐** |
| **C. 三层**（模块 / 菜单 / 操作） | 层级清晰但 `parent_code` 树已承载模块菜单关系，重复 | |

> 选 B 时，`process_manage`（菜单）与 `process_record_view`（操作）并存不冲突。

> ✅ **已拍板：D2-B（菜单码 + 操作码两层）** —— 前端守卫只认菜单码，后端只认操作码。
> **实施批次：2b**。

### D3. 模板残留 90 条：删还是留？

| 选项 | 说明 | 推荐 |
|---|---|---|
| **A. 物理删除** | 干净，但需同步清理 `RolePermission` 与历史 `Permission` | |
| **B. 保留但置 `is_active=False`** | `sync_permissions()` 补一段"未在 PERMISSIONS 中的码自动失活" ⇒ 授权界面不再显示，但历史数据保留可追溯 | **✅ 推荐** |
| **C. 原样留着** | 授权界面会继续出现 90 个无实现的菜单，运营会困惑 | |

> ✅ **已拍板：D3-B（保留但置 `is_active=False`）** —— 实际做法比推荐更彻底：
> **从常量里删掉 + 库里失活**（常量里不存在的码不可能再落库），
> 这正是批次 1 的失活清理 + 批次 2a 的常量清理共同实现的。
> **已完成，详见 §6.3。**

### D4. 平台级资产（公共规则库 / 专家规则 / 规则晋升）用权限码还是 `require_superuser`？

| 选项 | 说明 | 推荐 |
|---|---|---|
| **A. 继续用 `require_superuser`** | 零改动，但"谁能晋升规则"不可配置、不可审计 | |
| **B. 换成权限码**（如 `rule_promote`） | 可配置、可审计；但需保证"只有平台超管角色持有该码" | **✅ 推荐**（与 B 并行：`require_superuser` 保留为兜底） |

### D5. 权限码与"公司管理员"的关系

现状：`require_admin`（`is_tenant_admin`）与权限码是**两条并行的鉴权轴**，可组合也可能互相打架。

| 选项 | 说明 | 推荐 |
|---|---|---|
| **A. 并行**：权限码管细粒度，`require_admin` 管管理面 | 改动小 | |
| **B. 权限码完全覆盖**，`require_admin` 降级为"拥有 `admin_*` 全部码"的派生判断 | 单一真相源，但改造面大 | **✅ 推荐（长期）** |

> **短期建议**：选 A —— 权限码先补业务动作，`admin_*` 那套（公司/组织/角色/用户）继续用 `require_admin`；
> 等权限码体系跑顺，再把 `require_admin` 改成派生判断（D5-B）。

---

## 三、目标权限码清单（按模块）

> 命名采用 **D1-B**（`view_/create_/update_/delete_`）+ **D2-B**（菜单码 + 操作码）。
> `module` 字段沿用现有约定（`mold` / `process` / `machine` / `polymer` / `admin` / …）。

### 3.1 模具管理 `module=mold`（改造现有 9 条）

| 权限码 | 类型 | 对应前端 | 对应后端 |
|---|---|---|---|
| `mold_manage` | menu | `/mold` 父路由 | — |
| `mold_list` | menu | `/mold/list` | `GET molds/` |
| `view_mold` | action | 列表/详情查看 | `GET molds/<id>/` |
| `create_mold` | action | 新建模具 | `POST molds/` |
| `update_mold` | action | 编辑模具 | `PUT molds/<id>/` |
| `delete_mold` | action | 删除 / 批量删除 | `DELETE molds/<id>/`、`POST molds/actions/batch-delete/` |
| `view_moldflow` | action | 查看模流数据 | （前端无入口，后端需确认） |
| `view_trial_history` | action | 查看试模履历 | （同上） |
| `view_issue_history` | action | 查看问题点履历 | （同上） |

> 后 3 条需**先确认后端是否有对应端点**；无端点则一并删除（避免再造空码）。

### 3.2 项目管理 `module=project`（**从 mold 拆出独立模块**）

| 权限码 | 类型 | 对应前端 | 对应后端 |
|---|---|---|---|
| `project_manage` | menu | `/mold` 父路由（子菜单） | — |
| `project_list` | menu | `/mold/project/list` | `GET projects/` |
| `view_project` | action | 详情 | `GET projects/<id>/` |
| `create_project` | action | 新建 | `POST projects/` |
| `update_project` | action | 编辑 | `PUT projects/<id>/` |
| `delete_project` | action | 删除 / 批量删除 | `DELETE projects/<id>/`、`POST projects/actions/batch-delete/` |

### 3.3 设备管理 `module=equipment`（**拆分注塑机 / 辅机**）

| 权限码 | 类型 | 对应前端 | 对应后端 |
|---|---|---|---|
| `equipment_manage` | menu | `/equipment` 父路由 | — |
| `injection_manage` / `injection_list` | menu | `/equipment/injection/list` | `GET injection-machines/` |
| `view_injection` / `create_injection` / `update_injection` / `delete_injection` | action | 列表/新建/编辑/复制/删除 | `injection-machines/*` |
| `auxiliary_manage` / `auxiliary_list` | menu | `/equipment/auxiliary/list` | `GET auxiliary-equipments/` |
| `view_auxiliary` / `create_auxiliary` / `update_auxiliary` / `delete_auxiliary` | action | 列表/新建/编辑/复制/删除 | `auxiliary-equipments/*` |

### 3.4 材料管理 `module=material`（**新增 filler，整模块从零建**）

| 权限码 | 类型 | 对应前端 | 对应后端 |
|---|---|---|---|
| `material_manage` | menu | `/material` 父路由 | — |
| `polymer_manage` / `polymer_list` | menu | `/material/polymer/list` | `GET polymers/` |
| `view_polymer` / `create_polymer` / `update_polymer` / `delete_polymer` | action | 列表/新建/编辑/复制/删除 | `polymers/*` |
| **`filler_manage` / `filler_list`** | menu | `/material/filler/list` | `GET fillers/` |
| **`view_filler` / `create_filler` / `update_filler` / `delete_filler`** | action | 列表/新建/编辑/复制/删除 | `fillers/*` |

### 3.5 工艺档案 `module=process`

| 权限码 | 类型 | 对应前端 | 对应后端 |
|---|---|---|---|
| `process_manage` | menu | `/process` 父路由 | — |
| `process_library` | menu | `/process/library` | `GET processes/records/` |
| `view_process` | action | 档案详情 / 参数树 / 调机历史 | `GET processes/records/<id>/`、`parameter-tree/`、`history/` |
| `create_process` | action | 新建工艺档案 | `POST processes/records/` |
| `update_process` | action | 编辑档案、追加版本、克隆轮次 | `POST processes/records/<id>/parameters/`、`clone-round/` |
| `delete_process` | action | 档案删除 / 批量删除 | `DELETE processes/records/<id>/`、`batch-delete/` |
| `archive_process` | action | 调机结果归档为独立档案 | `POST processes/records/actions/archive/` |
| `feedback_process` | action | 人工调机反馈 | `POST processes/parameters/<id>/tuning-feedback/` |

### 3.6 智能调机 `module=tuning`

| 权限码 | 类型 | 对应前端 | 对应后端 |
|---|---|---|---|
| `tuning_manage` | menu | `/process/optimization` | — |
| `tuning_history` | menu | `/process/optimization/history` | `GET processes/records/`（历史视图） |
| `view_tuning` | action | 调机记录查看 | — |
| `initialize_process` | action | 从主数据建初始参数 | `POST processes/algorithms/initialize/`、`initialize-from-condition/`、`initialize-from-provided/` |
| `optimize_process` | action | 执行优化推理 | `POST processes/algorithms/optimize/` |
| `view_position_contract` | action | 缺陷位置契约（只读） | `GET processes/algorithms/position-contract/` |

### 3.7 工艺移植 `module=transplant`

| 权限码 | 类型 | 对应前端 | 对应后端 |
|---|---|---|---|
| `transplant_manage` | menu | `/process/transplant` | — |
| `view_transplant` | action | 移植试算预览 | `POST processes/algorithms/transplant/` |
| `save_transplant` | action | 移植结果落库 | `POST processes/algorithms/transplant/save/` |

### 3.8 规则中心 `module=rule`

| 权限码 | 类型 | 对应前端 | 对应后端 |
|---|---|---|---|
| `rule_manage` | menu | `/process/rules` | — |
| `rule_library` | menu | 规则库列表 | `GET processes/rule-libraries/` |
| `view_rule_library` | action | 规则库详情 | `GET processes/rule-libraries/<id>/` |
| `create_rule_library` / `update_rule_library` / `delete_rule_library` | action | 规则库 CRUD | `rule-libraries/*` |
| `view_rule_method` / `create_rule_method` / `update_rule_method` / `delete_rule_method` | action | 规则方法 CRUD | `processes/rules/methods/*` |
| `view_rule_keyword` / `create_rule_keyword` / `update_rule_keyword` / `delete_rule_keyword` | action | 规则关键字 CRUD | `processes/rules/keywords/*` |
| `view_expert_rule` | action | 专家规则（只读，平台资产） | `GET processes/expert-rules/` |
| `promote_rule` | action | 规则晋升到公共库（**平台级**，见 D4） | `POST processes/rule-promotions/` |

### 3.9 规则挖掘 `module=mining`（**从 `adminOnly` 迁到权限码**）

| 权限码 | 类型 | 对应前端 | 对应后端 |
|---|---|---|---|
| `mining_manage` | menu | `/process/mining-rules` | — |
| `view_mining_rule` | action | 候选规则列表/详情 | `GET processes/mining-rules/` |
| `approve_mining_rule` | action | 审核通过 | `POST .../approve/` |
| `reject_mining_rule` | action | 审核驳回 | `POST .../reject/` |

> 迁移后前端 `adminOnly: true` 可保留为**兜底**（双保险），但主判定改用 `permission: 'mining_manage'`。

### 3.10 报表导出 `module=reporting`（**新增**）

| 权限码 | 类型 | 对应后端 |
|---|---|---|
| `reporting_manage` | menu | — |
| `export_process` | action | `POST` 工艺导出（`reporting/views.py` L25） |
| `export_list` | action | 列表导出（L37） |
| `download_file` | action | 文件下载（L49） |

### 3.11 权限管理 `module=admin`（保留现有 21 条，仅改名对齐）

`permission_manage` / `company_*` / `department_*` / `role_*` / `user_*` —— 前端已声明 `meta.permission`，改造时**保持码名不变**（否则要同步改路由）。

### 3.12 待确认（**先别建码**）

| 候选码 | 待确认点 |
|---|---|
| `view_moldflow` / `view_trial_history` / `view_issue_history` | 后端是否有对应端点？无则删 |
| `select_option` | `GET selection-options/`（远程搜索建议）—— 几乎所有页面都要用，**可能应作为"登录即有"的公共能力**，不设独立码 |
| 文件中心 `filecenter/*` | 是否有独立前端页面？若仅内部使用，建议不设码（跟随登录态） |

---

## 四、模板残留 90 条清理清单

**建议按 D3-B 处理**：从 `PERMISSIONS` 常量里删除这 90 条，同时给 `sync_permissions()` 增加"不在常量里的码自动 `is_active=False`"。

| module | 条数 | 码举例 |
|---|---|---|
| `reservation` | 39 | `reservation_board` / `trial_approval_bz` / `readiness_overview` / `mold_handover` … |
| `inventory` | 29 | `material_list` / `matrequisition_list` / `material_purchase` / `packaging_material_list` … |
| `trial` | 13 | `trial_dashboard` / `trial_plan` / `transfer_trial` / `operate_rollback` … |
| `cost` | 9 | `time_standard_list` / `trail_costing_list` / `return_material_in_costing_list` … |

另有 **11 条已注释的死码**（`process_optimize` / `process_rule` / `assist_tools` 系列 / `defect` 系列）—— 直接删除注释。

---

## 五、接线方案（闸门怎么真正生效）

### 5.1 后端：新增 `require_permission`

```python
# backend/identity/decorators.py（新增）
def require_permission(*permission_codes: str):
    """权限码校验（包含登录校验）。任一命中即放行。"""
    @wraps(func)
    def wrapper(*args, **kwargs):
        user = _authenticate_request(args[0])
        if not any(user.has_permission(code) for code in permission_codes):
            raise BizException(ERROR_USER_PERMISSION_DENIED, "缺少权限: " + "/".join(permission_codes))
        return func(*args, **kwargs)
    return wrapper
```

用法（**装饰器叠在 `require_login` 之上**，或直接用 `require_permission` 它已含登录校验）：

```python
@method_decorator(require_permission("delete_mold"))
class MoldDetailView(BaseView):
    ...
```

**注意**：`BaseView` 的 `dispatch` 统一挂装饰器 ⇒ **一个 View 只能挂一个权限码**。
对于「GET 列表要 `view_x`、POST 要 `create_x`、DELETE 要 `delete_x`」的 List/Detail View，**需要按 HTTP 方法分派**：
建议在 `BaseView.dispatch` 里按 `request.method` 查一张 `{方法 → 权限码}` 表，或在各 View 的 `get/post/put/delete` 方法上分别装饰。

### 5.2 前端：守卫消费 `meta.permission`

```ts
// frontend/src/permission.ts
const required = to.meta?.permission as string | undefined
if (required && !userStore.hasPermission(required)) return next({ path: '/404' })
```

- `userStore` 需暴露 `hasPermission(code)`（用户信息接口已返回 `permissions` 数组，见 `user_service.py` L315）
- 侧边栏过滤：菜单生成处按 `meta.permission` 过滤（路由即菜单唯一真理源，**过滤点在 sidebar 组件**，不改路由表）
- `adminOnly` 保留为兜底判断（`required || adminOnly`）

### 5.3 `sync_permissions()` 增加失活清理

```python
# backend/identity/models/user.py L288 附近
# 1) 同步 PERMISSIONS 里的码（现有逻辑）
# 2) 把不在 PERMISSIONS 里的旧码置为 is_active=False（不物理删，保留可追溯）
```

> 这一步**必须**在删残留码之前完成，否则授权界面会继续显示 90 个空菜单。

---

## 六、落地批次建议（拍板后按序执行）

| 批次 | 内容 | 风险 | 可独立验收 |
|---|---|---|---|
| **1** | 补 `require_permission` 装饰器 + `sync_permissions` 失活清理；**不改任何业务码** | 低 | 新增单测；现有 541 个用例全绿（**已完成，见 §6.2**） |
| **2a** | **清残留**：删 90 条模板残留码 + 11 条注释死码；同步 `init_demo` 角色清单。**不改任何现存有效码** | 低 | 3 组共 10 例新护栏；常量唯一 / 无孤儿 / 角色清单对齐（**已完成，见 §6.3**） |
| **2b** | **常量重写 + 迁移**：按 D1 规范化为 `view_/create_/update_/delete_`、按 D2 拆菜单码/操作码，补齐 filler / 规则中心 / 报表导出等缺失模块；写迁移脚本改 `RolePermission` 绑定 | **中高**（涉及已入库数据 + 前端联动） | 迁移脚本可重放；`init_platform` 幂等重跑后授权界面与文档一致（**已完成，见 §6.4**） |
| **3** | 后端接线：业务视图逐个挂 `require_permission` | 中 | 每个模块补一条"无权限 ⇒ 403"的护栏（**暂缓** —— 见 §6.4.8） |
| **4** | 前端接线：路由补 `meta.permission` + 守卫消费 + 侧边栏过滤 | 中 | 截图验证不同角色菜单差异（**暂缓** —— 见 §6.4.8） |

**批次 1 与批次 2 可并行启动**（1 只加能力不改码）。
**批次 2a 已完成**（只删、只失活，不动有效码 ⇒ 风险低）；
**2b 才是真正的重写**（改码名 ⇒ 必须配迁移脚本）。

---

## 六之二、批次 1 实施结果（已完成）

> 落地日期：批次 1 已完成，**能力就绪但未启用**（按约定：不加权限码、不限制权限）。

### 6.2.1 落地的三处代码

| 文件 | 变更 |
|---|---|
| `backend/identity/decorators.py` | 新增 `require_permission(*permission_codes)`：多码 **OR** 语义；空参数退化为「仅登录校验」；不特判超管/租户管理员（展开逻辑已在 `User.get_permissions()` 里） |
| `backend/identity/models/user.py` | `sync_permissions()` 增加**失活清理**段：常量里已移除的旧码 ⇒ `is_active=False`，**不物理删**（保留记录可追溯） |
| `backend/_moldx/settings/base.py` | 新增 `RBAC_ENFORCEMENT_ENABLED = False`（全局开关） |

### 6.2.2 开关语义（这就是「现在不限制权限」的实现方式）

| `RBAC_ENFORCEMENT_ENABLED` | 行为 |
|---|---|
| `False`（**当前默认**） | **影子模式**：无权限码时只打 `warning` 日志（记录本应被拦截的访问），**照常放行** ⇒ 业务行为与批次 1 之前完全一致 |
| `True` | **真正拦截**：无任一权限码 ⇒ 403（`ERROR_USER_PERMISSION_DENIED`） |

> 为什么做成配置开关而不是「先不加装饰器」：
> 开关关闭时装饰器**可以先挂到视图上**，跑一轮就能从日志里看到「若开启会拦掉谁」的影响面；
> 等权限码配齐（批次 2/3）再把开关一拧即可，**不需要再做一轮代码改动**。

### 6.2.3 验收方式

- 护栏：`backend/tests/pytest/test_rbac_permission.py`（**14 例**；批次 2a 后 **14 例全 passed** —— 原 xfail 锚点已转正）
  - **A 组**（8 例）：装饰器机制本身 —— 无 token 被拒 / 有权放行 / 开关开启时拒权 / 影子模式放行且留日志 / 多码 OR / 空参退化 / 超管放行 / 失活码不授予；
  - **B 组**（4 例）：`sync_permissions` 失活清理 —— 旧码被失活且记录保留 / 常量码保持启用 / 被手动失活的常量码被拉回 / 幂等；
  - **C 组**（1 例）：**「不限制权限」的直接证据** —— 一个 `get_permissions() == []` 的普通用户，访问 `GET /api/molds/` 依然 200；
  - **重复码检测**（1 例）：批次 2a 已修好 ⇒ 从 xfail 锚点转为正式断言（详见 §6.2.4）。
- 回归（批次 1 当时）：全量 pytest **541 → 554 passed**（+2 skipped +1 xfailed，无回归）；**7 个护栏脚本全 exit=0**。

### 6.2.4 本批次的新发现（已随批次 2a 解决）

`PERMISSIONS` 常量里 **存在重复 code**（实测：常量 **147 条**，唯一 code 只有 **146** 个）：

```python
# backend/identity/const.py
L167  make_perm("查看试模工时", "review_standard_list", parent_code="time_standard_list", ...)
L172  make_perm("查看试模成本", "review_standard_list", parent_code="trail_costing_list",  ...)
```

同一个 code 挂在两个不同父菜单下 ⇒ `Permission.code` 是 `unique=True`，
`update_or_create` 时**后一条覆盖前一条**的 `name` / `parent_code`。

**开发库实测**（`molding_optima`，146 条权限）：

```
常量: [('查看试模工时', 'review_standard_list', 'time_standard_list'),
       ('查看试模成本', 'review_standard_list', 'trail_costing_list')]
库里: [{'code': 'review_standard_list', 'name': '查看试模成本',
        'parent_code': 'trail_costing_list', 'module': 'cost'}]
```

⇒ **「查看试模工时」这条权限在权限表里已经不存在了**（被「查看试模成本」覆盖），
「试模工时」菜单底下**没有任何查看子项**。这是**已存在的缺陷**（非本批次引入），
只是写护栏时暴露出来。

- 本批次**不动常量**（用户明确要求不改任何权限码）；
- 已在测试里留了 `xfail(strict=True)` 锚点 `test_permission_constant_has_no_duplicate_codes`
  ⇒ 批次 2 修好常量后该用例会 **XPASS 并失败**，强制回头摘标记；
- 修法建议（批次 2）：把「查看试模成本」改成独立码（如 `review_trail_costing_list`），
  并写迁移脚本同步 `RolePermission` 绑定；
  同时**核对「查看试模工时」是否需要补回**，否则该菜单不可授权。

> ✅ **批次 2a 已处理（不需要专门迁移脚本）**：重复码的**两个父菜单
> （`time_standard_list` 试模工时 / `trail_costing_list` 试模成本）本身都属于
> `cost` / `trial` 残留模块**，整段随 2a 一起删除 ⇒ 重复码随之消失。
>
> 后果要说明白：**「查看试模工时」这条权限没有被"修回"** ——
> 因为对应的菜单模块（试模工时）本项目从未实现，
> 恢复它等于凭空造一个点进去是空的菜单。
> 若 2b 真的要上「试模工时 / 试模成本」模块，需按 D1/D2 口径**重新设计**这两个码。
>
> `xfail(strict=True)` 锚点已**摘除**，该用例转为正式断言
> （见 `backend/tests/pytest/test_rbac_permission.py::test_permission_constant_has_no_duplicate_codes`）。

### 6.2.5 失活清理对现有数据的影响面（实测）

开发库 `molding_optima` 实测：

| 指标 | 值 |
|---|---|
| 常量条数 / 唯一码 | 147 / 146 |
| 库内权限总数 / 其中 active | 146 / 146 |
| **将被失活清理掉的码** | **0** |

⇒ 当前开发库里**不存在**「常量里已删、库里还留着」的残留码，失活清理在现有数据上是**零影响**。
失活清理的价值在于**防止以后再出现滞留**（删常量里的码后，下次 `init_platform` 自动失活）。

### 6.2.6 批次 3 接线的灰度步骤（接线时照做）

1. 先给业务视图挂 `@require_permission(...)`，**保持 `RBAC_ENFORCEMENT_ENABLED = False`**；
2. 跑一轮真实流量 / 回归，看日志里 `[RBAC 影子模式]` 出现的用户与接口；
3. 按日志补齐权限码（缺口回填到 `PERMISSIONS` 常量 + 角色授权）；
4. 确认日志干净后，把开关置 `True`；
5. 开关置 `True` 必须在闸门里加一条「开关开启 ⇒ 无权用户 403」的护栏，防止后续重构把装饰器摘掉。

---

## 六之三、批次 2a 实施结果（已完成）

> 落地日期：批次 2a 已完成。**只删不改** —— 不新增码、不改名、不动任何现存的、有效码。

### 6.3.1 范围与边界

| 做 | 不做 |
|---|---|
| 删 90 条「上游模板残留」权限码（`reservation` / `inventory` / `trial` / `cost`） | 不删任何现存的、有效码 |
| 删 11 条已注释的死码 | 不新增任何权限码 |
| `sort_order` 重排为连续（删段后不留空洞） | 不改任何码的 `name` / `parent_code` / `type` / `module` / `tier_level` |
| 同步 `init_demo` 的角色授权清单 | 不做重命名（那是 2b） |
| 修 `init_platform` 里提到已删模块的过时文案 | 不动前端路由与守卫（那是 4b） |

**「残留」的定义（有取证）**：这四个 module 在**前端 router 无路由**、**后端无视图/URL**，
全仓唯一的真实字面量引用点是 `init_demo.py` 的角色清单（已同步）。
`check_report` / `trial_plan` 这类同名词经核实是**局部变量名**与**字段名前缀**，非权限码引用。

### 6.3.2 落地的五处代码

| 文件 | 变更 |
|---|---|
| `backend/identity/const.py` | 删 90 条残留码 + 11 条注释死码；`sort_order` 重排 6 条；文件头新增「权限码清单（真相源）」说明块（含清理历史） |
| `backend/bootstrap/management/commands/init_demo.py` | 5 个角色（工程师/班组长/质检员/销售/采购）授权清单同步 + `description` 补全 + 顶部新增「码必须与常量对齐」警示注释 |
| `backend/bootstrap/management/commands/init_platform.py` | 过时文案修正：「200+ 条权限」→「以 `const.PERMISSIONS` 为准」；「mold / reservation / process 等」→「mold / process / machine / polymer 等」 |
| `backend/tests/pytest/test_rbac_permission.py` | 摘掉 `xfail(strict=True)` 标记，重复码用例转为**正式断言** |
| `backend/tests/pytest/test_rbac_cleanup.py` | **新增**（10 例）：A 组常量层 4 例 / B 组角色清单层 3 例 / C 组数据层 3 例 |

### 6.3.3 常量层前后对比（实测）

| 指标 | 批次 2a 前 | 批次 2a 后 |
|---|---|---|
| `PERMISSIONS` 条目数 | 147 | **57** |
| 唯一 code 数 | 146（`review_standard_list` 重复） | **57（无重复）** |
| 残留码（reservation 39 / inventory 29 / trial 13 / cost 9） | 90 | **0** |
| 注释死码 | 11 | **0** |
| 孤儿 parent（`parent_code` 指向不存在的码） | 0 | **0** |
| 保留码的**非 `sort_order` 字段**变更数 | — | **0（逐一核对未变）** |
| `sort_order` 重排条数 | — | 6（`process_manage` 5→2、`process_entry` 4→2、`process_transplant` 5→3、`machine_manage` 6→3、`polymer_manage` 7→4、`permission_manage` 10→5） |

**保留后的 57 条分布**：`system_permission`（根）1 / `mold` 14 / `process` 4 /
`machine` 11 / `polymer` 6 / `admin` 21。

### 6.3.4 端到端效果验证（临时库还原历史状态后实测）

验证方法：从 `git HEAD` 取**批次 2a 之前**的旧常量，把 89 条残留码重新灌回空库并置为 active、
给一个角色绑上全部 89 条，再跑同步链，验证数据层真实效果。

| 检查项 | 结果 |
|---|---|
| 残留码全部被 `sync_permissions()` 失活 | ✅ 仍 active 的 = **0** 条 |
| 旧码记录保留（可追溯，不物理删） | ✅ 库中仍存在 **89** 条 |
| 保留码不受影响 | ✅ **57 / 57** 仍 active |
| `role.get_permissions()` 不再返回残留码 | ✅ 残留码 **0** 条 |
| `user.has_permission(残留码)` | ✅ **False** |
| 授权界面数据源（`get_permission_index_map_cache()`） | ✅ **57** 条，无空菜单 module |
| `init_demo` 双向同步清理角色残留绑定 | ✅ engineer：**89 → 0** |
| `init_platform` 双向同步清理角色残留绑定 | ✅ guest：**89 → 0**（日志「删除 89 条」） |

> **为什么不需要额外写迁移脚本**：批次 1 的失活清理已把残留码从**鉴权链路**里摘掉
> （`Role.get_permissions()` 的 `Exists` 过滤 + 授权界面只取 `is_active=True`），
> 而**物理清理**由两个播种命令的双向同步（`to_remove = existing - target`）自动完成 ⇒
> 重跑一次 `init_platform` + `init_demo` 即可，**无需手写迁移**。

**开发库实测**（`molding_optima`，批次 2a 后已实际执行 `migrate` + `init_platform` + `init_demo`）：

| 指标 | 执行前 | 执行后 |
|---|---|---|
| 权限表总行数 | 146 | 146（**不物理删**，可追溯） |
| 其中 `is_active=True` | 146 | **57**（= 常量里的 57 条） |
| 残留码 `is_active=True` | **89** | **0** |
| `RolePermission` 绑定行 | 330 | **120** |
| 指向失活码的绑定行 | 210 | **0** |

执行日志要点：
- `init_platform`：失活 **89** 条；游客角色权限同步「总 18 条，新增 0 条，**删除 35 条**」；
- `init_demo`：租户管理员 57（删 89）/ 工程师 23（删 11）/ 班组长 6（删 25）/
  质检员 6（删 15）/ 销售 6（删 11）/ 采购 4（删 24）
  ⇒ 合计删除 **175** 条；**175 + 35 = 210**，与执行前统计的残留绑定行数完全吻合。

> 顺带发现并修复：开发库**欠了一次 migration**（`identity.0003_company_storage_quota` 未应用，
> 报 `Unknown column 'identity_company.storage_quota_bytes'`）⇒ 已补跑 `migrate`
> （纯加 3 个可空列，无数据风险）。该问题与批次 2a 无关，是先前遗留。

**回归结果**：

- pytest：554 → **565 passed**、2 skipped（+10 例新护栏，+1 例 xfail 转正，无回归）；
- **7 个护栏脚本全 exit=0**（播种链按 CI 顺序跑完：7 个 `init_*` + `init_demo_process --count 2`）。

### 6.3.5 副作用：四个演示角色能力被削薄（需在 2b 重新设计）

`init_demo` 实测的各角色权限数（`init_demo` 输出）：

| 角色 | 权限数 | 备注 |
|---|---|---|
| 租户管理员 | 57 | `all_active` 策略，未受影响 |
| 工程师 | 23 | 主要承压方（原本含 mold / project / process / machine / polymer 全套） |
| 班组长 | 6 | 仅剩模具 + 机器查看 |
| 质检员 | 6 | 仅剩模具 + 工艺查看 |
| 销售 | 6 | 仅剩模具 + 项目查看 |
| 采购 | 4 | **仅剩材料查看** —— 角色名与实际能力已明显脱节 |

⇒ 角色与 demo 账号本身**保留未删**，但「班组长 / 质检员 / 销售 / 采购」四个角色现在只有 3~5 条业务权限，
已经不像一个真实岗位。**这一项归 2b 一并重设计**（与 §3 的目标清单对齐后重新分配）。

> **已在 2b 重设计完成**（见 §6.4.4）：四个角色分别回到 27 / 15 / 6 / 9 条，
> 并新增「工艺工程师」角色（33 条）承接工艺域。

### 6.3.6 批次 2b 待办（口径已拍板，**已实施 —— 见 §6.4**）

按已拍板的 **D1-B（`view_/create_/update_/delete_`）** 与 **D2-B（菜单码 + 操作码两层）**：

1. **重命名**：`review_` → `view_`、`add_` → `create_`（`update_` / `delete_` 保持不变）；
2. **拆两层**：菜单码（前端守卫只认）+ 操作码（后端只认）；
3. **补齐缺失模块**（§1.4 的「核心业务动作零覆盖清单」）：
   填充物 filler / 规则库·规则方法·专家规则·规则晋升·挖掘审核 /
   工艺档案 CRUD 读写删分离 / 报表导出 / 文件中心 / 智能调机与优化；
4. **写迁移脚本**：同步改 `RolePermission` 绑定（可重放）；
5. **重设计演示角色**：按新清单重新分配四个被削薄的角色（见 §6.3.5）；
6. **前端对齐**：`meta.permission` 与新码同步（正式接线归批次 4）。

---

## 六之四、批次 2b 实施结果（已完成）

> 落地口径：**D1-B（`view_/create_/update_/delete_`）+ D2-B（菜单码 + 操作码两层）**。
> 常量表全表重写 **147 → 57（2a 后）→ 99 条**，并配迁移脚本同步已入库的 `RolePermission` 绑定。
>
> **用户前提**：权限管理在本项目**实际业务中使用程度低** ⇒ 一次改干净的迁移风险可控。

### 6.4.1 范围与边界

| 做 | 不做（留给后续批次） |
|---|---|
| 常量表全表重写为 99 条（命名规范化 + 两层粒度 + 补齐缺失域） | 不给业务视图挂 `require_permission`（**批次 3**） |
| 写迁移脚本改写已入库的 `RolePermission` 绑定（幂等可重放） | 不改前端路由的 `meta.permission` 声明（**批次 4**） |
| 重设计 7 个演示角色的权限清单（新增「工艺工程师」） | 不新增 / 不删除任何业务角色，不改业务逻辑与数据库结构 |
| 前端 12 处旧码**跟随改名**（纯机械同步，不新增接线） | 不动 `filecenter`（无前端页面 ⇒ 不建码） |

> **边界澄清（容易误解，务必记住）**：菜单码**不会**变成前端菜单 ——
> 侧边栏只从 `frontend/src/router` 生成；权限表里的 `type="menu"` 只用于
> **授权界面的树形分组**。同理，`type="button"` 的操作码对应后端接口鉴权与前端按钮显隐。

### 6.4.2 新清单全貌（99 条 = 23 菜单码 + 76 操作码）

| module | 菜单码（`type=menu`） | 操作码（`type=button`） | 小计 |
|---|---|---|---|
| （根） | system_permission | — | 1 |
| mold | mold_manage / mold_list / project_list | 模具 4 + 项目 4 | 11 |
| process | process_manage / process_library | 读/建/改/删 + archive_process + feedback_process | 8 |
| tuning | tuning_manage / tuning_history | view_tuning / initialize_process / optimize_process / view_position_contract / view_tuning_record | 7 |
| transplant | transplant_manage | view_transplant / save_transplant | 3 |
| rule | rule_manage | 规则库·规则方法·规则关键字·专家规则 各 4 + promote_rule = 17 | 18 |
| mining | mining_manage | view_mining_rule / approve_mining_rule / reject_mining_rule | 4 |
| equipment | equipment_manage / injection_list / auxiliary_list | 注塑机 4 + 辅机 4 | 11 |
| material | material_manage / polymer_list / filler_list | 塑料 4 + 填充物 4 | 11 |
| reporting | reporting_manage | export_process / export_list / download_file | 4 |
| admin | permission_manage + company/department/role/user_manage | 四类各 4（view/create/update/delete）= 16 | 21 |
| **合计** | **23** | **76** | **99** |

**相比 2a 的 57 条，净增 42 条**，增的全是原先零覆盖的业务动作（填充物 / 智能调机 /
调机记录 / 工艺移植 / 规则中心 / 规则挖掘 / 工艺档案写删分离 / 报表导出）。

**D2-B 的硬约束（已写进护栏）**：一个操作码**必须**与它的菜单码同时授予，
否则 `build_permission_tree` 只会把 `parent_code` 在可见集合里的节点挂到父下 ⇒
该操作码在授权界面变成孤立根节点。

### 6.4.3 改名映射（24 条）与废弃解绑（3 条）

`manage.py migrate_permission_codes` 内置两张表：

**RENAME_MAP（24 条）** —— 按域分三组：

| 域 | 映射 |
|---|---|
| 模具 / 项目（6） | `review_mold→view_mold`、`add_mold→create_mold`、`review_project→view_project`、`add_project→create_project` |
| 设备域（6） | `machine_manage→equipment_manage`、`machine_list→injection_list`、`review_machine→view_injection`、`add_machine→create_injection`、`update_machine→update_injection`、`delete_machine→delete_injection` |
| 材料域（3） | `polymer_manage→material_manage`、`review_polymer→view_polymer`、`add_polymer→create_polymer` |
| 工艺域（3） | `process_list→process_library`、`process_entry→create_process`、`process_transplant→transplant_manage` |
| 管理域（8） | `review_company→view_company`、`add_company→create_company`、`review_department→view_department`、`add_department→create_department`、`review_role→view_role`、`add_role→create_role`、`review_user→view_user`、`add_user→create_user` |

**DROP_CODES（3 条）**：后端无端点、前端无入口的**空码** ——
`review_moldflow`（模流数据）/ `review_trial_resume`（试模履历）/ `review_problem_resume`（问题点履历）。

**脚本行为**：

- 目标码**已存在** ⇒ **删旧行**（而不是改写）—— 否则撞 `(role, permission_code)` 唯一约束；
- 目标码**不存在** ⇒ 直接改写 `permission_code`（不删行）；
- `--dry-run` 只报告不落库；`--skip-permission-sync` 跳过 `Permission.sync_permissions()`；
- **幂等**：重跑时旧码已不存在 ⇒ 零变更（护栏 D 组钉死）。

### 6.4.4 演示角色重设计（6 → 7 个角色 / 7 个演示账号）

| 角色 | code | 权限数 | 能力范围 |
|---|---|---|---|
| 租户管理员 | tenant_admin | 99 | `all_active` 策略（全量） |
| 工程师 | engineer | 34 | 模具 / 项目 / 注塑机 / 辅机 / 塑料 / 填充物 **全套读写** |
| **工艺工程师（新增）** | process_engineer | 33 | 工艺档案全套 + 智能调机 + 调机记录 + 工艺移植 + 规则中心（**不含** `promote_rule`） |
| 班组长 | team_leader | 27 | 全域查看 + 候选规则审核（approve / reject） |
| 质检员 | qc | 15 | 模具 / 工艺档案查看 + 调机反馈 + 材料查看 |
| 采购 | purchase | 9 | 材料 / 填充物 / 注塑机查看 |
| 销售 | sales | 6 | 模具 / 项目查看 |
| （游客） | guest | 34 | `init_platform` 的「可查看业务数据」规则（非 demo 角色） |

⇒ 修正了 §6.3.5 记录的能力削薄问题：四个被削薄角色分别回到 **27 / 15 / 6 / 9** 条。
`process_engineer` **不含** `promote_rule`（规则晋升到公共库是平台级资产，
按 D4 口径仍走超管 / 平台管理员，不下放给业务角色）。

新增演示账号 `demo_process_engineer`（密码同其他 demo 账号），归属 `rd_center`。

### 6.4.5 迁移脚本与开发库实测

**开发库 `molding_optima` 实测**（`--dry-run` 预览 → 实跑 → 幂等复跑 → `init_platform` + `init_demo`）：

| 阶段 | Permission 总数 | active | RolePermission 行数 | 指向旧码的绑定 |
|---|---|---|---|---|
| 迁移前 | 217 | 99 | 120 | 68 |
| 迁移后 | 217 | 99 | **107** | **5** |
| 幂等复跑 | 217 | 99 | 107（**集合一致**） | 5 |
| `init_platform` + `init_demo` 后 | 217 | 99 | **241** | **0** |

- 迁移脚本报告：**改名 50 行**（改写 code）+ **废弃解绑 13 行**（删行）+ 免重解绑 0 行 = 63 行变更；
- 幂等校验：第二次跑改名 0 / 解绑 0 ⇒ 绑定集合前后**完全一致**；
- `init_platform` + `init_demo` 后旧绑定被清空并按新清单重授 ⇒ **指向新清单外的码 = 0**。

**新增 / 失活的权限码**：`sync_permissions()` 新增 71 条（99 条新清单里库里没有的），
失活 29 条（旧清单里已不在新表的）—— **失活不物理删**，保留可追溯。

### 6.4.6 新增护栏（23 例）

`backend/tests/pytest/test_rbac_codes.py`：

> **这批护栏在实施末尾抓到了两处「静默失效」残留** —— 都是改名后**旧码引用**造成的，
> 绑一个库里不存在的码不会报错，只会让人**默默少权限**：
>
> | 位置 | 问题 | 后果 |
> |---|---|---|
> | `role_service.create_role` 的 `basic_permission_codes` | 绑了 `review_department` / `review_role` | 新建角色拿不到部门 / 角色查看权限 |
> | `init_platform` 游客规则 `code__startswith="review_"` | 改名后筛不到任何查看码 | 游客只剩 18 个菜单码，**一条查看权限都没有** ⇒ 「仅查看」语义已破 |
>
> 修复后游客角色从 18 条恢复到 **34 条**（18 菜单码 + 16 个 `view_` 操作码），
> 并由 E 组第二条护栏钉住「**能看不能改、不碰 admin 模块**」。
>
> 这类残留靠肉眼极难发现（代码里就一个字符串），所以 E 组第一条护栏改为**全后端扫描**：
> 旧权限码不得出现在业务代码里（迁移表与测试数据除外）。

| 组 | 例数 | 钉住什么 |
|---|---|---|
| **A · 常量层** | 8 | code 唯一 / 无孤儿 parent / 操作码命名受控（D1-B）/ 操作码父级必为菜单码（D2-B）/ 菜单码链到根 / 单根节点 / `module` 取值受控 / 关键业务域必须有码 |
| **B · 角色清单层** | 5 | `init_demo` 清单里的码必须在常量中存在 / **角色拿到操作码时必须同时拿到菜单码** / 角色不被清空 / 演示账号引用的角色必须存在且用户名唯一 / **每个演示角色至少配一个账号** |
| **C · 前后端一致** | 3 | `ADMIN_PERMISSION_CODES` 与常量 admin 分段**完全一致** / 前端 `hasPermission('xxx')` 引用的码必须真实存在 / 路由 `meta.permission` 引用的码必须真实存在 |
| **D · 迁移脚本** | 5 | 映射目标码存在 / 映射源码已不在常量里（防过期）/ 待解绑码已不在常量里 / **迁移幂等** / 目标码已存在时删旧行而非改写 |
| **E · 残留与语义** | 2 | **旧权限码不得残留在业务代码里**（全后端扫描）/ **游客角色能看不能改、且不碰 admin 模块** |

### 6.4.7 回归结果

| 项 | 结果 |
|---|---|
| pytest（`tests/pytest`） | 565 → **588 passed**、2 skipped（+23 例新护栏，无回归） |
| 7 个独立护栏 | **全 exit=0**（临时库重建 + 8 步播种链 + 7 护栏） |
| 前端 `type-check` | **exit=0** |
| 前端 `lint` | **0 errors**（4607 warnings 为既存基线，非本次引入） |
| 开发库迁移 | 幂等复跑**零变更**；`init_platform` + `init_demo` 后旧码绑定归零 |

### 6.4.8 接线暂缓（用户决定：2026-12-05「暂时不用挂 permission」）

批次 2b 完成后，**批次 3 / 批次 4 的接线暂缓执行**。理由与前提：

> **用户前提**：权限管理在本项目**实际业务中使用程度低** ⇒ 接线（真正拦截）
> 的收益暂时低于其带来的风险（挡住正常业务流程）。
> 权限体系先「备好」，等业务上真的需要区分角色时再接线。

**当前各层的实际生效情况**（不是「待接线」，而是「本来就是这个状态」）：

| 层 | 状态 | 是否生效 |
|---|---|---|
| 权限码体系（99 条） | ✅ 已就绪 | — |
| 角色授权界面（树形勾选） | ✅ 已就绪 | **生效** |
| 前端**按钮级**（`hasPermission`） | ✅ 已就绪（6 个页面 / 12 处） | **生效**（非影子模式） |
| 前端**菜单级**（路由 `meta.permission`） | ❌ 未接 | 不生效（侧边栏全显） |
| 后端**接口级**（`require_permission`） | ❌ 未接，`RBAC_ENFORCEMENT_ENABLED=False` | 不生效（影子模式） |

⇒ 当前是「**管理可用、执行未强制**」：
按钮级在前端生效（`hasPermission` 读的是登录接口返回的真实权限码），
但**后端接口不做任何拦截** ⇒ 直接调 API 仍可越权。
若后续要收口，顺序建议：**先接后端接口级（收益最大、风险可控）→ 再接前端菜单级**。

**恢复接线时需要做的事**（码都已备齐，不需要重新设计）：

1. **批次 3（后端）**：业务视图逐个挂 `require_permission` ——
   操作码已备齐（76 个），接线时把 `RBAC_ENFORCEMENT_ENABLED` 置 `True` 即可生效；
   按 §6.2.6 的灰度步骤走（先 `False` 跑一轮看日志影响面）。
2. **批次 4（前端）**：路由补 `meta.permission` + 守卫消费 + 侧边栏过滤 ——
   菜单码已备齐（23 个），接线时按「菜单码 ⇒ 路由可见性」映射。
3. **D4 / D5 仍待拍板**：平台级资产（`promote_rule`）的最终口径、
   权限码与「公司管理员」的关系（当前 `tenant_admin` 走 `all_active`）。

---

## 七、与本批次（闸门）的关系

闸门能力已落地，但**外壳已换**（2026-12-06 决策）：原 `.github/workflows/` 下的 CI 在当前工作方式（不推 PR）下**永不触发** ⇒ 已删除，检查项搬成本地脚本（后端 `backend/tests/run_gates.py` + 前端 `frontend/scripts/run_gates.mjs`）。**RBAC 是独立的一批**，两者不冲突：

- 闸门保证"改坏了会红"（**靠人触发** —— 改完代码记得跑一次）
- RBAC 保证"越权访问会 403"

RBAC 落地后，**建议在闸门里补一条 RBAC 护栏**（如 `verify_rbac_guard.py`）：
断言"普通用户调删除接口 ⇒ 403"，防止后续重构把装饰器摘掉。
（护栏脚本放在 `backend/tests/guards/` 下、命名成 `verify_*.py` 即会被
`run_gates.py` 自动收录 —— 护栏自带退出码、不被 pytest 收集。）

> **批次 1 已覆盖的部分**：`backend/tests/pytest/test_rbac_permission.py` 已验证
> 「装饰器机制有效」与「开关关闭时不限制权限」两件事（pytest 已被闸门的
> `pytest tests process -q` 步骤收录）。
> 仍缺的是**接线后**的端到端护栏（某个具体业务接口在有权/无权下的对照），
> 该护栏随**批次 3 接线**一并补，此时才有真实的业务接口可打。
