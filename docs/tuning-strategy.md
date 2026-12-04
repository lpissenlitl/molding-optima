# 调机策略与分层口径 · 实时文档

> 本文是**调机策略模块的唯一实时文档**：L1–L4 四层的职责铁律、L2 阶段化策略的现行口径、
> 合格态调机的边界。
>
> 章节：
>
> - **分层铁律** —— 四层的职责边界、异常归属、判定唯一性、守卫归属判据
> - **L2 阶段化策略口径** —— 规则/策略/阶段三概念的区分、阶段表、场景清单、口径声明与求解
> - **合格态调机边界** —— 合格态的定位、分层落点、预留项
>
> **代码与本文冲突时以代码为准**，并回头修正本文。
>
> 历史文档（已落地的一次性计划、诊断报告、批次设计稿）见 `docs/archive/`。
> 未决口径见 `docs/open-questions.md`。

---

## 一、分层铁律

### 1.1 分层图

```
预处理层  缺陷选取（收敛成 1 条）+ 三维上下文契约校验
   ↓
[守卫]    基线准入校验（推理前）：设定值类越限（设备红线）
         ⇒ 命中即 400，不进入 L1-L4（入参就是错的，谈不上「调」）
   ↓
L1 推理   组装上下文 → 调引擎 → 汇总选优 → 规范化（业务名 + 中文文案）
   ↓
[守卫]    fail-fast（引擎无产出）
   ↓
L2 裁决   整理字段取值 → 场景匹配 → 候选准入 → 裁决 → 状态回填
   ↓
L3 应用调整方案   物理换算 → 锚点传导 → 联动调整 → 自检（落不了地 ⇒ 报错）
   ↓
L4 校验   参数合法性 —— 产出超限的判定在此（差值越限 / 位置类超行程 / 工艺窗口 / 锚点自检）
   ↓
出口      量化 + 载荷组装 + 返回
```

各层的代码落位：

| 层 | 落位 |
|---|---|
| 预处理层 | `backend/process/services/parameter_optimize.py` |
| L1 推理 | `backend/process/algorithms/`（`fuzzy/` / `expert/` / `empirical/` / `llm/`） |
| L2 裁决 | `backend/process/services/optimize_chain/decide_adjustment.py` |
| L3 应用 | `backend/process/services/optimize_chain/consistent_params.py` |
| L4 校验 | `backend/process/services/optimize_chain/check_params.py` |
| 底座（口径常量 / 实测读取 / 锚点） | `backend/process/services/optimize_chain/anchors.py` |
| L1 侧缺陷选取 | `backend/process/services/optimize_chain/defect_selection.py` |

**边界写在哪里**：源码里只留「这一层干什么 / 输入从哪来 / 产出到哪去」；
设计约束与口径推理写进本文档，源码不复述（避免同一语义两处展开）。

### 1.2 层间互不影响的可检验定义

**定义**：每层只读上游**已固化的产出**，不回头修改上游的东西；每层对下游只提供**只读输入**。

| 关系 | 结论 |
|---|---|
| 预处理 → L1 | 合规（L1 只读） |
| L1 → L2 | L2 会**就地改** L1 产出的裁决状态（`decision_status` / `decision_reason` 回写）—— 这是**已拍板的设计**（裁决结果随建议落库，保证展示与落地同源） |
| L2 → L3 | 合规（L3 只读 `plan`） |
| L3 → L4 | 合规（L4 只读 `values`） |
| L2 ↔ L3 | 原先的**零落地守卫**同时读 `plan.selection.kept` 与 `integrated.values` ⇒ 唯一的结构性跨层，**已消除**（判定下沉 L3，编排层只读结论） |

### 1.3 异常归属：「谁的问题谁判」

用户主张：

> 「我觉得每一层应该处理自己的异常……而不是应该抛给调用层，因为调用层并不知道会发生什么」

**这个主张成立，但需区分两件事**：

| | 含义 | 谁做 |
|---|---|---|
| **判定** | 「这件事是不是我的问题、我还能不能继续」 | **只有产生该信息的那一层知道** ⇒ 必须在本层判 |
| **呈现** | 「把这个结论变成用户看得懂的东西（错误码 + 文案）」 | 最外层做（service / 出口） |

⇒ 精确表述：**每层处理自己的异常 = 每层不把「自己能不能继续」的判断外包给上游；
「呈现」是出口的职责，不是上游的负担。**

**可操作的规律**：

> **凡是「这一层还能继续往下走」的异常，就在这一层消化（留痕）；
> 凡是「这一层没法继续」的异常，才上抛。**

| 异常 | 归谁 | 处置 |
|---|---|---|
| L3 让位回退 / 锚点冲突 | L3 | 留 `conflicts` / `superseded_fields` / `unresolved` ⇒ L3 内消化 |
| L2 规则没给出可用调整 | L2 | 留 `yielded` / `deferred` ⇒ L2 内消化 |
| L3 判定「有保留项但值无变化」 | L3 | 本层无法继续 ⇒ 出结论，交出口呈现 |
| 上下文结构非法 | 预处理层 | 无法继续 ⇒ 上抛 |
| 引擎不可用 | L1 | 无法继续 ⇒ 上抛（fail-fast） |
| 参数差值越限 / 工艺窗口越界 | L4 | 只报不阻断 ⇒ 进 report |

### 1.4 判定唯一性：同一件事只能有一个判定点

用户口径：

> 「其实拒绝和不拒绝是等价的……如果你在别的地方又做出等价功能，那么整个语义就有冲突」
> 「L4 管理产出后的参数，一旦算法给出的结果出问题，我可以很快去 L4 层定位」

⇒ **架构上等价的**：L4 判「产出是否合规」这一件事 —— **判在哪是分层问题（必须唯一）**；
**拒不拒是严格度策略（可配）**。

⇒ **硬约束**：**同一判据只能有一个判定点**。别处再做一次等价判定 ⇒ 两处结论可能漂移
⇒ 用户定位不到 ⇒ 语义冲突。

### 1.5 守卫的归属判据：读「产出数据」还是读「决策结构」

用户原则：

> 「每一层做自己的工作，如果出现参数异常，也是由各自层自己管理，所以不存在外部检查参数这种情况」

⇒ 可操作的判据：

| 守卫读什么 | 是否跨层 | 归属 |
|---|---|---|
| 只读上游的**产出数据**（`values` / `params` / 基线数值） | 否 | 可留在编排层（横切守卫） |
| 读上游的**决策结构**（`plan.selection` / `decision` / `kept` / `yielded`） | 是 | 应下沉到该层内部 |

**但还要加一条**：若**这个约束会反过来改变本轮方案**，它就不是「检查」而是「**约束**」，
必须与产生方案的那一层在一起。

⇒ **约束在哪求解**与**校验在哪判定**是两件事 ⇒ **约束进 L3、校验进 L4**。

| | 是什么 | 归属 |
|---|---|---|
| **约束** | 求解时就知道会不会超限 ⇒ 主动选一个不超限的方案 | **L3**（求解过程的一部分） |
| **校验** | 事后判定产出是否合规 | **L4**（唯一归属） |

