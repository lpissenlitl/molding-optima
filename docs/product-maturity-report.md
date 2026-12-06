# molding-optima 产品成熟度评估报告

> **文档性质**：产品成熟度体检报告（评估快照）—— 不是实时口径文档，不承载现行业务规则。
> **评估基线**：已提交 `main` 分支 `af5ba5a`（2026-12-06）。本轮增量：**① 挖掘有效性进推理排序（Q11，已落地并入库）**；**② 远端 CI 移除、闸门降级为本地脚本**（含 `ci_settings.py` 一并删除）；**③ Q12 来源可追溯 + 效果度量（已入库 `0a155e4`）**；**④ P0-2 生产安全基线配置层（已入库 `af5ba5a`）**；**⑤ P1-1 审计写入（已落地，当前仍在工作区未入库）**。此前标注的「工作区未提交」内容（Excel 导入链路、闸门、RBAC 批次 1/2a/2b）**早已全部入库**。
> **⚠ 快照时点的工作区状态**：本报告快照时（2026-12-06）记录的「尚未入库」项，**已于同日分两批提交入库**（`0a155e4` Q12，29 个文件 / `af5ba5a` P0-2，16 个文件，合计 45 个文件）⇒ 本报告所述「已落地」项**均已在 `main` 分支**，可视为已交付。**唯一例外**：第五轮新增的 **P1-1 审计写入**（`backend/identity/audit.py` 新增 + `settings/base.py` 与 16 个视图文件修改 + `test_operation_log_audit.py` 新增，共 19 个代码文件）**与本报告**（合计 20 个文件）**仍在工作区未入库**。
> **评估方法**：静态代码/配置/文档核对 + 目录级资产盘点。**未执行压测、未做浏览器实测、未做渗透测试**（局限见 §七）。
> **结论口径**：本报告只陈述「代码与配置里有什么 / 没有什么」。凡涉及取舍与排期的条目均为**建议**，**未经拍板**，不得据此直接实施。
> **最近一次回写**：2026-12-04 → 2026-12-06（**五轮**）。第一轮：P0-3 租户隔离三轮加固 + P0-4 清单与机制完备（接线经决策暂缓）。第二轮：P0-1 闸门、P1-5 导入；P1-1 因导入链路落地而**新增审计需求**。第三轮：**P2-4 挖掘有效性进推理（Q11）已落地** + **P0-1 闸门外壳移除（降级为本地脚本）**；其余条目状态未变。第四轮：**Q12 来源可追溯 + 效果度量入库** + **P0-2 安全基线配置层入库** + 本报告入库状态口径同步修正（不再写「尚未入库」）。第五轮：**P1-1 审计写入落地** —— 新增审计核心模块 `backend/identity/audit.py`，四模块 **108 个写操作端点**接入 `OperationLog` 落库，配 **33 例**回归护栏；其余条目状态未变。

---

## 一、评估说明

### 1.1 评估目的

回答一个问题：**以当前代码状态，molding-optima 距离「可交付客户、可长期运维的产品」还差什么。**

### 1.2 评估范围

| 纳入 | 不纳入 |
|---|---|
| 产品功能闭环完整性 | 算法数值的业务正确性（已有大量护栏测试覆盖，不重复评价） |
| 工程质量（测试 / 闸门 / 部署 / 依赖 / 规范） | UI 视觉与交互美学（未做浏览器实测） |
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
| **挖掘产出的有效性进推理**（排序 + 加权） | ✅ **已落地**（2026-12-06，Q11 方案 C） | `fuzzy_core/profiles.py`（`RuleProfile.effectiveness`）、`library/semantics.py`（`resolve_effectiveness` / `mining_confidence_sort_key`）、`fuzzy_core/models/nets.py`（乘数 `μ × specificity × effectiveness × β`）—— 挖掘规则按实测 `confidence` 在同 `priority` 内降序并参与聚合加权；口径见 [mining.md](mining.md) §3.4 |
| 数据导出（Excel） | ✅ 已落地 | `backend/reporting/`、`reporting/services/list_export_service.py`；masterdata 各实体另带自己的导出端点（`backend/masterdata/urls.py`） |
| 数据导入（Excel） | ✅ **已落地（主数据 4 类）** | `backend/masterdata/services/excel/`（宽表引擎 + 各实体 spec/service）、`backend/masterdata/urls.py`（导入/导出端点 20 个）；覆盖模具（块状 + 宽表两种形态）、材料、填充物、注塑机 |
| 站内通知 / 待办 / 邮件 | ❌ **缺失** | 无消息中心、无通知模型与接口 |
| 用户手册 / API 文档 | ❌ **缺失** | 无 OpenAPI/Swagger（全仓无 `rest_framework` / `drf_yasg` 依赖） |

### 2.3 已经做得好的部分（客观记录）

这些是**已经具备**的成熟度资产，不在缺口清单内：

- **架构决策有台账**：`architecture.md` 含 ADR-001 ~ ADR-007，每条记录背景 / 决策 / 取舍 / 代价 / 不做的事；
- **文档治理有口径**：`docs/README.md` 确立「每模块一份实时文档 + 过时文档归档」，`docs/archive/` 存 19 份历史稿（另 1 份索引 README）；
- **算法分层有红线**：L1 推理 / L2 裁决 / L3 落地 / L4 校验 的边界写在 `process/services/optimize_chain/__init__.py`，并明确「L2–L4 不是算法、不得被算法包反向依赖」；
- **算法侧回归网不薄**：`backend/tests/pytest/` 64 个测试文件 + `backend/process/` 下 6 个内核 / 转换层测试文件 + `algorithms/expert/tests/` 10 个 smoke 脚本 + `tests/guards/` 7 个护栏脚本，覆盖口径一致性、越限守卫、移植换算、轮次回执、零落地拦截等；
- **推理口径有黄金回归锁**：`backend/tests/fuzzy_kernel/_snapshot_core.py` + `_golden_M1.json` —— 把模糊推理的激活度 / 权重口径钉成基线（含「`priority` 不再当权重乘数」「有效性参与加权」两个探针）⇒ 推理乘数口径一改即红；数值 repr 已做 numpy 版本归一，跨依赖版本不漂移；
- **闸门能力保留、外壳已去掉**（2026-12-06 决策）：原 `.github/workflows/` 两套 workflow 只在 `pull_request` / `workflow_dispatch` 触发 ⇒ 当前工作方式（不推 PR）下**永不执行**，留着只制造「CI 绿的 = 验过了」的错觉 ⇒ **已删除**；检查项原样搬成本地闸门脚本 —— 后端 `backend/tests/run_gates.py`（`manage.py check` → `makemigrations --check` 迁移漂移闸门 → `pytest tests process -q` → 7 个护栏脚本退出码）、前端 `frontend/scripts/run_gates.mjs`（lint → build 含类型检查）；**代价是闸门靠人触发**；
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
| 产品功能闭环 | **4.0** | 主链路闭环完整（设参→调机→归档→移植→规则挖掘审核）+ 主数据 Excel 导入闭环已落地；仍缺站内通知、报表深化、用户侧文档 |
| 算法资产与知识沉淀 | **3.5** | 规则库分层 + 可移植 + 版本血缘 + 挖掘审核闭环齐备；**挖掘置信度已进推理排序与加权（Q11 已落地）**；LLM 占位、挖掘算法未接入 Registry、`lift` / `support` 仍未用上 |
| 工程质量与交付 | **2.5** | 算法侧护栏强，双端闸门已落地为**本地脚本**（远端自动化按决策移除）；但无容器化与部署资产、前端零自动化测试、闸门**靠人触发** |
| 安全基线 | **1.5** | 硬编码密钥 + `DEBUG=True` + CORS 全开 + 密码策略关闭；跨租户读写越权路径已在本轮修复并配护栏，但 P0-2 的生产配置基线整体未动 |
| 多租户与权限（RBAC） | **2.0** | 租户字段与超管接管机制齐备、跨租户越权路径已修复；权限体系**已备齐**（99 条码 + 迁移脚本 + 23 例护栏 + 前端按钮级生效），但**接口级未接线**（经决策暂缓）、后端不拦截 ⇒ 风险未实质下降，评级不变 |
| 可观测性与运维 | **1.5** | 有文件日志与降级专档；无请求链路日志、无指标与告警、health 不探活 DB、无备份恢复方案 |
| 体验与交付物 | **2.0** | 组件库与样式体系统一；缺新手引导、错误边界、API 契约文档、用户手册 |
| 商业化就绪度 | **1.5** | 多租户与接管机制具备基础；无 license、订阅、配额、数据隔离 SLA |
| **综合** | **≈ 2.3** | **内部试用级 / 工程化演示级**，未达「可交付客户的生产级产品」（主数据导入与算法侧有效性已显著改善；工程化底座仍未闭合，且闸门改为人触发后**自动化保障能力实际为零**） |

