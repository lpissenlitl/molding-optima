# 规则挖掘与规则库 · 实时文档

> 本文是**规则挖掘与规则库模块的唯一实时文档**：挖掘闭环的现行口径、候选规则审核流、
> 规则库的可见性与分层加载口径。
>
> 章节：
>
> - **目标与边界** —— 三层中间态、数据载体判据、权限前提
> - **候选规则审核流** —— 端点、状态机、租户隔离、序列化
> - **落地接线** —— 挖掘规则翻译成生效规则的三件事
> - **样本触发时机** —— 触发判据、调度入口、关键约束
> - **规则库可见性与经验晋升** —— 可见性判据、公共库、晋升动作
> - **专家规则的库定位** —— 平台层 + 租户层分层叠加、写权限
> - **相关模块索引**
>
> **代码与本文冲突时以代码为准**，并回头修正本文。
>
> 历史文档（已落地的一次性计划、诊断报告、批次设计稿）见 `docs/archive/`。
> 未决口径见 `docs/open-questions.md`。

---

## 一、目标与边界

### 1.1 三层中间态

```
TuningRecord（业务流水，DB）
    ↓ collect（提炼：调机记录 → 样本）
MiningSample（样本池，JSONL 文件语料，append-only）
    ↓ mine（Apriori 关联规则）
MiningRule（候选规则，DB，pending 待审核）
    ↓ approve（审核通过 → 翻译为规则方法）
RuleMethod（生效规则，DB，source='rule_miner'）  ← 参与 FuzzyEngine 推理
```

### 1.2 数据载体判据

**有人参与 → DB；纯机器追加的事实流 → 文件。**

- 候选规则有审核状态机与审核字段 ⇒ DB
- 训练样本池是只写不改的事实流，追加 O(1) 且抗中断 ⇒ JSONL 文件
  （路径 `{STORE_PATH}/{tenant_slug}/mining/samples/company_{company_id}.jsonl`）

### 1.3 权限前提

**审核流全部端点仅管理员可访问**（`require_admin`：`is_superuser` 或 `is_tenant_admin`）。

三道闸：

| 层 | 位置 | 作用 |
|---|---|---|
| 后端 | `views/mining.py` 4 个端点全部 `@method_decorator(require_admin)` | 唯一的强制点 |
| 路由 | `router/index.ts` 两条路由 `meta.adminOnly = true` | 拦「直接输 URL / 收藏链接」 |
| 菜单 | `sidebar/index.vue` `parseMenu` 消费 `meta.adminOnly` | 非管理员**看不到入口** |

---

## 二、候选规则审核流

### 2.1 端点

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/processes/mining-rules/` | 候选规则列表（分页 + 筛选） |
| GET | `/api/processes/mining-rules/<id>/` | 详情（含落地预览、证据样本、审核记录） |
| POST | `/api/processes/mining-rules/<id>/approve/` | 通过（原子地完成审核 + 落地） |
| POST | `/api/processes/mining-rules/<id>/reject/` | 驳回（**必须**填写意见） |

错误码（process 模块 91-99 段）：

```python
ERROR_MINING_RULE_NOT_FOUND    = BizErrorCode.create(MOD_PROCESS, 91, "候选规则不存在")
ERROR_MINING_RULE_REVIEWED     = BizErrorCode.create(MOD_PROCESS, 92, "候选规则已审核")
ERROR_MINING_RULE_NOT_LANDABLE = BizErrorCode.create(MOD_PROCESS, 93, "候选规则无法落地")
```

### 2.2 状态机

```
pending ──approve──> approved（同时落地，事务原子）
        └─reject───> rejected（必须带意见）
