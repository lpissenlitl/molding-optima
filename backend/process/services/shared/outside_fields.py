# -*- coding: utf-8 -*-
"""表外字段登记表 —— 规则库引用了、但**工艺参数记录表**没有的字段。

【是什么】
规则库（教材整理）里有一批结论字段指向工艺参数记录表之外的物理量：
注射位置 ``IPOS``、残留量 ``CUSION``、锁模力 ``CLAMP``、下料口温度 ``ET``、
模具温度 ``MT``、计量后减压速度 ``DVAM``（另有整体料筒温度 ``BT``，
它有落地策略、已接入）。
⇒ 第2层的「表外字段 ⇒ 本轮落不了地」判据会把它们**让位**
（不产出建议，留痕写明原因）。

【为什么单独立表】
它们**不是错**，是「有应用场景、暂时没接入」：

- 规则库知道这些量该调（应用场景见本表）；
- 工艺参数记录表没有这些列 ⇒ 建议写不回去；
- 与其让它们在让位判据里隐没，不如**单独登记**：字段是什么、应用场景、
  接入状态、接入前提各写清楚 ⇒ **等需要使用时按表接入**。

【接入状态】（见 :class:`OutsideFieldSpec.status`）

============  ===========================================================
状态          含义
============  ===========================================================
``landed``    **已接入** —— 有落地策略（整体料筒温度 ``BT``：第3层展开到
              ``brl_temp_1..N``）⇒ 不判「落不了地」。
``pending``   **未接入** —— 等需要使用时再接入（接入前提见
              ``landing_note``）。
``unadjustable`` **不可调** —— 教材明写不可调（模具温度 ``MT``，教材
              ``04`` CY-03）。
============  ===========================================================

【本表是登记快照】
``rule_count`` / ``defects`` 反映**登记当时**的规则库（2026-12）。
规则库变了要复扫更新（复扫脚本：``backend/_dev_refs/_inspect_outside_fields.py``）。

【本模块不做什么】
不判让位（判据在 ``optimize_chain/guards.py``）、不做命名翻译
（命名契约在 ``algorithms/fuzzy/field_names.py``）、不碰 ORM、不改工艺参数表。
"""

from dataclasses import dataclass
from typing import Dict, Optional, Tuple


# ===========================================================================
# 接入状态
# ===========================================================================

#: **已接入** —— 有落地策略（第3层展开到真实字段）⇒ 不判「落不了地」。
STATUS_LANDED = 'landed'

#: **未接入** —— 等需要使用时再接入（接入前提见 ``landing_note``）。
STATUS_PENDING = 'pending'

#: **不可调** —— 教材明写不可调 ⇒ 接入前要先回答「能不能调」。
STATUS_UNADJUSTABLE = 'unadjustable'

#: 状态 → 中文（让位理由里用）。
STATUS_LABELS: Dict[str, str] = {
    STATUS_LANDED: '已接入',
    STATUS_PENDING: '未接入（等需要使用时再接入）',
    STATUS_UNADJUSTABLE: '不可调（教材明写不可调）',
}


# ===========================================================================
# 登记表
# ===========================================================================


@dataclass(frozen=True)
class OutsideFieldSpec:
    """一条表外字段的登记信息。

    Attributes:
        algo_name: 规则库侧的字段名（如 ``IPOS``）。
        label: 中文名（取 ``RuleKeyword`` 的说明词）。
        unit: 单位。
        status: 接入状态（``landed`` / ``pending`` / ``unadjustable``）。
        rule_count: 登记时引用该字段的规则条数（**快照**，会随规则库变动）。
        defects: 涉及该字段的缺陷码。
        application: **应用场景** —— 该字段在什么现象下该被调。
        landing_note: **接入前提** —— 接入时要动什么（加哪一列 / 落到哪个既有
            字段 / 先要回答什么问题）。
    """

    algo_name: str
    label: str
    unit: str
    status: str
    rule_count: int
    defects: Tuple[str, ...]
    application: str
    landing_note: str


