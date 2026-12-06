# 未决口径与待办 · 实时文档

> 本文是**未决事项的唯一实时文档**：还没拍板的口径 + 调机思维链环节模型的待办。
>
> 章节：
>
> - **未决口径清单** —— 问题 + 影响面 + 关联代码位置
> - **调机思维链 · 环节模型与待办** —— 链的形状、现状映射、待办清单

> **口径拍板后**：把条目移出本文 → 在对应代码处落注释 → 若涉及对外契约，同步改
> [`optimize.md`](optimize.md)。

---

## 未决口径清单

> **本文只列「还没拍板的事」** —— 每条 = 问题 + 影响面 + 关联代码位置。
> 不含推导过程与历史讨论（原讨论稿已清理，过程见 git 历史）。
>
> **口径拍板后**：把条目移出本文 → 在对应代码处落注释 → 若涉及对外契约，同步改 `docs/optimize.md`。

---

### 一、需业务拍板

#### Q1 · L2 参数组级次序配置层

- **问题**：是否要独立的「参数组级」配置层？现状 —— 组级次序只写在场景旋钮链里（如 `filling_stage_first` 把「胶量端 → 保压 → 熔体侧 → 料筒温度」排进旋钮链），没有独立的组级配置层。
- **影响面**：L2 裁决顺序、建议分组展示。
- **关联代码**：`backend/process/services/optimize_chain/decide_adjustment.py`

#### Q2 · L2 条件式让位的前提判据（**已收窄**）

- **问题**：让位（`yielded`）的前提判据用什么？现状取「阶段达成信号」，但该信号在当前架构下**恒不触发** ⇒ 需另定判据（阶段准入 / 参数×缺陷派生量表）。
- **⚠️ 收窄（2026-11-27 核销）**：原表述「让位机制实际不生效」**过宽** —— 实际是**六类让位理由里四类能正常触发**：

  | 理由 | 触发条件 | 现状 |
  |---|---|---|
  | 全局禁入项 | 候选在禁入清单 | ❌ **禁入清单为空 ⇒ 不触发**（2026-12-01 清空） |
  | 上轮没改善 | `history.tuning_result ∈ (unchanged, ineffective)` 且有 `history.advised_params` | ✅ 可触发 |
  | 本场景不允许 | 候选不在白名单 | ✅ 可触发 |
  | 名额已满 | 保留数超名额（各场景 `max_items=1`） | ✅ 可触发 |
  | 目标已达成 | `satisfied` 非空 | ❌ **恒空 ⇒ 不触发** |
  | 本轮落不了地 | 候选落不了地（保压未开启 / 表外字段） | ✅ 可触发 |

  ⇒ ⇒ 真正待定的只剩**「目标已达成」一类**（它的判据源还没定）。
- **影响面**：四类让位已能产生 `decision_status='yielded'`；缺的是「目标已达成」一类。
  （⚠️ 2026-11-30 修正：「本轮落不了地」原先靠编排层传参、实际恒不触发，
  现已把判据挪进**裁决层内部现算**（`judge_candidates`）⇒ 必传 ⇒ 可触发。）
- **关联代码**：`backend/process/services/optimize_chain/decide_adjustment.py`

#### Q3 · feedback 评估节奏

- **问题**：离线？周期性？多久回看一次？（回看所需字段已具备）
- **影响面**：规则迭代 / 训练样本闭环节奏。
- **关联代码**：`backend/process/services/tuning.py`（`build_adjustments`）、规则晋升链路

#### Q4 · L2 优先级顺序

- **问题**：「充填 → 保压 → 其他」的顺序是否确认？现状只做「场景旋钮链 + 名额」，组级次序未做。
- **影响面**：建议采纳顺序。
- **关联代码**：`backend/process/services/optimize_chain/decide_adjustment.py`、`optimize_chain/decide_adjustment.py::SCENARIO_STRATEGIES`

#### Q5 · `VPTL` 下移下限

- **问题**：VP 切换位置下移到什么下限？涉及 `IL_1` 是否允许为 0。
- **影响面**：VP 切换位置的下界。
- **关联代码**：`backend/process/services/optimize_chain/anchors.py`、expert 引擎位置推导

#### Q6 · L3 一致性层的落位 ✅ 已结（2026-11-23）

⇒ **结论：落 service 层** —— `backend/process/services/optimize_chain/`。
L3（及 L2 / L4 / 底座 `anchors` / 配套 `defect_selection`）属**优化链路的编排与领域计算**，
不是 AI 推理算法；判据 = **不被任何算法线引用**，只被 service 层调用。

⇒ **落地**：见 `backend/process/services/optimize_chain/__init__.py` 与
`docs/archive/algorithm-layering-plan.md` 的「路径变更公告」（含旧→新路径对照表）。

⇒ **同批附带**：公共底座的反向依赖一并解除 —— 设备侧上限事实
从 `fuzzy/specs.py` 拆到算法层（**2026-11-24 收口后归 `algorithms/fuzzy/device_limits.py`**）
⇒ `algorithms/common/` **全目录零外部依赖**（不 import 任何算法包）
⇒ **依赖方向恒为「算法包 / service 层 → common」，**循环导入根源消除。

⇒ **同批附带（第三批 · 本轮）**：**上限链路按「契约 / 取值 / 校验」三层归位**
（用户口径：「算法根本就不知道我们程序是否有这些字段，这些是 service 的 model
层面定义的……我认为这里的参数上限校验，应该由 service 完成」）
**（2026-11-24 收口后：三层并成两层 —— 契约件在算法层 `algorithms/fuzzy/`，
取值 + 校验全在 service 层 `services/shared/param_limits.py` 一个模块）**：

- **查表 + 字段映射 + 跨命名空间翻译**（算法层）→ `algorithms/fuzzy/device_limits.py`
  （**第七批已瘦身**、**收口再瘦身**：只剩 `param_group` / `lookup_limit` /
  `to_group_limits`；原 `PARAM_LIMIT_FIELDS` / `POSITION_LIMIT_FIELDS` /
  `STROKE_FIELD` **已移 service 层**
  —— 算法层**不知道**参数有没有上下限）与
  `algorithms/fuzzy/field_names.py`（新增 `to_algo_group`：业务参数键 → 算法组前缀）；
- **来源声明 + 取值 + 组装 + 识别 + 拦截 + 文案**（service，**一个模块**）
  → `services/shared/param_limits.py`
  （`LIMIT_SOURCES` 唯一真相源 + `build_limits` 出业务键区间表 +
  `to_upper_limits` 取上界 + `find_over_limits` / `guard_parameter_limits` /
  `detect_over_limits` + `OverLimit` / `OverLimitItem` + 文案函数；
  **原 `setting_limits.py` 与 `over_limit.py` 已并入本文件**；
  原 `SETTING_FAMILY_LIMIT_FIELDS` / `POSITION_FAMILY_LIMIT_FIELDS` /
  `resolve_param_limits` / `resolve_stroke_limit` / `expand_position_limits` **已删**
  —— 位置类上限不再另抄一张表，行程标量经 `LIMIT_SOURCES` 的 `max_injection_stroke`
  统一出表；拦截层**只收两张表**：入参表 + 上限表，不碰 `machine_info`
  ⇒ 它不需要知道「哪台机器」）。

⇒ 算法层**不再判入参超限**（`fuzzy/engine.py` 的「0) 输入体检」整块删除），
设备上限表经 `context` 传入 ⇒ 算法层不碰 ORM 字段名。
详见 `docs/archive/algorithm-layering-plan.md` 的「越限链路归位」公告。

⇒ **同批附带（第四批 · 本轮）**：**初始化链路补设定值类越限守卫**（用户拍板：
「初始化链路补设定值类越限守卫」+ 命中处理「**拒绝 400**」）⇒ 与优化链路
**同一守卫、同一错误码、同一文案**：

- `initialize_from_masterdata` / `initialize_from_provided`：**推理后立刻判初值**
  （新helper `parameter_initialize._guard_initial_params`，两道守卫成对执行、
  顺序与优化链路一致：设定值类 → 位置类）；
- `initialize_from_condition`：**不覆盖** —— 它**跳过推理算法**、直接复制源工艺的
  已有参数 ⇒ 没有「算法算出来的初值」⇒ 无初值可判；
- 实测（真实 expert 推理，6 个场景）：**设定值类 0 项越限** ⇒ 不会误拒；
  位置类仅「500g 冷流道」命中 4 项 ⇒ 属**既有行为**，非本次新增；
- 护栏：`backend/tests/pytest/test_initialize_over_limit_guard.py`（9 条）。

⇒ **同批附带（第二批）**：**设备能力字段命名统一到 ORM 真名**（用户口径：
「算法是独立单元，specs 各自独立，公共的只是校验方法」⇒ **真相源 = ORM**，
**不设「一份共享字段清单」当基准** —— 那会把两条算法线焊成最大公约数）：

