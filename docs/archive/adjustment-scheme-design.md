# 调机策略设计讨论稿（思维链 + 螺旋）

> **状态：讨论稿，未拍板。**
>
> 本稿是 [`archive/adjustment-scheme-handoff.md`](adjustment-scheme-handoff.md) 的续篇 —— 那份是上一轮的交接，本份记录本轮讨论的结论与待办。
>
> **本稿不写"应该怎样"的口径，只写"已经核实的"与"提议的"。**
> 拍板后的口径移入 [`tuning-strategy.md`](../tuning-strategy.md)；本稿届时归档到 `docs/archive/`。

---

## 0. 本稿要回答的三个问题

| # | 问题 | 状态 |
|---|---|---|
| 1 | 为什么单靠缺陷类别判不准这一轮该怎么调？ | 已核实（§1） |
| 2 | 上一轮动作出现"负优化 / 回撤"时该怎么纠正？ | 提议（§4、§5） |
| 3 | L2 层的"调机思维链"应该长成什么数据形态？ | 提议（§6） |
| 4 | 旧版为什么"策略混乱却还能部分有效"？ | 已核实（§10） |
| 5 | 怎么落地实现？ | 提议（§11） |

§7 是**第 1 步的落地稿**（历史轴接入）—— 只接线、不改裁决行为。

---

## 1. 问题一：为什么必须结合上一轮

### 1.1 上一轮的完整证据是一个三元组

```
(上一轮动了哪个旋钮 P) + (动的时候针对什么现象 D) + (结果 R)
```

而**缺陷类别只给了「现象 D」**。

现象单独**不含**"这一轮该用什么策略"的信息 —— 因为现象是**结果**，而策略取决于"上一次试过什么、结果如何"。

### 1.2 反例：同一个「缩水」，四种策略

| 上一轮发生了什么 | 本轮现象 | 能推出的成因 | 该做什么 |
|---|---|---|---|
| 调了保压压力，**缩水改善** | 仍轻微缩水 | 成因在保压侧，力度不够 | 继续加保压 |
| 调了保压压力，**没改善** | 仍缩水 | 那个旋钮不是成因 | **换旋钮 / 换成因** |
| 胶量已到上限，仍缩水 | 仍缩水 | 成因不在充填侧 | 转到保压侧 |
| 保压时间一直是 0（从未开过保压） | 缩水 | 收缩**必然**未补偿 | **开启保压** |

⇒ **同一个缺陷码，四种完全不同的策略。**

⇒ 这不是"工程不够努力"，是**区分它们所需的信息不在缺陷类别里**。

### 1.3 结论

> **现象 + 上一轮动作 = 当前成因的证据。**
>
> 只给现象，就等于在信息缺失的情况下强行决策 ⇒ 上一轮"按缺陷类别定调机阶段"必然失败。

---

## 2. 数据底座核查：这些证据在库里吗

### 2.1 轮次时序

```
轮次 N-1:
    用户对 P_{N-1} 试模 → 反馈 F_{N-1}（缺陷 D_{N-1}，结果 R_{N-1}）
    L2 用 F_{N-1} 裁决 → 产出 P_N
        P_N.tuning_record.previous_parameter = snapshot(P_{N-1})     ← 建轮时写
        P_{N-1}.tuning_record.defect_feedbacks  = D_{N-1}             ← 轮次结束时写
        P_{N-1}.tuning_record.result            = R_{N-1}
        P_{N-1}.tuning_record.adjustments       = diff(P_{N-2} → P_{N-1})
        Recommendation(P_{N-1})                 ← 上一轮建议 + 裁决状态

轮次 N（当前）:
    用户对 P_N 试模 → 反馈 F_N（缺陷 D_N，结果 R_N）
    L2 用 F_N 裁决
```

### 2.2 核查结果

| 要知道的 | 数据源 | 现状 |
|---|---|---|
| 本轮现象 D_N（码 / 档位） | `feedback['defect_selection']['selected']` | ✅ 已接（`defect_code` / `defect_level`） |
| 本轮现象 D_N（**位置**） | 同上，`selected['position']` | ✅ 已接（`defect_position`，2026-11-27 第 1 步） |
| 本轮试模结果 R_N | `feedback['tuning_result']` | ✅ 已接（`history.tuning_result`） |
| **上一轮动作**（P_{N-1}→P_N 的实际变更） | diff(`P_N.tuning_record.previous_parameter`, snapshot(P_N)) | ✅ 已接（`history.last_action`，2026-11-27 第 1 步） |
| **上一轮现象** D_{N-1} | **本轮反馈的缺陷第一条**（⤴ 口径已统一，见 §2.3 第 4 条） | ✅ 已接（`history.last_defect`，2026-11-27 第 1 步） |
| 上一轮建议**且被采纳**的参数 | `P_{N-1}` 的 `Recommendation`（`decision_status='adopted'`） | ✅ 已接（`history.advised_params`） |
| 上一轮按**哪个场景**调的 | `P_{N-1}` 的 `Recommendation` | ❌ **未结构化落库**（见 §7.5 坑 1） |
| 上一轮结果 R_{N-1} | `P_N.tuning_record.result` | ⚠️ 可新增（可选，见 §7.5 坑 4）；⚠️ **库内词表与前端不同**（`worse` vs `ineffective`）⇒ 不可直接进条件 |

### 2.3 四条结论

1. **数据全在库里，唯一真缺口是场景码没结构化落库。**
2. **上一轮动作的正确来源是 `P_N.tuning_record.previous_parameter` + P_N 当前快照**，
   **不是** `P_N.tuning_record.adjustments` —— 后者由 `build_adjustments` 在**轮次结束时**写入，L2 读到的是空。
3. **一轮只动一个量（`max_items=1`）⇒ 整轮试模结果 = 那个旋钮的结果**
   ⇒ 不需要"哪个动作对应哪个结果"的额外绑定。
4. **（2026-11-27 第 1 步实施时统一）轮次编号口径**：本稿全文以 **P_N = 提交本次反馈的那一轮**
   （= 代码里的 `parent_param`）为准 ⇒
   - 「上一轮」= 第 N 轮 = **本轮这次推理**的上一轮；
   - 「上一轮现象」= **本轮提交的反馈里的缺陷**（不是从库里读 —— 那是落库时才有）；
   - 「上一轮动作」= diff(P_{N-1} → P_N)。
   ⇒ §2.2 表格与 §12.9 都按此口径；**与本条冲突的早期写法以本条为准**。

---

## 3. 术语澄清：三个「结果」必须分清

| 记号 | 含义 | 落点 | 对上一轮动作的意义 |
|---|---|---|---|
| `D_{N-1}` | 上一轮**针对**的现象 | `P_{N-1}.tuning_record.defect_feedbacks` | **动作的动机** |
| `A_{N-1}` | 上一轮的动作（改了哪些量） | diff(P_{N-1} → P_N) | 动作本身 |
| `R_N` | 本轮对 P_N 的试模评价 | `feedback.tuning_result` | **对 A_{N-1} 的检验结果** |
| `R_{N-1}` | 上一轮对 P_{N-1} 的试模评价 | `P_{N-1}.tuning_record.result` | 动作发生时的**背景** |

⇒ ⚠️ **现有 `history.tuning_result` 的语义是 `R_N`**，即"上一轮动作好不好"的答案 —— 不是"上一轮的结果"。
新增字段时必须把这个区分写进注释，否则后人必然误用。

---

## 4. 问题二：回撤不是一个动作，是四类

用户列举的理想链条：

```
1. 填充阶段，一点点加注射量，产品合格
2. 填充阶段，出现缩水缺陷，加上保压后，产品合格
3. 填充阶段，调整过量，出现过充缺陷，需要回调，可能产品合格，也可能出现缩水缺陷
4. 填充阶段满足要求，开始调保压，也可能过冲，然后还是要回调
5. 填充、保压、重量合格了，但出现外观缺陷，需要修复外观缺陷，万一又回调了？
```

⇒ 这五条里说的"回调"**不是同一件事**。按"动错了什么"分四类：

| 类型 | 含义 | 判据 | 处置 |
|---|---|---|---|
| **A 幅度回调** | 方向对，量过了 | 现象**变了**且是同一成因的另一侧（短射→过充） | 同旋钮反向、调幅 |
| **B 成因回调** | 旋钮选错了 | 现象**没变**（还是缩水） | 换旋钮 / 换成因 |
| **C 工序段回调** | 工序段走错了 | 现象落在更上游的工序段 | 退回上一工序段 |
| **D 机制回调** | 动作本身是"建立机制"（开保压） | 开启的动作导致下游过冲 | 关掉它 / 退回未开启态 |

### 4.1 分类判据只要两个可观测量

> **现象相对上一轮，变没变。**

- 现象**变了**（短射 → 过充）⇒ 方向对、量过了 ⇒ **A 型**
- 现象**没变**（缩水 → 缩水）⇒ 那个旋钮无效或不是唯一成因 ⇒ **B 型**

⇒ 完全可观测：缺陷码 + 位置都在 `TuningRecord.defect_feedbacks` 里（`position` / `position_3d`）。

### 4.2 用户场景 3 的关键含义

> "需要回调，可能产品合格，也可能出现缩水缺陷"

⇒ **回撤不是回到原点，它会产生新现象** ⇒ 新现象要**重新走一次成因判定**。

⇒ 这正是"螺旋"，不是"回退"。

---

## 5. 问题三：螺旋的形式化

### 5.1 三态转移

```
上一轮：动机 D_{N-1} → 动作 A_{N-1}（旋钮 P） → 产出 P_N
本轮：现象 D_N + 试模评价 R_N  ⇒ 对 A_{N-1} 的三态判定

R_N = 支持（improved / 现象减轻）⇒ 假设保留 ⇒ 换同一成因的下一个旋钮，或加大幅度
R_N = 证伪（worse / 现象没变或加重）⇒ 假设或旋钮被推翻 ⇒ 换成因；被否的旋钮退回候选池
R_N = 中性（unchanged）⇒ 未证伪也未支持 ⇒ 换旋钮（同成因换手段）
```

⇒ **旧版的「效果佳 ⇒ 沿用 / 效果不佳 ⇒ 回滚 + 换规则」就是这个模型的手写版。**
⇒ 新版要做的是把三态**做成数据 + 判据**，而不是 if/elif。

### 5.2 "换同一个成因的下一个旋钮"已有业务依据

规则原料 **U-07**：充填量有两个旋钮、有先后（先胶量端 MEL，MEL 偏大后才轮到 VPTL）。

⇒ ⇒ **`Problem.actions` 应当是有序旋钮列表**，一轮取第一个可执行的 —— 与 §7.2「一轮只调一个 ⇒ 顺序即优先级」直接对齐。

---

## 6. 目标结构：思维链的数据形态

