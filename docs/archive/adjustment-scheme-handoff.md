# 构建调机方案（L2）· 本轮调整总结与接续材料

> **性质**：**交接稿（过程稿）** —— 供下一轮对话接续用；接手后即归档到 `docs/archive/`。
>
> **现行口径不在本文** —— L2 策略口径看 [`tuning-strategy.md`](../tuning-strategy.md)；
> 端到端链路与缺口清单看 [`optimize.md`](../optimize.md)；未决口径看
> [`open-questions.md`](../open-questions.md)。本文只说「这一轮改了什么」与「下一轮从哪接」。
>
> ⚠️ **本文中「未拍板 / 待定 / 建议」的部分是讨论稿，不是执行计划** ——
> 未经用户拍板不得据此实施。

---

## 一、这一轮改了什么

**基线 = HEAD `4a49bc5`**，全部改动**尚未提交**（工作区状态，见 `git status`）。
本轮改动横跨 38 个文件（`git diff --stat` 可查），核心是 `decide_adjustment.py` 与
`open-questions.md` 两份，其余是路径 / 注释 / 文档同步。

### 1.1 阶段表整体退出 L2 ⇒ 拆成两个模块

**改前**（HEAD）：阶段表住在决策层里 —— `decide_adjustment.py` 内有
`stage_of_defect` / `rank_of_stage` / `sort_defects_by_stage` / `StageProgress` /
`derive_stage_progress` 五个符号。

**改后**：

| 模块 | 职责 | 公开符号 |
|---|---|---|
| `backend/process/services/optimize_chain/stage_table.py` | **阶段表本身**，零外部依赖（只 import `typing`） | `STAGE_ORDER` / `DEFECT_STAGE_MAP` / `UNKNOWN_STAGE` / `stage_of_defect` / `sort_defects_by_stage` |
| `backend/process/services/optimize_chain/defect_selection.py` | **缺陷选取** —— 收敛 `feedback['defects']`，定出本轮处理哪一条 | `DefectSelection` / `StagePriorityDefectStrategy` / `DEFAULT_STRATEGY` / `select_defect` |

**「按需导入」的口径**：`defect_selection.py` 只 `from .stage_table import sort_defects_by_stage`
一行，**不 re-export** 阶段表符号（`__all__` 只留 4 个选取侧符号）⇒ 谁要用阶段表谁直接
import `stage_table`，不存在转发层。

**为什么拆**：阶段表是**业务概念模型**（三段各在定什么），**不作旋钮归属或调机动作的判据**；
旋钮与方向由规则库和 L2 场景层按缺陷码独立识别 ⇒ 阶段表在 L2 的**唯一**用途只剩
「多缺陷反馈时的选取次序」⇒ 它本就不该住在决策层。

> **用户原话（2026-11-27）**：「改回去吧，我建议 `stage_selection.py` 22-120 这部分
> 单独列个文件，按需导入」

⚠️ **留痕键不变**：`feedback['defect_selection']`（含 `['selected']`）是前后端契约，
**与模块名无关、不得随改名而改**；引擎侧读 `context['feedback'].get('defect_selection')` 同理。

### 1.2 字段取值表：事实表 → 字段取值表

`collect_facts` → **`collect_fields`**。这是本轮对 L2 影响最大的一项改动。

| 项 | 改前（HEAD） | 改后（现在） |
|---|---|---|
| 缺陷码 | `defect_codes`（**元组**） | `defect_code`（**单值**） |
| 缺陷码运算符 | `in_any` | `in_set` |
| 缺陷档位 | 无 | `defect_level`（与 `defect_code` **同源一一对应**） |
| 重量 | `actual_weight` / `target_weight` / `fill_gap`（**派生差值**） | **不再派生** —— 条件直接比 `observation.actual_product_weight` lt `mold.total_product_weight` |
| 观测 | 扁平进表 | `observation` 容器（按 `param_key`） |
| 模具 | 扁平进表 | `mold` 容器 |
| 历史 | `last_tuning_result` / `last_advised_params` | `history.tuning_result` / `history.advised_params` |
| 阶段进度 | `current_stage` 落表 + INFO 日志 | **删除** |
| 缺陷码取法 | `_derive_selected_defect()`（**有回落** `defects[0]`） | 直接读 `feedback['defect_selection']['selected']`（**无回落**） |
| `feedback` 参数 | `Optional[Mapping] = None` | **必填** |