- 初始化接口原用 `max_set_injection_velocity` / `max_set_holding_velocity`
  （`_velocity` 别名），而 ORM / 调优接口 / 前端一律用 `_speed` ⇒ 同一能力两个名字
  ⇒ 统一取 **ORM 真名**；
- 初始化接口原只声明 6 个 `max_set_*`，多传的 3 个（松退压力 / 松退速度 / 计量背压）
  被 pydantic `extra="ignore"` **静默丢弃**，直到专家契约校验报「缺失」才暴露
  ⇒ 现初始化接口能承载**专家契约的全部必填上限字段**（护栏按「⊇ 必填集」断言，
  **不要求两条 API 字段集合相等**）；
- 护栏测试 `backend/tests/pytest/test_spec_contract_alignment.py`（7 例）只护三件各线独立
  成立的事：① 一份 spec 内 `key == attr_name`；② `attr_name` 是 ORM 真实属性；
  ③ 对外 schema ⊇ 对应算法契约的必填集。**刻意不护**：expert 与 fuzzy 的字段集合
  相同（那是各自取舍，拉平即耦合）；
- **待拍板挂账**：expert 设备极限组 3 个别名 key（统一改名 or 删除）+
  对外初始化接口缺 `drive_system`（要不要暴露到对外契约）。

#### Q7 · 旧版 D1/D2 跨轮递进策略

- **问题**：「效果佳 / 效果不佳」的跨轮递进策略是否纳入本期？（与轮次模型重构耦合）
- **影响面**：跨轮递进。
- **关联代码**：挖掘落地链路、`backend/process/services/tuning.py`

#### Q8 · 短射规则方案（A5）的 4 项待确认

针对「短射 ⇒ `MEL` 进推荐、方向为加」这条规则改法：

| # | 问题 | 选项 |
|---|---|---|
| 8-1 | **delta 量级**：23 条规则量级不统一（2 / 3 / 3.0 / 3.8 / 5），相对 `MEL` 实测 282~758mm 只占 0.3%~1.8%，对短射够吗？ | (a) 沿用各库既有 mm 值（只改前件）｜(b) 全库统一按比例（+3%/+5%/+8%）｜(c) 统一固定 mm（2/3/3.8） |
| 8-2 | **是否同时补 `SHORTSHOT ⇒ IL0_add`**（注射位置是更直接的充填动作）？ | (a) 一起补｜(b) 本轮只做 `MEL`｜(c) `IL0` 下一轮 |
| 8-3 | **前件形态**：单前件 `SHORTSHOT`（有先例 rule 1001）还是双前件 `SHORTSHOT AND <可靠可测量>`？ | (a) 单前件｜(b) 双前件 |
| 8-4 | **改哪些库**：23 条分布在 9 个 system 拥有的 fuzzy 库（`base` + 8 个 `R*`）；租户私库属另一套体系、命中 0 | (a) 9 个库全改（推荐，保证一致性）｜(b) 只改 `base`｜(c) 只改 `base` + 含完整 `SHORTSHOT_*` 三件套的库 |

#### Q9 · B1 线剩余三项

| # | 议题 | 内容 | 影响面 |
|---|---|---|---|
| 9-1 | **B1-1b 分段温度权威源** | 分段加热器设定值的权威源是什么（直接套材料熔体区间会「判不出档」，需另定） | `brl_temp_1..9` 判档 |
| 9-2 | **B1-2b 专家侧行程 / 射胶量校验** | `total_len` / `replenish_len` 超机台能力时**显式报出**，不再硬推一个位置（改的是 expert 产出算法 ⇒ 需单独决策） | expert 引擎输出 |
| 9-3 | **B1-2c 数据同源修复** | 位置类改用「产品充填量基准」判档（数据质量问题，价值独立，非本轮主线） | 位置类判档 |

#### Q10 · 缺陷程度是否走硬路由

- **问题**：「缺陷程度 = 硬路由键（选哪套规则），而非权重维度」这个业务语义是否成立？
  成立 ⇒ 在方案 A（缺陷维 τ 边界 `<` 改 `<=`）与方案 B（精确匹配硬路由）之间选一个；
  希望「程度只微调幅度、跨档仍参与」⇒ 需重新定义权重口径。
- **配套三问**：
  1. 方案 A 还是方案 B？
  2. 该参数在当前缺陷下无同档规则时 —— 跳过，还是允许回落到相邻档？
  3. 硬路由只作用于缺陷维、不波及参数维门控 —— 是否认可？
  4. 纯缺陷维规则（如 `IF SHORTSHOT_low THEN BT1_add_1`，无参数前件）该保留吗？
- **影响面**：现状跨档规则 raw=0.135335 仍被放行 ⇒ 低档 / 中档规则会混入输出。
- **关联代码**：`backend/process/algorithms/fuzzy/fuzzy_core/models/nets.py`（缺陷维 τ 判定）、`algorithms/fuzzy/library/` 规则组装层

#### Q11 · 挖掘置信度 / `lift` 未进推理（参数优先级机制）—— ✅ **已拍板并落地**（2026-12-06，方案 C）

- **问题**：「哪个参数调整更有效」的数据化表达（Apriori `lift`）要不要进推理排序？
  现状三个断点 —— `priority` 落地写死 1；引擎不读 `RuleMethod.confidence`；`priority` 一字两用（排序键 + 权重乘数）。
- **配套四问**：
  1. `priority` 的「排序」与「权重」怎么拆（新增字段 vs 引擎侧二级排序键）？ → **已定**：引擎侧新增 `effectiveness` 字段，`priority` 回归**纯排序键**
  2. 存量人工规则要不要补「有效性」标注（人工填 / 统计填 / 留空）？ → **已定**：不补，按 `source` 判定中性（`effectiveness = 1.0`）
  3. `iteration`（轮次）要不要进 Apriori 的关联维度？ → **已定**：不进（另批，与本项正交）
  4. `lift` / `support` 怎么映射到有效性度量（`lift` 无限界需归一化）？ → **已定**：**暂不用**（`lift` 不在 `RuleMethod` 里，用它须先加字段与迁移）⇒ 本次只做 `confidence`
- **落地方案（方案 C）**：聚合乘数 `μ × priority × specificity × β` → **`μ × specificity × effectiveness × β`**；挖掘规则按实测 `confidence` 在同 `priority` 内降序并参与加权。
- **影响面**：~~挖掘出的有效性在推理侧完全不可见~~ → **已消除**（挖掘有效性现可见，且参与排序与加权）。
- **现行口径**：`docs/mining.md` §3.4（唯一展开处）。
- **关联代码**：`backend/process/services/mining_landing.py`、`algorithms/fuzzy/library/adapters.py`、`fuzzy_core/models/nets.py`
- **过程与验证记录**：`docs/archive/q11-mining-effectiveness-plan.md`（含决策表、方案对比、实施清单与前后激活度对比）

#### Q12 · 合格态经济性调机的口径（**部分已定**，2026-11-24 新增 / 2026-11-25 更新）

- **问题**：合格态降能耗 / 降周期的**目标值算法**与**回退机制**尚未全部拍板 —— **功能边界已定**（见 `docs/tuning-strategy.md`），本条只登记**待定口径**。
- **配套七问**（编号对应边界文档 §6；**2026-12-01 随省周期落地更新状态**）：

  | # | 待定口径 | 选项 | 状态（2026-12-01） |
  |---|---|---|---|
  | R1 | **压力目标值算法** | (a) 递减步进（靠试模逼近够用线，不依赖物理模型）｜(b) 实测峰值当设定目标（设备压降会吃掉余量 ⇒ 有短射风险）｜(c) SS-05「所需段一峰值 × 1.2」（合格态暂无「所需峰值」可靠来源） | ✅ **已定案 (a)** —— 落地为口径 `step_down`（`anchors.py`） |
  | R2 | **步长口径** | (a) 固定比例｜(b) 固定绝对量｜(c) 两者可配 | 🟡 **初值已落 (a) 固定比例 5%** —— **数值待实测标定** |
  | R3 | **降过头（试模不合格）** | (a) 回退到上一轮值 + 换旋钮｜(b) 只换旋钮（现状退阶只做让位、**不含回退**） | ⏳ **仍预留**（批次 15.8） |
  | R4 | **周期目标值算法** | (a) `target_cycle_time` 换算｜(b) 逐档削减 | 🟡 **已落地（近似版）**（2026-12-01）：口径 `cool_time_step_down` —— 目标 = max(物理下界, 当前 × (1 − 步长))，物理下界 = 壁厚² × 材料系数；⚠️ 「刚好满足**顶出**要求」的判据**仍缺位** ⇒ 下界偏保守；⚠️ **步长 5% 待实测标定**（同 R2，各自标定） |
  | R5 | **合格态的响应形态与前端表现** | 现前端硬校验 `suggestion.groups` 非空，否则弹「推荐算法暂不可用」⇒ 需区分。⚠️ **2026-11-25 实测**：合格态下**参数真的变了**，但 `groups` **为空**（场景自带候选不产生建议条目）⇒ 前端弹错且不显示新轮次 | ✅ **已解决**（2026-11-30）：「建议」口径扩为**本轮实际发生的调整**（L1 说的话 + 场景自带的调整）⇒ 场景自带候选产生的变更按**落地结果**补成建议条目（`parameter_optimize.py::_append_scenario_recommendations`，载荷与落库同源补一次）⇒ `groups` 非空 ⇒ 前端不再丢轮 |
  | R6 | **经济性源与缺陷源并存 / 互斥** | 现按**互斥**设计；若要并存需重定引擎优先级语义 | ✅ **不需要** —— 场景条件互斥，不存在并存语义 |
  | R7 | **规则原料落地条目** | SS-05 目标值口径 / CY-04「冷却时间取刚好满足顶出」/ CY-06「各段时间冗余 = 纯浪费」—— 在现有规则库**零覆盖** ⇒ 属新增能力，落地须带前提与副作用 | 🟡 **部分落地**（2026-12-01）：CY-04 的**近似版**已落（物理冷却下界 = 壁厚² × 材料系数，钳制步进目标）；⚠️ 「刚好满足顶出」的真判据与 CY-06「各段时间冗余」**仍零覆盖** |