**一句话结论**：**算法与业务闭环已经做得很扎实，短板几乎全部集中在「工程化、运维、安全」这三条传统软件工程线上。**
当前形态适合「内部试用 + 算法验证」，不适合「交付客户 + 长期运维 + 多租户商业化」。

---

## 四、缺口清单（按优先级）

### P0 — 阻塞生产化，必须先做

#### P0-1 无容器化、无部署资产（闸门部分 ✅ 已落为本地脚本）

> **当前状态（2026-12-06）**：建议 ① **已实施**（覆盖缺口已补）；②③ **未动**。
> - **已实施（后端闸门）**：`backend/tests/run_gates.py` —— `manage.py check` → `makemigrations --check --dry-run`（**迁移漂移闸门**）→ `pytest tests process -q` → 7 个 `tests/guards/verify_*.py` **逐个执行并检查退出码**；支持 `--only` / `--skip` / `--settings` / `--fail-fast`。
> - **已实施（前端闸门）**：`frontend/scripts/run_gates.mjs` —— `lint`（**只卡 error**，warning 不阻断）→ `build`（含 `vue-tsc` 类型检查）。
> - **已实施（清理）**：`frontend/.circleci/config.yml`（模板残留，实际跑不起来）**已删除**；`.github/workflows/{backend,frontend}-ci.yml`（只在 `pull_request` / `workflow_dispatch` 触发 ⇒ 当前工作方式下**永不执行**）**已删除**。
> - **已补（覆盖缺口）**：原 CI 的 pytest 步骤是 `pytest tests -q`，**收不到 `backend/process/algorithms/fuzzy/` 下的 6 个测试文件** ⇒ 现已改为 `pytest tests process -q`，该批模糊推理测试**已入闸门**。
> - **遗留缺口 ①（代价）**：闸门**靠人触发**（无 push/PR 自动执行）—— 这是主动取舍，不是能力缺失。

- **现象（容器化与部署资产部分）**：仓库内无 `Dockerfile`、无 `docker-compose`、无 shell 部署脚本、无 nginx/uwsgi 配置。
- **证据**：`backend/tests/run_gates.py`、`frontend/scripts/run_gates.mjs`；`backend/process/algorithms/fuzzy/fuzzy_core/tests/`、`.../library/tests/`、`.../library/files/tests/`（6 个测试文件，已被闸门覆盖）；仓库根与 `backend/` 目录清单无任何容器 / 部署文件。
- **影响**：算法口径已有自动闸门（`backend/tests/pytest/` 下 64 个 pytest 文件 + 7 个护栏脚本进闸门；`algorithms/expert/tests/` 的 10 个 smoke 脚本仍靠人肉执行），但**新环境部署仍靠口口相传**、发布无回滚路径；闸门**无自动触发**，改完代码忘跑等于没验。
- **建议**：① 双端镜像化（后端 Django + gunicorn/uwsgi，前端 nginx 静态托管 + 反代）；② `docker compose up` 一条命令起全栈；③ 若将来改为推 PR / 多人协作，再把现有脚本搬回 GitHub Actions（脚本本身已是与 CI 无关的纯命令，搬迁成本极低）。
- **验收**：`docker compose up` 在空机器上得到可登录系统。

#### P0-2 生产安全基线缺失 —— ✅ 配置层已落地（2026-12-06），域名白名单等取值待生产信息

> **当前状态（2026-12-06）**：**配置层已按 `base` / `dev` / `prod` 三层落地**。原单文件 `backend/_moldx/settings.py` 已拆为**包** `backend/_moldx/settings/`（模块路径仍为 `_moldx.settings` ⇒ 20+ 测试脚本与 `manage.py` / `wsgi.py` **零改动**）。
> - **已实施（结构）**：`base.py`（全环境一致）/ `dev.py`（开发便利，**唯一读 `.env` 的地方**）/ `prod.py`（生产收紧，**必填项缺失即崩**）；运行环境由 `DJANGO_ENV` 决定，非法取值直接报错（不默默跑成开发模式）。
> - **已实施（外置 7 项）**：`SECRET_KEY`、`DEBUG`、`ALLOWED_HOSTS`、数据库 `HOST/PORT/NAME/USER/PASSWORD`、`STORE_PATH`、`LOG_DIR`、CORS —— 生产全部走环境变量，**无任何明文兜底**。
> - **已实施（租户密钥独立）**：新增**必填** `TENANT_TOKEN_SECRET`，与 `SECRET_KEY` **不回落、不复用** ⇒ 修掉「租户 token 签名密钥 = Django 主密钥 ⇒ 租户隔离形同虚设」这条链（`backend/utils/tenant_token_crypto.py:21` 的回落逻辑仍在，但生产层已无 `SECRET_KEY` 可回落）。
> - **已实施（中间件）**：`MIDDLEWARE` 补齐 `SecurityMiddleware` + `CorsMiddleware` + `XFrameOptionsMiddleware`；**刻意不挂** `CommonMiddleware`（`APPEND_SLASH` 会 301 改变现有 API 行为）与 `CsrfViewMiddleware`（自研 Token 认证会被打断）—— 这两个是**行为风险**，不是安全收益。
> - **已实施（CORS 收敛）**：prod `CORS_ALLOW_ALL_ORIGINS=False` + `CORS_ALLOWED_ORIGINS` 走环境变量（默认空 = 不放行任何来源）；dev 放开但 `CORS_ALLOW_CREDENTIALS=False`（django-cors-headers 明确禁止「全开 + 允许凭证」同时为真）。
> - **已实施（依赖层）**：pytest 移出生产 lock（`requirements.txt` 只留运行时，`requirements-dev.txt` 给开发/测试）。
> - **已核实（纠正原描述，**非本轮新缺口**）**：① `AUTH_PASSWORD_VALIDATORS` 是**死配置** —— 本项目自研认证（identity 自建 User 模型 + Token），`django.contrib.auth` **未安装**，该设置根本不会被读取 ⇒ 已从配置中移除（而不是「打开它」）；真正的密码策略在 `extensions/encrypt/pwdutils.py::check_pwd_strength`（长度 6~15，**已在跑**），复杂度不强制（`strict=False`）属业务口径，本轮未动。② 原 `CORS_ALLOW_ALL_ORIGINS` + `CORS_ALLOW_CREDENTIALS` 并非「敞着开」—— `CorsMiddleware` 当时**未挂**，属**未接线**的死配置。
> - **仍缺（须等生产信息）**：`ALLOWED_HOSTS` / `CORS_ALLOWED_ORIGINS` 的**具体取值**、`SECURE_SSL_REDIRECT` / `SECURE_HSTS_SECONDS` 是否开启、生产 WSGI 服务器与反代配置（仍属 P0-1 / P1-2）。

