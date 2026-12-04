"""可移植规则 —— 未绑段位的规则与铺开器（零 ORM，纯函数）。

可移植规则把「只覆盖某一段的规则」表达成「一组段位的规则」，
按本轮段配置铺开后，同一条经验能落到该组的每一个启用段位上。

模块只做三件事：描述可移植规则、从规则串还原可移植规则、铺开可移植规则。
取数、筛选、落库都不在这里。

铺开用的段号是**规则库侧编号**：注射 / 保压 / 熔胶各段 0-based，
料筒温度 1-based 同构 ⇒ **段号由调用方按本轮段配置给出**，本模块不换算。

【注意】**可移植规则是兜底规则集，与基础库并列、互相独立**：正常链路是
  「素材（未绑段位）→ 铺开 → 基础库里的段级规则」，可移植规则站在**素材侧**；
  两者是分别整理的 —— 基础库改了，不要求可移植规则跟着改；它也不是从基础库
  派生出来的（没有「从基础库同步过来」的管道）。两者在**业务内容上**
  恰好重叠（可移植规则铺开后与基础库的段位规则逐字相同）⇒ 由编排层的
  跨库去重（键 = 缺陷码 + 规则串）+ 库优先级调和，而不是靠「同步」维持一致。

【注意】**两条来源共用本模块**：文件来源从产物 dict 还原（``from_dict``），
  数据库来源从规则串还原（``from_rule_text``）—— 两者产出的可移植规则
  **逐字段相等**（含 ``rule_id``）⇒ 铺开结果必然一致。
"""

import hashlib
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from process.algorithms.fuzzy.field_names import (
    FIELD_INDEX_OFFSET,
    GROUP_MAX_STAGES,
    PREFIX_FIELD_ALIAS,
)
from process.algorithms.fuzzy.fuzzy_core.parsing import parse_rule


#: 可移植规则库的编码（两条来源共用 —— 作为**独立库**参与选库）。
PORTABLE_LIBRARY_CODE = 'portable'

#: 可移植规则库的优先级（高于基础库 ⇒ 与基础库同内容去重时**可移植规则版胜出**
#: ⇒ 建议可归因到可移植规则）。
PORTABLE_LIBRARY_PRIORITY = 110

#: 段位选择器模式 —— 按本轮段配置铺开。
SELECTOR_GROUP_ALL = 'group_all'

#: 段位选择器模式 —— 固定铺开到指定段号。
SELECTOR_EXPLICIT = 'explicit'


def build_portable_library_description(rule_count: int) -> str:
    """可移植规则库的库描述 —— 落库后对所有租户可见的业务说明。

    【注意】**描述里不写数据源文件路径**：描述是落库字段、跨租户可见，
      写入本机绝对路径既泄露部署目录结构，又会随环境变化（同代码不同环境
      描述不同）。数据源路径由导入命令的 stdout 与模块 docstring 承载。
    """
    return (
        '人工整理的「一组段位共享一条经验」素材（未绑段位）；'
        '运行时按本轮段配置铺开成段级规则（%d 条）。'
        '本库与基础库相互独立，不是它的附属物。'
    ) % rule_count


def portable_rule_id(key: Sequence[Any]) -> str:
    """可移植规则标识 —— **内容键**的哈希（与整理顺序无关）。

    内容键 = (缺陷码, 缺陷档, 参数组, 参数档, 动作, 幅度) ⇒
    **同一条经验永远得到同一个标识** ⇒ 文件来源与数据库来源算出的
    ``rule_id`` 必然一致（两条通道的溯源标识可对拍）。

    【注意】**标识只认内容，不认来历**：它由规则自身的字段算出 ⇒ 与这批素材
      的来历无关。

    Args:
        key: 内容键。

    Returns:
        str: 规则标识（``R`` + 8 位十六进制）。
    """
    payload = '|'.join(str(item) for item in key)
    return 'R' + hashlib.sha1(payload.encode('utf-8')).hexdigest()[:8]