- **影响面**：合格态调机链 —— **首批已落地**（批次 15.1，2026-11-25）：L2 新增 `qualified_efficiency` 场景（**自带候选** `candidate_params`）+ L3 新增 `step_down` 口径（递减步进，步长 5%）+ 前端恢复【获取优化工艺】入口 ⇒ **C1 随本条一并解决**（合格态不再 fail-fast）。
- **第二批已落地**（2026-12-01）：L2 新增 `qualified_cycle_time` 场景（priority 4 ⇒ **周期优先于能耗**）+ L3 新增 `cool_time_step_down` 口径（带物理下界钳制）。判据「实测周期 > 目标周期」用 ``value_field`` **两原料直接比较**（求值这一刻才比 ⇒ **不落字段取值表**，字段取值表不新增 `derived` 段）。两条场景 `max_items=1` ⇒ **天然互斥**，一轮只动一个量。
- **关联代码**：`backend/process/services/optimize_chain/`（`decide_adjustment.py` / `anchors.py` / `consistent_params.py`）、`backend/process/references/04-defect-adjustment-rules.md` §6 / §9.2

#### Q13 · 充填过量方向（**2026-11-26 新增**）

- **问题**：阶段模型原先只表达「充填不足」那一侧 —— 阶段表把 `FLASH`（飞边）归外观、
  `OVERSIZE`（偏大）归补缩 ⇒ 阶段序取第一条时会选到**加料方向**的缺陷，
  而加料会让过量更重（规则原料 `SS-01` 副作用「加胶量 ⇒ 若本已充填过量则飞边」）。
- **已定（2026-11-26）**：**阶段 = 业务概念模型（简化版）**，表达三段各在定什么 ——
  注射段定**充填量**、保压段定**尺寸**、外观段定**表面质量**；各段现象互不重叠，
  一个缺陷码只属一段。`FLASH` 归注射段（充填过量 ⇒ 溢料），`OVERSIZE` 归保压段
  （尺寸过头）。**阶段表不作旋钮归属或调机动作的判据**；方向分流属场景层
  （重量只能作补充信号，不做硬门槛）。
- **本条只登记后续缺口**（阶段表已改，场景层未动）：

  | # | 缺口 | 位置 | 说明 |
  |---|---|---|---|
  | 1 | **场景层无过量方向** | `decide_adjustment.py::SCENARIO_STRATEGIES` | `OVERSIZE` 命中 `shrinking_first` —— 该场景语义是「充填已足 ⇒ 只动保压（**补缩**）」，而「偏大」恰说明料太多 ⇒ 场景前提与缺陷含义冲突（动作方向由规则库给，实际是 `PP0_reduce` / `PT0_reduce`，**方向不反**，但语义错位）；且白名单只有 `hold_pres_1` / `hold_t_1`，**不含减胶量** ⇒ 充填侧主旋钮在过量场景缺席 |
  | 2 | **飞边三情形未分流** | 同上 `flash_first` | `FL-02`（充填量偏重 → 减胶量）/ `FL-03`（充填量正常 → 查切换过冲）/ `FL-06`（模具 → ⛔）被压成一条 |
  | 3 | **规则库覆盖不一致** | `backend/_data/rule_method_by_library.json` | 「保压过大 / 过长 ⇒ 降压力 / 缩时间」两条路径**规则齐全且方向正确**（`PP0_reduce` / `PT0_reduce`，且 `PP0` / `PT0` 在权威档位表内 ⇒ 门控可判定）；但 **`OVERSIZE` 缺 `MEL_reduce`**（`FLASH` 有）⇒ 充填过量的动作覆盖两码不一致；另有 `OVERSIZE + VPTL_high ⇒ VPTL_reduce` 3 条方向可疑（切换位置已偏大 ⇒ 行程已偏小）；`UNDERSIZE` 的 `PT0` / `VPTL` 同样正反两组 |
  | 4 | **充填侧过冲判据缺观测** | 观测层 | 「行程过大 ≠ 一定过充」：多余熔体被压进已充满的型腔 ⇒ 过冲；留在流道 / 浇口 / 缓冲垫 ⇒ 余料过多 ⇒ 判据需**实际注射重量**、最终缓冲垫、V/P 切换位置（保压侧已有 `PP0_high` / `PT0_high` 档位可门控，**不缺判据**，缺的是充填侧） |

- **判据口径**：阶段表层**只用缺陷码**归工序（不引重量）；方向分流在场景层，
  而重量类信号（实测重量 / 实际注射重量）**只是补充信号，不做硬门槛** ——
  拿不到就走保守默认。
- **配套四问**：

  | # | 待定口径 | 选项 | 状态 |
  |---|---|---|---|
  | R1 | 阶段表要不要表达「过冲」 | (a) 表达 —— 注射段容纳两侧｜(b) 另立一档｜(c) 改二维（族 × 方向） | ✅ **已定 (a)**（2026-11-26） |
  | R2 | `OVERSIZE` 归哪 | (a) 注射段｜(b) 保压段｜(c) 暂不动 | ✅ **已定 (b)**（2026-11-26）—— `OVERSIZE` 是尺寸过头，归保压段 |
  | R3 | 方向分流放哪、用什么信号 | (a) 场景层按**重量**分流（重量只作补充信号，缺则走保守默认）｜(b) 场景层纯缺陷码 + **参数档位**分流｜(c) 选取层加「过量优先」 | ⏳ **未决**（倾向 (b)：过量方向可由 `PP0_high` / `PT0_high` 等档位判定，不必依赖重量） |
  | R4 | 「行程过大 → 过冲」要不要新观测 | (a) 新增实际注射重量 / 缓冲垫 / V-P 切换位置观测｜(b) 暂不建模，只登记 | ⏳ **未决**（保压侧已够，缺的是**充填侧**） |

- **影响面**：`FLASH` 归注射段 ⇒ 「缩水 + 飞边」先做飞边（飞边也可能是模具问题
  `FL-06`，但那是根因归属，不改变它属注射工序）。场景层未动 ⇒ `OVERSIZE` 仍落在
  「充填已足 ⇒ 补缩」的语义场景里（缺口 1）。
- **关联代码**：`backend/process/services/optimize_chain/stage_table.py`（`DEFECT_STAGE_MAP` / `STAGE_ORDER`）、`backend/process/services/optimize_chain/defect_selection.py`（`StagePriorityDefectStrategy.select` / `select_defect`）、`decide_adjustment.py`（`SCENARIO_STRATEGIES` / `collect_fields`）、`backend/process/references/04-defect-adjustment-rules.md` §4 / §7.1（`U-07` / `FL-01` / `FL-02` / `FL-03` / `SS-01` 副作用）

---

#### Q14 · 缺陷位置字段重新设计（退役 DL 概念）（**2026-12-02 新增**）

- **问题**：「缺陷位置」目前靠 `DL<缺陷码><段号>` 这套命名承载（如 `DLWELDLINE7`）。
  该命名来自**旧架构**（`inovance-cooperation/HsMoldingService`），是「让位置能当模糊推理的输入维度」
  这一目的逼出来的编码方式 —— 一个名字糅合了三样东西：`DL`（维度角色标记，规则串里一切都是维度名的
  产物）、缺陷码（与接口里已有的独立 `keyword_name` 字段**重复编码**）、段号（**坐标系混装**：
  1..6 充填序 / 7..14 阀口间 / 浇口侧 共用同一前缀）。
  新架构里位置应是**独立业务字段**，不应伪装成维度名。