**基线超限 vs 产出超限**（两件事）：

| | 判据 | 落点 | 动作 |
|---|---|---|---|
| **基线超限**（仅设定值类） | 入参本身超 ⇒ 入参是错的 | **预处理层** | **400 拒绝**，不进入 L1-L4 |
| **产出超限** | L1-L4 算出来的值超 | **L4** | 判定 + 报告（阻断与否见 `docs/open-questions.md`） |

**位置类超行程全部归 L4**，不按「基线超 = 入参错」处理 ——
实测 `MEL` / `IL0` / `ML0` 真实值 122~758 vs 行程 200 ⇒ **多数工况的基线位置本来就超行程**
⇒ 挪进预处理层会大面积误拒。

### 1.6 各层边界速查

**L2（裁决）的边界** —— 只做规则筛选，**不碰参数**：

| 判据 | 归哪层 | 理由 |
|---|---|---|
| 「这个字段本机有没有值」 | 不在 L2 判 | L2 不读参数集 |
| 「这是不是工艺量」 | 候选准入（L2 之前） | 命名契约：静态字段字典 ⇒ 非工艺量不进候选，不靠下游兜底 |
| 「让位对象当前有没有值」 | 不在 L2 判 | L2 不预判「改了会不会白改」 |
| 「改成多少」（`MEL` 标 → 计量位置的物理换算） | **L3** | L2 只带出「MEL 目标值 + 口径」 |

**MEL 的翻译顺序**（歧义消解归 L2）：

算法返回的 `param` 是**算法命名空间**（`IV0` / `BT1`），必须先译回**业务字段名**
（`inj_spd_1` / `brl_temp_1`）才能当候选；**裁决定在 MEL 翻译之前** ⇒ 否则只看得到
「调计量位置」，看不见 MEL 的意图，规则无处安放；⇒ L2 裁的是「**MEL 这条建议要不要用**」，
**翻成计量位置是 L3 的事**。

**L3（应用）的边界**：

- 「改成多少」在 L3 算 —— L2 只给「调哪个 + 什么口径」⇒ `MEL` 这类派生量的物理换算
  （标 → 计量位置）在这里做，它手上有旧值（`previous`）⇒ 换算得出。
- L3 放在出口之前 ⇒ **落库值与响应值同源**（响应体就是这份 dict）。

**L4（校验）的边界** —— 规范化 → 判定 → 处置：

- **规范化在这一步**（按统一 2 位小数量化）⇒ 落库 / 响应 / 校验判据同源；
  规范化**不改物理量** ⇒ L3 的目标值与最终落库值一致。
- **产出是否超限只在「判定」这一步判** —— 判据集 = 规范化后的**最终产出**
  （落库 / 响应的同一份值）⇒「基线本来就超」与「本轮推过头」都体现在这份值上，**无需分开判**。
- 参照系（机台实测注射行程）由**设备**给 ⇒ **缺行程即不判**（缺数据不等于参数不合理）。
- 建议文案里的推荐值取算法原始推荐值，而落地值取**量化后的最终值** ⇒ 两者通常只差浮点噪声。

**出口的边界**：

- 位置类超行程 = 产出不可落地 ⇒ 检出即**拒绝本轮优化**（不回退旧值、不剔建议）：
  这个产品在这台机上做不出来 ⇒ 用户改不了 ⇒ 出路只有换机。
- 出口只**组装载荷 + 返回**（判结论与拒不拒都在 L4）。

---

## 二、L2 阶段化策略口径

### 2.1 三个概念

| 概念 | 回答什么 | 落在哪 | 例子 |
|---|---|---|---|
| **规则 rule** | 「遇到这个现象 ⇒ 调这个量」 | 规则库 | 短射 ⇒ `MEL` 加 2 |
| **策略 strategy** | 「**这一轮**允许调哪些、按什么次序、调几个、口径多少」 | `ScenarioStrategy` | 短射场景 ⇒ 只准动充填量、一次一个、按重量比例算行程 |
| **阶段 stage** | 「这个现象属于哪一段、这段在定什么」 | 阶段表 | 注射 → 保压 → 外观 |

> 一句话：**规则说「短射就加胶量」，策略说「这轮只准动充填量、一次一个、按比例算」，
> 阶段说「短射是充填量的问题、缩水是尺寸的问题」。**

**清单叫「场景清单」，元素叫「策略」** —— `SCENARIO_STRATEGIES` 是候选集合
（场景清单），从里面选中的那一条叫「策略」（`ScenarioStrategy`）。
两者不是同一层次的东西：**场景是集合，策略是元素**。

**决策必有结果** —— 场景清单末位是兜底场景（`default_one_adjust`，空条件 ⇒ 恒命中）
⇒ **每轮都有一条策略被采纳**。决策产出两份：**采纳的**（`scenario_reason` = 为什么选它）
与**落选的**（`decision_notes` = 场景码 ⇒ 原因，回答为什么没选那些）。

**落选说明的出口**（2026-11-30 接通）—— 决策的**另一半**也要能被看见：

| 环节 | 落点 | 说明 |
|---|---|---|
| 产出 | `AdjustmentScheme.decision_notes` | 守卫拦下的场景（场景码 ⇒ 原因）|
| 进载荷 | `suggestion.decision_notes`（`List[str]`）| `parameter_optimize.py::_build_suggestion_payload` ⇒ **两个早退分支也带**（引擎零产出时它是唯一能解释「这一轮为什么这么调」的信息）|
| 落库 | `Recommendation.decision_notes`（migration `0022`）| 随建议落库 ⇒ **历史轮次回显也有**（`build_recommendation_suggestion` 带出）|
| 前端展示 | `PreviousSuggestion.vue` → 「未适用的其它方案」 | 汇总行下方 ⇒ 回答「为什么没走那条路」（当轮 + 历史轮均可见）|

**三条边界**（不是缺陷，是口径）：

- **只在场景被守卫拦下时非空** —— 条件不匹配**不算落选**（那是正常的优先级顺序）；
- **引擎零产出且 L2 零保留项 ⇒ 整轮 fail-fast** ⇒ 没有载荷可挂 ⇒ 落选说明随整轮一起不存在；
- **来源类型不留域外值** —— 引擎没出声但有建议 ⇒ 记「调机策略」（`strategy`）⇒ **不再产生 `'none'`**（存量 `'none'` 在回显时归一为 `'strategy'`：引擎没出声 ⇒ 建议只可能来自场景自带候选）。

**阶段是业务概念模型，不作旋钮归属或调机动作的判据** —— 它表达各段在定什么：
注射段定充填量、保压段定尺寸、外观段定表面质量。旋钮与方向由规则库和 L2 场景层
按缺陷码独立识别；阶段表只用于多缺陷反馈时的选取次序。

**改名后「阶段 ≠ 工艺组」这个说法不再成立** —— 阶段码（`injection` / `packing` /
`appearance`）与参数分组名（`filling` / `holding`）已分属两套命名。概念上仍要区分：
阶段讲的是**要解决的问题**，参数分组讲的是**旋钮的归属**。

