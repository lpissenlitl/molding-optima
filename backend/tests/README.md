# backend/tests —— 测试资产索引

跨模块的冒烟 / 接口对接 / 契约护栏。各模块自己的单元测试仍**就近**放在子包下
（`masterdata/tests/`、`process/algorithms/expert/tests/`、`process/algorithms/fuzzy/fuzzy_core/tests/`）。

## 目录结构

```
backend/tests/
├── pytest/       # pytest 用例（test_*.py），pytest 自动收集
├── guards/       # 独立护栏脚本（verify_*.py）与一次性取证脚本（probe_*.py），pytest 不收集
├── fuzzy_kernel/ # 快照对拍工具
├── run_gates.py  # 本地闸门（一条命令跑完全量检查）
└── README.md
```

**判断新文件放哪个目录**：按前缀归类，见下表。

## 三类文件（前缀 = 生命周期承诺）

| 前缀 | 角色 | 目录 | pytest 收集 | 生命周期 |
|---|---|---|---|---|
| `test_*.py` | **pytest 用例** | `pytest/` | ✅ 自动收集 | 长期回归资产 |
| `verify_*.py` | **独立护栏脚本** | `guards/` | ❌ 不收集 | 长期回归资产 |
| `probe_*.py` | **一次性取证脚本** | `guards/` | ❌ 不收集 | **用完即删** |

**为什么 `verify_` 前缀不能改成 `test_`**：这些脚本的断言走自带收集器 + 退出码，
**不抛 pytest 异常** ⇒ 改成 `test_` 前缀后，pytest 会把「断言值不对」也报成 PASS ⇒ **假绿**。

**判断新文件该归哪类**：看断言**钉的是什么**
- 钉**生产契约** ⇒ 长期资产（`test_` 或 `verify_`）
- 钉**某次改造的中间态 / 修复前的失败症状** ⇒ 一次性（`probe_`，用完即删）

---

## 一、pytest 用例（`test_*.py`）

| 文件 | 钉的是什么 |
|---|---|
| `test_check_params_layer.py` | 第4层（校验参数合理性）三类检查：差值越限 / 工艺窗口 / 锚点失配 |
| `test_check_params_over_limit_violations.py` | 超机台可设定上限的识别（**所有参数一视同仁**：位置类与压力 / 速度类同判） |
| `test_check_params_range_limits.py` | 区间限值口径 |
| `test_decide_adjustment_layer.py` | L2 策略层（场景 / 名额）方向裁决（含「补保压」场景：命中 / 跳过 / 候选不被 veto） |
| `test_empirical_current_value.py` | 经验推理 `current_value` 的「参数不存在 ≠ 当前值 0」语义 |
| `test_fuzzy_algo_offline.py` | 模糊推理 L1 离线自检（数学口径手算的精确断言）+ 零依赖不变量（子进程验证） |
| `test_fuzzy_engine_limits.py` | 设备上限 → 组表翻译 → 查表 → 越限封顶与方向重算 |
| `test_fuzzy_field_report.py` | 字段级留痕 |
| `test_fuzzy_nested_context.py` | `engine.recommend` → `RuleQueryContext` 的上下文取值 |
| `test_fuzzy_declared_domain.py` | 判级论域 = [0, 机台可设定上限]（**所有参数一视同仁**） |
| `test_fuzzy_recommendations.py` | 推荐生成 |
| `test_fuzzy_temperature_domain.py` | 温度论域 |
| `test_holding_plan.py` | 保压时间计划：**优化链路的各段保压时间 == 初始化开着保压的各段**（逐位相同）+ 原料缺失 ⇒ 不臆造 |
| `test_holding_switch_api.py` | `process_set.with_holding` 的 API 边界三态（传 true / 传 false / 不传） |
| `test_initialize_flat.py` | initialize 响应的 flat 契约（落库与响应同源、温度段位不错位） |
| `test_initialize_over_limit_guard.py` | 初始化链路的越限守卫 |
| `test_consistent_params_layer.py` | 应用调整方案层（含 `holding_enable` 口径：各段落地 / 无计划不动） |
| `test_meter_pres_power_branch.py` | 熔胶压力的动力源分支（液压 / 电动） |
| `test_optimize_smoke.py` | 调优调用链冒烟：schema 校验 / service 入口 / URL 路由 / 算法层契约 |
| `test_param_precision.py` | 工艺参数精度（统一 2 位小数，不分档、不取整） |
| `test_position_contract.py` | 缺陷位置契约（位置组定义 + 缺陷映射与阶段表同码集 + 段位上界取自参数表 + 前后端两侧定义一致） |
| `test_portable_db_source.py` | 可移植规则的**数据库来源**（规则串还原与产物逐字段对拍 + 导出侧跳过可移植库） |
| `test_portable_rules.py` | 可移植规则本体的护栏（零 ORM + 逐字重建源规则 + 铺开服从本轮段配置） |
| `test_portable_wiring.py` | 可移植规则**接线**（装配层零 ORM 展开 + 段号翻译在算法层 + 展开产物与库规则同构） |
| `test_provided_smoke.py` | `optimize_from_provided` 成功路径的载荷结构 + 缺行程必拒 |
| `test_qualified_flow.py` | 合格态（qualified）语义：丢弃缺陷、允许空缺陷 |
| `test_qualified_optimize_path.py` | 合格态走 optimize 接口：**不短路**（§5.2 契约）+ 引擎零产出仍产出变更；对照非合格态仍被拒 |
| `test_qualified_strategy.py` | 合格态调机**策略层**：场景命中 / 自带候选 / `step_down` 口径 / **合格只认 feedback** |
| `test_spec_contract_alignment.py` | spec 与字段契约对齐 |
| `test_spec_extract.py` | spec 抽取 |
| `test_tuning_result_map.py` | `tuning_result` → 落库 `result` 的映射链路 |
| `test_tuning_rounds_echo.py` | 轮次回显：第 N 轮 = 参数(N) + 反馈(N)，不串轮 |

