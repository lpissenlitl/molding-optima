# 缺陷位置契约设计（三组位置模型）

> **状态**：**已实施**（2026-12-02）—— §4 口径已拍板并落地；实际改动见 §6，验收结果见 §8。
> 现行口径已回写 `optimize.md` §九（对外契约）与 `tuning-strategy.md` §2.8.2（字段取值表）⇒ **本文已归档**。
> 前一稿 [`defect-position-redesign.md`](defect-position-redesign.md) 的现行口径已提炼进实时文档。
> **术语订正**（2026-12-02）：本文原以「位置族」指代同一概念，按用户口径统一改称「**位置组**」—— 代码标识符、契约 JSON 键（`groups` / `defect_groups`）与诊断 kind（`group_mismatch`）同步改名。

---

## 1. 背景与本轮目标

本轮要解决的是：**缺陷位置的候选没有按缺陷过滤，段位上界也不随工艺参数走。**

上一轮把 DL 概念退役、位置改成独立业务字段，落地形态是「一张 15 项通用清单 + 按 `inj_stg` 截断」。实际交互暴露三个问题：

| # | 问题 | 现象 |
|---|---|---|
| 1 | **清单不随缺陷变** | 缩水、熔接痕、飞边共用同一张表；「浇口侧」「阀口间」对所有缺陷开放 |
| 2 | **上界只有一个参数** | 所有缺陷都按 `inj_stg` 截断，而缩水是保压域缺陷 |
| 3 | **位置项有一半是空壳** | 「浇口侧」在存量词条中并不存在（见 §2.2 订正） |

本轮目标：

1. **位置反馈按缺陷分流** —— 每个缺陷只出现对它成立的位置坐标系；
2. **段位上界随工艺参数走** —— 充填序看 `inj_stg`，保压序看 `hold_stg`；
3. **位置成为前后端共享的契约** —— 后端定义并提供只读查询接口；前端持有同构定义，按契约渲染候选，不再在前端硬编码位置语义。

---

## 2. 现状诊断

### 2.1 旧架构里 DL 的真相

旧架构三件套：

| 环节 | 位置 | 内容 |
|---|---|---|
| 位置枚举硬编码 | `HsMoldingService/mdprocess/const.py` `DEFECT_POSITION` | 15 项：「缺陷位置不指定」=0、「缺陷位置在1段」~「在6段」=1..6、「在第i、j个阀口间」=7..14 |
| 前端提交 | `HsMoldingWeb/.../create.vue` | **中文位置串**（「缺陷位置在1段」/「在第1、2个阀口间」/「缺陷位置不指定」） |
| 运行时拼推理维度 | `mdprocess/services/process_optimize_service.py:652-661`（另 717-725 / 787-794 同构） | `current_value_dict["DL"+defect+str(段号)] = 0.99` |

⇒ **DL 是后端把「缺陷位置」翻译成 TSK 网络输入维度名时拼出来的**。前端从未提交过 DL。
⇒ DL 的前缀 `DL` + 缺陷码 + 段号里，**缺陷码部分承担的是「坐标系区分」的职责**（`DLSHRINKAGE2` 与 `DLFLASH2` 的「2」不是一回事）。上一轮退役 DL 时这个职责被丢掉了，本轮必须由位置组前缀重新承担。

### 2.2 存量 110 条 `defect_position` 词条的实际构成

| 形态 | 条数 | 说明 |
|---|---|---|
| 「XX在 N 段」 | 96 | 16 个缺陷码 × 6 段 |
| 「熔接痕在热流道i、j段阀口间」 | 8 | 仅 `DLWELDLINE7..14` |
| **合计** | **110** | **17 个缺陷码** |

⚠️ **订正前一稿的事实错误**：前一稿 §2.2 写「「XX在浇口侧」6 条」—— **实测为 0 条**。
含「浇口」的 6 条是 `DLGATEMARK1..6`「**浇口印**在N段」，与「浇口侧」无关。「浇口侧」是前一稿凭空造的项。

⇒ 两条存量事实：

