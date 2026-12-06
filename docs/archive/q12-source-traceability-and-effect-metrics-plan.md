# Q12 · 来源可追溯 + 效果度量 —— 规划文档

> 状态：**✅ 已拍板并落地**（2026-12-06；D1=① / D2=③ / D3=② / D4=全选）
> 关联缺口：`docs/product-maturity-report.md` P1-6（报表与效果度量薄弱）
> 核实日期：2026-12-06
> 前置：Q11（`docs/archive/q11-mining-effectiveness-plan.md`）已落地 —— 本项在其之上做**可追溯**与**度量**，不改推理口径
> 现行口径：`docs/optimize.md`「调机效果度量口径」 + `docs/mining.md` §3.5
>
> **编号说明**：本文件的 `Q12` 是**任务序列号**，与 `docs/open-questions.md` 的 `Q12`
> （合格态经济性调机口径）是**两套编号** ⇒ 后者已被占用，本项**不登记** open-questions 条目
> （D1~D4 全部拍板，无待定项）。

---

## 一、问题陈述

### 1.1 目标

用数据回答两个问题：

1. **「这条建议到底是从哪条规则来的？那条规则是专家写的，还是挖掘出来的？它的实测置信度多少？」**
2. **「系统给的建议到底有多大用？采纳率多少？多少轮收敛？挖出来的规则参与的那些轮次，是不是真的更有效？」**

### 1.2 来源信息的断链位置（逐处核实，四处缺一不可）

```
ORM RuleMethod(source='rule_miner'|'expert'|'llm'|'portable', confidence=0~1)
  → RuleRecord(confidence, rule_source)                       ✓ 已有（Q11 加）
  → RuleProfile(effectiveness ✓, 缺 rule_source / confidence)  ✗ 断点①
  → NumTskRuleNet.tsk_inference → 4 元组（无来源）            ✗ 断点②
  → RuleAdjustment（无来源字段）                              ✗ 断点③
  → AggregatedAdjustment.matched_rules 项（无来源）            ✗ 断点④
  → FuzzyRecommendation.to_dict() → Recommendation.recommendations（JSON 落库）
```

| # | 断点 | 位置 | 证据 |
|---|---|---|---|
| ① | `to_rule_profile` 只搬 6 个字段，**丢弃** `record.rule_source` / `record.confidence` | `library/adapters.py:196-210` | 构造 `RuleProfile` 时只传 priority / effectiveness / conclusion_kind / specificity / source_ref / parsed |
| ② | 内核推理网输出 **4 元组**（规则串 / 组内占比 / 结论值 / 原始激活度），无来源 | `fuzzy_core/models/nets.py:1029-1059` | `res = list(zip(rule_list, activations_out, calculate_list, raw_activations_out))` |
| ③ | `RuleAdjustment` 无来源字段 | `recommendations.py:59-85` | 字段只有 param_name / delta / activation / layer / raw_activation / rule_str / advice |
| ④ | `matched_rules` 每项只有 3 个键 | `recommendations.py:203-210` | `{'rule', 'weight', 'raw_activation'}` |

### 1.3 关键结论：落库可得性**没有障碍**（好消息）

这一条决定了本项的**改动量下限**：

| 事实 | 核实结果 |
|---|---|
| `matched_rules` 是不是「开发者模式」开关？ | **不是**。`aggregate()` 无条件收集、`FuzzyRecommendation.to_dict()` 无条件输出 `matched_rules` 键、`_extract_rule_refs` 无条件读取 ⇒ **无开关** |
| 落库的 JSON 里有没有 `matched_rules`？ | **有**。`Recommendation.recommendations = suggestion.items` = `algorithm_recommendations`（引擎原始 dict）⇒ 已带完整命中明细（rule / weight / raw_activation） |
| 要不要新增模型字段 / 迁移？ | **不要**。只是 `matched_rules` 的每项**多两个键** |

⇒ **第一步只需「加字段」，不动模型、不动迁移、不动前端。**

### 1.4 三个口径陷阱（决定度量设计，必须先说清）