- **已消除的现象**：仓库内不再有 `SECRET_KEY` / 库凭据明文；`DEBUG` 不再恒为 `True`；`ALLOWED_HOSTS` 不再恒为 `["*"]`；CORS 不再全开；`MIDDLEWARE` 已含安全中间件。
- **证据**：`backend/_moldx/settings/`（`base.py` / `dev.py` / `prod.py` / `_env.py`）、`backend/_moldx/settings/_env.py`（必填校验与 `.env` 解析）、`backend/.env.example`（变量清单）、`backend/tests/pytest/test_settings_split.py`（13 个回归用例，锁住 fail-fast 与按环境取值）。
- **影响（已解除）**：token 与 SECRET_KEY 不再可从仓库直接读出；`DEBUG=True` 的堆栈/配置泄露不再是默认态；弱口令策略本就在跑（原报告误判为「关闭」）。
- **建议**：① 拿到生产域名后填 `ALLOWED_HOSTS` / `CORS_ALLOWED_ORIGINS`；② 确认是否走 HTTPS 后开 `SECURE_SSL_REDIRECT` / `SECURE_HSTS_SECONDS`；③ `TENANT_TOKEN_SECRET` 的**轮换**机制（XOR + HMAC 不是真加密，整体重做建议单独立项）；④ 密码复杂度（`strict=True`）会卡住存量用户改密，需单独评估。
- **验收（已达成）**：生产 profile 下 `DEBUG=False`、仓库内检索不到任何真实凭据、缺任一必填变量时**启动即失败**（pytest 已锁）。
- **验收（待生产信息）**：生产域名白名单与 CORS 取值落地后，`manage.py check` 在 `DJANGO_ENV=production` 下通过。

#### P0-3 租户隔离存在越权读写路径（IDOR）—— ✅ 已修复（2026-12-04，三轮加固 + 10 组护栏）

> **当前状态（2026-12-04 收盘）**：本条缺口已按同一口径实施三轮加固并配护栏（详见本节「本轮处置（已实施）」段）—— ① 第一轮：主数据详情读 / 更新路径 / 建档取数 / 工艺参数族 / 批量删 / 超管底座；② 第二轮：射台 / identity 域（用户·角色·组织）/ 建档血缘 / 组织归属，Company 层保持平台级不隔离；③ 第三轮：filecenter 文件域。**横向排查已收尾**，同族越权路径无剩余漏点。
> **残留（不阻塞，但须知情）**：`backend/process/services/condition.py` 的 `get_condition_with_history` 与 `update_condition_info` 为**全仓无调用的死代码**，其中前者无租户过滤 —— 属历史遗留死路径，未纳入本轮改动；若将来被复活，须先补租户过滤。
> **2026-12-06 复核**：本条描述未变（工作区的 `masterdata` service 改动属 Excel 导入链路与租户口径适配，未引入新的按 id 取数路径）。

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
- **验收**：全仓 service 层「按 id 取数」函数 100% 带租户过滤；新增越权护栏用例并入闸门。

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

#### P0-4 RBAC 权限体系后端未落地（清单与机制已完备，接线经决策暂缓）

> **当前状态（2026-12-06，已入库）**：RBAC **批次 1 / 2a / 2b 已全部完成**（详见 `docs/rbac-permission-draft.md` §6.2 ~ §6.4）；**批次 3（后端接口级接线）/ 批次 4（前端菜单级接线）经用户 2026-12-05 决策暂缓** —— 理由：「权限管理在本项目实际业务中使用程度低 ⇒ 接线的收益低于其风险（挡住正常业务流程）」。⇒ **本条不再是「待拍板」，而是「已备好，等业务上真需要区分角色时再接」**。
> - **已完成（批次 1 · 机制）**：`require_permission(*codes)`（多码 OR、空参退化为仅登录校验、含登录校验）；`User.has_permission(code)`（`backend/identity/models/user.py:138`）；`sync_permissions()` **失活清理**（常量已删的旧码自动 `is_active=False`，不物理删）；全局开关 `settings.RBAC_ENFORCEMENT_ENABLED`（`backend/_moldx/settings/base.py`，默认 `False` = 影子模式：只 warning 不拦截）。
> - **已完成（批次 2a · 清残留）**：删 90 条上游模板残留码 + 11 条注释死码；常量重复码（147 条 / 146 唯一）随残留段整段删除而消失 —— 「查看试模工时」因对应模块**从未实现**而**不补回**（补回等于造一个点进去是空的菜单）。
> - **已完成（批次 2b · 常量重写 + 迁移）**：权限码规范为 `view_/create_/update_/delete_` 前缀 + 菜单码/操作码两层，**最终 99 条（23 菜单码 + 76 操作码）**；24 条改名映射 + 3 条废弃解绑；演示角色重设计（6 → 7 个角色 / 7 个演示账号）；迁移脚本 + 开发库幂等实测；**新增 23 例护栏**。
> - **暂缓（批次 3 / 4 · 接线）**：后端接口级 `require_permission` 与前端路由级 `meta.permission` **均未接**；当前形态是「**管理可用、执行未强制**」—— 角色授权界面生效、前端**按钮级** `hasPermission` 生效（**8 个页面/组件**：列表页 5 + 表单页 3），但**后端不拦截**，直接调 API 仍可越权。
> - **接线灰度步骤已备好**（草案 §6.2.6）：挂装饰器（开关仍 `False`）→ 跑一轮看 `[RBAC 影子模式]` 日志影响面 → 按日志补码 → 开关置 `True` → 闸门补「无权 ⇒ 403」护栏。
> - **仍待拍板**：D4（平台级资产 `promote_rule` 用权限码还是 `require_superuser`）、D5（权限码与「公司管理员」的关系，当前 `tenant_admin` 走 `all_active`）。

- **现象（残留）**：后端**存在**完整的权限计算（`User.get_permissions()`：超管全量 / 租户管理员按公司层级 / 普通用户按角色累积 `RolePermission`），前端**存在** `hasPermission()` 工具 —— 但：
  - 业务接口一律只挂 `require_login`，**没有任何一处按权限码校验**（且这是**经决策暂缓**，不是遗漏）；
  - 前端 `hasPermission()` 只在 mold / polymer / injection / auxiliary / filler 五个业务域的 **8 个页面/组件**使用，**工艺管理、规则中心、挖掘审核台等核心模块零使用**；
  - 权限码表（`backend/identity/const.py`）已按本产品业务重新定义（99 条），上游模板语义已清除 —— 该项**已修复**。
- **证据**：`backend/identity/models/user.py:91-121`（`get_permissions`）、`:138`（`has_permission`）、`backend/identity/decorators.py`（`require_permission`）、`backend/_moldx/settings/base.py`（影子模式开关）、`backend/identity/const.py`（99 条权限码）、`docs/rbac-permission-draft.md`（批次 1/2a/2b 实施记录与接线方案）、`frontend/src/utils/permission.ts:8-26`（`hasPermission`）、`backend/process/views/processes.py`（全量 `require_login`）。
- **影响**：「角色权限管理」页面当前是**可配置但执行未强制** —— 前端按钮禁用只是提示层，绕过前端直接调 API 即可越权。**影子模式的价值在于：接线前即可观测「哪些请求会被拦」，但它不能替代拦截本身**（用户已权衡后决定暂缓接线，风险已知）。
- **建议**：① **D4 / D5 口径拍板**（§六 第 1 条）；② 业务上真需要区分角色时，按 §6.2.6 的五步灰度**先接后端接口级**（收益最大、风险可控）→ 再接前端菜单级；③ 接线时同步在闸门补一条「无权用户 ⇒ 403」的护栏，防止后续重构把装饰器摘掉。
- **验收**：越权调用被后端拒绝（且 `RBAC_ENFORCEMENT_ENABLED = True`）；权限矩阵护栏测试进闸门。

### P1 — 影响交付与运营效率

#### P1-1 审计日志「有模型、无写入」 —— ✅ 已落地（2026-12-06，工作区未入库）

> **当前状态（2026-12-06）**：审计写入**已落地** —— 新增审计核心模块 `backend/identity/audit.py`（审计的**唯一写入方**），并在 **identity / masterdata / filecenter / process 四模块共 108 个写操作端点**接入 `OperationLog` 落库。原先「全仓零写入点」的判断**已不成立**。下方「现象 / 证据」保留为**落地前基线**（记录问题是怎么被发现的），实际处置见末段。
> **残留（不阻塞，但须知悉）**：审计**只落库、不呈现** —— `OperationLog` 至今**没有任何查询 API / 视图 / 前端页面** ⇒ 数据在库里，但要看只能连库查；另**无防篡改、无保留策略**（详见末段「仍未做」）。

