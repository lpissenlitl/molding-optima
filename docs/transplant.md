# 工艺移植 · 实时文档

> 本文是**工艺移植模块的唯一实时文档**：数据源口径、换算口径、接口契约、
> 人工修正语义、落库语义。
>
> 章节：
>
> - **端到端链路** —— 一次移植从页面到落库的完整链条
> - **数据源口径** —— 源侧取哪条工艺、哪一轮参数
> - **换算口径** —— 各工艺段的换算公式与守卫
> - **接口契约** —— 两个接口的入参与响应
> - **人工修正语义** —— 源侧 / 目标侧修正分别作用在哪
> - **落库语义** —— 三件套与来源追溯
> - **已知边界** —— 本期明确不做的取舍
>
> **代码与本文冲突时以代码为准**，并回头修正本文。
>
> 口径相关：[`optimize.md`](optimize.md)（工艺优化主链）、
> [`tuning-strategy.md`](tuning-strategy.md)（调机策略）。

---

## 端到端链路

```
前端 /process/transplant
 │
 ① 选源工艺（工艺档案 records 列表）+ 选工艺版本（records/<id>/parameter-list）
 │    └ 源参数 = 选中的那一版 parameter（默认当前使用版）
 │    └ 源射台规格 = machineMethod.getDetail(源机台) → injection_units[injection_index]
 ② 选目标机台 + 射台
 │
 ③（可选）改源参数  ← 换算输入，可改
 │
 ④ 执行转换  POST /api/processes/algorithms/transplant/
 │    └ 后端：源参数修正 → 换算 → 守卫体检（只报不拒）
 │    └ 响应：{parameter, setting_process, over_limits, check_report, source, target}
 │
 ⑤（可选）改目标参数 ← 换算结果，可改
 │
 ⑥ 保存为新工艺  POST /api/processes/algorithms/transplant/save/
      └ 后端：源参数修正 → 换算 → 目标参数修正 → 原子落库三件套
      └ 落库后跳转 /process/optimization?condition_id=<新工艺>
```

前端文件：

| 文件 | 职责 |
|---|---|
| `frontend/src/views/process/transplant/pages/TransplantCreate.vue` | 主页面：选择器 + 源/目标参数切换显示 + 换算 + 保存 |
| `frontend/src/views/process/transplant/components/SourceProcessPicker.vue` | 源工艺选择（工艺档案列表 → 工艺版本 → 源机台规格摘要） |
| `frontend/src/views/process/transplant/components/TargetMachinePicker.vue` | 目标机台与射台选择 + 目标射台规格摘要 |
| `frontend/src/views/process/transplant/components/TransplantDiffPanel.vue` | 换算明细：体检结论 / 越限清单 / 机台规格对照 / 参数对照表 |

后端文件：

| 文件 | 职责 |
|---|---|
| `backend/process/services/parameter_transplant.py` | 换算主流程（纯计算）+ 落库编排 |
| `backend/process/schemas/transplant.py` | 两个接口的入参 schema |
| `backend/process/views/processes.py` | `AlgorithmsTransplantView` / `AlgorithmsTransplantSaveView` |

---

## 数据源口径

### 源侧只认「工艺档案」里的工艺

- 源工艺列表走 `processRecordMethod.get({ exclude_origin_type: 'ai_recommendation' })`
  —— **与工艺档案页同接口、同过滤**。
- 排除 `origin_type=ai_recommendation` ⇒ 调机过程建出来的档不作为移植源
  （调机数据是「当前机台上的试模过程」，本身不需要做机台间转换）。

### 工艺版本由用户选

- 版本列表走 `processRecordParameterList(condition_id)`
  （`records/<id>/parameter-list`）⇒ 返回该 condition 下的全部 parameter，
  按 `seq_idx`、`id` 升序。