> ⭐ **命名已拍板（2026-11-27）**：本节原叫「环 Link」，现改名 **「工序段 Segment」** ——
> 「**环**」一词**留给** `docs/open-questions.md` §4.1 的**路径九环 A–J**（调机流程环节），
> 两处不再撞名。
> ⇒ 与「**阶段**」（injection / packing / appearance，现行缺陷归属）的区别：
> **阶段 = 现象归哪一段**（现状）；**工序段 = 阶段的目标形态**（加进入/退出判据 + 成因清单）。
> ⚠️ **两者主张有冲突**：本节 §6.2 要「掐断『现象 → 工序段』」，而现行 **A 环正是按现象选**
> ⇒ 本节是**目标形态**，`open-questions.md` §4 是**现状映射** ⇒ **阅读时勿混**。

```
链 Chain = 有序的工序段列表

工序段 Segment = {
    segment_code,      # filling / packing / appearance
    enter_conditions,  # 进入这一工序段的判据（可观测 + 可判定）
    exit_conditions,   # 这一工序段算完成（螺旋往上走的凭据）
    problems: [        # 工序段内的「成因」清单
        {
            problem_code,        # under_fill / over_fill / shrink_uncompensated ...
            detect_conditions,   # 怎么判出这个成因（现象 + 现状 + 历史）
            actions: [           # 有序旋钮列表（U-07 的先后顺序在这里）
                {param, mode, basis}   # 旋钮 + 口径 + 依据
            ]
        }
    ]
}
```

### 6.1 相对现行结构的三处增量

| 层 | 现行 | 目标 | 性质 |
|---|---|---|---|
| 工序段 Segment | `ScenarioStrategy`（缺陷码 → 工序段，1:1 写死） | 工序段有**进入判据** | 改判定入口 |
| — | — | **`exit_conditions`** | **新增** |
| **Problem** | **不存在** | 每个现象下若干成因，各有判据 | **新增层（核心）** |
| Action | `allowed_params` / `knob_chain` / `target_modes` | 有序动作 + `basis` | 加字段 |

### 6.2 三条必须写进设计的约束

1. **工序段的进入不能靠现象。**
   若工序段仍按"缺陷码属于哪一段"来进，就重蹈上一轮覆辙（分类器）。
   应当是：**上一工序段 `exit_conditions` 成立 ⇒ 进下一工序段**；现象只用来在工序段内选成因。
   ⇒ 「现象 → 工序段」这条路必须掐断。

2. **成因归属唯一，现象可以跨工序段。**
   「飞边」是**现象**；「充填过量」是**成因**，归属**充填工序段**（唯一）。
   ⇒ 一个现象 → 多个成因 → 每个成因归属唯一的工序段。

3. **成因层是上一轮失败的根因所在。**
   上一轮阶段表 = 「现象 → 工序段」（两层跳）；师傅逻辑 = 「现象 → 成因 → 动作」（三层）。
   **缺的正是中间层。**
   ⤴ **2026-11-30 修正（§12.11）**：两层跳本身是一种合法策略形态 ⇒ 成因层是**按需增补**的场景细化，不是必补的架构层。

---

## 7. 第 1 步落地稿：历史轴接入

### 7.1 范围

| 做 | 不做 |
|---|---|
| 把"上一轮动作 / 上一轮现象"接进**字段取值表** | 不改任何场景的 `conditions` |
| 让这些量**可被条件引用** | 不改裁决行为 |
| 接上 `defect_position`（现成未接） | 不引入成因层、不引入 exit 判据 |

⇒ ⚠️ **⤴ 本表第三行已由 §12.7 推翻** —— 原为「补一个 `scenario_code` 的结构化落点」，
现改为「接上 `defect_position`」（`scenario_code` 降级为后续可选项，第 1 步不做）。

⇒ **验收：现有测试全绿 + 裁决输出逐条不变。** 本步只让数据可查。

### 7.2 分层归属：读取放编排层，整理放 L2

按现行铁律（守卫读"产出数据"可留编排层；L2 不碰 ORM）：

```
parameter_optimize.py（编排层）
    ├─ 读 P_N.tuning_record.previous_parameter + P_N 当前快照
    ├─ diff ⇒ last_action
    ├─ 取本轮反馈的缺陷第一条 ⇒ last_defect
    └─ 传给 build_adjustment_scheme(recommendations, ctx)

decide_adjustment.py（L2）
    └─ collect_fields(ctx) ⇒ fields['history'][...]
```

⇒ **L2 侧零 ORM 依赖、零模型改动。**

⚠️ **⤴ 本节已由 §12.9 更正**：原文写「读 `P_{N-1}.tuning_record.defect_feedbacks`」——
**不需要读 `P_{N-1}`**：`parent_param` 就是**第 N 轮**（本次提交反馈的那一轮），
`TuningRecord(P_N).defect_feedbacks` 即「产生本轮调整的现象」⇒ **零额外查询**。

⚠️ **⤴ 实施时再校正一处取数时机（2026-11-27 第 1 步）**：
`TuningRecord(P_N).defect_feedbacks` 是**本轮落库时**才写入的，
而 L2 裁决在落库**之前** ⇒ 裁决时刻读到的仍是**空**。
⇒ 实际取法：**本轮反馈的缺陷第一条**（同一个量，零成本、无时序问题）。
同理 `last_action` 取**实时 diff**（不是 `adjustments['changes']` —— 也是落库时才结算）。

⚠️ **⤴ 签名形态已定并已实施**（2026-11-27）：收敛成 **context dataclass**
（`optimize_chain/context.py::AdjustmentContext`）⇒ 详见 §12.8.1 / §12.8.2。

### 7.3 新增字段取值

| 字段路径 | 形态 | 内容 | 说明 |
|---|---|---|---|
| `history.last_action` | dict | `{参数名: {before, after, direction}}` | **以参数名为键** ⇒ 条件可点号路径取值 |
| `history.last_defect` | dict | `{keyword_name, level, position}` | 上一轮的现象 |
| `history.last_result` | str | R_{N-1}（上一模的试模评价） | 可选，见坑 4 |

⇒ 另加一项**本轮**的接线：`fields['defect_position']` = `selected['position']`（现成，未接）。
> ⤴ **已接**（2026-11-27 第 1 步）⇒ 见 §12.8.2。

#### 为什么 `last_action` 用 dict 而不是 list

`_resolve_field` 只走**映射**、不支持下标 ⇒ list 形态取不到元素。
dict 形态下：

```
history.last_action.hold_pres_1.direction → 'increase'
```

取不到 ⇒ 返回 `None` ⇒ 条件不命中 ⇒ **天然表达"上一轮没动过它"** ✅

⇒ "上一轮动过保压侧任一旋钮"仍需**逐参数写条件**（不能枚举键）。
保压组有 15 个字段 ⇒ 15 条条件偏啰嗦，但**逐参数写是数据化的**（符合"机制优于代码"）。
⇒ 备选：落一个"组"级聚合字段 —— 但那是**派生量**（撞"派生量不进表"红线）⇒ **待拍板**（§8-3）。

### 7.4 条件表达示例（证明"接进来就能用"）

```python
# ① 现象没变：上轮也是缩水 ⇒ 上轮那个旋钮没解决问题
{'field': 'defect_code', 'operator': 'exact', 'value_field': 'history.last_defect.code'},

# ② 上一轮把一段保压压力调高了
{'field': 'history.last_action.hold_pres_1.direction', 'operator': 'exact', 'value': 'increase'},

# ③ 上一轮把胶量端（MEL）加了
{'field': 'history.last_action.met_end_pos.direction', 'operator': 'exact', 'value': 'increase'},
```

⇒ 三种都成立，且 `value_field` 机制原生支持"两字段比较"（`match_conditions` 里 `value_field` 在求值那一刻才取值）。

### 7.5 降级路径

| 情况 | 表现 |
|---|---|
| 纯推理入口（`optimize_from_provided`，无父轮） | 编排层不传 ⇒ 键**根本不存在** ⇒ 条件引用不到 ⇒ 不命中 |
| 首轮（`parent_param.parent_param_id` 为空） | 同上 |
| `previous_parameter` 为 None（补建记录场景） | `last_action` 为空 ⇒ 同上 |
| `P_N` 无 TuningRecord | `last_defect` 为空 ⇒ 同上 |

⇒ **行为与现状完全一致** ⇒ 本步零行为变化，可逐条比对裁决输出验证。

### 7.6 坑清单（接线前必须处理）

**坑 1 —— 场景码完全丢失（真缺口，需拍板）**

`_kept_reason` 里：`base = scenario.reason or f'场景「{scenario_code}」'`
⇒ 8 条场景的 `reason` **全部非空** ⇒ `base` 恒为 `reason` 文本 ⇒ **场景码从未进入 `decision_reason`**
⇒ 「上一轮按哪个场景调的」**当前不可查**（不是"靠文本反解"，是文本里根本没有）。

落点选项：

| 选项 | 做法 | 代价 |
|---|---|---|
| (a) | `Recommendation` 加模型字段 `scenario_code`（**轮次级**属性，一轮一个 Recommendation） | 需迁移；语义最干净 ✅ **推荐** |
| (b) | `Recommendation.recommendations[i]` JSON 内加 `scenario_code` | 无迁移；每条建议重复一遍（冗余） |
| (c) | `TuningRecord` 加字段 | 场景码是**建议轮次**的属性，放 TuningRecord 语义偏 |

⇒ **是否纳入第 1 步 ⇒ ~~待拍板~~ ⇒ ⤴ 已由 §12.7 消解**：`scenario_code` **降级**为后续可选项
（策略可由「上一轮动了哪组参数」反推）⇒ **第 1 步不做，零迁移**。

**坑 2 —— `_diff_snapshots` 漏记"字段被清空"**

`snapshot_parameter` 跳过 `None` ⇒ NEW 侧缺键 ⇒ `_diff_snapshots` 只比"两边都存在的键" ⇒

| 变更 | 能否记到 |
|---|---|
| 30 → 0 | ✅（`snapshot_parameter` 不跳 0，键存在） |
| 30 → None | ❌ **记不到** |

⇒ 影响 **D 型回撤（把保压关掉）** —— 看不见"关掉了"。
⇒ ⤴ **已由 §12.9 降级为「当前不阻塞」**：「保压未开启」由**当前态**（`current` 段各段保压时间全为 0）
直接可判 ⇒ 第 1 步**不必**补这段 diff 逻辑；待将来要判「保压曾经有、现在被关了」时再单独评估。

**坑 3 —— `changes` 不区分变更来源**

算法派生与人工原地修改在 diff 里**没有区别**（`_diff_snapshots` 注释明写）。
⇒ 这对"上一轮动过什么"的语义是**正确的**（物理事实）；
但"系统建议是否被采纳"要靠 `Recommendation.decision_status` ⇒ **两者互补，不重复**：

| 字段 | 语义 |
|---|---|
| `history.advised_params`（已有） | 系统建议**且被采纳**的参数名 |
| `history.last_action`（新增） | **物理上实际变更**的参数（含人工改动） |

**坑 4 —— `history.tuning_result` 的语义歧义**

现有 `history.tuning_result` = **R_N**（本轮试模评价 = 对上一轮动作的检验）。
若新增 `history.last_result` = **R_{N-1}**（上一模的评价 = 动作的背景）⇒ **两者含义相反方向**。
⇒ 必须起一个自解释的名字 + 注释写清，否则后人必然误用。

**坑 5 —— 上一轮"被处理的那条缺陷"没有留痕**