- **现象（落地前基线）**：`identity/models/operation.py::OperationLog` 定义了完整字段（操作人快照 / 公司 / 组织 / 动作类型 / 操作对象 / IP / User-Agent / 结果 / 错误摘要），但**全仓零写入点** —— 只有模型定义与迁移。
- **证据（落地前基线）**：全仓检索 `OperationLog` 仅命中模型文件与迁移文件（4 处），无任何 `create()` 调用。
- **影响**：`architecture.md` §1.5 承诺的「调整过程可追溯、可审计」与「质量管理人员可审计」的核心价值**落不了地**；一旦出现越权或误操作，责任无法追溯。**新增暴露面**：Excel 导入链路是刚落地的**批量写入通道**（单次可写入成百上千条主数据），当前**完全无审计** ⇒ 「谁的账号导了 500 条数据」不可追溯。
- **建议**：在统一中间件或 service 基类层落审计写入（动作类型已枚举好，含 `login/logout/export/reset_password`）；区分「全量写」与「高危写」（删除 / 规则晋升 / 越限拦截）。
- **验收**：关键操作在审计表可查（谁、何时、对什么、做了什么、结果）—— **数据层已达成，呈现层未达成**（见「仍未做」）。

**本轮处置（已实施）**：

- **落点**：新增 `backend/identity/audit.py`（646 行）—— `audit_action(action, target_type, ...)` 装饰器 + `record_operation()` 函数 + 三个解析器（`result_field` 支持**点号路径**取嵌套 id / `result_fields` 多字段拼目标名 / `result_description` 把批量条数写进描述）；全局开关 `settings.AUDIT_LOG_ENABLED`（`backend/_moldx/settings/base.py:129`，默认 `True`）。
- **三条核心纪律**（写进模块 docstring，不是口头约定）：
  1. **写入永不打断业务** —— 写日志失败只 `logger.exception`，绝不向上抛。理由：「业务成功但审计没写进去」是**可观测**的缺口，「业务被审计写崩」是**不可接受**的事故。
  2. **写在业务事务之外** —— 装饰器在视图方法**返回 / 抛错之后**才落库，而业务侧 `transaction.atomic` 此时已提交或回滚 ⇒ 业务回滚**不会把失败痕迹一起抹掉**。
  3. **记快照，不记外键** —— `user_name` / `com_name` / `org_name` 是 `CharField` 快照，用户改名、公司改名、用户被删之后，历史日志仍显示**当时**的名称与归属。
- **接入范围（108 处）**：

  | 模块 | 文件 | 处数 | 覆盖操作 |
  |---|---|---|---|
  | identity | `views/auth.py`、`views/users.py`、`views/admin_{users,roles,companies}.py` | 34 | 注册 / 登录（含**登录失败**）/ SSO 登录 / 登出 / 改密 / 用户 / 角色 / 公司 / 组织 |
  | masterdata | `views/{projects,molds,polymers,filllers,injections,auxiliaries}.py` | 34 | 六类主数据 CRUD + **Excel 导入确认入库**（`action='import'`）+ **导出**（`action='export'`，含单个详情导出与宽表批量导出） |
  | filecenter | `views.py`、`space/views.py` | 8 | 上传 / 删除 / 下载 / 预览 / **租户令牌下载与预览**（无用户身份，按 `tenant_slug` 回填公司快照）/ 归档 / 从归档包取回 |
  | process | `views/processes.py`、`views/rules.py`、`views/mining.py` | 32 | 工艺档案 / 条件 / 参数 / 调机归档 / 调机反馈 / 算法初始化与优化 / 规则关键字与规则库 / 专家规则 / **规则晋升** / 挖掘审核（通过 / 驳回） |

- **两个值得记下的设计决定**：
  1. **审计装饰器必须放在装饰器链最外层**（这样鉴权失败、参数非法也会留痕）⇒ **`process/views/rules.py` 与 `process/views/mining.py` 的类级 `name="dispatch"` 鉴权统一降为方法级** —— 类级 dispatch 鉴权在方法**之前**执行，鉴权失败根本进不到方法级审计里；这是本轮发现的**结构性缺口**（不是风格偏好）。
  2. **`action` 受 `OperationLog.ACTION_CHOICES` 约束**（10 个值：create/update/delete/view/export/import/login/logout/reset_password/change_password）⇒ 业务细分语义（审核通过 / 驳回 / 规则晋升 / 调机归档）**写进 `description`**，不新造枚举值，避免模型与写入口径漂移；批量操作无单一目标 ⇒ 用 `NO_TARGET` 哨兵不落 `target_id`，条数写进 `description`。
- **回归护栏**：`backend/tests/pytest/test_operation_log_audit.py`（**33 例**）—— ① 核心落库语义（成功落**一条**且快照齐全 / 失败落 `status='failure'` 且**异常继续向上抛** / 审计写库失败**不拖垮业务** / 开关关闭一条不写 / 超长字段截断 / 无身份兜底「未认证」 / `target_id` 回退 URL 参数 / `NO_TARGET` 批量哨兵）；② 三个解析器；③ **HTTP 边界四模块端点级**（登录失败 / 主数据创建 / 文件上传 / 规则关键字创建）；④ **越权尝试也留痕**（未登录访问规则创建端点 ⇒ 落 `status='failure'` + `user_name='未认证'`）；⑤ **接入点护栏**（15 个文件路径 × 目标类型，防「新增模块忘接审计」与「有人把装饰器摘掉」）。
- **验证**：`pytest tests process -q`（闸门口径）→ **985 passed / 2 skipped**（基线 952 + 新增 33 ⇒ **零回归**）；`manage.py check` → 无问题；`makemigrations --check --dry-run` → 无变更（本轮无模型变更）。

**仍未做（不粉饰）**：

- **审计只落库、不呈现** —— `OperationLog` **至今没有任何查询 API / 视图 / 前端页面** ⇒ 「可查」这一环缺一块（数据在库里，但要看只能连库查）。
- **只读端点不记**（GET 列表 / 详情）—— 口径是「没有数据变更就没有可追的操作对象」；但**导出（export）与下载（view）已记**，因为这两个是数据出站。
- **审计日志自身的防篡改未做**（无哈希链 / 无只追加权限约束）。
- **无数据保留策略**（不自动清理 / 归档，长跑表会膨胀 ⇒ `AUDIT_LOG_ENABLED` 目前只能全开或全关，无分级）。
- **审计自身的读取鉴权口径未定** —— 一旦补查询接口，须一并决定「谁能看审计」（含跨租户口径），否则「审计表」本身会成为新的越权面。

#### P1-2 运维与部署配套缺失

- **现象**：~~无环境分层配置~~ → **已分层**（`base` / `dev` / `prod`，敏感项走环境变量注入、缺失即崩）；仍无数据库备份/恢复方案、无迁移演练流程、无发布与回滚手册、无数据库索引评审记录。
- **证据**：~~`backend/_moldx/settings.py` 单文件承载全部配置~~ → **已拆为 `_moldx/settings/` 包（base / dev / prod）**（2026-12-06）；仓库仍无任何部署脚本。
- **建议**：① 拆 `settings/` 包（base + dev + prod，敏感项走注入）；② 备份脚本 + 恢复演练；③ 迁移评审流程（每次 schema 变更附回滚脚本）；④ 发布清单（备份 → 迁移 → 部署 → 冒烟 → 回滚）。
- **验收**：新环境可按文档部署；备份可在空库完整还原。

#### P1-3 可观测性不足