- **阀口间只属熔接痕** —— 它天然是熔接痕的专属坐标系，不需要额外规则去「过滤」；
- **不存在区域标签维度** —— 存量词条里没有「浇口侧」这类"不属于任何段"的位置表述。

### 2.3 上一轮实施的结果，与本轮推翻的部分

上一轮（2026-12-02）已实施 10 项改动，本轮处置如下：

| 上一轮口径 | 本轮处置 |
|---|---|
| P1 退役 DL 概念 | ✅ 延续 |
| P2 本轮只做输入端，位置不参与决策 | ✅ 延续 |
| P4 110 条存量 DL 词条原样冻结 | ✅ 延续 |
| P5 `position` 必填、不引入「不指定」档 | ✅ 延续 |
| P6 算法层位置名判据换判据（不删函数） | ✅ 延续（本轮新增的 `POS_PACK_` / `POS_VALVE_` 已被 `POS_` 前缀覆盖） |
| P7 私库 20 条 DL 前件规则暂留 | ✅ 延续（迁移语义问题见 §7.3） |
| P9 `allow-create` 保留、超清单值做提示 | ✅ 延续 |
| **P3 不建「缺陷 → 可用位置」映射表** | ❌ **本轮取代** —— 缺陷→位置组的归属是业务事实，见 N13 |
| **P8 充填序上界 = `inj_stg`（工艺假设）** | ⚠️ **本轮细化** —— 仍成立，但只是 `fill` 组的上界；`pack` 组另有上界 |
| **P10 位置候选清单放前端常量** | ❌ **本轮取代** —— 契约改由后端定义并下发，见 N10 |

### 2.4 缺陷码与阶段（后端唯一口径）

`backend/process/services/optimize_chain/stage_table.py::DEFECT_STAGE_MAP`，共 **17 码**：

| 阶段 | 码 | 数量 |
|---|---|---|
| `injection` 注射段 | SHORTSHOT、FLASH | 2 |
| `packing` 保压段 | SHRINKAGE、UNDERSIZE、WARPING、OVERSIZE | 4 |
| `appearance` 外观段 | WATERRIPPLE、GASVEINS、TOPWHITE、HARDDEMOLDING、ABERRATION、WELDLINE、AIRTRAP、MATERIALFLOWER、BURN、GATEMARK、SHADING | 11 |

⚠️ **「缺陷的调机阶段」≠「缺陷的位置坐标系」**，两者必须分开看：

- 变形（WARPING）调机阶段属 `packing`（改的是收缩/冷却不均），但位置描述是「翘的方向」——空间语言；
- 缩水（SHRINKAGE）调机阶段属 `packing`，位置用保压序。

⇒ **位置组归属不能由阶段表推导**（见 N13）。

---

## 3. 工艺模型：位置反馈的是什么

### 3.1 用户口述模型

用户原话（2026-12-02）：

> 「我们要反馈缺陷出现的位置。一般我们按照顺序 1、是近浇口、n、是充填末端。如果注射有5段，那么每段对应的就是产品的对应位置，保压也有保压对应的位置，这其实是一种相对契约，方便推理规则用的。」

⇒ **位置 = 缺陷出现的产品位置**；产品被切成若干空间分区，段号即分区序号。
⇒ 两套坐标系是**相对契约** —— 约定俗成，不依赖模具明细，规则库可直接按「组 + 段号」消费。

### 3.2 两套空间切法，方向相反

| | 充填序 | 保压序 |
|---|---|---|
| 工艺动作 | 把料打进去 | 把料补匀、把应力放掉 |
| 段序 | **1 = 近浇口 → n = 充填末端** | **1 = 远端/末端 → n = 近浇口** |
| 典型分区 | 近浇口 / 主体 / 充填末端 | 远端末端 / 主体厚壁 / 近浇口 |
| 段数来源 | `inj_stg` | `hold_stg` |

行业口诀：**「一段保远端，二段保主体，三段保浇口」**。

⇒ 两套切法**粒度不同、方向相反、互不对齐**。