| # | 陷阱 | 证据 | 后果 |
|---|---|---|---|
| **T1** | `Recommendation.source_type` 的 `'rule_miner'` **选项用不上** —— 挖掘规则经 `rule_miner` 库被模糊引擎加载 ⇒ 落库 `source_type` 实为 `'fuzzy'` | `process/models/recommendation.py:36-44`；`library/repository.py` 选库逻辑 | ⇒ **来源必须在规则级（`matched_rules` 内）标注**，不能靠 `source_type` |
| **T2** | `is_adopted` **不等于「用户采纳了」** —— 它只在 `tuning_result == 'ineffective'` 时置 `False`；`unchanged` / `effective` / `qualified` **都保持 `True`** | `docs/optimize.md` L828-838；`Recommendation.is_adopted` help_text | ⇒ 把它叫「采纳率」是**误导**；要么改名，要么另立真口径 |
| **T3** | 人工规则 `confidence` 默认 1.0，与挖掘规则的实测值**不可区分** | `library/semantics.py:51-54`（Q11 已定口径） | ⇒ 只能按 `source` 判来源，不能按 `confidence` 数值判 |

### 1.5 效果度量的数据基础（已核实齐备）

| 数据 | 位置 | 可支撑的指标 |
|---|---|---|
| 轮次链（自关联树） | `ProcessParameter.parent_param` / `seq_idx` / `company_id` | 收敛轮次、缺陷分布 |
| 试模结果 | `TuningRecord.result`（pending/improved/worse/unchanged/qualified/unqualified） | 变差率、收敛率 |
| 调整明细（OLD vs NEW diff） | `TuningRecord.adjustments`（JSON） | **实际落地率**（建议的参数是否真被改了） |
| 命中规则明细 | `Recommendation.recommendations` JSON 里的 `matched_rules` | 规则来源分布、命中率、**挖掘规则参与轮次的变差率** |
| 多租户隔离范式 | `analytic/services/statistics.py`（`company_id` 过滤） | 新接口的隔离写法 |

---

## 二、现状数据流

### 2.1 来源信息流（现状：只有 `source_ref` 一条线活着）

| 层 | 文件 | 携带字段 |
|---|---|---|
| ORM | `process/models/rules.py::RuleMethod` | `source` / `confidence` / `priority` |
| ↓ | `library/adapters.py::RuleRecordAdapter.to_record` | ✓ confidence / rule_source（Q11 已搬） |
| 契约 | `library/contracts.py::RuleRecord` | ✓ confidence / rule_source / source_ref |
| ↓ | `library/adapters.py::RuleAdapter.to_rule_profile` | ✗ **丢弃 rule_source / confidence** |
| 契约 | `fuzzy_core/profiles.py::RuleProfile` | effectiveness ✓ / source_ref ✓ / **缺 rule_source、confidence** |
| ↓ | `fuzzy_core/models/nets.py::resolve_input_paras` | 只收 effectiveness_array / specificity_array |
| ↓ | `fuzzy_core/models/nets.py::tsk_inference` | 4 元组，**无来源** |
| ↓ | `engine.py::_infer_numeric_layer`（L1400） | `for rule_str, activation, adjustments, raw_activation in results` |
| ↓ | `recommendations.py::RuleAdjustment` | **无来源字段** |
| ↓ | `recommendations.py::aggregate`（L203-210） | `matched_rules` 项 = rule / weight / raw_activation |
| ↓ | `process/services/parameter_optimize.py::_build_suggestion_payload`（L1137-1150） | `rule_refs` **只取规则串**（`_extract_rule_refs` L856-888） |
| ↓ | `_record_tuning_round`（L1270-1368） | 落库 `Recommendation.recommendations`（**已含 matched_rules**） |

> **注意**：`source_ref`（溯源标识，如 `RuleMethod:<id>`）**已经**一路活到 `RuleProfile`，只是**没进 `matched_rules`** ⇒ 补上它只需改内核输出契约，不需要改契约定义。

### 2.2 内核输出契约的三个改法

`tsk_inference` 返回 `List[Tuple[str, float, Dict[str, float], float]]`：

| 方案 | 形态 | 破坏面 | 评价 |
|---|---|---|---|
| **a · 5 元组** ⭐ | `(rule_str, weight, cal_dict, raw_activation, source_dict)` | `engine.py:1400` 解包 + `test_nets.py:162` 解包（共 2 处） | **推荐**：结构对位，来源作为一等公民 |
| b · `rule_str` 换 dict | `({'rule':..., 'source':...}, weight, ...)` | 所有把 `results[i][0]` 当字符串用的地方（`test_nets.py:186/193`、`_snapshot_core.py:430/466` 等） | 破坏面大，收益相同 |
| c · 另开返回通道 | `tsk_inference` 多返回一个 `dict[rule_str → source]` | 零解包破坏 | ✗ **不可取**：按规则串反查，**同名规则会互相覆盖**（去重后仍可能同串多特异级） |

