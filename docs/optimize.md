# 工艺优化主链 · 实时文档

> 本文是**工艺优化模块的唯一实时文档**：一次调机请求从前端进来到最终工艺落库的
> 完整链条、对外接口契约、调机轮次的数据模型。
>
> 章节：
>
> - **端到端链路** —— 一次调机请求从前端到落库的完整链条
> - **接口契约** —— 调优接口的入参与响应
> - **调机轮次的数据模型与因果链** —— 一轮调机在库里由什么构成、什么时候写、因果关系
>
> **代码与本文冲突时以代码为准**，并回头修正本文。
>
> 口径相关：[`tuning-strategy.md`](tuning-strategy.md)（分层铁律与调机策略）、
> [`open-questions.md`](open-questions.md)（未决项单一真相源）。
>
> 历史文档（已落地的一次性计划、诊断报告、批次设计稿）见 [`archive/`](archive/)。

---

## 工艺参数优化 · 端到端链路

> **目的**：把「一次调机请求从前端进来到最终工艺落库」的**完整链条**捋清楚 ——
> 每一步做什么、在哪份代码、数据怎么流、边界在哪、哪里是已知缺口。
>
> **状态**：**链路现状说明书**（2026-11-24，按代码实测写成）；本轮**只出文档，不改代码**。
>

---

### 0. 全链一览

```
前端                     service（编排）                    算法层 / 策略层 / 落地层
────                     ──────────────                    ─────────────────────
① 传参
  condition_id
  parent_seq_idx
  parameter? (flat)
  feedback{defects, observations, tuning_result}
   │
   ├─ Step0 反馈转换与契约校验 ──→ _to_algorithm_feedback
   │        （缺陷码中文→英文码；仅 qualified 允许空缺陷）
   ├─ Step1 装配上下文（只读 DB）──→ _resolve_infer_context
   │        （三维上下文 + baseline ← ORM 反查 parent_param）
   │
   │                    ┌──────── _infer_kernel（纯推理，与 DB 无关）────────┐
   │                    │ 预处理层                                          │
   │                    │   ② check_position_feedback ← 位置值诊断（不拦）  │
   │                    │   ② select_defect  ← 收敛成「本轮处理哪条缺陷」   │
   │                    │   ② guard_parameter_limits ← 基线越限直接拒       │
   │                    │                                                    │
   │                    │ ③ 第1层：调算法出一堆平级建议                     │
   │                    │   _compose_algorithm_context → AlgorithmContext   │
   │                    │   _call_algorithms → 各引擎 recommend              │
   │                    │   _select_algorithm_result → 只取优先级最高的产出  │
   │                    │   _annotate_recommendations → 补中文标签           │
   │                    │                                                    │
   │                    │ ④ 第2层：结合调机策略确定调整方向               │
   │                    │   build_adjustment_scheme（决策层入口）→ 整理 → 匹配│
   │                    │     collect_fields → 字段取值表                   │
   │                    │     decide_strategy → 决策场景策略                │
   │                    │     judge_candidates（裁决）                    │
   │                    │     _apply_decision_status → 裁决状态回填建议    │
   │                    │                                                    │
   │                    │ ⑤ 第3层：应用调整方案                           │
   │                    │   build_adjusted_params → build_consistent_params │
   │                    │   _detect_zero_landing → 零落地即中止             │
   │                    │ ⑥ 第4层：参数合理性（规范化 → 判定 → 处置）       │
   │                    │   quantize_params → 统一 2 位小数                 │
   │                    │   judge_param_validity → 越限则拒绝本轮          │
   │                    │   _build_suggestion_payload → 建议分组载荷         │
   │                    └────────────────────────────────────────────────────┘
   │
   ├─ Step2 纯推理（上面的 _infer_kernel）
   │
   ├─ Step3 原子事务落库
   │        _settle_recommendation_adoption → 结算父轮建议采纳
   │        _record_tuning_round            → TuningRecord（评价/缺陷/实测）
   │        _create_new_round               → 新轮次 ProcessParameter
   │
   └─ Step4 响应 {parameter, suggestion}
```

---

### 1. ① 前端传参

| 项 | 内容 |
|---|---|
| 前端入口 | `frontend/src/api/index.ts::processOptimizationInfer` → `POST /api/processes/algorithms/optimize/` |
| 视图 | `backend/process/views/processes.py` L507-515 → `parameter_optimize.optimize_from_condition(...)` |
| 入参 schema | `ProcessOptimizeFromConditionSchema`（`backend/process/schemas/optimization.py`） |

**四个入参**：

| 字段 | 必填 | 含义 |
|---|---|---|
| `condition_id` | ✅ | 工艺条件 ID |
| `parent_seq_idx` | ✅ | 基准业务编号（父轮） |
| `parameter` | ❌ | 手动修改覆盖；**flat 字段**（前端 `parameterToFlat` 翻译）；不给则从 ORM 反查 `parent_param` 作 baseline |
| `feedback` | ❌ | `defects[]` / `observations[]` / `tuning_result` |

**实测观察项 4 键**（`frontend/src/constants/observation-order.ts` L19-23）：

| `param_key` | 中文 | 单位 | 后端消费方 |
|---|---|---|---|
| `actual_product_weight` | 制品实际重量 | g | ✅ `read_weights`（充填量口径输入，anchors 底座） |
| `peak_pressure` | 峰值压力 | MPa | ❌ 零消费 |
| `injection_time` | 实际注射时间 | s | ❌ 零消费 |
| `cycle_time` | 周期时间 | s | ❌ 零消费 |

**Step 0 · 反馈转换与契约校验**（`parameter_optimize.py::_to_algorithm_feedback` L975-1012）：

- 缺陷码**中文名 → 英文码**（`to_defect_code`）⇒ 引擎查规则与 L2 阶段/场景裁决拿到**同一份英文码**；
- `observations` **原样透传**（不做投影）；
- `audit_feedback_defects`（`allow_empty=is_qualified_result(...)`）⇒ **仅合格态允许空缺陷**。

**Step 1 · 装配上下文**（`_resolve_infer_context` L1288-1298）：

- 反查 `condition` / `parent_param` / `baseline`（**只读 DB，不落库**）；
- 抽三维上下文 `machine_info` / `polymer_info` / `mold_info`；
- `last_advised_params = _load_adopted_params(parent_param_orm)`（L1311）⇒ **上一轮实际落地的参数**
  ⇒ 退阶的事实来源（纯推理入口 `optimize_from_provided` 没有上一轮 ⇒ 传空）。

---

### 2. ② 识别缺陷（预处理层）

`_infer_kernel` 的预处理层（L1432-1448）四件事，**顺序固定**：

| 序 | 动作 | 代码 | 作用 |
|---|---|---|---|
| 1 | 三维上下文必填校验 | `_validate_optimize_inputs` | 缺则不推理 |
| 2 | **位置值校验** | `check_position_feedback`（`optimize_chain/position_contract.py`） | 位置值与缺陷组 / 本轮段数对不对得上 ⇒ **只落诊断，不拦截** |
| 3 | **缺陷选取** | `select_defect(feedback)`（`optimize_chain/defect_selection.py`） | 收敛成「本轮处理哪一条」+ 留痕 `defect_selection` |
| 4 | 基线越限守卫 | `guard_parameter_limits`（scope=`optimize`） | 当前设定值超机台上限 ⇒ 直接拒 |

**位置值校验排在缺陷选取之前** —— 校验要覆盖用户提交的**每一条**缺陷，
而 `select_defect` 会把缺陷列表收敛成一条 ⇒ 放在它之后会漏检。
诊断结果挂进 `defect_selection` 留痕（`position_issues`）⇒ 随决策级留痕一起可见，
**不拦截提交**（口径见 §九）。

**选取口径固定 = 阶段序**（`StagePriorityDefectStrategy`）⇒ 按 `STAGE_ORDER`
（`injection` → `packing` → `appearance`）选最靠前阶段的那条缺陷。

