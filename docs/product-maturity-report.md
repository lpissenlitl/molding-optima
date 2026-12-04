# molding-optima 产品成熟度评估报告

> **文档性质**：产品成熟度体检报告（评估快照）—— 不是实时口径文档，不承载现行业务规则。
> **评估基线**：`main` 分支 `382a8ea`（2026-12-04）。P0-3 的事实描述针对该基线的代码状态；同批已按同一口径实施加固（实施至 `2cf6775`，见 P0-3「本轮处置」段）。
> **评估方法**：静态代码/配置/文档核对 + 目录级资产盘点。**未执行压测、未做浏览器实测、未做渗透测试**（局限见 §七）。
> **结论口径**：本报告只陈述「代码与配置里有什么 / 没有什么」。凡涉及取舍与排期的条目均为**建议**，**未经拍板**，不得据此直接实施。

---

## 一、评估说明

### 1.1 评估目的

回答一个问题：**以当前代码状态，molding-optima 距离「可交付客户、可长期运维的产品」还差什么。**

### 1.2 评估范围

| 纳入 | 不纳入 |
|---|---|
| 产品功能闭环完整性 | 算法数值的业务正确性（已有大量护栏测试覆盖，不重复评价） |
| 工程质量（测试 / CI / CD / 依赖 / 规范） | UI 视觉与交互美学（未做浏览器实测） |
| 安全基线（密钥 / 凭据 / 跨租户 / 权限） | 上游 `molding-expert` 的实现质量（独立共存，非本仓责任） |
| 多租户与 RBAC 落地程度 | 硬件/注塑机接入（明确非目标） |
| 可观测性与运维就绪度 | 商业化定价与合同（业务决策，非工程缺口） |
| 算法资产的产品化程度（注册 / 调度 / 采纳闭环） | — |

### 1.3 判定标准

按成熟 SaaS 产品的通行基线判定，分五档：

| 档位 | 含义 |
|---|---|
| L5 完备 | 有实现、有守护、有文档、可运维、可度量 |
| L4 完整 | 功能可用，缺非关键增强项 |
| L3 可用 | 主链路可用，缺工程化/运维配套 |
| L2 骨架 | 结构存在，内容不完整 |
| L1 占位 | 仅声明或入口，无实质实现 |

---

## 二、产品定位与能力现状

### 2.1 定位（摘自 `architecture.md`，与代码一致）

面向**注射成型工艺**的智能工艺优化系统，两条主线：

1. **辅助设参** —— 从零开始，基于规则库推荐初始工艺参数；
2. **缺陷调优** —— 缺陷出现后，标记即得调整建议。

核心用户是注塑工艺工程师，决策权始终在人（明确非目标：不替代工艺师决策、不做实时闭环控制、不做排程/监控/模流仿真）。

### 2.2 业务闭环现状（代码事实）

| 环节 | 状态 | 证据 |
|---|---|---|
| 基础数据（模具 / 材料 / 设备 / 项目） | ✅ 已落地 | `backend/masterdata/`、`frontend/src/views/{mold,polymer,injection,auxiliary,project}/` |
| 初始参数生成（专家推理） | ✅ 已落地 | `backend/process/algorithms/expert/algorithm_engine.py`（2577 行）、`services/parameter_initialize.py`（800 行） |
| 缺陷调优（模糊推理 + 经验兜底） | ✅ 已落地 | `algorithms/fuzzy/`、`algorithms/empirical/`、`services/optimize_chain/`（L1–L4 四层） |
| 调机轮次与档案（多版本 + 血缘 + 归档） | ✅ 已落地 | ADR-005/006/007、`services/parameter.py`、`services/tuning.py` |
| 工艺移植（换机台换算 + 守卫） | ✅ 已落地 | `services/parameter_transplant.py`（1034 行）、`frontend/src/views/process/transplant/` |
| 规则库（平台公共库 + 租户私库 + 可移植） | ✅ 已落地 | `algorithms/fuzzy/library/`、`services/rule.py`、`services/rule_promotion.py` |
| 规则挖掘闭环（采集 → 挖掘 → 候选 → 审核 → 生效） | ✅ 已落地 | `algorithms/mining/`（Apriori 内核 466 行）、`services/mining*.py`、`views/mining.py`、`frontend/src/views/process/mining/` |
| 数据导出（Excel） | ✅ 已落地 | `backend/reporting/`、`reporting/services/list_export_service.py` |
| 数据导入 | ❌ **缺失** | 全仓无导入实现（前端 `xlsx` 仅用于导出，见 `frontend/package.json:38`） |
| 站内通知 / 待办 / 邮件 | ❌ **缺失** | 无消息中心、无通知模型与接口 |
| 用户手册 / API 文档 | ❌ **缺失** | 无 OpenAPI/Swagger（全仓无 `rest_framework` / `drf_yasg` 依赖） |

### 2.3 已经做得好的部分（客观记录）

这些是**已经具备**的成熟度资产，不在缺口清单内：

- **架构决策有台账**：`architecture.md` 含 ADR-001 ~ ADR-007，每条记录背景 / 决策 / 取舍 / 代价 / 不做的事；
- **文档治理有口径**：`docs/README.md` 确立「每模块一份实时文档 + 过时文档归档」，`docs/archive/` 存 17 份历史稿；
- **算法分层有红线**：L1 推理 / L2 裁决 / L3 落地 / L4 校验 的边界写在 `process/services/optimize_chain/__init__.py`，并明确「L2–L4 不是算法、不得被算法包反向依赖」；
- **算法侧回归网不薄**：`backend/tests/pytest/` 54 个测试文件 + `algorithms/expert/tests/` 10 个 smoke 脚本 + `tests/guards/` 7 个护栏脚本，覆盖口径一致性、越限守卫、移植换算、轮次回执、零落地拦截等；
- **依赖管理规范**：`pip-tools` 双文件（`requirements.in` + lock `requirements.txt`）；
- **多租户基础字段齐备**：业务模型继承 `BusinessBaseModel`（company + organization），`SoftDeleteManager` 提供软删与恢复；
- **统一响应与异常**：中间件统一封装 `{status,msg,timestamp,data}`，业务异常与内部异常分流（`extensions/middlewares.py`）；
- **令牌机制完整**：DB 存储 + 滑动续期 + 前端双保险过期判断（`identity/services/user_service.py`、`frontend/src/permission.ts`）；
- **前端有统一组件与样式体系**：`BaseTable` / `BaseSearchForm` / `ColumnFilter`，样式五层架构（ADR-004），路由即菜单唯一真相源。

