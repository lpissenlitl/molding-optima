"""**段位组** —— 一组分段参数的展开与段数解析。

为什么需要这一层
----------------
工艺参数**按段分列**（``inj_pres_1..6`` / ``hold_pres_1..5`` / ``brl_temp_1..9`` …），
而**可调的段数是运行时事实**，由两件事共同决定：

- **设备能力上界** —— 机台档案的「控制系统能力（最大段数）」
  （``max_injection_stages`` / ``max_holding_stages`` / ``max_metering_stages``）；
- **本轮设定** —— 参数表的段数字段（本轮启用了几段：
  ``inj_stg`` / ``hold_stg`` / ``met_stg`` / ``brl_temp_stg``）。

⇒ **本轮允许调的段 = 两者交集**（缺一取另一；都缺取静态上界）：
设备不支持的段调了也设不上；本轮没启用的段参数表里没有值，落地也无从算起。

因此场景清单里可以写**组名**（``inj_pres``）而不是段位字段名（``inj_pres_1``），
由本模块在裁决前按运行时段数展开成具体段位字段名 —— **段数变了不用改场景清单**。

数据来源
--------
- **字段名** = 业务字段名，与 ``ProcessParameterSchema`` 的列对齐；
- **静态上界** = 参数表里该组的**最大段号**（与 ``fuzzy/field_names.py``
  的组前缀表同源）—— 值本身放在算法层（``GROUP_MAX_STAGES``），本模块
  只引用，不另写一份 ⇒ 单一事实源。

**本模块零外部依赖** —— 不 import ORM、不 import django（它在算法链上）。
"""
from dataclasses import dataclass
from typing import Dict, Iterable, Mapping, Optional, Tuple

from process.algorithms.fuzzy.field_names import GROUP_MAX_STAGES


@dataclass(frozen=True)
class SegmentGroup:
    """一组分段参数。

    Attributes:
        prefix: 业务字段名前缀（``inj_pres`` ⇒ ``inj_pres_1``…``inj_pres_N``）。
        max_stages: **静态上界** = 参数表里该组的最大段号。
        stage_field: **本轮设定**的段数字段（该轮启用了几段）。
        machine_field: **设备能力**的段数字段（机台最多支持几段）；
            ``None`` ⇒ 设备侧没有对应能力字段 ⇒ 该组只受本轮设定约束。
        stage_offset: 本轮设定值 / 设备能力值 → 段数的换算偏移
            （**两侧同口径**）。
            料筒温度的 ``brl_temp_stg`` 与 ``max_temperature_control_zones``
            都是**总档数**（第 1 档是喷嘴）⇒ 偏移 -1。
    """

    prefix: str
    max_stages: int
    stage_field: str
    machine_field: Optional[str] = None
    stage_offset: int = 0


def _group(
    prefix: str,
    stage_field: str,
    machine_field: Optional[str] = None,
    stage_offset: int = 0,
) -> SegmentGroup:
    """段位组 —— **静态上界取自算法层命名契约**（``GROUP_MAX_STAGES``）。

    【注意】**不在这儿写死段数**：段数是参数表的静态事实（参数表里该组有
      几列），单一事实源在算法层 ⇒ 这里只引用，避免两处各写一份后悄悄
      走偏（段数走偏 ⇒ 场景清单展开出的段位字段名对不上参数表）。
    """
    return SegmentGroup(
        prefix=prefix,
        max_stages=GROUP_MAX_STAGES[prefix],
        stage_field=stage_field,
        machine_field=machine_field,
        stage_offset=stage_offset,
    )


#: 段位组清单（11 组）—— 与参数表的分段列一一对应。
#:
#: 【注意】**静态上界取自算法层**（``GROUP_MAX_STAGES``）—— 段数是参数表的
#:   静态事实，不是运行期配置 ⇒ 单一事实源在算法层，这里只引用。
SEGMENT_GROUPS: Mapping[str, SegmentGroup] = {
    # --- 注射段（设备能力 = 最大注射段数；本轮设定 = 注射段数）---
    'inj_pos': _group('inj_pos', 'inj_stg', 'max_injection_stages'),
    'inj_spd': _group('inj_spd', 'inj_stg', 'max_injection_stages'),
    'inj_pres': _group('inj_pres', 'inj_stg', 'max_injection_stages'),
    # --- 保压段（设备能力 = 最大保压段数；本轮设定 = 保压段数）---
    'hold_pres': _group('hold_pres', 'hold_stg', 'max_holding_stages'),
    'hold_spd': _group('hold_spd', 'hold_stg', 'max_holding_stages'),
    'hold_t': _group('hold_t', 'hold_stg', 'max_holding_stages'),
    # --- 熔胶段（设备能力 = 最大计量段数；本轮设定 = 计量段数）---
    'met_pos': _group('met_pos', 'met_stg', 'max_metering_stages'),
    'met_pres': _group('met_pres', 'met_stg', 'max_metering_stages'),
    'met_back_pres': _group(
        'met_back_pres', 'met_stg', 'max_metering_stages'),
    'met_rot_spd': _group(
        'met_rot_spd', 'met_stg', 'max_metering_stages'),
    # --- 料筒温度段（设备能力 = 最大温控区域数；本轮档数含喷嘴 ⇒ 两侧同减 1）---
    'brl_temp': _group(
        'brl_temp', 'brl_temp_stg', 'max_temperature_control_zones', -1),
}