- **已定（本轮 2026-12-02）**：

  | # | 口径 |
  |---|---|
  | P1 | 新架构**不应存在 DL 这个概念** —— 位置是独立业务字段 |
  | P2 | 本轮范围：**只做输入端**（前端候选 + 接口字段语义）；位置暂不参与决策 |
  | P3 | ~~**不建「缺陷 → 可用位置」映射表**~~ —— 缺陷位置由前端反馈，不需要静态对应关系 |
  | P4 | **110 条存量 DL 词条原样冻结** —— 不迁移、不删除、不改写 |

- **拍板结果（R1–R6 已全部拍定，2026-12-02）**：

  | # | 待定口径 | 拍板 |
  |---|---|---|
  | R1 | `position` 是否仍必填 | ✅ **(a) 保留必填** —— 不引入「不指定」档（旧代码靠 if-else 补丁兜底） |
  | R2 | 算法层 DL 残留是否一并退役（**跨出「只做输入端」范围**） | ✅ **(a) 一并退役** —— ⚠️ 处置是**换判据**不是删函数（`is_position_name` 是 `is_param_name` 的排除分支） |
  | R3 | 租户私库 20 条 DL 前件规则 | ✅ **(c) 暂留** —— 迁移需改写规则串 + 让 fuzzy 认新维度名，待 R2 落地后统一处理 |
  | R4 | 「充填序上界 = 本轮 `inj_stg`」 | ✅ **(a) 成立，但标注为近似** —— 产品空间分段数由模具型腔定、注射段数由工艺定，不恒等 |
  | R5 | `allow-create` 是否保留 | ✅ **(a) 保留** —— 超清单值做提示 |
  | R6 | 位置候选清单放哪 | ✅ **(a) 前端常量** —— 15 项稳定不变，本轮不动后端契约（⚠️ **已被后续取代**，见下方「位置契约」条） |

- **影响面**：`position` 语义从「DL 维度名」变为「位置编码」，接口字段类型不变（`Optional[str]`）。
  **base 库零影响**（903 条规则无 DL 前件）；**service 层零影响**（`defect_position` 本就零消费，
  18 个场景的条件只用 `defect_code` + `defect_level`）；租户私库 20 条 DL 规则会失效。
- **关联代码**：`frontend/src/views/process/optimization/components/DefectFeedback.vue`
  （`getPositionOptions`）、`frontend/src/views/process/optimization/pages/OptimizationCreate.vue`
  （词条拉取 / 轮次参数）、`backend/process/services/optimize_chain/defect_selection.py`
  （`DefectSelection.position`）、`backend/process/algorithms/fuzzy/specs.py`（position 契约）、
  `backend/process/algorithms/fuzzy/engine.py`（DL 维度）、
  `backend/process/algorithms/fuzzy/fuzzy_core/parsing.py`（`is_position_name`）
- **方案全文**：[`archive/defect-position-redesign.md`](archive/defect-position-redesign.md)（已归档，含现状诊断实测数据）
- ⚠️ **本条已被后续设计取代并已实施**（2026-12-02 第三轮）：**P3 与 R6 作废** —— 改为**三组位置契约**
  （`fill` 充填序 / `pack` 保压序 / `valve` 阀口间），位置按缺陷分流、段位上界随 `inj_stg` / `hold_stg`。
  **本轮只落地 `fill` / `pack` 两组，`valve` 组口径已定、编码未启用**；契约**由后端定义并提供只读接口**，
  前端持有**同构定义**（不依赖接口）。
  现行口径见 [`optimize.md`](optimize.md) §九（对外契约）与 [`tuning-strategy.md`](tuning-strategy.md) §2.8.2；
  实施记录见 [`archive/position-contract.md`](archive/position-contract.md)（已归档）。

---

#### Q15 · 文件域：`File.type` 字段处置

- **问题**：`File.type` 的 `choices` 声明为 image / video / document / other，但写入端存的是 `_map_ext_to_usage(ext)` 的返回值（trial_photo / trial_video / inspection_report / moldflow_log / moldflow_report / other_file）⇒ **全部落在 choices 之外**，只有 `other_file` 勉强对应 `other`。两套语义并存。处置：废弃该字段（语义归 `usage_type` + 扩展名）/ 统一到 choices？
- **影响面**：表结构 + 写入路径 + 读取侧过滤。
- **关联代码**：`backend/filecenter/models.py::File`、`backend/filecenter/services/file_service.py::_map_ext_to_usage`（L308-L320）、写入处 L274
- **设计上下文**：[`file-domain-design.md`](file-domain-design.md) §2.3 / §五 A1
- **状态**：✅ **已结（2026-12-04）**，**结论经二次修正（当日晚）** ——
  初次拍板为「`File.type` 废弃，语义归 `usage_type` + 扩展名」；
  复核代码后发现该表述**不准确**（把「文件形态」这个真实维度一并抹掉了）⇒
  修正为 **`File.type` 整列消失**，三套语义各归其位：
  ① **媒体类型**（image / video / document / other）→ **不存字段**，由 `mime_type` 推导；
  ② **文件形态**（按扩展名猜出来的一组值，含上游遗留的 `trial_photo` 等）→ **删掉** —— 那是
  `_map_ext_to_usage` **按扩展名猜业务**（pdf 一律"检测报告"）的结果，不该固化进字段；
  ③ **业务种类**（mold / process / …）→ 归 **`File.usage_type`**（唯一的策略维度）。
  现行口径见 [`file-domain-design.md`](file-domain-design.md) §2.3.1 / §七 #13

#### Q16 · 文件域：`FileReference.business_type` 是否加受控枚举

- **问题**：`business_type` 由前端自由传（`post.get("business_type")`）、**无任何校验** ⇒ 不可信，也不能作目录键。加受控枚举还是维持现状？
- **影响面**：前端传参校验（改动面比 Q15 大）。
- **关联代码**：`backend/filecenter/services/file_service.py` L52-L55、`backend/filecenter/models.py::FileReference`
- **设计上下文**：[`file-domain-design.md`](file-domain-design.md) §3.3 / §五 A2
- **状态**：✅ **已结（2026-12-04）** —— 拍板：**加受控枚举**；且因 `business_type` / `usage_type` 已成为**策略维度**，此项由「建议」**升级为「必须」**（见 [`file-domain-design.md`](file-domain-design.md) §5.3）

#### Q17 · 文件域：归档包内文件能否单独取回

- **问题**：压缩归档若把「某业务对象的全部资料」打成整包，被别处引用过的文件在归档后就取不到 ⇒ 归档包内文件能否**单独取回**（能 ⇒ 必须建归档包索引：文件 → 归档包路径 + 包内位置）？
- **影响面**：压缩归档方案的必要配套；归档包索引表结构。
- **关联代码**：`backend/filecenter/services/file_service.py`、`backend/filecenter/utils.py::build_storage_path`
- **设计上下文**：[`file-domain-design.md`](file-domain-design.md) §3.5 / §五 A3
- **状态**：✅ **已结（2026-12-04）** —— 拍板：**能单独取回** ⇒ 必须建**归档包索引**（文件 → 包路径 + 包内位置），`tar` 按成员提取。现行口径见 [`file-domain-design.md`](file-domain-design.md) §4.3

#### Q18 · 文件域：同归属同种类再传一次 = 同一份 or 两份

- **问题**：用户口径已定「**允许重复上传**」；此项定的是**允许之后如何区分**：
  同一归属 + 同一 `usage_type` 再传一次，当「同一份资料」（覆盖 / 幂等）还是「两份资料」（并存 + 版本号）？
  判据是**业务意图**（手误重传 vs 图纸改版），系统不能靠内容哈希猜 ⇒ 须显式采集。
- **影响面**：要不要版本号与「替换」动作；列表重复项的消除。
- **关联代码**：`backend/filecenter/services/file_service.py::_handle_single_file_upload`、`get_file_list_by_business`
- **设计上下文**：[`file-domain-design.md`](file-domain-design.md) §2.3 / §五 A4
- **状态**：✅ **已结（2026-12-04）** —— 拍板：**允许并存**，但判据按**批次边界**拆成两问：**批内合并成一份**（判据 = `storage_path` 相同）/ **跨批各存一份**（为批次自包含）。`md5` 天然区分「重复 vs 改版」⇒ 不需版本号字段。现行口径见 [`file-domain-design.md`](file-domain-design.md) §2.4 / §3.5

#### Q19 · 文件域：删除策略 / 配额 / 策略载体 / 子域划分

- **已结（2026-12-04）** —— 本轮一次性拍板五项：

