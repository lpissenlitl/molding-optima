# 工艺档案 · 实时文档

> 本文是**工艺档案模块的唯一实时文档**：多版本口径、三个动作、血缘解析、护栏、接口契约。
>
> 章节：
>
> - **数据模型** —— 档案 = 工艺条件 + 版本序列 + 当前使用指针
> - **档案多版本与血缘** —— 核心口径（版本时间轴 / 三个动作 / 血缘解析 / 护栏）
> - **调机归档** —— 从调机工作台进入工艺档案的唯一入口
> - **取参口径** —— 谁读哪一版
> - **接口契约** —— 五个端点的入参与响应
> - **前端交互** —— 列表 / 详情 / 编辑三个界面各承载什么
> - **明确不做** —— 本期拍板的边界
>
> **代码与本文冲突时以代码为准**，并回头修正本文。
>
> 口径相关：[`optimize.md`](optimize.md)（工艺优化主链）、
> [`transplant.md`](transplant.md)（工艺移植的源侧取数）、
> [`tuning-strategy.md`](tuning-strategy.md)（调机策略）。

---

## 数据模型

| 模型 | 职责 | 关键字段 |
|---|---|---|
| `ProcessCondition` | **一条工艺条件条目**（档案的容器） | `condition_no` / `active_parameter`（当前使用版指针）/ `origin_type` / `status` |
| `ProcessParameter` | **一个工艺版本**（同 condition 下多条 = 版本时间轴） | `seq_idx` 版本序号 / `parameter_no` 工艺编号 / `parent_param` 上一版（链首时为建档来源）/ `param_source` / `change_note` 调整说明 |

**一条档案 = 一个 condition + 一组「都是合格工艺」的版本 + 一个「当前使用」指针。**

档案只收**合格工艺**（不合格的试模过程属于调机轮次，不进档案），
所以同一 condition 下的每个版本都是可用工艺，区别只在「更适配当前设备/磨损状态」。

`origin_type`（9 种，与前端 `shared/process-const.ts::ORIGIN_MAP` 对齐）：

| 取值 | 含义 |
|---|---|
| `manual_creation` | 手工新建 |
| `template_based` | 基于模板 |
| `ai_recommendation` | AI 推荐（调机建档，**不进工艺档案列表**） |
| `doe_experiment` | DOE 实验 |
| `legacy_import` | 历史工艺导入 |
| `equipment_capture` | 设备参数捕获 |
| `process_transplant` | 工艺移植 |
| `tuning_archive` | 调机归档（**调机工作台「归档为工艺档案」时落这个**） |
| `archive_derivation` | 基于现有档案派生（**另建工艺档案**时落这个） |

---

## 档案多版本与血缘

### 版本时间轴

- **版本时间轴在 condition 内部** —— 不做跨 condition 的汇总
  （不同 condition 即使身份键相同，也是两条独立档案，强行统一会失真）。
- **链首判定统一规则**：该 condition 下 `seq_idx` 最小者；
  `seq_idx` 全空时回落 `created_at` 最早者。
  取参 / 血缘 / 时间轴三处**共用这一条规则**，不允许各写各的。
- **身份键（模具 + 机台 + 材料 + 射次 + 射台）允许重复** ——
  用户可以主动创建多条 condition，它们是并列的档案条目，不是同一档案的版本。

### 三个动作

| 动作 | 语义 | 后端入口 | 落库结果 |
|---|---|---|---|
| **修改** | 就地覆盖**当前使用版**（改小错不留旧值） | `PUT /api/processes/records/<condition_id>/` | 当前使用版被覆盖，历史版原样保留 |
| **基于此版本调整** | 以某一版为基准追加新版本（任何改动都留痕） | `POST /api/processes/records/<condition_id>/parameters/` | 新版本落库并自动成为**当前使用版**，基准版降为历史版（只读） |
| **另建工艺档案** | 另起一条**独立档案条目**（入口在档案编辑界面：参数卡头以当前使用版为源，版本时间轴逐版以该版为源） | `POST /api/processes/records/`（带 `parent_parameter_id`） | 新 condition + 首条 parameter，链首 `parent_param` 指向源版本 ⇒ 血缘可追 |

**「另建工艺档案」的派生只发生在 condition 创建时的第一条 parameter** ——
后续追加的版本一律指同 condition 的上一版。

### 调机归档（从调机工作台进入档案）