> 【注意】**收敛只做一次，L1 / L2 共用同一份** —— 这是已定的口径
> （`feedback` 预处理层：缺陷整理只做一次）。L2 侧只读 `defect_code`，**不重选缺陷**。

---

### 3. ③ 调用算法给建议（L1 · 载体）

#### 3.1 入参组装

`_compose_algorithm_context`（L515-560）⇒ `AlgorithmContext`：

| 键 | 内容 | 取值来源 |
|---|---|---|
| `machine_info` / `polymer_info` / `mold_info` | 三维上下文 | service 层 `shared/spec_extract.py` 抽取 |
| `parameter` | 当前参数（baseline） | ORM / 前端 flat |
| `feedback` | **已收敛**的缺陷反馈 | ② 的产物 |
| `libraries` | 本轮可见规则库 | `_resolve_visible_libraries(condition_orm.company_id)` ⇒ **租户隔离在 service 层完成**，算法侧不持有租户概念 |

#### 3.2 调度（**载体择优，不是载体合并**）

`_call_algorithms`（L464-509）：

1. `AlgorithmRegistry.get_available_algorithms(context)` ⇒ **各引擎自己判** `is_available(context)`；
2. 按 `AlgorithmRegistry.get_priority(subtype)` 排序 —— **fuzzy 1 / llm 2 / empirical 3**
   （`algorithms/base.py` L178-184）；
3. 逐个 `algorithm.recommend(context)`，**单个引擎异常不牵连其它**（try/except 降级为空）；
4. **`_select_algorithm_result(algorithm_sources)`** ⇒ 最终建议集**只采用优先级最高的那个有产出的引擎**
   （其余引擎的产出保留在 `algorithm_sources` 里，仅供来源标注）。

> 【注意】这是**「一个载体说话」**语义，不是「多载体合并」——
> ⇒ 载体优先级被当成了**逻辑顺序**（见 §7 缺口 G4）。

> 【注意】**「调」无条件** —— service 层**不预判**该不该调，「本轮适不适合发言」由
> 各引擎自己的 `is_available` 判；「这一轮用不用 L1 的建议」由**第2层裁决**决定
> （候选合并 + 准入/次序/名额/让位）⇒ **「调」与「用」是两件事**。

#### 3.3 出口

- `_annotate_recommendations(raw_recommendations)`（L1476）⇒ 补中文标签与业务文案；
- **fail-fast**（已**移位**，2026-11-25 批次 15.1）：**L1 零产出不拒** ⇒ 交 L2 裁决；
  **引擎零产出 且 L2 零保留项** ⇒ 才 `BizException(ERROR_OPERATION_FAILED, "推荐算法暂不可用，请稍后重试或联系管理员")`。
  ⇒ **对非合格态行为完全等价**（引擎有产出时消息不变；引擎零产出但全被让位时仍落到第3层的「零落地」守卫）。
  ⚠️ **引擎零产出 ≠ 合格态** —— 零产出是**现象**（成因很多：无缺陷 / 规则库无匹配 / 引擎不适用），
  **不能拿它反推合格**；合格态的判据只有 **`feedback.tuning_result`**（§4.1 的 `history.tuning_result`）。
  ⇒ 拒绝判据落在**裁决结果**（L2 零保留项）上，而不是**原因层信号**（L1 零产出）。

> ⚠️ **这条 fail-fast 就是合格态当前的死路**（见 §7 缺口 G1）—— **已于 15.1 解决**。

**建议的数据形态**（`algorithms/base.py::AlgorithmRecommendation.to_dict`）：

```python
{'param': 字段名, 'current_value': 现值, 'recommended_value': 目标值,
 'confidence': 置信度, 'reason': 依据, 'source': 来源引擎, 'direction': 方向}
```

---

### 4. ④ 结合调机策略确定调整方向（L2）

> 【注意】**第2层只有一个入口**（`build_adjustment_scheme`）—— 整理、匹配、裁决全在它内部；
> service 层只**交原料**（拼一个 `AdjustmentContext`）拿**结论**。

#### 4.1 整理字段取值：从原料取出**已定结论**与**没拆封的上下文**

`collect_fields(ctx)`（`decide_adjustment.py`，`ctx` = `optimize_chain/context.py::AdjustmentContext`）⇒ **一次成型**的字段取值表：**已定的结论平铺**，**容器保留一层**：

| 键 | 来源 | 性质 |
|---|---|---|
| `defect_code` | ② 收敛结果（**只认一手出口** `defect_selection`） | **已定结论**（本轮处理的那**一条**缺陷） |
| `defect_level` | 同上（该缺陷的档位 low / medium / high） | **已定结论**（与 `defect_code` **一一对应**） |
| `defect_position` | 同上（`selected['position']`） | **已定结论**（缺陷位置**编码** `POS_*`，或用户自定义的现场描述；2026-11-27 第 1 步接入，2026-12-02 位置值形态改为位置编码） |
| `observation.<param_key>` | `feedback.observations`（**原样交出**） | **上下文**（取哪几个由条件决定） |
| `mold.<键>` | `mold_info`（**原样交出**，如 `total_product_weight`） | **上下文** |
| `machine.<键>` | `machine_info`（**原样交出**，如可设定上限） | **上下文**（2026-11-27 第 1 步接入） |
| `current.<键>` | 本轮 `baseline`（P_N 现值 + 本次人工覆盖） | **上下文**（2026-11-27 第 1 步接入） |
| `history.tuning_result` | `feedback.tuning_result` | **已定结论**（上轮评价 ⇒ 合格态判据位） |
| `history.advised_params` | 上一轮实际落地的参数 | **上下文**（退阶的事实来源） |
| `history.last_defect` | **本轮反馈的缺陷第一条** | **上下文**（上一轮的现象；2026-11-27 第 1 步接入） |
| `history.last_action` | diff(`TuningRecord.previous_parameter`, P_N 当前快照) | **上下文**（上一轮的动作；2026-11-27 第 1 步接入） |

> 【注意】**只交两类东西** —— ①「已定的结论」（本轮处理对象及其属性、上一轮评价）；
> ②「没拆封的上下文」（观测集合、模具上下文、机台能力、当前现值、上一轮参数集）
> ⇒ **取哪几个字段是判据层的事**。
> ⇒ **已定的结论平铺**（键名自带维度）；**容器保留一层**（容器里的键名事先未知 ——
> 观测按 ``param_key`` 展开 ⇒ 平铺就等于**提前抽值**）。
> ⇒ 取不到的键**根本不存在** ⇒ 条件引用不到 ⇒ **不命中**（不臆造）。
> ⇒ 条件可引用的字段名**不写死在代码里**（`docs/tuning-strategy.md`（L2 的输入：字段取值表））。

#### 4.2 判据的中间量：差值在条件里现比，不落字段取值表

| 判据 | 条件写法 | 求值时 |
|---|---|---|
| 充填不足 | `{'field': 'observation.actual_product_weight', 'operator': 'lt', 'value_field': 'mold.total_product_weight'}` | 实测重量 < 目标重量 |

> 【注意】**条件顺序 = 求值顺序（短路）** ⇒ 缺陷条件在前 ⇒ 非短射轮次**根本不取重量**。
> ⇒ 差值若落表就成了**通用可引用字段**（能被别的场景误引用），且“缺口”的正负语义只对某一条判据成立。

> 【注意】**取值只走映射**（`_resolve_field`）⇒ 路径写错、段不是映射、键不存在 ⇒ **都取不到** ⇒ 不命中（不臆造）。
> ⇒ 字段值是**单值**时用 `in_set`（如 `{'field': 'defect_code', 'operator': 'in_set', 'value': ('SHORTSHOT',)}`）。

> 【注意】**判据层不引用阶段派生量** —— 阶段表只在缺陷选取侧用（见 `tuning-strategy.md` §2.4），
> 字段取值表里没有阶段字段 ⇒ 场景条件写缺陷码，不写阶段。

#### 4.3 命中场景

`decide_strategy(strategies, fields)`（`decide_adjustment.py`）⇒ **决策**：取第一条命中（不合并多条），并返回**落选说明**（哪些策略被守卫拦下、为什么）。