```

**关键约束**：

1. **通过与落地在同一个事务里** —— 落地失败要整体回滚，状态保持 `pending`，
   不能出现「通过了但没生效」的中间态。
2. **驳回必须写意见** —— 没有理由的驳回对规则挖掘没有反馈价值
   （缺意见 ⇒ `ERROR_REQUIRED_FIELD` / 100003）。
3. **重复审核被拒** —— 非 `pending` 状态再审核 ⇒ `ERROR_MINING_RULE_REVIEWED` / 107092。
4. **审核状态不被重置** —— 挖掘重算指标时（`_persist_rules`）不把已审核规则打回 `pending`，
   避免审核流程被反复打断。

### 2.3 租户隔离口径

```python
def _scope(queryset, company_id, is_superuser):
    if is_superuser and company_id is None:
        return queryset          # 平台超管未接管 ⇒ 看全部
    return queryset.filter(company_id=company_id)
```

平台超管**接管租户后**（`company_id` 非空）一律跟租户走，**但不并入系统演示公司**
—— 候选规则是本公司挖掘产物，混入别家规则会让置信度失真。

落地时的公司解析用**规则自身的公司**（`_resolve_company`）：
`RuleKeyword` 是按公司登记的，用 `None` 算会一条参数都查不到。

### 2.4 序列化

**不用 `to_dict()`** —— 那会吐 `company_id` / `is_deleted` 等内部字段，
且不提供 `defect_text` 这类展示聚合字段。改为自写 `serialize_mining_rule()`。

### 2.5 前端审核台

| 关注点 | 文件 |
|---|---|
| 类型 | `frontend/src/types/mining.ts` |
| API 封装 | `frontend/src/api/mining.ts` |
| 列表页 | `frontend/src/views/process/mining/pages/MiningRuleList.vue` |
| 详情页 | `frontend/src/views/process/mining/pages/MiningRuleDetail.vue` |

**详情页能力**：规则内容（缺陷项含等级、变更项含前后值与方向、后件标签）、指标
（support / confidence / lift / 样本数）、**落地预览**（可落地的规则串 + 被跳过的项及原因）、
审核操作区（驳回强制填意见）、审核记录、证据样本。

**易踩坑**：前端 `request.ts` 拦截器返回 `response.data`（即 `{status, msg, data}`，
**不剥离外层**）⇒ 调用方需用 `res.data?.items || res.items` 兼容。

**路由 meta**：vue-router v4 的 `RouteMeta` 默认是 `Record<string | number | symbol, unknown>`
⇒ 只能用 `meta.adminOnly === true` 判等，不能声明新的 meta 类型字段。

---

## 三、落地接线

落位：`backend/process/services/mining_landing.py` —— 把挖掘规则翻译成 `RuleMethod`。

### 3.1 落地翻译三件事

| 事项 | 说明 |
|---|---|
| **命名空间转换** | 挖掘样本 `changes[].param` 存**业务名**（`inj_pres_1`）；`RuleKeyword.keyword_name` 存**算法名**（`IP0` / `PP0` / `BT1` / `SHORTSHOT`）⇒ 必须先 `to_algo_name` |
| **变更前值 → 档位** | 用**该字段自身**的 `fuzzy_level` 查档位词表（`LEVEL_WORDS_BY_LVL`），不能套用别的字段的词表 |
| **证据均值 → 动作量** | 受 `action_max_val` / `step` 约束 |

### 3.2 只落地「正向 + 有动作」

- 后件 ∈ `POSITIVE_LABELS` = `{qualified, improved}`
- 必须有参数变更
- 动作方向与当前档位不得相悖

⇒ `unqualified` / `worse` 后件的候选规则**不可落地**（approve 返回 107093，状态保持 pending）。

### 3.3 挖掘库自动参与推理

- 新建挖掘专用规则库 `rule_miner`（`library_type='fuzzy'`、`is_active=True`）
- 选库取全部 `is_active` 且 `library_type=='fuzzy'` 的库
  ⇒ `rule_miner` **无需额外接线即被推理层加载**
- 取规则按 `rule_library_id` + `defect_code` + `is_active` 过滤

**推理层 `process_parameter` 键是算法名**：实测 `{'IP0': 50}` 命中挖掘规则；
`{'inj_pres_1': 50}` 不命中 ⇒ 推理层口径与挖掘规则口径**一致**，无需二次转换。

### 3.4 挖掘有效性进推理（排序 + 加权）

> **2026-12-06 已落地**（Q11 方案 C）。过程稿见 [archive/q11-mining-effectiveness-plan.md](archive/q11-mining-effectiveness-plan.md)。

**两个语义被拆开**（此前 `priority` 一字两用）：

| 字段 | 语义 | 作用位置 |
|---|---|---|
| `priority` | **人为设定的先后** | 纯排序键（**不再当权重乘数**） |
| `effectiveness` | **这条经验有多可信** | 聚合乘数 + 同 `priority` 内的二级排序键 |

**聚合乘数**：`μ × specificity × effectiveness × β`
（原为 `μ × priority × specificity × β`）

**有效性取值**（`library/semantics.py::resolve_effectiveness`）：

- 挖掘规则（`source == 'rule_miner'`）⇒ 取**实测** `confidence`（无实测指标时按中性 `1.0`）；
- 其余来源（人工规则、文件来源）⇒ **恒为 `1.0`（中性）**。

【注意】**人工规则不补「有效性」标注** —— 人工规则的 ORM `confidence` 默认值就是 `1.0`，
与实测值**不可区分** ⇒ 只能按 `source` 判，不能按「confidence 是否等于 1」判。

**二级排序键**（`library/semantics.py::mining_confidence_sort_key`）：
同一 `priority` 内，挖掘规则按实测置信度**降序**排在人工规则之前；
人工规则之间保持原有相对顺序（`sort` 的稳定性保证）。

**尚未纳入**：Apriori 的 `lift` / `support` —— `lift` 不在 `RuleMethod` 里，
要用它须先加字段与迁移（Q11 决策 D2 选①，本次只做 `confidence`）。

### 3.5 来源可追溯 + 有效性度量

> **2026-12-06 已落地**（Q12）。过程稿见 [archive/q12-source-traceability-and-effect-metrics-plan.md](archive/q12-source-traceability-and-effect-metrics-plan.md)。

**来源透传链**（契约归内核所有 ⇒ 来源随 `RuleProfile` 走）：

```
ORM RuleMethod(source, confidence)
  → RuleRecord(rule_source, confidence)          ✓ Q11 已搬
  → RuleProfile(rule_source, confidence)         ✓ Q12 新增（内核契约）
  → tsk_inference 输出 5 元组（第 5 项 = 来源元信息）
  → RuleAdjustment(rule_source, confidence)
  → matched_rules 项的 rule_source / confidence  ✓ 落库 JSON 内
