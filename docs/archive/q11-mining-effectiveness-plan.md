# Q11 · 挖掘有效性进推理排序 —— 规划文档

> 状态：**已拍板并实现**（方案 C；D1=① / D2=① / D3=① / D4=①）
> 关联问题：`docs/open-questions.md` Q11
> 核实日期：2026-12-06
> 实施日期：2026-12-06

---

## 一、问题陈述

### 1.1 断链位置

挖掘链路的**最后 200 米是断的**：

```
调机流水 TuningRecord
  → collect → 样本池（JSONL）
  → Apriori 挖掘 → MinedRule(support / confidence / lift / evidence)   ← 内核完整 ✓
  → 落库 MiningRule（待审核）
  → 审核通过 → land_mining_rule → RuleMethod(source='rule_miner')
  → RuleRecordAdapter.to_record → RuleRecord → RuleProfile → NumTskRuleNet
                                        ↑↑↑ confidence 在这里被丢掉 ✗
```

结果：**挖出来的「哪个参数调整更有效」，对推理结果的贡献是零。**

### 1.2 Q11 原有三个断点（已逐条核实）

| # | 断点 | 核实结论 | 证据 |
|---|---|---|---|
| 1 | `priority` 落地写死 1 | ✅ 属实 | `mining_landing.py:401` → `'priority': 1` |
| 2 | 引擎不读 `RuleMethod.confidence` | ✅ 属实，且**丢失发生在第一层转换** | `adapters.py:53-62` 的 `to_record` 只搬 6 个字段，不含 `confidence` / `source`；fuzzy 侧全局 grep 零命中 |
| 3 | `priority` 一字两用（排序键 + 权重乘数） | ✅ 属实 | `nets.py:755` → `raw = μ × priority × specificity × β_r`；`nets.py:750-751` 注释自述「priority 是**人为设定的优先级**」 |

### 1.3 本次核实**新发现**的三个障碍

| # | 障碍 | 证据 | 影响 |
|---|---|---|---|
| **A** | **人工规则 `confidence` 默认 1.0** —— 与挖掘规则的实测值不可区分 | `models/rules.py:228` → `confidence = FloatField(default=1.0)` | 直接把 confidence 当有效性，**人工规则(1.0) 恒压挖掘规则(≤1.0)** ⇒ 挖掘规则永远垫底 |
| **B** | **`RuleMethod` 没有 `lift` 字段**，落库即丢 | `mining_landing.py:566-572` 落库时只带 `confidence`；且**未存 `mining_rule.id`** ⇒ lift/support/evidence 不可回查 | 想用 lift 做有效性度量，必须新增字段（迁移） |
| **C** | **文件来源路径必须同步** | `adapters.py:68-70` 明写「与 `to_record` 的字段口径逐条一致……两侧转出来的记录**逐字段相等**」 | 改契约必须同时改 `from_dict`（文件来源），否则两条路径行为分叉 |

---

## 二、现状数据流（带丢失点）

### 2.1 转换链

| 层 | 文件 | 携带字段 |
|---|---|---|
| ORM | `models/rules.py::RuleMethod` | `priority`(0~10, default=1)、`confidence`(0~1, default=1.0)、`source`(expert/rule_miner/llm/portable) |
| ↓ | `adapters.py::RuleRecordAdapter.to_record` (L53) | **只搬** defect_code / rule_description / priority / polymer_abbreviation / product_category / source_ref<br>**丢弃** confidence / source |
| 契约 | `library/contracts.py::RuleRecord` | 6 字段 |
| ↓ | `adapters.py::RuleAdapter.to_rule_profile` (L151) | priority / conclusion_kind / specificity / source_ref / parsed |
| 内核 | `fuzzy_core/models/nets.py` | `priority_array = [rule.profile.priority]` (L423)<br>第三层聚合 `raw = μ × priority × specificity × β_r` (L755) |

### 2.2 排序口径（三处，方向已核对）

| 位置 | 排序 | 方向 | 是否参与推理 |
|---|---|---|---|
| `library/rules.py:132` | `order_by('-priority', 'id')` | **降序**（大优先） | ✅ 推理主路径 |
| `library/semantics.py:232` | `new_priority > old_priority` | 大者胜 | ✅ 与上面一致 ✓ |
| `models/rules.py:288` | `ordering = ['priority']` | 升序 | ❌ 仅管理列表展示 |