### 2.3 黄金快照的影响（已核实）

`_snapshot_core.py:428-435 / 464-471` 用**下标**访问 `r[0] / r[1] / r[2] / r[3]`，且带 `if len(r) > 3` 保护
⇒ **5 元组不破坏黄金快照**（只取前 4 项）✓
⇒ 第一步**不需要**更新黄金基线数值，只需新增一个来源口径探针。

### 2.4 现有测试的破坏点

`fuzzy_core/tests/test_nets.py:162`：

```python
rule_str, activation, adjustments, raw_activation = results[0]
```

⇒ 改 5 元组后**这一行必须改**（`ValueError: too many values to unpack`）。
其余 `test_inference_gates.py` 全部用 `results[0][...]` 下标访问 ⇒ 不受影响。

---

## 三、决策项（**已拍板：2026-12-06**）

| ID | 决策 | 选项 | 我的倾向 |
|---|---|---|---|
| **D1** | 来源字段的**承载位置** | ① `RuleProfile` 加 `rule_source` + `confidence`，逐层透传（内核契约）<br>② 只加 `rule_source`（不传 confidence）<br>③ 不动契约，只把已有的 `source_ref` 补进 `matched_rules` | **①** |
| **D2** | 「采纳率」的**口径** | ① 沿用 `is_adopted` 现有语义，**改名**为「未变差率」（零改动、口径诚实）<br>② 新增真实落地口径（下一轮 `adjustments` 里该参数确实被改 ⇒ 采纳）<br>③ 两个都出（「未变差率」+「实际落地率」） | **③** |
| **D3** | 本轮**交付范围** | ① 只做后端聚合接口（`backend/analytic/`）<br>② 后端接口 + 前端面板（`frontend/src/views/dashboard/`） | **②** |
| **D4** | 首批**度量指标**（多选） | M1 采纳/未变差率 · M2 平均收敛轮次 · M3 缺陷分布 TOP · M4 规则来源分布与命中率 · M5 **挖掘规则参与轮次的变差率** | 全选（M5 是本项核心价值） |

### D1 补充说明

| 选项 | 能回答「这条建议从哪来」吗 | 能回答「挖的规则多大用」吗 | 改动量 |
|---|---|---|---|
| ① 加两个字段 | ✅ 能答**类型 + 实测置信度** | ✅ 能算 M5 | 中（契约 + 内核 + 引擎 + 聚合） |
| ② 只加 `rule_source` | ✅ 能答**类型** | ⚠️ 只能算「变差率」，**算不了置信度加权** | 小 |
| ③ 只补 `source_ref` | ⚠️ 只能答**是哪条记录**（`RuleMethod:123`） | ❌ **不能**（分不出人工/挖掘） | 最小 |

> 「规则来源类型」是 M5（挖掘规则参与轮次的变差率）的**前提** ⇒ ③ 不可行。

### D2 补充说明

`is_adopted` 的现有语义（`docs/optimize.md` L828-838）：

| 下一轮结果 | `is_adopted` | 真实含义 |
|---|---|---|
| `effective`（改善） | `True` | 没变差 |
| `ineffective`（变差） | **`False`** | 变差了 |
| `unchanged`（无变化） | `True` | 没变差（但也没变好） |
| `qualified` / `unqualified` | `True` | 没变差 |

⇒ 「未变差率」是**准确**的名字；「采纳率」是**误称**。
「实际落地率」需读下一轮 `TuningRecord.adjustments` 的 `changes[].param` ⇒ 能回答「系统建议改的参数，人到底改了没有」。

---

## 四、方案对比

### 4.1 第一步：来源透传（**纯增量、零行为变更**）

| 方案 | 做法 | 评价 |
|---|---|---|
| **A · 全链透传** ⭐ | `RuleProfile` 加 `rule_source` + `confidence` → `to_rule_profile` 透传 → `tsk_inference` 输出 5 元组 → `RuleAdjustment` 带来源 → `matched_rules` 项加 2 键 | **推荐**：来源成为一等公民，后续度量/展示都靠它 |
| B · 只在聚合层补 `source_ref` | 内核不动，`matched_rules` 项加 `source_ref` | 拿不到来源类型 ⇒ M5 做不了 |