- **现象**：只有 `app.log`（全量）与 `degradation.log`（WARNING 以上降级信号）两个文件日志；**请求日志被注释掉**（中间件里 `incoming_ts/outgoing_ts` 已采集却未输出）；无错误上报、无指标监控、无慢查询观测、无告警通道；`/api/health/` 只返回静态 `{status:"ok"}`，**不探测数据库**。
- **证据**：`backend/_moldx/settings/base.py`（日志配置 `build_logging`）、`backend/extensions/middlewares.py:19-21,62-64`（耗时采集但输出被注释）、`backend/identity/views/health.py:16-20`。
- **影响**：线上出问题只能翻文件日志；降级发生（模糊推理失败转经验兜底）虽已单独留档，但**无人知道**；数据库挂了 health 仍报 ok。
- **建议**：① 恢复结构化请求日志（method/path/status/耗时/user_id/trace_id）；② 给每次请求分配 `trace_id` 贯穿前后端；③ health 增 readiness（探 DB / 磁盘 / 依赖）；④ 降级日志接入告警；⑤ 关键指标（接口 P95、算法降级率、挖掘失败数）出面板。
- **验收**：一次用户报障可凭 trace_id 还原完整调用链。

#### P1-4 前端零自动化测试

- **现象**：`frontend/package.json` 2026-09-01 删除 `jest` / `ts-jest` 后**未补替代**（无 vitest / playwright / cypress）；而前端已有 79 个业务页面，其中多个大文件（`OptimizationCreate.vue` 1221 行、`TuningParameterPanel.vue` 919 行、`dashboard/index.vue` 889 行、`PolymerForm.vue` 872 行）承载复杂交互与数值组装逻辑。
- **证据**：`frontend/package.json`（devDependencies 无任何测试框架）；`frontend/src/views/process/optimization/components/parameterTransform.ts`（349 行纯函数转换逻辑，**天然适合单测但无单测**）。
- **影响**：调机链路的「参数 ↔ 建议 ↔ 轮次」映射改动只能靠人工点击验证，回归风险全压在操作者身上。
- **建议**：① 引入 Vitest + `@vue/test-utils`，优先覆盖纯函数层（`parameterTransform.ts`、`tuning-status.ts`、`utils/*`）；② 引入 Playwright 覆盖三条主干 E2E（登录→建档→初始化→调机→归档→导出）。
- **验收**：主干 E2E 进闸门，阻断交付。

#### P1-5 数据导入能力（主数据已落地，其余实体仍缺）

> **当前状态（2026-12-06，已入库）**：建议中的「统一导入框架」**已落地**并覆盖**超出建议范围**的 4 类主数据；**工艺档案 / 规则库 / 项目 / 辅机**仍无导入。
> - **已实施（框架）**：`backend/masterdata/services/excel/` —— `batch_excel_engine.py`（**宽表引擎**：列分组 + 行分层，支持 1:N 子组实体，如「模具 → 浇注系统 → 型腔 → 浇口」「注塑机 → 射台」）+ 各实体 spec/service（`mold_excel_batch_spec.py`、`polymer_excel_spec.py`、`filler_excel_spec.py`、`injection_excel_spec.py` 等）+ `unique_key.py`（唯一键在 service 层校验）；统一流程：**模板下载 → 上传校验（不写库）→ 错误清单回传（可下载）→ 确认入库（服务端重解析 + 事务入库）**，校验不通过时「本次未写入任何数据」。
> - **已实施（覆盖面）**：模具（**块状**单套 + **宽表**批量两种形态）、材料、填充物、注塑机 —— 共 **20 个导入 / 导出端点**（`backend/masterdata/urls.py`）；前端通用对话框 `frontend/src/components/ExcelImportDialog.vue`（含「下载模板 / 下载错误清单」）+ 各实体导入对话框。
> - **未覆盖**：**工艺档案 / 规则库 / 项目 / 辅助设备** 四类实体仍无批量导入。

- **残留现象**：`masterdata` 侧已具备双向能力；但工艺档案（`backend/process/`）、规则库、项目、辅助设备四类实体**无批量导入**。
- **证据**：`backend/masterdata/services/excel/`（15 个模块）、`backend/masterdata/urls.py:14-49`（导入 / 导出端点）、`backend/tests/pytest/test_*excel*.py`（导入链路测试）、`frontend/src/components/ExcelImportDialog.vue:1,82-85,116`。
- **影响**：主数据侧「客户上线手工录几百条」的**成本**已大幅下降；**工艺档案与规则库**的批量入库仍是实施成本洼地（且工艺档案的多版本血缘语义与主数据不同，不能直接套用宽表引擎）。
- **建议**：① 为**规则库 / 项目 / 辅机**复用现有宽表引擎快速接入；② **工艺档案**导入单独设计（版本 / 血缘 / 轮次关系需先定口径）。
- **验收**：现有 4 类主数据已满足「一份 Excel 批量导入 + 可下载的错误行清单」；待补实体接入同一框架。

#### P1-6 报表与效果度量薄弱（**效果看板已落地**，报告与案例库仍缺）

> **当前状态（2026-12-06，代码已落地并入库 `0a155e4`）**：建议中的 **① 效果看板** **已落地**（后端接口 + 前端面板）；**② 工艺报告导出（PDF）** 与 **③ 调机案例库** 仍缺。
> - **已实施（口径层）**：`backend/analytic/services/effect_metrics.py` —— 效果度量的**唯一真相源**（未变差率 / 实际落地率 / 平均收敛轮次 / 缺陷分布 TOP / 规则来源分布与命中率 / **挖掘规则参与轮次的变差率**）；接口 `GET /api/analytic/effect-metrics/?days=30`。
> - **已实施（来源层）**：规则来源（`rule_source` + 实测 `confidence`）从 ORM 一路透传到落库 JSON 的 `matched_rules` 项 ⇒ 才有「按来源分组度量」的前提（口径见 `docs/mining.md` §3.5）。
> - **已实施（前端）**：dashboard「调机效果度量」面板（容器 + 3 个子组件）⇒ 能直接回答「建议有多大用」「挖掘规则参与的轮次是不是更稳」。
> - **仍缺**：PDF/Word 工艺报告导出；调机案例库（成功案例可检索、可复用）。
> - **暂不实施**：「返工率」指标 —— 2026-12-06 决策：效果看板已满足当前需要；且返工率**无业务口径**（重复调机轮数不等于返工）⇒ **不做猜测口径**。