| # | 议题 | 拍板 |
|---|---|---|
| F1 | 删除策略档位 | 三档：`archive_only`（**默认**）/ `delete_soft` / `delete_hard` |
| F2 | 保留期语义 | **与档位正交**：`purge_at = max(删除时刻, 创建时刻 + min_retention_days)` |
| F3 | 策略定位 | **按租户**（`{company}` 一租户一行，**不含 `usage_type` 维度**）；理由：`usage_type` **动态**、租户存储**静态** ⇒ 策略键选稳定维度；将来种类集合稳定后再考虑细分 |
| F4 | 配额默认值 | **未分配 = 无限制**（平台管理员在 `admin_companies` 侧逐步分配）|
| F5 | 归档触发 | **手动 + 超配额提示可一键归档**（暂不做自动 —— 全库无 `celery` / `apscheduler`）|

- **另定**：策略载体 = **DB 表**（租户级）+ `settings.py`（系统级兜底）；
  子域 = `filecenter/space/`（判据：主语是「空间 / 批次」进 space，主语是「单个文件」进 filecenter）。
- **现行口径**：[`file-domain-design.md`](file-domain-design.md) §四（归档与删除）/ §五（策略管理）

#### Q20 · 文件域：归属是单层还是链式

- **问题**：一份资料的**归属**是「归最近的那个业务对象」（单层），还是「沿链向上」（链式，如 项目→模具→文件）？
  影响归属查询、归档边界的圈定方式、以及 `business_type` 枚举的取值范围。
- **倾向**：**单层**（归属唯一、不可变；链式会让"归档一个模具"要跨项目边界）
- **状态**：✅ **已结（2026-12-04）** —— 拍板：**单层**（归属只到最近的业务对象，不做链式）。
  理由：① 归档单元 = 批次子树，与归属维度无关，物理层不需要链；② 链式会破坏「归属 1:N 且不可变」的性质；
  ③ 「模具属于某产品」是主数据域的事实，文件域复制链 = 冗余 + 一致性维护成本。
  ⚠️ **2026-12-04 当日晚补充**：原文末句「跨对象诉求用引用（多对多）」**已作废** ——
  「引用」维度随后被取消（见 Q21）⇒ 上位聚合一律走 DB。
  现行口径见 [`file-domain-design.md`](file-domain-design.md) §2.2.1

#### Q21 · 文件域：`FileReference` 留不留（引用维度是否成立）

- **问题**：现状用 `FileReference` 同时承载「归属」（business_id / business_type）与「引用」。
  归属若要上移 `File`，这张表是否还有存在理由 —— 即「**一份资料同时挂多个业务对象**」是不是真实需求？
- **影响面**：表结构（增删表）、迁移（存量引用如何回填归属）、全部按业务查文件的查询路径。
- **关联代码**：`backend/filecenter/models.py::FileReference`、`backend/filecenter/services/file_service.py` L232 / L282 / L373-388
- **设计上下文**：[`file-domain-design.md`](file-domain-design.md) §2.2.2
- **状态**：✅ **已结（2026-12-04）** —— 用户确认**现实中不存在该用法** ⇒ **整表删除**，
  归属直接落 `File.owner_business_type` / `File.owner_business_id`。
  ⇒ 连带：维度由**三变二**（归属 / 业务种类）；归属查询**不再 join**；
  租户过滤不再依赖 join（`File` 本带 `company`）；
  **归属上移后引用表变成可选项** —— 将来若真需要「一份资料挂多处」，再加回来不影响主体。
  ⚠️ **迁移待办**：现状 `FileReference` **无唯一约束** ⇒ 一份文件可能有多条引用 ⇒
  拆到 `File` 上只能留一行 ⇒ **归属取哪一条须先定**（现行口径 §七 #23）。

#### Q22 · 文件域：业务对象退场时，文件怎么办

- **问题**：主数据删除一律 `soft_delete()`，**无一处处理文件** ⇒ 归属对象没了，文件仍在
  （`is_deleted=False`、字节仍占盘、照常计入配额、前端照样查得到）。
  文件的生命周期要不要与归属对象的生命周期挂钩？挂哪种？
- **影响面**：主数据删除链路要回调文件域；孤儿文件的清理路径；前端「对象没了但文件还在」的呈现。
- **关联代码**：`backend/masterdata/services/mold_service.py` L187-192（其余主数据同形）、
  `backend/filecenter/services/file_service.py::delete_file`
- **设计上下文**：[`file-domain-design.md`](file-domain-design.md) §4.9
- **状态**：✅ **已结（2026-12-04）** —— 拍板：**对象退场 ⇒ 走租户删除策略**（**不新增规则**）：
  `archive_only` → 随对象归档；`delete_soft` → 级联软删（按保留期清字节）；
  `delete_hard` → 级联软删 + 到期即清。
  「**保留为历史**」不是第三档 —— 它是「对象退场但资料要留」⇒ 由 **`usage_type` 声明豁免清理**
  （记在**业务种类定义表**，不记在策略表）⇒ 规则总数不增加。

#### Q23 · 文件域：`business_type` 与 `usage_type` 的枚举表形态

- **问题**：两者取值**高度重叠**（现状只跑 mold / process 两类业务 ⇒ 恰好一一对应 ⇒ 看不出区别），
  但语义不同 —— `business_type` 是**归属对象的类型**，`usage_type` 是**资料的性质**。
  业务种类增加后即分离（工艺资料 `process` 挂在 `mold` / `injection_machine` / `polymer` 上时，
  归属类型与资料性质的取值即不再一一对应）。
  ⇒ 合成一张枚举表，还是两张？
- **影响面**：枚举表表结构；新增业务种类时的配置动作；`owner_business_type` 的合法性校验。
- **设计上下文**：[`file-domain-design.md`](file-domain-design.md) §5.5 / §八 U7
- **状态**：✅ **已结（2026-12-04）** —— 拍板：**合成两张表**
  （`BusinessKind` 归属对象类型 / `UsageKind` 业务种类，分表不合并，依据 Plan D3）；
  两列各自受控、不可合并（取值重叠是巧合，不是同一维度）。
  实施见 `backend/filecenter/models.py` 的 `BusinessKind` / `UsageKind`。

---

### 二、一致性遗留待修（2026-11-23 `parameter_optimize.py` 一致性检查）

| # | 问题 | 位置 | 影响面 | 建议 |
|---|---|---|---|---|
| C1 | ✅ **已解决**（2026-11-25，随批次 15.1）：原定性「合格标签丢失」**不成立**（合格态走 `tuning-feedback` 通道 ⇒ `result=qualified` 照常落库）；真实缺口 = **合格态走 `optimize` 接口会 fail-fast**（无缺陷 ⇒ 缺陷驱动引擎零产出）⇒ 触发面仅**第三方集成 / `optimize_from_provided`** ⇒ 已用**移位 fail-fast**（从「L1 零产出」移到「L2 零候选」）解决 —— 合格态有**场景自带候选** ⇒ 不再 fail-fast；**非合格态行为完全等价**（消息不变） | `backend/process/services/parameter_optimize.py`（`_infer_kernel` fail-fast） | 接口层（非用户可见）：第三方在合格态调 optimize 会 500 | ✅ **已修**（2026-11-25，批次 15.1）：**禁止**用「短路 + 原样建轮」消除 fail-fast（违反 `docs/optimize.md` §5.2「合格态不短路」+ 已否决决策）—— 正确落法是**给合格态一个真实产出**（场景自带候选 + 口径解算） |
| C2 | ~~**`source_type` 取值域三方不一致**~~ → **已对齐**：ORM choices 改为容纳引擎 subtype（`fuzzy_rule` → `fuzzy`，并补 `'empirical'`）；落库兜底值同步改为 `'fuzzy'` | `parameter_optimize.py::_resolve_primary_source`、`models/recommendation.py::SOURCE_TYPE_CHOICES` | 已解决（2026-11-24，迁移 `0020_alter_recommendation_source_type`） | ⚠️ 存量 `'fuzzy_rule'` 需刷一次，见表下注 |
| C3 | ~~**优先级表漂移**~~ → **已收敛为单一优先级表**：`_resolve_primary_source` 删掉硬编码表，直接按 `AlgorithmRegistry.get_priority` 排序取第一个有产出的引擎（与 `_select_algorithm_result` **同一份表**）⇒ `'empirical'` 正常进优先级链（fuzzy 1 → llm 2 → empirical 3） | `parameter_optimize.py::_resolve_primary_source` | 已解决（2026-11-24）；**行为等价** —— 注册引擎只有 fuzzy / llm / empirical，旧硬编码表里能命中的也只有 fuzzy / llm，其余组合新旧结果相同 | ⚠️ 未登记优先级的 subtype（如 expert / rule_miner）一律取默认 99 ⇒ 排最后；`'ga'` 与 choices 里的 `'genetic'` 仍不同名（当前无引擎注册，不影响） |
| C4 | ~~字段名翻译双口径~~ → **已收敛为单一口径**：翻译只在**算法层出口**一处（`algorithms/fuzzy/field_names.py::to_business_name`；`fuzzy/engine.py` L247 `to_business_name(...) or 原样保留`）⇒ service 层 `param_naming` **不做翻译**（只判「是不是 ORM 工艺量」+ 出中文标签）⇒ 原 `_to_candidate_param_name` / `param_naming.to_business_param_name` **均已删** | `algorithms/fuzzy/field_names.py`、`backend/process/services/shared/param_naming.py` | **残留**：无对应 ORM 列的算法名（`IPOS` / `CUSION` / `BT`）⇒ `to_business_name` 返回 `None` ⇒ 原样保留算法名落库，而展示层会过滤掉 ⇒ 库里有、界面看不到 | 待拍板：`BT`（无段号的整体料筒温度）这类算法名是给一个业务侧对应，还是接受「落库但不可展示」 |
| C5 | **service 层存量两个类形态**（`ParameterInitializeService` / `TuningService`）与「模块级函数 + 数据类为默认」的约定不一致 | `backend/process/services/parameter_initialize.py`、`backend/process/services/tuning.py` | 调用方写法不统一（类静态方法 vs 模块函数） | 待拍板：收敛到模块级函数，还是保留类形态并把约定改成「两类并存」 |