```

| 字段 | 语义 | 参与计算？ |
|---|---|---|
| `rule_source` | 来源类型（`expert` / `rule_miner` / `llm` / `portable`；空串 = 未标注） | **否**（只标注） |
| `confidence` | **实测**置信度（挖掘规则 = Apriori confidence；其余来源 = `None`） | **否**（有效性已折算进 `effectiveness`） |

【注意】`confidence` 与 `effectiveness` **不能互相反推**：`effectiveness` 是折算后的**混合值**
（人工规则 = 1.0 中性，挖掘规则 = 实测值）⇒ 两者在该字段上**完全一样**（都是 1.0）
⇒ 保留原始实测值，才可能按来源分组度量。

【注意】人工规则的 ORM `confidence` 默认值就是 `1.0`，**不是实测值**
⇒ 适配层已归一为 `None`（`library/adapters.py::_mining_confidence`）；
且**只能按 `source` 判来源**，不能按「confidence 是否等于 1」判。

**挖掘规则有效性度量**（`GET /api/analytic/effect-metrics/` 的 `mining_effectiveness`）：

| 口径 | 判据 |
|---|---|
| **参与** | 该轮建议的 `matched_rules` 里含**任一** `rule_source == 'rule_miner'` 的规则 |
| **变差** | 子轮 `TuningRecord.result == 'worse'`（**不是** `is_adopted`，见 [optimize.md](optimize.md) 效果度量口径 §三） |
| **分组** | 已评价轮（子轮有结果且不是 `pending`）按「是否参与」分两组 ⇒ 各算变差率 |
| **结论** | 两组变差率对比；**任一组无样本 ⇒ 明说「样本不足，暂无法比较」**，不硬凑结论 |

【注意】来源信息只挂在**规则级**（`matched_rules` 项内）⇒ 建议级的 `Recommendation.source_type`
**用不上**（挖掘规则经模糊引擎加载，落库 `source_type` 实为 `'fuzzy'`）。

**存量边界**：Q12 之前落库的 `matched_rules` **没有** `rule_source` 键
⇒ 那些轮次归「未标注来源」，**不猜、不回填**
⇒ 「挖掘规则参与轮次」的样本从 Q12 上线后才开始积累。

---

## 四、样本触发时机

### 4.1 决策结论

| # | 决策点 | 结论 |
|---|---|---|
| 1 | **触发标签集合** | **与采集器口径一致**：`qualified` / `unqualified` / `improved` / `worse`（`unchanged` 与 `pending` 不触发） |
| 2 | **触发方式** | **定时任务批量跑** —— 项目无任务队列基础设施（无 celery / redis / rq / apscheduler / threading），挖掘走独立调度入口，由运维侧 cron 拉起 |
| 3 | **触发频率** | **攒够最小样本数再挖**：语料可用样本数 ≥ `min_samples` **且** 语料最新样本 > 上次挖掘水位 |

标签集合这条修正过旧口径「result 定稿（qualified 或 unqualified）」——
现行标签体系已扩展为 5 个，且实测候选规则中多数后件是 `improved`；
若只按 qualified/unqualified 触发，绝大部分经验采不上。

### 4.2 为什么是「定时」而不是「定稿即挖」

挖掘是 Apriori **全量重算**（每次基于整个语料重算指标）：

- 放在定稿请求里会拖慢响应；
- 更会让业务请求承担挖掘失败的连带风险。

⇒ 定稿请求只负责把经验写进调机流水（`TuningRecord`）；挖掘由独立调度入口承担。

### 4.3 触发标签口径 = 采集器口径

标签过滤**已在采集器内**（`algorithms/mining/collect.py`）：

```python
TuningRecord.objects.filter(result__in=VALID_LABELS)
# + SampleRecord.is_usable()  —— 还要求有变更
```

⇒ **采集层面已不收 `pending` / `unchanged`**，调度层**不重复判断**，避免两处口径漂移。

`TUNING_RESULT_MAP`（`services/tuning.py`，唯一真相源）：

| 前端 `tuning_result` | 落库 `TuningRecord.result` | 可挖 |
|---|---|---|
| `effective` | `improved` | 是 |
| `ineffective` | `worse` | 是 |
| `qualified` | `qualified` | 是 |
| `unqualified` | `unqualified` | 是 |
| `unchanged` | `unchanged` | 否（无方向性） |
| （未评价） | `pending` | 否（未定稿） |

### 4.4 触发判据（两条都要满足）

1. **样本数门槛**：语料可用样本数 ≥ `min_samples`
   —— 样本不足时 Apriori 挖不出东西，空跑纯属浪费（与挖掘内核用同一个参数）。
2. **增量水位**：语料最新 `sample_id` > 上次挖掘水位
   —— 没有新经验进来，指标不会变，重算结果是幂等的。

**水位来源**：候选规则表的 `corpus_cursor` 最大值
（`_persist_rules` 把「产出该批规则时的语料游标」写进每条规则）。
样本 id 零填充（`tr:000000000101`）⇒ 字符串比较等价于数值比较。

**已知取舍**：产出 0 条规则时水位不前进 ⇒ 下次调度会再挖一次。
代价是一次幂等的 Apriori 全量重算；在「每天几十条」的语料量级下可接受。
若语料量级上来、空跑成为瓶颈，再引入独立的「挖掘运行记录表」。

### 4.5 调度入口

```bash
python manage.py mine_rules_scheduled                     # 全部可访问公司
python manage.py mine_rules_scheduled --company-id 11      # 指定公司（可重复）
python manage.py mine_rules_scheduled --min-samples 20     # 提高触发门槛
python manage.py mine_rules_scheduled --force              # 忽略水位强制挖一次
python manage.py mine_rules_scheduled --dry-run            # 只判定不挖
```

**运维侧 cron**（项目无任务队列基础设施）：

```cron
0 * * * * cd /path/to/backend && python manage.py mine_rules_scheduled
```

### 4.6 关键设计约束

- **采集先于判定**：新定稿的样本只有进了语料，`should_mine` 才看得到
  ⇒ 否则「攒够样本数」的判据永远滞后一轮。
- **逐公司失败隔离**：一个公司的语料损坏 / 指标异常不得中断其余公司
  （`try/except` + 日志；有失败时命令以退出码 1 结束，便于 cron / 监控发现）。
- **只处理可访问公司**：激活且未过期（`Company.is_accessible()`）
  —— 过期租户的语料不该再增长，也不该占用调度时间。
- **审核状态不被重置**：挖掘重算指标时不把已审核规则打回 `pending`。

---

## 五、规则库可见性与经验晋升

### 5.1 可见性判据（唯一定义处）

```
库可见 ⟺ owner_type == 'system'
       OR (owner_type == 'tenant' AND company_id == 当前租户)
