"""**位置契约** —— 缺陷位置组的定义、缺陷到位置组的映射与取值校验。

位置描述缺陷出现在产品的哪个位置，而产品被切成几段、怎么切，取决于该缺陷
落在哪段工艺上 ⇒ 位置不是自由文本，也不是一张与缺陷无关的固定清单。

两套坐标系方向相反，不可互换：

- **充填序** ``fill`` —— 注射多段对应产品沿充填方向的空间分段，
  **1 = 近浇口 → n = 充填末端**，段位上界取本轮注射段数；
- **保压序** ``pack`` —— 保压多段按时间与固化进程序列划分补偿区域，
  **1 = 远端末端 → n = 近浇口**，段位上界取本轮保压段数。

位置组前缀承载的是**工艺动作组**，不承载单个缺陷 —— 缺陷码已有独立字段，
按缺陷命名会让位置值重复编码缺陷码。

段位上界取自工艺参数记录表 —— 段数是参数表的静态事实（参数表里该组有几列），
本模块只引用段位组定义，不另写一份。

零 ORM、零 Django（本模块只认裸 dict）。
"""
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .segments import SEGMENT_GROUPS


#: 契约版本 —— 位置组定义或缺陷映射变更时递增。
CONTRACT_VERSION = '1.0'

#: 充填序对应的段位组，段数上界与本轮段数字段都取自它。
_FILL_SEGMENT_GROUP = SEGMENT_GROUPS['inj_pos']

#: 保压序对应的段位组，段数上界与本轮段数字段都取自它。
_PACK_SEGMENT_GROUP = SEGMENT_GROUPS['hold_pres']


#: 位置组定义 —— 键是组名，值是组的规格。
POSITION_GROUPS: Mapping[str, Mapping[str, Any]] = {
    'fill': {
        'prefix': 'POS_FILL_',
        'semantic_source': 'action',
        'action_label': '充填',
        'label_template': '充填{n}段',
        'order_note': '1 = 近浇口 → n = 充填末端',
        'max_slots': _FILL_SEGMENT_GROUP.max_stages,
        'bound': {'source': 'process_param', 'param': _FILL_SEGMENT_GROUP.stage_field},
    },
    'pack': {
        'prefix': 'POS_PACK_',
        'semantic_source': 'action',
        'action_label': '保压',
        'label_template': '保压{n}段',
        'order_note': '1 = 远端末端 → n = 近浇口',
        'max_slots': _PACK_SEGMENT_GROUP.max_stages,
        'bound': {'source': 'process_param', 'param': _PACK_SEGMENT_GROUP.stage_field},
    },
}


#: 缺陷码到位置组的映射 —— 显式业务事实，不由阶段表推导。
DEFECT_GROUPS: Mapping[str, Tuple[str, ...]] = {
    'SHORTSHOT': ('fill',),
    'FLASH': ('fill',),
    'SHRINKAGE': ('pack',),
    'UNDERSIZE': ('pack',),
    'OVERSIZE': ('pack',),
    'WARPING': ('fill',),
    'WELDLINE': ('fill',),
    'TOPWHITE': ('fill',),
    'GASVEINS': ('fill',),
    'WATERRIPPLE': ('fill',),
    'AIRTRAP': ('fill',),
    'MATERIALFLOWER': ('fill',),
    'BURN': ('fill',),
    'HARDDEMOLDING': ('fill',),
    'ABERRATION': ('fill',),
    'GATEMARK': ('fill',),
    'SHADING': ('fill',),
}


@dataclass(frozen=True)
class PositionValue:
    """解析出的位置值 —— 位置组加段号。

    Attributes:
        group: 位置组名。
        order: 段号，从 1 起。
    """

    group: str
    order: int


def build_position_contract() -> Dict[str, Any]:
    """返回位置契约快照。

    Returns:
        dict: 契约版本、位置组规格表、缺陷到位置组的映射。
    """
    return {
        'contract_version': CONTRACT_VERSION,
        'groups': {
            name: dict(spec) for name, spec in POSITION_GROUPS.items()
        },
        'defect_groups': {
            code: list(groups) for code, groups in DEFECT_GROUPS.items()
        },
    }