def is_segment_group(name: str) -> bool:
    """判断字段名是不是**组名**（``inj_pres`` 是；``inj_pres_1`` 不是）。"""
    return name in SEGMENT_GROUPS


def resolve_group_stages(
    fields: Optional[Mapping[str, object]],
) -> Dict[str, int]:
    """本轮各组**可调的段数** = 设备能力 ∩ 本轮设定。

    取值来源（**缺键即缺失，不臆造默认值**）：

    - 设备能力：``fields['machine'][<machine_field>]``（机台档案）；
    - 本轮设定：``fields['current'][<stage_field>]``（参数表现值集）。

    任一侧缺失 / 非正整数 ⇒ 该侧**不构成约束**；两侧都缺 ⇒ 取静态上界。
    料筒温度的 ``brl_temp_stg`` 是总档数（含喷嘴）⇒ 按 ``stage_offset`` 折算。

    Args:
        fields: 本轮字段取值表（``collect_fields`` 的产物）。

    Returns:
        组名 → 可调段数；**0 段 = 该组本轮整体不可调**（设备只有喷嘴档时
        料筒温度就是这种情况）。
    """
    current = {}
    machine = {}
    if fields:
        raw_current = fields.get('current') or {}
        raw_machine = fields.get('machine') or {}
        if isinstance(raw_current, Mapping):
            current = raw_current
        if isinstance(raw_machine, Mapping):
            machine = raw_machine

    stages: Dict[str, int] = {}
    for name, group in SEGMENT_GROUPS.items():
        limit = group.max_stages
        if group.machine_field:
            device = _positive_int(machine.get(group.machine_field))
            if device is not None:
                limit = min(limit, device + group.stage_offset)
        planned = _positive_int(current.get(group.stage_field))
        if planned is not None:
            limit = min(limit, planned + group.stage_offset)
        stages[name] = max(0, limit)
    return stages


def _positive_int(value: object) -> Optional[int]:
    """**正整数**才算数；其余（缺失 / None / 0 / 负数 / 非整数 / 布尔）⇒ 缺失。

    布尔要单独排掉 —— ``isinstance(True, int)`` 为真 ⇒ 布尔会被当成 1 段。
    """
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def expand_names(
    names: Iterable[str],
    stages: Optional[Mapping[str, int]] = None,
) -> Tuple[str, ...]:
    """**组名 → 段位字段名**（段号升序）；非组名原样保留。

    Args:
        names: 字段名序列（可能混着组名与普通字段名）。
        stages: 各组可调段数（:func:`resolve_group_stages` 的产物）；
            ``None`` ⇒ 按各组静态上界展开。

    Returns:
        展开后的字段名元组（**保序去重**）。
    """
    counts = stages or {}
    expanded: list = []
    for name in names:
        group = SEGMENT_GROUPS.get(name)
        if group is None:
            expanded.append(name)
            continue
        count = counts.get(name, group.max_stages)
        for index in range(1, count + 1):
            expanded.append('%s_%d' % (group.prefix, index))
    return _unique(expanded)


def expand_modes(
    modes: Optional[Mapping[str, str]],
    stages: Optional[Mapping[str, int]] = None,
) -> Dict[str, str]:
    """**口径映射**里的组名 → 该组各段位字段名都指向同一口径。

    Args:
        modes: 字段 → 口径名的映射（可能混着组名）。
        stages: 各组可调段数（:func:`resolve_group_stages` 的产物）。

    Returns:
        展开后的口径映射（普通字段名原样保留）。
    """
    if not modes:
        return {}
    counts = stages or {}
    expanded: Dict[str, str] = {}
    for name, mode in modes.items():
        group = SEGMENT_GROUPS.get(name)
        if group is None:
            expanded[name] = mode
            continue
        count = counts.get(name, group.max_stages)
        for index in range(1, count + 1):
            expanded['%s_%d' % (group.prefix, index)] = mode
    return expanded


def _unique(items: Iterable[str]) -> Tuple[str, ...]:
    """保序去重。"""
    seen = set()
    result = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return tuple(result)


__all__ = [
    'SEGMENT_GROUPS',
    'SegmentGroup',
    'expand_modes',
    'expand_names',
    'is_segment_group',
    'resolve_group_stages',
]