`P_{N-1}.tuning_record.defect_feedbacks` 存的是**原始列表**；
而"上一轮实际处理的是哪一条"是 `select_defect` 的选取结果 ⇒ **该选取结果没有落库**（只在当时的响应里）。

⇒ 严格比较"现象变没变"需要**上一轮被选中的那一条**。
⇒ 建议：接线时把上一轮的 `defect_selection.selected` 一并存下来（新增字段）。
⇒ 简化替代：取 `defect_feedbacks` 第一条有 `keyword_name` 的（与 `build_adjustments` 里 `defects` 的取法一致，**有先例**）⇒ 但那是近似。
⇒ ⤴ **已由 §12.7 拍板**：第 1 步**取第一条**（零成本、零新增字段）；「存选取结果」作为后续可选项。

**坑 6 —— 多一次 DB 查询**

读 `P_{N-1}` 的 TuningRecord ⇒ 1 次额外查询（可接受）。
⇒ ⤴ **已由 §12.9 消解**：不需要读 `P_{N-1}` ⇒ **零额外查询**。

### 7.7 本步明确不做

- 不改任何场景的 `conditions`（改了就不是"零行为变化"了）
- 不引入成因层、不引入 `exit_conditions`
- 不改 L3 / L4
- 不动 `stage_table.py`（阶段表的去留属于第 2 步之后单独拍板）

---

## 8. 待拍板

| # | 事项 | 位置 | 状态 |
|---|---|---|---|
| 1 | `scenario_code` 落库选 (a) / (b) / (c)？**是否纳入第 1 步**（(a) 涉及迁移）？ | §7.6 坑 1 | ✅ **已消解**（§12.7）：降级为后续可选项，第 1 步不做 |
| 2 | 上一轮现象取"选取结果"（需新增字段）还是"第一条"（近似，有先例）？ | §7.6 坑 5 | ✅ **已消解**（§12.7）：取第一条 |
| 3 | 是否落"组级聚合"字段（如"上一轮动过保压侧"）？—— 撞"派生量不进表"红线 | §7.3 | ✅ **已消解**（§12.2）：改走场景守卫 |
| 4 | `history.last_result` 要不要？要则名字怎么起（避免与 `tuning_result` 混淆） | §7.6 坑 4 | ✅ **已消解**（§12.7）：第 1 步不做 |
| 5 | 第 2 步（现象 → 成因映射表 + 工序段 exit 判据）的表要不要现在起草？ | §6 | 待议 |
| 6 | 「保压未开启」判据走**字段取值表**还是**场景守卫**？（§12.2） | §12.2 | ✅ **已拍板**（§12.2）：走**场景守卫（B）**；判据 = 各段 `hold_t_*` 全为 0 |
| 7 | 「重新推理保压」落点：抽出独立方法 —— 签名与入参定成什么样？ | §12.3 | ✅ **已拍板 + 已实施**（2026-11-27）：**只抽保压时间**（不抽压力 / 速度）⇒ `algorithms/expert/holding.py::derive_holding_time`；见 §12.3 / §12.10 |
| **8** | **第 1 步的签名形态**：`collect_fields` / `build_adjustment_scheme` 怎么收敛（撞「参数 ≤ 5」）？ | §12.8 | ✅ **已拍板**：收敛成 **context dataclass**（契约见 §12.8.1） |

---

## 9. 后续步骤概览（尚未细化）

| 步 | 内容 | 性质 |
|---|---|---|
| **1** | 历史轴接入（本稿 §7） | 纯接线，零行为变化 |
| **2** | 表 A：现象 → 成因（判据）＋ 表 B：工序段 → exit 判据 | 数据整理 |
| **3** | 三态转移 + 四类回撤判据 | 机制 |

⇒ 顺序理由：第 1 步给原料，第 2 步给骨架，第 3 步才是机制。
⇒ 且第 1 步做完，第 2/3 步才能**对着真实数据验证**（不用凭空推演）。

---

## 10. 旧版机制的实证解读

> 对象：`inovance-cooperation/HsMoldingService/mdprocess/services/process_optimize_service.py` L514–978（旧版 `tsk_algorithm`）。
> 行号引用均指该文件。

### 10.1 旧版唯一有物理依据的路径

L915–926（MEL 分支）：

```
if target_defect == "SHORTSHOT" and actual_product_weight and actual_product_weight < product_weight:
    act_inject_lenth = ML[meter_stage-1] - VPTL
    rec_inject_lenth = product_weight * act_inject_lenth / actual_product_weight   ← 充填量 ∝ 重量
    metering_end_location = rec_inject_lenth + VPTL + DDBM + DDAM
```

⇒ **这一条是"算到目标"，不是"固定步幅逼近"** ⇒ 它天然没有震荡。
⇒ 与新版 `fill_ratio` 口径（`anchors.FILL_RATIO_MODE` / `consistent_params.resolve_fill_target`）**同一物理式** ✅

### 10.2 而它被三道门卡住 —— 这就是"结果稳定且随机"的机制

| 门 | 位置 | 卡什么 |
|---|---|---|
| ① 缺陷码必须是 `SHORTSHOT` | L915 | 其它缺陷（缩水 / 过充 / 外观）**全部走不到** |
| ② 重量必须**不足** | L915 | 重量**过量**没有对应的反算路径（新版 `fill_ratio` 本可双向） |
| ③ 规则库必须先推导出 `MEL` | L868 | 口径路径要靠规则库"恰好"推对旋钮才生效 |

⇒ 门 ③ 靠一段人工补丁兜住（L666–673：短射 + 重量不足时**强行把 MEL 规则挪到候选列表第一位**）。

⇒ ⇒ **旧版的真实机制 = 规则库给候选 + 一段 if 把 MEL 顶到首位 + 重量比例算目标值。其余全是噪音。**

### 10.3 结论：旧版的"有效"来自口径化，**不来自策略**

除 MEL 重量路径外，旧版**所有**分支都是 `当前值 + delta * w`：

```
w = 2.1 (档位 0.9) / 1.9 (0.8) / 1.5 (0.5) / 1.0 (其它)     ← L852–861
```

⇒ **`w` 只看缺陷档位，与"离目标还差多远"完全无关** ⇒ 固定步幅 + 收敛速度不匹配
⇒ ⇒ **表现为"有的产品几步就合格、有的来回震荡"** ⇒ 与用户观察到的"稳定且随机"一致。

⇒ 而外观类分支（VPTL / IDT / PT0 / SCT / NT / BT1，L877–957）同样全是 `delta * w`
⇒ ⇒ **用户"外观缺陷调整不认为是生效的"这个判断成立** —— 外观缺陷需要方向性/机理性调整，不是"加一点"。

⇒ ⇒ **推论：不要继承旧版的策略，要继承的是它"口径化"这个做法。** 新版 `fill_ratio` 已在做，且应继续扩面（G3）。

### 10.4 旧版有三样东西值得继承 —— 且都是"机制"，不是 if/elif

#### ① 保压延迟开启 —— **新版有意未做**（机制已定为「优化时重新推理」）

旧版 L577–593 + L864–865：

```
if target_defect == "SHRINKAGE" and PT0 == 0:        # 缩水 且 保压时间=0
    packing_dict = construct_formatted_process(deduce_process(precondition))   # 取初始保压参数
    current_value_dict.update(packing_dict)

if PT0 == 0:                                          # 本轮不调保压
    HOLDEXIST = 0; 把全部保压参数临时摘出
...
if HOLDEXIST == 0:
    current_value_dict.update(temporary_packing_dict) # 调完还回去
```

⇒ **这正是用户说的"系统推荐工艺默认不加保压，缩水时才补保压"。**

⇒ **新版对照**：
- `shrinking_first` 白名单 = `hold_pres_1` / `hold_t_1` ⇒ **只能"调整已存在的保压参数"**；
- 新版**没有**「保压参数为 0 ⇒ 先取初始值再调」这个动作；
- 新版也**没有**「保压未开启 / 已开启」这个状态判据（`hold_t_1..5` 只在 L4 校验层有材料族窗口约束）。

⇒ ⇒ **这是新版相对旧版的能力缺口**，且正对应用户强调的第二种场景。

**用户补充（拍板口径）**：

- 这个机制新版**初期为快速验证而有意未落地**，不是漏做；
- 它**需要初始化配合** —— 纯「基于已有工艺参数调整」的场景**本来就不需要**；
- 它是**专为「系统推荐工艺参数」这条入口**存在的；
- **初始化支持带保压 / 不带保压两种** ⇒ 对应客户的实际应用场景。

**用户对旧版做法的评价与替代方案**：

- 旧版的「暂存-恢复」（pop 出去 → 调 → update 回去 + `HOLDEXIST` 标志位）**不好**
  ⇒ 状态污染（中途异常会丢参数）+ 引入了一个额外状态位；
- ⇒ **建议：优化时重新推理** —— 需要保压时**现算**，用新值，**不暂存、不恢复**。

**新版已有对应能力**：

| 能力 | 位置 | 说明 |
|---|---|---|
| 初始化能产出一整套保压字段 | `parameter_initialize.py`（`hold_stg` / `hold_pres_1..5` / `hold_spd_1..5` / `hold_t_1..5`） | 保压基线的现成来源 |
| 工艺条件里可提取保压定义 | `services/condition.py`（`setting_process['holding']`） | 保压的原料 |

⇒ ⇒ **落点形态（待拍板细节）**：

| 情形 | 保压可调性 | 目标值来源 |
|---|---|---|
| A 基于已有工艺参数调整 | 可调 | 现值 + 口径增量 |
| B 系统推荐工艺（初始化**不带**保压） | **当前不可调** | **重新推理出的保压基线**（现算，不暂存） |
| C 系统推荐工艺（初始化**带**保压） | 可调 | 现值 + 口径增量 |

⇒ ⇒ **这正是「口径化」的标准形态**：保压目标值不是"现值 + 拍脑袋增量"，而是**"由来源算出的值"**（来源 = 工艺条件 + 初始化推理）。

⇒ **待拍板**：①「保压未开启」用哪个字段判（`hold_stg` / 扫 `hold_t_1..5` / `hold_pres_1`）？②「重新推理」落点是复用 `parameter_initialize.py` 的保压部分（只取保压），还是从工艺条件另算？

#### ② + ③ 现象同位置判据 + 三态反馈 —— **是同一件事**

**旧版把两件事合在一个 if 里**：

```
反馈 0（效果佳）
  └─ if target_defect == last_defect and last_position == current_position:   ← L730
         沿用上一模的候选，只刷新幅度
```

⇒ ⇒ 旧版的判据 = **「效果好不好」AND「现象同不同」** 两个信号合用。

**用户补充（拍板口径）**：这两条是**同一个问题**，新版**已经加了反馈信息**，只是**没有实现逻辑**。

⇒ **新版已有的反馈信号**（`backend/process/services/tuning.py::TUNING_RESULT_MAP`）：

| 前端枚举 | 落库存值 | 语义 | 对应旧版 |
|---|---|---|---|
| `effective` | `improved` | 效果佳 | 反馈 0 |
| `ineffective` | `worse` | 效果不佳 | 反馈 1 |
| `unchanged` | `unchanged` | 无变化 | —— |
| `qualified` / `unqualified` | 同名 | 首轮绝对评价（无基准） | —— |
| `pending` / null | —— | 未评价 | —— |