def groups_of_defect(defect_code: Optional[str]) -> Tuple[str, ...]:
    """返回某缺陷码可用的位置组。

    Args:
        defect_code: 缺陷英文码。

    Returns:
        tuple: 组名元组；未登记的缺陷码返回空元组。
    """
    return DEFECT_GROUPS.get(str(defect_code or ''), ())


def parse_position_value(value: Any) -> Optional[PositionValue]:
    """解析位置值，取出位置组与段号。

    Args:
        value: 位置值，如 ``POS_FILL_3``。

    Returns:
        PositionValue: 解析成功时给出组与段号；
        None: 不是契约位置值，含用户自定义描述。
    """
    text = str(value or '').strip()
    if not text:
        return None
    for group, spec in POSITION_GROUPS.items():
        prefix = spec['prefix']
        if not text.startswith(prefix):
            continue
        tail = text[len(prefix):]
        if not tail.isdigit():
            return None
        order = int(tail)
        if order < 1:
            return None
        return PositionValue(group=group, order=order)
    return None


def is_contract_position(value: Any) -> bool:
    """判断位置值是不是契约位置值。

    Args:
        value: 位置值。

    Returns:
        bool: 能解析出位置组与段号时为真。
    """
    return parse_position_value(value) is not None


def position_label(value: Any) -> Optional[str]:
    """渲染位置值的中文标签。

    Args:
        value: 位置值。

    Returns:
        str: 标签文本；不是契约位置值时返回 None。
    """
    parsed = parse_position_value(value)
    if parsed is None:
        return None
    spec = POSITION_GROUPS[parsed.group]
    return spec['label_template'].replace('{n}', str(parsed.order))


def resolve_group_bound(
    group: str,
    parameter: Optional[Mapping[str, Any]] = None,
) -> Optional[int]:
    """取某位置组在本轮的段位上界。

    Args:
        group: 位置组名。
        parameter: 本轮扁平工艺参数。

    Returns:
        int: 本轮段数；参数缺失或非正整数时返回 None，表示不构成约束。
    """
    spec = POSITION_GROUPS.get(group)
    if spec is None:
        return None
    raw = (parameter or {}).get(spec['bound']['param'])
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    value = int(raw)
    return value if value > 0 else None


def check_position_feedback(
    defects: Optional[Sequence[Any]] = None,
    parameter: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """校验缺陷反馈里的位置值，产出诊断条目。

    Args:
        defects: 缺陷反馈列表，每项含 ``keyword_name`` 与 ``position``。
        parameter: 本轮扁平工艺参数，用于取各组段位上界。

    Returns:
        list: 诊断条目列表；无问题时空列表。

    【注意】只诊断不拦截 —— 用户自定义的位置描述允许原样提交。
    """
    issues: List[Dict[str, Any]] = []
    for index, defect in enumerate(defects or []):
        if not isinstance(defect, Mapping):
            continue
        position = defect.get('position')
        if not position:
            continue
        keyword_name = defect.get('keyword_name')
        parsed = parse_position_value(position)
        if parsed is None:
            issues.append({
                'kind': 'custom_position',
                'index': index,
                'keyword_name': keyword_name,
                'position': position,
                'detail': '位置值不是契约值，按用户自定义描述原样提交',
            })
            continue
        if parsed.group not in groups_of_defect(keyword_name):
            issues.append({
                'kind': 'group_mismatch',
                'index': index,
                'keyword_name': keyword_name,
                'position': position,
                'detail': '该缺陷不属于%s位置组' % POSITION_GROUPS[parsed.group]['action_label'],
            })
            continue
        bound = resolve_group_bound(parsed.group, parameter)
        if bound is not None and parsed.order > bound:
            issues.append({
                'kind': 'over_stage',
                'index': index,
                'keyword_name': keyword_name,
                'position': position,
                'detail': '段号超出本轮%s段数' % POSITION_GROUPS[parsed.group]['action_label'],
            })
    return issues


__all__ = [
    'CONTRACT_VERSION',
    'DEFECT_GROUPS',
    'POSITION_GROUPS',
    'PositionValue',
    'build_position_contract',
    'check_position_feedback',
    'groups_of_defect',
    'is_contract_position',
    'parse_position_value',
    'position_label',
    'resolve_group_bound',
]