注（C2）：choices 变更**不动 DB schema**（`CharField` 类型与长度不变）⇒ 迁移 `0020` 只是把新取值集写进迁移记录。存量旧码由数据迁移 `0021` 一次性刷齐（`fuzzy_rule` → `fuzzy`，幂等）；**不做反向** —— 改回旧码会把「本来就是 `fuzzy`」的行一并改错（旧世界的真实落库值本就是 `fuzzy`）。

---

### 三、已关闭（勿再沿用）

2026-11-23 逐条核验，以下曾被记为待办，现已落地或已定性：

| 原结论 | 现状 | 证据 |
|---|---|---|
| `_apply_multi_injection` 未处理 `vps_pos=None` ⇒ 接口 500 | ✅ 已修（None 兑底到单段注射位置） | `backend/process/algorithms/expert/algorithm_engine.py` |
| `vps_mode` 默认预填 ⇒ 字符串兼容永久失效 | ✅ 已修（`default: None`；注释说明预填会让 Level-2 分支永久不可达） | `backend/process/algorithms/expert/process_set.py` |
| `pst_met_decomp_t` 距离模式恒 None | ✅ 已定性为**正确行为**（模式分派：mode=1 只写距离、mode=2 才写时间） | `expert/algorithm_engine.py` + `expert/tests/verify_suckback_smoke.py` |
| `runner_type` 契约必填 vs ORM 可空 | 🟡 形式矛盾仍在（expert 侧仍标「必填」，fuzzy 侧已降为「可选」），但算法层有 3 级兜底 ⇒ **数值影响为 0** | `expert/specs.py` / `fuzzy/specs.py` / `expert/algorithm_engine.py` |

---

## 调机思维链 · 环节模型与待办

> **目的**：把「调机逻辑是一条完整思维链」这个判断落成**可讨论的模型**，
> 并登记**后续待办**。本轮**只出文档，不编码**。
>
> **状态**：**模型已提出**（2026-11-24，源起用户判断）；**分不分环节待议**；
> **环节②（合格态省能耗 / 省周期）首批已落地**（2026-11-25，批次 15.1 —— **不新建引擎**，
> 只在调机策略里补一条 `qualified_efficiency` 场景 + 一个 `step_down` 口径）。
>

---

### 0. 来源：用户的判断（本轮）

> 所以我在想，我们的调机逻辑，是不是一条完整的思维链？
>
> 有缺陷，修缺陷
> 无缺陷，要么结束，要么优化能耗或者周期
>
> 我觉得这些都属于思维链的过程，fuzzy、llm，都属于推理时给的建议，属于经验

⇒ 三个要点：

1. **调机逻辑是**一条**完整思维链**，不是一个「调参动作」。
2. 链的骨架 = **本轮状态 → 该做什么**；`fuzzy` / `llm` / `empirical` 是**推理时给的建议（经验载体）**，
   不是骨架本身。
3. 「调缺陷」与「优化能耗/周期」**同属一条链**，不是两套系统。

---

### 1. 链的形状

```
             ┌─ 有缺陷 ────→ 环节① 修缺陷
本轮状态 ────┤
             └─ 无缺陷 ──┬─→ 环节② 优化能耗 / 周期
                          └─→ 环节③ 结束（无可省项）
```

每环**同构**，四段式：

```
准入判据 → 判据源 → [L1 载体给建议] → L2 裁决 → L3 落地 → L4 校验
              ↑ 环节之间不同         ↑ 环节之间相同（同一个 L2、同一个 L3/L4）
```

- **环节之间不同的只有两样**：**准入判据** + **判据源**。
- **载体**（`fuzzy` / `llm` / `empirical`）是**环节内的推理手段**；一个环节可有多个载体，
  环节内按优先级取 ⇒ 「谁先谁后」只在**环节内**成立，环节之间**不抢话**。

⇒ 「fuzzy 只处理缺陷部分」在这个模型里是**载体属性**，不是限制：
fuzzy 的规则库是**缺陷触发** ⇒ 它天然只能服务环节①。

---

### 2. 现状映射（链条骨架在代码里缺位）

| 链上位置 | 现状 | 状态 |
|---|---|---|
| 环节① 修缺陷 | 7 条缺陷场景（`filling_first` / `filling_stage_first` / `holding_enable_first` / `shrinking_first` / `flash_first` / `burn_first` / `gasveins_first`） | ✅ 已有（条件引用 `defect_code`） |
| 环节② 优化能耗 / 周期 | **2 条场景**（`qualified_cycle_time`（priority 4）：合格态 **且** 实测周期超出目标周期 **且** 有壁厚，**自带候选** `cool_t`，口径 = `cool_time_step_down`；`qualified_efficiency`（priority 5）：合格态，**自带候选** `inj_pres_1`，口径 = `step_down`） | ✅ **两批已落地**（15.1 能耗 / 2026-12-01 周期）—— 边界见 `qualified-tuning-boundary.md`；⚠️ 能耗**只降 `inj_pres_1`**（其余注射压力段 / 保压压力 / 熔温未覆盖）；⚠️ 周期口径的**顶出判据**仍缺位（近似物理下界） |
| 环节③ 结束 | `default_one_adjust`（`conditions=()` ⇒ 恒命中） | ⚠️ **位置待正名**（现在顶着「缺陷环节内的兜底」） |
| **载体择优** | `AlgorithmRegistry._priorities`（fuzzy 1 / llm 2 / empirical 3）+ `_resolve_primary_source`「取第一个有产出的引擎」 | ⚠️ **载体优先级被当成了逻辑顺序**；跨环节抢话 |
| 环节准入判据 | `defect_code`（service 层 `select_defect` 收敛）+ `history.tuning_result` | ✅ **判据已在字段取值表里 ⇒ 零新机制** |
| L2 裁决 | `ScenarioStrategy` + `judge_candidates` | ✅ 不变（**环节内裁决**） |
| L3 / L4 | 锚点传导 / 校验 | ✅ 不变 |

#### 2.1 「合格态报错」的定性（**已闭环**，2026-11-25）

**原状**：合格态 ⇒ 无缺陷 ⇒ fuzzy 零产出 ⇒ `_infer_kernel` fail-fast ⇒ 事务未进。

**在链模型下这不是 bug，是骨架缺失** —— 合格态在链上该落到环节②③，
但它既无准入判据也无出口 ⇒ 掉进「无产出 ⇒ fail-fast」的空洞。

**修法**（**已落地，15.1**）：不是加一个 `if` 特例分支，而是**把环节②的出口建出来** ——
**场景自带候选**（`candidate_params`）+ **口径解算目标值**（`step_down` = 递减步进）
⇒ 合格态有了真实产出 ⇒ **不新建引擎、不新判据源**，仍走同一条 L1–L4 分层。

⇒ 与本文的判断一致：**环节②不靠新载体，靠调机策略**（fuzzy / llm 仍是经验载体，
只是**合格态没有缺陷经验可依** ⇒ 候选与目标值改由**场景 + 口径**给出）。

#### 2.2 载体语义错位的连带好处

环节①准入 = 「有缺陷」、环节②准入 = 「无缺陷且合格」⇒ **天然互斥、天然有序**
⇒ `qualified-tuning-boundary.md` §6 的 **R6「经济性源与缺陷源并存/互斥」自动消解**
（载体视角下要拍「优先级争抢」，环节视角下不存在）。

---

### 3. 与既有「阶段」概念的关系（**已定**）

`STAGE_ORDER = ('injection', 'packing', 'appearance')` —— 由**缺陷码**推导，
是**业务概念模型**，只在缺陷选取侧用。