def group_stages() -> Dict[str, Tuple[int, ...]]:
    """算法组前缀 → 规则库侧段号上界（**静态口径**，零 ORM）。

    【注意】**静态上界 ≠ 本轮段配置**：本轮实际能铺到哪些段由调用方给
      （``expand`` 的 ``stages`` 参数）—— 本函数给的是「该组最多可能有的
      段号」，用于**自证 / 对拍**（能不能铺满整组），不参与运行期决策。

    【注意】**段号基准**：注射 / 保压 / 熔胶各段 0-based，料筒温度 1-based
      同构 ⇒ 业务侧段号加偏移后才是规则库侧段号。

    Returns:
        dict: 算法组前缀（如 ``IV``）→ 规则库侧段号元组。
    """
    stages: Dict[str, Tuple[int, ...]] = {}
    for business, algo in PREFIX_FIELD_ALIAS.items():
        max_stages = GROUP_MAX_STAGES.get(business)
        if max_stages is None:
            continue
        offset = FIELD_INDEX_OFFSET.get(business, 0)
        stages[algo] = tuple(range(1 + offset, max_stages + 1 + offset))
    return stages


@dataclass(frozen=True)
class SegmentSelector:
    """段位选择器 —— 可移植规则铺开到哪些段。

    Attributes:
        mode: ``group_all``（按本轮段配置）或 ``explicit``（固定段号）。
        segments: 固定段号（``explicit`` 模式下生效）。
    """

    mode: str = SELECTOR_GROUP_ALL
    segments: Tuple[int, ...] = ()


@dataclass(frozen=True)
class ExpandedRule:
    """铺开后的段级规则。

    Attributes:
        rule_description: 规则串。
        segment: 段号（规则库侧编号）；整段量规则没有段位，值为 ``None``。
    """

    rule_description: str
    segment: Optional[int] = None


@dataclass(frozen=True)
class PortableRule:
    """可移植规则 —— 一条还没绑定段位的规则。

    Attributes:
        rule_id: 规则标识。
        defect_code: 缺陷码。
        defect_label: 缺陷名。
        defect_level: 缺陷程度档位。
        param_token: 工艺参数 token（组前缀写法，不带段号）。
        param_level: 工艺参数程度档位。
        action: 调整动作（``add`` / ``reduce`` / ``adjust``）。
        magnitude: 调整幅度；``adjust`` 时是提示文本。
        segment_group: 可铺开的组前缀；整段量规则为 ``None``。
        selector: 段位选择器。
    """

    rule_id: str
    defect_code: str
    defect_label: str
    defect_level: str
    param_token: str
    param_level: str
    action: str
    magnitude: str
    segment_group: Optional[str] = None
    selector: SegmentSelector = SegmentSelector()

    @property
    def is_segmented(self) -> bool:
        """规则是否按段位铺开。"""
        return self.segment_group is not None

    @staticmethod
    def from_dict(data: Mapping[str, Any]) -> 'PortableRule':
        """可移植规则产物（一条 dict）→ 可移植规则。

        产物是独立维护的兜底清单（``files/data/portable/portable.json``），
        本函数是那份产物进入运行时的**唯一入口** ⇒ 字段口径只有一处。

        Args:
            data: 产物里的一条规则记录。

        Returns:
            PortableRule: 可移植规则。
        """
        selector = data.get('selector') or {}
        return PortableRule(
            rule_id=data.get('rule_id') or '',
            defect_code=data.get('defect_code') or '',
            defect_label=data.get('defect_label') or '',
            defect_level=data.get('defect_level') or '',
            param_token=data.get('param_token') or '',
            param_level=data.get('param_level') or '',
            action=data.get('action') or '',
            magnitude=str(data.get('magnitude') or ''),
            segment_group=data.get('segment_group'),
            selector=SegmentSelector(
                mode=selector.get('mode') or SELECTOR_GROUP_ALL,
                segments=tuple(selector.get('segments') or ()),
            ),
        )

    @staticmethod
    def from_rule_text(
        defect_code: str,
        rule_text: str,
        defect_label: str = '',
        rule_id: str = '',
    ) -> Optional['PortableRule']:
        """未绑段位的规则串 → 可移植规则（**数据库来源的入口**）。

        数据库侧的可移植规则行只存一条未绑段位的规则串
        （``IF SHORTSHOT_low AND IV_low THEN IV_add_2``）——
        那串里已经带着展开所需的全部信息（缺陷 / 缺陷档 / 参数组 / 参数档 /
        动作 / 幅度）⇒ 不必另存结构化字段。

        【注意】**与 ``from_dict`` 产出的规则逐字段相等**：规则标识取内容键的
          内容哈希，而内容键由同一份规则串解析而来 ⇒ 两条来源的 ``rule_id``
          与铺开结果必然一致。

        Args:
            defect_code: 缺陷码。
            rule_text: 未绑段位的规则串。
            defect_label: 缺陷名（仅展示用）。
            rule_id: 规则标识；留空则按内容键算出。

        Returns:
            Optional[PortableRule]: 可移植规则；**规则串不合规或带段号时返回
            ``None``**（一条脏规则只废掉自己，不拖垮整批）。
        """
        parsed = parse_rule(rule_text)
        preconditions = parsed['preconditions']
        solutions = parsed['solutions']
        if len(preconditions) != 2 or len(solutions) != 1:
            return None
        defect_pre, param_pre = preconditions
        solution = solutions[0]
        param_token = param_pre.get('name') or ''
        # 参数 token 必须**不带段号**（``IV``）；带段号（``IV0``）说明这一行
        # 不是未绑段位的形态 ⇒ 不按可移植规则处理。
        if not param_token or param_token[-1].isdigit():
            return None
        key = (
            defect_code,
            defect_pre.get('level') or '',
            param_token,
            param_pre.get('level') or '',
            solution.get('action') or '',
            solution.get('value') or '',
        )
        return PortableRule(
            rule_id=rule_id or portable_rule_id(key),
            defect_code=defect_code,
            defect_label=defect_label,
            defect_level=key[1],
            param_token=param_token,
            param_level=key[3],
            action=key[4],
            magnitude=str(key[5]),
            segment_group=param_token,
            selector=SegmentSelector(),
        )