### 3.3 为什么不能只换参数不换坐标系

若缩水仍用充填序、只把上界换成 `hold_stg`：`hold_stg = 1` 时缩水只剩「充填1段」可选 —— 而充填 1 段是**近浇口**，那里恰恰基本不会缩水。

换到保压序后 `hold_stg = 1` = 保压 1 段 = **远端**，正是缩水高发区。

⇒ **坐标系与上界参数必须同源**。这是模型的自洽性判据，也是本轮采用两套坐标系的直接原因。

### 3.4 「浇口侧」为什么可以删

- 充填序第 1 段 = 近浇口
- 保压序最后一段 = 近浇口

两个坐标系都已能表达「近浇口」，独立的区域标签没有独占语义 ⇒ **删除**。

（若将来确有「既不在任何段内、也不确定方向」的需求，作为第 4 个组加入即可 —— 三组模型是开放的。）

---

## 4. 已拍板口径（2026-12-02）

| # | 口径 |
|---|---|
| N1 | **位置反馈按缺陷分流** —— 每个缺陷只出现对它成立的位置组 |
| N2 | **位置组模型 = `fill`（充填序）/ `pack`（保压序）/ `valve`（阀口间）** —— **本轮只落地前两组**，`valve` 组留待后续（口径已定、编码未启用） |
| N3 | **前缀承载「工艺动作组 / 模具结构组」，不承载单个缺陷** —— 按缺陷命名即 DL 换皮（见 §5.2） |
| N4 | **编码取 `POS_FILL_n` / `POS_PACK_n` / `POS_VALVE_i_j`** —— 原提议 `POS_SHRINK_n` 被否（`SHRINK` 会被读成缺陷「缩水」）；`POS_PACK_` 而非 `POS_HOLD_`（`hold_` 在规则库是参数名前缀 `hold_pres_2`，位置用 `POS_HOLD_2` 易被误读为参数） |
| N5 | **充填序上界 = `inj_stg`，保压序上界 = `hold_stg`** —— 坐标系与上界同源（§3.3） |
| N6 | **变形归 `fill` 组** —— 位置描述是「翘的方向」，属空间语言；`pack` 组答不了「往哪边翘」 |
| N7 | **尺寸偏小 / 尺寸偏大归 `pack` 组** —— 欠补 / 过补与缩水同组 |
| N8 | **「浇口侧」删除** —— 被 `fill` 第 1 段与 `pack` 末段吸收（§3.4） |
| N9 | **阀口间只属熔接痕**，编号按模具热流道喷嘴数动态生成（本轮不启用） |
| N10 | **契约由后端定义并提供只读查询接口** —— `GET /processes/position-contract/` |
| N11 | **前端持有同构定义，不依赖接口** —— 前端按同一套组定义与缺陷映射渲染候选；两侧一致由后端测试交叉校验（§5.4） |
| N12 | **后端对位置值只做诊断、不硬拦** —— P9 `allow-create` 延续 |
| N13 | **缺陷→组映射是显式业务事实，不由阶段表推导** —— 调机阶段 ≠ 位置坐标系（§2.4） |
| N14 | **段位静态上界取自工艺参数记录表** —— 工艺参数表里该组有几列就有几段（前端 `settingProcessForm` / 后端 `GROUP_MAX_STAGES`），**不在契约里写死数字** |
| N15 | **实际可选按本轮实际段数截断** —— 静态上界只是天花板，用户只能选到本轮真实存在的段 |

---

## 5. 位置契约

### 5.1 位置组定义（本轮落地两组）

| 组 | 前缀 | 显示名 | 段序方向 | 段数来源 | 覆盖缺陷 | 状态 |
|---|---|---|---|---|---|---|
| `fill` | `POS_FILL_n` | 充填n段 | 1 近浇口 → n 充填末端 | `inj_stg` | injection 2 码 + appearance 11 码 + WARPING | ✅ 已落地 |
| `pack` | `POS_PACK_n` | 保压n段 | **1 远端/末端 → n 近浇口** | `hold_stg` | SHRINKAGE / UNDERSIZE / OVERSIZE | ✅ 已落地 |
| `valve` | `POS_VALVE_i_j` | 在第i、j个阀口间 | 编号 = 热流道自身分段 | 模具热流道喷嘴数 | WELDLINE | ⏸ 本轮不启用 |