- **现象**：报表能力仍仅「列表导出」与「工艺参数导出」；`analytic` 已有 2 个聚合接口（原 `process-statistics` + 新增 `effect-metrics`），dashboard 已有 3 组图表/面板。缺：PDF/Word 工艺报告、案例库检索。
- **证据**：`backend/analytic/urls.py`（2 条路由）、`backend/analytic/services/effect_metrics.py`、`frontend/src/views/dashboard/components/`（`TrendChart` / `OriginPie` / `EffectMetricsPanel` + 3 个子组件）。
- **影响**：`architecture.md` §1.5 承诺的「质量管理人员关注缺陷率与质量数据」**已部分落地**（效果与缺陷数据可看）；但**对外的产品价值证明仍缺载体**（无 PDF 报告、无案例沉淀 ⇒ 说服力弱）。
- **建议**：① 工艺报告导出（PDF，含一轮调机的建议与效果）；② 调机案例库（成功案例可检索、可复用）；③ ~~「返工率」指标~~ → **暂缓**（口径无业务定义，暂不做）。
- **验收**：能回答「这个月系统帮我们省了几轮试模、建议采纳率多少」⇒ **已达成**（dashboard 效果看板）；**对外可交付的报告**仍待补。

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
| P2-4 | ~~**挖掘指标未进推理**~~ —— ✅ **已修复**（2026-12-06，Q11 方案 C）：`confidence` 已进排序（同 `priority` 内降序）与聚合加权（乘数 `μ × specificity × effectiveness × β`）；`priority` 回归「纯排序键」，一字两用问题消除 | `docs/archive/q11-mining-effectiveness-plan.md`、`docs/mining.md` §3.4、`docs/open-questions.md` Q11 | **剩余**：Apriori 的 `lift` / `support` 仍未映射到有效性度量（Q11 决策 D2 选① —— `lift` 不在 `RuleMethod` 里，用它须先加字段与迁移）；挖掘产物质量度量（置信度分布 / 命中率）尚无指标面板 |
| P2-5 | **API 契约无机器可读载体**：全仓无 OpenAPI / Swagger；接口契约只散落在 `docs/optimize.md` 等 Markdown | 全仓检索 `swagger`/`openapi`/`rest_framework` 零命中 | 用 `drf-spectacular` 或手写 OpenAPI YAML 导出，避免文档与实现漂移 |
| P2-6 | **工程卫生（两项已修复）**：`.gitignore` 里 `*/migrations/0*.py` 规则**已移除**（改为「迁移必须入库」的注释说明，并有闸门的 `makemigrations --check` 兜底）；`process/engines/` 空目录占位**已删**（无代码引用）；原 `_dev_refs/` 临时脚本目录已不存在（现存 `backend/process/references/` 是 6 份**正式**方法论 md，不是临时脚本）—— 前两项**已入库** | `.gitignore:36-39`、`backend/process/engines/`（已不存在）、`backend/process/references/`（6 份 md） | 把 `backend/process/references/` 纳入 `docs/README.md` 的文档索引（避免与「参考代码快照」混淆） |
| P2-7 | **i18n / 时区 / 可访问性**：`USE_I18N=False`、`USE_TZ=False`（业务时间依赖 naive datetime）；前端无错误边界（无 `onErrorCaptured`）、仅 zh-CN 单语 | `backend/_moldx/settings/base.py`（USE_I18N / USE_TZ）；`frontend/src/` 无 `onErrorCaptured` | 视客户结构决定是否多语；至少补前端全局错误边界与 `USE_TZ` 迁移评估 |
| P2-8 | **性能与容量无基线**：算法引擎单文件 2577 行、`fuzzy/engine.py` 1593 行、`consistent_params.py` 1267 行；无压测基准、无慢查询索引评审、无缓存 | `backend/process/algorithms/expert/algorithm_engine.py` 等 | 上生产前做一次压测基线（初始化 / 优化 / 列表 / 导出四条主路径），并按结果做索引与缓存优化 |

---

## 五、成熟度路线图（建议，未拍板）

### 阶段一 · 生产化底线（建议 2~3 周）

**目标**：从「内部可用」跨到「可交付客户、可承受真实流量」。

**当前推进位置**：`1.2`（P0-3 租户隔离）**已完成并配 10 组护栏**；`1.5` 的**①（闸门）已完成**（已落为本地脚本，远端自动化按决策移除）；`1.3`（RBAC）的**清单 / 机制 / 迁移 / 护栏已全部做完**（批次 1/2a/2b），**接线批次 3/4 经决策暂缓**（非遗漏）；`1.4`（审计写入）**已完成并配 33 例护栏**（2026-12-06，**工作区未入库**）；`1.1` 安全基线的**无依赖子集已完成**（配置三层拆分 / 密钥外置 / 中间件补齐 / 依赖分层，详见 P0-2）。⇒ 阶段一**不依赖业务方信息的子集已全部做完**，剩余只差**生产取值类**（域名白名单 / CORS / HTTPS）与**部署资产类**（WSGI / 反代 / 容器化）—— 理由见本节末「下一步重点建议」。

| 批次 | 内容 | 验收 |
|---|---|---|
| 1.1 | 安全基线（P0-2）：密钥外置、`DEBUG` 分环境、域名白名单、CORS 收敛、密码策略 | 生产 profile 下无明文凭据 |
| 1.2 | 租户隔离修复（P0-3）+ 全仓按 id 取数横向排查 + 越权护栏 | 越权用例全部拒绝并入闸门（P0-3 加固已落地并配 10 组护栏；横向排查已收尾，无剩余漏点） |
| 1.3 | RBAC 后端落地（P0-4）：权限码清单 + `require_permission` + 矩阵单测 | **清单 / 机制 / 迁移 / 护栏已全做完**（99 条码 + 23 例新护栏 + 7 角色重设计）；越权调用被拒需**接线**（批次 3/4，**经决策暂缓** —— 等业务上真需要区分角色时再接，步骤已备好） |
| 1.4 | 审计写入（P1-1） | 关键操作可追溯（**已完成**：四模块 108 个写操作端点落 `OperationLog` + 33 例护栏；**残留**：审计无查询 API / 页面，「可查」的呈现层未做） |
| 1.5 | 闸门 + 镜像化（P0-1） | 提交自动检查（**闸门已落为本地脚本**，`process/` 下 6 个测试文件已覆盖；远端自动化按决策移除）；`docker compose up` 起全栈（**未做**） |

### 阶段二 · 交付与运营（建议 3~4 周）

**目标**：让客户「用得起来、管得住、看得见」。

| 批次 | 内容 | 验收 |
|---|---|---|
| 2.1 | 部署与运维资产（P1-2）：环境分层 settings、备份恢复、发布与回滚手册 | 空机器按文档部署成功 |
| 2.2 | 可观测性（P1-3）：请求日志 + trace_id + readiness + 降级告警 | 凭 trace_id 还原一次报障 |
| 2.3 | 导入能力（P1-5）：模板 + 校验 + 错误清单 + 事务入库 | 批量导入主数据（**已完成**：模具 / 材料 / 填充物 / 注塑机；工艺档案 / 规则库待补） |
| 2.4 | 通知待办（P1-7）+ 调度配置入库（P1-8） | 候选规则自动触达审核人 |
| 2.5 | 效果看板与报告（P1-6）+ 前端测试网（P1-4） | 能量化系统价值（**效果看板已完成**：dashboard 调机效果度量面板；**PDF 报告待补**） |

### 阶段三 · 产品深化（建议持续）

- ~~规则挖掘指标进推理排序（P2-4）~~ —— ✅ **已完成**（2026-12-06，Q11 方案 C：`confidence` 进排序与加权）；剩余：挖掘产物质量度量（**置信度分布与命中率面板已完成**（Q12 效果看板）；`lift` / `support` 映射未做）；
- LLM 引擎接真实 RAG，或从引擎池退役（P2-1）；
- 案例库 / 知识沉淀检索、调机思维链的产品化表达（见 `docs/open-questions.md` §调机思维链 T1/T6/T7）；
- 多语 / 时区 / 可访问性（P2-7）；
- 性能与容量基线（P2-8）；
- 商业化能力（license、订阅、配额、数据隔离 SLA）。

### 下一步重点建议（2026-12-04 定，2026-12-06 重定）

> **2026-12-06 现状更新（结论变更）**：`1.3` 的**清单 / 机制 / 迁移 / 护栏已全部完成**，而**接线是经决策主动暂缓**的（2026-12-05「暂时不用挂 permission」，理由：权限管理在本项目实际业务中使用程度低）⇒ **「把 RBAC 接上」已不再是下一步重点**。阶段一真正可动、且**不依赖业务方信息**的只剩两件：**`1.1` 安全基线的无依赖子集**与 **`1.4` 审计写入**。
>
> **2026-12-06 补记**：`1.1` 的**无依赖子集已落地**（配置三层拆分 + 密钥外置 + 中间件补齐 + 依赖分层，详见 P0-2）⇒ 阶段一当时只剩 **`1.4` 审计写入**这一件可动；`1.1` 剩余部分只差**生产取值**与**部署资产**。
>
> **2026-12-06 再补记（第五轮）**：**`1.4` 审计写入已落地**（四模块 108 个写操作端点 + 33 例护栏，详见 P1-1）⇒ **阶段一所有不依赖业务方信息的子集已全部做完**；`1.1` 剩余部分只差**生产取值**与**部署资产**。⇒ 下一步可动的只剩两类：**需要生产信息的**（域名白名单 / CORS / HTTPS / WSGI / 容器化）与**需要业务拍板的**（见 §六）。

**`1.1` 的无依赖子集已落地（2026-12-06）** —— 详见 P0-2；剩余只差**取值类**（域名白名单 / CORS / HTTPS 开关）与**部署类**（WSGI 服务器 / 反代 / 容器化），均待生产信息。