def render_portable_rule(rule: PortableRule) -> str:
    """渲染未绑段位的规则串（参数 token 保持不带段号）。

    Args:
        rule: 可移植规则。

    Returns:
        str: 未绑段位的规则串。
    """
    return _render(rule, rule.param_token)


def expand(
    rule: PortableRule,
    stages: Optional[Mapping[str, Sequence[int]]] = None,
) -> List[ExpandedRule]:
    """把可移植规则铺开成段级规则。

    【注意】**段号必须来自本轮段配置**：铺到本轮没有取值的段上，
    该段前件取不到论域 ⇒ 前件不作门控 ⇒ 规则丢掉前提约束而恒触发。

    Args:
        rule: 可移植规则。
        stages: 组前缀 → 本轮可铺开的段号（规则库侧编号）；
            ``group_all`` 规则按它铺开，缺该组则不铺开。

    Returns:
        list: 段级规则；整段量规则返回一条（段号为 ``None``）。
    """
    if not rule.is_segmented:
        return [ExpandedRule(
            rule_description=_render(rule, rule.param_token),
            segment=None,
        )]

    if rule.selector.mode == SELECTOR_EXPLICIT:
        segments = rule.selector.segments
    else:
        counts = stages or {}
        segments = tuple(counts.get(rule.segment_group, ()))

    rules: List[ExpandedRule] = []
    for segment in segments:
        token = '%s%d' % (rule.segment_group, segment)
        rules.append(ExpandedRule(
            rule_description=_render(rule, token),
            segment=segment,
        ))
    return rules


def _render(rule: PortableRule, token: str) -> str:
    """按 ``IF 缺陷 AND 参数 THEN 结论`` 的文法渲染规则串。"""
    return 'IF %s_%s AND %s_%s THEN %s_%s_%s' % (
        rule.defect_code,
        rule.defect_level,
        token,
        rule.param_level,
        token,
        rule.action,
        rule.magnitude,
    )


__all__ = [
    'ExpandedRule',
    'PORTABLE_LIBRARY_CODE',
    'PORTABLE_LIBRARY_PRIORITY',
    'PortableRule',
    'SELECTOR_EXPLICIT',
    'SELECTOR_GROUP_ALL',
    'SegmentSelector',
    'build_portable_library_description',
    'expand',
    'group_stages',
    'portable_rule_id',
    'render_portable_rule',
]