- 段数**静态上界**取自工艺参数记录表（不在契约里写死数字）：
  - `fill` 组 = 注射最大段数（前端 `settingProcessForm.injection.max_stage` / 后端 `GROUP_MAX_STAGES['inj_pos']`）；
  - `pack` 组 = 保压最大段数（`settingProcessForm.holding.max_stage` / `GROUP_MAX_STAGES['hold_pres']`）；
- **实际可选**再按本轮实际段数截断（`inj_stg` / `hold_stg`）⇒ 用户只能选到本轮真实存在的段；
- `valve` 组值个数 = 喷嘴数 − 1（相邻对），上限 8（贴存量 `DLWELDLINE7..14` 的 9 个阀口）。

### 5.2 前缀粒度判据

| 命名方式 | 例 | 判定 |
|---|---|---|
| 按**单个缺陷** | `POS_SHRINK_2`、`POS_UNDERSIZE_2`、`POS_OVERSIZE_2` | ❌ **DL 换皮** —— packing 域 3~4 个缺陷就要 3~4 套前缀，18 码会退回 DL 的规模，且位置值重复编码了缺陷码（缺陷码已有 `keyword_name` 字段） |
| 按**工艺动作组 / 模具结构组** | `POS_FILL_2`、`POS_PACK_2`、`POS_VALVE_1_2` | ✅ **可扩充** —— 一个组可被多个缺陷复用；新增场景 = 新增一组，已有编码一个不动 |

### 5.3 契约 JSON

```json
{
  "contract_version": "1.0",
  "groups": {
    "fill": {
      "prefix": "POS_FILL_",
      "semantic_source": "action",
      "action_label": "充填",
      "label_template": "充填{n}段",
      "order_note": "1 = 近浇口 → n = 充填末端",
      "max_slots": 6,
      "bound": { "source": "process_param", "param": "inj_stg" }
    },
    "pack": {
      "prefix": "POS_PACK_",
      "semantic_source": "action",
      "action_label": "保压",
      "label_template": "保压{n}段",
      "order_note": "1 = 远端末端 → n = 近浇口",
      "max_slots": 5,
      "bound": { "source": "process_param", "param": "hold_stg" }
    }
  },
  "defect_groups": {
    "SHORTSHOT": ["fill"],
    "FLASH": ["fill"],
    "SHRINKAGE": ["pack"],
    "UNDERSIZE": ["pack"],
    "OVERSIZE": ["pack"],
    "WARPING": ["fill"],
    "WELDLINE": ["fill"],
    "TOPWHITE": ["fill"],
    "GASVEINS": ["fill"],
    "WATERRIPPLE": ["fill"],
    "AIRTRAP": ["fill"],
    "MATERIALFLOWER": ["fill"],
    "BURN": ["fill"],
    "HARDDEMOLDING": ["fill"],
    "ABERRATION": ["fill"],
    "GATEMARK": ["fill"],
    "SHADING": ["fill"]
  }
}
```

**字段语义**

| 字段 | 含义 |
|---|---|
| `groups[*].semantic_source` | `action` = 工艺动作组；`structure` = 模具结构组 |
| `groups[*].label_template` | 显示名模板（前端渲染，不自行拼文案） |
| `groups[*].order_note` | 段序方向说明 —— 前端原样展示为分组标题 |
| `groups[*].max_slots` | 段号型的静态上界 = 工艺参数记录表里该组的最大段号 |
| `groups[*].bound` | 动态上界来源：`process_param` = 本轮工艺参数；`mold_nozzle_count` = 模具热流道喷嘴数 |
| `defect_groups` | 缺陷码 → 可用组列表（**显式业务事实**，N13） |