> 注：`decide_adjustment.py:292` 的「越小越优先」是**参数调整优先级**，与规则 priority 不同 namespace，不构成冲突。

### 2.3 挖掘侧落库构造（`mining_landing.py:393-403`）

```python
{
  'rule_description': 'IF <缺陷> AND <参数>_<档位> THEN <参数>_<动作>_<量>',
  'rule_explanation': '规则挖掘产出（证据 N 条，置信度 X）：…',   # ← 指标已写进人类可读文本
  'defect_label': ..., 'defect_code': ...,
  'confidence': float(mining_rule.confidence or 0.0),           # ← 唯一的有效性标量
  'priority': 1,                                               # ← 写死
  'is_active': True,
}
```

---

## 三、⚠️ 关键结论：为什么「只加一个二级排序键」解决不了问题

**这是本次规划最重要的一条，必须先说清。**

现状聚合式（`nets.py:755`）里 `priority` 是**乘数**：

```
人工规则 (priority=5):  raw = μ × 5 × specificity × β
挖掘规则 (priority=1):  raw = μ × 1 × specificity × β × confidence
                                        ↑ priority 恒为 1 ⇒ 权重上限被人为优先级锁死
```

⇒ 即使给挖掘规则加**二级排序键**（同 priority 内按 confidence 排），
在**乘数加权**口径下挖掘规则的权重仍然只有人工 priority=5 规则的 **1/5**，
confidence 再高也追不上 ⇒ **排序键只影响遍历/覆盖顺序，不影响聚合强度**。

⇒ **必须动乘数口径，挖掘有效性才可能真正生效。** 这是方案设计的硬约束。

---

## 四、决策项（已拍板）

| ID | 决策 | 选项 | 我的倾向 | **最终选择** |
|---|---|---|---|---|
| **D1** | 是否接受**人工规则激活度变化**（人工规则 priority 不再当权重乘数） | ① 接受（乘数改为 `specificity × effectiveness`） ② 不接受（按 `source` 分通道） | **①** | **①（方案 C）** —— priority 回归「人为排序」本义 |
| **D2** | 有效性度量用哪个量 | ① 只用 `confidence` ② `confidence × 归一化lift` | **①** | **①** —— lift 不在 `RuleMethod` 里，用②须先加字段（迁移） |
| **D3** | 人工规则要不要补「有效性」标注 | ① 不补，按 `source` 判定中性 ② 人工填 ③ 统计回填 | **①** | **①** —— 存量零改动，且**绕过障碍 A** |
| **D4** | `iteration` 要不要进 Apriori 关联维度 | ① 不进 ② 进 | **①** | **①** —— 另批，与本项正交 |

---

## 五、方案对比

> 三个方案的差别只在「乘数口径」，其余（契约带字段、排序）都一样。

| 方案 | 乘数口径 | 人工规则存量影响 | 挖掘有效性真正生效？ | 改动量 | 风险 |
|---|---|---|---|---|---|
| **A · 纯加二级排序键** | `μ × priority × specificity × β` | 无 | ❌ **否**（被 priority 乘数压制） | 小 | **看似修了其实没修** —— 不推荐 |
| **B · 按来源分通道** | 人工：`μ × priority × spec × β`<br>挖掘：`μ × spec × confidence × β` | 无 | ✅ 是 | 小 | 引入按来源分叉的复杂度 |
| **C · priority 回归纯排序键** ⭐ | `μ × specificity × effectiveness × β`<br>（effectiveness：人工=1.0 中性，挖掘=confidence） | **有**（人工 priority 不再放大权重） | ✅ 是 | 中 | 需跑护栏对比前后激活度差异 |

**推荐 C**，理由：

1. 它是唯一同时做到「挖掘有效性生效」+「priority 一字两用被消除」的方案（Q11 断点 3 顺带修掉）
2. 语义干净：`priority` 只表达「人为设定的先后」，`effectiveness` 只表达「这条经验有多可信」
3. 改动集中：契约带字段（2 处）→ 排序（1 处）→ 内核乘数（1 处）

