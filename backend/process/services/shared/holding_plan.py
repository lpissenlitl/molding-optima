"""**保压时间计划** —— 优化链路的保压目标值来源。

**为什么要现算**：优化侧要补出保压时间时，保压**压根没有现值**
（初始化没开保压 ⇒ 各段 ``hold_t_*`` 都是 0）⇒ 目标值不可能是
「现值 + 增量」⇒ 只能**重新推理**。

**算式与初始化同一份**（``algorithms/expert/holding.py``）⇒
「优化时补出来的保压时间」==「初始化时开着保压算出来的保压时间」。

**原料来自 optimize 自己的 specs**（``fuzzy/specs.py`` 的
``OPTIMIZE_*_INFO_FIELDS``）⇒ 本模块**不 import expert 的字段契约**、
不做口径投影；只在调算式前把**键名对齐**一次（算式读的是业务命名）。

**原料不足就不算** —— 缺壁厚 / 缺材料推荐模温时返回 ``None``，
由调用方按「解不出来 ⇒ 不动这个字段」处理，不臆造保压时间。
"""

import logging
from typing import Any, Dict, List, Mapping, Optional

from process.algorithms.expert.holding import derive_holding_time_steps

logger = logging.getLogger(__name__)


def build_holding_plan(
    *,
    mold_info: Mapping[str, Any],
    polymer_info: Mapping[str, Any],
    hold_stg: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """重算保压时间计划（优化链路的保压目标值来源）。

    算式与初始化同一份 ⇒ 算出来的各段时间 == 初始化开着保压算出来的各段时间。

    **不查规则库**：保压时间的全部修正系数都走算式内置默认
    （expert 规则库当前只有无条件规则，对保压时间无数值影响）。
    「计划各段 == 初始化各段」的护栏（``tests/pytest/test_holding_plan.py``）守着这条
    口径 —— 将来规则库若长出带条件的保压规则，该护栏会立即报警。

    Args:
        mold_info: 模具上下文（**optimize 口径**，键 = ORM 属性名）：
            ``max_wall_thickness`` / ``gate_type`` / ``runner_type`` /
            ``runner_weight``。
        polymer_info: 材料上下文（**optimize 口径**）：
            ``abbreviation`` / ``recommended_mold_temp``。
        hold_stg: 保压段数（``None`` ⇒ 按 1 段处理）。

    Returns:
        保压时间计划（``hold_stg`` / ``base_time`` / ``steps``），
        原料不足时返回 ``None``。
    """
    max_thickness = mold_info.get("max_wall_thickness")
    mold_temp = polymer_info.get("recommended_mold_temp")
    if not max_thickness or not mold_temp:
        logger.info("[optimize] 保压计划：缺壁厚 / 材料推荐模温 ⇒ 不重算")
        return None

    # 键名对齐：算式读的是业务命名（``max_thickness`` /
    # ``recommend_mold_temperature``），原料用的是 ORM 属性名 ⇒ 只在这一处
    # 对齐，别处一律用 optimize 自己的口径。
    holding_mold = {
        "max_thickness": max_thickness,
        "gate_type": mold_info.get("gate_type") or "其他",
        "runner_type": mold_info.get("runner_type") or "",
        "runner_weight": mold_info.get("runner_weight") or 0,
    }
    holding_polymer = {
        "abbreviation": polymer_info.get("abbreviation") or "",
        "recommend_mold_temperature": mold_temp,
    }

    stage = int(hold_stg) if hold_stg else 1
    steps: List[float] = derive_holding_time_steps(
        holding_mold, holding_polymer, stage, {},
    )
    if not steps:
        logger.info("[optimize] 保压计划：保压时间推导无产出 ⇒ 不重算")
        return None

    logger.info(
        "[optimize] 保压计划：段数=%s，各段=%s",
        len(steps), [round(value, 2) for value in steps],
    )
    return {
        "hold_stg": len(steps),
        "base_time": sum(steps),
        "steps": steps,
    }


__all__ = [
    "build_holding_plan",
]