场景清单 = `decide_adjustment.py::SCENARIO_STRATEGIES`（**唯一真相源**），共 **19** 条，按 `priority` 升序。

⇒ **完整清单**（每条的命中条件 / 白名单与旋钮链 / 口径）见 **`docs/tuning-strategy.md` §2.5** ——
本文件**不重复维护**那份表：重复的表必然漂移（源码加了场景，这里不会自动跟着变）。

**本文件关注的合格态两条**：

| 场景 | 触发条件 | 白名单 | 优先项 |
|---|---|---|---|
| **`qualified_cycle_time`**（**周期优先**，`priority=4`） | `history.tuning_result` = `qualified` **且** 实测周期超出目标周期（`value_field` 两原料直接比较）**且** 有制品壁厚 | `cool_t` | `cool_t`（+ `cool_time_step_down` 口径） |
| **`qualified_efficiency`**（`priority=5`，15.1） | `history.tuning_result` = `qualified`（**合格态**） | `inj_pres_1` | `inj_pres_1`（+ `step_down` 口径） |

**其余 17 条**（缺陷态 16 + 兜底 1）：`filling_first` / `filling_stage_first` / `shrinking_first` /
`holding_enable_first` / `flash_first` / `burn_first` / `gasveins_first` /
9 条外观场景（`weldline_first` / `airtrap_first` / `topwhite_first` / `materialflower_first` /
`harddemolding_first` / `aberration_first` / `waterripple_first` / `gatemark_first` / `shading_first`）/
`default_one_adjust` ⇒ 详见 `tuning-strategy.md` §2.5。

⇒ 全部 `max_items=1`（U-01「一轮只指定一个调机对象」）；全部 `blocked_params = GLOBAL_BLOCKED_PARAMS`
（当前**为空** ⇒ 不作全局禁入）。

⚠️ **两条合格态场景都自带候选**（`qualified_efficiency` / `qualified_cycle_time`）——
缺陷场景的候选**全部来自 L1 建议**，
而合格态**没有缺陷 ⇒ 缺陷驱动引擎零产出 ⇒ 没有候选** ⇒ 光加场景仍然落不了地。
⇒ 场景自带候选 = **不新建引擎、不新判据源**前提下，合格态唯一的候选来源。

#### 4.4 裁决

`build_adjustment_scheme`（`decide_adjustment.py`）内部：`collect_candidates`（收 L1 建议）→ **`_complete_candidate_params`（补全场景自带候选，15.1）** → `judge_candidates`（裁决）。

**裁决序**（`decide_adjustment.py::judge_candidates` 内部）：

```
1 场景优先集 → 2 禁入（全局禁入项） → 3 上轮证伪（yield_criteria·YIELD_INEFFECTIVE） → 4 准入（白名单）
→ 5 落不了地（yield_criteria·YIELD_UNLANDABLE） → 6 目标已达成（satisfied） → 7 名额（max_items）
```

- 让位与暂缓**都是显式决策并留痕**（`yielded` / `deferred` + 理由）；
- 保留项也留依据（`kept_reasons`）—— 反馈回来才能证伪「为什么按这个次序调」。

**目标值口径**（§12 已定型）：

- `met_end_pos` ⇒ 走 `fill_ratio` 口径（目标行程 = 当前行程 × 目标重量/实测重量），
  **L2 只带口径名，算式在 L3**；
- 其余字段 ⇒ **目标值原样取自 L1 建议**（`judge_candidates` 的目标值带出步骤）⇒ L2 不参与「改成多少」；
- ⚠️ **例外（15.1）**：`step_down` 口径的字段（首批 `inj_pres_1`）⇒
  **目标值由 L3 按口径解算**（当前设定 × (1 − 步长)）⇒ **覆盖** L1 的绝对值
  （口径比算法建议更具体 ⇒ 口径优先）。

**回填**：`build_adjustment_scheme` 内的 `_apply_decision_status` ⇒ 裁决状态回填到建议 ⇒ **前端展示与落库同源**。

---

### 5. ⑤ 应用调整方案（L3 落地 + L4 校验）

#### 5.1 L3 · 锚点传导

`build_adjusted_params(baseline, scheme, previous=baseline, feedback=..., mold_info=...)`（`consistent_params.py` L810 起）：

```
scheme.assignments  ──→ 直接写入
MEL 目标 + 口径     ──→ resolve_fill_target（按比例解算注射行程）→ met_pos_N
step_down 口径      ──→ resolve_step_down（当前设定 × (1 − 步长)）—— 15.1 新增
                    ──→ build_consistent_params()（物理联动传导：位置类双向同步等）
                    ──→ _detect_zero_landing（零落地检测）
```

- **重量由第3层自己取** —— `read_weights(feedback, mold_info)`（`anchors.py`）⇒ 制品总重 + 实测制品重量；
  「要哪两个重量」是**口径**的事 ⇒ 上层只递原料，不替它挑（15.3）；
- **零落地** ⇒ `BizException(ERROR_OPERATION_FAILED, '本轮调整无法落地（...）')`（L1520-1529）。

#### 5.2 第4层 · 参数合理性（规范化 → 判定 → 处置）

**规范化**（口径见 `shared/param_precision.py`）：`quantize_params(adjusted_params.values)`（L1409）
⇒ **统一 2 位小数**（机台设定支持小数 ⇒ 不分档、不取整）
⇒ **落库值与响应值同一份**（校验也据此判定）。
✅ 规范化**不改物理量**（只规第 3 位及以后的小数：`63.756 → 63.76`）⇒ 第3层的目标值与最终落库值一致。

**判定**（第4层模块只识别不改值）：`judge_param_validity(new_parameter_dict, limits=..., machine_limits=...)`

- **不越限** ⇒ 只记日志，**不改值**；
- **越限**（`over_limit_violations`）⇒ 交编排层处置。

**处置**（在编排层）：越限 ⇒ `BizException(ERROR_PROCESS_UNFIT_PARAM, ...)` ⇒ **拒绝本轮**。

#### 5.3 建议载荷

`_build_suggestion_payload(recommendations, algorithm_sources, baseline, applied_values)`（L1557）
⇒ 按分类归拢成前端要的 `groups`。

---

### 6. ⑥ 落库与回执（Step 3 · 原子事务）

`optimize_from_condition` L1314-1343，**只开一个事务**（`db_transaction.atomic`）：

| 步 | 动作 | 作用 |
|---|---|---|
| 3.1 | `_settle_recommendation_adoption(parent_param, tuning_result)` | 结算父轮建议的采纳状态（`is_adopted`） |
| 3.2 | `_record_tuning_round(...)` | 写 `TuningRecord`：`result`（`TUNING_RESULT_MAP` 映射）/ `defect_feedbacks` / `observations` / `adjustments`（快照差异） |
| 3.3 | `_create_new_round(condition, parent_param, parameters_dict)` | 新轮次 `ProcessParameter` + 它自己的 `TuningRecord`（1:1 同批建） |

**Step 4 响应**（L1346-1352）：

```python
{'parameter': new_param.to_dict(),
 'suggestion': {**suggestion_payload, 'recommendation_id': recommendation.id}}
```

**下一轮推进**（跨轮）：`last_advised_params`（上一轮实际落地的参数）⇒ `_find_ineffective_params`
（上轮 `unchanged` / `ineffective` ⇒ 该参数本轮让位换旋钮）。

---

### 7. 已知缺口与断点（**本链上**）

