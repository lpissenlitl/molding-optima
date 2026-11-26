"""优化链路 —— 工艺参数优化的 4 层编排（**层，不是算法**）。

【注意】**本目录是 service 层的编排层**（L2 裁决 / L3 整合 / L4 校验 + 底座
口径 + 一份配套），**不是 AI 推理算法** ⇒ 不属于 ``process/algorithms/``
（那里只放算法本体 + 跨算法线公共底座）；归属理由见
``docs/algorithm-layering-plan.md``。

判据：本目录的件**不被任何算法线引用**，只被 service 层调用
（``parameter_optimize`` / ``parameter_initialize`` / ``parameter`` /
``condition``）。

================================================================================
调参链的 4 层
================================================================================

本目录里的**四个平级模块**就是调参链的 4 层，每层只回答一个问题，
依赖**单向**（``anchors ← decide_adjustment ← consistent_params ← check_params``）：

==============  ==============================  ==============================
层              模块                            回答什么
==============  ==============================  ==============================
第1层           各算法包（fuzzy/llm/empirical） 算法给出调整方向（平级建议）
第2层           ``decide_adjustment.py``        按调机策略筛规则，给出**明确的**调整方案
第3层           ``consistent_params.py``         整合参数（物理上自洽）
第4层           ``check_params.py``             校验参数合理性（**只读**，不改值）
底座            ``anchors.py``                  字段口径 + 锚点关系（只定义一次）
==============  ==============================  ==============================

**service 层把它们串成直线**（每层一次调用）：

.. code-block:: python

    # 第2层：按调机策略筛规则，给出明确的调整方案
    #   from process.services.optimize_chain.decide_adjustment import build_adjustment_scheme
    scheme = build_adjustment_scheme(recommendations, ...)

    # 第3层：整合参数（写入方向 + 锚点传导自洽）
    #   from process.services.optimize_chain.consistent_params import build_adjusted_params
    integrated = build_adjusted_params(baseline, scheme, previous=baseline)

    # 第4层：校验参数合理性（只报不阻断）
    #   from process.services.optimize_chain.check_params import judge_param_validity
    check_report = judge_param_validity(integrated.values)

【注意】**红线**：业务判断（场景是什么 / 调哪些 / 按什么次序 / 留几个）必须是**数据**
（场景清单在本文件的「业务规则」段），代码只负责读 + 匹配 + 裁决；
**第2层不碰参数** —— 物理算式（充填量→行程、MEL 目标→计量位置）落在**第3层**
（要拿现状参数（旧值）才能算）；「是不是工艺量」在**候选准入**判（命名契约：
静态字段字典）⇒ 不是工艺量的**不进候选**，不靠下游兜底
⇒ 第2层的入参只有三类：**候选建议 + 实际情况 + 策略数据**。

目录成员
================================================================================

=============================  ==============================================
模块                            职责
=============================  ==============================================
``anchors.py``                 底座：字段口径 + 锚点关系（只定义一次）
``decide_adjustment.py``       第2层：策略裁决（歧义消解归此层）
``consistent_params.py``        第3层：参数整合（物理自洽）
``check_params.py``            第4层：参数校验（只读，只报不阻断）
``defect_selection.py``        缺陷选取（选哪个缺陷去推理）
=============================  ==============================================

【注意】**本包不 re-export 任何模块**（刻意）：调用方一律写**完整模块路径**
⇒ 依赖关系在 import 语句上一眼可见，且包初始化期不拉起任何子模块。

【注意】**依赖方向**：本目录**零算法层依赖**（5 个模块都不 import
``process.algorithms.*``）—— 「层编排」不需要知道算法怎么实现；
算法层也不反向依赖本目录（``process.algorithms`` 不 import 本包）。
"""