**A 的改动清单（5 处 + 1 处测试）**：

| # | 文件 | 改动 |
|---|---|---|
| 1 | `fuzzy_core/profiles.py` | `RuleProfile` 加 `rule_source: str = ''` / `confidence: Optional[float] = None` + 文档 |
| 2 | `library/adapters.py` | `to_rule_profile` 透传两个新字段 |
| 3 | `fuzzy_core/models/nets.py` | `tsk_inference` 输出加第 5 项 `source_dict`（从 `self.rule_dict[i].profile` 取） |
| 4 | `engine.py::_infer_numeric_layer` | 解包改 5 元组 + `RuleAdjustment` 带来源 |
| 5 | `recommendations.py` | `RuleAdjustment` 加 2 字段 + `aggregate()` 的 `matched_rules` 项加 2 键 |
| 6 | `fuzzy_core/tests/test_nets.py:162` | 解包改法（1 行） |

**零行为变更保证**：

- 不动任何乘数（`μ × specificity × effectiveness × β` 不变）
- 不动 `source_ref`、不动 `priority`、不动 `effectiveness`
- 新字段只**附加**到 `matched_rules` 项 ⇒ 前端展示层若按固定键渲染，多余键不破坏
- 黄金快照**只多探针不改数值**（见 §2.3）

### 4.2 第二步：效果度量（**新增只读接口，不改落库**）

| 方案 | 落点 | 评价 |
|---|---|---|
| **A · `analytic` 新服务** ⭐ | `backend/analytic/services/effect_metrics.py` + `views.py` + `urls.py` | **推荐**：`analytic` 的定位就是「跨模块聚合分析」（见 `statistics.py` 文件头注释），现有多租户隔离范式可抄 |
| B · 放进 `process` app | `process/services/` | ✗ 违反既有分层：聚合分析归 `analytic`，`process` 是工艺 CRUD 域 |
| C · 只写 SQL 报表 | — | ✗ 不可持续：口径散落各处，下一个人没法复用 |

**接口草案**：`GET /api/analytic/effect-metrics/?days=30`

```json
{
  "adoption":   {"not_worse_rate": 0.86, "actual_landed_rate": 0.41,
                 "not_worse_count": 12, "landed_count": 6, "total": 14},
  "convergence":{"avg_rounds_to_qualified": 3.2, "qualified_count": 5,
                 "total_chains": 9},
  "defects":    [{"name": "短射", "count": 12, "avg_level": 0.6}],
  "rule_sources":[{"source": "rule_miner", "rule_count": 40,
                   "hit_count": 18, "hit_rate": 0.45},
                  {"source": "expert",   "rule_count": 210, "hit_count": 96,
                   "hit_rate": 0.46}],
  "mining_effectiveness": {
      "rounds_with_mining_rule": 9, "worse_rounds": 2, "worse_rate": 0.22,
      "rounds_without_mining_rule": 14, "worse_rate": 0.36
  }
}
```

> `mining_effectiveness` 是本项**最核心**的一格：直接回答
> **「挖掘出来的规则参与的那些轮次，变差率是不是比没参与的更低？」**

**口径注意**：

- M5 的「变差」需按 `TuningRecord.result == 'worse'` 判定（不是 `is_adopted`）⇒ 与 T2 一致
- 「参与」的定义需明确：建议的 `matched_rules` 里**含任一** `source == 'rule_miner'` 的规则
- 所有查询必须带 `company_id` 过滤

---

## 五、影响面清单

### 第一步（来源透传）

| 文件 | 改动 | 风险 |
|---|---|---|
| `fuzzy_core/profiles.py` | `RuleProfile` 加 2 字段 | 低（契约扩展，向后兼容） |
| `library/adapters.py` | `to_rule_profile` 透传 | 低 |
| `fuzzy_core/models/nets.py` | 输出 5 元组 | **中 —— 契约变更**，需同步 2 处解包 |
| `engine.py` | 解包 + `RuleAdjustment` 构造 | 低 |
| `recommendations.py` | `RuleAdjustment` + `matched_rules` 项 | 低 |
| `fuzzy_core/tests/test_nets.py` | 1 行解包改法 | 低 |
| `tests/fuzzy_kernel/_snapshot_core.py` | 新增来源口径探针 | 低 |