**取不到的键根本不存在**（不臆造）⇒ 条件引用不到 ⇒ 不命中，不静默通过。

### 1.3 阶段进度推导删除

`derive_stage_progress` / `_log_stage_progress` 及其 `__all__` 导出全部移除。
**理由**：产出零决策消费方（唯一去处是一条 INFO 日志），信息与 `defect_selection` 留痕重复，
且「本轮没报 = 达成」在稀疏反馈下高估达成度。

> **用户原话（2026-11-27）**：「删除，并一起处理」

⇒ 阶段表**只服务选取次序**；`optimize.md` 的缺口 **G7**（阶段达成度可能高估）随之消失
（G8/G9 编号不重排，保持原号）。

### 1.4 阶段表改名与归属修正

| 段 | 码（改后） | 改前码 | 定什么 | 缺陷码 |
|---|---|---|---|---|
| S1 注射段 | `injection` | `filling` | 充填量 | `SHORTSHOT`（不足）、`FLASH`（过量 ⇒ 溢料） |
| S2 保压段 | `packing` | `shrinking` | 尺寸 | `SHRINKAGE` / `UNDERSIZE` / `OVERSIZE` / `WARPING` |
| S3 外观段 | `appearance` | 同左 | 表面质量 | 其余外观类缺陷码 |

两处变化：

1. **段码改名** —— `filling` / `shrinking` → `injection` / `packing`
   （避开参数分组名 `filling` / `holding`）；`appearance` 不变；
2. **`FLASH` 从外观段改到注射段** —— 充填过量 ⇒ 溢出的料直接证明充填量超过型腔容积
   ⇒ 属注射工序，不是表面现象。

⚠️ 改前 `SHORTSHOT` / `SHRINKAGE` / `UNDERSIZE` / `OVERSIZE` / `WARPING` / 其余外观类的
归属**未变**（只换了段码与家）。

---

## 二、现状速查

### 2.1 L2 所在位置与内部结构

```
backend/process/services/optimize_chain/
├── anchors.py              底座：字段口径 + 锚点关系
├── decide_adjustment.py    第2层：策略裁决
├── consistent_params.py    第3层：应用调整方案
├── check_params.py         第4层：参数校验
├── defect_selection.py     缺陷选取
└── stage_table.py          阶段表
```

`decide_adjustment.py` 内部（自上而下）：条件求值（`match_conditions` / `_compare` /
`_resolve_field` / `_find_ineffective_params`）→ 策略数据（`PriorityEntry` / `PriorityTable` /
`ScenarioStrategy` / `StrategyDecision`）→ 裁决（`judge_candidates`）→ 候选与方案
（`collect_candidates` / `AdjustmentScheme`）→ 场景清单
（`GLOBAL_BLOCKED_PARAMS` / `SCENARIO_STRATEGIES`）→ 入口
（`collect_fields` / `build_adjustment_scheme`）。

**入口五步**（`build_adjustment_scheme`，与函数 docstring 一致）：

1. **取字段取值** —— `collect_fields(ctx)`（`ctx` = `optimize_chain/context.py::AdjustmentContext`）→ 字段取值表；
2. **匹配场景** —— `sorted_scenario_strategies()` 取按 `priority` 升序的清单 →
   `decide_strategy(strategies, fields)` 命中**第一条**（并返回落选说明）；
3. **收集候选** —— `collect_candidates(recommendations)`；
4. **裁决** —— `judge_candidates(...)` ⇒ 保留 / 让位 / 暂缓 / 次序 + 带出目标值与口径；
5. **回填裁决状态** —— `_apply_decision_status(recommendations, scheme.selection)` ⇒ 前端与落库同源。

### 2.2 字段取值表形状