**方案 C 的存量影响需要量化**：人工规则 priority 从「乘数」退化为「纯排序键」后，
priority=5 与 priority=2 的人工规则之间的**权重差消失**（相对顺序仍由 priority 保持），
但它们相对挖掘规则的位置会改变。⇒ 验收必须含**前后激活度对比**。

---

## 六、影响面清单

| 文件 | 改动 | 风险 |
|---|---|---|
| `process/algorithms/fuzzy/library/contracts.py` | `RuleRecord` 加 `confidence`(可选) / `rule_source` | 低（契约扩展，向后兼容） |
| `process/algorithms/fuzzy/library/adapters.py` | `to_record` + `from_dict` **同步**搬新字段（障碍 C） | 中 —— 两侧口径必须逐字段相等 |
| `process/algorithms/fuzzy/library/rules.py` | `get_methods` 排序补二级键 | 低 |
| `process/algorithms/fuzzy/fuzzy_core/profiles.py` | `RuleProfile` 加 `effectiveness` | 低 |
| `process/algorithms/fuzzy/fuzzy_core/models/nets.py` | 乘数口径（L755） | **高 —— 行为变更** |
| `process/algorithms/fuzzy/library/files/*` | 文件来源 JSON schema（若 D3 选①，文件来源无挖掘规则 ⇒ 恒中性） | 低 |
| `process/services/mining_landing.py` | `priority: 1` 是否保留（方案 C 下 priority 只做排序键 ⇒ 保留无妨） | 低 |

**不需要改**：模型 / 迁移 / 前端 / 管理接口。

---

## 七、验收口径

1. **效果性**：构造「人工规则 priority=5、挖掘规则 priority=1 且 confidence=0.9」的场景，
   验证挖掘规则的聚合权重**不再被 priority 压制**
2. **中性性**：全部人工规则（`source != 'rule_miner'`）的推理输出**逐条不变**
   （与改动前对比激活度数组）
3. **一致性**：`to_record` 与 `from_dict` 转出的记录**逐字段相等**（障碍 C）
4. **回归**：现有护栏 + pytest 全绿（当前基线 911 passed / 2 skipped）
5. **可解释**：推理留痕里能看到「本条建议受挖掘规则 confidence=0.90 影响」

---

## 八、参考文件

| 文件 | 作用 |
|---|---|
| `backend/process/algorithms/fuzzy/library/adapters.py` | 契约转换（**丢失点**） |
| `backend/process/algorithms/fuzzy/library/rules.py` | 规则查询与排序 |
| `backend/process/algorithms/fuzzy/library/semantics.py` | priority 仲裁 / 有效性口径 / 二级排序键 |
| `backend/process/algorithms/fuzzy/fuzzy_core/models/nets.py` | **聚合乘数**（改动核心） |
| `backend/process/algorithms/fuzzy/fuzzy_core/profiles.py` | 内核契约 |
| `backend/process/services/mining_landing.py` | 挖掘规则落库 |
| `backend/process/models/rules.py` | `RuleMethod` / `RuleLibrary` 模型 |
| `backend/process/models/mining.py` | `MiningRule` 模型（指标全存处） |
| `docs/open-questions.md` Q11 | 原始问题登记 |

---

## 九、实施记录（2026-12-06）

### 9.1 实际改动清单（11 处）