---

## 三、成熟度评级总表

> 评级 = 当前状态与成熟 SaaS 目标基线的差距评估（5 分制，5 为行业成熟水准）。

| 维度 | 评级 | 判定摘要 |
|---|---|---|
| 产品功能闭环 | **3.5** | 主链路闭环完整（设参→调机→归档→移植→规则挖掘审核）；缺导入、通知、报表深化、用户侧文档 |
| 算法资产与知识沉淀 | **3.5** | 规则库分层 + 可移植 + 版本血缘 + 挖掘审核闭环齐备；LLM 占位、挖掘算法未接入 Registry、置信度/lift 未进推理 |
| 工程质量与交付 | **2.0** | 算法侧护栏强，但 CI 实际不可用、无容器化与部署资产、前端零自动化测试 |
| 安全基线 | **1.5** | 硬编码密钥 + `DEBUG=True` + CORS 全开 + 密码策略关闭；跨租户读写越权路径已在本轮修复并配护栏，但 P0-2 的生产配置基线整体未动 |
| 多租户与权限（RBAC） | **2.0** | 租户字段与超管接管机制齐备、跨租户越权路径已修复；权限码体系后端仍未消费，RBAC 未落地 |
| 可观测性与运维 | **1.5** | 有文件日志与降级专档；无请求链路日志、无指标与告警、health 不探活 DB、无备份恢复方案 |
| 体验与交付物 | **2.0** | 组件库与样式体系统一；缺新手引导、错误边界、API 契约文档、用户手册 |
| 商业化就绪度 | **1.5** | 多租户与接管机制具备基础；无 license、订阅、配额、数据隔离 SLA |
| **综合** | **≈ 2.2** | **内部试用级 / 工程化演示级**，未达「可交付客户的生产级产品」 |

**一句话结论**：**算法与业务闭环已经做得很扎实，短板几乎全部集中在「工程化、运维、安全」这三条传统软件工程线上。**
当前形态适合「内部试用 + 算法验证」，不适合「交付客户 + 长期运维 + 多租户商业化」。

---

## 四、缺口清单（按优先级）

### P0 — 阻塞生产化，必须先做

#### P0-1 无 CI/CD、无容器化、无部署资产

- **现象**：仓库内无 `Dockerfile`、无 `docker-compose`、无 shell 部署脚本、无 nginx/uwsgi 配置；后端**完全没有 CI 配置**；前端仅 `frontend/.circleci/config.yml`，且该文件是 `vue-typescript-admin-template` 模板残留 —— 基础镜像为 `circleci/node:11`、装依赖用 `yarn`（项目实际用 npm + `package-lock.json`）、`working_directory` 仍写着模板仓库名，**实际跑不起来**。
- **证据**：`frontend/.circleci/config.yml:10,12,24,31`；仓库根与 `backend/` 目录清单无任何 CI / 容器 / 部署文件。
- **影响**：54 个 pytest 文件只能靠人肉本地执行；「一次提交是否破坏算法口径」无自动闸门；新环境部署靠口口相传；发布无回滚路径。
- **建议**：① 后端建 CI（pytest + 护栏脚本 + Django `check`）；② 前端 CI 替换为 `npm ci && npm run type-check && npm run lint && npm run build`；③ 双端镜像化（后端 Django + gunicorn/uwsgi，前端 nginx 静态托管 + 反代）；④ `docker compose up` 一条命令起全栈。
- **验收**：推送任意提交自动跑通全量检查；`docker compose up` 在空机器上得到可登录系统。

#### P0-2 生产安全基线缺失

- **现象**：`backend/_moldx/settings.py` 处于纯开发态 —— `SECRET_KEY` 明文硬编码、`DEBUG = True`、`ALLOWED_HOSTS = ["*"]`、数据库 `root/123456` 明文、`CORS_ALLOW_ALL_ORIGINS = True` + `CORS_ALLOW_CREDENTIALS = True`、`AUTH_PASSWORD_VALIDATORS` 四条规则**全部被注释**、`MIDDLEWARE` 仅一项 `ApiMiddleware`（无 `SecurityMiddleware` / CSRF / 白名单 / 会话）。
- **证据**：`backend/_moldx/settings.py:23,26,28,68-79,89-102,140-141,42-44`。
- **影响**：token 与 SECRET_KEY 可被预测/爆破；任意来源可带凭据跨域访问；弱口令可直接入库；`DEBUG=True` 泄露完整栈与配置。
- **建议**：密钥与库凭据移出代码（配置注入或密钥管理）；`DEBUG` 随环境切换；`ALLOWED_HOSTS` 显式白名单；CORS 收敛到实际前端域名；启用密码强度校验；补 `SecurityMiddleware` 与安全响应头。
- **验收**：生产 profile 下 `DEBUG=False`、仓库内检索不到任何真实凭据、密码策略生效。

#### P0-3 租户隔离存在越权读写路径（IDOR）—— ✅ 已修复（2026-12-04，三轮加固 + 10 组护栏）