**为什么是它**：

1. **它是唯一的生产硬门槛**：其余缺口都可以「先内部用着」，而 `DEBUG=True` + 硬编码 `SECRET_KEY` + `ALLOWED_HOSTS=["*"]` + CORS 全开 —— 客户第一次做安全扫描就会全部命中，**这一条挡住的是「能不能交付」而不是「好不好用」**。（注：**「密码策略关闭」一项经核实为误判** —— 自研认证下真正的策略早已在跑。）**这四项已于 2026-12-06 落地。**
2. **可以拆出不依赖业务方的子集**：原报告把整条 `1.1` 推到「拿到生产域名后一次性做完」，但**只有域名白名单与 CORS 收敛需要生产域名**；`DEBUG` 分环境、`SECRET_KEY` 外置、`SecurityMiddleware` 补齐 **三项零外部依赖**（**「密码策略启用」一项经核实为误判** —— 本项目自研认证、`django.contrib.auth` 未安装，Django 的 `AUTH_PASSWORD_VALIDATORS` 是死配置；真正的策略 `check_pwd_strength` 早已在跑）。项目里已有现成范式 —— 「独立配置模块 + 只覆盖差异项」这条路**已验证可行**（原 `backend/_moldx/ci_settings.py` 就是这个范式的样例：只覆盖连接参数、其余继承主 settings；它随远端 CI 一并删除，但**模式本身不需重新设计**）⇒ 生产配置外置照此套路做即可。
3. **它紧邻已落地的东西**：闸门已就位（本地脚本）、导入链路已就位，现在补安全基线能一次把「可交付性」的地基填平；而审计（`1.4`）放在其后，能复用同一批中间件钩子。（`1.4` 已于第五轮完成，见 P1-1。）

**~~紧接着做 `1.4` —— P1-1 审计写入~~** —— ✅ **已完成**（2026-12-06，详见 P1-1）。当时的判断依据仍然成立：Excel 导入是**新增的高危批量写入通道**（一次可写入成百上千条主数据），而 `OperationLog` 当时仍**零写入点** ⇒ 现状是「谁的账号导了 500 条数据」**不可追溯**。这个缺口不是凭空找的活，而是**导入链路落地后新产生的暴露面**。落地后该暴露面已封堵（导入 / 导出均落 `import` / `export` 审计）；**新留下的尾巴**是「审计只落库不呈现」—— 若要补查询接口，属**新增功能**（而非「关掉已有缺口」），且须一并拍定审计读取鉴权口径。

**暂不优先的原因**：

- **RBAC 接线**（`1.3` 批次 3/4）：**经决策暂缓**，理由成立。恢复时按草案 §6.2.6 的五步灰度，**先接后端接口级 → 再接前端菜单级**；现在不需要做。
- **P1-3 可观测性**（阶段二 `2.2`）：同属事后能力，暂缓。
- **容器化 / 部署资产**（`1.5` ③④）：等部署环境信息，现在做易返工。

---

## 六、待拍板清单（本报告不自行决定）

| # | 待拍板项 | 归属 |
|---|---|---|
| 1 | RBAC 剩余的两个口径：**D4**（平台级资产 `promote_rule` 用权限码还是 `require_superuser`）、**D5**（权限码与「公司管理员」的关系，当前 `tenant_admin` 走 `all_active`）—— 权限码清单本身（D1/D2/D3）**已拍板并实施**（99 条，见 `docs/rbac-permission-draft.md` §6.4） | 产品 + 业务 |
| 2 | 是否引入 Celery 等任务队列，或维持 cron + 轻量任务表 | 架构 |
| 3 | 是否做多租户数据隔离 SLA 与独立库方案 | 业务 + 架构 |
| 4 | LLM 引擎是「接真能力」还是「退役」 | 产品 + 架构 |
| 5 | 是否把 `*.md` 迁移改口为「实时文档 + 状态表」，并建立文档漂移巡检 | 文档治理 |
| 6 | 导入功能的优先级 —— 主数据导入**已落地**，待拍板的是**剩余实体**（工艺档案 / 规则库 / 项目 / 辅机）的优先级与先后 | 产品 |
| 7 | 超管与租户管理员的用户管理可见范围是否还需细分（如租户管理员能否跨组织看本公司全部用户）—— 当前口径：租户管理员只看**本租户**；是否再细分待定 | 产品 + 业务 |
| 8 | **审计查询与呈现层**是否要补（`OperationLog` 已落库 108 个写操作端点，但**无查询 API / 页面**）—— 若补，须一并拍定：① **谁能看审计**（超管 / 租户管理员 / 审计岗 / 普通用户？）；② **跨租户可见性**（审计表是否按 `company_id` 隔离）；③ 保留策略与清理周期 | 产品 + 安全 |

---

## 七、本次评估未覆盖 / 待补测项

明确标注**未做**，避免误读为「已通过」：

- **未做浏览器实测**：UI 可用性、响应式适配、可访问性、加载性能均未验证；
- **未做压测**：并发下的初始化 / 优化 / 导出耗时未知；
- **未做渗透测试**：P0-3 / P0-4 为代码走查结论，实际攻击面可能更宽；
- **已补跑测试套件**：本轮（P0-3 加固，含第二轮 identity 域 / 射台 / 血缘补记、第三轮 filecenter 文件域补记）实跑全量 `pytest` —— **456 passed / 2 skipped**；7 个 `tests/guards/verify_*.py` 护栏脚本退出码全 0（其中租户隔离护栏 10 组用例，另做过两次反向验证：临时还原旧逻辑后护栏如期报错，确认非假绿）。报告其余结论仍以静态走查为准，未做压测 / 浏览器实测 / 渗透测试；文件域落地改造后最新实跑全量 `pytest` —— **541 passed / 2 skipped**（新增归属枚举对齐、归档空间、HTTP 边界等护栏）；**2026-12-06 最新实跑 `pytest tests process -q` —— 919 passed / 2 skipped**（新增 Excel 导入链路、RBAC 机制、跨端词表对齐、模糊推理转换层口径一致性等测试），7 个护栏脚本仍全 0；**2026-12-06 第五轮再实跑 `pytest tests process -q` —— 985 passed / 2 skipped**（新增操作审计 33 例护栏；基线 952 ⇒ **零回归**），`manage.py check` 无问题、`makemigrations --check --dry-run` 无变更（本轮无模型变更）；
- **Q11 改动的验证证据（2026-12-06）**：改动前后**激活度对比** + 黄金快照逐条比对 —— 差异**全部归因**（18 条 1 ulp 末位差异来自乘数个数变化，72 条 repr 差异来自 numpy 2.x 的标量表示，**均非逻辑漂移**）；新增两个探针把「`priority` 不是乘数」「有效性参与加权」钉进黄金回归锁（用旧内核副本对照验证：priority 5:1 → 1:1）；护栏回归 **5 PASS / 2 FAIL，与基线完全一致**（两项失败均为本地库数据不完整，且异常发生在**调用推理网之前**）；
- **闸门的覆盖边界（2026-12-06 更新）**：闸门已从远端 workflow 降级为**本地脚本**（`backend/tests/run_gates.py`），pytest 步骤为 `pytest tests process -q` ⇒ **已覆盖** `backend/process/algorithms/fuzzy/` 下的 6 个测试文件（`fuzzy_core/tests/` 3 + `library/tests/` 2 + `library/files/tests/` 1）—— 覆盖缺口已补；**代价**是闸门靠人触发；
- **入库状态（2026-12-06 更新）**：本报告引用的**导入链路、闸门、RBAC 批次 1/2a/2b** 原为**工作区未提交**状态（52 个已跟踪文件改动 + 30 个新增文件）⇒ **已拆分为 5 个 commit 全部入库**（RBAC → Excel 导入 → 闸门 → 前端 → 文档），工作区丢失风险已解除；其后又入库 **Q11 落地**（3 个 commit）与 **CI 降级**（2 个 commit）；**第五轮的 P1-1 审计写入（19 个代码文件）与本报告（共 20 个文件）仍在工作区未入库**；
- **横向排查的边界**：本轮「按 id 取数」排查覆盖 service 层与 view 层的调用点；`condition.get_condition_with_history` / `update_condition_info` 为**全仓无调用的死代码**，未纳入改动（前者无租户过滤）—— 属历史遗留死路径，不影响当前运行，但不在「无剩余漏点」的保证范围内；
- **未评估算法数值正确性**：仅评估「是否可交付、可运维」，不评估「算得准不准」；
- **未评估上游 `molding-expert`**：仅在「数据契约一致性」层面提及。