#: 表外字段登记表 —— 字段名 → 登记信息。
OUTSIDE_FIELDS: Dict[str, OutsideFieldSpec] = {
    spec.algo_name: spec
    for spec in (
        OutsideFieldSpec(
            algo_name='IPOS',
            label='注射位置',
            unit='mm',
            status=STATUS_PENDING,
            rule_count=39,
            defects=('AIRTRAP', 'BURN', 'GASVEINS',
                     'MATERIALFLOWER', 'WATERRIPPLE', 'WELDLINE'),
            application=(
                '注射位置（充填起点）不合理 ⇒ 料流起点偏移 ⇒ '
                '气纹 / 熔接痕 / 缺料 / 烧焦这一族缺陷'),
            landing_note=(
                '业务侧只有分段注射位置 ``inj_pos_1..6``（算法侧 ``IL0..IL5``）'
                '⇒ 接入时要定「整体注射位置」落到哪一段（通常一段），'
                '或给工艺参数表加一列'),
        ),
        OutsideFieldSpec(
            algo_name='CUSION',
            label='残留量',
            unit='mm',
            status=STATUS_PENDING,
            rule_count=37,
            defects=('ABERRATION', 'GATEMARK', 'SHADING',
                     'WATERRIPPLE', 'WELDLINE'),
            application=(
                '残留量（螺杆尖前余料 cushion）不合理 ⇒ 机台压力传不到型腔 ⇒ '
                '色差 / 浇口痕 / 光泽不匀 / 水波纹'),
            landing_note=(
                '工艺参数表没有 cushion 列 ⇒ 接入 = 加一列'
                '（教材 ``03`` G3 把「缺 cushion」列为三个前置判据之一、'
                '并标了最高优先；教材参考值「余料下限约 0.25 in ≈ 6 mm」）'),
        ),
        OutsideFieldSpec(
            algo_name='CLAMP',
            label='锁模力',
            unit='kN',
            status=STATUS_PENDING,
            rule_count=11,
            defects=('FLASH', 'WELDLINE'),
            application=(
                '锁模力不足 ⇒ 型腔压力超过锁模力 ⇒ 飞边'
                '（教材 ``02``：飞边不由速度驱动）；'
                '锁模力偏高会压变形、影响熔接痕'),
            landing_note=(
                '教材 ``04`` FL-07 判「⛔ 属设备」—— 锁模吨位是**机台设定**'
                '⇒ 接入不是给工艺参数表加列，而是与**设备能力**'
                '（机台锁模吨位）打通'),
        ),
        OutsideFieldSpec(
            algo_name='ET',
            label='下料口温度',
            unit='℃',
            status=STATUS_PENDING,
            rule_count=10,
            defects=('HARDDEMOLDING',),
            application=(
                '下料口温度不合理 ⇒ 熔体温度不均 ⇒ 硬度不均 / 硬点'),
            landing_note=(
                '工艺参数表只有 ``noz_temp``（喷嘴温度）'
                '⇒ 接入要定「下料口温度」与喷嘴温度的关系'
                '（同一列 / 另加一列）'),
        ),
        OutsideFieldSpec(
            algo_name='MT',
            label='模具温度',
            unit='℃',
            status=STATUS_UNADJUSTABLE,
            rule_count=3,
            defects=('GATEMARK',),
            application=(
                '模具温度不合理 ⇒ 近浇口熔体温度偏低 ⇒ 浇口痕明显'),
            landing_note=(
                '教材 ``04`` CY-03 明写「模温不可调」；``mold_temp`` 只在'
                '**初始化推理**里产出、优化链路没有这一列（教材 ``03`` G1）'
                '⇒ 接入前要先回答「模温到底能不能调」'),
        ),
        OutsideFieldSpec(
            algo_name='DVAM',
            label='计量后减压速度',
            unit='mm/s',
            status=STATUS_PENDING,
            rule_count=1,
            defects=('FLASH',),
            application=(
                '计量后松退（减压）速度不合理 ⇒ 飞边'),
            landing_note=(
                '工艺参数表有 ``pst_met_decomp_dist``（松退距离 → ``DDAM``）'
                '与 ``pst_met_decomp_spd``（松退速度）'
                '⇒ 接入要定「DVAM」对应哪一列'),
        ),
        OutsideFieldSpec(
            algo_name='BT',
            label='整体料筒温度',
            unit='℃',
            status=STATUS_LANDED,
            rule_count=167,
            defects=('ABERRATION', 'AIRTRAP', 'BURN', 'FLASH', 'GASVEINS',
                     'HARDDEMOLDING', 'MATERIALFLOWER', 'OVERSIZE',
                     'SHORTSHOT', 'SHRINKAGE', 'TOPWHITE', 'UNDERSIZE',
                     'WARPING', 'WATERRIPPLE', 'WELDLINE'),
            application=(
                '整体料筒温度不合理 ⇒ 熔体温度偏高/偏低 ⇒ '
                '缩痕 / 飞边 / 欠重 / 气纹 / 烧焦等一大族缺陷'),
            landing_note=(
                '第3层按口径展开到 ``brl_temp_1..N``'
                '（``BRT_GROUP_MODE`` / ``BRT_GROUP_STEP_DOWN_MODE``）'
                '⇒ **已接入**；豁免名单见 '
                '``optimize_chain.anchors.LANDABLE_SUPPLEMENT_FIELDS``'),
        ),
    )
}


# ===========================================================================
# 查询与文案
# ===========================================================================

#: **表外字段**的通用让位理由 —— 工艺参数记录表没有这一列 ⇒ 本轮落不了地。
OUTSIDE_FIELD_REASON: str = '工艺参数记录表未定义该字段 ⇒ 本轮落不了地'


def outside_field_spec(algo_name: str) -> Optional[OutsideFieldSpec]:
    """查表外字段的登记信息。

    Args:
        algo_name: 规则库侧字段名（如 ``IPOS``）。

    Returns:
        登记信息；未登记的字段返回 ``None``。
    """
    return OUTSIDE_FIELDS.get((algo_name or '').strip())


def outside_field_reason(algo_name: str) -> str:
    """表外字段的**让位理由**（进留痕）。

    已登记的字段把「是什么 / 应用场景 / 接入状态」一并带出来 ⇒ 现场看到
    「这条建议为什么没出」时，能直接看到**等需要时可接入**；
    未登记的字段给通用理由。

    Args:
        algo_name: 规则库侧字段名（如 ``IPOS``）。

    Returns:
        让位理由文案。
    """
    spec = outside_field_spec(algo_name)
    if spec is None:
        return OUTSIDE_FIELD_REASON
    return '%s（%s）：%s（应用场景：%s；接入状态：%s）' % (
        spec.label,
        spec.algo_name,
        OUTSIDE_FIELD_REASON,
        spec.application,
        STATUS_LABELS.get(spec.status, spec.status),
    )


__all__ = [
    'OutsideFieldSpec',
    'OUTSIDE_FIELDS',
    'OUTSIDE_FIELD_REASON',
    'STATUS_LANDED',
    'STATUS_PENDING',
    'STATUS_UNADJUSTABLE',
    'STATUS_LABELS',
    'outside_field_spec',
    'outside_field_reason',
]