> **当前状态（2026-12-04 收盘）**：本条缺口已按同一口径实施三轮加固并配护栏（详见本节「本轮处置（已实施）」段）—— ① 第一轮：主数据详情读 / 更新路径 / 建档取数 / 工艺参数族 / 批量删 / 超管底座；② 第二轮：射台 / identity 域（用户·角色·组织）/ 建档血缘 / 组织归属，Company 层保持平台级不隔离；③ 第三轮：filecenter 文件域。**横向排查已收尾**，同族越权路径无剩余漏点。
> **残留（不阻塞，但须知情）**：`backend/process/services/condition.py` 的 `get_condition_with_history` 与 `update_condition_info` 为**全仓无调用的死代码**，其中前者无租户过滤 —— 属历史遗留死路径，未纳入本轮改动；若将来被复活，须先补租户过滤。

- **现象**：masterdata **并非没有隔离设计** —— 创建 / 删除 / 批量删 / 列表路径**已按 `company_id` 收敛**；未收敛的是**详情读**、**部分更新路径**、**跨域取数**、**identity 域**与**文件域**五类路径：
  - **详情读（6 个 service 同形）**：`get_mold_info` / `get_polymer_info` / `get_injection_machine_info` / `get_auxiliary_equipment_info` / `get_filler_info` / `get_project_info` 内部走 `_get_*_by_id()`，只按主键过滤、**不带租户条件** ⇒ A 租户可读 B 租户主数据详情；
  - **更新路径（2 个 service 漏）**：`mold` / `injection` 的 `update_*` 沿用同一未收敛的 `_get_*_by_id()` ⇒ **亦可改他人数据**；`polymer` / `auxiliary` / `filler` / `project` 的 `update_*` 已在 service 内直接按 `company_id` 过滤，属**已收敛** ⇒ 写路径**并非全部收敛**，不可笼统写成「已收敛」；
  - **建档取主数据**：`parameter_initialize.initialize_from_masterdata` 与 `condition._create_process_condition` 按 id 取模具 / 机台 / 材料时**不带租户条件** ⇒ 可用他人主数据建档，污染自身租户档案；
  - **工艺参数按 id 直取（写路径，严重度最高）**：`parameter._get_parameter_by_id` 只按主键定位，`ParameterDetailView` 的 GET / PUT / DELETE 三个端点**均未传租户条件** ⇒ **A 租户可读、改、删 B 租户工艺参数**；
  - **列表 / 树形查询**：`parameter.list_parameters` 与 `parameter.get_parameter_tree` 无租户过滤，`ParameterListView` / `ParameterTreeView` 可拉全量跨租户数据；
  - **identity 域（用户 / 角色 / 组织）**：`user_service._get_user_by_id` / `role_service._get_role_by_id` / `company_service._get_organization_by_id` 均**只按主键过滤** ⇒ 跨租户可读 / 改 / 删 / 启停他租户用户、角色、组织；`batch_delete_user` / `batch_delete_role` / `batch_delete_organization` **无租户过滤** ⇒ 批量删可删他租户记录；`create_user` 按 `organization.company_id` 建用户、`create_organization` 的归属租户**回落到父组织租户** ⇒ 可把数据建到他租户下；`_bind_user_to_roles` / `_bind_user_to_organizations` 不校验角色 / 组织的租户归属 ⇒ 可把本租户用户绑到**他租户角色**上（跨租户提权）；
  - **建档血缘读取**：`parameter.resolve_lineage_source` 按 `parent_param` 直接取源参数与源档案，**不带租户条件** ⇒ A 租户可读到 B 租户来源的 `parameter_no` / `condition_no`。
  - **文件域（filecenter）**：`get_file_info(uuid)` / `delete_file(uuid)` 按 uuid 取数**不带租户条件** ⇒ 跨租户可读他人文件元信息（含 `storage_path` 与 `tenant_slug`）并**软删**他人文件；同域的 `download_file` / `get_file_list_by_business` 已带 `company_id` ⇒ 属局部漏点而非全域失守。
- **超管口径不一致**：工艺域多处 service 签名为 `company_id: int = None` 且 `None` 意为「**不过滤**」 ⇒ 超管未接管时可见 / 可改全租户工艺档案（与 masterdata 域「按 id 严格过滤」口径相反）。
- **证据**：`backend/masterdata/services/{mold,polymer,injection,auxiliary,filler,project}_service.py`（各自的 `_get_*_by_id` / `get_*_info`）；`backend/masterdata/views/{molds,polymers,injections,auxiliaries,filllers,projects}.py`（GET 详情未传 `company_id`）；`backend/process/services/parameter_initialize.py`（入口适配取主数据）；`backend/process/services/condition.py:404-408`（创建工艺条件取主数据）；`backend/process/services/parameter.py:94-103`（`_get_parameter_by_id`）；`backend/process/views/processes.py:351-409`（参数列表 / 详情 / 树形端点）；`backend/process/services/condition.py`（14 处 `company_id: int = None` 签名）；`backend/identity/services/{user,role,company}_service.py`（各自的 `_get_*_by_id` / `batch_delete_*`）；`backend/masterdata/models/injection.py:242-249`（`InjectionUnit` 无 `company` 字段，归属仅靠 `machine` 外键）；`backend/process/services/parameter.py`（`resolve_lineage_source`）；`backend/filecenter/services/file_service.py`（`get_file_info` / `delete_file` vs 已带校验的 `download_file` / `get_file_list_by_business`）。
- **影响**：多租户 SaaS 的**数据隔离红线被穿透**；其中「工艺参数按 id 直取」是**可改删他人数据**的写路径，严重度高于其余读路径；这是信任问题，不只是缺陷 —— 一旦被客户发现，交付与法务风险都很高。
- **建议**：① 建立「租户可见性统一入口」（所有按 id 取数的 service 函数必须带 `company_id` 且强制过滤）；② 对全仓同类 `get_*_info(id)` 做一次横向排查（材料 / 设备 / 项目 / 工艺档案 / 规则库很可能同形）；③ 补越权回归护栏：用 A 租户 token 访问 B 租户资源必须 404/403。
- **验收**：全仓 service 层「按 id 取数」函数 100% 带租户过滤；新增越权护栏用例并入 CI。