| # | 缺口 | 位置 | 性质 | 登记处 |
|---|---|---|---|---|
| **G1** | ~~**合格态走本链会 fail-fast**~~ → ✅ **已解决**（2026-11-25，批次 15.1）：fail-fast 从「L1 零产出」**移到「L2 零候选」** + 场景自带候选（`qualified_efficiency`）⇒ 合格态不再无产出 | `parameter_optimize.py::_infer_kernel` / `decide_adjustment.py::SCENARIO_STRATEGIES` | ✅ **已闭环**（**未新建引擎、未新判据源**） | `open-questions.md` Q12 / C1（**均已关闭**） |
| **G2** | **次序缺位**：场景优先级表全空 ⇒ 字段级排序键失效 ⇒ 实际次序 = L1（规则库）产出顺序 | `decide_adjustment.py`（所有场景均未填表）/ 同文件 `_sort_candidate_params`（排序键） | 能力缺口 | `open-questions.md` Q1 / Q4 |
| **G3** | **「改成多少」半缺**：非派生量目标值 = L1 原样透传，L2 不参与 | `decide_adjustment.py::judge_candidates` | 能力缺口（**部分缓解**：15.1 起带 `step_down` 口径的字段由 L3 解算） | `archive/l2-stage-strategy-design.md` §12 |
| **G4** | **载体语义错位**：`_select_algorithm_result` 只取优先级最高的单一引擎 ⇒ 载体优先级被当成逻辑顺序 | `parameter_optimize.py::_select_algorithm_result` | 语义问题 | `open-questions.md` T7 |
| **G5** | **匹配度被丢弃**：`confidence` 在 L1→L2 边界不进候选 | `decide_adjustment.py::collect_candidates` | 能力缺口 | `open-questions.md` T4 同族 |
| **G6** | **观测 3 键零消费**：`peak_pressure` / `injection_time` / `cycle_time` 契约有、实现无 | `schemas/optimization.py` | 待接线 | `archive/qualified-tuning-boundary.md` §3.4 |
| **G7** | ~~**阶段达成度可能高估**~~ → ✅ **已消失**（2026-11-27）：`derive_stage_progress` / `_log_stage_progress` 及其 `__all__` 导出**整体删除** —— 产出零决策消费方（唯一去处是一条 INFO 日志），信息与 `defect_selection` 留痕重复，且「本轮没报 = 达成」在稀疏反馈下高估达成度 | `decide_adjustment.py`（已移除） | ✅ **不再存在** | `archive/adjustment-scheme-handoff.md` §一 1.3 |
| **G8** | **缺陷选取口径** = 阶段序；规则原料 U-08 要求 Pareto（报废占比） | `defect_selection.py` | 待议 | `open-questions.md` T9 |
| **G9** | **充填过量方向缺位**：阶段表把充填过量的现象放在注射段（`FLASH`）与保压段（`OVERSIZE`），但**场景层仍无过量方向** —— `OVERSIZE` 落在「充填已足 ⇒ 补缩」的场景里（语义错位，白名单也不含减胶量）、飞边三情形未分流、规则库 `OVERSIZE` 缺 `MEL_reduce`（`FLASH` 有）、充填侧「行程过大 ≠ 一定过冲」的判据缺观测（保压侧判据已有） | `decide_adjustment.py`（`SCENARIO_STRATEGIES`）+ 规则库 + 观测层 | 能力缺口（**规则原料已有**：`U-07` / `FL-01` / `FL-02` / `FL-03` / `SS-01` 副作用） | `open-questions.md` Q13 |
| **G10** | ~~**场景自带候选的变更没有建议条目**~~ → ✅ **已解决**（2026-11-30）：「建议」口径扩为**本轮实际发生的调整**（L1 说的话 + 场景自带的调整）⇒ 场景候选产生的变更按**落地结果**补成建议条目（载荷与落库同源 ⇒ 补一次两处都有）⇒ `groups` 非空 ⇒ 前端硬校验不再丢轮 | `parameter_optimize.py::_append_scenario_recommendations` / `_infer_kernel` | ✅ **已闭环**（顺带修好落库回显与退阶取数） | `open-questions.md` Q12 R5 |
| **G11** | ~~**落选说明只在当轮响应里**~~ → ✅ **已解决**（2026-11-30）：`Recommendation` 加 `decision_notes` 字段（migration `0022`）⇒ 落选说明随建议落库 ⇒ **历史轮次回显也能回答「为什么没走那条路」**；连带修好 `source_type` 的取值域（引擎没出声 ⇒ 记「调机策略」`strategy` ⇒ 不再产生域外值 `none`）| `models/recommendation.py` / `parameter_optimize.py::build_recommendation_suggestion` | ✅ **已闭环** | `tuning-strategy.md` §2.8「落选说明的出口」 |

---

### 8. 思维链视角下的这条链

按 `docs/open-questions.md` 的环节模型，本链的**同一套四段式**在每个环节复用：

```
准入判据 → 判据源 → [L1 载体给建议] → L2 裁决 → L3 落地 → L4 校验
```

| 环节 | 准入判据 | 判据源 | 载体 | 现状 |
|---|---|---|---|---|
| ① 修缺陷 | 有缺陷码 | 缺陷码 + 规则库 | fuzzy（llm 占位 / empirical 兜底） | ✅ 本链 §2–§6 即此环 |
| ② 优化能耗 / 周期 | 无缺陷 + 合格 | 实测观测 + 目标参照 | **场景自带候选**（无载体） | ✅ **已落地**：`qualified_efficiency`（降一段注射压力，`step_down`）+ `qualified_cycle_time`（降冷却时间，`cool_time_step_down` 带物理下界）；⚠️ 步长 5% 待标定；⚠️ 「降过头」回退仍缺 |
| ③ 结束 | 无缺陷 + 无可省项 | — | — | ⚠️ 位置待正名（`default_one_adjust` 顶着） |

⇒ **G1 已闭环（15.1）** —— 合格态的**出口已建**（场景自带候选 + 口径解算），
**未新建引擎、未新判据源**，仍走同一条 L1–L4 分层。
⇒ **待补**：「降过头」**回退机制**（省能耗 / 省周期都依赖它）。
⇒ ✅ **「合格但无可省项」已闭环**（2026-11-30，见 §7 G10）—— 「建议」口径扩为
**本轮实际发生的调整** ⇒ 场景自带候选产生的变更补成建议条目 ⇒ `groups` 非空 ⇒ 前端不再丢轮。

---

### 9. 一句话收口

> **一次调机请求 = 前端传参 → 识别缺陷（收敛成一条）→ L1 载体出一堆平级建议
> → L2 结合生产上下文裁决（调哪几个、次序、口径）→ L3 锚点传导整理成自洽参数
> → L4 只识别不改值地校验 → 原子落库建下一轮 → 响应。**
>
> 链条本身是通的；**七处缺口**集中在「次序（G2）」「改成多少（G3）」「观测接线（G6）」三处。
> **合格态（G1）已于 2026-11-25（批次 15.1）闭环** —— 补的是**调机策略**，不是新引擎。

---

## 工艺优化接口契约（optimize_from_condition）

> 本文是 `POST /api/processes/algorithms/optimize/` 的**入参与响应契约**。
>
> - 入参 schema：`backend/process/schemas/optimization.py::ProcessOptimizeFromConditionSchema`
> - 端点：`backend/process/views/processes.py::AlgorithmsOptimizeView`
> - 编排：`backend/process/services/parameter_optimize.py::optimize_from_condition`
>
> 代码与本文冲突时以代码为准，并回头修正本文。

---

### 一、端点职责

以工艺条件下**某一轮**的工艺参数为基线，结合本轮缺陷反馈推理出**下一轮**工艺参数，落库成新轮次并给出建议。

一次调用同时完成三件事：记录本轮评价 → 推理下一轮 → 建立父子链。

---

### 二、入参

#### 2.1 `condition_id`（必填）

承担双重身份：

1. **本轮调优的上下文锚点** —— 机器 / 材料 / 模具三维信息全部由它反查：
   - 机器：`InjectionMoldingMachine` + 按 `condition.injection_index` 选中的 `InjectionUnit`
   - 材料：`Polymer`
   - 模具：`Mold` + `GatingSystem` + `Cavity` + `Gate`（制品级物理基准：壁厚 / 制品重 / 浇口类型）

   提取按算法 specs 白名单裁剪，只传算法契约所需字段，ORM 元数据不进算法。

2. **所有工艺参数的归属** —— `ProcessParameter.process_condition` 外键，新轮次挂在同一 condition 下。

因此调用方**不需要也不应该**传 `machine_id` / `polymer_id` / `mold_id`。