```

**判据落在 service 层**（`services/parameter_optimize.py::_filter_visible_libraries`），
不是算法层 —— 算法侧**不持有租户概念**：

| 环节 | 落位 | 口径 |
|---|---|---|
| **谓词实现** | `services/parameter_optimize.py::_filter_visible_libraries` | **只此一处** |
| 库档案解析 | `services/parameter_optimize.py::_resolve_visible_libraries` | 取 `is_active` 且 `library_type='fuzzy'` 的库 → 过滤可见性 → 按 `priority` 降序 |
| 传递 | `RuleQueryContext.libraries` | service 层算好清单 ⇒ 算法层只做机械过滤 |
| 算法侧选库 | `algorithms/fuzzy/library/assembly.py::RuleAssembler.select_libraries_from` | **只取启用的模糊库 + 按 priority 降序**，不含可见性 |

**算法侧的兜底路径**（`RuleAssembler.select_libraries`，调用方未给定库清单时）
**只吃公共库**（`owner_type == 'system'`）⇒ 没有上层授权就不碰租户私库。
归属类型缺失按公共库处理（避免静默踢掉整库规则）。

### 5.2 入口与 company_id 来源

| 入口 | `company_id` 来源 |
|---|---|
| `parameter_optimize.optimize_from_condition()` | `condition_orm.company_id` |
| `parameter_optimize.optimize_from_provided()` | **None**（第三方集成 / 算法试算 / 烟测）⇒ 无租户上下文 |

**传 `company_id` 的入口只有落库那条**，否则同一条规则在不同入口的可见性不一致
—— 不报错，只是结果悄悄不同。

无租户上下文时 `_filter_visible_libraries` 只留系统库（与算法侧兜底路径口径一致）。

### 5.3 三条不改变既有行为的兜底

1. **`company_id is None` ⇒ 只留系统库**
   —— 第三方集成、离线 runner、examples 导出都**没有租户上下文**
   ⇒ 缺上下文时保持现状全量，不静默改变结果。
2. **按「库归属」判定，不按「规则归属」**
   —— 规则的 `company_id` 保留原租户值作溯源（晋升后仍记着来自哪家租户），
   **不参与可见性**。
3. **归属类型缺失 ⇒ 按 system 处理**（`or 'system'`）
   —— 不因字段缺失而静默踢掉整库规则（那会让某个租户的推荐全空）。

### 5.4 公共库与晋升

| 事项 | 口径 |
|---|---|
| **公共库** | `library_code='rule_miner_public'`、`owner_type='system'`、`company=system_demo`（**通过 `code` 反查 id，不硬编码**）、`library_type='fuzzy'`、`priority=0` |
| **为何不用 `base`** | `base` 是通用兜底库（被显式指定库时的兜底），语义与「挖掘产出」不同 ⇒ 独立建库 |
| **晋升语义** | **移动**（不是复制）：规则的 `rule_library` 改指向公共库；原私库**不再保留**该规则 |
| **`company_id` 处理** | **保留原租户值**（溯源）；可见性只看库归属 ⇒ 保留它不造成越权可见 |
| **权限** | 平台超管专用（view 层 `require_superuser` + service 层再校验一次）；公共库是全平台资产，租户不得自助塞入 |
| **可晋升范围** | 仅**租户私库**里的**模糊规则**；已在系统库（含公共库）的规则跳过、专家规则库跳过、不存在的 id 跳过 |

**端点**：`POST /api/processes/rule-promotions/`（body: `rule_method_ids`）

**前端入口**：`RuleLibraryDetail.vue` → 规则库详情页 → 规则列表多选 → 「晋升到系统库」
（仅**平台超管 + 租户级私库 + 模糊规则库**时显示；后端 `require_superuser` 是硬门槛）。

### 5.5 同编码多记录（合法状态）

**库编码跨租户可重复** —— `RuleLibrary.library_code` 是**业务分类编码**，
模型注释明写可重复；`add_rule_library` 只校验**同公司内**不重复。

⇒ 索引与归档都按**同码全部保留**处理：

| 环节 | 口径 |
|---|---|
| 索引形状 | `LibraryIndex = Dict[str, List[LibraryRecord]]`（编码 → **同码全部**记录） |
| 规则归档键 | `methods_by_library` 由**库编码**改为**库主键**（`Dict[int, ...]`）⇒ 同码两库互不覆盖 |
| 选库 | 同码多记录全部进入候选，**由可见性判据裁决**谁该被看到 |
| 文件来源 | 同码多库时按 `<库码>__<库主键>.json` 分文件（库编码唯一时仍是 `<库码>.json`） |

**取舍**：不动 `library_code` 的可重复性（不改模型、不加唯一约束），
不改 `ensure_mining_library` 的 `rule_miner` 编码 ⇒ **存量数据零迁移**。

**文件来源的运维口径**（同码库出现后必读）：

| 场景 | 要求 |
|---|---|
| 库编码仍然全唯一 | 不用管 —— 文件名口径不变，历史数据目录继续有效 |
| **出现同码库** | **必须重跑导出** —— `export.py` 会先清空 `rules/` 目录，再按 `<库码>__<库主键>.json` 分文件写入 |
| 同码库出现但**没重跑导出** | `loader._rules_path` 找不到分文件 ⇒ **回退**到 `<库码>.json` ⇒ 两个同码库会读到**同一份**规则（不报错，只是结果悄悄不同） |

回退是**兼容手段**（让旧数据目录不失效），不是正确路径 ⇒ 同码库一旦出现，
导出工具就是**必须重跑**的那一步。

**「显式指定规则库」的语义**：`RuleQueryContext.rule_library_code` 是**按编码**指定的
⇒ 同码多库都进候选，再由可见性判据过滤（改造前只取「X 的第一条库」）。

---

## 六、专家规则的库定位

### 6.1 产品口径

用户口径（2026-11-06 明确）：

> 专家库是一个公共大库，因为靠用户维护不实际，但是……确实有可能存在用户自己的私有库。

⇒ **公共大库是主形态**（平台维护，租户不维护）；**租户私库是例外形态**
（个别租户有自己的场景）。两个形态**共存**，而不是二选一。

### 6.2 方案：分层叠加（平台层 + 租户层）

```
生效规则集 = 平台层（owner_type='system' 的专家库，全平台共用，基线）
           ⊕ 租户层（owner_type='tenant' 且 company_id == 当前租户 的专家库）