| 概念 | 推导来源 | 作用 | 与「环节」的关系 |
|---|---|---|---|
| **阶段**（injection / packing / appearance） | 缺陷码 | 这个现象归哪一段、这段在定什么 | 环节①的**内部**结构 |
| **环节**（修缺陷 / 优化能耗 / 结束） | 有无缺陷 + 合格与否 | 换判据源 | 顶层 |

⇒ **已定（2026-11-27）**：两层**分开** —— 阶段表只服务缺陷选取的次序；
第 2 层按缺陷码直接写场景条件，不读阶段。

---

### 4. 当前主线：有缺陷时的调机路径（**环节①**）

#### 4.1 路径九环

> 【对应】本节的九环 = `docs/optimize.md` §2–§6 的链路分段
> （A/B = §2，C/D = §3，E/F/G = §4，H = §5，I/J = §6）⇒ 两份文档互为索引。
>
> ⭐ **命名已统一（2026-11-27 拍板）**：**「环」一词留给本节的「路径九环 A–J」**（调机流程环节：
> 选缺陷 → 命中场景 → 候选 → 次序 → 调哪几个 → 改成多少 → 落地 → 落库 → 推进）。
> `docs/archive/adjustment-scheme-design.md` §6 原叫「环 Link」的结构节点，**已改名「工序段 Segment」**
> （= 阶段 `filling`/`packing`/`appearance` 的**目标形态**：加进入/退出判据 + 成因清单）。
> ⚠️ **两者主张有冲突**：§6.2 主张「工序段的进入不能靠现象」，而本节 **A 环恰恰是「按现象（缺陷码）选」**
> ⇒ §6 是**目标形态**（要推翻现状），本节是**现状映射** ⇒ **阅读时勿混**。

| 环 | 环节 | 现状 | 状态 |
|---|---|---|---|
| **A** | 选哪条缺陷修 | `select_defect` ⇒ **阶段序**（`StagePriorityDefectStrategy`） | ✅ 已有 |
| **B** | 这一轮处在哪一步 | — | 🚫 **已撤**（2026-11-27：阶段进度推导无消费方，函数已删） |
| **C** | 命中哪个场景 | `decide_strategy`（决策：取第一条命中 + 返回落选说明）；场景清单 9 条 | ✅ 已有 |
| **D** | 候选从哪来 | fuzzy 规则产出 → `collect_candidates` | ✅ 已有 |
| **E** | **候选先后次序** | 场景旋钮链 → **字段级表全空** → L1 产出顺序 | ❌ **缺口（最实）** |
| **F** | 调哪几个 | `judge_candidates`（禁入 → 上轮证伪 → 准入 → 落不了地 → satisfied → 名额） | ✅ 已有 |
| **G** | 改成多少 | 口径位已定型（`l2-stage-strategy-design.md` §12）；**非派生量目标值 = L1 原样透传** | ⚠️ 半缺 |
| **H** | 落地与自洽 | `build_adjusted_params` → `build_consistent_params` → `_detect_zero_landing` | ✅ 已有 |
| **I** | 落库与回执 | `_record_tuning_round` / `_settle_recommendation_adoption` | ✅ 已有 |
| **J** | 下一轮怎么推进 | `_find_ineffective_params` 退阶 | ✅ 已有 |

#### 4.2 E 环缺口的证据链（**为什么说它最实**）

1. `ScenarioStrategy.priority_table` 默认**空表**（字段声明见 `decide_adjustment.py`）；
2. **所有场景策略无一填表**（`decide_adjustment.py` 里 `priority_table` **零命中**）；
3. `judge_candidates` 的排序键 = `(场景旋钮链次序, table.priority_of(name), 候选原始下标)`
   （内部 `_sort_candidate_params`）⇒ 空表时 `priority_of` 恒返回 `default_priority=1000`
   ⇒ **第二排序键完全失效**；
4. ⇒ 实际次序 = **场景旋钮链内次序 → L1（fuzzy 规则库）产出顺序**；
5. 而场景的 `max_items=1`（U-01「一轮只指定一个调机对象」）⇒
   **「这一轮动哪个旋钮」实际由规则库的命中顺序决定**；
6. `PriorityTable.group_of`（业务分组）**零消费方** ⇒ 组级分组的**位子留好了、从没用过**。

**而业务答案其实已经有了** —— 规则原料 §7.2「各缺陷的动作顺序（一轮只动一个 ⇒ 顺序即优先级）」：

| 缺陷 | 顺序 |
|---|---|
| 短射 | 排除泄漏 → 胶量端 → （MEL 到头）转位 → 充填速度 → 压力受限排查 |
| 缩水 | 充填量 → 二段压力 → 二段时间 → 模温 → 熔温 → 充填速度 |
| 飞边 | 二段压力 → 胶量端 → 切换过冲 → 熔温 → 锁模力/模具 |
| 烧焦 | 清模/排气 → 熔温 → 背压 → 松退 → 充填速度 |
| 周期 | 熔温 → 模温 → 冷却时间 → 充填速度 → 各段时间冗余 |

⇒ **数据源现成**（§7.2）、**表达位现成**（`PriorityTable` 的 `group` / `priority`，
且 `ScenarioStrategy.priority_table` 就是「本场景的字段级优先级表」）、
**只差消费一环**（裁决层不读组间次序）。

⇒ 对应未决项：`docs/open-questions.md` **Q1**（是否要独立的「参数组级」配置层）、
**Q4**（L2 优先级顺序 —— 「现状只做『场景旋钮链 + 名额』，**组级次序未做**」）。

#### 4.3 G 环缺口（次实）

`judge_candidates` 的目标值带出步骤：保留项的**非派生量**目标值**原样**取自 L1 建议
⇒ L1 给多少就是多少，L2 不参与「改成多少」。
（`met_end_pos` 是唯一例外 —— 走 `fill_ratio` 口径，§12 已定型。）

---

### 5. 待办清单