- 默认选中**当前使用版**（`active_parameter_id` 指向的那条；指针缺失时回落
  列表末尾一条）—— 与后端「档案参数」口径一致，
  详见 [`process-archive.md`](process-archive.md#取参口径)。
- 历史版本同样可选（档案里每一版都是合格工艺）。
- 源参数 = 选中版本 ⇒ `source_parameter_id` 提交的就是这一版的
  `ProcessParameter` 主键。

### 射台规格来源

- records 列表接口与 condition 详情接口**都不返回** `injection_units`
  ⇒ 源/目标射台规格都走 `machineMethod.getDetail(machine_id)`，按 `injection_index` 取射台。

---

## 换算口径

### 单位

全程**标准单位**（MPa / mm/s / rpm / mm / ℃ / s），**不做单位换算**。
`InjectionUnit.pressure_unit` 是权威来源（机台级 `pressure_unit` 仅供 HMI 显示）。

### 各段公式

| 参数类 | 公式 | 备注 |
|---|---|---|
| 压力 / 速度 / 背压 | `值 × (目标可设定上限 ÷ 源可设定上限) × (源设备极限 ÷ 目标设备极限)` | 前一项搬「设定比例」，后一项补「设备能力」差异；任一侧缺数据 ⇒ **不换算**（None），不臆造数值 |
| 位置类（注射位置 / 计量位置 / VP 位置 / 松退距离 / 终止位置） | `值 × (源螺杆直径 ÷ 目标螺杆直径)²` | 位置与螺杆截面积成反比 |
| 螺杆转速 | `值 × (源径 ÷ 目标径) × (目标可设定转速上限 ÷ 源可设定转速上限) × (源设备极限 ÷ 目标设备极限)` | 线速度守恒 + 上下限归一 |
| 保压速度 | `目标可设定保压速度 × 30%` | 经验口径：保压段不追求速度 |
| 计量压力 | 电驱→液压：`目标设备极限 × 75%`；液压→液压：走比例换算；其余组合：None | 液压回路无法按比例复现电驱设定 |
| 时间类（注射时间 / 延时 / 冷却 / 保压时间 / 储料延时 / 松退时间） | 原样搬 | 由工艺节拍决定，不随机台换算 |
| VP 切换模式 / 松退模式 / 段数 | 段数 `min(源段数, 目标机台最大段数)`，模式原样搬 | 段数之外的槽位留空 |
| 料筒温度 | 喷嘴温度原样搬；料筒段数不足时按「源首段 → 源末段」线性内插到目标可用段数 | `sections[0]` = 喷嘴，**料筒段数 = 档数 − 1** |

固定下标契约：注射 6 槽 / 保压 5 槽 / 计量 4 槽 / 料温 10 槽。
**实际生效段数由 `stage` 表达**，槽位恒定长度。

### 守卫四件套

```
build_consistent_params → quantize_params（2 位小数）
  → to_upper_limits(build_limits(target_ctx))
  → detect_over_limits + judge_param_validity
```

**越限只报不拒** —— 移植是「试算 → 人工确认」场景；越限项随响应返回，
页面在「换算结果对照」里列出。`strict=true` 才拒绝落库。

---

## 接口契约

### ① 纯换算（不落库）

`POST /api/processes/algorithms/transplant/`
（`frontend/src/api/index.ts::processTransplant`）

| 入参 | 必填 | 含义 |
|---|---|---|
| `source_parameter_id` | ✅ | 源工艺参数 ID（`ProcessParameter` 主键） |
| `target_machine_id` | ✅ | 目标注塑机 ID（射台规格**由后端查库取**） |
| `target_injection_index` | ❌ | 目标射台序号（0-based，默认 0） |
| `source_parameter` | ❌ | 源侧人工修正（flat 字段名 → 值），**部分覆盖**选中轮次的源参数 |

响应 `data`：

| 字段 | 含义 |
|---|---|
| `parameter` | 换算结果（flat，ORM 字段名，前端 `parameterFromFlat` 可还原） |
| `setting_process` | 换算结果（前端嵌套结构，直接喂 `LibraryParameterForm`） |
| `over_limits` | 越限项清单（`{param, current_value, limit, limit_field}`） |
| `check_report` | 体检结论 `{ok, summary}` |
| `source` / `target` | 源 / 目标机台规格（螺杆直径、驱动方式、注射行程等） |

### ② 换算 + 落库

`POST /api/processes/algorithms/transplant/save/`
（`frontend/src/api/index.ts::processTransplantAndSave`）

入参 = ① 的全部 + ：

| 入参 | 必填 | 含义 |
|---|---|---|
| `strict` | ❌ | `true` ⇒ 越限直接拒绝落库；默认 `false`（只报不拒） |
| `target_parameter` | ❌ | 目标侧人工修正（flat 字段名 → 值），**部分覆盖**换算结果 |

响应 `data` = `{condition, parameter, over_limits, check_report, source, target}`。

---

## 人工修正语义

**两侧修正的作用点不同，这是本模块最容易搞混的地方**：

| 侧 | 入参字段 | 作用点 | 页面行为 |
|---|---|---|---|
| 源侧 | `source_parameter` | **换算输入** —— 覆盖后的源参数参与换算 | 改完源参数必须**重新执行转换**，否则换算结果失效（页面提示并禁用保存） |
| 目标侧 | `target_parameter` | **落库值** —— 覆盖后的值写进新工艺 | 改完直接保存，保存时随请求提交 |

### 合并语义

`_merge_manual_parameter`（`backend/process/services/parameter_transplant.py`）：

- **部分覆盖**：只传页面改过的字段，未出现的字段沿用基准值；
- 非白名单字段（`parameter_no` / `param_source` / `seq_idx` 等元数据）**忽略并记 warning**；
- 空串 / `None` 归一为 `None` ⇒ 该段「不设定」。

源侧修正的实现是 `_apply_source_override`：把修正值合并进 ORM 源参数，
返回只带 83 个工艺字段的只读替身（`SimpleNamespace`），**不写库**。

### 前端差异基准

- 源侧以「表单初始快照」为基准、目标侧以「换算结果渲染出的表单初始快照」为基准
  ⇒ 只有用户**真正改过**的字段才提交（避免后端精度规整造成的假差异）。
- `v-number` 指令产出的是**字符串** ⇒ 前端比较 / 提交前统一做数值归一
  （`'' → null`，字符串 → Number）。

---

## 落库语义

落库是**一个原子事务**里的三件套：

| 对象 | 关键字段 |
|---|---|
| `ProcessCondition` | `origin_type='process_transplant'`、`status='draft'`；模具 / 材料 / 射次**沿用源工艺**；注塑机与射台**换成目标机台**；`process_context` 记来源指针（源 condition / parameter、目标机台与射台） |
| `ProcessParameter` | `param_source='process_transplant'`；参数值 = 换算结果 + 目标侧人工修正 |
| `TuningRecord` | `result='pending'`（移植本身不产生试模结论） |

- 参数 ↔ 试模记录 1:1；
- `process_context_snapshot` 按**目标机台的最新 masterdata** 重建
  （不沿用源机台的旧快照）；
- 保存成功后前端跳到 `/process/optimization?condition_id=<新工艺>`，继续走智能调机链路。

---

## 已知边界

| 项 | 状态 |
|---|---|
| 旧版机台适配规则（旧 `HsMoldingWeb` 的 `transplant.vue` 里的机台匹配表） | **本期不做** —— 目标机台由人显式选择（机台 id + 射台序号） |
| 越限自动拒绝 | 默认**不拒**（`strict=false`），只列出越限项供人工判断 |
| 移植后自动试模 / 自动评价 | 不做 —— 落库即 `pending`，结论由智能调机链路产生 |

---

## 测试

| 文件 | 类型 | 覆盖 |
|---|---|---|
| `backend/tests/pytest/test_transplant_convert.py` | pytest（不碰 DB） | 18 例：压力 / 速度 / 背压比例换算、位置面积比、转速守恒、计量压力 75% 分支、保压速度 30%、料温内插、段数封顶、槽位留空、**源侧修正作为换算输入 / 置空 / 忽略非工艺字段**、响应契约、越限只报不拒 |
| `backend/tests/guards/verify_transplant_save.py` | 连真实 DB 的护栏脚本 | A1–A7：原子性、回滚、目标侧修正、**源侧修正后换算随之变化且落库一致**、跨租户、非法入参、源参数不存在 |

```bash
cd backend
python -m pytest tests/pytest/test_transplant_convert.py -q     # 纯计算
python tests/guards/verify_transplant_save.py                   # 落库护栏（需真实 DB）
```