调机链路存的是「试过什么」（含不合格轮次、缺陷记录、迭代轨迹），
工艺档案库存的是「合格且可复用的工艺」—— 两者是不同业务对象。
故归档 = **另起一条独立档案**，而不是把调机 condition 就地转正。

| 项 | 口径 |
|---|---|
| 前置 | 源轮次**已保存评价**且评价为「合格」（后端强制，前端禁用按钮只是提示层） |
| 档案身份 | 继承源调机档的模具 / 机台 / 材料 / 射次 / 射台 |
| 首版参数 | 沿用源轮次的**落库值**（后端复制，不取前端快照） |
| 血缘 | 链首 `parent_param` → 源轮次 ⇒「这档来自第 N 轮调机」可追 |
| `origin_type` | 固定 `tuning_archive`（后端强制，不接受调用方改写） |
| 调机链路 | **不受影响**（原 condition 的起源 / 指针 / 轮次数都不变） |
| 次数 | **不限**：同一轮可反复归档，每次生成一条独立档案（后端不去重、不限制次数） |
| 轮次标记 | **不打**：不在轮次上标「已存为档案」的归档结果（可多次归档 ⇒ 单一标记会失真）；轮次标签「已封存」只表示参数锁死 |
| 归档后 | **跳转工艺档案列表**（调机草稿留在 sessionStorage，回来可继续） |

**与「保存本轮结果」的区别**（调机工作台上的两个按钮，别混）：

| | 保存本轮结果 | 归档当前工艺 |
|---|---|---|
| 落库 | `TuningRecord` 评价（+ 参数回写） | 新 condition + 首版 parameter（一条档案条目） |
| 记什么 | 「这轮试过什么、结果如何」 | 「这轮合格工艺值得复用」 |
| 去向 | 留在调机链路，继续迭代 | 进工艺档案库，可被移植取数 |
| 之后 | 该轮参数锁死 | 档案可追加版本、可作派生源 |
| 次数 | 每轮一次（可更新评价） | 可多次（每次生成一条档案） |

### 血缘解析

血缘复用 `parent_param`，**不新增 `derived_from` 字段**：

```
链首（非链首指同 condition 的上一版）
  └ parent_param → 跨 condition ⇒ 建档来源（源头）
                 → 为空 ⇒ 无外部源头（手工新建 / 导入）
```

- **一级判断，不递归**：源头 = 链首的 `parent`，不再往下追。
- 解析入口：`backend/process/services/parameter.py::resolve_lineage_source`。
- **软删兜底**：查源走 `all_objects`（绕过软删过滤）。
  源行被软删 ⇒ 返回「来源已删除（参数编号）」占位，**不冒充「无源头」**。

### 护栏

| 护栏 | 触发 | 错误码 |
|---|---|---|
| **历史版本只读** | `update_record` 的目标版本不是当前使用版 | `ERROR_PROCESS_ARCHIVE_VERSION_READONLY`（MOD_PROCESS 第 39 号） |
| 基准版本必须同档 | `append_parameter_version` 的 `base_parameter_id` 不属于该 condition | `ERROR_PROCESS_PARAMETER_NOT_FOUND` |
| 禁止自环 | `create_condition(parent_parameter_id=…)` 的源与新 condition 相同 | 参数不存在 / 非法入参 |
| 已封存轮次不可改 | 既有守卫（`is_round_sealed`）不变 | `ERROR_PROCESS_ROUND_SEALED` |
| **归档只收合格工艺** | 归档的源轮次未保存评价 / 评价非「合格」 | `ERROR_ILLEGAL_ARGUMENT` |

**历史版本只读但可读**：移植取数、复制、对比都能用历史版；
但**不允许就地修改**，也不提供「设为当前使用」（启用历史版）——
一旦历史版可写，链路就失真了。

档案版本**不建 `TuningRecord`** ⇒ `is_round_sealed` 恒为 False
⇒ 当前使用版允许就地修改（与调机轮的归档锁互不干扰）。

---

## 取参口径

**读「当前使用版」的入口**（全部走同一指针口径）：

| 入口 | 取参方式 |
|---|---|
| `get_condition_frontend`（详情） | `condition.active_parameter` |
| `get_condition_with_parameter_list`（版本列表） | 同上，并回传 `active_parameter_id` |
| `get_condition_list`（列表的 `parameter` 字段） | 同上 |

**回落规则**：指针为空，或指向的行已被软删 ⇒ 回落「最新追加版」
（`seq_idx` 最大；`seq_idx` 全空时按 `created_at` 最晚）。