**上下文契约校验**：三维反查完成后，service 跑一遍算法层契约校验（`OptimizeDataValidator`），失败转 400。实际拦截面：

| 维度 | 拦截项 |
|---|---|
| `machine_info` | **机台没填驱动方式**（`drive_system`）|
| `machine_info` | **设备上限缺失**（6 项）：`max_set_injection_pressure` / `max_set_injection_speed` / `max_set_holding_pressure` / `max_set_holding_speed` / `max_set_screw_rotation_speed` / `max_injection_stroke`（实测最大注射行程 —— 位置类判级论域上界的**唯一权威源**，缺则位置类规则失活）|

设备上限缺任一项 ⇒ 论域上界缺失 ⇒ 判级失真 ⇒ 提前拒（不拖到推理阶段才发现）。

#### 2.2 `parent_seq_idx`（必填）

基准轮次的**模次序号**（`ProcessParameter.seq_idx`，condition 内全局递增，**不是数据库 id**）。

与 `condition_id` 联合定位基准行：

```
ProcessParameter.objects.get(process_condition=condition, seq_idx=parent_seq_idx)
```

定位到的那一行同时扮演两个角色：

- **推理基线的来源** —— 库里那一轮的参数值
- **新轮次的父节点** —— 落库时建立 `parent_param` 外键

定位失败 ⇒ `ERROR_DATA_NOT_FOUND`「基准工艺参数不存在」。

#### 2.3 `parameter`（可选）

**用户当前实际在用的参数** —— 前端 UI 上可能已经改过，因此与库里的值不一致。

- 不传 ⇒ 基线完全取自库里那一轮
- 传了 ⇒ 见 §三 的合成规则

形状要求：

- 必须是 **flat**（与 `ProcessParameterSchema` 同形）。前端嵌套 `setting_process` → flat 的翻译在前端完成（`parameterToFlat`）
- 字段名必须与 ORM 列名一致，否则**静默丢弃**（不报错、不生效）

校验规则（HTTP 边界）：`parameter` 不为 `None` 时，必须至少含一个**标量工艺字段** —— 拦截「忘翻译」「误传空 dict」。业务元数据字段（编号 / 来源 / 模次序号）不计入该判定。

#### 2.4 `feedback`（可选，默认空）

`FeedbackSchema`，三类合一：

| 字段 | 含义 |
|---|---|
| `defect[]` | 缺陷反馈列表（可多个，算法按阶段序选其一驱动优化）|
| `observations[]` | 实测观察 |
| `tuning_result` | **本轮**参数的试模效果评价（`qualified` / `unqualified` / `effective` / `unchanged` / `ineffective`）|

`tuning_result` 描述的是**本次提交的那一轮**（即 `parent_seq_idx` 定位到的那一轮）的试模结果，不是上一轮的。

**feedback 校验**（与算法消费口径一致，失败转 400）：

- `defect[]` 每项必须是对象，且 `keyword_name` / `level` / `position` 必填（`level` 必须是合法档位词；`position` 是**位置编码** `POS_*`，或用户自定义的现场描述 —— 组的定义与候选生成口径见 §九）
- `DEFECTFREE`（无缺陷）例外：前端不展示程度与位置输入框，这两项免校验
- `defect[]` **可以为空**，前提是给了 `tuning_result = qualified`（合格态产品没有缺陷）；其余评价档位仍要求缺陷列表非空

---

### 三、基线合成规则

```
baseline = 库里基准轮的全量字段  ⊕  用户传入 parameter 的非 None 字段
```

- 合成在**内存**完成，**不写库**（写回父记录属落库阶段）
- **diff 口径**：逐字段比较，**只有与库值确实不同**的字段进 `changed_fields`。值相同的字段不写回，避免写放大与无谓的 `updated_at` 变化
- `changed_fields` 在落库阶段回写父记录，与新建轮次**同事务** ⇒ 不会出现「参数改了但新轮次没建成」的中间态
- 父轮已封存（已有试模评价）时不写回 —— 它的参数是「当时实际用的工艺」这一历史事实；但**不影响**子轮次 —— 基线合成在装配阶段已按用户改值覆盖

---

### 四、关系字段：自动建立，不接受入参

以下字段一律由 service 按业务建立，入参出现**不生效**：

| 字段 | 谁建立 |
|---|---|
| `process_condition`（归属）| `condition_id` 决定 |
| `parent_param`（父子链）| `parent_seq_idx` 定位到的那一行 |
| `seq_idx`（模次序号）| `ProcessParameter.save()` 分配 |
| `parameter_no`（系统编号）| `save()` 按 `PP-{YYYYMMDD}-{HHMMSS}-{NNN}` 生成 |
| `param_source`（来源标记）| service 按场景写入 |

入参契约（`ProcessParameterSchema`）只声明**工艺字段与可写元数据**；写操作另有 `PARAMETER_LOCKED_FIELDS` 锁定清单。

---

### 五、响应

两条路径，**形状不同**，调用方需区分。

#### 5.1 正常路径

```json
{
  "parameter": {
    "id": 279,
    "parent_param_id": 278,
    "process_condition_id": 112,
    "seq_idx": 3,
    "parameter_no": "PP-20261117-162732-001",
    "inj_stg": 1, "inj_spd_1": 34.0, "...": "其余工艺字段"
  },
  "suggestion": { "source_type": "fuzzy", "groups": [ "..." ], "decision_notes": [ "..." ], "recommendation_id": 456 }
}
```

✅ `source_type` 取的是**引擎 subtype**（当前主链路为 `fuzzy`），与 `Recommendation.SOURCE_TYPE_CHOICES` 已对齐（2026-11-24 扩 choices：`fuzzy_rule` → `fuzzy`，并补 `'empirical'`）。
⇒ **2026-11-30 扩**：引擎没出声但有建议（来自第2层场景自带候选）⇒ 记 `'strategy'`（调机策略）⇒ **不再产生域外值 `'none'`**；存量 `'none'` 在回显时归一为 `'strategy'`。

**`decision_notes`**（`List[str]`，2026-11-30 新增）—— **落选说明**（每条形如 `场景码 ⇒ 原因`）：本轮**没走**的那些调机场景及原因 ⇒ 前端回答「为什么没走那条路」（口径详见 `tuning-strategy.md` §2.8 的「落选说明的出口」）。
⇒ **只在场景被守卫拦下时非空**；**引擎零产出且零保留项时整轮 fail-fast ⇒ 没有载荷可挂**；**历史轮次回显同样有**（随 `Recommendation.decision_notes` 落库 ⇒ migration `0022`）。

`parameter` 是**落库后的新轮次完整对象**（ORM 镜像）：

| 字段 | 指向 |
|---|---|
| `id` | **新轮次**主键 |
| `parent_param_id` | 基准轮主键 |
| `process_condition_id` | 所属工艺条件 |
| `seq_idx` | 新轮次的模次序号 |
| `parameter_no` | 新轮次的系统编号 |
| 其余工艺字段 | 本轮推理结果（与落库同源）|

#### 5.2 合格态（`tuning_result = qualified`）

**合格态不短路** —— 与其它评价档位走同一条链路（推理 → 落库 → 建新轮次），响应形状与 §5.1 完全相同。

service 层**不预判合格**：缺陷列表为空是被允许的（`allow_empty`），由算法空跑决定结果。

⚠️ **历史边界（⚠️ 已不成立）**：合格态下缺陷列表为空 ⇒ **缺陷驱动**引擎（fuzzy / empirical）产不出推荐 ⇒ ~~命中 fail-fast 抛 `ERROR_OPERATION_FAILED`。该异常发生在落库事务**之前**，因此本轮**走本接口**时合格标签写不进 `TuningRecord`。~~

⇒ ✅ **已于 2026-11-25（批次 15.1）解决**：fail-fast 从「L1 零产出」**移到「L2 零保留项」** + `qualified_efficiency` 场景**自带候选** `inj_pres_1`（+ `step_down` 口径）⇒ 合格态不再无产出（见 §3.3 与 §7 缺口 G1）。
⇒ ⇒ 当时连带的「合格标签写不进 `TuningRecord`」结论**同时消失**（不再有异常中断落库）。
⚠️ **仍成立的部分**：合格态**不短路**（与其它档位同一条链路），service 层**不预判合格**。