`WELDLINE` 本轮只归 `fill` 组（`valve` 组未启用）。

### 5.4 真相源与两侧定义

```
backend/process/services/optimize_chain/stage_table.py        ← 缺陷→调机阶段（已有，唯一真相源）
backend/process/services/optimize_chain/position_contract.py   ← 位置组定义 + 缺陷→组映射（本轮新增）
              ↓ 生成契约快照
        GET /processes/position-contract/                      ← 只读查询接口（前端不依赖）

frontend/src/constants/defect-const.ts                          ← 前端同构定义（组 + 缺陷映射 + 实例化）
              ↓ 通用实例化（组 × 段号）
              候选（按缺陷分流 + 按本轮段数截断）
```

- `defect_groups` **手工显式声明**（N13），由后端测试交叉校验：**17 码与 `stage_table.DEFECT_STAGE_MAP` 的键集合必须完全一致**（漏一个码 = 该缺陷在界面选不到位置）；
- **两侧各持一份定义**（N11）—— 前端不拉接口也能出候选；一致性不靠人盯，靠 `test_position_contract.py` **解析前端定义文件**并与后端逐项比对（契约版本 / 缺陷→组映射 / 组前缀 / 上界参数）；
- 段位静态上界同样两侧同源：前端取 `settingProcessForm`（工艺参数记录表），后端取 `GROUP_MAX_STAGES`（参数表最大段号）⇒ 后端测试断言两者相等；
- 契约由**代码定义**而非 DB 表 —— 需要类型约束与可测试性；DB 里 110 条 `DL*` 词条按 P4 继续冻结，两套互不干扰。

### 5.5 前后端分工

| 端 | 职责 |
|---|---|
| 后端 | 定义组与映射；提供契约只读接口；提交时按契约校验位置值并**落诊断**（不硬拦，N12） |
| 前端 | 持有同构定义；按缺陷码查 `defect_groups` → 取组 → **通用实例化**出具体值；**不硬编码任何组的编码与文案** |
| 前端 | 上界取数：本轮 `inj_stg` / `hold_stg`（来自 `parameterToFlat`）；静态上界取 `settingProcessForm` 的工艺参数记录表 |

本轮两组都是**段号型**（1..N），前端只需一个生成器；`valve` 组启用时再加一个「相邻对」生成器。

### 5.6 兜底与诊断

| 场景 | 处置 |
|---|---|
| 缺陷码未登记在映射表 | 不出预设候选 —— `allow-create` 仍在（用户可手输），前端提示「自定义位置将原样提交」 |
| `inj_stg` / `hold_stg` 缺失或 0 | 不约束上界 —— 该组给满静态上界（沿用现有「参数未就绪不拦用户」的行为） |
| 本轮段数 < 静态上界 | 截断到本轮段数（N15）—— 用户只能选到本轮真实存在的段 |
| 提交的位置值不属于任何组 | 后端**不拒绝**（N12），落诊断 —— 让「有多少反馈用了契约外的位置」可观测，供后续挖掘分析 |
| 提交的位置值属于别的组 | 后端**不拒绝**，落「组不匹配」诊断 —— 缩水选了充填序这类错配可观测 |
| 提交的位置值段号超本轮段数 | 后端**不拒绝**，落「段号越界」诊断 |

---

## 6. 代码改动清单（本轮已实施）

**后端**