### 2.2 阶段按「要解决的问题」划分，不按「工艺组」划分

业务口径：「先把产品打到差不多（注射行程）→ 再补缩（保压）→ 最后针对性处理外观缺陷」。

**「注射行程」「保压」是手段，「定充填量」「定尺寸」「定表面」才是阶段**。

各段现象互不重叠，一个缺陷码只属一段。

**注射段容纳充填量的两侧** —— 充填量 = 注射行程定的初始量 + 保压补进去的量：
充填不足 ⇒ 短射；充填过量 ⇒ 型腔压力超出模具强度 ⇒ 薄弱处溢料 ⇒ 飞边。

**注射段的终点 = 充填到「需要保压补缩」的状态** —— 体积收缩必然，
但**可见缩痕不一定**（取决于浇口冻结前有没有有效压力把料补进去）；
若充填就能打好、不需要保压，那保压段可以跳过（阶段序是排序，不是闸门）。

**一条总账，两笔分账** —— 产品重量是**总账**（合格 = 100%）：
注射段打到 ~98%（份额按材料收缩率算，**不是常数**），保压段补满剩余。
⇒ 重量只判方向（不足 / 超过），段归属只看缺陷码；「同一段内的哪一次」
要靠不带二段的充填件重量才分得出（系统无此观测）。

### 2.3 阶段表（现状）

阶段表落位：`backend/process/services/optimize_chain/stage_table.py`
（`STAGE_ORDER` / `DEFECT_STAGE_MAP`）。

| 阶段码 | 阶段 | 这段在定什么 | 归属缺陷码 |
|---|---|---|---|
| `injection` | 注射段 | 充填量 | `SHORTSHOT`（不足）、`FLASH`（过量） |
| `packing` | 保压段 | 尺寸 | `SHRINKAGE` `UNDERSIZE` `OVERSIZE` `WARPING` |
| `appearance` | 外观段 | 表面质量 | `WATERRIPPLE` `GASVEINS` `TOPWHITE` `HARDDEMOLDING` `ABERRATION` `WELDLINE` `AIRTRAP` `MATERIALFLOWER` `BURN` `GATEMARK` `SHADING` |
| `unknown` | 未知缺陷码兜底 | — | 排所有已知阶段之后 |

三段的划分依据：**注射段定充填量的两侧**（短射 = 不足，飞边 = 过量）；
**保压段定尺寸**（缩水 / 偏小 = 不足，偏大 = 过量，翘曲 = 收缩与冷却不均）；
**外观段定表面质量**（表面、模具与熔体侧的现象）。

**未知缺陷码不臆造归属** —— 归 `unknown` 排末位，既不塞进已知阶段，也不丢。

### 2.4 阶段表只在缺陷选取侧用

阶段表（`DEFECT_STAGE_MAP` + `STAGE_ORDER`）放在 `optimize_chain/stage_table.py` 里，
**只有缺陷选取在读它**（**按需导入**，不做转发层）：

| 落点 | 职责 | 用阶段表做什么 |
|---|---|---|
| `optimize_chain/stage_table.py` | 阶段表本身（缺陷码→阶段映射、阶段推进顺序） | —— |
| `optimize_chain/defect_selection.py`（**L1 侧**） | 选哪个缺陷去推理 | **排** —— `StagePriorityDefectStrategy` 按阶段优先级重排后取第一个 |

第 2 层（`optimize_chain/decide_adjustment.py`）**不读阶段** —— 场景条件直接写缺陷码
（如 `{'field': 'defect_code', 'operator': 'in_set', 'value': ('SHORTSHOT',)}`）
⇒ 结构上不可能出现「选出 A 阶段的缺陷却命中 B 阶段的策略」。

**段序只表达推进顺序，不表达缺陷紧急度** —— 组合归因（如缩水与飞边同时出现 ⇒
优先查模）不属阶段模型，由调机策略侧按缺陷码组合识别。

**L2 不重选缺陷**：L2 的输入是「规则」+「已确定的缺陷信息」——
缺陷在进入 L2 之前就已确定，L2 **不做选取、不做重排**，只拿确定的缺陷信息去匹配策略、裁决方向。

⇒ L2 做的只有两件：**命中哪条策略 → 调什么 / 按什么次序 / 调几个**。

### 2.5 场景清单（现状）

落位：`decide_adjustment.py::SCENARIO_STRATEGIES`（**第 2 层的规则来源，也是唯一存放处**：
改一条经验 = 改这个文件）。

**通用约定**：

- 一条 `ScenarioStrategy` = **一套完整的经验组合** ⇒ **命中即整条采用，不合并**多条
  （合并语义会随条数增加而含糊）。
- **命中顺序 = `priority` 升序，取第一条命中** ⇒ 具体场景排前面、兜底场景排最后。
- **条件按「本轮实际处理的缺陷」判定** —— service 预处理层已把 feedback **收敛**成只剩
  本轮处理的那条 ⇒ 字段取值表里 `defect_code` 是**单值** ⇒ 条件用 `in_set`。
- **名额（`max_items`）是场景级参数**：不写 = **1**（安全默认，与「一轮只指定一个调机对象」同向）；显式写 `None` = 不限（**需明写**）。
- **两类「不可调」不是一回事**：`allowed_params`（白名单）= **场景范围**
  「这个场景该动哪些旋钮」—— **不写 = 范围由旋钮链派生**（链为空 = 不限制）；
  `blocked_params`（禁入清单）= **全局禁入**
  「任何场景都不该动的旋钮」，独立生效。
- **旋钮链 = 唯一的次序来源**：`knob_chain` 声明这个场景**按什么次序调**；
  链上每个旋钮可带**饱和判据**（判据可插拔 ⇒「到顶」的具体算法是口径，不写死在框架里）。
- 条件可引用的字段名 = **字段取值表的键或路径**（如 `defect_code` /
  `observation.actual_product_weight`）⇒ **不写死在代码里**；引用了不存在的路径 ⇒ 不命中，
  不静默通过。

**禁入清单**（`GLOBAL_BLOCKED_PARAMS`）：当前**为空**（`()`）—— 没有任何字段被全局禁入。

**清单现状**：