⇒ ⇒ 新版的信号**比旧版更规范**（五态枚举 vs 人工三态），且**已经是"效果好不好"的系统化**。

⇒ ⚠️ **重要发现：新版其实已经有一段跨轮逻辑在跑** —— `decide_adjustment._find_ineffective_params`：

```
if history.tuning_result in ('unchanged', 'ineffective'):
    → 让位 history.advised_params 里的参数
      理由「上轮试过无改善 ⇒ 本轮不再动它」
```

⇒ ⇒ 所以新版的跨轮逻辑**不是"完全没有"，而是"有一个极简版"**：

| | 现有极简版 | 目标（完整版） |
|---|---|---|
| 结果信号 | `history.tuning_result` ✅ | 同 |
| 现象信号 | `defect_code` ✅（本轮） | + `history.last_defect`（上一轮）← **第 1 步新增** |
| 动作信号 | `history.advised_params`（**只有参数名集合**，无方向、无幅度、不知是否真动过） | `history.last_action`（含 before/after/direction）← **第 1 步新增** |

⇒ ⇒ **第 1 步不是"加新东西"，而是"把已有的极简跨轮逻辑补齐成完整的"** —— 这是它风险低、收益直接的原因。

⇒ **旧版反馈 2（幅度过头）在新版无对应取值** ⇒ 但它可由**现象变化自动识别**（§10.6）⇒ **不需要新增人工标注状态**。

### 10.5 旧版跨轮层逐条对译

| 旧版分支 | 代码行为 | 机制含义 | 新版对应 | 新版状态 |
|---|---|---|---|---|
| 反馈 0（佳） | 重跑 predict；**同缺陷同位置**时刷新候选里同 `result_key` 那条的值（顺序不变） | 沿用上一模的候选，只刷新幅度 | 三态转移「支持」 | **有**（`improved` + 现象同） |
| 反馈 1（不佳） | **回滚上一模参数** + 重跑 predict + **规则轮转**（`rule_in_use` 挪到队尾） | 换起点 + 换手段 | 三态转移「证伪」 | **有**（`worse`/`ineffective`） |
| 反馈 2（过头） | `pass` | —— | A 型回撤（幅度回调） | **缺**（R3 预留） |

⇒ ⇒ 旧版跨轮层**并非全无作用**：它实现了「回滚」与「换旋钮」两个动作，只是**没有判据**（不判断现象变没变，只问人工"效果好不好"）。

### 10.6 "幅度过头"在新版可**自动识别**，不需要新增人工标注

旧版反馈 2 是 `pass`（空实现）⇒ 旧版最明显的缺口。

⇒ 新版可由**现象变化**自动判定：**现象从 A 变成 A 的反面**（短射→过充、缩水→过重）⇒ 即 A 型回撤。
⇒ ⇒ **不需要新增 `tuning_result` 取值**，也不需要人工标注"过头"。
⇒ 这也是 §4.1 那条判据（"现象相对上一轮，变没变"）的额外价值。

---

## 11. 落地路径

### 11.1 三步（每步独立可验收）

| 步 | 内容 | 产物 | 验收 |
|---|---|---|---|
| **1** | 历史轴接入（§7） | 字段取值表多 5 个键（`defect_position` / `machine` / `current` / `history.last_defect` / `history.last_action`） | **现有测试全绿 + 裁决输出逐条不变**（纯接线，零行为变化）—— ✅ **2026-11-27 已完成**：`pytest` 315 passed（与基线一致），未改任何场景的 `conditions`；详见 §12.8.2 |
| **2** | 表 A：现象 → 成因（判据）<br>表 B：工序段 → `exit_conditions` | 两张数据表 | 表内每条判据标"**判据是否现成**"（重量轴有 / 规则库有 / 暂无）—— 🟡 **守卫部分已完成**（2026-11-27：「保压未开启」落场景守卫，详见 §12.2）；🟠 **定位已修正**（2026-11-30：表 A 不是必补的中间层，详见 §12.11）；两张表待整理 |
| **3** | 三态转移 + 四类回撤判据 | 场景条件 + 判据函数 | **同现象不同状态 ⇒ 不同动作**（可写成用例） |

### 11.2 为什么是这个顺序

- 第 1 步给**原料**（上一轮动作 / 现象）⇒ 没有它，第 3 步的三态转移**没有输入**；
- 第 2 步给**骨架**（成因层 + 收敛判据）⇒ 没有它，第 3 步无从挂载；
  ⤴ **2026-11-30 修正**：成因层是**按需增补**的场景细化层（简单策略可直接用「现象 → 场景」）⇒ 第 2 步**不阻塞**第 3 步；详见 §12.11。
- 第 3 步才是**机制**。
- 且第 1 步完成后，第 2/3 步可以**对着真实数据验证**，不用凭空推演。

### 11.3 建议：第 1 步还要顺带确认的三件事

> ⤴ **已由 §12.7 全部消解**（保留原文以追溯）：第 1 步 **不做** `scenario_code`；
> 上一轮现象取**第一条**；**不落**组级聚合字段（改走场景守卫）⇒ **第 1 步零迁移、零新增字段**。

| # | 事项 | 为什么必须在第 1 步前定 | 现状 |
|---|---|---|---|
| 1 | `scenario_code` 落库选 (a)/(b)/(c)，**是否纳入第 1 步** | (a) 涉及迁移；越晚做改动面越大 | ✅ 不做（§12.7） |
| 2 | 上一轮现象取"选取结果"（需新增字段）还是"第一条"（近似，有先例） | 决定要不要新增字段 | ✅ 取第一条（§12.7） |
| 3 | 是否落"组级聚合"字段（如"上一轮动过保压侧"） | 撞"派生量不进表"红线 ⇒ 要么不落，要么明确豁免 | ✅ 不落（§12.2 守卫） |
| 4 | 第 1 步的**签名形态**（撞「参数 ≤ 5」） | 撞 `code-structure-standard.md` §4.5 / §4.3 第 7 条 | ✅ **context dataclass**（§12.8.1） |

### 11.4 明确不在第 1 步做的

- 不改任何场景的 `conditions`
- 不引入成因层 / `exit_conditions`
- 不实现"开启保压"动作（§10.4-①）—— 机制已定为「优化时重新推理」（§12.3）；「保压未开启」的判据**已定**（§12.2：场景守卫 + 各段 `hold_t_*` 全为 0）⇒ 仍不在第 1 步做（属第 2 步）
- 不实现回滚（`previous_parameter` 回退）—— 属于第 3 步
- 不动 `stage_table.py` —— 阶段表去留单独拍板

---

## 12. 本轮拍板与修正

> ⭐ **本节是全文的最新口径**（2026-11-30 更新；§12.11–§12.13 为最近三批落地）。
> 与 §7 / §8 / §11 早期草稿的结论**冲突时以本节为准** —— 已被本节推翻的早期结论
> 已在对应位置标注「⤴ 已由 §12 更新」。

### 12.1 参数现值：**不新增 ORM 字段，每次推理实时推算**

**用户拍板**：

- **不加具体字段**（不新增 ORM 字段、不做迁移）；
- **每次推理时实时推算**；
- ⇒ 与现行做法一致（`observation` / `mold` 就是每次现算、不落库）。

⚠️ **机制约束（必须说清，否则会踩）**：
条件求值只能通过 `_resolve_field` 访问**字段取值表里的键** ⇒ **实时推算的结果必须放进字段取值表**（内存态），否则 `conditions` 引用不到。

⇒ ⇒ **准确说法**：**不落库、每次推理现算、进字段取值表（内存态）**。三者不矛盾。

### 12.2 「保压未开启」判据：两条路

| 路 | 形态 | 优点 | 代价 |
|---|---|---|---|
| **A 进字段取值表** | 实时推算成"启用段数"计数，放进 `current` 段 | `conditions` 直接可写 | **派生量进表** ⇒ 需论证豁免红线 |
| **B 场景守卫** | `ScenarioStrategy` 加 `guard` 字段（判据函数），与 `anchors.unlandable_params`（"落不了地"）**同构** | **红线不破**；"条件 = 数据可判定" / "守卫 = 代码可判定" 职责分开；**守卫失败原因能进留痕** | 要给场景加一个字段 + 守卫注册表 |

⇒ **建议走 B**（**用户已拍板：按 B**；实现细节由 agent 定，用户只看效果）：

- 红线（"派生量不进表"）针对的是**表里的派生量**；守卫在代码里，不在表里 ⇒ 不破；
- 守卫失败可留痕 ⇒ "因保压未开启，本场景不适用" ⇒ **这正是「思维链能表达『这一步不该调』」的出口**；
- 现有先例：`anchors.unlandable_params` 已是"判据函数"形态，只是**当前恒不触发**（编排层不传）。

⚠️ 前提：**"保压未开启"是合取判断**（"5 段全为 0"），而条件机制表达不了合取（且 `None` 的段取不到 ⇒ 反而在"没配保压"时判不出来）⇒ 无论走哪条路，**都需要一个专门的判定，不能靠拼条件**。

⚠️ **判据的最终口径（用户拍板，2026-11-27）**：**只看各段保压时间 `hold_t_*` 是否为 0** —— 保压靠时间与压力控制，**保压时间为 0 即代表未加保压**；不看 `hold_pres_*`、不看 `hold_stg`、不看 `None`。
⇒ ⇒ 因为"5 段全为 0"是合取、而条件机制表达不了合取 ⇒ 该判定**必须是一个专门函数**（守卫形态），**不得拼成多条条件**。
⇒ ⇒ 同时推出：**初始化默认不带保压 ⇒ `hold_t_*` 必须显式写 0**（不是"没有值"）⇒ 判据天然成立、无需特判。

✅ **2026-11-27 已实施（走 B）** —— 落地实测：

| 落点 | 内容 |
|---|---|
| **新建** `optimize_chain/guards.py` | `holding_disabled(fields)` —— 「保压未开启」判据；`HOLD_TIME_FIELDS`（各段保压时间字段名） |
| 改 `decide_adjustment.py` | `ScenarioStrategy` 加 `guard` 字段（判据函数）；`decide_strategy` 在**命中条件之后**再判守卫，不通过 ⇒ 跳到下一条场景；**决策说明**随方案流转（`AdjustmentScheme.scenario_reason` = 采纳理由 + `decision_notes` = 落选原因） |
| 场景清单 | `shrinking_first` 挂 `guard=holding_disabled`（**白名单全是保压组** ⇒ 保压没开就无从调起） |
| **候选层处置** | 保压未开启 ⇒ 保压候选（`hold_*`）进 `yield_criteria` 的 `YIELD_UNLANDABLE` 类（「本轮落不了地 ⇒ 让位」）⇒ **兜底场景与混合场景下也不会去调一个没开的保压**；让位理由进留痕 |
| 验收 | `pytest -q` 全仓 **321 passed**（= 315 基线 + 6 个新用例，零回归）；⚠️ **2026-11-30 修正**：本条验收时「初始化恒带保压 ⇒ 守卫与候选处置恒不触发」——T12 落地后初始化**默认不带保压** ⇒ 守卫**会**触发（见 §12.11） |