| 文件 | 改动 | 状态 |
|---|---|---|
| `backend/process/services/optimize_chain/position_contract.py`（新增） | 位置组定义 + `defect_groups` + 契约快照生成 + 取值解析与诊断（零 ORM、零 Django，与 `stage_table.py` 同风格） | ✅ |
| `backend/process/views/processes.py` | 新增 `PositionContractView`（GET，`require_login`） | ✅ |
| `backend/process/urls.py` | 新增 `processes/position-contract/` | ✅ |
| `backend/process/services/parameter_optimize.py` | service 预处理层：缺陷选取**之前**校验位置值，把诊断挂进 `defect_selection` 留痕（不拦截） | ✅ |
| `backend/process/services/optimize_chain/__init__.py` | 模块表补 `position_contract.py`；修正「零算法层依赖」的旧表述 | ✅ |
| `backend/process/algorithms/fuzzy/engine.py` | `_extract_defect_context` docstring 里「`position`：缺陷位置（`DL` + 缺陷名 + 段号）」改为「位置组编码」 | ✅ |
| `backend/process/algorithms/fuzzy/library/contracts.py` | `defect_position` 字段注释同上 | ✅ |
| `backend/process/algorithms/fuzzy/fuzzy_core/parsing.py` | `is_param_name` docstring 补 `POS_` 前缀（判据本身已是两者都收，不改逻辑） | ✅ |
| `backend/process/schemas/optimization.py` | `position` 的说明改为「位置组编码」 | ✅ |
| `backend/tests/test_position_contract.py`（新增） | 契约快照；17 码与 `stage_table` 键集合一致；组前缀不互相误判；诊断四类；**前后端两侧定义逐项比对** | ✅ |

**前端**

| 文件 | 改动 | 状态 |
|---|---|---|
| `frontend/src/constants/defect-const.ts` | 从「15 项常量清单」改为「契约定义 + 通用实例化」：组定义、缺陷映射、契约版本；对外 `getDefectPositionOptions(defectCode, ctx)`；`isKnownDefectPosition` 改为按契约判定 | ✅ |
| `frontend/src/views/process/optimization/components/DefectFeedback.vue` | 候选按**缺陷码**取（`getPositionOptions(defect)`）；新增 prop `holdStg`；`allow-create` 保留 | ✅ |
| `frontend/src/views/process/optimization/pages/OptimizationCreate.vue` | 新增 `currentHoldingStage`（取 `parameterToFlat` 的 `hold_stg`）并下传 | ✅ |
| `frontend/src/types/optimization.ts` | `position` 字段说明改为「位置组编码」 | ✅ |

**明确不做**

- 110 条存量 `DL*` 词条：原样冻结（P4）
- 租户私库 20 条 DL 前件规则：暂留（P7）
- 位置参与 service 层决策：仍不做（P2）
- 规则编辑页（`RuleMethodForm.vue`）的 `DL` 词条选择：不动（存量规则仍引用这些维度名）
- `valve` 组：本轮不启用（口径已定，编码与实例化留待后续）
- 前端不调契约接口（两侧各持一份定义，N11）

---

## 7. 影响面与兼容

### 7.1 影响面

| 影响项 | 评估 |
|---|---|
| base 库规则匹配 | **零影响** —— base 903 条零 DL 前件 |
| service 层建议输出 | **零影响** —— `defect_position` 本就零消费，场景条件只用 `defect_code` + `defect_level` |
| 私库 20 条 DL 规则 | 仍失效（沿用 P7 暂留） |
| 算法层位置名判据 | **零影响** —— `is_position_name` 的 `POS_` 前缀判据已覆盖 `POS_FILL_` / `POS_PACK_` / `POS_VALVE_` |
| 前端反馈交互 | **变化** —— 候选从「通用清单」变为「按缺陷分流 + 按组实例化」 |
| 新增接口 | 1 个 GET（契约） |

### 7.2 存量反馈数据的语义回查

| 旧值 | 旧语义 | 新对应 | 是否一致 |
|---|---|---|---|
| `DL<缺陷>n`（n ≤ 6，充填类） | 空间充填序（1 近浇口 → n 末端） | `POS_FILL_n` | ✅ 一致 |
| `DLSHRINKAGE n` / `DLUNDERSIZE n` / `DLOVERSIZE n` | **空间**充填序 | `POS_PACK_n` | ❌ **不一致** —— 旧 = 空间第 n 段，新 = 保压第 n 段（**方向相反**） |
| `DLWELDLINE7..14` | 阀口间 | `POS_VALVE_i_j` | ✅ 一致 |

⚠️ 做历史反馈数据分析时，packing 类缺陷的旧位置值**不可与新值直接对照**。