> 为什么不用「创建时间最新」定位：同秒写入或时钟偏差会取错版本；
> `seq_idx` 是同 condition 内自增的稳定序号，才是版本序的权威。

**写入指针的入口**：

| 动作 | 指针变化 |
|---|---|
| 建档 / 另建 | 指向首条 parameter |
| 基于此版本调整 | 指向新追加的版本 |
| 修改（就地覆盖） | 不变（覆盖的就是当前使用版） |

---

## 接口契约

### ① 版本列表（时间轴数据源）

`GET /api/processes/records/<int:condition_id>/parameter-list/`
（`frontend/src/api/index.ts::processRecordParameterList`）

响应 `data`：

| 字段 | 含义 |
|---|---|
| `condition` | condition 字典 |
| `active_parameter_id` | 当前使用版 ID |
| `lineage` | 建档血缘 `{condition_id, condition_no, parameter_id, parameter_no, param_source, is_deleted}`；无源头为 `null` |
| `parameters[]` | 全部版本（flat parameter 字典），按 `seq_idx`、`id` 升序；每条带 `is_active` / `seq_idx` / `param_source` / `change_note` / `parent_param_id` |

### ② 追加新版本

`POST /api/processes/records/<int:condition_id>/parameters/`
（`frontend/src/api/index.ts::processRecordParameterAppend`）

| 入参 | 必填 | 含义 |
|---|---|---|
| `base_parameter_id` | ✅ | 基准版本 ID（必须属于该档案） |
| `parameter` | ✅ | 新版本参数（NEST 格式：`{setting_process}` 五段设置） |
| `change_note` | ❌ | 人工写的调整说明（落库到 `parameter.change_note`） |
| `param_source` | ❌ | 版本来源标记，默认 `manual_adjusted` |

响应 `data` = 新版本字典 + `changed_fields`
（与基准版的数值字段 diff，`{field, label, old, new}` 列表，**只报不落库**）。

### ③ 修改（就地覆盖当前使用版）

`PUT /api/processes/records/<int:condition_id>/`

`parameter.parameter_id` **选填**：传了就必须是当前使用版，
否则抛「历史版本只读」错误；不传则由后端按指针解析当前使用版。

### ④ 建档 / 另建工艺档案

`POST /api/processes/records/`

| 入参 | 必填 | 含义 |
|---|---|---|
| `condition` | ✅ | 工艺条件 |
| `parameter` | ❌ | 首条 parameter（NEST 格式）；不传则**不创建**空 parameter |
| `parent_parameter_id` | ❌ | 建档来源版本 ID —— 传了即「另建工艺档案」；不传即普通建档 |

两条路径由 `parent_parameter_id` 分流：

- 不传 ⇒ 普通建档（`origin_type` 默认 `manual_creation`）；
- 传了 ⇒ 以该版本为源另起独立档案（`origin_type` 默认 `archive_derivation`，
  首条 parameter 的 `parent_param` 指向源版本；`parameter` 不传则沿用源版本的参数值）。

### ⑤ 调机归档

`POST /api/processes/records/actions/archive/`
（`frontend/src/api/index.ts::processArchiveFromTuning`）

| 入参 | 必填 | 含义 |
|---|---|---|
| `source_parameter_id` | ✅ | 源调机轮次的 parameter ID（必须已评价为「合格」） |
| `condition` | ✅ | 新档案的工艺条件字段（身份键：模具 / 机台 / 材料 / 射次 / 射台） |

响应 `data` = 新档案 condition 详情（含 `condition_no` / `active_parameter`）。

后端强制的两条口径（前端禁用按钮只是提示层）：

- 源轮次未保存评价 ⇒ 报「该轮尚未保存试模结果，无法归档为工艺档案」；
- 源轮次评价非「合格」⇒ 报「该轮评价为「X」，工艺档案只收合格工艺」。

---

## 前端交互

