# 缺陷位置字段重新设计（退役 DL 概念）

> **状态**：讨论稿 —— §3 已拍板，§6 各项**未拍板**，**未经拍板不得据此实施**。
> 口径拍板后需回写 `optimize.md`（对外契约）与 `tuning-strategy.md`（字段取值表）。

---

## 1. 背景与目标

新架构里「缺陷位置」目前靠 `DL<缺陷码><段号>` 这套命名承载（如 `DLWELDLINE7`）。
该命名来自**旧架构**（`inovance-cooperation/HsMoldingService`），是「让位置能当模糊推理的输入维度」
这一目的逼出来的编码方式，**不适合新架构**。

本轮目标：

1. **退役 DL 概念** —— 新架构的代码里不再存在「DL」这个语义；
2. **位置改为独立业务字段** —— 不重复编码缺陷码、不隐含坐标系；
3. **本轮范围：只做输入端** —— 前端候选 + 接口字段语义；位置暂不参与决策。

---

## 2. 现状诊断

### 2.1 DL 是旧架构的产物

旧架构三件套：

| 环节 | 位置 | 内容 |
|---|---|---|
| 位置枚举硬编码 | `HsMoldingService/mdprocess/const.py` `DEFECT_POSITION` | 15 项：「缺陷位置不指定」=0、「缺陷位置在1段」~「在6段」=1..6、「在第i、j个阀口间」=7..14 |
| 运行时拼推理维度 | `HsMoldingService/mdprocess/services/process_optimize_service.py:652-661`（另 717-725 / 787-794 同构） | `current_value_dict["DL"+defect+str(段号)] = 0.99` |
| 规则侧前件 | 规则串写 `DL<缺陷码><段号>` | 隶属度 0.99 表示「缺陷出现在此位置」 |

⇒ DL 的本质：**把「缺陷位置」翻译成 TSK 网络的一个输入维度**。
旧架构没有 service 层，位置是直接塞进推理网络的。

### 2.2 DL 名字糅合了三样东西

以 `DLWELDLINE7` 为例：

| 成分 | 作用 | 新架构是否还需要 |
|---|---|---|
| `DL` 前缀 | 标记「这是能当规则 IF 前件的维度」 | ❌ 旧架构「规则串里一切都是维度名」的产物 |
| `WELDLINE` | 绑定缺陷类型 | ❌ 与接口里已有的独立 `keyword_name` 字段**重复编码** |
| `7` | 位置序号 | ⚠️ 需要保留，但**必须标明坐标系** |

⇒ 现状坐标系混装（`category='defect_position'` 共 110 条）：

| 形态 | 条数 | 坐标系 |
|---|---|---|
| 「XX在 N 段」 | 96 | 充填序（产品沿充填方向的空间分段，N=1..6） |
| 「熔接痕在热流道i、j段阀口间」 | 8 | 阀口间（热流道） |
| 「XX在浇口侧」 | 6 | 区域标签 |

### 2.3 新架构现状：输入端齐、决策端空

| 环节 | 状态 | 位置 |
|---|---|---|
| 位置词条 | ✅ 在 DB keyword 表（110 条 `category='defect_position'`） | — |
| 前端候选 | ✅ 按 `DL<缺陷码>` 前缀过滤 + 尾部数字排序；**工艺参数零参与** | `frontend/.../DefectFeedback.vue:414-430` |
| 接口 | ✅ `position` 条件必填 | `backend/process/algorithms/fuzzy/specs.py:494` |
| 词条拉取 | ✅ 前端拉全量 keyword 后按 `category` 过滤 | `frontend/.../OptimizationCreate.vue:417-432` |
| fuzzy 算法层 | ✅ 仍拼 DL 维度 | `backend/process/algorithms/fuzzy/engine.py:1290-1297` |
| **service 层决策** | ❌ **零消费** | `optimize_chain` 全目录 grep `defect_position` 仅 3 处命中，全在 `decide_adjustment.py:2032/2053-2055` 的 `collect_fields`；18 个场景的 `conditions` 只用 `defect_code` + `defect_level` |
| **规则库** | ❌ 全库 2321 条中带 DL 前件仅 **20 条**（租户私库 `R20240702164137`，只覆盖 `DLOVERSIZE1/2`、`DLUNDERSIZE1/2`）；**base 903 条零 DL 前件** | — |