**取值规则（实现时明确的三类）**：

| 各段保压时间的取值 | 判定 | 动作 |
|---|---|---|
| 有段 > 0 | 保压已开启 | 放行 |
| 有段 = 0 且无段 > 0 | 保压未开启 | **拦下**（跳到下一条场景） |
| 各段都没值 | 无从判「未开启」 | **放行**（缺值不构成「未加保压」的证据） |

⚠️ **「全缺值 ⇒ 放行」是刻意选的**：保压时间缺值与「写 0」是两种状态；
判据只回答「明确写了 0 ⇒ 未加保压」⇒ **不据缺值改判据结果** ⇒ 存量数据（保压时间未填）行为不变。

### 12.3 保压推理：**从初始化算法抽出独立方法**（用户拍板）

**用户拍板口径**：

- 初始化算法目前是**一次性推理出所有变量** ⇒ 优化时若触发保压，**只需要补一个独立推理保压参数的方法**；
- 初始化侧也要考虑更新这段逻辑。

**核实的代码事实**（`backend/process/algorithms/expert/algorithm_engine.py`）：

| 块 | 位置 | 职责 |
|---|---|---|
| 保压压力 / 速度 / 时间的推导 | L2220–2286 | 推出"保压该是多少"（一段基准值） |
| `proc.hold_stg = 1` + `hold_*_steps` 赋值 | L2282–2286 | 写入 `ProcessParams` |
| `_apply_multi_holding` | L2805–2818 | 按段数把基准值**分配到 N 段**（`_MULTI_HOLD_COEF_MAP` 系数表） |

⇒ ⇒ **两段职责天然分层** ⇒ 抽出 `derive_holding_params(...)` 即可（⤴ **实施时收窄为 `derive_holding_time`**，见本节末尾）：

| 调用方 | 用途 |
|---|---|
| 初始化 | 推保压 → 分配到 N 段 → 落库 |
| **优化（触发保压时）** | **推保压 → 作为"开启保压"的基线** |

⇒ ⇒ **单一真相源**（同一个推理、两处调用）⇒ 与「机制优于代码」一致。
⇒ 推算输入边界清晰：family / bucket / thickness / gate_type / runner_type / runner_weight / mold_temp / `inj_pres_1st` / `max_hold_pres` / `max_hold_velo`（⤴ 后三个是压力 / 速度侧，**收窄后已不进保压时间**）。

⚠️ **2026-11-27 实施时收窄（用户拍板）**：**只抽「保压时间」，不抽压力 / 速度**。

| 项 | 收窄后的口径 |
|---|---|
| **为什么只抽时间** | 保压时间的推导**不依赖任何工艺参数**（只有 family / 壁厚 / 浇口 / 流道 / 模温 + 系数配置）⇒ **纯函数** ⇒ 同一组输入恒得同一结果 ⇒ 「参数调整过程中参数可能变更 ⇒ 取哪一份」的歧义**天然不存在** |
| **压力 / 速度不抽的理由** | 保压压力有**规则库来源**（L1 给的是**增量方向**而非绝对目标值）；保压速度走**设备上限校验**（L4）⇒ 二者都不需要「重新推理」 |
| **实际抽出什么** | `algorithms/expert/holding.py::derive_holding_time(HoldingTimeInput, coeffs) -> float`（单段基准值，秒） |
| **入参边界（收窄后）** | family / max_thickness / gate_type / runner_type / runner_weight / mold_temp + 三个制品级覆盖值 + `coeffs` ⇒ **零工艺参数** |

### 12.4 ⚠️ 修正：保压时间的物理推导**已经实现**

⇒ **更正本稿先前的说法**（"SK-01『由制品反推目标值』算法未落"）—— **不准确**。

`algorithm_engine.py` L2256–2280：

```
hold_time = 浇口凝固时间(family, bucket) × 5 维修正因子
            （Fourier 热扩散 t ≈ h² / α_eff；浇口 / 流道 / 模温 / 结晶修正）
            再 clamp 到 [hold_time_min_t, family 自适应上限]
```

⇒ 而 `shrinking_first` 场景的 `reason` 写"二段时间锚点是浇口封冻" ⇒ **锚点就在这段代码里**。

⇒ ⇒ **缺的不是"写一个推理"，而是"把已有的推理抽出来供优化时调用"** ⇒ 与 §12.3 完全一致。
⇒ ⇒ 且它天然是**口径**（目标值怎么算）⇒ L2 消费、L3 落地。

✅ **2026-11-27 已抽出** ⇒ 落点 `algorithms/expert/holding.py`（见 §12.10）。

### 12.5 初始化要支持「不带保压」（用户确认：目前**没做**）

- 现状：`proc.hold_stg = 1` + `hold_*_steps` **恒产出** + clamp ⇒ **默认必带保压**；
- 业务事实：**初始化支持带保压 / 不带保压两种**，对应客户实际应用场景；
- ⇒ 初始化侧要做：① 抽出 `derive_holding_params` ② 初始化加"要不要保压"的开关 ③ 优化时按需调用。
  ⤴ **实施状态（2026-11-30）**：① ✅ 已完成（收窄为只抽保压时间，见 §12.10）；② ✅ 已完成（T12，开关落在 `process_set.with_holding`，见 §12.11）；③ ✅ 已完成（优化链路补保压，见 §12.12）。

**用户拍板（口径已定）**：

- **目前没有具体判据**；
- **默认调机逻辑 = 初始工艺参数不加保压**；加保压是**额外需求**（为了用更少调机次数打出合格产品）；
- 若真有判据，那是「**用户能认定当前工艺没什么大问题**」⇒ 此时初始工艺有保压；
- 用户保证不了 ⇒ **为了科学、安全就不加保压**；
- ⇒ **实现口径：默认不加保压；给入参可选择是否带保压**；
- ⇒ **以后真有判据**（如"本次调优基于历史合格工艺参数"）⇒ 初始化加上保压是安全的 ⇒ 再补自动化即可。

⇒ ⇒ **推论（重要）**：初始化默认不带保压 ⇒ `hold_t_*` **显式写 0**（`hold_pres_*` / `hold_spd_*` 照常产出）
⇒ ⇒ 「保压未开启」的判据因此**天然就是"各段保压时间没有值 / 全为 0"** ⇒ 无需特判。
⇒ ⇒ 且与旧版一致（旧版 `SHRINKAGE` 且 `PT0 == 0` ⇒ 取初始保压参数）。

⚠️ **2026-11-30 现状**：开关**已实现**（`process_set.with_holding`，默认不产保压时间 ⇒ 各段 `hold_t_*` 显式写 0；保压压力 / 速度照常产出）⇒ 落地实测见 §12.11。

### 12.6 「保压重新推理」的原料：工艺条件快照够用（且有更直接的路）

**用户判断**：「我们当前新版本的架构是有**工艺条件 snapshot** 的，所以实施起来是非常 easy 的」⇒ **核实成立**。

**核实到的能力**（`backend/process/services/shared/spec_extract.py`）：

| 能力 | 位置 | 说明 |
|---|---|---|
| ORM 版取值器 | `extract_machine_info(condition)` / `extract_mold_info(condition)` / `extract_polymer_info(...)` | 优化链路**已经在用** |
| **快照版取值器** | `build_machine_info_from_snapshot(...)` / `build_mold_info_from_snapshot(...)` | **已存在**，可直接从 `ProcessCondition.process_context_snapshot` 重建 |
| 快照版的特殊补算 | `build_mold_info_from_snapshot` L363–370 | `runner_weight` ← `estimated_runner_weight`；`gate_radius` = 直径/2；`max_length` fallback |

⇒ ⇒ 保压推理所需输入（family / bucket / 壁厚 / gate_type / runner_type / runner_weight / mold_temp）**全部有来源** ⇒ **结论成立**。

⇒ ⭐ **但有更直接的一条路**：优化链路 `optimize_from_condition` **本来就在读 condition**
⇒ `parameter_optimize._resolve_infer_context` 已调 `extract_machine_info(condition_orm)` / `extract_mold_info(condition_orm)`
⇒ ⇒ **优化时就地用 ORM 上下文即可**（不需重建 snapshot）。

| 入口 | 保压推理的上下文来源 |
|---|---|
| `optimize_from_condition` | **当前 condition 的 ORM 上下文**（现成） |
| `optimize_from_provided`（纯推理） | **调用方传入**；若参数集来自别的 condition ⇒ 用快照版取值器重建 |

### 12.7 `scenario_code` 可以**降级** ⇒ 第 1 步实现**零迁移**

**用户原始论证**：「如果上一轮是出现 oversize 缺陷，但是是调的**保压相关参数**，说明上一轮是**按照保压的逻辑**调整的」

⇒ ⇒ **策略可以由「上一轮动了哪组参数」反推** ⇒ 而"上一轮动了哪些参数"正是 `history.last_action`（第 1 步就要加的）⇒

⇒ ⇒ **`scenario_code` 不是三态转移的必要输入** —— 它能被 `last_action` 覆盖。

⇒ **建议**：**第 1 步不做 `scenario_code`**（零迁移、零新字段）
⇒ 若后续发现"反推不够用"（同一场景动不同参数 / 不同场景动同一参数导致歧义）⇒ 再单独补一批。

⇒ ⇒ **第 1 步的三个待拍板因此全部消解**：
- #1 `scenario_code` ⇒ 降级为后续可选项
- #2 上一轮现象取法 ⇒ **取 `defect_feedbacks` 第一条**（与 `build_adjustments` 里 `defects` 的取法一致，**有先例**）⇒ 零成本；"存选取结果"作为后续可选项
- #3 组级聚合字段 ⇒ 已由"守卫"方案消解（§12.2）
- #4 `history.last_result` ⇒ **第 1 步不做**（可选量，且与 `tuning_result` 语义易混）

### 12.8 第 1 步形态再收敛