> ✅ **现状（2026-12-03 核实）**：前端**已恢复**【获取优化工艺】入口（合格态放行，见 `OptimizationCreate.vue` 的合格态例外分支）⇒ 合格态走 **L2 场景自带候选**（`qualified_efficiency` 省能耗 / `qualified_cycle_time` 省周期）⇒ 引擎零产出不再中断。
> ⇒ 但合格态建议**必须能解出可落地目标**才不白跑：口径解不出时（如各段料筒温度均不高于材料推荐熔温 ⇒ 无可下调空间），L3 零落地守卫会抛「本轮调整无法落地（未解出可落地的目标值：…）」⇒ **这是「口径无解」，不是「保存后不让优化」**。
> ⇒ **不得**用「合格态短路 + 参数原样建轮」来消除 fail-fast —— 那样合格态就再也调不出变更，与业务意图相反。

---

### 六、落库副作用（单事务）

1. 回写用户手改的参数到基准记录
2. 更新**基准轮自己**的 `TuningRecord`（缺陷反馈 + 实测观察 + 试模结果）
3. 更新**上一轮**（基准轮的父轮）上那条 `Recommendation.is_adopted`（训练标签；仅 `ineffective` 时置 False）
4. 新建 `ProcessParameter`（`param_source = system_inferred`，父节点 = 基准轮）
5. 新建 `TuningRecord`（`pending`，等待该轮自身的试模反馈）
6. 新建 `Recommendation`（挂在**基准轮**上 —— 它是「针对基准轮给的建议」，下一轮照它调）

以上六步与回写同属一个 `atomic` 事务，任一步失败整体回滚。

**锚点提示**：`Recommendation` 挂在**被建议的那一轮**上。`parent_seq_idx` 定位到的是「本次提交反馈的那一轮」（第 N 轮），不是「上一轮已完成的轮次」⇒ 第 3 步要更新的是**第 N-1 轮**的那条建议。

**兜底**：第 2 步若基准轮没有 `TuningRecord`，会补建一条（业务层应保证 1:1）。

---

### 七、明确不做的事

- 不接收 `machine_id` / `polymer_id` / `mold_id` / `process_set` —— 从 `condition_id` 反查
- 不接收 `subrule_no` —— 后端算法自动识别
- 不接收上一轮 `suggestion` —— 后端实时推理
- 不接受入参指定关系字段（见 §四）
- 合格态**不短路** —— 与其它档位同链路（见 §5.2）

---

### 八、与 initialize 的形状一致性

四个同族端点统一用 `parameter` 作为工艺参数的 key，形状按**是否落库**分两种：

| 端点 | 落库 | `parameter` 的内容 |
|---|---|---|
| `POST .../algorithms/initialize/` | ✅ | 完整对象（含 `id` / `seq_idx` / `parameter_no` / `parent_param_id`）|
| `POST .../algorithms/initialize-from-condition/` | ✅ | 完整对象（同上）|
| `POST .../algorithms/optimize/` | ✅ | 完整对象（同上）|
| `POST .../algorithms/initialize-from-provided/` | ❌ | 仅工艺字段（无 `id` / `seq_idx`）|

⇒ **有 `id` ⇔ 已落库**：落库型端点的 `parameter` 一律是 ORM 镜像，主键不再另置顶层（顶层也没有 `parameter_id` 别名）。

#### 8.1 `condition` 键

落库型端点同时返回 `condition`（ORM 镜像），承载本次工艺条件的完整对象：

| 端点 | `condition` |
|---|---|
| `initialize/` | ✅ 新建的 condition（`id` / `condition_no` / `shot_index` / `injection_index` ...）|
| `initialize-from-condition/` | ✅ 新建的 condition（从源参数复制而来）|
| `initialize-from-provided/` | ❌ 不落库 ⇒ 无 condition |
| `optimize/` | ❌ 不新建 condition ⇒ 无 condition |

顶层不再给零散 id（`condition_id` / `shot_index` / `injection_index`）—— 它们都在 `condition` 镜像里，顶层再放一份就是同值别名。

#### 8.2 顶层不保留的键

| 键 | 原因 |
|---|---|
| `process` | parameter 的 nested 形态；对外只留 flat 的 `parameter` |
| `param_source`（落库型端点）| 与 `parameter.param_source` 同值 |
| `source_condition_id` / `source_parameter_id` | 溯源写在 `condition.process_context` 里 |
| `parameter_id` | 与 `parameter.id` 同值 |

⚠️ `initialize-from-provided/` 不落库 ⇒ 顶层保留 `param_source`（`parameter` 里没有这个字段承载）。

---

### 九、缺陷位置契约（position）

> **落点**：后端 `backend/process/services/optimize_chain/position_contract.py`（定义源）｜
> 前端 `frontend/src/constants/defect-const.ts`（同构定义，**不依赖接口**）｜
> 只读接口 `GET /api/processes/position-contract/`
>
> 实施记录见 [`archive/position-contract.md`](archive/position-contract.md)（已归档）。

#### 9.1 位置值的形态

`position` 提交的是**位置组编码** `POS_<组>_<段号>`（例：`POS_FILL_3` = 充填 3 段）。
也接受用户手输的**自定义现场描述**（如「浇口附近发白」）⇒ 后端**只诊断、不拦截**。

**前缀承载「工艺动作组 / 模具结构组」，不承载单个缺陷** —— 按缺陷命名（`POS_SHRINK_2`）
等于把缺陷码编两遍；一个组可被多个缺陷复用，新增场景 = 新增一组，已有编码一个不动。

#### 9.2 两个位置组（方向相反，不可互换）

| 组 | 前缀 | 显示名 | 段序方向 | 段数上界 | 覆盖缺陷 |
|---|---|---|---|---|---|
| `fill` | `POS_FILL_` | 充填n段 | **1 = 近浇口 → n = 充填末端** | `inj_stg` | 注射段 2 码 + 外观段 11 码 + 变形（**14 码**）|
| `pack` | `POS_PACK_` | 保压n段 | **1 = 远端末端 → n = 近浇口** | `hold_stg` | 缩水 / 尺寸偏小 / 尺寸偏大（**3 码**）|
| `valve` | `POS_VALVE_i_j` | 在第i、j个阀口间 | 编号 = 热流道自身分段 | 模具热流道喷嘴数 | 熔接痕 —— ⏸ **本轮不启用** |

⚠️ **坐标系与上界参数必须同源** —— 缩水是保压域缺陷，若沿用充填序，`hold_stg = 1` 时只剩
「充填 1 段 = 近浇口」可选，而近浇口恰恰基本不会缩水；换到保压序后「保压 1 段 = 远端」
正是缩水高发区。

⚠️ **「缺陷的调机阶段」≠「缺陷的位置坐标系」** —— 变形（WARPING）调机阶段属保压段，
但位置描述是「翘的方向」（空间语言）⇒ 归 `fill` 组。
⇒ **组归属是显式业务事实，不由阶段表推导**（缺陷码 → 组的完整映射见定义源代码）。

#### 9.3 候选怎么生成（前端）

```
缺陷码 → 归属的组 → 组 × 段号 → 候选
```

- **静态上界**取自**工艺参数记录表**（契约里不写死数字）：
  `fill` = 注射最大段数（前端 `settingProcessForm.injection.max_stage` ／ 后端 `GROUP_MAX_STAGES['inj_pos']`）、
  `pack` = 保压最大段数（`settingProcessForm.holding.max_stage` ／ `GROUP_MAX_STAGES['hold_pres']`）；
- **实际可选**再按**本轮实际段数**截断（`inj_stg` / `hold_stg`）⇒ 用户只能选到本轮真实存在的段；
- 本轮段数缺失或为 0 ⇒ 不构成约束 ⇒ 该组给满静态上界（**不把用户挡在门外**）；
- 缺陷码未登记 ⇒ 不出预设候选，`allow-create` 仍在（用户可手输）。