**不需要改**：模型 / 迁移 / 数据库 / 管理接口。

### 第二步（效果度量）

| 文件 | 改动 | 风险 |
|---|---|---|
| `backend/analytic/services/effect_metrics.py`（**新增**） | 聚合逻辑 | 中 —— 口径定义需精确 |
| `backend/analytic/views.py` / `urls.py` | 加 1 个接口 | 低 |
| `backend/analytic/tests/`（**新增**） | 聚合口径测试 | 低 |
| `frontend/src/views/dashboard/` | 面板（若 D3 选②） | 中 —— 前端组件 |

---

## 六、验收口径

### 第一步

1. **透传正确性**：构造「人工规则 + 挖掘规则（confidence=0.9）」场景 ⇒ 落库的 `matched_rules` 项分别带 `rule_source='expert'/'rule_miner'` 与对应 `confidence`
2. **零行为变更**：改前 / 改后推荐值、方向、置信度**逐位相同**；黄金快照 `activations` / `priority_gradient` / `effectiveness_gradient` **差异 0**
3. **中性来源**：可移植规则 / 无来源规则 ⇒ `rule_source == ''`、`confidence is None` ⇒ 不报错、不进统计
4. **回归**：pytest 全绿（基线 **919 passed / 2 skipped**，新用例数与净增吻合）

### 第二步

5. **可回答问题**：给定一批含挖掘规则的历史数据 ⇒ 接口能输出「挖掘规则参与轮次的变差率」vs「未参与轮次的变差率」
6. **多租户隔离**：跨公司数据不出现在结果里
7. **口径诚实**：接口返回的字段名与 `docs/optimize.md` 的 `is_adopted` 语义一致（不把「未变差」叫「采纳」）
8. **空数据**：无任何调机记录时返回结构完整（不 500）

---

## 七、参考文件

| 文件 | 作用 |
|---|---|
| `backend/process/algorithms/fuzzy/library/contracts.py` | `RuleRecord`（来源信息现成载体） |
| `backend/process/algorithms/fuzzy/library/adapters.py` | **断点①**（`to_rule_profile`） |
| `backend/process/algorithms/fuzzy/library/semantics.py` | 来源判据（`MINING_RULE_SOURCE` / `resolve_effectiveness`） |
| `backend/process/algorithms/fuzzy/fuzzy_core/profiles.py` | 内核契约 `RuleProfile` |
| `backend/process/algorithms/fuzzy/fuzzy_core/models/nets.py` | **断点②**（`tsk_inference` 输出） |
| `backend/process/algorithms/fuzzy/recommendations.py` | **断点③④**（`RuleAdjustment` / `matched_rules`） |
| `backend/process/algorithms/fuzzy/engine.py` | `_infer_numeric_layer`（唯一生产解包点） |
| `backend/process/services/parameter_optimize.py` | 落库链路（`_extract_rule_refs` / `_record_tuning_round`） |
| `backend/process/models/recommendation.py` | `Recommendation` / `is_adopted` |
| `backend/process/models/tuning_record.py` | `TuningRecord.result` / `adjustments` |
| `backend/analytic/` | 效果度量的自然落点（`process-statistics` 范式） |
| `backend/tests/fuzzy_kernel/_snapshot_core.py` | 黄金快照脚本（下标访问 ⇒ 不受 5 元组影响） |
| `docs/open-questions.md` Q11 / `docs/archive/q11-mining-effectiveness-plan.md` | 前置项与口径先例 |
| `docs/product-maturity-report.md` P1-6 | 本项要填的缺口 |
| `docs/optimize.md` L828-838 | `is_adopted` 判定口径（陷阱 T2） |

---

## 八、实施与验证记录（2026-12-06）

### 8.1 拍板结论

| ID | 结论 |
|---|---|
| **D1** | ① `RuleProfile` 加 `rule_source` + `confidence`，逐层透传（内核契约） |
| **D2** | ③ 两个口径都出：「未变差率」（轮级）+「实际落地率」（建议条级） |
| **D3** | ② 后端接口 + 前端面板 |
| **D4** | 全选（M1~M5） |

### 8.2 第一步（来源透传）改动清单