| 优先级 | 场景码 | 命中条件 | 准入范围（白名单 / 旋钮链派生） | 口径 |
|---|---|---|---|---|
| 4 | `qualified_cycle_time` | `history.tuning_result` 精确等于 `qualified` **且** 实测周期超出目标周期（`observation.cycle_time` > `mold.target_cycle_time`，**两原料直接比较**）**且** 有制品壁厚（物理基准） | `cool_t` | `cool_time_step_down`（作用于 `cool_t`，带物理下界钳制） |
| 5 | `qualified_efficiency` | `history.tuning_result` 精确等于 `qualified` | `inj_pres_1` | `step_down` |
| 10 | `filling_first` | `defect_code` ∈ {`SHORTSHOT`} 且 `observation.actual_product_weight` < `mold.total_product_weight` | `met_end_pos` `vps_pos` `inj_spd_1` | `fill_ratio`（作用于 `met_end_pos`） |
| 15 | `filling_stage_first` | `defect_code` ∈ {`SHORTSHOT`} | 22 项（见源码） | 无 |
| 20 | `shrinking_first` | `defect_code` ∈ {`SHRINKAGE` `UNDERSIZE` `OVERSIZE` `WARPING`} **且**保压已开启 | `hold_pres_1` `hold_t_1` | 无 |
| 22 | `holding_enable_first` | `defect_code` ∈ {`SHRINKAGE` `UNDERSIZE` `OVERSIZE` `WARPING`} **且**保压未开启 **且**本轮算得出保压时间计划 | `hold_t_1`（自带候选） | `holding_enable`（作用于 `hold_t_1..N`） |
| 30 | `flash_first` | `defect_code` ∈ {`FLASH`} | `hold_pres_1` `met_end_pos` | 无 |
| 40 | `burn_first` | `defect_code` ∈ {`BURN`} | `BT` `met_back_pres_1` `pst_met_decomp_dist` `met_rot_spd_1` `hold_pres_1` | `BT` → `brl_temp_group` |
| 50 | `gasveins_first` | `defect_code` ∈ {`GASVEINS`} | `met_back_pres_1` `hold_pres_1` `hold_t_1` | 无 |
| 60 | `weldline_first` | `defect_code` ∈ {`WELDLINE`} | 旋钮链派生（10 项） | `BT` → `brl_temp_group` |
| 61 | `airtrap_first` | `defect_code` ∈ {`AIRTRAP`} | 旋钮链派生（12 项） | `BT` → `brl_temp_group` |
| 62 | `topwhite_first` | `defect_code` ∈ {`TOPWHITE`} | 旋钮链派生（8 项） | `BT` → `brl_temp_group` |
| 63 | `materialflower_first` | `defect_code` ∈ {`MATERIALFLOWER`} | 旋钮链派生（8 项） | `BT` → `brl_temp_group` |
| 64 | `harddemolding_first` | `defect_code` ∈ {`HARDDEMOLDING`} | 旋钮链派生（8 项） | `BT` → `brl_temp_group` |
| 65 | `aberration_first` | `defect_code` ∈ {`ABERRATION`} | 旋钮链派生（7 项） | `BT` → `brl_temp_group` |
| 66 | `waterripple_first` | `defect_code` ∈ {`WATERRIPPLE`} | 旋钮链派生（9 项） | `BT` → `brl_temp_group` |
| 67 | `gatemark_first` | `defect_code` ∈ {`GATEMARK`} | 旋钮链派生（3 项） | 无 |
| 68 | `shading_first` | `defect_code` ∈ {`SHADING`} | 旋钮链派生（4 项） | 无 |
| 100 | `default_one_adjust` | 无条件（恒命中） | 不限制 | 无 |

**各场景的旋钮链次序见源码** `decide_adjustment.py::SCENARIO_STRATEGIES`（唯一真相源）；
「旋钮链派生」= 该场景**未写白名单** ⇒ 准入范围 = 链上旋钮（范围与次序同源，不必写两遍）。

**旋钮链顺序 = 调整次序**（排序键：场景旋钮链 → 字段级优先级 → 原序）。

**`filling_first` 与 `filling_stage_first` 的分工**：

- `filling_first` 依赖「实测重量 < 目标重量」⇒ 缺实测重量 ⇒ 引用不到 ⇒ 不命中。
- 缺重量时短射轮次会落进**兜底场景**，而兜底**没有旋钮链** ⇒ 次序完全继承 L1 的输出序
  ⇒ 料筒温度等**间接旋钮**可能排到首位而上位。
- `filling_stage_first` 正是补这个缺口的场景：**不依赖重量数据**，也不依赖阶段表
  （条件直接写缺陷码 ——「短射」⇒ 充填量优先）⇒ 条件只一条。
- `priority=15` 排在 `filling_first`(10) 之后 ⇒ **有重量数据时仍走 `filling_first`**
  （按重量比例解算行程），本条只在拿不到重量口径时接管 ⇒ 两个场景互不覆盖。

**条件求值为短路** ⇒ 缺陷在前、重量在后 ⇒ 非短射轮次在第 1 个条件就不成立 ⇒ 根本不取重量。

**差值型判据不落表** —— 「实测 < 目标」用 `value_field` 现比两个原料
⇒ 差值只为这条判据服务 ⇒ 落表就成了通用字段，会被别的场景误引用。

**「先修模」类前提写进 `reason`，不写成条件** —— 写了就等于该场景永不命中
（例：`flash_first` 的「不带二段的充填件本身就飞边 ⇒ 属模具问题」，
`burn_first` 的「排气不良 ⇒ 应先修模/清模」）⇒ 该判据目前系统里没有信号。

**规则原料**（`U-07` / `SK-01` / `FL-01` / `FL-02` / `BN-01` / `U-01` …）见
`backend/process/references/04-defect-adjustment-rules.md`。

> ⚠️ **编号留痕**：**§2.6 编号空缺**（该节已移除）。编号**不重排**，以保持与
> `optimize.md` / `open-questions.md` 的交叉引用稳定 —— 同 `optimize.md` 缺口 G7 的处理方式。

### 2.7 口径声明与口径求解

**口径是什么**：把「调哪个旋钮」翻成「这个旋钮的目标值是多少」的**算式**。

| 谁负责 | 什么 |
|---|---|
| **配置**（场景清单） | 「这个场景这个字段用什么口径」= **业务知识**，可增长 |
| **逻辑**（L3 代码） | 口径的**算式**（解释规则的方式固定） |

**现行三个口径**：

| 口径 | 常量 | 求解器 | 适用字段 | 物理含义 | 依赖物理模型 |
|---|---|---|---|---|---|
| `fill_ratio` | `anchors.FILL_RATIO_MODE` | `consistent_params.resolve_fill_target` | `met_end_pos`（熔胶终止位置） | 重量比例 → 注射行程 | 依赖（重量比） |
| `step_down` | `anchors.STEP_DOWN_MODE` | `consistent_params.resolve_step_down` | 任意非派生量（首批 `inj_pres_1`） | **当前设定 × (1 − 步长)** | 不依赖 |
| `holding_enable` | `anchors.HOLDING_ENABLE_MODE` | `consistent_params.resolve_holding_enable` | `hold_t_1..N`（保压时间各段） | **重新推理的保压基线** | 依赖（expert 规则库） |

**三条口径的分工**：`fill_ratio` 是**算出来的**（有物理关系）；`step_down` 是**试探出来的**
（「上一模合格」只说明当前设定够用，**不说明能降到哪** ⇒ 只能小步试探）
⇒ **步长必须实测标定**，初值 5%（`anchors.STEP_DOWN_RATIO`）只是「一次只走一小步」这个原则的表达；
`holding_enable` 是**重新推理出来的**（保压没开时压根没有现值 ⇒ 「现值 + 增量」无从谈起）
⇒ 目标值来自 expert 规则库重算的保压基线（详见 §2.9.4）。

**声明形态**：