⇒ **用户选第 3 段还是第 5 段，给出的建议完全相同**；旧代码里那套「按位置分派」的能力在新架构里
**没有任何一条规则在用**。

---

## 3. 已拍板口径（本轮）

| # | 口径 |
|---|---|
| P1 | **新架构不应存在 DL 这个概念** —— 位置是独立业务字段，不是伪装成维度名的编码 |
| P2 | **本轮范围：只做输入端** —— 前端候选 + 接口字段语义；位置暂不参与决策 |
| P3 | **不建「缺陷 → 可用位置」映射表** —— 缺陷位置由前端反馈，不需要静态对应关系 |
| P4 | **110 条存量 DL 词条原样冻结** —— 不迁移、不删除、不改写 |
| P5 | **`position` 仍必填**（R1-a）—— 不引入「不指定」档：旧代码的「不指定」靠 if-else 补丁兜底（gas_veins 用主打段、其它用第 1 段），正是要退役的坏味道 |
| P6 | **算法层 DL 残留一并退役**（R2-a）—— 但处置是**换判据**而非删函数（见 §4.4 修正） |
| P7 | **私库 20 条 DL 前件规则暂留**（R3-c）—— 迁移到新位置编码需改写 20 条规则串 + 让 fuzzy 认新维度名 ⇒ 强依赖 P6 落地后统一处理；本轮不动 |
| P8 | **「充填序上界 = 本轮 inj_stg」成立，但标注为工艺假设**（R4-a）—— 产品空间分段数由**模具型腔**定、注射段数由**工艺**定，两者不恒等（1 段注射打满整个产品是常态）⇒ 写进注释当假设，不当恒等式 |
| P9 | **`allow-create` 保留**（R5-a）—— 现场反馈可能超清单；超清单值做提示 |
| P10 | **位置候选清单放前端常量**（R6-a）—— 15 项稳定不变 + 本轮不动后端契约 + 已有 `constants/` 目录 |

---

## 4. 设计方案

### 4.1 位置候选：通用清单（不绑缺陷码）

候选不再随缺陷类型变化 —— 缺陷位置本就由前端反馈，用户选什么就是什么。
清单取自现有词条去重后的**坐标系全集**（= 旧代码 `DEFECT_POSITION` 的 15 项）：

| 编码 | 显示 | 坐标系 | 段数约束 |
|---|---|---|---|
| `POS_FILL_1` … `POS_FILL_6` | 在1段 … 在6段 | 充填序 | **序号 ≤ 本轮 `inj_stg`** |
| `POS_GATE_SIDE` | 浇口侧 | 区域标签 | 无 |
| `POS_VALVE_1_2` … `POS_VALVE_8_9` | 在第1、2个阀口间 … 在第8、9个阀口间 | 阀口间（热流道） | 无 |

⚠️ **「充填序上界 = 本轮 inj_stg」隐含的工艺假设**：产品沿充填方向的空间分段数与注射分段数对齐。
产品分段实际由模具型腔决定、注射段数由工艺决定，两者并非恒等（1 段注射打满整个产品是常态）。
该假设需在 §6-4 复核。

### 4.2 位置值格式

```
反馈缺陷 = { keyword_name: 'SHORTSHOT', level: 'low', position: 'POS_FILL_3' }
                                          ↑ 已有独立字段      ↑ 不带缺陷码、不带 DL 前缀
```

- 接口字段仍是 `Optional[str]`，**类型不变**；
- 值的语义从「DL 维度名」变为「位置编码」；
- **不再重复编码缺陷码**（缺陷码已有 `keyword_name` 字段表达）。

### 4.3 段号约束接线

| 端 | 改动 |
|---|---|
| 前端 | `OptimizationCreate.vue` 从当前轮 `parameterToFlat(activeRound.value?.parameter)` 取 `inj_stg`，作为 prop 传给 `DefectFeedback` |
| 前端 | `DefectFeedback.vue` 过滤：充填序类位置只保留序号 ≤ `inj_stg` 的项；阀口间与浇口侧不受约束 |

