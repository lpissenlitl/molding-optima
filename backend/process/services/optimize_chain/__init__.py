"""优化链路 —— 工艺参数优化的 4 层编排（**层，不是算法**）。

本目录在 **service 层**（L2 裁决 / L3 应用调整方案 / L4 校验 + 底座口径 + 一份配套），
**不是 AI 推理算法** ⇒ 不属于 ``process/algorithms/``
（那里只放算法本体 + 跨算法线公共底座）。

调参链的 4 层（本目录里的平级模块），依赖**单向**
（``anchors ← decide_adjustment ← consistent_params ← check_params``）：

``defect_selection.py`` **不依赖上面这条链** —— 它是缺陷选取的独立模块；
阶段表（缺陷码→阶段映射、阶段推进顺序）放在 ``stage_table.py`` 里，
第 2 层只读场景规则。**场景守卫**（场景的**前置条件**判据，如「保压未开启」）
放在 ``guards.py`` 里 —— 它与 ``conditions`` 分工：条件表达「数据可判定」，
守卫表达「代码可判定」，两者都由第 2 层调用。

==============  ==============================  ==============================
层              模块                            回答什么
==============  ==============================  ==============================
第1层           各算法包（fuzzy/llm/empirical） 算法给出调整方向（平级建议）
第2层           ``decide_adjustment.py``        按调机策略筛规则，给出**明确的**调整方案
第3层           ``consistent_params.py``        应用调整方案（物理上自洽）
第4层           ``check_params.py``             校验参数合理性（**只读**，不改值）
底座            ``anchors.py``                  字段口径 + 锚点关系（只定义一次）
==============  ==============================  ==============================

**service 层把它们串成直线**（每层一次调用；L2 的裁决状态由 service 层显式回填）：

.. code-block:: python

    # 第2层：按调机策略筛规则，给出明确的调整方案
    #   from process.services.optimize_chain.decide_adjustment import build_adjustment_scheme
    #   from process.services.optimize_chain.context import AdjustmentContext
    scheme = build_adjustment_scheme(recommendations, ctx)
    # 回填裁决状态到建议条目
    #   from process.services.optimize_chain.decide_adjustment import apply_decision_status
    apply_decision_status(recommendations, scheme.selection)

    # 第3层：应用调整方案（写入参数 + 锚点传导自洽）
    #   from process.services.optimize_chain.consistent_params import build_adjusted_params
    adjusted_params = build_adjusted_params(baseline, scheme, previous=baseline)

    # 第4层：参数合理性（规范化 → 判定 → 处置）
    #   from process.services.shared.param_precision import quantize_params
    #   from process.services.optimize_chain.check_params import judge_param_validity
    final_values = quantize_params(adjusted_params.values)
    check_report = judge_param_validity(final_values)

**第4层环节的三小步只有「判定」在本目录** —— 规范化（统一 2 位小数，
口径在 ``services/shared/param_precision.py``）与处置（越限即拒本轮）
都在 service 层编排段 ⇒ ``check_params.py`` 保持只读。

目录成员：

=============================  ==============================================
模块                            职责
=============================  ==============================================
``anchors.py``                 底座：字段口径 + 锚点关系（只定义一次）
``context.py``                 第2层的输入上下文（零 ORM 纯 dataclass）
``decide_adjustment.py``       第2层：策略裁决（歧义消解归此层）
``consistent_params.py``       第3层：应用调整方案（物理自洽）
``check_params.py``            第4层：参数校验（只读，只报不阻断）
``defect_selection.py``       缺陷选取（按阶段序选哪条缺陷）
``stage_table.py``            阶段表（缺陷码→阶段映射、阶段推进顺序）
``guards.py``                 场景守卫（场景的前置条件判据，代码可判定）
``segments.py``               段位组（分段参数的组表 + 按本轮段数展开）
``position_contract.py``      位置契约（位置组定义 + 缺陷到位置组的映射 + 取值校验）
=============================  ==============================================

本包**不 re-export 任何模块**：调用方一律写**完整模块路径**
⇒ 依赖关系在 import 语句上一眼可见，且包初始化期不拉起任何子模块。

本目录**只引用算法层的命名契约**（``segments.py`` 引用
``process.algorithms.fuzzy.field_names`` 的段数上界）—— 层编排要知道参数表里有几段，
但不需要知道算法怎么实现；算法层也不反向依赖本目录。
"""