- `ScenarioStrategy.target_modes: Mapping[str, str]` —— **字段 → 口径名**
- `AdjustmentScheme.target_modes: Mapping[str, str]` —— **只带保留项的口径**

⇒ 与 `allowed_params` / `knob_chain` / `blocked_params` 同构（场景 → 字段集合/映射）⇒ 无新概念。

**为什么不建口径求解器注册表**：口径**不是字段的固有属性**（同一字段在不同场景口径不同）
⇒ 全局注册表不成立；现在只有两个口径，注册表 = 空架子 ⇒ 按「用不到就不写代码」原则不建。
⇒ L3 走**直接分支**（`build_adjusted_params` 内按字段取口径名 ⇒ 匹配则调对应求解器）。

**通用约定**（待定型）：口径名 → 求解函数；求解函数返回 `Optional[目标值]`；
**解不出 ⇒ `None` ⇒ 回落 L1 绝对值**（保证不退化）。

**L2 / L3 的红线**：

- L2 **不读参数集**（不知道现值 ⇒ 算不出目标值）⇒ 只声明「调哪个 + 什么口径」。
- L2 **不产建议值**。
- L3 不判断「该不该调」（那是 L2）⇒ 只按口径求解目标值。

### 2.8 L2 的输入：字段取值表

落位：`decide_adjustment.py::collect_fields`（第 2 层入口 `build_adjustment_scheme` 的第一步）。

**形态**：**已定结论平铺 + 没拆封的上下文保留一层**。

| 键 | 内容 | 来源 |
|---|---|---|
| `defect_code` | 本轮处理的那**一条**缺陷的码（单值） | `feedback['defect_selection']['selected']` |
| `defect_level` | 该缺陷的档位（与缺陷码同源 ⇒ 一一对应） | 同上 |
| `defect_position` | 该缺陷的位置（**位置组编码** `POS_FILL_n` / `POS_PACK_n`，或用户自定义的现场描述）；**当前只作留痕，不参与场景条件判定**（取值口径见 §2.8.2） | 同上（`selected['position']`） |
| `observation` | 实测观测，**原样交出** | observations 契约 |
| `mold` | 模具上下文，**原样交出** | 调用方传入 |
| `machine` | 机台能力（上限等），**原样交出** | 调用方传入 |
| `current` | 当前参数现值（标量快照） | 调用方传入 |
| `history` | 上轮评价（`tuning_result`）+ 上轮落地参数 | 反馈 + 上轮落地 |
| `history.last_defect` | 上一轮的现象（`keyword_name` / `level` / `position`） | **本轮反馈的缺陷第一条**（算法形态） |
| `history.last_action` | 上一轮的动作（**以参数名为键**的 dict） | diff(`TuningRecord.previous_parameter`, P_N 当前快照) |

**取不到的键根本不存在** ⇒ 条件引用不到 ⇒ 不命中，**不臆造**。

**实测观测与模具上下文原样交出**（取哪几个由条件决定）⇒ 字段名不写死在代码里。

**重量与 L3 同源** —— 判据层现取 `observation` / `mold` 里的两个重量；
L3 解算行程目标走底座 `anchors.read_weights`。

**service 层只交原料、拿结论**（不替决策层派生、不替它裁决）——
派生量（`fill_gap` 差值）**都不落表**。

#### 2.8.1 历史轴两键的形态约束（2026-11-27 拍板）

- `history.last_action` **必须是 dict、不能是 list** —— `_resolve_field` **只走映射、不支持下标**；
  编排层把 diff 结果**转成以参数名为键的 dict**（`tuning.build_last_action` 一个函数完成）；
- `history.last_defect` **取缺陷列表第一条**（与 `tuning.build_adjustments` 里 `defects` 的取法同源，**有先例**）；
- **取数时机（2026-11-27 第 1 步实施时校正）**：
  - `last_defect` 取**本轮反馈的缺陷第一条**，**不是**从库里读 `TuningRecord.defect_feedbacks`
    —— 后者是**本轮落库时**才写入，而 L2 裁决发生在落库**之前** ⇒ 读不到；
  - `last_action` **实时 diff**（`TuningRecord.previous_parameter` vs P_N 当前快照），
    **不是**读 `adjustments['changes']` —— 同样是落库时才结算，裁决时刻取不到；
  - ⇒ 代价：多**一次** `TuningRecord` 查询（**不读 P_{N-1} 那一轮** ⇒ 仍是“零跨轮查询”）。

⚠️ **输入形态已收敛成 context dataclass**（2026-11-27 拍板，**第 1 步已实施**）：
`collect_fields(ctx)` / `build_adjustment_scheme(recommendations, ctx)` ——
落点 `optimize_chain/context.py::AdjustmentContext`（零 ORM 纯 dataclass）。
契约细节见 **§2.8.3**（本节是签名契约的唯一真相源）。

**L2 入口的五步**（`build_adjustment_scheme`，与函数 docstring 一致）：

1. **取字段取值**（`collect_fields`）—— 反馈须含 `defect_selection` 留痕，缺失直接报错；
2. **决策场景策略**（`sorted_scenario_strategies` → `decide_strategy`）—— 按条件命中第一条场景；
3. **收集候选**（`collect_candidates`）—— 收 L1 建议 + 场景自带候选；
4. **裁决**（`judge_candidates`）—— 合候选 → 定保留 / 让位 / 暂缓 / 次序 → 带出目标值与口径；
5. **回填裁决状态**（`_apply_decision_status`）—— 让前端与落库同源。

#### 2.8.2 位置字段的取值形态（2026-12-02 拍板并实施）

| 项 | 口径 |
|---|---|
| **值形态** | **位置组编码** `POS_<组>_<段号>`（例 `POS_FILL_3` = 充填 3 段）；也接受用户手输的**自定义现场描述** |
| **组归属** | **显式业务事实**，由缺陷码决定（`SHORTSHOT` 等 14 码 → `fill`；`SHRINKAGE` / `UNDERSIZE` / `OVERSIZE` → `pack`）|
| **不由阶段表推导** | **缺陷的调机阶段 ≠ 位置坐标系** —— 变形（WARPING）调机阶段属保压段，但位置描述是「翘的方向」（空间语言）⇒ 归 `fill` 组 |
| **段位上界** | 充填序看 `inj_stg`、保压序看 `hold_stg`（**坐标系与上界参数同源**）；静态上界取工艺参数记录表的最大段号 |
| **当前用途** | **只作留痕** —— 不参与场景条件判定（本轮位置不参与 service 层决策）|

⚠️ **组归属错配会静默发生** —— 缺陷码若选了不属于它的组（如缩水选充填序），
场景条件仍能命中（条件只写缺陷码）⇒ 位置**当前不进决策** ⇒ 错配由后端落诊断观测，不在本层拦截。

⇒ 完整的位置契约（组定义 / 候选生成 / 诊断 / 只读接口）见 [`optimize.md`](optimize.md) §九。

#### 2.8.3 裁决输入的签名契约：context dataclass（2026-11-27 拍板，**已实施**）