| 界面 | 承载 |
|---|---|
| 列表页 `library/pages/LibraryList.vue` | 「版本数」列（`parameters_count`） |
| 详情页 `library/pages/LibraryForm.vue`（detail） | 工艺条件卡 + 当前使用版参数（只读）+ **版本时间轴** `library/components/VersionTimeline.vue`（逐版：查看 / 基于此版调整 / 另建工艺档案） |
| 编辑页 `library/pages/LibraryForm.vue`（edit） | 表单即**当前使用版**；参数卡头提示「保存将修改当前使用版（第 N 版）」，并提供「基于此版本调整」「另建工艺档案」（源 = 当前使用版） |
| 追加抽屉 `library/components/VersionAppendDrawer.vue` | 基准版参数预填 → 微调 → 写调整说明 → 追加新版本（`el-drawer` 右侧滑出，与调机历史抽屉同形态） |
| 版本查看抽屉 `library/components/VersionTimeline.vue` | 点「查看」后右侧滑出，展示该版全量只读参数 + 来源 / 创建时间 / 调整说明（`el-drawer`，与追加抽屉同形态） |
| 调机工作台 `optimization/pages/OptimizationCreate.vue` | 「归档为工艺档案」按钮（前置：当前轮**已保存评价且合格**，否则禁用并提示原因）+「保存本轮结果」按钮（保存本轮试模评价）；归档成功后跳转工艺档案列表 |

**版本时间轴**展示：顶部元信息「当前使用：第 N 版 · 共 M 版」、建档血缘
（来源档案编号 + 来源版本号；来源已删除显示占位文案）、逐版本的时间 / 版本号 /
`param_source` / `change_note` / 变更摘要 / 操作（查看、基于此版调整、另建工艺档案）。

> 变更摘要在前端按相邻版本的关键字段做数值对比 ——
> 后端只在追加那一刻返回一次 diff，**不落库**，所以历史版本的摘要由前端现算。

**共享枚举收口**：`frontend/src/views/process/shared/process-const.ts` 是
`ORIGIN_MAP` / `ORIGIN_OPTIONS` / `PARAM_SOURCE_LABEL` 的唯一来源
（档案列表、搜索表单、调机历史三处共用）。

---

## 明确不做

| 项 | 原因 |
|---|---|
| 「设为当前使用」（启用历史版） | 历史版会变成可写对象，整条链路失真 |
| 跨 condition 的版本时间轴汇总 | 不同 condition 是独立档案，强行统一会失真 |
| 新增 `derived_from` 字段 | 血缘走 `parent_param`，不重复建模 |
| 改 `status` 枚举（无「已取代」状态） | 版本关系由指针与 `seq_idx` 表达 |
| 把调机轮次暴露为档案版本 | 调机轮次是「试过的事实」，不是「合格工艺」 |
| 把调机 condition 就地转正为档案 | 调机链路含不合格轮次与迭代轨迹，转正会破坏「档案只收合格工艺」；归档一律另起独立档案 |
| 档案列表加「来源」列 | 已有「起源」列表达同一层信息 |
| 归档区（`docs/archive/`）之外的过时文档 | 口径变更只改实时文档，历史稿进归档区 |

---

## 迁移与回填

| 项 | 内容 |
|---|---|
| 迁移 | `backend/process/migrations/0025_archive_multi_version.py`（`active_parameter` / `change_note` / `origin_type` 扩枚举 / `parent_param` 注释） |
| 回填脚本 | `backend/_dev_refs/backfill_active_parameter.py`（幂等，支持 `--dry-run`，输出逐条校验报告） |

回填口径：每条 condition 的 `active_parameter` ← 其 `seq_idx` 最大
（`seq_idx` 全空时按 `created_at` 最晚）的 parameter。

---

## 测试

| 文件 | 类型 | 覆盖 |
|---|---|---|
| `backend/tests/pytest/test_archive_versions.py` | pytest（`@pytest.mark.django_db`，事务回滚） | 追加版本后指针 / `seq_idx` / `parent` / `change_note` 正确、`changed_fields` 摘要、跨档案基准被拒、历史版覆盖抛 39 号错误、当前版覆盖成功、血缘三情形（跨 condition / 无源头 / 源软删占位）、`create_condition(parent_parameter_id=…)`、`create_condition_from_version` 的 `origin_type`、指针为空或指向软删行时取参回落 |
| `backend/tests/pytest/test_tuning_archive.py` | pytest（`@pytest.mark.django_db`，事务回滚） | 合格轮次归档成功（独立档案 / `origin_type=tuning_archive` / 编号自动生成 / 指针指向链首）、首版沿用源轮次落库值 + 血缘 parent、不合格被拒 / pending 被拒 / 无评价被拒 / 源不存在被拒、归档不影响原调机 condition、归档档进档案列表而调机建档记录仍被排除 |

```bash
cd backend
python -m pytest tests/pytest/test_archive_versions.py tests/pytest/test_tuning_archive.py -q
```