**本轮处置（已实施）**：

- 口径：① 跨租户按 id 访问一律返回「**数据不存在**」（防枚举，与既有 `condition.py` / `mold_service.py` 口径一致）；② `company_id=None`（超管未接管）一律视为「**无可见数据**」，**不得**把 `None` 直接塞进 filter（Django 会翻译成 `IS NULL` 命中脏数据）⇒ 统一走 `utils/db.py::scope_by_tenant` 的恒空查询集；③ 落点为 **service 层显式传参**，不引入模型层全局自动过滤。
- **第一轮修复范围**：6 个主数据详情读 + 2 个主数据更新路径 + 建档取数 + 工艺参数读/改/删/克隆/列表/树 + 批量删除 + 超管底座口径。
- **第二轮修复范围（基线定性修正后追加）**：
  - **射台（注射单元）**：`InjectionUnit` 自身无 `company` 字段，归属只能靠所属机台反查；`injection_service.update_injection_machine` 原按 pk 直取射台并**改挂**到本公司机台 ⇒ 跨租户可把 B 的射台改挂到 A 的机台上（且 id 不存在时抛 500）。现按「射台归属 = 所属机台」限定，跨租户 / 错机台的射台 id 按「不存在」处理。
  - **identity 域全族**：`User` / `Role` / `Organization` 的详情 / 改 / 删 / 启停 / 批量删全部加 `company_id` 过滤；角色 / 组织绑定（`_bind_user_to_roles` / `_bind_user_to_organizations`）按**用户所属租户**判定归属 ⇒ 阻断跨租户提权；`create_user` 的目标组织必须属于操作者租户；自助路径（`get_profile` / `update_profile`）改对象直取，不受租户过滤误伤。
  - **建档血缘**：`resolve_lineage_source` 加 `company_id`，来源参数必须属于当前租户，跨租户按「查不到」处理（与写入侧 `_get_lineage_source_parameter` 的租户校验同口径）。
  - **组织归属**：`create_organization` 的归属租户**不再回落到父组织租户**，改为「显式传入 > 操作者所在租户」⇒ 超管未接管（`company_id=None`）无法借 `parent_id` 把组织建到租户下；操作者已绑定租户时不得跨租户建组织；父组织必须与目标租户一致。
  - **Company 层保持平台级不隔离**：租户信息（公司本体）本身是平台级资源，超管未接管可见租户列表 —— 本轮**未动**该层，`assume_company` / `release_company` 接管机制保持原样。
  - **第三轮修复范围（横向排查收尾）**：`filecenter` 域 `get_file_info(uuid)` / `delete_file(uuid)` 原按 uuid 裸取 ⇒ 跨租户可读元信息 / 软删他人文件。现按「**文件归属 = 本公司 或 本人上传**」判定：租户内可读删本公司文件；超管未接管（`company_id=None`）无租户上下文，只认**本人上传**的文件（避免其未接管状态下上传的文件成为无主文件）。前端**未调用**这两个端点（`fileMethod` 全仓零引用，前端只走 `download` / `preview` / 按业务取列表），⇒ 对前端读取**零影响**。`reporting` / `analytic` 域已带 `company_id`，无同类问题。
- 护栏：`backend/tests/guards/verify_tenant_isolation.py` 扩至 **10 组用例**（主数据详情跨租户 / 建档取数 / 创建条件取数 / 工艺参数读写 / 批量删 / 射台改挂 / identity 跨租户读写 / 跨租户血缘 / **文件跨租户读写** / 超管未接管可见性，**外加正向对照** —— 防写成「一律拒绝」的假绿）。
- 回归：全量 `pytest` **456 passed / 2 skipped**；7 个 `tests/guards/verify_*.py` 脚本退出码全 0。
- **行为变更（非纯漏洞修复，须知悉）**：
  - 超管未接管（`user.company_id is None`）时，**主数据、工艺档案与 identity 域（用户 / 角色 / 组织）均看不到任何业务数据**（须先接管公司）。这与候选规则域 `mining_review._scope` 的「超管未接管看全部」**语义相反且并存** —— 后者是平台级挖掘产物的审核视角，本轮**未动**，两套语义的区别已在该函数注释中写明。
  - **租户管理员**的用户管理可见范围收敛为**本租户**；超管须先 `assume_company` 接管才能处理该租户数据 —— 与「超管未接管不得直接处理租户业务信息」的层次口径一致。
  - `create_user` 的目标组织不属于本租户时改为报错；建组织挂他租户父节点被拒；跨租户血缘来源落入「来源已删除」形态。
  - **文件域**：跨租户读文件元信息 / 删文件一律按「不存在」处理；超管未接管时看不到租户文件，但仍可管理本人上传的文件。文件**内容**（下载 / 预览 / 按业务取列表）本轮之前就已在租户内读，行为未变。

#### P0-4 RBAC 权限体系后端未落地

- **现象**：后端**存在**完整的权限计算（`User.get_permissions()`：超管全量 / 租户管理员按公司层级 / 普通用户按角色累积 `RolePermission`），前端**存在** `hasPermission()` 工具 —— 但：
  - 业务接口一律只挂 `require_login`，**没有任何一处按权限码校验**；
  - 前端 `hasPermission()` 只在 mold / injection / polymer / auxiliary 四个基础数据页使用，**工艺管理、规则中心、挖掘审核台等核心模块零使用**；
  - 前端权限码表残留上游模板语义（`add_reservation`、`review_moldflow`、`trial_view`、`review_trial_resume`、`review_problem_resume`），与本产品业务无关 ⇒ 权限码表未按本产品重新定义。