> **落点**：`optimize_chain/context.py` —— `AdjustmentHistory`（上一轮三件套）＋
> `AdjustmentContext`（L2 完整输入），**零 ORM 的纯 dataclass**、`frozen=True`
> （不 import model / Django ⇒ L2 侧可离线推理、可单测）。

**为什么收敛**：入口原本 3 参 / 4 参，加历史轴原料即撞
`code-structure-standard.md` §4.5「参数 ≤ 5」与 §4.3 第 7 条 ⇒ **不继续加散参**。

**字段**（实际实现）：

| 类型 | 字段 | 内容 |
|---|---|---|
| `AdjustmentHistory` | `advised_params` | 上一轮**实际落地**的参数（退阶的事实来源）|
| | `defect` | 上一轮的**现象**（合格态无缺陷 ⇒ `None`）|
| | `action` | 上一轮的**动作**（参数名 → `{before, after, direction}`）|
| `AdjustmentContext` | `feedback` | 已整理的缺陷反馈（含 `defect_selection` 留痕）|
| | `mold_info` | 模具上下文（`total_product_weight` 等）|
| | `machine_info` | 机台能力（可设定上限等）|
| | `current_params` | 当前参数现值（业务字段名 → 现值）|
| | `holding_plan` | 保压时间计划（各段目标保压时间）—— 「补保压」场景的目标值来源；`None` ⇒ 该场景不适用 |
| | `history` | 上一轮三件套（见上）|

**入口签名**（两个函数都 ≤ 2 参）：

```python
def collect_fields(ctx: AdjustmentContext) -> Dict[str, Any]: ...
def build_adjustment_scheme(
    recommendations: List[Dict[str, Any]],
    ctx: AdjustmentContext,
) -> AdjustmentScheme: ...
```

**编排层取数落点**：`parameter_optimize.py::_load_adjustment_history(parent_param, feedback)`
—— 「上一轮」= **本次提交反馈的那一轮**（第 N 轮）；取不到的部分留空 ⇒
字段取值表里对应的键**根本不存在** ⇒ 条件引用不到 ⇒ 不命中。

**纯推理入口**（`optimize_from_provided`，无父轮）⇒ 历史三件套传空 ⇒ 相关条件不命中。

### 2.9 场景守卫：保压判据与初始化口径

> **2026-11-27 用户拍板** —— 本节是 L2 关于「保压」的现行口径。

#### 2.9.1 「保压未开启」的判据（✅ **已实施** 2026-11-27）

| 项 | 口径 |
|---|---|
| **判据内容** | **各段保压时间 `hold_t_*` 是否为 0** —— 保压靠时间与压力控制，**保压时间为 0 即代表未加保压** |
| **不看什么** | 不看 `hold_pres_*`（压力）、不看 `hold_stg`（段数）；**缺值不当作 0**（见下方取值规则） |
| **归位** | **场景守卫**（与 `anchors.unlandable_params`「落不了地」同构）⇒ **不落字段取值表** |
| **为什么不能拼条件** | 「5 段全为 0」是**合取**，而条件机制表达不了合取（且 `None` 的段取不到 ⇒ 反而在「没配保压」时判不出来）⇒ 必须是一个**专门判定函数** |
| **落点** | ✅ `optimize_chain/guards.py::holding_disabled` ⇒ 挂在 `ScenarioStrategy.guard` 字段上（`shrinking_first` 已挂） |
| **候选处置** | ✅ 同一模块的 `holding_veto` ⇒ 保压未开启时，保压候选（`hold_*`）走裁决层现成的 `yield_criteria` 的 `YIELD_UNLANDABLE` 类让位（「本轮落不了地 ⇒ 让位」）⇒ **兜底场景与部分依赖保压的场景下也不会去调一个没开的保压** |
| **落选说明** | ✅ 守卫拦下的策略进**决策说明**（`AdjustmentScheme.decision_notes` = 「场景码 ⇒ 原因」）⇒ 回答「为什么没选那些」；采纳理由进 `scenario_reason` ⇒ 合成完整决策说明 |

**取值规则（实现时明确的三类）**：

| 各段保压时间的取值 | 判定 | 动作 |
|---|---|---|
| 有段 > 0 | 保压已开启 | 放行 |
| 有段 = 0 且无段 > 0 | 保压未开启 | **拦下**（本场景不适用 ⇒ 跳到下一条场景） |
| 各段都没值 | 无从判「未开启」 | **放行**（缺值不构成「未加保压」的证据） |

⇒ **红线不破**：守卫在代码里、不在表里 ⇒ 不撞「派生量不进表」；
⇒ **失败原因进 INFO 日志**（旁路输出 —— 诊断信息不进业务数据流）。

#### 2.9.2 初始化默认不带保压

| 项 | 口径 |
|---|---|
| **默认** | **默认调机逻辑 = 初始工艺参数不加保压** |
| **为什么** | 用户保证不了当前工艺「没什么大问题」⇒ **为了科学、安全就不加保压**；加保压是**额外需求**（为了用更少调机次数打出合格产品） |
| **入参** | **给入参可选择是否带保压**（默认不带）—— ✅ **落点：`process_set.with_holding`**（可选键，缺省不带 ⇒ 前端不传即默认行为；**API 侧已在 `ProcessSetSchema` 登记** ⇒ 显式传 `true` 才带保压） |
| **口径细化** | 「不带保压」= **不产保压时间**（`hold_t_*` 显式写 0）⇒ **保压压力 / 速度照常产出**（将来开保压只需给时间）；「是否开启」的判据仍**只看保压时间**（§2.9.1） |
| **未来自动化** | 若真有判据（如「本次调优基于历史合格工艺参数」）⇒ 初始化加上保压是安全的 ⇒ 再补自动化 |
| **落地要求** | 初始化不带保压时 **`hold_t_*` 必须显式写 0**（不是「没有值」）⇒ §2.9.1 的判据天然成立，无需特判 |
| **落点** | ✅ `algorithms/expert/process_set.py`（字段登记 + 默认值 `False`）+ `algorithms/expert/algorithm_engine.py`（保压时间推导前置开关） |
| **验收** | `pytest -q` 全仓 **326 passed**；`verify_hold_time_smoke` **20/0**（新增场景 D：默认各段 0 + 压力照常）；`verify_hold_velo_smoke` **21/0**；`test_holding_switch_api` **5/0**（API 边界三态：传 true / 传 false / 不传） |

⇒ 与旧版一致（旧版 `SHRINKAGE` 且 `PT0 == 0` ⇒ 取初始保压参数）。

#### 2.9.3 保压重新推理 = 单一真相源（**只抽「保压时间」**，2026-11-27 已实施）

