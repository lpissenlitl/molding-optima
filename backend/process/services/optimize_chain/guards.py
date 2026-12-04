"""**场景守卫** —— 场景的「前置条件」判据（代码可判定，不进字段取值表）。

**守卫与条件的分工**：

- **条件**（``match_conditions``）表达「**数据可判定**」的情形 ——
  取自字段取值表，缺键即不命中；
- **守卫**（本模块）表达「**代码可判定**」的情形 —— 例如「保压未开启」
  要看多段数值之间的关系，条件机制表达不了（合取）。

**守卫不落字段取值表** —— 派生量不进表；守卫在代码里，不在表里。

**守卫不通过不是错误** —— 该场景本轮不适用 ⇒ 跳到下一条场景继续找，
失败原因**进 INFO 日志**（旁路输出，不进业务对象）。

零 ORM、零 Django（本模块只认裸 dict）。
"""

from typing import Any, FrozenSet, Mapping, Optional, Sequence, Tuple

from .anchors import LANDABLE_SUPPLEMENT_FIELDS, to_float
#: ``OUTSIDE_FIELD_REASON`` = **表外字段**的通用让位理由
#: （工艺参数记录表没有这一列 ⇒ 本轮落不了地）；
#: 已登记的表外字段走 ``outside_field_reason``，会多带出「应用场景 + 接入状态」。
from ..shared.outside_fields import OUTSIDE_FIELD_REASON, outside_field_reason
from ..shared.param_naming import PROCESS_FIELDS


# ===========================================================================
# 保压未开启
# ===========================================================================

#: 各段保压时间字段名（业务字段名，与 ``ProcessParameter`` ORM 一一对应）。
HOLD_TIME_FIELDS: Tuple[str, ...] = (
    'hold_t_1', 'hold_t_2', 'hold_t_3', 'hold_t_4', 'hold_t_5',
)

#: **保压组字段前缀**（保压压力 / 速度 / 时间 / 段数）。
HOLDING_PARAM_PREFIX: str = 'hold_'


def holding_disabled(fields: Optional[Mapping[str, Any]]) -> Optional[str]:
    """「保压未开启」判据：保压没开 ⇒ 返回失败原因；已开启 ⇒ ``None``。

    **只看各段保压时间**（``hold_t_*``）—— 保压靠时间与压力控制，
    保压时间为 0 即代表未加保压；不看保压压力、不看保压段数。

    **取值规则**（各段按值分三类）：

    - **有段 > 0** ⇒ 保压已开启 ⇒ 放行；
    - **有段 = 0 且无段 > 0** ⇒ 保压未开启 ⇒ 拦下；
    - **各段都没值** ⇒ 无从判「未开启」⇒ **放行**（不拦）。

    第三条是刻意的：保压时间缺值与「写 0」是两种状态，
    缺值不构成「未加保压」的证据 ⇒ 不据缺值改判据结果。

    Args:
        fields: 本轮字段取值表 —— 读 ``current`` 段（当前参数现值）。

    Returns:
        ``None`` = 放行；字符串 = 失败原因（进留痕）。
    """
    current = (fields or {}).get('current') or {}
    if not isinstance(current, Mapping):
        return None

    has_zero = False
    for name in HOLD_TIME_FIELDS:
        value = to_float(current.get(name))
        if value is None:
            continue
        if value > 0:
            return None
        has_zero = True
    if not has_zero:
        return None
    return '保压未开启（各段保压时间均为 0）⇒ 本场景不适用'


def holding_enabled(fields: Optional[Mapping[str, Any]]) -> Optional[str]:
    """「保压已开启」判据：保压开了 ⇒ 返回失败原因；未开启 ⇒ ``None``。

    与 :func:`holding_disabled` **互为镜像** —— 供「补保压」类场景当守卫：
    保压已经开着就不该再补一次。

    **只看各段保压时间**（``hold_t_*``）—— 与 ``holding_disabled`` 同一判据。

    取值规则：

    - **有段 > 0** ⇒ 保压已开启 ⇒ 拦下；
    - **各段 = 0 或都没值** ⇒ 保压未开启 / 无从判已开启 ⇒ 放行。

    Args:
        fields: 本轮字段取值表 —— 读 ``current`` 段（当前参数现值）。

    Returns:
        ``None`` = 放行；字符串 = 失败原因（进留痕）。
    """
    current = (fields or {}).get('current') or {}
    if not isinstance(current, Mapping):
        return None

    for name in HOLD_TIME_FIELDS:
        value = to_float(current.get(name))
        if value is not None and value > 0:
            return '保压已开启（存在保压时间 > 0 的段）⇒ 本场景不适用'
    return None