⇒ 候选行为由 `frontend/scripts/verify-position-options.mjs` 钉死（用**真实前端代码**跑 8 条断言：
按缺陷分流 / 按本轮段数截断 / 段数缺失不拦用户 / 未登记码无候选 / 契约值识别）。

#### 9.4 诊断口径（只诊断，不拦截）

提交时逐条检查缺陷位置，三类诊断：

| 诊断 | 判据 |
|---|---|
| `custom_position` | 位置值不属于任何组（自定义现场描述）|
| `group_mismatch` | 位置值属于该缺陷**不归属**的组（如缩水选了充填序）|
| `over_stage` | 位置值段号超出本轮段数 |

⇒ 诊断挂进 `feedback['defect_selection']['position_issues']` ⇒ 随决策级留痕可见；
**不拒绝提交** —— 让「有多少反馈用了契约外的位置」可观测，供后续挖掘分析。

#### 9.5 两侧定义与一致性

| 端 | 职责 |
|---|---|
| 后端 | 定义组与缺陷映射；提供只读快照接口；提交时按契约校验并落诊断 |
| 前端 | 持有**同构定义**；按缺陷码取组 → **通用实例化**出候选；不硬编码任何组的编码与文案 |

**前端不调契约接口** ⇒ 两侧各持一份定义 ⇒ 一致性由后端测试**解析前端定义文件**并逐项比对
（契约版本 / 缺陷→组映射 / 组前缀 / 上界参数），另断言两侧静态上界相等 ⇒ 一致性不靠人盯。

#### 9.6 契约只读接口

`GET /api/processes/position-contract/` ⇒ 返回契约快照（组定义 + 缺陷映射），
供外部核对与后续接入用；**前端本轮不调**。

---

### 十、相关文件

| 关注点 | 位置 |
|---|---|
| 端点 | `backend/process/views/processes.py::AlgorithmsOptimizeView` |
| 位置契约（定义源） | `backend/process/services/optimize_chain/position_contract.py` |
| 位置契约（前端同构定义） | `frontend/src/constants/defect-const.ts` |
| 位置契约（只读接口） | `backend/process/views/processes.py::PositionContractView` → `GET /api/processes/position-contract/` |
| 入参 schema | `backend/process/schemas/optimization.py::ProcessOptimizeFromConditionSchema` |
| 工艺参数契约 | `backend/process/schemas/parameter.py::ProcessParameterSchema` |
| 编排与落库 | `backend/process/services/parameter_optimize.py::optimize_from_condition` |
| 未决口径 | `docs/open-questions.md`（含本文标记的 C1 / C2）|
| 初始化同族端点 | `backend/process/services/parameter_initialize.py::ParameterInitializeService` |
| parameter 展开出口 | `backend/extensions/models.py::BaseModel.to_dict`（ORM 镜像；FK 输出 `{name}_id`）|
| 数据模型 | `backend/process/models/parameter.py::ProcessParameter` |
| 前端形态翻译 | `frontend/src/views/process/optimization/components/parameterTransform.ts::parameterToFlat`（入参方向）| `frontend/src/views/process/optimization/components/parameterTransform.ts::parameterFromFlat`（响应方向）|

---

## 调机轮次的数据模型与因果链

> 记录「一轮调机」在库里由什么构成、这些东西什么时候写、彼此的因果关系。
> 口径来源：2026-11-19 与用户的逐轮核对（已拍板，见「决策记录」）。
> 涉及文件：`backend/process/services/parameter_optimize.py`（主）、
> `backend/process/services/tuning.py`、`backend/process/services/condition.py`、
> `backend/process/models/tuning_record.py`、`backend/process/models/recommendation.py`。

### 一句话模型

```
P_N  =  P_{N-1}(base)  +  R(算法推理)
         ↑                      ↓
      R 挂在 P_{N-1} 上      照 R 调 ⇒ P_N

P_N + feedback(P_N)  ⇒  判定 R  ⇒  R.is_adopted   （= P_{N-1} 的建议是否被采纳）
P_N 自己的 R_N       ⇒  由 P_{N+1} 的 feedback 判定 ⇒ P_N 的 adopted
```

⇒ **P_N 同时有两个身份**：它是「P_{N-1} 推理出来的**结果**」，也是「**下一轮**的 base」。
**base 指的是上一轮**（P_{N-1} 是 P_N 的 base）。

### 一轮 P_N 身上挂着什么

| 对象 | 内容 | 写入者 | 写入时机 |
|---|---|---|---|
| `ProcessParameter` P_N | 本轮参数（建它时**同批建 pending TuningRecord**，两者 1:1） | `_create_new_round` | 第 N-1 轮反馈时（与 R 同批） |
| `TuningRecord` | P_N 的试模反馈：缺陷 + 试模评价 | `_record_tuning_round` | 第 N 轮反馈时 |
| `Recommendation` | **针对 P_N 的建议** R_N（照它调 ⇒ P_{N+1}） | `_record_tuning_round`（与 TuningRecord 同锚点） | 第 N-1 轮反馈时（与 P_N 同批） |
| `Recommendation.is_adopted` | R_N 有没有被采纳 | `_settle_recommendation_adoption`（结算父轮那条） | **第 N+1 轮**反馈时 |

⇒ **一轮记录不是同一时刻齐的**：
- 第 N 轮反馈时：P_N + TuningRecord 齐了，但 P_N 的 `is_adopted` 还是默认 `True`（还没人验证）
- 第 N+1 轮反馈时：P_N 的 `is_adopted` 才有真值

⇒ 末轮没有下一轮 ⇒ 永远停在「待验证」⇒ **末轮不显示建议**（末轮产品合格了，本来就不需要建议）。

### Recommendation 的锚点：挂在「被建议的那个参数」上

`Recommendation.process_parameter` 指向**被建议的那个参数**，不是产出它的那一轮。

```
P1 ──算法给建议 R1（50→60）──> P2 ──算法给建议 R2──> P3
```
⇒ R1 针对 P1 ⇒ 挂 **P1**；R2 针对 P2 ⇒ 挂 **P2**。

**为什么这样挂**：语义自洽 ——「P_N 是否被采纳」= 查 P_N 自己的 Recommendation；
采纳状态由**下一轮 feedback** 决定（那时才知道照建议调出来的参数好不好用）⇒ 新建时只置默认 `True`。

**落库实现：一次提交分三段，每段一个锚点**

| 段 | 函数 | 锚点 | 做什么 |
|---|---|---|---|
| 1 | `_settle_recommendation_adoption` | **父轮** P_{N-1} | 结算那条建议的采纳状态：`tuning_result == 'ineffective'` 时查 `process_parameter_id=parent_param.parent_param_id`；`parent_param_id` 为空（第 1 轮无父）⇒ 无可结算 |
| 2 | `_record_tuning_round` | **本轮** P_N | 记录这一轮：参数同步（用户改过的字段）+ TuningRecord（用户反馈）+ Recommendation（算法推荐，`process_parameter=parent_param`） |
| 3 | `_create_new_round` | **下一轮** P_{N+1} | 建 ProcessParameter + 它的 pending TuningRecord（同批，1:1） |

⇒ 三段的动作互不重叠，各自落在**不同轮次**的参数上 ⇒ 拆成三个方法；
第 2 段的三个动作落在**同一个锚点**（P_N）⇒ 合在一个方法里。
- `build_recommendation_suggestion` ⇒ `applied_values=None`
  （落地值在「按建议调整后的那一轮」上，被建议轮的记录里没有；跨轮取会多一次查询
  ⇒ 历史轮次的 `applied_value` 不填，前端按「有则用」处理）
- 回显查询代码**不用改**（按 parameter 关联查 ⇒ 挂哪显示在哪；
  同一 parameter 挂多条时按 created_at 升序覆盖 ⇒ **只取最新一条**）

### is_adopted 的判定口径

**「不采纳」目前只等于「变差」。**