| # | 文件 | 改动 |
|---|---|---|
| 1 | `fuzzy_core/profiles.py` | `RuleProfile` 加 `effectiveness: float = 1.0` + 校验 |
| 2 | `library/contracts.py` | `RuleRecord` 加 `confidence: Optional[float]` / `rule_source: str` |
| 3 | `library/adapters.py` | 新增 `_mining_confidence()`；`to_record` / `from_dict` **同步**搬新字段；`to_rule_profile` 传 `effectiveness` |
| 4 | `library/semantics.py` | 新增 `MINING_RULE_SOURCE` 常量 + `resolve_effectiveness()` + `mining_confidence_sort_key()` |
| 5 | `library/rules.py` | `get_methods` 补二级排序键（改用 `RuleService.mining_confidence_sort_key`） |
| 6 | `fuzzy_core/models/nets.py` | `priority_array` → `effectiveness_array`；乘数 `μ × priority × specificity × β` → `μ × specificity × effectiveness × β` |
| 7 | `fuzzy_core/tests/test_nets.py` | 新增「priority 不是乘数」用例 + 有效性排序用例 |
| 8 | `fuzzy_core/tests/test_inference_gates.py` | 两条 priority 断言改为有效性口径（保留反转证伪） |
| 9 | `library/tests/test_adapters.py`（**新增**） | 转换层口径一致性 7 条用例（零 ORM） |
| 10 | `tests/fuzzy_kernel/_snapshot_core.py` | 去 numpy repr 敏感 + 新增两个 Q11 口径探针 |
| 11 | `tests/fuzzy_kernel/_golden_M1.json` | 基线更新（行为变更 + 新探针） |

**不需要改**：模型 / 迁移 / 前端 / 管理接口。

### 9.2 验证结果

| 项 | 结果 |
|---|---|
| 内核子目录测试 | **56 passed** |
| 全量 pytest | **919 passed / 2 skipped**（基线 911 ⇒ 净 +8，与新增用例数吻合） |
| 护栏回归 | 5 PASS / 2 FAIL（与基线**完全一致**：失败项均为本地库数据不完整 —— `verify_fuzzy_algo_db` 缺设备设定上限、`verify_transplant_save` 模具 id=1 不存在；异常均发生在**调用推理网之前**） |
| 黄金快照幂等 | 重跑快照 vs 基线：**逐条差异 0** ✓ |

### 9.3 前后激活度对比（关键证据）

对比方式：`git archive HEAD` 导出改前代码 → 同环境（numpy 2.4.6）生成 base 快照 → 与改后快照**逐条数值比对**。

| 差异 | 数量 | 归因 |
|---|---|---|
| 浮点末位（1 ulp） | 18 | **改动本身**：乘数个数变化（少一次 `× priority`）⇒ 舍入路径不同；全部落在 `priority ≠ 1` 的场景 |
| `np.float64(...)` repr | 72 | **环境**：numpy 2.x 的标量 repr 变化（与改动无关） |

⇒ **无逻辑漂移**（排序顺序、结果条数、参数值全一致）。

> 【注】旧快照脚本把 numpy 标量直接 `repr` ⇒ 黄金基线随 numpy 版本漂移。已修
> （`_num_repr` / `_num_dict_repr`）⇒ 回归锁跨 numpy 版本稳定。

### 9.4 新增口径探针（把 Q11 语义钉进回归锁）

**【重要】原来的快照看不见这次改动**：所有场景**同 priority** ⇒ 归一化时 priority
在分子分母中约掉 ⇒ 只剩 1 ulp 差异。故新增两个探针：

| 探针 | 构造 | 改前（HEAD） | 改后 | 断言 |
|---|---|---|---|---|
| `priority_gradient` | 同组两规则，priority = 5 / 1（ctx_mid 下激活度对称） | 权重 **0.833 / 0.167**（5:1） | 权重 **0.5 / 0.5** | priority 不再是乘数 ✓ |
| `effectiveness_gradient` | 同组两规则，effectiveness = 0.2 / 0.9 | `SKIP`（内核无该字段） | 权重 **0.1818 / 0.8182**（= 0.2:0.9） | 有效性参与加权 ✓ |

⇒ 若有人把 priority 加回乘数，或把 `effectiveness` 从乘数里拿掉，
**黄金快照回归会直接报差异**。

### 9.5 已知遗留（不在本项范围）

1. **lift / support / evidence 仍不可回查**（障碍 B）：`RuleMethod` 无 `lift` 字段，
   且落库未存 `mining_rule.id` ⇒ 本项只用 confidence 做有效性度量。
2. **推理留痕里看不到 confidence**（验收口径 5 未做）：当前 `extra_dict` 未带
   「本条建议受哪条挖掘规则、confidence 多少」的可解释信息。
3. **挖掘规则的有效性未随规则版本更新**：规则审核通过后 confidence 即固定，
   后续新证据不会回写。