- **证据**：`backend/identity/models/user.py:91-121`（`get_permissions`）、`frontend/src/utils/permission.ts:8-26`（`hasPermission`）、`backend/process/views/processes.py`（全量 `require_login`）、`frontend/src/views/mold/pages/MoldList.vue:31-141`（模板残留权限码）。
- **影响**：「角色权限管理」页面当前是**可配置但无约束** —— 前端按钮禁用只是提示层，绕过前端直接调 API 即可越权；权限配置形同虚设，反而制造「已做权限」的错觉。
- **建议**：① 定义本产品的权限码清单（按业务动作：建档 / 调机 / 审核 / 规则晋升 / 档案删除…）；② 后端新增 `require_permission(code)` 装饰器并挂到业务视图；③ 前端把 `hasPermission` 铺到工艺与规则模块的按钮级；④ 用「权限矩阵表」做单测（角色 × 动作 × 期望结果）。
- **验收**：越权调用被后端拒绝；权限矩阵护栏测试进 CI。

### P1 — 影响交付与运营效率

#### P1-1 审计日志「有模型、无写入」

- **现象**：`identity/models/operation.py::OperationLog` 定义了完整字段（操作人快照 / 公司 / 组织 / 动作类型 / 操作对象 / IP / User-Agent / 结果 / 错误摘要），但**全仓零写入点** —— 只有模型定义与迁移。
- **证据**：全仓检索 `OperationLog` 仅命中模型文件与迁移文件（4 处），无任何 `create()` 调用。
- **影响**：`architecture.md` §1.5 承诺的「调整过程可追溯、可审计」与「质量管理人员可审计」的核心价值**落不了地**；一旦出现越权或误操作，责任无法追溯。
- **建议**：在统一中间件或 service 基类层落审计写入（动作类型已枚举好，含 `login/logout/export/reset_password`）；区分「全量写」与「高危写」（删除 / 规则晋升 / 越限拦截）。
- **验收**：关键操作在审计表可查（谁、何时、对什么、做了什么、结果）。

#### P1-2 运维与部署配套缺失

- **现象**：无环境分层配置、无数据库备份/恢复方案、无迁移演练流程、无发布与回滚手册、无数据库索引评审记录。（注：settings 当前「直接给值」是**已拍板口径**，本次不主张改成环境变量化 —— 但仍需「开发 / 测试 / 生产」三套可直接替换的 settings profile。）
- **证据**：`backend/_moldx/settings.py` 单文件承载全部配置；仓库无任何部署脚本。
- **建议**：① 拆 `settings/` 包（base + dev + prod，敏感项走注入）；② 备份脚本 + 恢复演练；③ 迁移评审流程（每次 schema 变更附回滚脚本）；④ 发布清单（备份 → 迁移 → 部署 → 冒烟 → 回滚）。
- **验收**：新环境可按文档部署；备份可在空库完整还原。

#### P1-3 可观测性不足

- **现象**：只有 `app.log`（全量）与 `degradation.log`（WARNING 以上降级信号）两个文件日志；**请求日志被注释掉**（中间件里 `incoming_ts/outgoing_ts` 已采集却未输出）；无错误上报、无指标监控、无慢查询观测、无告警通道；`/api/health/` 只返回静态 `{status:"ok"}`，**不探测数据库**。
- **证据**：`backend/_moldx/settings.py:143-208`（日志配置）、`backend/extensions/middlewares.py:19-21,62-64`（耗时采集但输出被注释）、`backend/identity/views/health.py:16-20`。
- **影响**：线上出问题只能翻文件日志；降级发生（模糊推理失败转经验兜底）虽已单独留档，但**无人知道**；数据库挂了 health 仍报 ok。
- **建议**：① 恢复结构化请求日志（method/path/status/耗时/user_id/trace_id）；② 给每次请求分配 `trace_id` 贯穿前后端；③ health 增 readiness（探 DB / 磁盘 / 依赖）；④ 降级日志接入告警；⑤ 关键指标（接口 P95、算法降级率、挖掘失败数）出面板。
- **验收**：一次用户报障可凭 trace_id 还原完整调用链。

#### P1-4 前端零自动化测试

- **现象**：`frontend/package.json` 2026-09-01 删除 `jest` / `ts-jest` 后**未补替代**（无 vitest / playwright / cypress）；而前端已有 79 个业务页面，其中多个大文件（`OptimizationCreate.vue` 1221 行、`TuningParameterPanel.vue` 919 行、`dashboard/index.vue` 889 行、`PolymerForm.vue` 872 行）承载复杂交互与数值组装逻辑。
- **证据**：`frontend/package.json`（devDependencies 无任何测试框架）；`frontend/src/views/process/optimization/components/parameterTransform.ts`（349 行纯函数转换逻辑，**天然适合单测但无单测**）。
- **影响**：调机链路的「参数 ↔ 建议 ↔ 轮次」映射改动只能靠人工点击验证，回归风险全压在操作者身上。
- **建议**：① 引入 Vitest + `@vue/test-utils`，优先覆盖纯函数层（`parameterTransform.ts`、`tuning-status.ts`、`utils/*`）；② 引入 Playwright 覆盖三条主干 E2E（登录→建档→初始化→调机→归档→导出）。
- **验收**：主干 E2E 进 CI，阻断合并。

#### P1-5 数据导入能力缺失

