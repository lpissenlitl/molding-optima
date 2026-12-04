"""**裁决输入上下文** —— 第2层（L2 裁决）的原料载体。

第2层只回答「调哪几个、谁让位、什么口径」，它的全部输入都是**事实**：
本轮缺陷、实测观测、模具上下文、机台能力、当前参数现值、上一轮的三件套。
⇒ 这些原料**必须能一次交齐** —— 否则入口就要长出散参（撞
``code-structure-standard.md`` §4.5「参数 ≤ 5」）。

本模块是**零 ORM 的纯 dataclass**：

- 不 import 任何 model / Django ⇒ L2 侧可离线推理、可单测；
- 只装**原料**，**不含派生判断**（"差值""是否达成"这类量不进这里）；
- ``frozen=True`` ⇒ 编排层交进来之后不会被就地改写。

两个类型：

- :class:`AdjustmentHistory` —— **上一轮**（= 提交反馈的那一轮）的三件套；
- :class:`AdjustmentContext` —— 第2层的完整输入。

为什么不把历史三件套平铺进 :class:`AdjustmentContext`：
编排层要先把它们**从 DB / feedback 里取出来**再交给内核，单独成类可以
让"取数"与"交数"两件事各有各的落点（编排层交 :class:`AdjustmentHistory`，
内核组装 :class:`AdjustmentContext`）。
"""

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Sequence


@dataclass(frozen=True)
class AdjustmentHistory:
    """**上一轮的三件套** —— 事实，不含判断。

    「上一轮」= **本次提交反馈的那一轮**（调机树的当前节点，第 N 轮），
    不是"上一轮已完成的轮次"。

    Attributes:
        advised_params: 上一轮**实际落地**的参数（业务字段名）。
            退阶的事实来源（上一轮试过且没改善 ⇒ 本轮不再动它）。
        defect: 上一轮的**现象**（业务原样的缺陷项）。
            取反馈缺陷列表的**第一条**（与 ``tuning.build_adjustments``
            里 ``defects`` 的取法同源）；合格态无缺陷 ⇒ ``None``。
        action: 上一轮的**动作** —— 参数名 → ``{before, after, direction}``。
            **必须是以参数名为键的映射**（不是列表）⇒ 第2层的条件求值
            只走映射、取不到下标。
    """

    advised_params: Sequence[str] = ()
    defect: Optional[Mapping[str, Any]] = None
    action: Optional[Mapping[str, Any]] = None


@dataclass(frozen=True)
class AdjustmentContext:
    """第2层裁决的**输入上下文** —— 只装原料。

    Attributes:
        feedback: **已整理**的缺陷反馈（含 ``defect_selection`` 留痕）。
        mold_info: 模具上下文（``total_product_weight`` 等）。
        machine_info: 机台能力（可设定上限等）。
        current_params: 当前参数**现值**（业务字段名 → 现值）。
        holding_plan: 保压时间计划（各段目标保压时间）—— 「补保压」场景的
            目标值来源；``None`` ⇒ 本轮算不出计划 ⇒ 该场景不适用。
        history: 上一轮三件套（见 :class:`AdjustmentHistory`）。

    **取不到的原料根本不存在** —— 空缺即"没有这个量"，
    条件引用不到 ⇒ 不命中（不臆造默认值）。
    """

    feedback: Mapping[str, Any]
    mold_info: Mapping[str, Any] = field(default_factory=dict)
    machine_info: Mapping[str, Any] = field(default_factory=dict)
    current_params: Mapping[str, Any] = field(default_factory=dict)
    holding_plan: Optional[Mapping[str, Any]] = None
    history: AdjustmentHistory = field(default_factory=AdjustmentHistory)