```python
{
    'defect_code':  'SHORTSHOT',                        # 单值，取自 defect_selection 留痕
    'defect_level': 'high',                            # 单值，与 defect_code 同源
    'observation':  {'actual_product_weight': 120.0},  # 按 param_key，取不到则不存在
    'mold':         {'total_product_weight': 130.0},
    'history':      {'tuning_result': 'ineffective', 'advised_params': ('hold_pres_1',)},
}
```

### 2.3 场景清单（`priority` 升序，命中取第一条）

⚠️ **本节原有一份「9 条」的场景表已过时** —— 条数、优先集字段名（``preferred_params`` → 现为 ``knob_chain``）、
禁入清单名与内容均已失效 ⇒ **现行清单见 [`tuning-strategy.md`](../tuning-strategy.md) §2.5**（完整 **19** 条，
含每条的命中条件 / 白名单与旋钮链 / 口径）；真相源是源码 `decide_adjustment.py::SCENARIO_STRATEGIES`。
本文件是交接稿，**不重复维护**那份清单。

**禁入清单** `GLOBAL_BLOCKED_PARAMS` = **空元组** ⇒ 「全局禁入」机制目前**不产生任何效果**
（``inj_spd_1`` 已不再全局禁入 —— 它是 `filling_first` 的**第三顺位**旋钮）。

⚠️ `priority` 只影响**同层排序**；合格态两条（`qualified_cycle_time` / `qualified_efficiency`）与缺陷场景互斥（合格与缺陷不同时成立）。

### 2.4 裁决十步（`judge_candidates` 内部）

场景优先集 → 禁入 → 上轮证伪 → 准入（白名单）→ 落不了地 → `satisfied` 达成 →
名额 → 让位/暂缓显式留痕 → 未列出排最后不丢 → 保留项也留依据。

⚠️ **六类让位理由的触发现状**（本轮核对结果）：

| 理由 | 触发条件 | 现状 |
|---|---|---|
| 基线项 | 候选在禁入清单 | ✅ 可触发 |
| 上轮没改善 | `history.tuning_result ∈ (unchanged, ineffective)` 且有 `history.advised_params` | ✅ 可触发 |
| 本场景不允许 | 候选不在白名单 | ✅ 可触发 |
| 名额已满 | 保留数超名额（各场景 `max_items=1`） | ✅ 可触发 |
| 目标已达成 | `satisfied` 非空 | ❌ **恒空 ⇒ 不触发** |
| 本轮落不了地 | 候选落不了地（保压未开启 / 表外字段） | ✅ 可触发 |

⇒ `open-questions.md` **Q2** 的说法「让位机制实际不生效」**需要收窄**为
→「『目标已达成』一类不触发」—— 其余五类能正常触发。
（⚠️ 2026-11-30 修正：「本轮落不了地」原先靠编排层传参、实际恒不触发，
现已把判据挪进**裁决层内部现算**（`judge_candidates`）⇒ 必传 ⇒ 可触发。）

---

## 三、⚠️ 这一轮引入的行为变化（需复核）

1. **反馈缺留痕会 KeyError** —— `collect_fields` 直接读
   `feedback['defect_selection']['selected']`；改前 `_derive_selected_defect` 有回落
   （缺留痕时看 `defects[0]`）。且 `build_adjustment_scheme` 的 `feedback` 从
   `Optional = None` 改成**必填** ⇒ 缺留痕报的是 KeyError 而非友好提示。
   当前唯一调用方 `parameter_optimize.py::_infer_kernel` 先 `select_defect` 再
   `build_adjustment_scheme` ⇒ 有留痕。**这条收紧是否要保留、要不要补显式校验，未拍板。**

2. **重量判据语义等价** —— `fill_gap > 0` 改成两个字段直接比较；取不到实测重量时两者都不命中
   ⇒ 行为一致。

3. **缺陷码从元组变单值** —— 场景条件运算符 `in_any` → `in_set`。
   ⚠️ `_compare` **仍支持** `in_any`（`_any_in_set` 保留），其 docstring 已注明
   「当前无场景引用（集合型字段已不存在）」⇒ 是**保留能力**，不是遗漏。