| 项 | 口径 |
|---|---|
| **机制** | 初始化算法目前是**一次性推理出所有变量** ⇒ 优化时若触发保压，**只补一个独立推理保压时间的方法** |
| **为什么只抽时间** | 保压时间的推导**不依赖任何工艺参数**（只有 family / 壁厚 / 浇口 / 流道 / 模温 + 系数配置）⇒ **纯函数** ⇒ 同一组输入恒得同一结果 ⇒ 「参数调整过程中参数可能变更 ⇒ 取哪一份」的歧义**天然不存在** |
| **压力 / 速度不抽** | 保压压力有**规则库来源**（L1 给的是**增量方向**而非绝对目标值）；保压速度走**设备上限校验**（L4）⇒ 二者都不需要「重新推理」 |
| **落点** | ✅ **已抽出**：`algorithms/expert/holding.py::derive_holding_time(HoldingTimeInput, coeffs) -> float`（单段基准值，秒）⇒ **初始化已改调它** ⇒ 全局一份公式 |
| **原料** | 工艺条件快照**够用**（`shared/spec_extract.py` 已有快照版取值器 `build_machine_info_from_snapshot` / `build_mold_info_from_snapshot`）；且优化链路 `optimize_from_condition` **本来就在读 condition** ⇒ **时就地用 ORM 上下文更直接** |
| **现状** | ✅ **已实施**（2026-11-27）：`pytest -q` 全仓 **315 passed**（= 基线）；**优化侧调用**与**初始化开关**留到第 2 步（`open-questions.md` T12 / T13）⇒ ✅ **第 2 步已完成**（2026-11-30）：优化链路用同一份推理补出保压时间，见 §2.9.4 |

#### 2.9.4 优化链路补保压（缩水 + 保压未开启 ⇒ 先把保压时间补出来）（2026-11-30 已实施）

**场景**：`holding_enable_first`（`priority=22`）—— **L2 新增的独立场景**；
不改 `shrinking_first` 的守卫，两条路径互不影响。

| 项 | 口径 |
|---|---|
| **触发** | 缩水类缺陷（`SHRINKAGE` `UNDERSIZE` `OVERSIZE` `WARPING`）**且** 保压未开启 **且** 本轮算得出保压时间计划 |
| **自带候选** | `hold_t_1`（`candidate_params` / `allowed_params` / `knob_chain` 三者同）⇒ 引擎零产出也能有调机对象 |
| **口径** | `holding_enable`（`anchors.HOLDING_ENABLE_MODE`）⇒ 目标值 = **重新推理**的各段保压时间 |
| **只写保压时间** | `hold_pres_*` / `hold_spd_*` / `hold_stg` 保持库中现值（初始化时已照常推导） |
| **目标值来源** | service 层 `services/shared/holding_plan.py`：按 **optimize 口径**（键 = ORM 属性名）取原料 → 键名对齐一次 → `derive_holding_time_steps`（系数走算式内置默认，**不查规则库**）⇒ **与初始化开着保压算出来的数逐位相同**；计算点在 `_infer_kernel` **预处理层**（两个入口共用，只算一次） |
| **守卫** | `guards.holding_enable_applicable` = 保压未开启（`holding_enabled` 镜像）**且** 计划可用（`holding_plan_ready`） |
| **让位豁免** | `guards.holding_veto` 新增 `exempt_fields` ⇒ 命中场景自带的 `hold_t_1` 不参与让位（保压没开正是它要解决的事） |
| **落回兜底** | 计划算不出（缺壁厚 / 缺材料 / 缺推荐模温）⇒ **场景不适用** ⇒ 落 `default_one_adjust` ⇒ 行为与实施前完全一致 |

⚠️ **「算不出 ⇒ 场景不适用」而不是「解不出就不动」** —— 后者会撞 L3 零落地守卫
（保留项有值但一个字段没写 ⇒ 抛「本轮调整无法落地」）⇒ 白跑一轮并中断用户轮次；
前者只多一条守卫留痕 ⇒ 与实施前零差异。

⚠️ **两条路径互斥** —— `shrinking_first`（保压已开启 ⇒ 调已存在的保压）与
`holding_enable_first`（保压未开启 ⇒ 把保压开起来）由守卫二选一 ⇒ 优先级 22 排在
`shrinking_first`(20) 之后，只是让「保压已开启」那轮不留多余的守卫记录，不影响命中结果。

**落地实测**：`archive/adjustment-scheme-design.md` §12.12（口径表 + 四层落点 + 验收数字）。

---

## 三、合格态调机边界

### 3.1 定位

> **缺陷修完之后，产品已合格 ⇒ 还能省能耗（压力）、省周期（时间）。**

这件事属于**调机逻辑**，但它**不由缺陷驱动**，而由**实测观测 + 试模反馈**驱动。

三层含义：

1. **合格态不是终点**，是**第二阶段调机**的起点（第一阶段 = 修缺陷，第二阶段 = 降能耗 / 降周期）。
2. **不在 L1 找答案** —— fuzzy 只处理缺陷，合格态没有缺陷 ⇒ fuzzy 零产出。
3. **仍在调机逻辑的分层内** —— 分层不换。

**落法**：**不新建引擎、不新判据源**，复用现有分层。

```
        ┌─ 缺陷源（现有）── 缺陷码 → fuzzy 规则 → 加/减 → 修缺陷
输入 ───┤
        └─ 合格态（新增）── 合格判据 → 场景自带候选 → 口径解算 → 降 → 省能耗/省周期
```

**候选从哪来** = 场景策略自己声明（`candidate_params`）；
**目标值从哪来** = L3 按口径解算（`step_down` = 递减步进）。
⇒ 两条源**不同时发声**（缺陷态 ⇒ 合格态策略不命中；合格态 ⇒ 缺陷策略不命中）
⇒ **判据唯一**这条分层铁律仍然成立。

**合格与否只由反馈说了算**（`feedback.tuning_result`），
**不能拿「引擎有没有产出」反推合格**。

### 3.2 事实：缺陷驱动引擎在合格态全部沉默

| 事实 | 依据 |
|---|---|
| fuzzy 的触发源是**缺陷码** | `algorithms/fuzzy/engine.py::is_available` 里 `if not self._extract_defect_context(context): return False` |
| 合格态 ⇒ 无缺陷 ⇒ fuzzy **零产出** | 同上 |
| llm：`is_available` 恒 `False` | `algorithms/llm/llm_algorithm.py` |
| empirical：无缺陷即 `False`，**且它本身不给数值**（`recommended_value=None`） | `algorithms/empirical/empirical_algorithm.py` |
| 「省能耗/省周期」**不是缺陷**，是**约束优化** | 规则原料 §6：周期在项目里没有缺陷码，只作全局约束 |

⇒ **候选（调哪个旋钮）没有来源** —— 而 L2 的场景策略**只产「调哪个 + 什么口径」，
不产建议值** ⇒ 光加一条场景策略仍然落不了地。

### 3.3 边界总表

| 关注点 | 归属 | 明确**不归** |
|---|---|---|
| 「本轮是不是合格」 | service 层（读 `feedback.tuning_result`） | 算法层 |
| 「合格态下哪些旋钮可省」 | **L2 场景策略**（`candidate_params`） | L1（不产候选） |
| 「省多少」 | **L3 口径**（`step_down`） | L2（不读参数集 ⇒ 算不出） |
| 「这一轮准不准动它、动几个、次序如何」 | **L2 场景策略** | L1 |
| 「把口径翻成目标值 / 物理换算」 | **L3** | L1 / L2 |
| 「参数合不合理」 | **L4** | — |
| 「实测值从哪来」 | 前端采集 + service 透传 | 算法层不自己采 |
| 「降过头怎么办」 | **预留**（见 3.5 R3） | — |
| 「够用线 / 步长 / 回退值」 | **预留**（见 3.5 R1–R2 / R4） | — |