**全部离线**：不连 DB、不依赖规则库数据。需要外部的两处：
规则库可见性（`_resolve_visible_libraries`）与**场景清单**（`sorted_scenario_strategies`）
在用例里桩掉 —— 后者桩成「一条无约束的替身策略」⇒ 裁决照跑但不受场景约束。

---

## 二、独立护栏脚本（`guards/verify_*.py`）

pytest **不**收集，需手动跑（退出码即结果）。

| 文件 | 用途 | 前提 |
|---|---|---|
| `verify_fuzzy_algo_db.py` | 规则层连库端到端复验（止步 `build_rule_objects`） | **需要真实 DB** |
| `verify_transplant_save.py` | 工艺移植落库链路复验（原子性、回滚、人工修正、越权、非法入参） | **需要真实 DB** |
| `verify_tenant_isolation.py` | 租户隔离复验（主数据详情 / 建档取数 / 工艺参数读写 / 批量删 / 超管未接管可见性 + 正向对照） | **需要真实 DB** |
| `verify_keyword_category.py` | keyword 列表接口 category 过滤契约（不传即全量、传即类别纯净、三类之和 == 全量） | **需要真实 DB** |
| `verify_e2_offline.py` | 离线契约验证（脏规则隔离、DB 故障降级） | 无 |
| `verify_zero_dep.py` | 零依赖不变量检查 | 无 |
| `verify_expert_smoke.py` | 专家引擎 smoke 批量 runner | 无 |

```powershell
cd backend
..\.venv\Scripts\python.exe tests\guards\verify_zero_dep.py
```

---

## 三、快照对拍工具（`fuzzy_kernel/`）

改算法前后证明「输出没变」用。

| 文件 | 用途 |
|---|---|
| `fuzzy_kernel/_snapshot_core.py` | 抓一份核心输出快照（`python ... _snapshot_core.py <输出json路径>`） |
| `fuzzy_kernel/_compare_golden.py` | 与黄金快照逐条比对 |
| `fuzzy_kernel/_golden_M1.json` | 黄金快照基准 |

用法见 `process/algorithms/fuzzy/examples/README.md`。

---

## 四、本地闸门（一条命令跑完全量检查）

```powershell
cd backend
..\.venv\Scripts\python.exe tests\run_gates.py
```

依次跑：`manage.py check` → `makemigrations --check --dry-run`（**迁移漂移闸门**）→
`pytest tests process -q` → 7 个 `tests/guards/verify_*.py`（逐个看退出码）。

常用开关：`--only pytest` / `--skip guards` / `--fail-fast`。

【注意】**pytest 步刻意不设 `DJANGO_SETTINGS_MODULE`**（见文末）；`manage.py` 与护栏步则需要它（要连库）。

【注意】**原 `.github/workflows/` 已删除**：那套 workflow 只在 `pull_request` / `workflow_dispatch` 触发 ⇒ 当前工作方式下**永不执行**，留着只制造「CI 绿的 = 验过了」的错觉。检查项原样搬进了 `run_gates.py`（后端）与 `frontend/scripts/run_gates.mjs`（前端）。

---

## 五、单独跑某一项

```powershell
cd backend
set PYTHONPATH=.

# 全部 pytest 用例（**注意要带 process** —— 模糊推理的内核与转换层用例在那里）
..\.venv\Scripts\python.exe -m pytest tests process -q

# 单个文件
..\.venv\Scripts\python.exe -m pytest tests/pytest/test_qualified_flow.py -q

# 独立护栏脚本
..\.venv\Scripts\python.exe tests\guards\verify_zero_dep.py
```

【注意】仓库**没有** `pytest.ini` / `conftest.py` ⇒
- 用例都自建 ``django.setup()`` ⇒ 不设 ``DJANGO_SETTINGS_MODULE`` 也能跑通；
  但**设上它**会启用 pytest-django 的 DB blocker ⇒ 未标 ``@pytest.mark.django_db``
  的连库用例会被拦（``Database access not allowed``）⇒ **跑全量时不要设**；
- 需要连库的检查一律走 `guards/verify_*.py` 脚本。