4. **`defect_level` 新进字段取值表** —— 场景条件现在可以引用档位，但 8 条场景目前都没用。

5. **诊断日志少一条** —— 阶段进度 INFO 日志删除。

6. **L2 不再解析重量** —— `read_weights` 只剩第 3 层用（`consistent_params.py`），
   底座 `anchors.read_weights` 位置不变。

7. **⚠️ `FLASH` 换段 ⇒ 选取次序可能变** —— 改前 `FLASH` 归外观段（与 `GASVEINS` 等同段），
   改后归注射段（排最前）。⇒ 多缺陷反馈里同时出现飞边与其它缺陷时，
   **本轮选中的那条可能与改前不同**（例：`FLASH` + `GASVEINS` ⇒ 改前按用户提交序，
   改后先选 `FLASH`）。单缺陷反馈不受影响。
   ⚠️ 这是**预期变化**（用户原话：「缩水 + 飞边 ⇒ 先解决飞边」），
   但如果线上有依赖旧次序的判定，需复核。

---

## 四、未拍板 / 待办（**不要自行实施**）

**业务缺口**（登记在 `optimize.md` §7 的 G 表格）：

- **G9 充填过量方向缺位** —— `OVERSIZE` 落在「充填已足 ⇒ 补缩」的场景里（语义错位，
  白名单不含减胶量）、飞边三情形未分流、规则库 `OVERSIZE` 缺 `MEL_reduce`（`FLASH` 有）、
  充填侧过冲判据缺观测。**这是与「构建调机方案」最贴近的一条。**
- **G2 次序缺位** —— 8 条场景均未填优先级表 ⇒ 字段级排序键失效 ⇒ 实际次序 = L1 产出序。
- **G3「改成多少」半缺** —— 非派生量目标值 = L1 原样透传。
- **G5** `confidence` 在 L1→L2 边界不进候选。
- **G8** 缺陷选取口径 = 阶段序，规则原料 U-08 要求 Pareto（报废占比）。

**待业务拍板**（登记在 `open-questions.md`）：**Q1** 参数组级次序配置层、
**Q2** 让位前提判据（见 §2.4 的收窄）、**Q4** L2 优先级顺序。

**本轮新发现、尚未登记**：

- `satisfied` 恒不触发（§2.4）⇒ 要不要补判据源。
- `in_any` 运算符零场景引用（保留能力，删前要问）。

**遗留未处理（已结项 · 2026-12-04）**：`docs/open-questions.md` 的「调机思维链 · 环节模型与待办」段与
`docs/archive/tuning-thinking-chain.md` 几乎逐字重复。处置结果：**副本已删** ——
活文档版的待办清单现为 T1~T16（状态已追平并超越副本的 T1~T9），
待办以 `docs/open-questions.md` 为唯一登记处。

---

## 五、术语纠正记录

- **「阶段选取」→ 缺陷选取** —— 模块 `defect_selection.py`；阶段表在 `stage_table.py`。
- **「事实表」→ 字段取值表** —— 函数 `collect_fields`；文档写「字段取值表」，不写「事实表」。
- **「缺陷归属」→ 触发源** —— L2 要的不是缺陷归属（缺陷归属是规则库侧 `RuleKeyword` 的概念）。
- **「阶段」= 调机阶段**（`injection` / `packing` / `appearance`）；
  **「环节」= 顶层**（修缺陷 / 优化能耗 / 结束）。
- **「达成依赖 + 双判据」已被简化掉** —— 阶段表不再推导「推进到哪一段」，没有「进入条件 /
  达成条件」两个判据，「阶段之间是达成依赖」也未落地为门控。
- **「当前段」** 这个说法已删 —— 阶段表不产出「当前段」。

---

## 六、下一轮接续点

### 先读这三份（按顺序）

1. **本文** —— 「这一轮改了什么」；
2. `docs/tuning-strategy.md` §2（L2 阶段化策略口径）+ §3（合格态调机边界）—— 现行口径；
3. `docs/optimize.md` §7（G 缺口表）+ `docs/open-questions.md`（Q 清单）—— 待办池。

### 等用户拍板哪几条