### 3.4 分层落点

**L1：不动** —— 现有三个引擎在合格态全部沉默 ⇒ 合格态路径不走 L1
⇒ **不新建平级引擎**（新引擎只会把「判据源分离」变成两套引擎体系）。

**L2：新增场景 `qualified_efficiency`**：

| 项 | 内容 |
|---|---|
| 落位 | `decide_adjustment.py::SCENARIO_STRATEGIES`（`priority=5`） |
| 触发条件位 | 字段取值表的 `history.tuning_result`（**已有**）⇒ 合格态即一个场景，零新机制 |
| **自带候选** | `candidate_params=('inj_pres_1',)` —— **新增能力**：算法零产出时仍能有调机对象 |
| 声明物 | `allowed_params` / `knob_chain` / `max_items=1` / `target_modes={'inj_pres_1': 'step_down'}` |
| **不做** | 不自己算目标值（目标值由 L3 口径解算）；不产建议值 —— 建议条目由编排层按**落地结果**补（`parameter_optimize.py::_append_scenario_recommendations`） |

**只降不改** —— 合格态产品已打足 ⇒ 不碰充填相关旋钮。
**两条场景分工**（`max_items=1` ⇒ 一轮只动一个量 ⇒ 天然互斥）：
`qualified_cycle_time`（**周期优先**，`priority=4`）压**冷却时间**；
`qualified_efficiency`（`priority=5`）降**一段注射压力**。
⇒ 周期超目标时走前者；条件不满足时落回后者。

**L3：新增口径 `step_down`** —— 目标 = 当前设定 × (1 − 步长)。
`build_adjusted_params` 从「只对 `met_end_pos` 走口径」**推广为逐字段按口径**
（口径比算法给的绝对值更具体 ⇒ 口径优先）。

**L2：新增场景 `qualified_cycle_time`（省周期）**：

| 项 | 内容 |
|---|---|
| 落位 | `decide_adjustment.py::SCENARIO_STRATEGIES`（`priority=4`，**周期优先**） |
| 触发条件位 | `history.tuning_result` + `observation.cycle_time` **>** `mold.target_cycle_time`（**两原料直接比较**，`value_field`）+ `mold.max_wall_thickness` > 0（物理基准） |
| **自带候选** | `candidate_params=('cool_t',)` —— 冷却时间是周期里唯一由**工艺参数**直接决定的量 |
| 声明物 | `allowed_params` / `knob_chain` / `max_items=1` / `target_modes={'cool_t': 'cool_time_step_down'}` |
| 两原料比较 | 「实测周期 > 目标周期」用 ``value_field`` —— 实测与目标**在求值这一刻才比**，**不落字段取值表**（同 `filling_first` 的重量判据）⇒ 字段取值表**不新增** `derived` 段 |
| **不做** | 不自己算目标值；不产建议值（同上） |

**L3：新增口径 `cool_time_step_down`** —— 目标 = max(**物理下界**, 当前设定 × (1 − 步长))。
物理下界 = 壁厚² × 材料系数（`compute_cool_time`）⇒ **产品域**的物理量
（机台 HMI 不提供冷却时间的上下限）⇒ 低于它就是**顶出过早** ⇒ 变形 / 尺寸变化。
⚠️ 这是 CY-04「取刚好满足顶出要求的值」的**近似** —— 真正的够用线要按**顶出温度**判，
而顶出温度判据**仍缺位** ⇒ 下界偏保守（宁可少降）。

**fail-fast 位置**：从「L1 零产出」移到「L2 零候选」（对非合格态行为等价）。

**观测数据边界**：

| 项 | 现状 |
|---|---|
| 契约 | **已有 4 键**（`CycleObservationSchema`：`actual_product_weight` / `peak_pressure` / `injection_time` / `cycle_time`） |
| 前端 | 已能采集上报（带单位 weight/pressure/time） |
| 后端消费 | `actual_product_weight`（`anchors.read_weights`）+ **`cycle_time`**（省周期场景的触发条件，直接比对）⇒ 其余 2 键零消费 |
| 边界 | 观测值**只作事实输入**，**不作目标值** —— 「实测 70」与「目标该设多少」是两个问题 |

**轮次与落库**：**要建下一轮** —— 合格态之后还要继续调经济性 ⇒ 没有下一轮就无处调。
响应结构**不变**（`parameter` + `suggestion`）⇒ 前端基本零改动（前提：合格态不短路）。

### 3.5 预留项

| # | 预留项 | 状态 |
|---|---|---|
| **R1** | 压力目标值算法 | **已定案**：递减步进 `step_down` —— 三条路里唯一不依赖未标定物理模型的一条 ⇒ 关闭 |
| **R2** | 步长口径 | **初值已落**：固定比例 5% —— 初值不是结论，需按设备与材料实测标定 |
| **R3** | 「降过头」的机制（回退到上一轮值 / 只换旋钮） | **仍预留** —— 现有退阶只做**让位**，**不含回退**；降能耗这条链必须有底 |
| **R4** | 周期目标值算法（`target_cycle_time` 换算 / 逐档削减） | ✅ **已落地（近似）** —— 口径 `cool_time_step_down`：目标 = max(物理下界, 当前 × (1 − 步长))，物理下界 = 壁厚² × 材料系数；⚠️ 「刚好满足**顶出**要求」的判据**仍缺位** ⇒ 下界偏保守；⚠️ **步长 5% 待实测标定** |
| **R5** | 合格态的**响应形态与前端表现** | ✅ **已解决**（2026-11-30）—— 「建议」= **本轮实际发生的调整**（L1 说的话 + 场景自带的调整）⇒ 场景自带候选产生的变更按**落地结果**补成建议条目（载荷与落库同源，补一次）⇒ `suggestion.groups` 非空 ⇒ 前端不再丢轮 |
| **R6** | 经济性源与缺陷源的并存/互斥策略 | **不需要** —— 合格态与缺陷态场景条件互斥 ⇒ 不存在「并存语义」 |
| **R7** | 规则原料对应条目的落地（SS-05 目标值口径、CY-04、CY-06） | 🟡 **部分落地** —— CY-04 的**近似版**已落（物理冷却下界）；真正的「顶出温度」判据与 CY-06（各段时间冗余）仍**零覆盖** ⇒ 仍预留 |

### 3.6 明确不做

- **不新建经济性引擎**（复用现有分层）
- 不定回退 / 够用线的具体数值
- 不改 observations 契约（4 键已够）
- 不动 fuzzy 规则库与现有三个引擎
- 不让 L2 自产**建议值**
- ~~不做省周期（`cool_t`）~~ —— ✅ **已落地**（`qualified_cycle_time` + `cool_time_step_down` 口径）