| 轴 | 字段 | 来源 | 成本 |
|---|---|---|---|
| 现象 | `defect_code` / `defect_level` | ✅ 已有 | — |
| 现象 | `defect_position` | `selected['position']` ✅ 现成未接 | 零 |
| 历史 | `history.tuning_result` | ✅ 已有 | — |
| 历史 | `history.advised_params` | ✅ 已有 | — |
| 历史 | **`history.last_defect`** | `parent_param_orm.tuning_record.defect_feedbacks[0]`（**第 N 轮**记录，已在手） | **零** |
| 历史 | **`history.last_action`** | diff(`record.previous_parameter`, `P_N` 当前快照）≡ `record.adjustments['changes']`（第 N 轮已结算） | **零** |
| 现状 | `observation.*` | ✅ 已有 | — |
| 现状 | **`current.*`**（参数现值 + 状态判定） | `P_N` 当前快照 | **零**（同上） |
| 现状 | **`machine.*`**（机台能力） | `machine_info` ✅ 编排层已在算 | **零** |

⇒ ⇒ **第 1 步 = 历史轴补齐 + 现状轴开两个新段；仍零行为变化、零额外 DB 查询。**
⇒ ⇒ **第 1 步完全不碰保压**（保压那套属第 2 步）。

#### 12.8.1 签名形态（**用户已拍板**）：收敛成 context dataclass

**拍板口径**：**不继续加散参，收敛成一个 context dataclass**。

**理由（硬约束）**：现 `collect_fields` **3 参**、`build_adjustment_scheme` **4 参**；
加历史轴 2 个原料即撞 `code-structure-standard.md` §4.5「参数 ≤ 5」与 §4.3 第 7 条
（「参数超过 5 个 ⇒ 改 dataclass 或拆」）。

**落点**：新模块 `backend/process/services/optimize_chain/context.py` ——
**零 ORM 的纯 dataclass**（不塞进已千行级的 `decide_adjustment.py`）。
⇒ 编排层 `parameter_optimize.py` import 它合法（`services/` 内同层调用，
与现有 `from .optimize_chain.decide_adjustment import build_adjustment_scheme` 同向）。

**契约草图**：

```python
@dataclass(frozen=True)
class AdjustmentContext:
    """L2 裁决的输入上下文 —— 只装「原料」，不含 ORM 实例、不含派生判断。"""

    feedback: Mapping[str, Any]                      # 已整理的缺陷反馈（含 defect_selection 留痕）
    mold_info: Mapping[str, Any]                     # 模具上下文（total_product_weight 等）
    machine_info: Mapping[str, Any]                  # 机台能力（上限等）
    current_params: Mapping[str, Any]                # 当前参数现值（P_N 标量快照）
    last_advised_params: Sequence[str] = ()          # 上一轮实际落地的参数
    last_defect: Optional[Mapping[str, Any]] = None  # 上一轮现象 {code, level, position}
    last_action: Optional[Mapping[str, Any]] = None  # 上一轮动作 {参数名: {before, after, direction}}
```

**入口签名**（两个函数都降到 ≤ 2 参）：

```python
def collect_fields(ctx: AdjustmentContext) -> Dict[str, Any]: ...
def build_adjustment_scheme(
    recommendations: List[Dict[str, Any]],
    ctx: AdjustmentContext,
) -> AdjustmentScheme: ...
```

⚠️ **四个必须写进契约的细节**：

| 项 | 说明 |
|---|---|
| `last_action` **必须是 dict，不能是 list** | `tuning._diff_snapshots` 返回 **list**（`[{'param':…, 'before':…, 'after':…, 'direction':…}]`）⇒ 编排层**必须转成以参数名为键的 dict**；否则 `_resolve_field` 取不到（**只走映射、不支持下标**） |
| `last_action` **实时 diff**（⤴ 草稿写错，已实现校正） | OLD 侧 = `TuningRecord(P_N).previous_parameter`（父轮派生时的快照），NEW 侧 = P_N 当前快照 ⇒ `tuning.build_last_action()` 一个函数完成（diff + list→dict 转换） |
| `last_defect` **取本轮反馈的第一条**（⤴ 草稿写错，已实现校正） | **不是**从库里读 `TuningRecord.defect_feedbacks` —— 那是**本轮落库时**才写入，而 L2 裁决发生在落库**之前** ⇒ 读不到；**本轮反馈的缺陷第一条**才是同一个量（零成本、零时序问题） |
| `current_params` **不含 ORM 实例** | 只传 dict（编排层的 `baseline` = P_N 现值 + 本次人工覆盖）⇒ 不跨层传 ORM（`code-structure-standard.md` §五） |

> ⤴ **草稿里那两处「零额外计算 / 直接读 `adjustments['changes']`」是错的** ——
> `adjustments` 由 `build_adjustments` 在**轮次结算（落库）时**写入，
> **裁决时刻它还是初始值（空）** ⇒ 读不到。
> ⇒ 本稿 §2.3 第 2 条早就写对了（“**不是** `adjustments` —— 后者…L2 读到的是空”），
> §12.8.1 当时与它冲突 ⇒ **以 §2.3 为准**。

**不引入新依赖** ⇒ `dataclasses` 是标准库 ✅ 合规。

**调用方改造点**（编排层 `parameter_optimize.py`）：

1. 取 `parent_param_orm` 的调参记录 ⇒ 算 `last_action`（实时 diff）；
2. 从**本轮反馈**取 `last_defect`（缺陷第一条，算法形态）；
3. 拼 `AdjustmentContext`（`current_params` = 本轮 `baseline`）；
4. `build_adjustment_scheme(recommendations, ctx)`。

⇒ **L2 侧零 ORM、零模型改动、零迁移**。
⇒ 纯推理入口 `optimize_from_provided`（无父轮）⇒ 历史三件套传空
⇒ 字段取值表里这些键**根本不存在** ⇒ 条件引用不到 ⇒ **不命中**（与 §7.5 降级路径一致）。

#### 12.8.2 落地实测（2026-11-27 第 1 步已实施）

| 落点 | 内容 |
|---|---|
| **新建** `backend/process/services/optimize_chain/context.py` | `AdjustmentContext` + `AdjustmentHistory`（**零 ORM 纯 dataclass**，不 import model / Django） |
| 改 `decide_adjustment.py` | `collect_fields(ctx)` / `build_adjustment_scheme(recommendations, ctx)`；字段取值表新增 `defect_position` / `machine` / `current` / `history.last_defect` / `history.last_action` |
| 改 `tuning.py` | 新增 `build_last_action(parameter)`（diff + list→dict，**快照与 diff 的真相源就在这里**） |
| 改 `parameter_optimize.py` | 新增 `_load_adjustment_history(parent_param, feedback)`；`_infer_kernel` 的 `last_advised_params` → `adjustment_history`（**参数量不变**） |
| 验收 | `pytest` **315 passed**（与实施前基线一致 ⇒ **零行为回归**）；**未改任何场景的 `conditions`** ⇒ 裁决输出逐条不变 |

**签名形态的一处偏离**（拍板的是「收敛成 context dataclass」，实现时做了分组）：

```
AdjustmentContext
├── feedback / mold_info / machine_info / current_params   # 本轮原料
└── history: AdjustmentHistory                             # 上一轮三件套（分组）
    ├── advised_params / defect / action
```

⇒ **信息位与拍板草图完全一致**（7 个），只是把三个历史位收进一个子结构 ——
因为编排层要把它们**从 DB / feedback 里取出来**再交给内核，单独成类让
“取数”与“交数”各有落点。

### 12.9 ⚠️ 更正：轮次与记录的对应关系（第 1 步的取数依据）

**先前判断有误**：曾以为需要读 `P_{N-1}.tuning_record` ⇒ **实际不需要**。

**代码事实**（`parameter_optimize.py`）：

| 事实 | 位置 | 含义 |
|---|---|---|
| `parent_param` = 「**本次提交反馈的那一轮**」= 第 N 轮 | `_record_tuning_round` L946 注释 | **不是**"上一轮已完成的轮次" |
| 缺陷反馈写进 **`parent_param`** 的 record | L1201–1205 | `TuningRecord(P_N).defect_feedbacks` = **产生本轮调整的现象** |
| 新轮的 record 带 `previous_parameter = snapshot(parent_param)` | `_create_new_round` L1125–1131 | `TuningRecord(P_N).previous_parameter` = `snapshot(P_{N-1})` ⇒ **第 N 轮动作的 OLD 侧** |
| `record.adjustments = build_adjustments(record)` | 轮次结算时 | 第 N 轮结算后 ⇒ `adjustments['changes']` = **第 N 轮动作**（P_{N-1} → P_N） |

⇒ ⇒ **在第 N+1 轮调参时（也就是本轮），"上一轮"三件套全在 `parent_param_orm` 手上**：

| 要的量 | 数据源 | 成本 |
|---|---|---|
| 上一轮现象 | **本轮反馈的缺陷第一条**（算法形态）—— ⤴ **不是** `record.defect_feedbacks`（那是落库时才有） | **零** |
| 上一轮动作 | diff(`record.previous_parameter`, `P_N` 当前快照) —— ⤴ **不等于** `record.adjustments['changes']`（同上） | 一次 `TuningRecord` 查询 |
| 上一轮结果 | `feedback.tuning_result` ⇒ `history.tuning_result`（已在；⚠️ 库内 `record.result` 词表不同） | **零** |

⇒ ⇒ **无需读 `P_{N-1}` 的调参记录，无需额外跨轮查询。**

⚠️ **已知盲区（当前不阻塞）**：`_diff_snapshots` **只比两边都存在的键**，而 `snapshot_parameter` **跳过 None**
⇒ ⇒ 「**某字段被清空**」（如 30 → None）在 diff 里不出现 ⇒ **D 型回撤（关掉保压）从 diff 里看不见**。

⇒ **但 D 型回撤当前不需要这个信息**：「保压未开启」由**当前态**（`current` 段里各段保压时间没有值 / 全 0）直接可判 ⇒ **盲区不阻塞**。
⇒ ⇒ 若将来要判"保压曾经有、现在被关了" ⇒ 需处理 None 快照（改 `snapshot_parameter` 语义 **或** 新增完整快照列）⇒ 届时单独评估向后兼容。

### 12.10 P3 落地实测（2026-11-27，第 2 步的前置已实施）

**拍板结果**：P3 = **只抽「保压时间」**（不抽压力 / 速度）⇒ 落点
`backend/process/algorithms/expert/holding.py` ⇒ **初始化侧改调它** ⇒ 全局一份公式。

| 落点 | 内容 |
|---|---|
| **新建** `algorithms/expert/holding.py` | `HoldingTimeInput`（frozen dataclass）+ 6 个保压查表 helper + `derive_holding_time(inp, coeffs) -> float`（**纯函数、零 ORM、零工艺参数**） |
| 改 `algorithms/expert/helpers.py` | 新增 `get_thickness_bucket(max_thickness, c_inj, override)`（**注射段与保压段共用** ⇒ 落公共工具模块） |
| 改 `algorithms/expert/algorithm_engine.py` | 保压时间段改调 `derive_holding_time`；删 7 个已搬走的 `_get_*`；**删死代码 `_calc_hold_time`** |
| 改 2 个 smoke 脚本 | `verify_hold_time_smoke.py` / `verify_hold_velo_smoke.py` 调用点改模块级函数 |
| 验收 | `pytest -q` 全仓 **315 passed**（`tests/` 子集 **260 passed**）⇒ **= 基线、零回归**；`verify_hold_time_smoke` **17/0**；`verify_hold_velo_smoke` **21/0**；其余 8 个 expert smoke 全通过 |

#### 12.10.1 抽出的算式（逐项与原实现一致 ⇒ 零行为变化）

```
hold_time_raw = freeze_t(family, 壁厚桶)      # 浇口封冻时间
              × gate_factor(gate_type)         # 浇口修正
              × runner_factor(runner_type, w)  # 流道修正
              × mold_temp_factor(mold_temp)    # 模温修正
              × cryst_kick(family)             # 结晶拉长
hold_time = max(hold_time_min, min(raw, family_hold_time_max))
```

⚠️ **日志格式刻意保持与原 engine 一致** ⇒ smoke 脚本的日志断言（`family=PET` / `level=family_bucket` / `level=ultra_high`）仍然成立。

#### 12.10.2 为什么「专门推理一遍保压」没有取值歧义

> **用户原话（2026-11-27）**：「旧版本是暂存参数……旧版本也有一个实现机制就是重新推理一遍，
> 但是其实也有歧义，因为我们参数调整的过程中可能有变更，不一定一致，所以还是专门推理一遍保压还是更准确一点」

⇒ 「重新推理时该取哪份参数」这个歧义，**在保压时间上不存在**：

| 判据 | 核实结果 |
|---|---|
| **推导依赖工艺参数吗** | **零依赖** —— 只用 family / 壁厚 / 浇口 / 流道 / 模温 + 系数配置 ⇒ **纯函数** ⇒ 同一组输入恒得同一结果 |
| **模温取值有歧义吗** | **无** —— `ProcessParameter` ORM **没有模温机字段** ⇒ 取材料推荐值 `recommend_mold_temperature` |
| **系数从哪来** | `InitRuleMatcher(company_id).match({machine, material, mold, process_set})` ⇒ 优化链路可复用**同源同规则库**的系数 |
| **架构上保压能否走锚点传导** | **不能** —— `consistent_params.py` 无 G5（保压组）⇒ 保压各段独立、无锚点关系 ⇒ 本就不在 L3 锚点传导框架内 |

⇒ ⇒ 「保压时间 = 纯函数」这个事实同时回答了两件事：
① **为什么要专门推理**（不在锚点传导框架内）；② **为什么没有取值歧义**（零工艺参数依赖）。

#### 12.10.3 刻意决策

| 决策 | 内容 |
|---|---|
| **不抽压力 / 速度** | 保压压力走**规则库**（L1 给的是增量方向）；保压速度走**设备上限校验**（L4）⇒ 二者不需要「重新推理」 |
| **删死代码 `_calc_hold_time`** | 旧版 GATE_* 兜底公式，**零调用点** ⇒ 删除 ⇒ 保压时间不再有两份公式 |
| **不留转发层** | 7 个 helper **直接搬走**（符合 `archive/adjustment-scheme-handoff.md` L35「不存在转发层」） |
| **入参用 dataclass** | 字段 9 个 >「参数 ≤ 5」红线 ⇒ `HoldingTimeInput` 承载（与第 1 步 `AdjustmentContext` 一致） |
| **初始化改调** | **公式只有一份** ⇒ 初始化侧改为调 `derive_holding_time`（行为不变，用 `verify_hold_time_smoke.py` 回归） |

⚠️ **本轮未做**（属第 2 步 / T12 / T14）：

- **初始化「要不要保压」的开关**（T12）—— ✅ **2026-11-30 已完成**（见 §12.11）；
- **「保压未开启」场景守卫**（T14）—— ✅ **2026-11-27 已完成**（见 §12.2：场景守卫 + 候选层处置）；
- **优化链路调用 `derive_holding_time`** —— 本轮只把方法抽出并让初始化改调，优化侧调用留到第 2 步。

---

### 12.11 表 A 的定位修正（2026-11-30）＋ T12 落地实测

#### 12.11.1 表 A 不是「必补的中间层」

**用户口径（原话）**：

> 每个策略的逻辑都是先判断场景，其实你说的 缩水 ⇒ 调保压 也是一种策略，
> 只是优先级的场景适配度的问题，策略可以复杂可以简单，
> 重要的在于 调剂策略思维链和螺旋处理这部分

⇒ **修正**：

| 原写 | 修正为 |
|---|---|
| 表 A = 「现象 → 成因」**中间层**（缺了就是缺陷） | 表 A = **场景清单的增补依据** —— 「现象 → 场景」两层跳本身是一种合法策略形态（简单策略）；要区分同一现象的不同成因时，再按成因拆成更细的场景（复杂策略） |
| 第 2 步给骨架 ⇒ 第 3 步无从挂载 | 第 2 步**不阻塞**第 3 步 ⇒ **第 3 步（思维链 + 螺旋）权重上调** |

⇒ **「简单策略」不是缺陷，是取舍** —— 差别在**场景适配度**（这个现象该不该这么调），
不在「层数」。⇒ 表 A 的产出形态随之变轻：**不新建层，只增补场景条目**。

⚠️ **不受影响的部分**：表 B（工序段 → `exit_conditions`）仍是第 3 步的挂载点 —— 「上一段做完了才进下一段」是**机制**（螺旋），不是策略粒度问题。

#### 12.11.2 T12 落地实测（初始化默认不带保压）

| 项 | 内容 |
|---|---|
| **开关位置** | `process_set.with_holding`（**可选键**，缺省 = 不带）⇒ 前端不传即默认行为；**API 侧已在 `ProcessSetSchema` 登记**（`Optional[bool]`，默认 `False`）⇒ 显式传 `true` 才带保压 |
| **API 边界** | ⚠️ `ProcessSetSchema` **必须登记**该键 —— `BaseSchema` 的 `extra="ignore"` 会**静默丢弃**未登记的键（不报错、不生效）⇒ 已登记于 `schemas/initialization.py` + `tests/pytest/test_holding_switch_api.py` 钉死三态（传 `true` / 传 `false` / 不传） |
| **默认行为** | 不传 ⇒ **不产保压时间** ⇒ 各段 `hold_t_*` **显式写 0**（= 保压未开启，§12.2 判据天然成立） |
| **压力 / 速度** | **照常产出**（保压没开不代表将来不开 ⇒ 压力/速度先备着，将来开保压只需给时间） |
| **落点** | `algorithms/expert/process_set.py`（字段登记 + 默认值 `False`）<br>`algorithms/expert/algorithm_engine.py`（保压时间推导前置开关） |
| **越限风险** | **无** —— `judge_param_validity` 的实际调用点**都不传 `windows`**（工艺窗口检查未接线），且保压时间不在 `LIMIT_SOURCES`（无机台上限项）⇒ 写 0 **不阻断**任何流程 |
| **存量影响** | **零** —— 只影响**新建**参数；存量参数与优化链路不变 |
| **验收** | `pytest -q` 全仓 **326 passed**（零回归，= 321 + 5 个 API 边界新用例）；`verify_hold_time_smoke.py` **20 passed / 0 failed**（新增场景 D：默认各段 0 + 保压压力照常 57.59MPa；显式打开 ⇒ 295.48s）；`verify_hold_velo_smoke.py` **21 passed / 0 failed**（守恒检验 v×t 仍成立）；**API 边界端到端实测**：请求体 `process_set: {"with_holding": true}` ⇒ 清洗后 `with_holding=True` ⇒ 算法层产出保压时间 `[15.18]s` |

⚠️ **`fill_defaults` 的 falsy 覆盖对布尔 `False` 安全** —— 它只改 falsy 值 ⇒ 用户显式传
`with_holding=True` 不会被改回 `False`（已在 smoke 场景 D2 验证）。

⚠️ **「保压未开启」链路的完整闭环（现已打通，2026-11-30 按 §12.12 扩写）**：

```
初始化默认不产保压时间（hold_t_* = 0）
  ⇒ 优化时守卫拦下「纯保压场景」（§12.2）
  ⇒ 保压候选让位（§12.2 候选层处置）
  ⇒ 「缩水」轮次不会去调一个没开的保压
  ⇒ 但「把保压开起来」是另一条路（§12.12）：
    缩水轮次先按 expert 规则库**重新推理**出保压时间
    ⇒ 用 holding_enable 口径落到 hold_t_1..N ⇒ 保压就此开启
```

⇒ **两条路互斥**：「调一个已经开着的保压」（`shrinking_first`）与
「把没开的保压开起来」（`holding_enable_first`）⇒ 由守卫二选一。

### 12.12 优化链路补保压（缩水场景自动开保压）✅ 已实施（2026-11-30）

#### 12.12.1 问题与拍板口径

**问题**：初始化侧已能产保压（`process_set.with_holding`，§12.11），但
`derive_holding_time` 全仓只有 `algorithm_engine.py` 一处调用 ⇒ `optimize_chain/`
内**无保压时间重推** ⇒ 「系统推荐工艺（初始化不带保压）」这条入口遇到缩水时
**没法靠加保压解决**（§12.3-③ 未做）。

**目标**：优化链路在「缩水类缺陷 + 保压未开启」时，**用 expert 规则库重新推理**出
保压时间，落到各保压段；初始化与优化共用同一份推理 ⇒ **数值一致**。

**用户拍板的三条口径**（2026-11-30）：

| 决策点 | 选择 | 理由 |
|---|---|---|
| 场景形态 | **新增独立场景** `holding_enable_first` | 不改 `shrinking_first` 守卫、不只放开 veto ⇒ 两条路径互不影响 |
| 系数通道 | **service 层加载 expert 规则库** | 不重跑整个初始化引擎、不把公式搬进 fuzzy 库 |
| 落地范围 | **只写保压时间** | `hold_pres_*` / `hold_spd_*` / `hold_stg` 保持库中现值 |

⇒ **第四条（本轮实施中定的）**：**算不出保压时间计划 ⇒ 场景不适用**
（见 §12.12.4）。

#### 12.12.2 四层落点

| 层 | 落点 | 做什么 |
|---|---|---|
| **expert 侧**（批次 1） | `algorithms/expert/holding.py` + `algorithm_engine.py` | 迁入 `MULTI_HOLD_COEF_MAP`（避免循环依赖）+ 新增 `build_holding_time_input` / `split_holding_time_steps` / `derive_holding_time_steps`；engine 改调 `build_holding_time_input`（**数值逐位不变**） |
| **service 侧**（批次 2） | 新增 `services/shared/holding_plan.py` | 按 **optimize 口径**（键 = ORM 属性名）取原料 → 键名对齐一次 → `derive_holding_time_steps`（系数走算式内置默认，**不查规则库**）⇒ 产出 `{'hold_stg' / 'base_time' / 'steps'}` |
| **L2**（批次 3） | `optimize_chain/guards.py` + `decide_adjustment.py` | 新增场景 `holding_enable_first`（自带候选 `hold_t_1`）+ 守卫 `holding_enable_applicable` + `holding_veto` 加豁免通道 |
| **L3**（批次 4） | `optimize_chain/consistent_params.py` + `anchors.py` | 新增口径 `holding_enable`（`anchors.HOLDING_ENABLE_MODE`）⇒ 把计划的各段值写到 `hold_t_1..N` |
| **编排层** | `services/parameter_optimize.py` | `_infer_kernel` **预处理层算一次**计划（两个入口共用）⇒ 经 `AdjustmentContext.holding_plan` 传给 L2 / L3 |

⚠️ **原料口径（2026-12-03 修正）** —— 优化链路的 `mold_info` / `polymer_info` 是
**optimize 口径**（键 = ORM 属性名：`max_wall_thickness` / `recommended_mold_temp`），
保压推导算式读的是**业务命名**（`max_thickness` / `recommend_mold_temperature`）
⇒ **只在 `holding_plan.build_holding_plan` 里对齐一次**（`runner_weight` 已补进
`OPTIMIZE_MOLD_INFO_FIELDS`）⇒ 两条算法线**不互相 import 字段契约**。

> **原口径（已作废）**：优化侧按 expert 口径 ORM 直取原料 + `InitRuleMatcher` 匹配系数。
> 作废原因：① 原料本就该由 optimize 自己的 specs 声明（不该引入 expert 契约）；
> ② 实测规则库对保压时间**无数值影响**（只命中无条件 DEFAULT 规则）⇒ 查规则库是白查。

#### 12.12.3 口径表（新增第三行）

| 口径 | 常量 | 求解器 | 适用字段 | 物理含义 | 依赖物理模型 |
|---|---|---|---|---|---|
| `fill_ratio` | `anchors.FILL_RATIO_MODE` | `consistent_params.resolve_fill_target` | `met_end_pos` | 重量比例 → 注射行程 | 依赖 |
| `step_down` | `anchors.STEP_DOWN_MODE` | `consistent_params.resolve_step_down` | 任意非派生量 | 当前设定 × (1 − 步长) | 不依赖 |
| **`holding_enable`** | **`anchors.HOLDING_ENABLE_MODE`** | **`consistent_params.resolve_holding_enable`** | **`hold_t_1..N`** | **重新推理的保压基线**（不是现值 + 增量） | **依赖（expert 保压算式）** |

⇒ `holding_enable` 与其它口径的**本质差别**：目标值**不是从现值推出来的**，
而是**重新推理**的 —— 保压没开时压根没有现值，「现值 + 增量」无从谈起。

#### 12.12.4 与既有场景的关系

| 轮次形态 | 命中场景 | 说明 |
|---|---|---|
| 缩水 + **保压未开启** + **计划算得出** | `holding_enable_first`（`priority=22`） | 把保压时间补出来 ⇒ 保压就此开启 |
| 缩水 + **保压已开启** | `shrinking_first`（`priority=20`） | 调已存在的保压（既有行为，不变） |
| 缩水 + 保压未开启 + **计划算不出** | 落 `default_one_adjust` | **行为与实施前完全一致**（不臆造保压时间） |
| `optimize_from_provided`（纯推理入口） | 同上 | 原料由调用方直传 ⇒ 缺壁厚 / 缺材料推荐模温 ⇒ **算不出计划** ⇒ 场景不适用 ⇒ 保压保持原状 |

⚠️ **「算不出计划 ⇒ 场景不适用」是刻意选的**（而不是「解不出来就静默不动」）——
两者处置不同：

- 「解不出来就不动」⇒ L3 一个字段不写 ⇒ 保留项有值但零变化 ⇒ **撞零落地守卫**
  ⇒ 抛「本轮调整无法落地」⇒ **白跑一轮并中断用户轮次**；
- 「场景不适用」⇒ L2 记一条守卫说明 ⇒ 落回兜底场景 ⇒ **与实施前零差异**。

⇒ ⇒ 因此「能否算出目标值」**提前到 L2 守卫层**判（`holding_enable_applicable`
= 保压未开启 **且** 计划可用），L3 只管「有计划就写、无计划就不动」。

⇒ **让位豁免**：`holding_veto` 新增 `exempt_fields` ⇒ 命中场景自带的候选
（`hold_t_1`）不参与让位（保压没开正是它要解决的事）；其它场景的保压候选照常让位。

⇒ **优先级 22 的理由**：两条路径**互斥**（一条要未开启、一条要已开启）⇒ 顺序不影响
命中结果；排在 `shrinking_first`(20) **之后** ⇒ 「保压已开启」那轮不留多余的守卫记录。

#### 12.12.5 验收

| 项 | 数字 |
|---|---|
| **全仓回归** | `pytest -q` **339 passed**（= 实施前 326 + 本轮新增 13 ⇒ **零回归**） |
| **初始化侧数值不变** | `verify_hold_time_smoke.py` **20 / 0**；`verify_hold_velo_smoke.py` **21 / 0**（批次 1 的「数值逐位不变」验收） |
| **两侧数值一致** | `tests/pytest/test_holding_plan.py`：**optimize 口径的三维上下文 ⇒ 优化链路的保压计划各段 == 初始化（`with_holding=true`）各段**（逐位相同，2 段 / 单段 / 段数越界回落三例） |
| **计划不可得 ⇒ 不臆造** | 缺壁厚 / 缺推荐模温 / 空原料 ⇒ 计划为 `None`（3 例） |
| **L2 裁决** | 保压未开启 ⇒ 命中 `holding_enable_first`；保压已开启 ⇒ 仍命中 `shrinking_first`；无计划 ⇒ 场景不适用；`hold_t_1` 不被 veto（4 例） |
| **L3 落地** | 有计划 ⇒ `hold_t_1..N` 被写；无计划 ⇒ 一个字段都不动（3 例） |

#### 12.12.6 遗留

| 项 | 说明 |
|---|---|
| **规则库对保压时间无数值影响** | 规则条件路径是 `polymer.abbreviation` / `product.gate_type`，而 context 键名是 `material` / `mold` ⇒ 实际只命中**无条件 DEFAULT 规则** ⇒ 两边数值一致 ⇒ **优化侧不查规则库**（2026-12-03 口径修正）；初始化侧保持同构 context 不修（修会改动初始化行为，超出本轮范围） |
| **保压计划依赖原料齐备，与入口无关** | 两个入口共用 `_infer_kernel` ⇒ 计划都在**预处理层**算一次；`optimize_from_provided` 的原料由调用方直传，缺壁厚 / 缺材料推荐模温 ⇒ 算不出 ⇒ 保压保持原状（该入口目前无 HTTP 路由） |
| **段数来源** | baseline 的 `hold_stg` 可能为 `None` ⇒ 按 **1 段**处理并留痕，不臆造段数 |
| **L4 窗口未接线** | 优化链路 `judge_param_validity` 只传 limits、不传窗口 ⇒ 新写的 `hold_t_*` 不会被工艺窗口拦（与既有保压时间同待遇） |

---

### 12.13 落选说明通电（`decision_notes` 进载荷 + 落库）＋ `source_type` 取值域收敛 ✅ 已实施（2026-11-30）

#### 12.13.1 问题与拍板口径

**问题**（两处缺口，同源）：

| 缺口 | 现象 | 后果 |
|---|---|---|
| **④ 让位 / 暂缓不可见** | L1 建议能挂裁决状态（`decision_status` / `decision_reason`），但**场景自带候选**与**被守卫拦下的场景**完全不可见 | 工艺员只看到「调了 `inj_pres_1`」，看不到「为什么没调 `hold_t_1`」 |
| **⑥ `decision_notes` 只活在内存** | `AdjustmentScheme.decision_notes` 有值，但**载荷没有、库里没有** | 落选说明随进程退出而丢失 |

⇒ ④ 的载体就是 ⑥ ⇒ **合并成一条链路**做。

**⑦ `source_type='none'` 是域外值**：`_build_suggestion_payload` 在「引擎零产出但有建议」时记 `'none'`，
而 `'none'` **不在** `Recommendation.SOURCE_TYPE_CHOICES` 里（Django 的 choices 不拦 `save`
⇒ 库能存 ⇒ 域外值静默存在）。

**拍板口径**（2026-11-30）：

| 决策点 | 选择 | 理由 |
|---|---|---|
| ④⑥ 关系 | **合并成一条链路** | ④ 的载体就是 ⑥ |
| ⑦ 解法 | **不是把 `'none'` 补进 choices，而是让 `'none'` 不再产生** | 见 §12.13.2 |
| ⑦ 新取值 | **`'strategy'`（调机策略）** | 引擎没出声、建议只可能来自 L2 场景自带候选 ⇒ 语义最贴切 |
| 存量 `'none'` | **回显处归一**（`'none'` → `'strategy'`） | `AlterField` 不动存量行 ⇒ 库里旧行仍是 `'none'` |

#### 12.13.2 「让 `'none'` 不再产生」的推导

引擎零产出时，L2 会用**场景自带候选**补出建议 ⇒ ⇒ 此时**有建议** ⇒ ⇒ 来源**必然**是
「调机策略」⇒ ⇒ `'none'`（无来源）在「有建议」的前提下**逻辑上不可能** ⇒ ⇒ 记 `'strategy'`。

⚠️ **边界的实际含义**：引擎零产出 **且** L2 零保留项 ⇒ 整轮 fail-fast
（`BizException("推荐算法暂不可用")`）⇒ **那一帧没有载荷** ⇒ notes 也无处可挂
⇒ **最需要说明的那一帧（引擎沉默 + 场景全被拦下）恰恰整轮不存在** ⇒ 落选说明的可见性天然有上限（既有行为，非缺陷）。

#### 12.13.3 落点

| 层 | 落点 | 做什么 |
|---|---|---|
| **载荷** | `services/parameter_optimize.py::_build_suggestion_payload` | 三个返回点（两个早退 + 末尾）都带 `decision_notes` |
| **落库** | `models/recommendation.py::Recommendation.decision_notes`（JSONField）+ 迁移 `0022` | 随建议落库 ⇒ 历史轮次回显也有 |
| **历史侧出口** | `build_recommendation_suggestion` | notes 透出 + `'none'` → `'strategy'` 归一 |
| **前端** | `PreviousSuggestion.vue`（当轮展示）+ `OptimizationCreate.vue` / `TuningHistoryDrawer.vue`（历史回显）+ `types/optimization.ts` / `api/index.ts`（类型） | 「未适用的其它方案」区块 |

⇒ **顺手收敛规范违规**：`Recommendation` 加字段会让 `_record_tuning_round` 变成 8 个参数
（规范 §4.5：单函数参数 ≤ 5，超了改 dataclass）⇒ 用 frozen dataclass `_RoundSuggestion`
把「内容 + 来源类型 + 落选说明」三件收敛成一个 ⇒ **参数 7 → 6**（不是在存量坏味道上加第 8 个）。

#### 12.13.4 验收

| 项 | 数字 |
|---|---|
| **全仓回归** | `pytest -q` **286 passed**（= 实施前 285 + 本轮 1 新用例 ⇒ **零回归**） |
| **迁移完整性** | `makemigrations --check --dry-run` ⇒ **No changes detected** |
| **前端类型** | `vue-tsc --noEmit` 通过 |
| **前端 lint** | 本批改动的 5 个文件 **0 error**（全量 44 error 在未触碰的别的文件 ⇒ 既有 lint 债） |
| **新口径护栏** | 「引擎零产出 + 有建议」⇒ `source_type == "strategy"`（不是域外值 `'none'`） |

#### 12.13.5 遗留

| 项 | 说明 |
|---|---|
| **落选说明的可见性有上限** | 引擎沉默 + 场景全被拦下 ⇒ fail-fast ⇒ 整轮不存在 ⇒ notes 无处可挂（既有行为） |
| **`to_trace()` 尚未接线** | `AdjustmentScheme.to_trace()` **当前全仓无调用方** ⇒ **保留**作第 3 步思维链的**预留落点**（2026-11-30 拍板）⇒ 详见 `adjustment-scheme-step3-questions.md` §Q5 |
| **前端没看到「口径名」** | `target_modes`（如 `step_down`）只在 `to_trace()` 里 ⇒ 工艺员看不到「这个 57 是按什么口径算出来的」⇒ 候选：随第 3 步一起接 |