```

| 决策点 | 口径 |
|---|---|
| 兼容关系 | **分层叠加**（不封死租户私库，也不无脑合并） |
| 覆盖粒度 | **叶子级 key 覆盖** —— 租户只写要改的那个值，平台同组的其它值全部保留 |
| 租户层取用范围 | **该租户名下全部专家私库**（不限库编码） |
| 覆盖方向 | **租户层覆盖平台层** |
| 层与 priority 的关系 | **层优先于 priority** —— 租户规则即使 `priority` 更小也照样覆盖 |
| 无租户上下文 | **只用平台层**（`company_id=None`），保持现状 |
| 加载筛选 | `owner_type='system'` + `library_type='expert'`；**同码多个系统库全部加载并合并** |
| 合并排序 | 按 **`(layer, priority)`** 升序 ⇒ 层优先于 priority |

**租户私库（哪怕编码同名）参与专家引擎** —— 私有库承载各租户自己的使用场景。

### 6.3 写权限口径

| # | 口径 |
|---|---|
| ① | **仅平台超管**可写系统级库；非超管仍拒（view 层 `require_superuser` + service 层再校验） |
| ② | 专家规则 view 全部 `require_superuser` ⇒ 租户**不能自助**维护专家规则（本轮口径：写权限仍限超管） |
| ③ | 超管**代办建租户库**时用 `target_company_id`（**仅超管**）⇒ 库直接挂到目标租户名下；且**只能建租户级库**（系统级库归平台） |

**库编码唯一性**按**最终归属公司**校验（代办建库后查的是目标租户，不是超管的公司）。

### 6.4 已知边界

| 项 | 说明 |
|---|---|
| 前端提示 | 租户专家规则会**覆盖**平台同名系数 —— UI 上还没写这句提示 |
| 租户自助 | 若将来要放开，改动点：专家规则 view 的 `require_superuser` + service 层按库归属校验 |
| **模糊侧的口径不一致** | 模糊侧 `add_rule_method` **完全不校验库的归属** ⇒ 任何登录用户都能往系统级模糊库加规则方法；专家侧反而比模糊侧严得多 |
| 删除系统级库 | 已放开给超管（软删除可恢复）；删了全平台会失去该库的专家规则 —— 需谨慎 |

---

## 七、相关模块索引

| 关注点 | 文件 |
|---|---|
| 采集器 | `backend/process/algorithms/mining/collect.py` |
| 样本契约 | `backend/process/algorithms/mining/contracts.py` |
| 样本池（文件） | `backend/process/algorithms/mining/samples.py` |
| 语料路径解析 | `backend/process/algorithms/mining/provider.py` |
| Apriori 内核 | `backend/process/algorithms/mining/rule_miner.py` / `core.py` |
| 编排 service | `backend/process/services/mining.py` |
| 定时调度 service | `backend/process/services/mining.py`（`should_mine` / `run_scheduled_mining`） |
| 落地翻译器 | `backend/process/services/mining_landing.py` |
| 公共挖掘库 | `backend/process/services/mining_landing.py`（`ensure_public_mining_library`） |
| 晋升 service | `backend/process/services/rule_promotion.py` |
| 审核流 service | `backend/process/services/mining_review.py` |
| 审核流视图 | `backend/process/views/mining.py` |
| 晋升视图 | `backend/process/views/rules.py` |
| 规则库 service | `backend/process/services/rule.py` |
| 调机记录 / 样本组装 | `backend/process/services/tuning.py` |
| 挖掘命令行 | `backend/process/management/commands/mine_rules.py` |
| 定时调度命令行 | `backend/process/management/commands/mine_rules_scheduled.py` |
| 候选规则模型 | `backend/process/models/mining.py` |
| 库档案契约 / 索引 | `backend/process/algorithms/fuzzy/library/contracts.py` / `rules.py` |
| 库档案转换（ORM 与文件两侧） | `backend/process/algorithms/fuzzy/library/adapters.py` |
| 有效性口径（§3.4） | `backend/process/algorithms/fuzzy/library/semantics.py`（`resolve_effectiveness` / `mining_confidence_sort_key`） |
| 聚合乘数（内核） | `backend/process/algorithms/fuzzy/fuzzy_core/models/nets.py`、`fuzzy_core/profiles.py`（`RuleProfile.effectiveness`） |
| 选库（算法侧） | `backend/process/algorithms/fuzzy/library/assembly.py` |
| 可见性判据（唯一定义处） | `backend/process/services/parameter_optimize.py` |
| 专家规则加载与合并 | `backend/process/algorithms/expert/rule_matcher.py` |
| 可见性护栏 | `backend/process/algorithms/fuzzy/library/tests/test_visibility.py` |
| 同码多库护栏 | `backend/process/algorithms/fuzzy/library/tests/test_visibility.py` / `library/files/tests/test_file_source.py` |