- **现象**：全仓**只有导出没有导入** —— `backend/reporting/` 提供 Excel 导出（`list_export_service.py`、`process_export_service.py`），但模具 / 材料 / 设备 / 工艺档案 / 规则库均**无批量导入**。
- **证据**：`backend/reporting/urls.py`（仅 `export-list` / `download` / `process/export`）；前端 `xlsx` 依赖只服务于导出。
- **影响**：客户上线要手工录几百条主数据，实施成本极高；这是「能不能卖出去」的现实门槛。
- **建议**：统一导入框架（模板下载 → 上传 → 逐行校验 → 错误清单回传 → 事务入库），先覆盖模具 / 材料 / 设备三张主表。
- **验收**：一份 Excel 可批量导入并给出可下载的错误行清单。

#### P1-6 报表与效果度量薄弱

- **现象**：报表能力仅「列表导出」与「工艺参数导出」；`analytic` 只有一个 `process-statistics` 聚合接口，支撑首页两个图（趋势 + 占比）。缺：调机效果看板（建议采纳率 / 平均收敛轮次 / 缺陷分布 / 返工率）、PDF/Word 工艺报告、案例库检索。
- **证据**：`backend/analytic/urls.py`（单一路由）、`frontend/src/views/dashboard/`（仅 2 个图表组件）。
- **影响**：`architecture.md` §1.5 承诺的「质量管理人员关注缺陷率与质量数据」无法落地；**产品价值无法被量化证明**，说服力弱。
- **建议**：① 效果看板（采纳率 / 收敛轮次 / 缺陷 TOP / 规则命中率）；② 工艺报告导出（PDF）；③ 调机案例库（成功案例可检索、可复用）。
- **验收**：能回答「这个月系统帮我们省了几轮试模、建议采纳率多少」。

#### P1-7 通知与待办缺失

- **现象**：规则挖掘产出候选规则后**必须人工审核**（`mining-rules/approve|reject` 全员 `require_admin`），前端有审核台，但**没有任何通知通道** —— 无站内信、无待办计数、无邮件/企微/Webhook 推送。
- **证据**：`backend/process/views/mining.py:75-111`（审核端点）；全仓无消息 / 通知 / 待办模型与接口。
- **影响**：审核链路**无人驱动** —— 候选规则躺在库里直到有人偶然去看；`mine_rules_scheduled` 也只能靠外部 cron 触发（命令里 `raise SystemExit(1)` 明确依赖 cron/监控感知失败）。
- **建议**：统一「站内待办」模型（业务类型 + 标题 + 跳转链接 + 处理状态）+ 右上角待办角标 + 邮件/Webhook 可选通道。
- **验收**：新候选规则入库后，处理人能在待办里看到并一键跳转处理。

#### P1-8 后台任务与调度缺位

- **现象**：挖掘调度依赖**外部 cron** 手工配置，仓库无任何调度器；无 Celery / 无 beat / 无任务表。
- **证据**：`backend/process/management/commands/mine_rules_scheduled.py`（命令级调度，注释明说让 cron 发现失败）；`backend/requirements.in` 无任务队列依赖。
- **影响**：调度配置不在版本控制里 ⇒ 环境间不一致、易漏配；任务无重试与执行历史。
- **建议**：短期提供 `deploy/cron.sample` + 部署文档；中期评估 Celery 或轻量调度表（避免为此引入重型依赖）。

### P2 — 长期演进与治理

| # | 缺口 | 证据 | 建议 |
|---|---|---|---|
| P2-1 | **LLM 推理为纯占位**：`is_available()` 恒返回 `False`，`recommend()` 返回空列表，`_retrieve_similar_cases` / `_build_prompt` / `_parse_llm_response` 全是 `TODO` 空壳 | `backend/process/algorithms/llm/llm_algorithm.py:41-86` | 要么本期接真实 RAG（检索历史调参案例 + LLM 推理），要么**从架构文档中移除该引擎**避免「注册了但永远跳过」的僵尸分支 |
| P2-2 | **挖掘算法未接入 Registry**：`algorithms/__init__.py` 里对 mining 的 import 被注释（`# from .mining import rule_miner`），走独立编排 | `backend/process/algorithms/__init__.py:69` | 明确「挖掘属独立编排、刻意不入 Registry」的定位并写进文档；否则与「所有算法走 Registry」的表述冲突 |
| P2-3 | **架构文档与代码状态漂移**：`architecture.md` §3.6 记「规则挖掘 = 占位、方法体未实现、无编排入口」，但代码里 Apriori 内核 466 行、service 三件套 1453 行、审核台前后端俱全、闭环命令齐备 | `architecture.md:226` vs `backend/process/algorithms/mining/core.py`、`backend/process/services/mining*.py` | **更新 §3.6 状态表** —— 文档漂移会让后续接手者误判进度 |
| P2-4 | **挖掘指标未进推理**：Apriori 的 `lift` / `support` / `confidence` 不参与建议排序，`priority` 写死 1 且一词两用（排序键 + 权重乘数） | `docs/open-questions.md` Q11 已登记 | 按 Q11 拍板后落地；这是「挖掘出来的规则到底有多大用」的关键缺口 |
| P2-5 | **API 契约无机器可读载体**：全仓无 OpenAPI / Swagger；接口契约只散落在 `docs/optimize.md` 等 Markdown | 全仓检索 `swagger`/`openapi`/`rest_framework` 零命中 | 用 `drf-spectacular` 或手写 OpenAPI YAML 导出，避免文档与实现漂移 |
| P2-6 | **工程卫生**：`backend/_dev_refs/` 100+ 临时脚本与备份 JSON（已 gitignore，未入库，属可控）；`process/engines/` 空目录占位（无代码引用）；`.gitignore` 里 `*/migrations/0*.py` 规则与「迁移已入库」的现状矛盾，是个未来误伤陷阱 | `backend/_dev_refs/`、`backend/process/engines/`、`.gitignore` | 删空目录占位；修正 `.gitignore` 迁移规则；把 `_dev_refs` 明确标注为本地暂存区 |
| P2-7 | **i18n / 时区 / 可访问性**：`USE_I18N=False`、`USE_TZ=False`（业务时间依赖 naive datetime）；前端无错误边界（无 `onErrorCaptured`）、仅 zh-CN 单语 | `backend/_moldx/settings.py:112,116`；`frontend/src/` 无 `onErrorCaptured` | 视客户结构决定是否多语；至少补前端全局错误边界与 `USE_TZ` 迁移评估 |
| P2-8 | **性能与容量无基线**：算法引擎单文件 2577 行、`fuzzy/engine.py` 1593 行、`consistent_params.py` 1267 行；无压测基准、无慢查询索引评审、无缓存 | `backend/process/algorithms/expert/algorithm_engine.py` 等 | 上生产前做一次压测基线（初始化 / 优化 / 列表 / 导出四条主路径），并按结果做索引与缓存优化 |