def holding_plan_ready(fields: Optional[Mapping[str, Any]]) -> Optional[str]:
    """「保压时间计划可用」判据：算得出各段目标保压时间 ⇒ 放行；否则失败原因。

    「补保压」场景的目标值是**重新推理**出来的（不是现值 + 增量）⇒
    没有计划就没有目标值 ⇒ 场景本轮无从落地。

    **不是「解不出来就不动」，而是「本轮压根没有这个旋钮」** ——
    两者的处置不同：前者字段不动、其余照调；后者整个场景不适用。

    Args:
        fields: 本轮字段取值表 —— 读 ``holding`` 段（保压时间计划）。

    Returns:
        ``None`` = 放行；字符串 = 失败原因（进留痕）。
    """
    plan = (fields or {}).get('holding') or {}
    if not isinstance(plan, Mapping):
        return '本轮算不出保压时间计划 ⇒ 本场景不适用'
    if not plan.get('steps'):
        return '本轮算不出保压时间计划 ⇒ 本场景不适用'
    return None


def holding_enable_applicable(fields: Optional[Mapping[str, Any]]) -> Optional[str]:
    """「补保压」场景的适用判据：保压未开启 **且** 本轮算得出保压时间计划。

    两个前置缺一不可：

    - **保压未开启**（:func:`holding_enabled` 的镜像）—— 已经开着就不该再补；
    - **计划可用**（:func:`holding_plan_ready`）—— 目标值靠重新推理，
      没有计划就没有目标值（缺数据不臆造 ⇒ 本场景本轮不适用）。

    Args:
        fields: 本轮字段取值表。

    Returns:
        ``None`` = 放行；字符串 = 失败原因（进留痕）。
    """
    reason = holding_enabled(fields)
    if reason:
        return reason
    return holding_plan_ready(fields)


def holding_veto(
    fields: Optional[Mapping[str, Any]],
    candidates: Sequence[str],
    exempt_fields: Sequence[str] = (),
) -> Mapping[str, str]:
    """保压未开启 ⇒ **保压候选本轮落不了地**（候选 → 让位理由）。

    场景守卫拦的是「场景适不适用」，本函数管的是「候选字段能不能调」：
    保压没开时，调保压压力 / 速度 / 时间都没有意义（那套参数压根不存在）。

    ⇒ 走裁决层现成的 ``yield_criteria`` 的 ``YIELD_UNLANDABLE`` 类（「本轮落不了地 ⇒ 让位」），
    让位理由进留痕，**不另立机制**。

    **豁免**（``exempt_fields``）—— 「本轮要把保压开起来」的场景自带的候选
    不受本函数约束：保压没开正是它要解决的事。
    其它场景（保压已开启才适用）的候选仍照常让位。

    Args:
        fields: 本轮字段取值表 —— 读 ``current`` 段（当前参数现值）。
        candidates: 本轮候选字段名。
        exempt_fields: 豁免让位的字段名（命中场景自带的候选）。

    Returns:
        候选字段名 → 让位理由（保压已开启或无从判断时 ⇒ 空映射）。
    """
    if holding_disabled(fields) is None:
        return {}
    reason = '保压未开启 ⇒ 本轮不适用'
    exempt = set(exempt_fields or ())
    return {
        name: reason
        for name in candidates
        if name.startswith(HOLDING_PARAM_PREFIX) and name not in exempt
    }


def outside_field_veto(
    candidates: Sequence[str],
    process_fields: FrozenSet[str] = PROCESS_FIELDS,
    exempt_fields: Sequence[str] = (),
) -> Mapping[str, str]:
    """**表外字段**（工艺参数记录表未定义的字段）⇒ 本轮**落不了地**（让位）。

    场景守卫管的是「场景适不适用」，白名单管的是「这个场景该动哪些旋钮」，
    本函数管的是**第三件事**：「候选字段能不能落地」——
    工艺参数记录表里没有这一列（``IPOS`` / ``CUSION`` 等）⇒ 改了也写不进去。

    ⇒ 走裁决层现成的 ``yield_criteria`` 的 ``YIELD_UNLANDABLE`` 类（「本轮落不了地 ⇒ 让位」），
    让位理由进留痕，**不另立机制**。

    **与白名单无关** —— 白名单留空（= 不限制）的场景同样生效；
    这正是白名单留空的那几档场景所需的兜底。

    **豁免**（``exempt_fields``）—— **补充字段**（表外字段，但第3层
    有落地策略的字段，如整体料筒温度）：它本身没有参数列，
    但第3层会把它**展开到真实字段** ⇒ 不判「落不了地」。
    补充字段的清单在 :data:`anchors.LANDABLE_SUPPLEMENT_FIELDS`（**默认豁免**）；
    白名单仍然管得住它（准入判据在让位判据之前）。

    **让位理由** —— 已登记的表外字段（``IPOS`` / ``CUSION`` / ``CLAMP`` /
    ``ET`` / ``MT`` / ``DVAM``）带出「应用场景 + 接入状态」
    （登记表见 :mod:`process.services.shared.outside_fields`）；
    未登记的字段给通用理由。

    Args:
        candidates: 本轮候选字段名。
        process_fields: 工艺参数记录的字段字典（静态契约）。
        exempt_fields: 额外豁免让位的字段名（在补充字段清单之外）。

    Returns:
        候选字段名 → 让位理由（是工艺字段则不进映射）。
    """
    exempt = set(LANDABLE_SUPPLEMENT_FIELDS) | set(exempt_fields or ())
    return {
        name: outside_field_reason(name)
        for name in candidates
        if name not in process_fields and name not in exempt
    }