⚠️ **本轮已拍板并实施**（2026-11-27 / 2026-11-30）：
- **P3 = 只抽「保压时间」**（不抽压力 / 速度）⇒ `algorithms/expert/holding.py::derive_holding_time`；
- **初始化侧改调它**（公式只有一份，行为不变）；**「是否加保压」只看保压时间 `hold_t_*` 是否为 0**；
- **T14 = 「保压未开启」落场景守卫**（走 B）⇒ `optimize_chain/guards.py::holding_disabled` + `ScenarioStrategy.guard`（`shrinking_first` 已挂）；
- **保压候选处置**（`guards.py::holding_veto` → 裁决层 `yield_criteria` 的 `YIELD_UNLANDABLE` 类让位）—— **已完成**；
- **T12 = 初始化默认不带保压**（2026-11-30）⇒ 开关落在 `process_set.with_holding`（可选键，缺省不带 ⇒ 前端不传即默认行为）；默认不产保压时间（各段 `hold_t_*` 显式写 0），**保压压力 / 速度照常产出**；
- **T12 的 API 边界已补**（2026-11-30）⇒ ⚠️ `ProcessSetSchema` **必须登记** `with_holding` —— `BaseSchema` 的 `extra="ignore"` 会**静默丢弃**未登记的键（不报错、不生效）⇒ 已在 `schemas/initialization.py` 登记（`Optional[bool]`，默认 `False`）+ `tests/pytest/test_holding_switch_api.py` 钉死三态；
- **T15 的定位已修正**（2026-11-30 用户口径）⇒ 表 A **不是必补的中间层**：「现象 → 场景」两层跳本身是合法策略形态，**策略可繁可简**，差别在**场景适配度** ⇒ 表 A 的实质是**场景清单的增补依据**；**重点上调到第 3 步（思维链 + 螺旋）** ⇒ 第 2 步**不阻塞**第 3 步（详见 `adjustment-scheme-design.md` §12.11）。

⇒ **下一轮主线**：**第 3 步（思维链 + 螺旋）** —— 三态转移 + 四类回撤判据（T16）。
⇒ **第 2 步（L2 成因层）** 降为**按需增补场景条目**（表 A / 表 B，T15），不阻塞主线。

### 不要重做

- 阶段表拆分（`stage_table.py` + `defect_selection.py`）—— **已完成**；
- 字段取值表改造（`collect_facts` → `collect_fields`）—— **已完成**；
- 阶段进度推导删除 —— **已完成**；
- 文档同步（`tuning-strategy.md` / `optimize.md` / `open-questions.md`）—— **已完成**；
- **第 1 步 · 历史轴接入**（`AdjustmentContext` + `history.last_action/last_defect` + `defect_position`）—— **已完成**；
- **保压时间抽出**（`holding.py::derive_holding_time` + 初始化改调 + 删死代码 `_calc_hold_time`）—— **已完成**；
- **「保压未开启」场景守卫**（`guards.py::holding_disabled` + `ScenarioStrategy.guard` + 失败原因进 INFO 日志）—— **已完成**；
- **保压候选处置**（`guards.py::holding_veto` → 裁决层 `yield_criteria` 的 `YIELD_UNLANDABLE` 类让位）—— **已完成**；
- **初始化「要不要保压」的开关**（`process_set.with_holding` + 保压时间推导前置开关）—— **已完成**；
- **「表 A 定位」的口径讨论**（两层跳不是缺陷）—— **已拍板并写入 design §12.11**，不要重新论证。

### 验证口径

- 纯注释 / 文档 / 格式改动 ⇒ **不跑 pytest**，只做 `py_compile` 语法校验；
- 改了行为 ⇒ 一轮工作**结束时**跑一次 `..\.venv\Scripts\python.exe -m pytest tests -q`
  （系统 `python` 无 pytest，**必须用 `.venv`**）。
- 当前基线：`pytest tests -q` = **271 passed**；`pytest -q`（backend 全仓）= **326 passed**
  （第 1 步历史轴接入后 = 保压时间抽出后 = 场景守卫落地后 = T12 API 边界补齐后，五轮一致）。