### 7.3 待决（不在本轮范围）

- **私库 20 条 DL 前件规则的迁移语义** —— `DLOVERSIZE1/2`、`DLUNDERSIZE1/2` 的「1/2」原是**空间**段号，而新 `POS_PACK_n` 是**保压**段号。迁移到哪一组取决于规则作者当初的意图（是在说"产品在第几段"，还是在说"第几段保压"）⇒ 需要规则作者确认，不能自动映射。
- **位置何时参与 service 层决策** —— 本轮只做输入端（P2）。
- **`RuleKeyword` 表是否补 `POS_*` 词条** —— 规则侧要能写新位置编码时才需要。

---

## 8. 验收

| 项 | 手段 | 结果 |
|---|---|---|
| 后端 | `pytest` 全绿 | ✅ 469 passed（新增 `test_position_contract.py` 18 条） |
| 前端 | `npm run type-check` | ✅ EXIT=0 |
| 前端 | `npm run build` | ✅ EXIT=0 |
| 前端 | `npm run lint` | ✅ 本轮改动文件 0 errors（仓库存量 44 errors 全在未改动文件里） |
| 契约一致性 | 后端测试断言 `defect_groups` 的码集合 == `stage_table.DEFECT_STAGE_MAP` 的键集合 | ✅ |
| 两侧定义一致 | 后端测试解析前端 `defect-const.ts`，比对契约版本 / 缺陷映射 / 组前缀 / 上界参数 | ✅ |
| 段位上界同源 | 后端测试断言前端 `settingProcessForm` 的 `max_stage` == 后端 `GROUP_MAX_STAGES` | ✅ |
| 前端候选行为 | `node scripts/verify-position-options.mjs`（用真实前端代码跑断言）| ✅ 8 条断言全过 |

⚠️ 前端无单元测试框架（`package.json` 只有 type-check / build / lint）⇒ 交互项用**脚本**验证
（`frontend/scripts/verify-position-options.mjs`，用**真实前端代码**跑 8 条断言，**全部通过**）：

- 缺陷选「缩水」→ 只出现保压序候选，且段数 ≤ `hold_stg`；
- 缺陷选「变形」→ 只出现充填序候选；
- 缺陷选「飞边」→ 只出现充填序候选，不再出现「浇口侧」「阀口间」；
- `inj_stg = 4` → 充填序只到 4 段；
- 本轮段数缺失 / 为 0 → 不截断（给满静态上界）；超静态上界 → 以参数表封顶；
- 未登记缺陷码 → 不出预设候选。

⇒ 浏览器端只需目视确认渲染与联动（取值逻辑已被脚本覆盖）。

---

## 9. 术语纠正记录

| 纠正 | 说明 |
|---|---|
| 「坐标系命名」→ 「工艺动作组 / 模具结构组命名」 | 前缀承载的不是坐标系本身，而是可复用的语义单位；按坐标系命名会误导成"可以按坐标系自由组合" |
| `POS_SHRINK_n` → `POS_PACK_n` | 用户拍板：`SHRINK` 会被读成缺陷「缩水」；`PACK` 是动作/阶段的通用词，不与任何缺陷绑定 |
| 「「XX在浇口侧」6 条」→ **0 条** | 前一稿凭空造的项；含「浇口」的 6 条是「浇口印在N段」（GATEMARK） |
| 缺陷码数 18 → **17** | `stage_table.DEFECT_STAGE_MAP` 实为 17 码（injection 2 / packing 4 / appearance **11**） |

---

## 10. 下一轮接续点

- 本轮已实施并通过验收（§8）；现行口径已回写 `optimize.md` §九（对外契约）与 `tuning-strategy.md` §2.8.2（字段取值表）⇒ **本文已归档**；
- 后续范围（不在本文）：`valve` 组启用（阀口间编码 + 前端「相邻对」生成器 + 熔接痕双组）；位置参与 service 层决策；私库 DL 规则迁移 / 退役（§7.3）；`RuleKeyword` 表补 `POS_*` 词条。