---

## 附录 · 证据索引

| 主题 | 核对位置 |
|---|---|
| 生产安全配置 | `backend/_moldx/settings/prod.py`（密钥 / 白名单 / 库凭据）、`backend/_moldx/settings/base.py`（中间件 / 日志结构）、`backend/_moldx/settings/_env.py`（必填校验）、`backend/.env.example`（变量清单） |
| 中间件 / 统一响应 / 异常分流 | `backend/extensions/middlewares.py:15-116` |
| 模型基类（软删 / 租户字段） | `backend/extensions/models.py:250-459` |
| 认证与鉴权装饰器 | `backend/identity/decorators.py`（`require_login` / `require_superuser` / `require_permission`） |
| 权限计算（已备齐，接口级未接线） | `backend/identity/models/user.py:91-121`（`get_permissions`）、`:138`（`has_permission`） |
| 前端权限工具（按钮级生效，8 个页面/组件） | `frontend/src/utils/permission.ts:8-26`、`frontend/src/views/{mold,polymer,injection,auxiliary,filler}/pages/*.vue` |
| 审计（模型 + 写入落地） | 模型 `backend/identity/models/operation.py:6-66`；**写入核心 `backend/identity/audit.py`（646 行：装饰器 + 落库 + 快照 + 三个解析器）**；开关 `backend/_moldx/settings/base.py:129`；接入点 `backend/{identity,masterdata,filecenter,process}/views/**`（共 108 处）；回归 `backend/tests/pytest/test_operation_log_audit.py`（33 例） |
| 租户越权路径（基线状态） | `backend/masterdata/services/{mold,polymer,injection,auxiliary,filler,project}_service.py`（`_get_*_by_id` / `get_*_info`）、`backend/masterdata/views/{molds,polymers,injections,auxiliaries,filllers,projects}.py`（详情 GET）、`backend/process/services/parameter_initialize.py`、`backend/process/services/condition.py:404-408`、`backend/process/services/parameter.py:94-103`、`backend/process/views/processes.py:351-409` |
| 租户隔离落点与护栏 | `backend/utils/db.py`（`scope_by_tenant`）、`backend/tests/guards/verify_tenant_isolation.py` |
| 租户隔离第二轮（identity 域 / 射台 / 血缘 / 组织归属） | `backend/identity/services/{user,role,company}_service.py`、`backend/identity/views/admin_{users,roles,companies}.py`、`backend/masterdata/services/injection_service.py`、`backend/process/services/parameter.py`（`resolve_lineage_source`）、`backend/process/services/condition.py`（`_get_lineage_source_parameter`） |
| 业务接口仅登录校验 | `backend/process/views/processes.py`、`backend/process/views/rules.py`、`backend/process/views/mining.py` |
| 算法分层红线 | `backend/process/services/optimize_chain/__init__.py` |
| 规则挖掘闭环 | `backend/process/algorithms/mining/core.py`、`backend/process/services/mining.py`、`mining_landing.py`、`mining_review.py`、`backend/process/views/mining.py` |
| 挖掘有效性进推理（Q11） | `backend/process/algorithms/fuzzy/fuzzy_core/profiles.py`（`RuleProfile.effectiveness`）、`library/semantics.py`（`resolve_effectiveness` / `mining_confidence_sort_key`）、`library/adapters.py`、`fuzzy_core/models/nets.py`（聚合乘数）、`docs/mining.md` §3.4 |
| 推理口径黄金回归锁 | `backend/tests/fuzzy_kernel/_snapshot_core.py`、`backend/tests/fuzzy_kernel/_golden_M1.json` |
| LLM 占位 | `backend/process/algorithms/llm/llm_algorithm.py:41-86` |
| 挖掘未入 Registry | `backend/process/algorithms/__init__.py:59-69` |
| 导出能力 | `backend/reporting/urls.py`、`backend/reporting/services/list_export_service.py`、`process_export_service.py` |
| 统计能力 | `backend/analytic/urls.py`、`backend/analytic/services/statistics.py` |
| 闸门（已降级为本地脚本） | `backend/tests/run_gates.py`、`frontend/scripts/run_gates.mjs` |
| 远端 CI（已删除） | `.github/workflows/backend-ci.yml`、`.github/workflows/frontend-ci.yml` —— **已删除**（在当前工作方式下永触发不到） |
| CI 残留（已清理） | `frontend/.circleci/config.yml` —— **已删除**（已入库） |
| 远端 CI 附属配置（已删除） | `backend/_moldx/ci_settings.py` —— 随远端 CI 一并删除（曾含明文库凭据默认值，先改为必填环境变量、后删除） |
| 前端无测试框架 | `frontend/package.json`（devDependencies） |
| 测试资产规模 | `backend/tests/pytest/`（64 文件）、`backend/process/algorithms/fuzzy/`（6 文件：内核 3 + 转换层 2 + 文件源 1）、`backend/process/algorithms/expert/tests/`（10 脚本）、`backend/tests/guards/`（7 脚本） |
| Excel 导入框架（宽表引擎 + 各实体 spec/service） | `backend/masterdata/services/excel/`（`batch_excel_engine.py` + 模具 / 材料 / 填充物 / 注塑机四套 spec & service + `unique_key.py`）、`backend/masterdata/urls.py:14-49` |
| Excel 导入前端入口 | `frontend/src/components/ExcelImportDialog.vue`、`frontend/src/views/{mold,polymer,filler,injection}/components/*ImportDialog.vue` |
| RBAC（机制 / 99 条权限码 / 迁移 / 接线方案） | `backend/identity/decorators.py`、`backend/identity/models/user.py:138`、`backend/_moldx/settings/base.py`、`backend/identity/const.py`、`backend/bootstrap/management/commands/migrate_permission_codes.py`、`docs/rbac-permission-draft.md`（§6.2~§6.4 实施记录） |
| 路由与菜单 | `frontend/src/router/index.ts:1-366` |

---

*报告生成：2026-12-04 · 基线 `382a8ea` · P0-3 加固实施至 `2cf6775`*
*回写 1（2026-12-06）：已提交基线 `7a76e17` 起共 5 个 commit（RBAC / Excel 导入 / 闸门 / 前端 / 本文档）· 工作区已清空*
*回写 2（2026-12-06）：远端 CI 按决策移除，闸门降级为本地脚本（`backend/tests/run_gates.py` + `frontend/scripts/run_gates.mjs`）；`backend/_moldx/ci_settings.py` 一并删除*
*回写 3（2026-12-06）：**P2-4 挖掘有效性进推理（Q11 方案 C）落地并入库**；测试资产规模与推理口径回归锁资产同步更新；基线推进至 `f28e8de`*
*回写 4（2026-12-06）：**Q12 来源可追溯 + 效果度量入库**（`0a155e4`）+ **P0-2 安全基线配置层入库**（`af5ba5a`）+ 本报告入库状态口径同步修正*  
*回写 5（2026-12-06）：**P1-1 审计写入落地** —— 新增 `backend/identity/audit.py`，identity / masterdata / filecenter / process 四模块共 **108 个写操作端点**接入 `OperationLog` 落库，配 **33 例**回归护栏；实跑 `pytest tests process -q` = **985 passed / 2 skipped**（基线 952，零回归）；**本轮改动（19 个代码文件 + 本报告，共 20 个文件）仍在工作区未入库***
*本文所有结论均基于上述可核对位置；口径变化后请同步更新对应位置。*