| # | 事项 | 类型 | 状态 |
|---|---|---|---|
| **T1** | **环节模型是否显式建模**（还是维持「载体并列」，只补合格态） | 讨论 | 待议 |
| **T2** | 阶段与环节**两层分开还是统一**（§3） | 讨论 | ✅ **已定**（2026-11-27）：分开 —— 阶段表只服务缺陷选取 |
| **T3** | **E 环：组级次序落成数据 + L2 消费**（§4.2） | 实现 | 待拍板（数据落点：配置 JSON？场景内联？） |
| **T4** | **G 环：非派生量目标值口径**（L1 透传 ⇒ 谁来算） | 实现 | 挂起（与 §12 的 14.2 / 14.3 同族） |
| **T5** | 环节②「优化能耗/周期」的载体与目标值算法 | 实现 | 🟡 **两批已落地**（15.1 能耗 / 2026-12-01 周期）：**不新建载体** —— 场景自带候选 + 口径（能耗 = `step_down` 递减步进；周期 = `cool_time_step_down`，带物理下界钳制，作用于 `cool_t`）；✅ **省周期已落地**（L2 `qualified_cycle_time` + L3 `cool_time_step_down`）；⚠️ **步长 5% 待实测标定**（能耗 / 周期各自标定）；⚠️ **R3「降过头回退」** 仍预留（`qualified-tuning-boundary.md` §6 R3） |
| **T6** | 环节③「结束」的判据（何时算走完） | 设计 | 待议 |
| **T7** | 载体语义错位：`_resolve_primary_source` 是否该收窄为「环节内择优」 | 讨论 | 待议 |
| **T8** | ~~B 环「可能高估达成度」的修正（区分已解决 / 从未报过）~~ | 实现 | ✅ **已消失**（2026-11-27）：随 `derive_stage_progress` / `_log_stage_progress` 删除而消失（同 `optimize.md` 缺口 G7）；T9 编号不重排 |
| **T9** | A 环「阶段序选缺陷」vs 规则原料 U-08「Pareto 选缺陷」 | 讨论 | 待议（U-08 🔵 缺 Pareto 数据） |
| **T10** | **第 1 步 · 历史轴接入**：`history.last_action` / `history.last_defect` / `defect_position` | 实现 | ✅ **已完成**（2026-11-27）：口径已定并回写 `tuning-strategy.md` §2.8 / §2.8.3；实施后**校正了两处取数时机**（`last_defect` 取本轮反馈第一条、`last_action` 实时 diff —— 两者都不是从库里读，落库时才写）；验收 `pytest` 315 passed |
| **T11** | **第 1 步 · 签名形态收敛**：`collect_fields`（现 3 参）/ `build_adjustment_scheme`（现 4 参）加历史轴原料即撞「参数 ≤ 5」⇒ 需收敛成 **context dataclass** | 设计 | ✅ **已拍板**（2026-11-27）：收敛成 `AdjustmentContext`（契约见 `tuning-strategy.md` §2.8.3）；✅ **第 1 步已实施**（落点 `optimize_chain/context.py`，三个历史位收进 `AdjustmentHistory` 子结构） |
| **T12** | **初始化默认不带保压**：`hold_t_*` 必须显式写 0 + 开关入参（默认不带、可选带） | 实现 | ✅ **已实施**（2026-11-30）：开关落在 `process_set.with_holding`（可选键，缺省不带 ⇒ 前端不传即默认行为；**API 侧已在 `ProcessSetSchema` 登记** ⇒ 显式传 `true` 才带保压）；默认不产保压时间（各段显式写 0），**保压压力 / 速度照常产出**；验收 `pytest -q` 全仓 **326 passed** + `verify_hold_time_smoke` **20/0** + `test_holding_switch_api` **5/0**（API 边界三态）；口径已回写 `tuning-strategy.md` §2.9.2，落地实测见 `archive/adjustment-scheme-design.md` §12.11）⇒ ✅ **优化链路可开保压**（2026-11-30）：默认不带保压的工艺遇到缩水时，优化链路会**用同一份推理补出保压时间**（L2 场景 `holding_enable_first` + L3 口径 `holding_enable`）⇒ 不再出现「保压没开 ⇒ 缩水无从下手」；验收 `pytest -q` 全仓 **339 passed**（= 326 + 13），落地实测见 `archive/adjustment-scheme-design.md` §12.12 |
| **T13** | **抽出保压时间独立方法**（初始化与优化共用单一真相源）—— 签名与入参定成什么样？ | 设计 | ✅ **已拍板 + 已实施**（2026-11-27）：**只抽「保压时间」**（不抽压力 / 速度）⇒ `algorithms/expert/holding.py::derive_holding_time(HoldingTimeInput, coeffs)`；**初始化侧已改调**（公式只有一份）；验收 `pytest -q` 全仓 315 passed（口径已回写 `tuning-strategy.md` §2.9.3，落地实测见 `archive/adjustment-scheme-design.md` §12.10）⇒ ✅ **优化侧已接入**（2026-11-30）：service 层 `services/shared/holding_plan.py` 加载 **expert 规则库**重算各段保压时间（原料按 expert 口径 ORM 直取）⇒ 与初始化开着保压算出的数**逐位相同**；口径已回写 `tuning-strategy.md` §2.9.4，落地实测见 `archive/adjustment-scheme-design.md` §12.12 ⇒ ✅ **2026-12-03 口径修正**：优化侧原料改为**按 optimize 自己的 specs**（`OPTIMIZE_*_INFO_FIELDS`，键 = ORM 属性名；`runner_weight` 已补进 mold 契约），**不再 import expert 字段契约**、**不查 expert 规则库**（实测规则库只命中无条件 DEFAULT 规则 ⇒ 对保压时间无数值影响）⇒ 与初始化开着保压算出的数仍**逐位相同** |
| **T14** | **「保压未开启」落场景守卫**（判据：各段 `hold_t_*` 全为 0；与 `anchors.unlandable_params` 同构） | 实现 | ✅ **已实施**（2026-11-27）：落点 `optimize_chain/guards.py::holding_disabled` + `ScenarioStrategy.guard` 字段（`shrinking_first` 已挂）；**候选层处置** `holding_veto`（保压候选走 `yield_criteria` 的 `YIELD_UNLANDABLE` 类让位）；失败原因进 INFO 日志（旁路输出，不进业务对象）；验收 `pytest -q` 全仓 **321 passed**（口径已回写 `tuning-strategy.md` §2.9.1，落地实测见 `archive/adjustment-scheme-design.md` §12.2） |
| **T15** | **表 A：现象 → 成因判据** ＋ **表 B：工序段 → `exit_conditions`** | 数据 | 🟠 **定位已修正**（2026-11-30 用户口径）：表 A **不是必补的中间层** —— 「现象 → 场景」两层跳本身是一种合法策略形态，**策略可繁可简**，差别在**场景适配度** ⇒ 表 A 的实质是**场景清单的增补依据**；**重点上调到第 3 步（思维链 + 螺旋）** ⇒ 第 2 步不阻塞第 3 步（详见 `archive/adjustment-scheme-design.md` §12.11）；表 A / 表 B 待整理 |
| **T16** | **三态转移 ＋ 回撤四分类**（A 幅度回调 / B 成因回调 / C 工序段回调 / D 机制回调） | 机制 | 待议（第 3 步；§4 / §5）。⚠️ **两套轴别混**：三态（**支持 / 证伪 / 中性**）回答「上一轮那个动作，这轮帮不帮忙」；四类回撤回答「**动错了什么、该怎么退**」（A 幅度 / B 成因 / C 工序段 / D 机制）。⏳ **本轮做哪几类**：(a) **只做 B**（现象没变 ⇒ 换成因）/ (b) A + B（A 需「同一成因的另一侧」对照表）/ (c) 全做（需表 A + 表 B + 「建立机制」动作类型）/ (d) 本轮不做，聚焦思维链 + 螺旋；**倾向 (a)** —— B 型最高频且判据现成（`history.last_defect` vs 本轮 `defect_code`），A / C / D 都要新料 |
| **T17** | **「支持」分支（`effective` = 有改善）要不要单独动作** | 设计 | ⏳ **未决**：(a) **归 L1 做**（编排层把「上轮动作 + 上轮评价」喂给 L1，L1 在给建议时自决加大幅度）/ (b) **本轮不做**（支持分支只保留「不退阶」这层含义）；**倾向 (b)** —— ⚠️ **架构事实：目标值是 L1 产的，L2 改不了幅度**；(a) 要改算法层 + 另定「**针对上轮那个动作的局部加倍**」的业务口径 ⇒ 建议单独立一轮。⚠️ **别顺手启用**已被否的全局乘数（`fuzzy/engine.py::_trend_to_factor` 的 `improving=1.2` / `worsening=0.5`）—— 该路已拍板否决（时间错配 / 手段错配 / 全局 vs 局部，系数无业务出处），**刻意未启用** |
| **T18** | **「换成因」在机制上怎么表达**（B 型回撤的动作形态）| 设计 | ⏳ **未决**：(a) **换场景**（本轮换一个命中的场景）/ (b) **换候选池**（同场景内把上轮成因对应的旋钮从候选里剔掉）/ (c) **只留痕**；**倾向 (a)** —— 场景清单本就是「现象 + 判据 → 白名单」，(a) 不需要新引入「成因 → 旋钮」数据表。⚠️ **前置**：选 (a) 需把「上一轮命中的场景」进历史轴 —— `AdjustmentHistory` 现只有 `advised_params` / `defect` / `action`，`scheme.scenario_code` 目前**只进日志、未落库** ⇒ 取不到 |
| **T19** | **螺旋推进的「进入判据」起什么作用**（充填段完成判据）| 设计 | ⏳ **未决**：(a-1) **门槛**（充填没达标 ⇒ 不许进保压段相关场景，硬拦）/ (a-2) **优先级**（充填没达标 ⇒ 保压类场景排后面，软排）；**倾向 (a-2)** —— 硬拦会与「现象 → 场景」现行逻辑打架（现象本身已在表达充填状态）。⚠️ 判据本身归 T15（表 B：`exit_conditions`）；充填段判据**现成**（`observation.actual_product_weight` vs `mold.total_product_weight`），保压段「尺寸稳定」**判据缺**（观测项里没有尺寸）|
| **T20** | **思维链落在哪、给谁看** | 设计 | ⏳ **未决**：(a) **只进 `AdjustmentScheme.to_trace()`**（随建议落库，不新增字段）/ (b) **新增独立的思维链落库结构**（前端可读的一段话）；**倾向 (a)** —— 先让机器可读、可回溯；前端可读那层等 (a) 的形态稳定后再加。✅ **前置已拍板**（2026-11-30）：`to_trace()` **先留着** —— 当前全仓**无调用方**（连测试也没有）⇒ **不是死代码**，是预留落点；**本轮不删、不接线**；代码侧已在 `decide_adjustment.py::AdjustmentScheme.to_trace()` 的 docstring 标注此定位。⚠️ 本条只拍「留不留」，(a)/(b) 的选择仍待第 3 步开工时定 |

---

### 6. 一句话收口

> **调机逻辑是一条链，fuzzy / llm 是链上的经验载体，不是链本身。**
> 现状里载体坐在了骨架的位置上（优先级表被当成逻辑顺序），
> 于是「合格态」这类**环节**无处安放 ⇒ 掉进 fail-fast 的空洞。
>
> **环节②已于 2026-11-25（批次 15.1）落地** —— 落法印证了本文的判断：
> **不新建载体**，只把**调机策略**补齐（场景自带候选 + 口径解算目标值）。
>
> 当前主线：**有缺陷时的调机路径** —— 九环里 **E（次序）** 最实：
> 数据（规则原料 §7.2）与表达位（`PriorityTable` / `ScenarioStrategy.priority_table`）
> 都已具备，**只差 L2 消费组间次序**。