---

## 五、成熟度路线图（建议，未拍板）

### 阶段一 · 生产化底线（建议 2~3 周）

**目标**：从「内部可用」跨到「可交付客户、可承受真实流量」。

**当前推进位置**：`1.2`（P0-3 租户隔离）**已完成并配 10 组护栏**；下一批建议重点做 `1.3`（RBAC 后端落地）—— 理由见本节末「下一步重点建议」。

| 批次 | 内容 | 验收 |
|---|---|---|
| 1.1 | 安全基线（P0-2）：密钥外置、`DEBUG` 分环境、域名白名单、CORS 收敛、密码策略 | 生产 profile 下无明文凭据 |
| 1.2 | 租户隔离修复（P0-3）+ 全仓按 id 取数横向排查 + 越权护栏 | 越权用例全部拒绝并入 CI（P0-3 加固已落地并配 10 组护栏；横向排查已收尾，无剩余漏点） |
| 1.3 | RBAC 后端落地（P0-4）：权限码清单 + `require_permission` + 矩阵单测 | 越权调用被拒（**下一步重点**；前置 = §六 第 1 条权限码清单口径） |
| 1.4 | 审计写入（P1-1） | 关键操作可追溯 |
| 1.5 | CI + 镜像化（P0-1） | 提交自动检查；`docker compose up` 起全栈 |

### 阶段二 · 交付与运营（建议 3~4 周）

**目标**：让客户「用得起来、管得住、看得见」。

| 批次 | 内容 | 验收 |
|---|---|---|
| 2.1 | 部署与运维资产（P1-2）：环境分层 settings、备份恢复、发布与回滚手册 | 空机器按文档部署成功 |
| 2.2 | 可观测性（P1-3）：请求日志 + trace_id + readiness + 降级告警 | 凭 trace_id 还原一次报障 |
| 2.3 | 导入能力（P1-5）：模板 + 校验 + 错误清单 + 事务入库 | 批量导入主数据 |
| 2.4 | 通知待办（P1-7）+ 调度配置入库（P1-8） | 候选规则自动触达审核人 |
| 2.5 | 效果看板与报告（P1-6）+ 前端测试网（P1-4） | 能量化系统价值 |

### 阶段三 · 产品深化（建议持续）

- 规则挖掘指标进推理排序（P2-4）、挖掘产物质量度量；
- LLM 引擎接真实 RAG，或从引擎池退役（P2-1）；
- 案例库 / 知识沉淀检索、调机思维链的产品化表达（见 `docs/open-questions.md` §调机思维链 T1/T6/T7）；
- 多语 / 时区 / 可访问性（P2-7）；
- 性能与容量基线（P2-8）；
- 商业化能力（license、订阅、配额、数据隔离 SLA）。

### 下一步重点建议（2026-12-04）

**建议下一步集中处理 `1.3` —— P0-4 RBAC 后端落地。**

**为什么是它**：

1. **同主线承接**：P0-3 解决「数据不能越」（横向隔离），P0-4 解决「动作不能越」（纵向授权）。只做隔离不做授权，租户管理员仍能删光本公司全部工艺档案 —— 两层叠加才构成完整安全模型。
2. **现状比「缺功能」更危险**：角色权限管理页可配置、模型有完整权限计算，但业务接口零校验 ⇒ 制造「已做权限」的错觉；前端 `hasPermission` 只覆盖 4 个基础数据页，工艺 / 规则 / 挖掘核心模块零使用。
3. **落地形态明确、范式可复用**：`require_permission(code)` 装饰器 + 「角色 × 动作」矩阵护栏，与 P0-3 的 `verify_tenant_isolation.py` 同一套范式（连库脚本 + 矩阵断言 + 退出码）。
4. **前置只有一个口径**：权限码清单（§六 第 1 条）—— 先出草案再拍板即可，不构成阻塞。

**建议并行做的低成本项**：把现有护栏接进 CI（`1.5` 的 ①，只做后端 pytest + 护栏脚本 + `Django check`，暂不做镜像化）—— 成本极低，立刻把 P0-3 的 10 组护栏变成自动闸门，防回归。

**暂不优先的原因**：

- **P0-2 安全基线**（`1.1`）：P0 级且是上生产的硬门槛，但域名白名单 / CORS 收敛 / 密钥注入方式**需业务方提供生产环境信息**，现在做会返工；建议**拿到生产域名后一次性做完**（其中密码策略、`DEBUG` 分环境、`SecurityMiddleware` 不依赖域名，可先做）。
- **P1-1 审计写入**（`1.4`）：无口径依赖、纯工程，但它解决的是「事后追责」；当前连「事前拦截」都未完成 ⇒ 优先级低于 RBAC，但**建议紧跟其后**（隔离防越权 + 审计可追责是一对）。
- **P1-3 可观测性**（阶段二 `2.2`）：同属事后能力，暂缓。

---

## 六、待拍板清单（本报告不自行决定）