| # | 文件 | 改动 |
|---|---|---|
| 1 | `fuzzy_core/profiles.py` | `RuleProfile` 加 `rule_source: str = ''` / `confidence: Optional[float] = None` |
| 2 | `library/adapters.py` | `to_rule_profile` 透传两字段 |
| 3 | `fuzzy_core/models/nets.py` | 加 `_rule_source_meta()`；`tsk_inference` 输出 4 元组 → **5 元组** |
| 4 | `engine.py::_infer_numeric_layer` | 解包改 5 元组 + `RuleAdjustment` 带来源 |
| 5 | `recommendations.py` | `RuleAdjustment` 加 2 字段 + `matched_rules` 项加 2 键 |
| 6 | `fuzzy_core/tests/test_nets.py` | 解包改 `results[0][:4]` + 新增 3 用例 |
| 7 | `library/tests/test_adapters.py` | 新增 1 用例（透传） |
| 8 | `tests/pytest/test_fuzzy_recommendations.py` | 新增 2 用例（`matched_rules` 带来源） |
| 9 | `tests/fuzzy_kernel/_snapshot_core.py` | 新增 `source_meta` 探针 |

**零行为变更证明**：黄金快照逐条比对 —— 差异数 **1**，唯一差异是新增的 `.source_meta` 键；
`activations` / `priority_gradient` / `effectiveness_gradient` 差异 **0** ⇒ 推理口径未变。

### 8.3 第二步（效果度量）改动清单

| # | 文件 | 改动 |
|---|---|---|
| 1 | `backend/analytic/services/effect_metrics.py`（**新增**） | 采集与全部口径判定（唯一真相源） |
| 2 | `backend/analytic/views.py` | 新增 `EffectMetricsView` + `_parse_days`（越界夹回 1~365） |
| 3 | `backend/analytic/urls.py` | 新增 `analytic/effect-metrics/` |
| 4 | `backend/tests/pytest/test_effect_metrics.py`（**新增**） | 14 个口径护栏用例 |
| 5 | `frontend/src/types/effect-metrics.ts`（**新增**） | 前端类型（逐字段对齐后端出口） |
| 6 | `frontend/src/types/api.ts`（**新增**） | `ApiEnvelope<T>`（统一响应封装） |
| 7 | `frontend/src/api/analytic.ts`（**新增**） | `getEffectMetrics(days)` |
| 8 | `frontend/src/constants/effect-metrics-const.ts`（**新增**） | 窗口选项与默认天数 |
| 9 | `frontend/src/utils/number.ts` | 新增 `formatPercent`（无样本 → 「—」） |
| 10 | `frontend/src/views/dashboard/components/EffectMetricsPanel.vue`（**新增**） | 效果看板面板（容器） |
| 11 | `frontend/src/views/dashboard/components/MiningVerdictCard.vue`（**新增**） | 挖掘规则有效性（核心指标卡） |
| 12 | `frontend/src/views/dashboard/components/RuleSourceDistribution.vue`（**新增**） | 规则来源分布 |
| 13 | `frontend/src/views/dashboard/components/DefectTopList.vue`（**新增**） | 缺陷分布 TOP |
| 14 | `frontend/src/views/dashboard/index.vue` | 接入面板 |

### 8.4 验证结果

| 项 | 结果 |
|---|---|
| 后端 pytest | **939 passed / 2 skipped**（基线 919 + 新增 20：内核 3 / 适配层 1 / 推荐 2 / 效果度量 14） |
| 黄金快照 | 逐条差异 **1**（仅新增 `source_meta` 键）⇒ 零行为变更 |
| 后端接口实测 | `get_effect_metrics(company_id=1, days=30)` 返回结构完整，比率全 `null`（无样本）⇒ 不 500 |
| 前端 type-check | `vue-tsc --noEmit` **通过** |
| 前端 eslint | 新增文件 **0 error / 0 warning** |
| 多租户隔离 | 全部查询带 `company_id` 过滤 |

### 8.5 口径提炼去向

| 内容 | 去向 |
|---|---|
| 采纳侧口径（未变差率 / 实际落地率 / 收敛轮次 / 变差判定 / 无样本 null） | `docs/optimize.md`「调机效果度量口径」 |
| 来源透传链 + 挖掘规则有效性度量 + 存量边界 | `docs/mining.md` §3.5 |
| P1-6 缺口回写 | `docs/product-maturity-report.md` P1-6 |