### 4.4 代码改动清单

**前端**

| 文件 | 改动 |
|---|---|
| `frontend/src/constants/`（新增位置清单常量文件） | 15 项通用位置清单：编码、显示名、坐标系、序号 |
| `frontend/src/views/process/optimization/components/DefectFeedback.vue` | 候选来源由 `props.positionKeywords`（DB 词条）改为通用清单常量；按 `inj_stg` 过滤；`getPositionOptions` 的 `startsWith('DL'+缺陷码)` 逻辑删除 |
| `frontend/src/views/process/optimization/pages/OptimizationCreate.vue` | 传 `inj-stg` prop；`positionKeywords` 的拉取与传递若确认无用则一并撤下 |

**后端（输入端范围）**

| 文件 | 改动 |
|---|---|
| `backend/process/services/optimize_chain/defect_selection.py` | `position` 字段注释：语义由「DL + 缺陷名 + 段号」改为「位置编码」 |
| `backend/process/algorithms/fuzzy/specs.py:494` | `position` 的 description 语义更新；「条件必填」是否保留见 §6-1 |

**算法层残留（DL 概念在代码里的落点）** —— 按 P6 一并退役：

| 文件 | 改动 |
|---|---|
| `backend/process/algorithms/fuzzy/fuzzy_core/parsing.py:126` `is_position_name()` | **换判据**（不是删除）：`DL` 前缀（存量规则里的位置名）**+** `POS_` 前缀（新位置编码）。⚠️ 删掉整个函数会让新位置编码被 `is_param_name` 当成**工艺参数名** ⇒ 进参数集合、进推荐结果的参数集 ⇒ 冒出非参数条目 |
| `backend/process/algorithms/fuzzy/fuzzy_core/rules_filter.py:155-173` `_collect_defect_names()` | docstring 的位置名示例更新；**逻辑不动** |
| `backend/process/algorithms/fuzzy/engine.py:1290-1297` | **行为不动** —— `defect_profiles.get(position)` 天然只对「规则里出现过的维度名」生效：新位置编码暂无规则引用 ⇒ 不参与推理（符合 P2 本轮范围）；用户手打存量 `DL*` 值时私库规则仍可命中。补注释说明该前提 |

⚠️ **对原方案的修正**：原写「删除 `is_position_name`（全仓唯一调用点、代价≈0）」**不成立** ——
该函数是 `is_param_name` 的**排除分支**（位置名不算工艺参数名），删掉会让存量 DL 规则里的
`DLOVERSIZE1` 被当成工艺参数 ⇒ 进参数集合 ⇒ 进推荐结果的参数集 ⇒ 出现非参数条目。
正确处置是**换判据**，不是删函数。

### 4.5 存量处置

- **110 条 `DL*` 位置词条**：原样冻结（P4）。前端不再读它们作候选来源；它们在 DB 里继续存在，
  作为历史数据与旧规则的引用目标。
- **租户私库 20 条 DL 前件规则**：`DLOVERSIZE1/2`、`DLUNDERSIZE1/2` ⇒ 位置值改名后不再命中。
  处置见 §6-3。

---

## 5. 影响面与兼容

| 影响项 | 评估 |
|---|---|
| base 库规则匹配 | **零影响** —— base 903 条零 DL 前件 |
| service 层建议输出 | **零影响** —— `defect_position` 本就零消费，场景条件只用 `defect_code` + `defect_level` |
| 私库 20 条 DL 规则 | **失效**（不再命中）—— 影响面小但需拍板处置（§6-3） |
| 前端反馈交互 | 变化 —— 候选列表从「按缺陷类型分」变为「通用清单 + 按 `inj_stg` 截断」 |
| 存量反馈数据 | 历史反馈里的 `position` 仍是 `DL*` 格式；读取历史时不校验格式即可兼容 |

---

## 6. 拍板结果（R1–R6 已全部拍板，2026-12-02）