只在 `tuning_result == 'ineffective'` 时置 `False`；
`unchanged`（无变化）、`effective`（改善）、`qualified`（合格）**都保持 `True`**。

理由：`is_adopted` 本义是「**采纳**」（用户照建议改了并采用了），不是「有改善」——
改了没变差也算采纳。所以第 N-1 轮的建议被判「不采纳」的唯一条件是：**照它调出来的 P_N 变差了**。

映射表：`process/services/tuning.py` 的 `TUNING_RESULT_MAP`（唯一真相源）。

### ProcessParameter 的双重身份

1. **工艺参数调整的 base** —— 下一轮的建议都相对它计算；
2. **feedback 的载体** —— TuningRecord 与 ProcessParameter 关联，用户提交的缺陷反馈与
   试模评价落在「这个 parameter」对应的 tuning_record 上。

⇒ base parameter 的同步、feedback 的落库、算法推荐的挂载是**同一件事的三面**
（都落在当前活动轮这一个锚点上）⇒ 合并为单一方法 `_record_tuning_round`
（同一次事务内写 ProcessParameter 字段、它的 TuningRecord、它的 Recommendation）。

**parameter 同步口径**：基于库中原值（`changed_fields` 为空）⇒ 不动；
用户在界面改了字段 ⇒ 同步到库，保证 DB 与用户实际在用的参数一致
（只写真正变化的字段；`tuning-feedback` 不写 ProcessParameter）。

**⚠️ 合并坑（已踩）**：`_record_tuning_round` 里 parameter 段与 tuning_record 段
**互不阻断** —— 用户没改字段是最常见路径，若 parameter 段用 `return` 早退
⇒ 整轮 feedback（缺陷 + 评价 + 训练样本）全部丢失。

**tuning_record 落库口径**：缺陷与效果标签写到**本 parameter 自己**的 TuningRecord
（不写到父轮）：界面上的「第 N 轮」= 参数(N) + 反馈(N)，反馈属于该轮参数自身的试模结果。
记录不存在 ⇒ 补建（业务层保证 1:1，此处兜底）。

### 已知边界

**① 新旧数据混存**：老数据的 Recommendation 挂在产出轮（老口径），新数据挂在被建议轮
⇒ 同一棵树里某轮可能挂两条建议（回显按 parameter 关联后按 created_at 升序覆盖 ⇒ **只显示最新那条**，旧的被盖掉）。
如需统一要写迁移，不在本次范围。

**② 归档轮次不写回参数**：父轮已有评价时，它的参数是「当时实际用的工艺」这一历史事实，
写回会改写归档 ⇒ 跳过（只记 warning）。不影响子轮次（基线已按用户改值覆盖）。

**③ `is_adopted` 与 TuningRecord 不同时刻齐**：见上文「一轮记录不是同一时刻齐的」。

### 决策记录（已拍板）

| # | 决策 | 结论 |
|---|---|---|
| 1 | Recommendation 锚点 | **被建议轮**（用户口径：「我们并无法确定这一轮的 parameter 是否被采纳」⇒ 要能查自己身上那条） |
| 2 | 末轮无建议 | **接受**（用户口径：「末轮如果产品合格了，本身就是不需要建议了」） |
| 3 | `is_adopted` 的「不采纳」 | **只等于 ineffective**（unchanged 也算采纳） |
| 4 | 历史回显的 `applied_value` | **不填**（跨轮取值不值那个查询成本） |
| 5 | `_record_tuning_round` 的早退 | parameter 段**不得** early return（会丢整轮 feedback 与推荐） |
| 6 | 落库函数的划分粒度 | **按锚点分三段**（结算父轮 / 记录本轮 / 建下一轮），不按「操作对象相同」合并 |

### ⚠️ 一条已推翻的错误结论（勿再沿用）

**「现状的 `is_adopted` 差一轮」是错的**（2026-11-18 提出，2026-11-19 已推翻）。

两种锚点下 `is_adopted` 的**判定对象与判定时点完全等价**：
都是「第 N 轮反馈时，确定影响 P_N 的那条建议」。
差别只在**回显归属轮次**与 `applied_value` 的取值来源。

### 相关记忆

- 调机轮次的参数-反馈配对语义与落库位置约定
- 上一轮工艺效果评价（tuning_result）的粒度与落库口径
- 合格态不是流程闸门：service 层不预判合格，交由算法空跑

---

## 调机效果度量口径

> 记录「调机建议到底有多大用」这类**效果度量**的现行口径。
> **口径的唯一真相源是代码**：`backend/analytic/services/effect_metrics.py`
> （采集与判定全在该文件，本节是它的文档镜像）。
> 接口：`GET /api/analytic/effect-metrics/?days=30`（`days` 夹到 1~365，非法值回落 30）。
> 前端消费：`frontend/src/views/dashboard/components/EffectMetricsPanel.vue`（dashboard 效果看板面板）。

### 一、口径总表

| 指标 | 字段 | 判定 | 分母 |
|---|---|---|---|
| 未变差率 | `adoption.not_worse_rate` | 子轮结果**不是** `worse` 的轮数 | **已评价轮**（`pending` 与缺记录不进分母） |
| 实际落地率 | `adoption.actual_landed_rate` | 建议参数出现在子轮 `adjustments.changes[].param` 的条数 | **建议条** |
| 平均收敛轮次 | `convergence.avg_rounds_to_qualified` | 从链首走到 `qualified` 的轮数（沿 `parent_param` 回溯） | 合格轮 |
| 缺陷分布 | `defects[]` | 试模反馈的 `keyword_name` 条数（TOP 20） | — |
| 规则来源分布 | `rule_sources[]` | 命中规则的来源类型分组 | 建议总条数（用于算命中率） |
| **挖掘规则有效性** | `mining_effectiveness` | 见 [mining.md](mining.md) §3.5 | 已评价轮 |

【注意】前两个口径**分母不同**（轮级 vs 建议条级）⇒ 不可互相换算、不可混用。

### 二、「下一轮」怎么认（归因方向）

建议挂在第 N 轮（`Recommendation.process_parameter`），它的效果体现在**子轮**
（`ProcessParameter.parent_param = 第 N 轮`）上 ⇒ 归因必须顺着 `parent_param` 链**往下**找，
**不能拿建议轮自己的 `TuningRecord`**。

调机树**有分支**（父未必是上一模）⇒ 一轮可能有多个子轮 ⇒ 取 `seq_idx` 最小（最早的那一模）。

### 三、「变差」怎么认（**不是** `is_adopted`）

| 口径 | 判据 |
|---|---|
| **变差** | `TuningRecord.result == 'worse'`（落库口径；前端枚举 `ineffective` 经 `TUNING_RESULT_MAP` 映射而来） |
| **未变差** | 子轮结果**不是** `worse`（含 `improved` / `unchanged` / `qualified` / `unqualified`） |
| **已评价** | 子轮有记录且结果**不是** `pending`（还没试模） |

【注意】**不要把「未变差率」叫「采纳率」**：`Recommendation.is_adopted` 是**训练标签**
（只在 `ineffective` 时置 `False`，见上文「is_adopted 的判定口径」），
语义与「用户采纳了」不是一回事 ⇒ 叫「采纳率」会误导。

### 四、「实际落地」怎么认

子轮 `TuningRecord.adjustments` 是「OLD vs NEW diff」⇒ 它反映的是**人改了什么**；
`Recommendation.recommendations` 反映的是**系统建议了什么**
⇒ 两者取**参数名交集**才是「建议被落地了」。

### 五、无样本一律给 `null`（不是 0）

所有比率在**无样本时返回 `null`**（不是 `0.0`）—— `0%` 会被读成「最差」，那是**假信息**。
前端一律显示「—」（`formatPercent` 的占位符）。

### 六、历史数据的边界

Q12 之前落库的 `matched_rules` **没有** `rule_source` 键 ⇒ 那些轮次归「未标注来源」
⇒ **不猜、不回填**。⇒「挖掘规则参与轮次」的样本从 Q12 上线后才开始积累，
早期数据只会落在「未参与」一侧（详见 [mining.md](mining.md) §3.5）。