| # | 待拍板项 | 归属 |
|---|---|---|
| 1 | 权限码清单的最终口径（按业务动作 / 按页面 / 按数据范围）—— **下一步重点的前置项** | 产品 + 业务 |
| 2 | 是否引入 Celery 等任务队列，或维持 cron + 轻量任务表 | 架构 |
| 3 | 是否做多租户数据隔离 SLA 与独立库方案 | 业务 + 架构 |
| 4 | LLM 引擎是「接真能力」还是「退役」 | 产品 + 架构 |
| 5 | 是否把 `*.md` 迁移改口为「实时文档 + 状态表」，并建立文档漂移巡检 | 文档治理 |
| 6 | 导入功能的优先级（主数据导入 vs 工艺档案导入） | 产品 |
| 7 | 超管与租户管理员的用户管理可见范围是否还需细分（如租户管理员能否跨组织看本公司全部用户）—— 当前口径：租户管理员只看**本租户**；是否再细分待定 | 产品 + 业务 |

---

## 七、本次评估未覆盖 / 待补测项

明确标注**未做**，避免误读为「已通过」：

- **未做浏览器实测**：UI 可用性、响应式适配、可访问性、加载性能均未验证；
- **未做压测**：并发下的初始化 / 优化 / 导出耗时未知；
- **未做渗透测试**：P0-3 / P0-4 为代码走查结论，实际攻击面可能更宽；
- **已补跑测试套件**：本轮（P0-3 加固，含第二轮 identity 域 / 射台 / 血缘补记、第三轮 filecenter 文件域补记）实跑全量 `pytest` —— **456 passed / 2 skipped**；7 个 `tests/guards/verify_*.py` 护栏脚本退出码全 0（其中租户隔离护栏 10 组用例，另做过两次反向验证：临时还原旧逻辑后护栏如期报错，确认非假绿）。报告其余结论仍以静态走查为准，未做压测 / 浏览器实测 / 渗透测试；文件域落地改造后最新实跑全量 `pytest` —— **541 passed / 2 skipped**（新增归属枚举对齐、归档空间、HTTP 边界等护栏）；
- **横向排查的边界**：本轮「按 id 取数」排查覆盖 service 层与 view 层的调用点；`condition.get_condition_with_history` / `update_condition_info` 为**全仓无调用的死代码**，未纳入改动（前者无租户过滤）—— 属历史遗留死路径，不影响当前运行，但不在「无剩余漏点」的保证范围内；
- **未评估算法数值正确性**：仅评估「是否可交付、可运维」，不评估「算得准不准」；
- **未评估上游 `molding-expert`**：仅在「数据契约一致性」层面提及。

---

## 附录 · 证据索引

| 主题 | 核对位置 |
|---|---|
| 生产安全配置 | `backend/_moldx/settings.py:23,26,28,68-79,89-102,140-141` |
| 中间件 / 统一响应 / 异常分流 | `backend/extensions/middlewares.py:15-116` |
| 模型基类（软删 / 租户字段） | `backend/extensions/models.py:250-459` |
| 认证与鉴权装饰器 | `backend/identity/decorators.py:8-75` |
| 权限计算（未被业务消费） | `backend/identity/models/user.py:91-121` |
| 前端权限工具（仅 4 个模块使用） | `frontend/src/utils/permission.ts:8-26`、`frontend/src/views/mold/pages/MoldList.vue:31-141` |
| 审计模型（零写入） | `backend/identity/models/operation.py:6-66` |
| 租户越权路径（基线状态） | `backend/masterdata/services/{mold,polymer,injection,auxiliary,filler,project}_service.py`（`_get_*_by_id` / `get_*_info`）、`backend/masterdata/views/{molds,polymers,injections,auxiliaries,filllers,projects}.py`（详情 GET）、`backend/process/services/parameter_initialize.py`、`backend/process/services/condition.py:404-408`、`backend/process/services/parameter.py:94-103`、`backend/process/views/processes.py:351-409` |
| 租户隔离落点与护栏 | `backend/utils/db.py`（`scope_by_tenant`）、`backend/tests/guards/verify_tenant_isolation.py` |
| 租户隔离第二轮（identity 域 / 射台 / 血缘 / 组织归属） | `backend/identity/services/{user,role,company}_service.py`、`backend/identity/views/admin_{users,roles,companies}.py`、`backend/masterdata/services/injection_service.py`、`backend/process/services/parameter.py`（`resolve_lineage_source`）、`backend/process/services/condition.py`（`_get_lineage_source_parameter`） |
| 业务接口仅登录校验 | `backend/process/views/processes.py`、`backend/process/views/rules.py`、`backend/process/views/mining.py` |
| 算法分层红线 | `backend/process/services/optimize_chain/__init__.py` |
| 规则挖掘闭环 | `backend/process/algorithms/mining/core.py`、`backend/process/services/mining.py`、`mining_landing.py`、`mining_review.py`、`backend/process/views/mining.py` |
| LLM 占位 | `backend/process/algorithms/llm/llm_algorithm.py:41-86` |
| 挖掘未入 Registry | `backend/process/algorithms/__init__.py:59-69` |
| 导出能力 | `backend/reporting/urls.py`、`backend/reporting/services/list_export_service.py`、`process_export_service.py` |
| 统计能力 | `backend/analytic/urls.py`、`backend/analytic/services/statistics.py` |
| CI 残留 | `frontend/.circleci/config.yml:10,12,24,31` |
| 前端无测试框架 | `frontend/package.json`（devDependencies） |
| 测试资产规模 | `backend/tests/pytest/`（54 文件）、`backend/process/algorithms/expert/tests/`（10 脚本）、`backend/tests/guards/`（7 脚本） |
| 路由与菜单 | `frontend/src/router/index.ts:1-366` |

---

*报告生成：2026-12-04 · 基线 `382a8ea` · P0-3 加固实施至 `2cf6775` · 本文所有结论均基于上述可核对位置；口径变化后请同步更新对应位置。*