| # | 问题 | 拍板 | 依据 |
|---|---|---|---|
| R1 | `position` 是否仍**必填**？旧代码有「缺陷位置不指定」档（=0），新架构是否保留「不指定」 | ✅ **(a) 保留必填** | 旧代码的「不指定」靠 if-else 补丁兜底（gas_veins 用主打段、其它用第 1 段），正是要退役的坏味道 |
| R2 | 算法层 DL 残留是否一并退役（**跨出「只做输入端」范围**） | ✅ **(a) 一并退役** | `DL` 概念在代码里的落点只有 `parsing.is_position_name` 一处判据 —— 换掉它，代码里就没有 DL 概念了（⚠️ 处置是**换判据**不是删函数，见 §4.4 修正） |
| R3 | 租户私库 20 条 DL 前件规则 | ✅ **(c) 暂留** | 迁移到新位置编码需改写 20 条规则串 + 让 fuzzy 认新维度名 ⇒ 强依赖 P6 落地后统一处理；本轮不动 |
| R4 | 「充填序上界 = 本轮 `inj_stg`」这个**工艺假设**是否成立为长期口径？ | ✅ **(a) 成立，但标注为近似** | 产品空间分段数由模具型腔定、注射段数由工艺定，1 段注射打满整个产品是常态 ⇒ 写进注释当工艺假设，不当恒等式 |
| R5 | `allow-create` 是否保留（用户可填清单外的位置）？ | ✅ **(a) 保留** | 现场反馈可能超清单；超清单值做提示即可 |
| R6 | 位置候选清单放**前端常量**还是**后端接口返回**？ | ✅ **(a) 前端常量** | 15 项稳定不变 + 本轮不动后端契约 + 已有 `constants/` 目录 |

---

## 7. 实施记录（2026-12-02 已实施，待验收）

**已落地**

| # | 文件 | 改动 |
|---|---|---|
| 1 | `frontend/src/constants/defect-position.ts`（新增） | 15 项通用位置清单 + 按 `inj_stg` 过滤 + 自定义值判定 |
| 2 | `frontend/src/views/process/optimization/components/DefectFeedback.vue` | 候选来源改清单常量；按 `inj_stg` 截断充填序；`allow-create` 保留 + 超清单值提示；props 去掉 `positionKeywords`、加 `injStg` |
| 3 | `frontend/src/views/process/optimization/pages/OptimizationCreate.vue` | 传 `:inj-stg`；撑下 `positionKeywords` 的拉取与传递 |
| 4 | `backend/process/algorithms/fuzzy/fuzzy_core/parsing.py` | `is_position_name` 判据扩容（`POS_` + 存量 `DL`） |
| 5 | `backend/process/algorithms/fuzzy/fuzzy_core/rules_filter.py` | docstring 的位置名示例更新 |
| 6 | `backend/process/algorithms/fuzzy/engine.py` | 位置维度拼装补注释（**行为不变**） |
| 7 | `backend/process/services/optimize_chain/defect_selection.py` | `position` 字段注释 |
| 8 | `backend/process/algorithms/fuzzy/specs.py` | `position` 的 desc 更新 |
| 9 | `backend/tests/test_fuzzy_algo_offline.py` | 新增 2 条测试（位置编码参与推理 / 位置名不算工艺参数名） |
| 10 | `docs/optimize.md` / `docs/tuning-strategy.md` | 对外契约与字段取值表回写 |

**验收**：后端 `pytest` **451 passed**（改前 449 + 新增 2）；前端 `type-check` EXIT=0、`build` EXIT=0、
eslint **0 errors**（warnings 为全仓统一的引号风格存量）。

**本轮明确不做**

- 110 条存量 DL 词条：原样冻结（P4）
- 租户私库 20 条 DL 前件规则：暂留（P7）
- service 层场景条件：位置仍不参与决策（P2）
- 规则编辑页（`RuleMethodForm.vue`）：仍用 110 条 DL 词条选前件 ⇒ `is_position_name` 的
  `DL` 分支**必须保留**（存量规则仍引用这些维度名）

**下一轮接续点**

- 本文待验收后移入 `docs/archive/`
- 后续范围（不在本文）：位置参与 service 层决策；私库 DL 规则迁移 / 退役；
  `RuleKeyword` 表补 `POS_*` 词条（规则侧要能写新位置编码时）
