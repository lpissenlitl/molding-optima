"""**第2层（决策层）** —— 把算法建议收敛成**调整方案**。

这一层回答一个问题：**算法给的那一堆平级建议，到底这一轮要调哪几个、按什么次序调、
谁让位、按什么口径。**

**本层流程（五步，入口见 :func:`build_adjustment_scheme`）**：

1. **取字段取值**（:func:`collect_fields`）：从反馈与模具上下文里整理出本层判定要用的
   **已定结论**平铺，**没拆封的上下文**按容器保留一层；
2. **匹配场景**（:func:`decide_strategy`）：按条件命中第一条场景，取值发生在这一步；
3. **收集候选**（:func:`collect_candidates`）：只去无目标值与重复项，业务筛选留给裁决层；
4. **裁决**（:func:`judge_candidates`）：场景里的**组名**按**本轮可调段数**展开
   （设备能力 ∩ 本轮设定）→ 合候选 → 定保留 / 让位 / 暂缓 / 次序 →
   带出目标值与口径；
5. **回填裁决状态**：把裁决状态回填到每条建议，前端展示与落库同源。

输入（全是数据，不含业务判断）：

- **字段取值**（映射）—— 由 :func:`collect_fields` 整理：**已定结论**平铺
  （本轮处理的缺陷码、档位、位置），**未拆封的上下文**按容器原样交出；
- **策略数据**（:class:`ScenarioStrategy` + :class:`PriorityTable`）：命中哪个场景、
  允许调哪些、按什么次序、留几个；
- **候选建议**：算法给的平级建议（字段名 + 目标值）。

输出（:class:`AdjustmentScheme`）：**调整方案** —— 一串「字段名 + 目标值」，
加上让位 / 暂缓的理由与依据（留痕）。

本层只做**规则筛选**：不读参数集、不判候选字段在本机有没有值、
不做物理换算（充填量→行程、MEL 目标→计量位置）、不落参数集。
**表外字段**（``IPOS`` 这类工艺参数记录表未定义的字段）照常进候选 ——
「本轮该不该调」归场景策略判，不在候选准备阶段裁决。
场景是什么、条件是什么、允许调哪些、优先哪个，都在策略表里，本模块只读。

字段名：业务字段名，与 ``ProcessParameterSchema`` 对齐。
"""

import logging
from dataclasses import dataclass, field, replace
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

from .anchors import (
    BRT_GROUP_MODE,
    BRT_GROUP_STEP_DOWN_MODE,
    COOL_TIME_STEP_DOWN_MODE,
    FILL_RATIO_MODE,
    HOLDING_ENABLE_MODE,
    ROOT_CAUSE_MATERIAL,
    ROOT_CAUSE_MOLD,
    to_float,
)
from .context import AdjustmentContext
from .guards import (
    holding_disabled,
    holding_enable_applicable,
    holding_veto,
    outside_field_veto,
)
from .segments import (
    SEGMENT_GROUPS,
    expand_modes,
    expand_names,
    resolve_group_stages,
)


_logger = logging.getLogger(__name__)


# ===========================================================================
# 条件求值：按字段名取值，字段取值表由决策层入口从输入里取出
# ===========================================================================


#: 判定「上轮没改善」的试模评价取值（**通用判据**，不随场景变化）。
INEFFECTIVE_TUNING_RESULTS: Tuple[str, ...] = ('unchanged', 'ineffective')

#: 让位判据的类别 —— **上轮试过没改善**，本轮不再动它。
YIELD_INEFFECTIVE = 'ineffective'
#: 让位判据的类别 —— **本轮落不了地**，保压未开启 / 表外字段改了也写不进去。
YIELD_UNLANDABLE = 'unlandable'
#: 让位判据的类别 —— **该旋钮已到顶**（旋钮链上的饱和判据判它本轮调不动）。
YIELD_SATURATED = 'saturated'


def _resolve_field(fields: Optional[Mapping[str, Any]], path: Optional[str]) -> Any:
    """按**点号路径**取字段取值（``段.子键``）；缺任一段 ⇒ 取不到（``None``）。

    只走映射 ⇒ 路径写错、段不是映射、键不存在，都取不到。
    """
    if not fields or not path:
        return None
    current: Any = fields
    for part in str(path).split('.'):
        if not isinstance(current, Mapping):
            return None
        current = current.get(part)
        if current is None:
            return None
    return current


def _find_ineffective_params(fields: Optional[Mapping[str, Any]]) -> Mapping[str, str]:
    """找出**上轮试过没改善**的参数 → 让位理由，退阶。

    ``unchanged``（无变化）与 ``ineffective``（变差）都算没改善。
    """
    if not fields:
        return {}
    if _resolve_field(fields, 'history.tuning_result') not in INEFFECTIVE_TUNING_RESULTS:
        return {}
    return {
        name: '上轮试过无改善 ⇒ 本轮不再动它'
        for name in _resolve_field(fields, 'history.advised_params') or ()
    }


def match_conditions(
    conditions: Sequence[Mapping[str, Any]],
    fields: Mapping[str, Any],
) -> bool:
    """条件求值（**AND**）—— 全部成立才命中；空条件 = 无条件命中。

    引用了拿不到的量 ⇒ 不命中；未知操作符 ⇒ 不命中。
    目标可取自另一字段（``value_field``），两个字段在求值这一刻才比较。

    Args:
        conditions: 条件列表（策略表 ``conditions`` 字段）。
        fields: 本轮字段取值 —— 条件按**键或点号路径**引用
            （如 ``defect_code`` / ``observation.actual_product_weight``）。

    Returns:
        ``True`` = 命中。
    """
    for condition in conditions or ():
        if not isinstance(condition, Mapping):
            continue
        field_name = condition.get('field')
        operator = condition.get('operator', 'exact')
        target = condition.get('value')

        field_value = _resolve_field(fields, field_name)
        if field_value is None:
            return False
        # 取目标值，可来自另一字段
        value_field = condition.get('value_field')
        if value_field:
            target = _resolve_field(fields, value_field)
            if target is None:
                return False
        if not _compare(field_value, operator, target):
            return False
    return True


def decide_strategy(
    strategies: Sequence['ScenarioStrategy'],
    fields: Mapping[str, Any],
) -> Tuple['ScenarioStrategy', Tuple[str, ...]]:
    """**决策**本轮走哪条策略 ⇒ 返回**采纳的**与**落选的**。

    候选须已按「优先级」排好序 ⇒ 取第一条命中，**不合并**多条。

    **守卫在命中条件之后再判**（:attr:`ScenarioStrategy.guard`）——
    条件机制表达不了的情形（如「保压未开启」＝多段数值的合取）由守卫承担；
    守卫不通过 ⇒ 本场景本轮不适用 ⇒ **跳到下一条**继续找，
    落选原因记进返回值的第二项。

    **必有决策**：场景清单末位是兜底场景（``default_one_adjust``，
    ``conditions`` 为空 ⇒ 恒命中）⇒ **永远有一条策略被采纳**。
    清单为空 ⇒ 契约违规，场景清单是模块常量，恒非空。

    Args:
        strategies: 候选策略（**已排序**：按优先级升序；末位是兜底场景）。
        fields: 本轮字段取值。

    Returns:
        ``(strategy, notes)`` —— ``strategy`` 是**采纳的**那条；
        ``notes`` 是**落选的**说明，**场景码 ⇒ 原因**，按拦截先后排列。
    """
    notes: List[str] = []
    for strategy in strategies:
        if not match_conditions(strategy.conditions, fields):
            continue
        guard = strategy.guard
        if guard is not None:
            reason = guard(fields)
            if reason:
                notes.append(f'{strategy.scenario_code} ⇒ {reason}')
                _logger.info('infer scheme: 守卫拦下 %s ⇒ %s', strategy.scenario_code, reason)
                continue
        return strategy, tuple(notes)
    # 兜底场景恒命中，正常走不到这里；走到说明场景清单被改坏，即兜底场景缺失或清单为空
    raise RuntimeError('decide_strategy: 场景清单里没有兜底场景，无法决策')


def _compare(field_value: Any, operator: str, target: Any) -> bool:
    """单条件比较。"""
    if operator == 'exact':
        return field_value == target
    if operator == 'in':
        return _contains(field_value, target)
    if operator == 'not_in':
        return not _contains(field_value, target)
    if operator == 'contains':
        return _contains(field_value, target)
    if operator == 'not_contains':
        return not _contains(field_value, target)
    if operator == 'in_set':
        return _is_in_set(field_value, target)
    if operator == 'not_in_set':
        return not _is_in_set(field_value, target)
    if operator == 'in_any':
        return _any_in_set(field_value, target)

    left = to_float(field_value)
    right = to_float(target)
    if left is None or right is None:
        return False
    if operator == 'gt':
        return left > right
    if operator == 'gte':
        return left >= right
    if operator == 'lt':
        return left < right
    if operator == 'lte':
        return left <= right
    return False           # 未知操作符 ⇒ 不命中


def _contains(haystack: Any, needle: Any) -> bool:
    """``needle in haystack``；类型不支持 ⇒ ``False``，不抛错。"""
    try:
        return needle in haystack
    except TypeError:
        return False


def _is_in_set(value: Any, container: Any) -> bool:
    """**单值 ∈ 集合** —— 与 :func:`_contains` 方向相反，字段值是单值、目标是容器。

    容器不能是字符串，否则 ``'SHO' in 'SHORTSHOT'`` 会变成子串匹配。
    """
    if isinstance(container, (str, bytes, Mapping)):
        return False
    try:
        return value in container
    except TypeError:
        return False


def _any_in_set(field_value: Any, container: Any) -> bool:
    """**集合中任一元素 ∈ 目标集合** —— 字段值是集合，目标也是集合。

    与 :func:`_is_in_set` 方向相反：

    - ``in_set`` —— 字段值是单值：``'SHRINKAGE' in ('SHRINKAGE', ...)``
    - ``in_any`` —— 字段值是集合：``('A','B')`` 与 ``('B',)`` ⇒ 命中

    字段值与容器都不能是字符串，否则会逐字符或子串匹配。
    当前无场景引用此操作符。
    """
    if isinstance(field_value, (str, bytes)) or isinstance(container, (str, bytes, Mapping)):
        return False
    try:
        return any(item in container for item in field_value)
    except TypeError:
        return False


# ===========================================================================
# 策略数据：业务知识全部来自策略表，本模块只读不判
# ===========================================================================


@dataclass(frozen=True)
class PriorityEntry:
    """优先级表的一条条目。

    Attributes:
        param_name: 业务字段名（与 ``ProcessParameterSchema`` 对齐）。
        priority: 优先级数值，**越小越优先**。
        group: 业务分组（如 ``filling`` / ``holding``），用于整组语义表达。
        reason: 依据说明（进决策留痕，回答「为什么它排在前面」）。
    """

    param_name: str
    priority: int
    group: str = ''
    reason: str = ''


@dataclass(frozen=True)
class PriorityTable:
    """数据化的参数优先级表。

    表的内容由调用方从策略表 / 配置读入后构造 —— 本模块不内置任何业务次序。

    Attributes:
        entries: 优先级条目。
        default_priority: 表中未列出的字段使用的优先级（数值越大越靠后）。
    """

    entries: Tuple[PriorityEntry, ...] = ()
    default_priority: int = 1000

    def priority_of(self, param_name: str) -> int:
        """字段的优先级数值；表中未列出则返回 :attr:`default_priority`。"""
        for entry in self.entries:
            if entry.param_name == param_name:
                return entry.priority
        return self.default_priority

    def group_of(self, param_name: str) -> str:
        """字段所属业务分组；表中未列出则返回空串。"""
        for entry in self.entries:
            if entry.param_name == param_name:
                return entry.group
        return ''

    def reason_of(self, param_name: str) -> str:
        """字段的优先级依据；表中未列出则返回空串。"""
        for entry in self.entries:
            if entry.param_name == param_name:
                return entry.reason
        return ''

    @classmethod
    def from_entries(cls, entries: Iterable[PriorityEntry]) -> 'PriorityTable':
        """由条目序列构造。"""
        return cls(entries=tuple(entries))


@dataclass(frozen=True)
class KnobStep:
    """**旋钮链上的一步** —— 一个旋钮 + 它的**饱和判据**。

    旋钮链表达「这一轮按什么次序调旋钮」，且**允许中途换旋钮**：
    某个旋钮被判**已到顶**（饱和）⇒ 本轮不调它 ⇒ 自动退到链上的下一个。

    **饱和判据是可插拔的** —— 「怎么算到顶」是**口径**，不写死在框架里；
    框架只负责「判据说不饱和 ⇒ 正常参与优先竞争」。

    Attributes:
        param: 旋钮字段名（业务字段名）。
        saturation: 饱和判据（入参 = 字段取值表；返回**字符串** = 已饱和
            并说明原因；返回 ``None`` = 未饱和）。``None`` = 不判（永不饱和）。
        saturation_reason: 判据没给出说明时的**默认**饱和理由。
    """

    param: str
    saturation: Optional[Callable[[Mapping[str, Any]], Optional[str]]] = None
    saturation_reason: str = ''


def _knobs(*names: str) -> Tuple[KnobStep, ...]:
    """旋钮链的简写 —— 按序列出旋钮（**无饱和判据**）。

    多数旋钮没有「到顶」这回事 ⇒ 场景定义用这个简写；
    需要判据时直接写 :class:`KnobStep`。
    """
    return tuple(KnobStep(param=name) for name in names)


def _expand_knobs(
    chain: Tuple[KnobStep, ...],
    stages: Mapping[str, int],
) -> Tuple[KnobStep, ...]:
    """旋钮链里的**组名** → 该组各段各一步（段号升序）。

    饱和判据**随段复制** —— 判据按字段现值算 ⇒ 各段各自判自己的。
    """
    expanded: List[KnobStep] = []
    for step in chain:
        group = SEGMENT_GROUPS.get(step.param)
        if group is None:
            expanded.append(step)
            continue
        count = stages.get(step.param, group.max_stages)
        for index in range(1, count + 1):
            expanded.append(KnobStep(
                param='%s_%d' % (group.prefix, index),
                saturation=step.saturation,
                saturation_reason=step.saturation_reason,
            ))
    return tuple(expanded)


def _expand_strategy(
    strategy: Optional['ScenarioStrategy'],
    fields: Optional[Mapping[str, Any]],
) -> Optional['ScenarioStrategy']:
    """按本轮**可调段数**把策略里的组名展开成段位字段名。

    组名写在**白名单 / 旋钮链 / 自带候选 / 口径映射**里 ⇒ 展开后与逐个写
    段位字段名等价，但**段数变了不用改场景清单**。

    可调段数 = **设备能力 ∩ 本轮设定**（见 :mod:`.segments`）⇒ 设备不支持的段、
    本轮没启用的段都不进白名单。

    Args:
        strategy: 命中的场景策略（``None`` = 无场景 ⇒ 原样返回）。
        fields: 本轮字段取值表。

    Returns:
        展开后的策略（**组名一个不剩**）；``None`` 输入 ⇒ ``None`` 输出。
    """
    if strategy is None:
        return None
    stages = resolve_group_stages(fields)
    allowed = strategy.allowed_params
    return replace(
        strategy,
        allowed_params=(
            None if allowed is None else expand_names(allowed, stages)
        ),
        blocked_params=expand_names(strategy.blocked_params, stages),
        knob_chain=_expand_knobs(strategy.knob_chain, stages),
        candidate_params=expand_names(strategy.candidate_params, stages),
        target_modes=expand_modes(strategy.target_modes, stages),
    )


@dataclass(frozen=True)
class Attribution:
    """**归因声明** —— 这一轮的根因落在哪、该不该只给参数建议。

    **归因是场景级的** —— 它回答「这一轮凭什么该调参（或不该）」，
    不是某个字段的事。

    Attributes:
        domain: **4M 根因域**（见 :data:`anchors.ROOT_CAUSE_DOMAINS`）——
            根因落在模 / 机 / 料上时，调参是**绕过**问题。
        tunable: 本轮是否**该给参数建议**。``False`` ⇒ 根因不在工艺上
            ⇒ 参数建议是绕过（**当前只声明，不据此拦下建议**）。
        remedy: 该提示改模 / 改机 / 换料时**说什么**（进载荷与留痕）。
        note: 补充说明。
    """

    domain: str = ''
    tunable: bool = True
    remedy: str = ''
    note: str = ''

    def to_dict(self) -> Dict[str, Any]:
        """载荷 / 留痕用的字典形态。"""
        return {
            'root_cause_domain': self.domain,
            'tunable': self.tunable,
            'remedy': self.remedy,
            'note': self.note,
        }


@dataclass(frozen=True)
class ScenarioStrategy:
    """**策略** —— 一条经验组合，由调用方从策略清单读出后构造。

    **清单叫「场景清单」，元素叫「策略」** —— :data:`SCENARIO_STRATEGIES`
    是候选集合（场景清单），从里面选中的那一条叫「策略」（本类型）。
    两者不是同一层次的东西：场景是**集合**，策略是**元素**。

    一条策略 = 「这一轮属于哪类情形」⇒ 它回答七个问题：

    1. **调哪些**（:attr:`allowed_params`）：不在白名单 ⇒ 让位，理由「本策略不允许」；
       （不写白名单 ⇒ 范围由旋钮链派生）
    2. **留几个**（:attr:`max_items`）：名额用满 ⇒ 暂缓；
    3. **每个字段的目标怎么算**（:attr:`target_modes`）：字段 → 口径名
       （如 ``met_end_pos`` → ``fill_ratio``）；没声明的字段按规则增量。
    4. **本策略自带哪些候选**（:attr:`candidate_params`）：**算法零产出**时
       仍能有的调机对象，**零产出的成因不止一种**，本能力不挑成因。
    5. **前置条件成立吗**（:attr:`guard`）：命中条件之后再判一次
       （如「保压未开启」）；不成立 ⇒ 本策略本轮不适用。
    6. **按什么次序调、中途换旋钮**（:attr:`knob_chain`）：**旋钮链** =
       有序旋钮序列 + 每个旋钮的**饱和判据**；判据说「已到顶」
       ⇒ 本轮不调它 ⇒ 退到链上下一格。
    7. **根因在哪**（:attr:`attribution`）：**4M 归因**声明
       （模 / 机 / 料 / 工艺）+ 该不该只给参数建议。

    与优先级表的分工：优先级表回答「字段之间谁先谁后」（字段级），
    策略回答「这一轮是哪种情形」（轮次级）。两者都是**数据**，
    本模块只提供裁决机制。

    **分段参数写组名** —— :attr:`allowed_params` / :attr:`knob_chain` /
    :attr:`candidate_params` / :attr:`target_modes` 里可以写**组名**
    （``inj_pres``）而不写段位字段名（``inj_pres_1``）：
    工艺参数按段分列，而「本轮能调几段」是**运行时事实**
    （**设备能力 ∩ 本轮设定**，见 :mod:`.segments`）⇒
    写死段位字段名等于把段数钉死。裁决前按本轮段数展开（见
    :func:`_expand_strategy`）⇒ **段数变了不用改场景清单**。

    Attributes:
        （按**用途分组**排列：身份 → 命中判定 → 范围 → 次序 → 数量与产出 → 说明。）

        scenario_code: 场景码（如 ``filling_first``）—— 留痕用
            （**对外契约名**，不改）。
        priority: 同层内的优先级（数值越小越优先）。
        conditions: 触发条件（``field`` / ``operator`` / ``value`` 的列表）。
            **空 = 恒命中**（兜底场景靠这个）。
        guard: **策略守卫**（可选）—— 命中条件之后再判一次的**前置条件**，
            判据在代码里（不进字段取值表）；返回字符串 = 不通过并给出原因，
            返回 ``None`` = 通过。不通过 ⇒ 本策略本轮不适用，跳到下一条策略。
        allowed_params: 准入白名单 —— **三种写法**：
            **不写**（``None``）= 范围**由旋钮链派生**（链为空 ⇒ 不限制）；
            显式写元组 = 白名单（``()`` 即空白名单 = 不限制；
            非空则不在其中的候选让位，理由「本策略不允许」）。
            元素可写**组名**（``inj_pres``）⇒ 按本轮可调段数展开。
        blocked_params: 禁入清单（**空 = 不禁**）—— 在其内的候选让位，
            理由「全局禁入项 ⇒ 不参与调机」。
            与 :attr:`allowed_params` 的分工：**白名单是策略范围**（这条策略
            该动哪些），**禁入清单是全局禁入**（任何策略都不该动的旋钮）。
            二者不是一回事 —— 禁入清单独立生效。
        knob_chain: **旋钮链**（有序）—— 本场景的**调机次序**（**唯一的次序来源**）；
            每一步带**饱和判据**（判据可插拔 ⇒ 「到顶」的具体算法是**口径**，
            不写死在框架里）。**不写白名单时，链同时决定准入范围**
            （见 :attr:`allowed_params`）。
            元素可写**组名** ⇒ 展开后是「该组各段各一步」（段号升序）。
        priority_table: 本策略的**字段级**优先级表（空表 = 不按字段级排序）。
        max_items: 本轮名额（**默认 1**；显式写 ``None`` = 不限）。
        candidate_params: **本策略自带的候选字段**（**不依赖算法建议**）。
            用于**算法零产出**的情形（合格态无缺陷、规则库无匹配、引擎不适用……）；
            字段的**目标值**仍由
            :attr:`target_modes` 的口径解算（算式在第3层），
            本层**不产建议值**。元素可写**组名** ⇒ 展开后是「该组各段」。
        target_modes: **字段 → 口径名**的映射（空 = 全部按规则增量）。
            口径名决定「这个字段的目标值怎么算」（``fill_ratio`` = 按充填量比例
            解算行程）；**算式在第3层**
            （:mod:`process.services.optimize_chain.consistent_params`），
            本层只声明口径名。键可写**组名** ⇒ 展开后各段指向同一口径。
        reason: **依据说明** —— 这一轮命中了什么情形、因此按什么思路调
            （如「充填量不足 ⇒ 充填优先，并按重量比例重算行程」）；
            随方案流到前端，回答「**为什么选它**」。
            **与排序无关** —— 命中次序由 :attr:`priority` 与
            :attr:`conditions` 决定。
            **兼作让位理由的前缀** —— 候选不在白名单时，留痕写成
            「<本依据> ⇒ 本场景不允许」。
        attribution: **4M 归因声明**（场景级）—— 根因域 + 该不该调参 + 提示话术。
            归因**只声明、不据此拦下建议** ⇒ 现状与加了归因之前一致。
    """

    scenario_code: str = ''
    priority: int = 100
    conditions: Tuple[Mapping[str, Any], ...] = ()
    guard: Optional[Callable[[Mapping[str, Any]], Optional[str]]] = None
    allowed_params: Optional[Tuple[str, ...]] = None
    blocked_params: Tuple[str, ...] = ()
    knob_chain: Tuple[KnobStep, ...] = ()
    priority_table: PriorityTable = field(default_factory=PriorityTable)
    max_items: Optional[int] = 1
    candidate_params: Tuple[str, ...] = ()
    target_modes: Mapping[str, str] = field(default_factory=dict)
    reason: str = ''
    attribution: Optional[Attribution] = None


@dataclass(frozen=True)
class StrategyDecision:
    """裁决结果（谁保留 / 谁让位 / 谁暂缓）。

    Attributes:
        kept: 保留并执行的候选（按裁决后的次序）。
        kept_reasons: 保留项的**依据**（字段名 → 为什么它排前面 / 被保留）。
        yielded: 让位出去的候选 → 让位理由。
        deferred: 名额用满而暂缓的候选 → 暂缓理由。
        order: 全部候选的优先级次序（含让位与暂缓项）。
        scenario_code: 命中的场景码（空 = 无场景，按字段级优先级裁决）。
    """

    kept: Tuple[str, ...] = ()
    kept_reasons: Mapping[str, str] = field(default_factory=dict)
    yielded: Mapping[str, str] = field(default_factory=dict)
    order: Tuple[str, ...] = ()
    deferred: Mapping[str, str] = field(default_factory=dict)
    scenario_code: str = ''

    def status_of(self, name: str) -> Tuple[Optional[str], str]:
        """候选字段的**裁决状态** → ``(状态, 原因)``。

        状态三取值：

        - ``adopted``：保留并执行 ⇒ 本轮真的调了它（原因 = 保留依据）；
        - ``yielded``：明确让位（原因 = 让位理由）；
        - ``deferred``：名额用满暂缓（原因 = 暂缓理由）。

        不在候选集时返回 ``(None, '')``，调用方据此判断这条建议没有裁决状态；
        历史轮次没有裁决状态字段时照常显示。
        """
        if name in self.kept:
            return 'adopted', self.kept_reasons.get(name, '')
        if name in self.yielded:
            return 'yielded', self.yielded.get(name, '')
        if name in self.deferred:
            return 'deferred', self.deferred.get(name, '')
        return None, ''

    def to_trace(self) -> Dict[str, object]:
        """决策留痕载荷（写进调用方的诊断出口）。

        让位与暂缓都要留痕，二者都是「明确决定不做」；保留项也带依据。
        """
        return {
            'kept': list(self.kept),
            'kept_reasons': dict(self.kept_reasons),
            'yielded': dict(self.yielded),
            'deferred': dict(self.deferred),
            'order': list(self.order),
            'scenario_code': self.scenario_code,
        }


@dataclass(frozen=True)
class _ResolutionContext:
    """**裁决上下文** —— 裁决所需的判据与数据的快照。

    供内部拆出的几个私有函数共用。

    Attributes:
        strategy: 命中的场景策略（``None`` = 无场景）。
        table: 字段级优先级表（无场景 ⇒ 空表）。
        chain_rank: **旋钮链**的次序（字段 → 名次）—— 唯一的次序来源。
        allowed_set: 准入白名单（空 = 不限制）。
        blocked_set: 禁入清单（空 = 不禁）。
        satisfied: 已达成目标的字段名。
        ineffective_map: 上轮试过没改善的字段 → 让位理由。
        unlandable_map: 本轮落不了地的字段 → 让位理由。
        saturated_map: **旋钮链上已到顶**的字段 → 让位理由。
        max_items: 本轮名额（``None`` = 不限）。
    """

    strategy: Optional[ScenarioStrategy]
    table: PriorityTable
    chain_rank: Mapping[str, int]
    allowed_set: FrozenSet[str]
    blocked_set: FrozenSet[str]
    satisfied: FrozenSet[str]
    ineffective_map: Mapping[str, str]
    unlandable_map: Mapping[str, str]
    saturated_map: Mapping[str, str]
    max_items: Optional[int]


def _resolve_knob_chain(
    strategy: Optional[ScenarioStrategy],
    fields: Optional[Mapping[str, Any]],
) -> Tuple[Dict[str, int], Dict[str, str]]:
    """旋钮链 ⇒ (字段 → 名次, 饱和字段 → 让位理由)。

    **饱和的旋钮排到链末** —— 它本轮不参与优先竞争。
    **排序 ≠ 让位** —— 是否让位由 :func:`_judge_candidate` 按位次判。

    Args:
        strategy: 命中的场景策略（``None`` = 无场景）。
        fields: 本轮字段取值（饱和判据的入参）。

    Returns:
        ``(名次表, 饱和理由表)`` —— 无旋钮链 ⇒ 两个空表。
    """
    if strategy is None or not strategy.knob_chain:
        return {}, {}
    values = fields or {}
    normal: List[str] = []
    saturated: List[str] = []
    reasons: Dict[str, str] = {}
    for step in strategy.knob_chain:
        reason = None
        if step.saturation is not None:
            reason = step.saturation(values)
        if reason:
            reasons[step.param] = (
                reason or step.saturation_reason or '该旋钮已到顶 ⇒ 本轮不调'
            )
            saturated.append(step.param)
        else:
            normal.append(step.param)
    ordered = normal + saturated
    return {name: index for index, name in enumerate(ordered)}, reasons


def _resolve_allowed(
    strategy: Optional[ScenarioStrategy],
    chain_rank: Mapping[str, int],
) -> FrozenSet[str]:
    """准入范围 —— **白名单优先，白名单未写才由旋钮链派生**。

    Args:
        strategy: 命中的场景策略（``None`` = 无场景）。
        chain_rank: 旋钮链的名次表（字段 → 名次）。

    Returns:
        FrozenSet[str]: 准入字段集合；**空集 = 不限制**。
    """
    if strategy is None:
        return frozenset()
    if strategy.allowed_params is None:
        # 未写白名单 ⇒ 范围 = 旋钮链（范围与次序同源，不必写两遍）
        return frozenset(chain_rank)
    return frozenset(strategy.allowed_params)


def _build_resolution_context(
    strategy: Optional[ScenarioStrategy],
    satisfied: Sequence[str],
    yield_criteria: Mapping[str, Mapping[str, str]],
    fields: Optional[Mapping[str, Any]] = None,
) -> _ResolutionContext:
    """组装**裁决上下文** —— 把策略、判据与名额收成一份快照。

    无场景 ⇒ 表为空、名额不限、白名单与禁入清单均不生效。

    **旋钮链是唯一的次序来源** —— 准入范围看 :attr:`ScenarioStrategy.allowed_params`
    （不写 ⇒ 由链派生）；链为空 ⇒ 不排序，按字段级优先级 + 原序。

    Args:
        strategy: 命中的场景策略（``None`` = 无场景）。
        satisfied: 已达成目标的字段名。
        yield_criteria: 出局候选 → 让位理由，按**类别**分桶。
        fields: 本轮字段取值（旋钮链的饱和判据要读它）。

    Returns:
        _ResolutionContext: 裁决上下文。
    """
    criteria = dict(yield_criteria or {})
    chain_rank, saturated = _resolve_knob_chain(strategy, fields)
    allowed = _resolve_allowed(strategy, chain_rank)
    return _ResolutionContext(
        strategy=strategy,
        table=strategy.priority_table if strategy is not None else PriorityTable(),
        chain_rank=chain_rank,
        allowed_set=frozenset(allowed),
        blocked_set=frozenset(strategy.blocked_params) if strategy is not None else frozenset(),
        satisfied=frozenset(satisfied),
        ineffective_map=dict(criteria.get(YIELD_INEFFECTIVE) or {}),
        unlandable_map=dict(criteria.get(YIELD_UNLANDABLE) or {}),
        saturated_map=saturated,
        max_items=strategy.max_items if strategy is not None else None,
    )


def _sort_candidate_params(
    candidate_params: Sequence[str],
    context: _ResolutionContext,
) -> Tuple[str, ...]:
    """候选排序 —— 键 =（旋钮链次序, 字段级优先级数值, 原序）。

    表中未列出的候选排在最后，但**不丢弃**。

    Args:
        candidate_params: 候选字段名。
        context: 裁决上下文。

    Returns:
        Tuple[str, ...]: 排好序的候选字段名。
    """
    indexed = list(enumerate(candidate_params))
    ordered = sorted(
        indexed,
        key=lambda item: (
            context.chain_rank.get(item[1], len(context.chain_rank)),
            context.table.priority_of(item[1]),
            item[0],
        ),
    )
    return tuple(name for _, name in ordered)


def _judge_candidate(candidate: str, context: _ResolutionContext) -> Optional[str]:
    """单个候选的**让位理由**（``None`` = 保留）—— 让位判据按位次判。

    位次不可调换：禁入（全局禁入项）是**全局**理由 ⇒ 排在准入之前；
    上轮证伪同样排在准入之前 ⇒ 同时命中时留痕写**上轮证伪**；
    落不了地排在准入之后 ⇒ 同时命中时留痕写**本场景不允许**。

    Args:
        candidate: 候选字段名。
        context: 裁决上下文。

    Returns:
        Optional[str]: 让位理由（``None`` = 本候选保留）。
    """
    if context.blocked_set and candidate in context.blocked_set:
        return f'全局禁入项（{candidate}）⇒ 不参与调机'
    if candidate in context.ineffective_map:
        return context.ineffective_map[candidate]
    if context.allowed_set and candidate not in context.allowed_set:
        reason = (context.strategy.reason if context.strategy is not None else '') or '场景准入'
        return f'{reason} ⇒ 本场景不允许'
    if candidate in context.saturated_map:
        return context.saturated_map[candidate]
    if candidate in context.unlandable_map:
        return context.unlandable_map[candidate]
    if candidate in context.satisfied:
        reason = context.table.reason_of(candidate) or '目标已达成'
        return f'{reason} ⇒ 让位'
    return None


def _resolve_candidates(
    ordered: Sequence[str],
    context: _ResolutionContext,
) -> StrategyDecision:
    """逐候选裁决 ⇒ 保留 / 让位 / 暂缓 + 依据。

    **名额判据在这一层**（不进单候选判据）—— 它依赖已保留的计数。

    Args:
        ordered: 排好序的候选字段名。
        context: 裁决上下文。

    Returns:
        :class:`StrategyDecision` —— 保留项、让位项与暂缓项、完整次序。
    """
    kept: List[str] = []
    kept_reasons: Dict[str, str] = {}
    yielded: Dict[str, str] = {}
    deferred: Dict[str, str] = {}

    for candidate in ordered:
        reason = _judge_candidate(candidate, context)
        if reason is not None:
            yielded[candidate] = reason
            continue
        if context.max_items is not None and len(kept) >= context.max_items:
            deferred[candidate] = '本轮名额已满 ⇒ 暂缓'
            continue
        kept.append(candidate)
        kept_reason = _kept_reason(candidate, context)
        if kept_reason:
            kept_reasons[candidate] = kept_reason

    return StrategyDecision(
        kept=tuple(kept),
        kept_reasons=kept_reasons,
        yielded=yielded,
        order=tuple(ordered),
        deferred=deferred,
        scenario_code=(context.strategy.scenario_code if context.strategy is not None else ''),
    )


def _kept_reason(candidate: str, context: _ResolutionContext) -> str:
    """保留项的**依据**（回答「为什么它排前面 / 为什么它被保留」）。

    依据来源（按可信度）：

    1. **场景旋钮链** ⇒ 「场景 X 优先」+ 场景依据；
    2. **优先级表**里的字段依据；
    3. 场景存在但非优先项 ⇒ 「场景允许 ⇒ 保留」。

    Args:
        candidate: 候选字段名。
        context: 裁决上下文。

    Returns:
        str: 保留依据（空串 = 表里没写依据）。
    """
    strategy = context.strategy
    if strategy is not None:
        base = strategy.reason or f'场景「{strategy.scenario_code}」'
        if candidate in context.chain_rank:
            return f'{base} ⇒ 场景优先'
        if strategy.scenario_code:
            return f'{base} ⇒ 场景允许'
    return context.table.reason_of(candidate)


def priority_table_from_mapping(
    mapping: Mapping[str, int],
    reasons: Optional[Mapping[str, str]] = None,
    groups: Optional[Mapping[str, str]] = None,
) -> PriorityTable:
    """由「字段 → 优先级」的映射构造优先级表。

    供调用方从策略表 / 配置读出数据后便捷构造 —— 业务次序的**唯一来源**是数据，
    本模块不内置任何具体次序。

    Args:
        mapping: 字段 → 优先级数值（越小越优先）。
        reasons: 字段 → 依据说明。
        groups: 字段 → 业务分组。

    Returns:
        :class:`PriorityTable`。
    """
    entries = tuple(
        PriorityEntry(
            param_name=field_name,
            priority=priority,
            group=(groups or {}).get(field_name, ''),
            reason=(reasons or {}).get(field_name, ''),
        )
        for field_name, priority in mapping.items()
    )
    return PriorityTable.from_entries(entries)


# ===========================================================================
# 候选与方案：候选集、调整方案与裁决
# ===========================================================================


@dataclass(frozen=True)
class Candidates:
    """**候选集** —— 待裁决的算法建议（字段名 + 目标值）。

    **只保证结构完整**（有目标值、字段不重复），不做业务筛选 ——
    「本轮该不该调某个字段」由场景策略在裁决层判（白名单 / 禁入清单）。

    Attributes:
        names: 候选字段名（保持建议给出的原次序）；译不出的**表外字段**
            原样保留（算法层出口已译成业务字段名）。
        targets: 字段名 → 目标值。
    """

    names: Tuple[str, ...] = ()
    targets: Mapping[str, Any] = field(default_factory=dict)


def collect_candidates(
    recommendations: Sequence[Mapping[str, Any]],
) -> Candidates:
    """把算法建议整理成**候选集**（进第2层之前的准备）。

    整理只两件事：

    - **无目标值 ⇒ 剔掉** —— 没有目标值就不构成一个「调整动作」
      （经验推理只给方向、fuzzy 检查类提示都是这类）；
    - **同字段重复 ⇒ 以首次为准**。

    字段名**原样保留** —— 算法层出口已译成业务字段名；译不出的
    （**表外字段**：工艺参数记录表未定义的字段，如 ``IPOS``）同样是真实
    工艺量，只是没有对应列 ⇒ 进候选后由场景策略判让位（留痕），
    不在这里悄悄丢掉。

    「这个字段本机有没有值」不在这儿判：本层不读参数集。
    是工艺量、但本机没值（如 ``inj_t`` 为 null）的照样进候选、照样落地。

    Args:
        recommendations: 算法建议列表（``param`` + ``recommended_value``）。

    Returns:
        :class:`Candidates`。
    """
    names: List[str] = []
    targets: Dict[str, Any] = {}

    for rec in recommendations:
        if rec.get('recommended_value') is None:
            continue
        field_name = rec.get('param')
        if not isinstance(field_name, str) or not field_name:
            continue
        if field_name in targets:
            continue
        targets[field_name] = rec.get('recommended_value')
        names.append(field_name)

    return Candidates(names=tuple(names), targets=targets)


@dataclass(frozen=True)
class AdjustmentScheme:
    """**调整方案** —— 第2层的产出。

    本层只回答「调哪几个、谁让位、什么口径」，不碰参数、不求落地值；
    「改成多少」是第3层的事，它手上有旧值、能做物理换算。

    **契约边界**：本层只交**原始材料**（保留项的原始目标值 + 口径名），
    **不替第3层分流** —— 值要不要换算、口径怎么解算，由第3层按自己的判据决定。

    Attributes:
        selection: 裁决结果（谁保留 / 谁让位 / 谁暂缓 + 依据）。
        target_values: 保留项的**原始目标值**（字段名 → 算法给的目标值）——
            **未解析**：``MEL`` 这类派生量在这里仍是算法侧的「标」，
            换算成决策量归第3层。
        target_modes: **保留项的字段 → 口径名**（由命中的场景策略声明）——
            第3层按口径求解目标值。只带出保留项的口径，
            让位 / 暂缓项的口径没有落点。
        scenario_reason: **采纳依据**（命中场景策略的 :attr:`ScenarioStrategy.reason`）——
            这一轮命中了什么情形、因此按什么思路调；回答「**为什么选它**」。
        attribution: **4M 归因声明**（命中场景策略的
            :attr:`ScenarioStrategy.attribution`）—— 这一轮的根因域 +
            该不该调参 + 提示话术；回答「**这一轮该不该只调参**」。
            场景未声明归因 ⇒ ``None``。
        decision_notes: **落选说明**（**场景码 ⇒ 原因**）——
            命中条件但被守卫判为不适用的策略留下的痕迹，
            回答「**为什么没选那些**」。
            两者合成完整的**决策说明**，随载荷带给前端。
    """

    selection: StrategyDecision = field(default_factory=StrategyDecision)
    target_values: Mapping[str, Any] = field(default_factory=dict)
    target_modes: Mapping[str, str] = field(default_factory=dict)
    scenario_reason: str = ''
    decision_notes: Tuple[str, ...] = ()
    attribution: Optional[Attribution] = None

    @property
    def kept(self) -> Tuple[str, ...]:
        """保留项（字段名，按次序）。"""
        return self.selection.kept

    @property
    def yielded(self) -> Mapping[str, str]:
        """让位项 → 让位理由。"""
        return self.selection.yielded

    @property
    def deferred(self) -> Mapping[str, str]:
        """暂缓项 → 暂缓理由。"""
        return self.selection.deferred

    @property
    def reasons(self) -> Mapping[str, str]:
        """保留项的依据（为什么它排前面）。"""
        return self.selection.kept_reasons

    @property
    def order(self) -> Tuple[str, ...]:
        """全部候选的次序（含让位与暂缓项）。"""
        return self.selection.order

    @property
    def scenario_code(self) -> str:
        """命中的场景码（空 = 无场景）。"""
        return self.selection.scenario_code

    def to_trace(self) -> Dict[str, object]:
        """留痕载荷（写进调用方的诊断出口）。

        **全仓无调用方** —— 本方法预留给「思维链」那一步，详见 ``docs/adjustment-scheme-step3-questions.md``。
        """
        trace: Dict[str, object] = dict(self.selection.to_trace())
        trace['target_values'] = dict(self.target_values)
        trace['target_modes'] = dict(self.target_modes)
        trace['scenario_reason'] = self.scenario_reason
        trace['decision_notes'] = list(self.decision_notes)
        trace['attribution'] = self.attribution.to_dict() if self.attribution else None
        return trace


def _complete_candidate_params(
    candidate_params: Sequence[str],
    strategy: Optional[ScenarioStrategy],
) -> Tuple[str, ...]:
    """补全候选字段名：算法建议的候选（主体）+ **场景自带的候选**（只补缺）。

    场景候选**只补缺**（算法建议里没有的字段才加进来）⇒ 两者不是对等的两份，
    是「主体 + 兜底」。

    追加在后 —— 同一字段以算法建议为准（算法给了建议值就用算法的，
    算法没给才走场景声明的口径）。

    场景候选**不带建议值** ⇒ 不进 :attr:`AdjustmentScheme.target_values`
    ⇒ 目标值由第3层按口径解算。

    Args:
        candidate_params: 算法建议给出的候选字段名。
        strategy: 命中的场景策略（``None`` = 无场景）。

    Returns:
        Tuple[str, ...]: 补全后的候选字段名（算法建议在前，场景自带在后）。
    """
    params: List[str] = list(candidate_params)
    for name in (strategy.candidate_params if strategy is not None else ()):
        if name not in params:
            params.append(name)
    return tuple(params)


def _find_unlandable_params(
    fields: Optional[Mapping[str, Any]],
    candidate_params: Sequence[str],
    strategy: Optional[ScenarioStrategy],
) -> Mapping[str, str]:
    """找出本轮**落不了地**的候选 → 让位理由。

    两条通道：

    - 保压未开启 ⇒ 保压类候选落不了地（那套参数压根不存在）；
    - **表外字段**（工艺参数记录表未定义的字段）⇒ 参数表里没有落地位置。

    场景自带的候选豁免保压让位 —— 「本轮要把保压开起来」
    正是保压未开启时要解决的事。

    Args:
        fields: 本轮字段取值表。
        candidate_params: 本轮候选字段名（**已补全场景自带候选**）。
        strategy: 命中的场景策略（``None`` = 无场景）。

    Returns:
        Mapping[str, str]: 候选字段名 → 让位理由（无落不了地的候选 ⇒ 空映射）。
    """
    if not candidate_params:
        return {}
    exempt = strategy.candidate_params if strategy is not None else ()
    return {
        **holding_veto(fields, candidate_params, exempt_fields=exempt),
        **outside_field_veto(candidate_params),
    }


def judge_candidates(
    candidates: Candidates,
    fields: Optional[Mapping[str, Any]] = None,
    strategy: Optional[ScenarioStrategy] = None,
    satisfied: Sequence[str] = (),
    decision_notes: Tuple[str, ...] = (),
) -> AdjustmentScheme:
    """候选 + 字段取值 + 策略数据 ⇒ **调整方案**。

    流程：

    0. **展开组名**：场景里的**组名**（``inj_pres``）按**本轮可调段数**
       （设备能力 ∩ 本轮设定，见 :mod:`.segments`）展开成段位字段名 ——
       白名单 / 旋钮链 / 自带候选 / 口径映射都按展开后的名字裁决；
    1. **补全候选字段**：算法建议的候选（主体）+ **场景自带的候选**（只补缺）
       （:attr:`ScenarioStrategy.candidate_params`）⇒ 算法零产出时
       仍能有调机对象；
    2. **标出局**：算出两类**出局判据** —— **本轮落不了地**
       （保压未开启 / 表外字段）与**上轮试过没改善** ⇒ 给出让位理由；
    3. **裁决**：排序 + 逐候选判让位 ⇒ 决定「调哪几个、按什么次序、谁没轮上」；
    4. **带出原始目标值**：保留项的建议值**原样**转交（``MEL`` 这类派生量
       在这里仍是算法侧的「标」）⇒ **不解析、不分流**；
    5. **带出口径**：按命中场景的声明，带出**保留项**的字段 → 口径名
       （口径的**算式**在第3层，本层只声明用哪个）；
    6. **带出决策说明**：采纳依据取自命中场景的 ``reason``，
       落选说明由调用方传入（来自 :func:`decide_strategy` —— 本层
       看不到「没被选中的那些」）⇒ 合成「为什么选它」+「为什么没选那些」。

    **裁决口径**（按先后，位次不可调换）：

      1. **场景旋钮链**（:attr:`ScenarioStrategy.knob_chain`）里的候选排最前；
         同在链内按链上次序，再按字段级优先级数值（小的在前）；
      2. **禁入**（:attr:`ScenarioStrategy.blocked_params`，非空时才生效）：
         在禁入清单的候选**让位**，理由「全局禁入项 ⇒ 不参与调机」；
      3. **上轮证伪**（``YIELD_INEFFECTIVE`` 类，非空时才生效）：上一轮试过且没改善的
         候选**让位**（理由由本层现算）；
      4. **准入**（:attr:`ScenarioStrategy.allowed_params`，非空时才生效）：
         不在白名单的候选**让位**，理由「本场景不允许」；白名单按**旋钮类别**划定，
         本层**不核对候选的缺陷归属**；
      5. **落不了地**（``YIELD_UNLANDABLE`` 类，非空时才生效）：本轮注定不生效的候选
         **让位**（理由由本层现算）；
      5b. **已到顶**（``YIELD_SATURATED`` 类，旋钮链上的饱和判据判它本轮调不动）：
         **让位**（理由由本层现算）—— 排在准入之后 ⇒ 场景不允许它时
         留痕写「本场景不允许」；
      6. 落在 ``satisfied`` 里的候选**让位** —— 目标已达成，无需再调；
      7. **名额**（场景的 :attr:`ScenarioStrategy.max_items`）：保留项超出名额的部分**暂缓**；
      8. 让位与暂缓都是**显式决策并留痕**，不静默丢弃；
      9. 表中未列出的候选排在最后，但**不丢弃**；
      10. **保留项也留依据**（:attr:`StrategyDecision.kept_reasons`）。

    禁入排在准入之前：全局禁入项是**全局**理由，任何场景都不该动，比「本场景不允许」更强
    ⇒ 同时命中两者时，留痕写**全局禁入项**。

    六类让位 / 暂缓理由分开：全局禁入 / 上轮证伪 / 本场景不允许 / 目标已达成 /
    名额已满 / 本轮落不了地，两类**本层现算的出局判据**见 ``yield_criteria``。

    无场景 ⇒ 行为与「不接第2层」完全一致，表为空 ⇒ 全部候选保留、原序。

    本层不碰参数 —— 第2层只回答「调哪几个、谁让位、什么口径」；
    「改成多少」是第3层的事，**不需要现状参数集**。

    Args:
        candidates: 候选集（字段名 + 目标值）。
        fields: 本轮字段取值，本层只作裁决参照，不参与目标值求解。
        strategy: 命中的场景策略（``None`` = 无场景）。
        satisfied: 已达成目标的字段名（本模块不判定 ⇒ 由调用方传入）。
        decision_notes: **落选说明**（**场景码 ⇒ 原因**）—— 命中条件但被
            守卫判为不适用的策略留下的痕迹；与采纳依据合成**决策说明**。

    Returns:
        :class:`AdjustmentScheme` —— 调整方案（调哪些 + 原始目标值 + 口径
        + 谁让位 / 暂缓 + 依据 + 决策说明）。
    """
    # 场景里的**组名** → 本轮可调的段位字段名（设备能力 ∩ 本轮设定）
    # ⇒ 白名单 / 旋钮链 / 自带候选 / 口径映射按**本轮段数**展开后再裁决
    strategy = _expand_strategy(strategy, fields)

    # 补全候选字段名 ⇒ 算法建议的候选为主体，场景自带的候选只补缺、追加在后
    candidate_params = _complete_candidate_params(candidates.names, strategy)

    # 标出局 ⇒ 算出两类**出局判据** ⇒ 分类别给出去位理由
    # 类别：本轮落不了地 / 上轮试过没改善，都是出局，只是类别不同
    yield_criteria = {
        YIELD_UNLANDABLE: _find_unlandable_params(fields, candidate_params, strategy),
        YIELD_INEFFECTIVE: _find_ineffective_params(fields),
    }

    # 裁决上下文 ⇒ 把策略、判据与名额收成一份快照，供下面几个私有函数共用
    context = _build_resolution_context(strategy, satisfied, yield_criteria, fields)

    # 裁决 ⇒ 排序 + 逐候选判让位 ⇒ 定保留 / 让位 / 暂缓 / 次序
    selection = _resolve_candidates(
        _sort_candidate_params(candidate_params, context),
        context,
    )

    # 带出保留项的**原始**目标值与口径 —— 只转交，不组装、不分流
    # 「值要不要换算、口径怎么解算」是第3层的判据 ⇒ 本层不替它决定
    target_values: Dict[str, Any] = {}
    target_modes: Dict[str, str] = {}
    for name in selection.kept:
        if name in candidates.targets:
            target_values[name] = candidates.targets[name]
        mode = (strategy.target_modes or {}).get(name) if strategy is not None else None
        if mode:
            target_modes[name] = mode

    return AdjustmentScheme(
        selection=selection,
        target_values=target_values,
        target_modes=target_modes,
        # **决策说明** —— 「为什么选它」+「为什么没选那些」
        # 采纳依据取自命中场景的 reason；落选说明来自调用方（本层看不到没被选中的那些）
        scenario_reason=strategy.reason if strategy is not None else '',
        decision_notes=decision_notes,
        # **4M 归因** —— 场景级声明（有没有都如实带出）
        attribution=(strategy.attribution if strategy is not None else None),
    )


# ===========================================================================
# 业务规则：场景裁决规则 —— 场景清单是第 2 层的规则来源
# ===========================================================================
#
# 本文件是落地场景规则的唯一存放处：改一条经验 = 改这个文件。
#
# 一条 :class:`ScenarioStrategy` = **一套完整的经验组合** ⇒ 命中即整条采用，
# **不合并**多条，合并语义会随条数增加而含糊。
#
# - **命中顺序 = 优先级升序，取第一条命中** ⇒ 具体场景排前面、兜底场景排最后。
# - **条件按「本轮实际处理的缺陷」判定** —— service 预处理层已把 feedback **收敛**
#   成只剩本轮处理的那条，由决策层入口（:func:`build_adjustment_scheme`）
#   放进字段取值表的 ``defect_code`` ⇒ 值是**单值** ⇒ 条件用 ``in_set``。
#   档位与缺陷码同源，都出自选中的那一条 ⇒ ``defect_level`` 与它
#   **一一对应**，只有明确的缺陷才有对应的程度。
# - **名额（``max_items``）是场景级参数**，不是全局开关：
#   不写 = **1**，安全默认，与「一轮只指定一个调机对象」同向；
#   显式写 ``None`` = 不限，**需明写**。
# - **两类「不可调」不是一回事**：``allowed_params``（白名单）= **场景范围**
#   「这个场景该动哪些旋钮」，不写 = 不限制；``blocked_params``（禁入清单）= **全局禁入**
#   「任何场景都不该动的旋钮」，独立生效。
# - 条件可引用的字段名 = **字段取值表的键或路径**（如 ``defect_code`` /
#   ``observation.actual_product_weight``；由 :func:`collect_fields` 整理）
#   ⇒ **不写死在代码里**（引用了字段取值表里没有的路径 ⇒ 不命中，不静默通过）。
#
# **阶段表与场景规则各自按缺陷码展开** —— 阶段表在
# :mod:`process.services.optimize_chain.stage_table` 里，是业务概念模型；
# 本文件按缺陷码直接写场景条件，不读阶段表。
#
# **规则原料**（``U-07`` / ``SK-01`` / ``FL-06`` / ``BN-01`` …）见
# ``backend/process/references/04-defect-adjustment-rules.md``。


#: **禁入清单**（全局禁入项）—— 任何场景都不把它当调机对象。
GLOBAL_BLOCKED_PARAMS: Tuple[str, ...] = ()

#: 场景清单 —— 按**业务主题分组**书写；**命中顺序**由 ``priority`` 决定
#: （运行时排序 ⇒ **书写顺序 ≠ 命中顺序**）。
SCENARIO_STRATEGIES: Tuple[ScenarioStrategy, ...] = (
    # --- 合格态：产品已合格 ⇒ 省能耗 ---
    # 准入判据 = ``history.tuning_result``，合格与否**只由反馈说了算**，
    # 不看引擎有没有产出。
    # 候选由本场景**自带**（``candidate_params``），不依赖算法建议。
    # 合格与缺陷互斥 ⇒ 不会与缺陷场景抢；``priority`` 只影响同层排序。
    #
    # **调机对象 = 整体料筒温度（``BT``）** —— 教材 CY-01 / CY-02：
    # 「熔温偏高 ⇒ 降低料筒温度（``brl_temp_*``）」；CY-01 的依据是
    # 「熔化时加进去的每个 BTU 都要在冷却阶段取走」⇒ 熔温就是能耗的大头。
    # 口径 = **料筒温度组递减步进**：目标 = max(现值 − 步长, 材料推荐熔温,
    # 材料熔温下界) ⇒ 高于推荐熔温才降、降到推荐熔温为止（CY-02「与 setup
    # sheet 一致」）；材料熔温基准缺失 ⇒ 一个字段都不动。
    #
    # **不降注射压力** —— 峰值注射压力不是能耗大头（保压 / 冷却 / 熔体加热
    # 才是），且降峰值压力会拉长充填时间 ⇒ 周期↑（与省周期目标相反）。
    #
    # **只降不改** —— 合格态产品已打足 ⇒ 不碰充填相关旋钮。
    # 名额 1 —— 规则原料 U-01「一次只指定一个调机对象」。
    # **教材明写的副作用**：熔温↓ ⇒ 充填变难 ⇒ 可能短射 ⇒ 靠下一轮试模反馈
    # 发现（CY-02 前提「降熔温不影响质量时才做」）。
    # 省周期（冷却时间）另立场景
    # （``qualified_cycle_time``，口径 = 冷却时间递减步进）。
    ScenarioStrategy(
        scenario_code='qualified_efficiency',
        priority=5,
        conditions=(
            {'field': 'history.tuning_result', 'operator': 'exact', 'value': 'qualified'},
        ),
        allowed_params=('BT',),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs('BT'),
        max_items=1,
        candidate_params=('BT',),
        target_modes={'BT': BRT_GROUP_STEP_DOWN_MODE},
        reason=(
            '产品已合格 ⇒ 省能耗：按教材 CY-01 / CY-02 查熔温偏高 ⇒ '
            '按步长下调料筒温度（不低于材料推荐熔温；'
            '副作用：熔温↓ ⇒ 充填变难 ⇒ 可能短射 ⇒ 靠下一轮试模反馈确认）'
        ),
    ),

    # --- 合格态：周期超出目标 ⇒ 省周期 ---
    # 省周期的旋钮 = **冷却时间** —— 成型周期里唯一由**工艺参数**直接决定的量
    # （其余是机械动作时间，不在调机范围内）。
    # 触发 = 合格态 **且** 实测周期超出模具目标周期 **且** 有壁厚物理基准。
    # 「实测 > 目标」用**两个原料直接比较**（``value_field``）⇒ 实测与目标
    # **在求值这一刻才比**，不落字段取值表（同 ``filling_first`` 的重量判据）。
    # 口径 = 冷却时间递减步进：目标 = max(物理下界, 当前 × (1 − 步长)) ——
    # 物理下界 = 壁厚² × 材料系数（低于它就是顶出过早 ⇒ 变形）。
    # 【待补】顶出风险靠**下一轮试模反馈**发现；「降过头就回退」的机制**尚未落地**。
    ScenarioStrategy(
        scenario_code='qualified_cycle_time',
        priority=4,
        conditions=(
            {'field': 'history.tuning_result', 'operator': 'exact', 'value': 'qualified'},
            {'field': 'observation.cycle_time',
             'operator': 'gt',
             'value_field': 'mold.target_cycle_time'},
            {'field': 'mold.max_wall_thickness', 'operator': 'gt', 'value': 0},
        ),
        allowed_params=('cool_t',),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs('cool_t'),
        max_items=1,
        candidate_params=('cool_t',),
        target_modes={'cool_t': COOL_TIME_STEP_DOWN_MODE},
        reason='产品已合格但实测周期超出目标周期 ⇒ 省周期：下调冷却时间（不低于物理冷却下界）',
    ),
    # --- S1 打足：短射 + 重量不足 ⇒ 充填优先 ---
    # 条件顺序 = 求值顺序，短路 ⇒ 缺陷在前、重量在后 ⇒ 非短射轮次
    # 在第 1 个条件就不成立 ⇒ **根本不取重量**。
    # 「重量不足」用**两个原料直接比较**，实测 < 目标 ⇒ 差值只为这条判据服务
    # ⇒ **不落字段取值表**，落表就成了通用字段，会被别的场景误引用。
    # 缺重量数据 ⇒ 引用不到 ⇒ 不命中。
    # ``target_modes={'met_end_pos': 'fill_ratio'}`` ⇒ 胶量端走
    # **充填量比例**口径解算行程，不是 MEL 增量。
    # 口径按字段声明 —— 别的字段没声明 ⇒ 按规则增量。
    # 规则原料 U-07：充填量有两个旋钮、有先后，先胶量端、MEL 偏大后才轮到
    # VPTL ⇒ 白名单留胶量端两个旋钮；其余旋钮**让位**而不是「暂缓」，
    # 含义是这个场景不管它们。
    # **充填速度也在白名单内**：胶量端与转位都调过仍短射时，提速是充填阶段的
    # 直接抓手（打足阶段不靠熔体侧间接旋钮）。排**第三** —— 先补料、再提速。
    ScenarioStrategy(
        scenario_code='filling_first',
        priority=10,
        conditions=(
            {'field': 'defect_code', 'operator': 'in_set', 'value': ('SHORTSHOT',)},
            {'field': 'observation.actual_product_weight',
             'operator': 'lt',
             'value_field': 'mold.total_product_weight'},
        ),
        allowed_params=('met_end_pos', 'vps_pos', 'inj_spd', 'inj_pres'),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        # 首选 MEL，充填量第一旋钮；VPTL 次之；充填速度第三；
        # **注射压力排末位** —— 规则原料 SS-05「充填时间已达标仍短射
        # ⇒ 查压力受限 ⇒ inj_pres_1」：胶量端与充填速度都动过仍短射时，
        # 压力受限才是下一抓手 ⇒ 排链末，前面的旋钮都不可调时才轮到它。
        knob_chain=_knobs('met_end_pos', 'vps_pos', 'inj_spd', 'inj_pres'),
        max_items=1,                          # 一轮只指定一个调机对象
        target_modes={'met_end_pos': FILL_RATIO_MODE},
        reason='充填量不足 ⇒ 充填优先，并按重量比例重算行程（仍短射则查压力受限）',
    ),
    # --- S1 打足（缺重量口径）：短射 ⇒ 充填量优先 ---
    # 缺实测重量 ⇒ 本条接管：``filling_first`` 命中依赖「实测重量 < 目标重量」
    # 缺实测重量 ⇒ 引用不到 ⇒ 不命中 ⇒ 短射轮次会落进**兜底场景**，
    # 而兜底**没有旋钮链** ⇒ 次序完全继承 L1 的输出序，即规则库遍历序
    # ⇒ 料筒温度等**间接旋钮**可能排到首位而上位。
    # 本条**不依赖重量数据**，也**不依赖阶段表** —— 条件直接写缺陷码，
    # 「短射」⇒ 充填量优先 ⇒ 条件只一条。
    # priority=15 ⇒ 排在 ``filling_first``(10) 之后 ⇒
    # **有重量数据时仍走 ``filling_first``**，按重量比例解算行程，
    # 本条只在「拿不到重量口径」时接管 ⇒ 两个场景互不覆盖。
    # 规则原料 U-07「先胶量端」⇒ 白名单顺序 = 调整次序：
    # 胶量端（熔胶终止位置 / VP 切换位置）→ 充填速度 → 保压组 → 熔体侧 → 料筒温度组。
    # **料筒温度组排末位**，熔体黏度的间接影响，打足阶段不是主旋钮。
    # 白名单**含 ``inj_t``**：它受 G3 让位关系约束（改注射时间要让位给
    # 注射速度）⇒ 留在白名单内，让位理由才不会被「本场景不允许」掩盖。
    # 让位关系**只在位置转保压下成立** —— 时间转保压时 ``inj_t`` 是控制量
    # ⇒ 不让位。
    ScenarioStrategy(
        scenario_code='filling_stage_first',
        priority=15,
        conditions=(
            {'field': 'defect_code', 'operator': 'in_set', 'value': ('SHORTSHOT',)},
        ),
        allowed_params=(
            # --- 胶量端（充填量端，主旋钮）---
            'met_end_pos',        # 熔胶终止位置（MEL）
            'vps_pos',            # VP 切换位置（VPTL）
            # --- 充填速度（胶量端之后：先补料、再提速）---
            # G3 让位方向：注射时间让位给注射速度 ⇒ 速度在旋钮链里排在时间之前。
            'inj_spd',
            # --- 注射时间（受 G3 让位规则约束，保留在白名单内）---
            'inj_t',
            # **注射压力**：规则库在短射类里会产出**按段**的注射压力
            # ⇒ 不放进白名单会有「本场景无输出」风险，
            # 白名单写窄 ⇒ 候选全部让位 ⇒ 这一轮什么都不落地。
            # 但**不进旋钮链** ⇒ 排在旋钮链之后 ⇒ 胶量端/保压/熔体侧
            # 都不可调时才轮得到它。
            'inj_pres',
            # --- 保压组 ---
            'hold_pres',          # 保压压力（按段）
            'hold_spd',           # 保压速度（按段）
            'hold_t',             # 保压时间（按段）
            # --- 熔体侧 ---
            'met_back_pres',      # 背压（按段）
            'met_rot_spd',        # 螺杆转速（按段）
            'pst_met_decomp_dist',  # 熔胶后松退距离
            # --- 料筒温度组（末位：熔体黏度的间接影响）---
            # **整体料筒温度**（``BT``）—— 规则库的**补充字段**（工艺参数表
            # 没有这一列），短射类的熔温结论恰好落在它上面
            # （``BT_low → BT_add``）⇒ 白名单不写它 ⇒ 那批规则恒被挡。
            # 落地靠第3层的 ``brl_temp_group`` 口径**展开到各段**
            # （各段同量增减 ⇒ 段间递进差值保持不变）。
            'BT',
            'brl_temp',
            'noz_temp',
        ),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        # 旋钮链与白名单同序 ⇒ **白名单成员的先后即调整次序**
        # 裁决的排序键：旋钮链 → 字段级优先级 → 原序。
        knob_chain=_knobs(
            'met_end_pos', 'vps_pos',
            'inj_spd',
            'inj_t',
            'hold_pres', 'hold_spd', 'hold_t',
            'met_back_pres', 'met_rot_spd', 'pst_met_decomp_dist',
            'BT', 'brl_temp',
            'noz_temp',
        ),
        max_items=1,             # 一轮只指定一个调机对象
        # 整体料筒温度走**料筒温度组口径**（否则第3层按「现值 + 增量」去写
        # 一个工艺参数表里根本没有的列 ⇒ 静默丢失）。
        target_modes={'BT': BRT_GROUP_MODE},
        # 本条**不依赖重量数据**，``filling_first`` 要「实测 < 目标」、
        # 缺重量不命中 ⇒ 短射但拿不到重量口径的轮次落在这里。
        reason='打足阶段（短射）⇒ 充填量优先：胶量端 → 充填速度 → 保压 → 熔体侧 → 料筒温度',
    ),
    # --- S1 充填量（过冲侧）：飞边 ⇒ 降二段压力 / 减胶量 ---
    # **规则原料 FL-01**（降二段压力）/ **FL-02**（减胶量，充填比例 ≤ 98%）
    # / **FL-03**（充填量正常 ⇒ 查速度→压力切换过冲 ``vps_*``）
    # / **FL-04**（熔温偏高 ⇒ 降料筒温度）；目标值待校准（FL-02 的 98% 上限）。
    # 旋钮链 = 教材 §7.2 的飞边动作顺序：
    # **二段压力 → 胶量端（≤98%）→ 切换过冲 → 熔温**；
    # 注射压力排末位（规则库 ``IP0_high ⇒ reduce``：压峰值 ⇒ 压型腔压力尖峰）。
    # 飞边**可能是模具问题而不是工艺问题**，规则原料 FL-06：
    # 不带二段的充填件本身就飞边 ⇒ 判为模具问题，**不属工艺**。
    # ⇒ 本场景的前提应是「已排除模具问题」，但**该判据目前系统里没有信号**，
    # 【待补】需「不带二段的充填件」测试结果 ⇒ 只能写进 ``reason`` 进留痕，
    # **不写成条件**，写了就等于该场景永不命中。
    ScenarioStrategy(
        scenario_code='flash_first',
        priority=30,
        conditions=(
            {'field': 'defect_code', 'operator': 'in_set', 'value': ('FLASH',)},
        ),
        allowed_params=(
            'hold_pres',       # 二段压力（FL-01：降压 ⇒ 型腔压力↓）
            'met_end_pos',     # 胶量端（FL-02：充填比例 ≤ 98%）
            'vps_pos',         # 切换过冲（FL-03：``vps_*`` 速度→压力切换响应）
            'BT',              # 熔温（FL-04：熔温偏高 ⇒ 降料筒温度）
            'inj_pres',        # 峰值注射压力（规则库 IP0_high ⇒ reduce）
        ),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'hold_pres', 'met_end_pos', 'vps_pos', 'BT', 'inj_pres',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '飞边 ⇒ 型腔压力过高 ⇒ 按序调：降二段压力 → 减胶量（充填 ≤ 98%）'
            '→ 查切换过冲 → 降熔温 → 降峰值注射压力'
            '（若不带二段的充填件本身就飞边 ⇒ 属模具问题，应先修模）'
        ),
    ),
    # --- S2 补缩（保压未开启）：缩水类 ⇒ 先把保压开起来 ---
    # **规则原料 SK-01 / SK-02 的前置分支** —— 「系统推荐工艺」这条路，
    # 初始化时默认不带保压 ⇒ 缩水时**保压根不存在**，调不动 ⇒
    # 本场景负责把保压时间补出来。
    # **守卫**（``guards.holding_enable_applicable``）：保压已经开着 ⇒ 本场景不适用
    # ⇒ 落到 ``shrinking_first``，那条路径是「调已存在的保压」；
    # 本轮**算不出保压时间计划** ⇒ 同样不适用，没有目标值 ⇒ 无从落地。
    # **只写保压时间**（``hold_t_1``）—— 保压压力 / 速度初始化时已照常推导，
    # 库里现成不动。
    # **目标值来源** = ``holding_enable`` 口径 —— 目标值由第3层按 expert
    # 规则库**重新推理**的保压基线给出，不是现值 + 增量，保压没有现值。
    # **优先级 22**，排在 ``shrinking_first``(20) 之后 —— 两条路径**互斥**，
    # 一条要保压未开启、一条要保压已开启 ⇒ 顺序不影响命中结果；
    # 排在后面 ⇒ 「保压已开启」那轮不留多余的守卫拦下记录。
    ScenarioStrategy(
        scenario_code='holding_enable_first',
        priority=22,
        conditions=(
            {
                'field': 'defect_code',
                'operator': 'in_set',
                'value': ('SHRINKAGE', 'UNDERSIZE'),
            },
        ),
        guard=holding_enable_applicable,
        allowed_params=('hold_t',),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs('hold_t'),
        max_items=1,
        candidate_params=('hold_t',),
        target_modes={'hold_t': HOLDING_ENABLE_MODE},
        reason='缩水类且保压未开启 ⇒ 先把保压时间补出来（目标值 = 重新推理的保压基线）',
    ),
    # --- S2 翘曲：冷却收缩不均 ⇒ 翘曲单独成场景 ---
    # **翘曲与缩水不是一回事**：缩水的主抓手是**充填量**（把型腔充满），
    # 翘曲的主抓手是**均匀冷却**（冷却不均 ⇒ 收缩不均 ⇒ 翘）。
    # 原先两者共用 ``shrinking_first``（链首 = 二段压力）⇒ 翘曲轮次
    # 永远先调保压，冷却时间排在链外 ⇒ 规则库翘曲类的 ``CT`` 结论
    # （加冷却时间，9 条）恒被挡。
    # 本场景**不挂「保压未开启」守卫** —— 保压没开时保压类候选由
    # ``guards.holding_veto`` 自动让位（落不了地），冷却 / 熔温仍可调。
    ScenarioStrategy(
        scenario_code='warping_first',
        priority=19,
        conditions=(
            {
                'field': 'defect_code',
                'operator': 'in_set',
                'value': ('WARPING',),
            },
        ),
        allowed_params=(
            'cool_t',          # 冷却时间（均匀冷却 ⇒ 翘曲的主抓手）
            'hold_pres',       # 二段压力（降保压 ⇒ 减内应力）
            'hold_t',          # 二段时间
            'vps_pos',         # 胶量端（转位 ⇒ 充满型腔）
            'BT',              # 整体料筒温度（补充字段 ⇒ 第3层展开到各段）
            'brl_temp',        # 分段料筒温度
            'inj_spd',         # 充填速度
        ),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'cool_t', 'hold_pres', 'hold_t',
            'vps_pos', 'BT', 'brl_temp',
            'inj_spd',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '翘曲 ⇒ 冷却收缩不均：先加冷却时间（均匀冷却），'
            '再降保压压力与保压时间（减内应力），后动胶量端与熔温'
        ),
        attribution=Attribution(
            domain=ROOT_CAUSE_MOLD,
            tunable=True,
            remedy=(
                '翘曲的根因是模具冷却不均与锁模 / 顶出受力 '
                '⇒ 应先查冷却水路与模具结构；参数侧只是缓解'
            ),
            note='冷却时间是唯一「全加」项',
        ),
    ),
    # --- S2 补缩：缩水 / 尺寸类 ⇒ 充填量 → 二段压力 → 二段时间 → 冷却 → 熔温 → 充填速度 ---
    # **规则原料 SK-01 / SK-02** + 教材 §7.2 的缩水动作顺序：
    # 充填量 → 二段压力 → 二段时间（浇口封冻）→ 模温 → 熔温 → 充填速度。
    # 原白名单只有二段压力 + 二段时间 ⇒ 充填量（``vps_pos``）、
    # 冷却时间（``cool_t``）、熔温（``BT``）、充填速度（``inj_spd``）
    # 全部被挡，缩水轮次只剩保压组可调。
    # **胶量端（``met_end_pos``）补进链首** —— 规则原料 U-07「充填量两个旋钮、
    # 有先后：先胶量端、MEL 偏大后才轮到转位」；教材 §7.2 的缩水动作顺序
    # 第一顺位也是「充填量」；02 号资料更直说「短射是充填不足，缩痕是
    # 充填不足**加**保压不足 ⇒ 顺序天然是先充填、后保压」。
    # 链首补胶量端**不改变**「胶量端到顶后才轮到转位」的退阶次序 ——
    # 胶量端与转位各自只在规则库判它偏小时才成为候选。
    # **模温在系统里没有对应参数**（``MT`` 是表外字段）⇒ 用**冷却时间**
    # 近似（延长冷却 ⇒ 收缩更完全 ⇒ 尺寸更稳）。
    # **守卫**：保压没开就无从调起 ⇒ 判据见 ``guards.holding_disabled``。
    ScenarioStrategy(
        scenario_code='shrinking_first',
        priority=20,
        conditions=(
            {
                'field': 'defect_code',
                'operator': 'in_set',
                # **翘曲已拆出**（``warping_first``）—— 翘曲的主抓手是冷却，
                # 与补缩不是同一路。
                'value': ('SHRINKAGE', 'UNDERSIZE', 'OVERSIZE'),
            },
        ),
        guard=holding_disabled,
        allowed_params=(
            'met_end_pos',   # 胶量端（充填量第一旋钮：U-07「先胶量、后转位」）
            'vps_pos',       # 转位（充填量第二旋钮：胶量端到头后才轮到）
            'hold_pres',     # 保压压力（按段）
            'hold_t',        # 保压时间（按段；锚点是浇口封冻）
            'cool_t',        # 冷却时间（模温的替代抓手）
            'BT',            # 整体料筒温度（补充字段 ⇒ 第3层展开到各段）
            'inj_spd',       # 充填速度（按段）
        ),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'met_end_pos', 'vps_pos', 'hold_pres', 'hold_t',
            'cool_t', 'BT',
            'inj_spd',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '按补缩顺序调：充填量（先胶量端、后转位）→ 保压压力与保压时间'
            '（保压时间锚点是浇口封冻）→ 冷却时间 → 熔温 → 充填速度'
        ),
    ),
    # --- S3 外观：烧焦 ⇒ 熔体侧（熔温 / 背压 / 松退 / 充填速度）---
    # **规则原料 BN-01** 要求「先提示修模/清模，不要先给参数建议」——
    # **提示通道尚未具备**（【待补】需 4M 归因字段）⇒ 本条只给参数侧。
    # **规则原料 BN-02**（降一段充填速度 ``inj_spd_1``）已**接进白名单**，
    # 但按教材 §7.2 排在**末位** —— 降速是对周期的妥协，
    # 且会带来光泽不均 / 缩痕 / 短射的副作用。
    # **整体料筒温度**（``BT``）—— 规则库的**补充字段**（工艺参数表没有这一列），
    # 结论指向整条料筒 ⇒ 落地由第3层按 ``brl_temp_group`` 口径**展开到各段**
    # （各段同量增减 ⇒ 段间递进差值保持不变）。
    # 旋钮链 = 教材 §7.2 的烧焦动作顺序：
    # 清模/排气（提示）→ **熔温 → 背压 → 螺杆转速 → 松退 → 充填速度**；
    # 螺杆转速插在背压与松退之间 —— BN-03 把「背压 + 螺杆转速」并列为
    # 熔温侧的同源项（剪切是熔化能量主要来源）⇒ 不改变 §7.2 的相对次序。
    # 烧焦**首要根因是模具排气不良**，规则原料 BN-01；
    # 调参 = 绕过根因 ⇒ 「已排气处理」本应是前提，但**没有信号**，
    # 【待补】⇒ 只能写进 ``reason`` 进留痕。
    ScenarioStrategy(
        scenario_code='burn_first',
        priority=40,
        conditions=(
            {'field': 'defect_code', 'operator': 'in_set', 'value': ('BURN',)},
        ),
        allowed_params=(
            # 整体料筒温度（补充字段 ⇒ 第3层展开到各段）
            'BT',
            'met_back_pres',       # 背压（BN-04：背压偏高 ⇒ 降背压）
            'met_rot_spd',         # 螺杆转速（BN-03：剪切是熔化能量主要来源）
            'pst_met_decomp_dist', # 熔胶后松退（BN-05：松退过大 ⇒ 降松退）
            'inj_spd',             # 一段充填速度（BN-02：降速 —— **末位，有副作用**）
            'inj_pres',            # 峰值注射压力（规则库 IP0_high ⇒ reduce）
            'inj_t',               # 注射时间
            'hold_pres',           # 二段压力
            'hold_spd',            # 保压速度
        ),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'BT', 'met_back_pres', 'met_rot_spd',
            'pst_met_decomp_dist', 'inj_spd',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '烧焦 ⇒ 先压熔温（整体料筒温度，展开到各段）'
            '，再熔体侧排查：背压 / 熔胶后松退 / 螺杆转速'
            '（首要根因是排气不良 ⇒ 应先修模/清模，不要先给参数建议）'
        ),
    ),
    # --- S3 外观：气纹 ⇒ 查背压 ---
    # 气纹形态 = 「查背压」⇒ 优先项取 ``met_back_pres_1``。
    # 规则库里气纹类主要输出参数之一是背压（``MBP0``）。
    # 白名单含背压 + 保压压力 + 保压时间，只留背压一个时，
    # 若本轮规则只推了其它旋钮，会出现「本场景无输出」。
    # **白名单补齐规则库气纹类的其余后件**（充填速度 / 注射压力 /
    # 注射时间 / 螺杆转速 / 熔温 / 喷嘴温度）—— 原来它们恒被挡
    # ⇒ 气纹轮次只剩背压 / 保压两项可调。
    ScenarioStrategy(
        scenario_code='gasveins_first',
        priority=50,
        conditions=(
            {'field': 'defect_code', 'operator': 'in_set', 'value': ('GASVEINS',)},
        ),
        allowed_params=(
            'met_back_pres',   # 背压（气纹形态 = 查背压：加背压 ⇒ 塑化密实、含气少）
            'BT',              # 熔温（规则库 BT_high ⇒ reduce；补充字段 ⇒ 展开到各段）
            'inj_spd',         # 充填速度（降速 ⇒ 少卷气）
            'inj_pres',        # 注射压力（加压 ⇒ 压实排气）
            'hold_pres',       # 二段压力
            'hold_t',          # 二段时间
            'met_rot_spd',     # 螺杆转速（降剪切热）
            'inj_t',           # 注射时间
            'noz_temp',        # 喷嘴温度
        ),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'met_back_pres', 'BT', 'inj_spd', 'inj_pres',
            'hold_pres', 'hold_t', 'met_rot_spd', 'inj_t', 'noz_temp',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '气纹 ⇒ 塑料含气 / 排气不足：先查背压（塑化密实 ⇒ 含气少），'
            '再动熔温与充填速度（降速少卷气），最后压注射压力与保压'
        ),
        attribution=Attribution(
            domain=ROOT_CAUSE_MATERIAL,
            tunable=True,
            remedy=(
                '气纹的根因是材料含水 / 挥发分与排气不足 '
                '⇒ 应先查材料干燥与排气槽；参数侧只是缓解'
            ),
            note='背压排首位（塑化质量 ⇒ 排气）',
        ),
    ),
    # --- S3 外观：外观类缺陷码 ---
    # **外观缺陷码那一批**（水波纹 / 顶白 / 熔接痕 …）原来全落
    # 兜底场景（白名单未写 = 不限制）⇒ 次序完全继承 L1 输出序
    # ⇒ 外观规则被原样放行。
    # **旋钮链 = 调机次序**；白名单不写 ⇒ **准入范围由链派生**
    # ⇒ 规则产出不再被「本场景不允许」挡掉；
    # **归因**把「根因在模 / 料上」从 ``reason`` 自由文本里提出来。
    #
    # **链的字段集合 = 规则库的后件字段**（表外字段不入链 ——
    # 它们没有参数列，落地不了；``BT`` 是**补充字段**，靠 ``brl_temp_group``
    # 口径展开到各段）。**次序按机理排**（主旋钮在前、间接旋钮在后）。
    # --- 熔接痕 —— 两股料流汇合不良 ---
    ScenarioStrategy(
        scenario_code='weldline_first',
        priority=60,
        conditions=({
            'field': 'defect_code', 'operator': 'in_set', 'value': ('WELDLINE',),
        },),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'inj_spd', 'inj_pres',
            'hold_pres', 'hold_t', 'hold_spd',
            'inj_t', 'BT', 'brl_temp', 'met_back_pres',
            'noz_temp',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '熔接痕 ⇒ 两股料流汇合不良：先提高充填能力（速度 / 压力），'
            '再补保压，最后动熔体侧与熔温'
        ),
        attribution=Attribution(
            domain=ROOT_CAUSE_MOLD,
            tunable=True,
            remedy=(
                '熔接痕的根因是浇口位置与排气设计（两股料流汇合不良）'
                '⇒ 应先查浇口与排气槽；参数侧只能缓解'
            ),
            note='产出落在充填能力与保压侧',
        ),
    ),
    # --- 困气 —— 气体排不出去 ---
    ScenarioStrategy(
        scenario_code='airtrap_first',
        priority=61,
        conditions=({
            'field': 'defect_code', 'operator': 'in_set', 'value': ('AIRTRAP',),
        },),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'inj_spd', 'met_rot_spd', 'hold_spd',
            'inj_t', 'inj_pres', 'BT', 'pst_met_decomp_dist',
            'hold_pres', 'met_back_pres',
            'inj_pos',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '困气 ⇒ 气体排不出去：先降充填速度与剪切（让气体有路走），'
            '再降熔温 / 注射压力，背压最后动'
        ),
        attribution=Attribution(
            domain=ROOT_CAUSE_MOLD,
            tunable=True,
            remedy=(
                '困气的根因是排气不足或浇口位置 ⇒ 应先查排气槽与浇口；'
                '降速只是缓解'
            ),
            note='产出以「降」为主（降速 / 降剪切）',
        ),
    ),
    # --- 顶白 —— 表面析气 / 银丝 ---
    ScenarioStrategy(
        scenario_code='topwhite_first',
        priority=62,
        conditions=({
            'field': 'defect_code', 'operator': 'in_set', 'value': ('TOPWHITE',),
        },),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'hold_t', 'inj_pres', 'met_back_pres', 'cool_t',
            'vps_pos', 'inj_spd', 'BT', 'hold_pres',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '顶白 / 银丝 ⇒ 表面析气：先加保压（压实排气），再压注射压力与背压，'
            '加冷却时间，最后动胶量端与熔温'
        ),
        attribution=Attribution(
            domain=ROOT_CAUSE_MATERIAL,
            tunable=True,
            remedy=(
                '顶白 / 银丝多来自材料含水与挥发分 ⇒ 应先查材料批次与干燥；'
                '参数侧只是缓解'
            ),
            note='冷却时间是唯一「全加」项',
        ),
    ),
    # --- 料流痕 —— 熔体流动不平顺 ---
    ScenarioStrategy(
        scenario_code='materialflower_first',
        priority=63,
        conditions=({
            'field': 'defect_code', 'operator': 'in_set', 'value': ('MATERIALFLOWER',),
        },),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'inj_spd', 'met_rot_spd', 'met_back_pres', 'inj_pres',
            'pst_met_decomp_dist', 'cool_t', 'BT', 'hold_pres',
            'noz_temp',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '料流痕 ⇒ 熔体流动不平顺：先降充填速度与螺杆转速（降剪切），'
            '再降背压与注射压力，最后动冷却与熔温'
        ),
        attribution=Attribution(
            domain=ROOT_CAUSE_MOLD,
            tunable=True,
            remedy=(
                '料流痕的根因是流道 / 浇口过渡与熔体温度均匀性 '
                '⇒ 应先查模具流道'
            ),
            note='充填速度是唯一「全减」项',
        ),
    ),
    # --- 硬模 —— 冷却不足 ---
    ScenarioStrategy(
        scenario_code='harddemolding_first',
        priority=64,
        conditions=({
            'field': 'defect_code', 'operator': 'in_set', 'value': ('HARDDEMOLDING',),
        },),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'cool_t', 'hold_t', 'inj_pres', 'met_back_pres',
            'vps_pos', 'inj_spd', 'BT', 'hold_pres',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '硬模 / 过早取出 ⇒ 冷却不足：先加冷却时间，再补保压与降注射压力，'
            '最后动胶量端与熔温'
        ),
        attribution=Attribution(
            domain=ROOT_CAUSE_MOLD,
            tunable=True,
            remedy=(
                '硬模 / 过早取出的根因是模具冷却能力不足 '
                '⇒ 应先查冷却水路与模温；参数侧只能延长冷却时间'
            ),
            note='冷却时间以「加」为主',
        ),
    ),
    # --- 色差 —— 剪切热 / 温度不均 ---
    ScenarioStrategy(
        scenario_code='aberration_first',
        priority=65,
        conditions=({
            'field': 'defect_code', 'operator': 'in_set', 'value': ('ABERRATION',),
        },),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'met_rot_spd', 'cool_t', 'met_back_pres',
            'inj_spd', 'inj_pres', 'BT', 'noz_temp',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '色差 / 外观异常 ⇒ 剪切热与温度不均：先降螺杆转速与冷却时间，'
            '再降背压与充填速度，最后动熔温'
        ),
        attribution=Attribution(
            domain=ROOT_CAUSE_MATERIAL,
            tunable=True,
            remedy=(
                '色差多来自混料与着色剂分散 ⇒ 应先查材料与料斗清洁'
            ),
            note='螺杆转速与冷却时间是「全减」项',
        ),
    ),
    # --- 水波纹 —— 冷却收缩不均 ---
    ScenarioStrategy(
        scenario_code='waterripple_first',
        priority=66,
        conditions=({
            'field': 'defect_code', 'operator': 'in_set', 'value': ('WATERRIPPLE',),
        },),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs(
            'inj_spd', 'met_rot_spd', 'BT',
            'hold_t', 'inj_t', 'pst_met_decomp_dist',
            'met_back_pres', 'hold_pres', 'inj_pres',
        ),
        max_items=1,
        target_modes={'BT': BRT_GROUP_MODE},
        reason=(
            '水波纹 ⇒ 冷却收缩不均：先降充填速度与螺杆转速，'
            '再压熔温统一，补保压与背压'
        ),
        attribution=Attribution(
            domain=ROOT_CAUSE_MOLD,
            tunable=True,
            remedy=(
                '水波纹的根因是冷却不均与型腔布局 ⇒ 应先查冷却均匀性；'
                '参数侧只是缓解'
            ),
            note='产出分散在充填 / 保压 / 熔体侧',
        ),
    ),
    # --- 浇口痕 —— 浇口处应力 ---
    ScenarioStrategy(
        scenario_code='gatemark_first',
        priority=67,
        conditions=({
            'field': 'defect_code', 'operator': 'in_set', 'value': ('GATEMARK',),
        },),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs('inj_pres', 'met_back_pres', 'inj_spd'),
        max_items=1,
        reason='浇口痕 ⇒ 浇口处应力：先加注射压力与背压，最后提充填速度',
        attribution=Attribution(
            domain=ROOT_CAUSE_MOLD,
            tunable=True,
            remedy=(
                '浇口痕的根因是浇口尺寸与冷料井 ⇒ 应先查浇口'
            ),
            note='另有表外结论（残留量 / 模温）落不了地',
        ),
    ),
    # --- 阴影 —— 流道与排气不均 ---
    ScenarioStrategy(
        scenario_code='shading_first',
        priority=68,
        conditions=({
            'field': 'defect_code', 'operator': 'in_set', 'value': ('SHADING',),
        },),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        knob_chain=_knobs('inj_pres', 'met_back_pres', 'inj_spd'),
        max_items=1,
        reason=(
            '阴影 / 色差 ⇒ 流道与排气不均：先加注射压力与背压，'
            '再提充填速度'
        ),
        attribution=Attribution(
            domain=ROOT_CAUSE_MOLD,
            tunable=True,
            remedy='阴影的根因是流道平衡与排气 ⇒ 应先查流道平衡',
            note='产出与浇口痕几乎一致',
        ),
    ),
    # --- 兜底：缺省一轮只指定一个调机对象 ---
    # ``conditions=()`` ⇒ **恒命中**，空条件 = 无条件成立 ⇒ 没命中任何
    # 具体场景时的缺省行为；``priority`` 排最后 ⇒ 具体场景永远优先。
    # 兜底恒命中 ⇒ **场景永不为 None** ⇒ 留痕里永远有「这一轮按什么场景裁决」。
    # **白名单留空**，不限制 ⇒ 兜底不窄化；全局禁入项由禁入清单挡住。
    # **表外字段**（工艺参数记录表未定义的字段）由 ``yield_criteria`` 的 ``YIELD_UNLANDABLE`` 类挡
    # （``outside_field_veto``）⇒ 白名单留空也不会漏到落地。
    ScenarioStrategy(
        scenario_code='default_one_adjust',
        priority=100,
        conditions=(),
        blocked_params=GLOBAL_BLOCKED_PARAMS,
        max_items=1,
        reason='缺省一轮只指定一个调机对象',
    ),
)


def sorted_scenario_strategies() -> Tuple[ScenarioStrategy, ...]:
    """场景清单按**命中顺序**排好（``priority`` 升序 ⇒ 命中判定从靠前的开始）。

    排序键两个：**主键** ``priority``（小的先命中）、**并列时**按
    ``scenario_code`` 排（顺序确定，不看书写顺序）。

    清单本身按**业务主题分组**书写 ⇒ **书写顺序 ≠ 命中顺序**。
    """
    return tuple(sorted(
        SCENARIO_STRATEGIES,
        key=lambda item: (item.priority, item.scenario_code),
    ))


# ===========================================================================
# 第2层的入口：把算法建议收敛成调整方案
# ===========================================================================
#
# 拆成五个依次完成的步骤：
#
# 1. **取字段取值**：从反馈与模具上下文里整理出本层判定要用的
#    **已定结论**平铺，**没拆封的上下文**按容器保留一层；
#    反馈须含 ``defect_selection`` 留痕，缺失直接报错。
# 2. **匹配场景**：按条件命中第一条场景，取值发生在这一步；
# 3. **收集候选**：只去无目标值与重复项，业务筛选留给裁决层；
# 4. **裁决**：合候选 → 定保留 / 让位 / 暂缓 / 次序 → 带出目标值与口径；
# 5. **回填裁决状态**：把裁决状态回填到每条建议，前端展示与落库同源。
#
# 整理层只交字段取值，不顺带派生 —— 派生量一律不进表。
#
# 实测观测、模具上下文原样交出，取哪几个由条件决定；
# 取不到的键**根本不存在**，条件引用不到 ⇒ 不命中，不臆造。
#
# 本层不碰参数 —— 「改成多少」是第3层的事，它手上有旧值。
#
# 重量与第3层同源 —— 判据层现取 ``observation`` / ``mold`` 里的两个
# 重量；第3层解算行程目标走底座 :func:`anchors.read_weights`。


def collect_fields(ctx: AdjustmentContext) -> Dict[str, Any]:
    """整理本层判定输入：已定的结论平铺，未拆封的上下文原样交出。

    **取不到的键根本不存在** ⇒ 条件引用不到 ⇒ 不命中，不臆造。

    Args:
        ctx: 裁决输入上下文（原料载体，见
            :class:`process.services.optimize_chain.context.AdjustmentContext`）。

    Returns:
        dict: 字段取值表 —— ``defect_code`` / ``defect_level`` /
        ``defect_position`` 为已定结论，``observation`` / ``mold`` /
        ``machine`` / ``current`` / ``holding`` / ``history`` 为原样交出的上下文。
    """
    feedback = ctx.feedback
    fields: Dict[str, Any] = {
        'observation': {},
        'mold': dict(ctx.mold_info or {}),
        'machine': dict(ctx.machine_info or {}),
        'current': dict(ctx.current_params or {}),
        'holding': dict(ctx.holding_plan or {}),
        'history': {},
    }

    # 放本轮处理的缺陷，码与档位都取自 defect_selection 留痕
    selected = feedback['defect_selection']['selected']
    defect_code = selected['keyword_name'] if selected else None
    if defect_code:
        fields['defect_code'] = str(defect_code)
    defect_level = selected['level'] if selected else None
    if defect_level:
        fields['defect_level'] = str(defect_level)
    defect_position = selected.get('position') if selected else None
    if defect_position:
        fields['defect_position'] = str(defect_position)

    # 展开实测观测，同名参数取第一条
    for item in feedback.get('observations') or ():
        if not isinstance(item, Mapping):
            continue
        key = item.get('param_key')
        if key and key not in fields['observation']:
            fields['observation'][str(key)] = item.get('value')

    # 放上一轮试模评价与实际落地的参数
    tuning_result = feedback.get('tuning_result') or None
    if tuning_result:
        fields['history']['tuning_result'] = tuning_result
    if ctx.history.advised_params:
        fields['history']['advised_params'] = tuple(ctx.history.advised_params)
    # 上一轮的现象与动作：没有就不放 ⇒ 条件引用不到
    if ctx.history.defect:
        fields['history']['last_defect'] = dict(ctx.history.defect)
    if ctx.history.action:
        fields['history']['last_action'] = dict(ctx.history.action)

    return fields


def apply_decision_status(
    recommendations: List[Dict[str, Any]],
    decision: StrategyDecision,
) -> None:
    """把裁决状态就地回填到每条建议。

    状态三取值：adopted（保留执行）/ yielded（让位）/ deferred（暂缓）；
    不在候选集里的建议不打标 ⇒ 历史轮次没有状态字段时照常显示，不会被误当成「未采用」。

    **就地改入参** —— 候选集里的每条建议被写入 ``decision_status``
    与 ``decision_reason``。
    """
    for rec in recommendations:
        status, reason = decision.status_of(rec.get('param') or '')
        if status is None:
            continue
        rec['decision_status'] = status
        if reason:
            rec['decision_reason'] = reason


def build_adjustment_scheme(
    recommendations: List[Dict[str, Any]],
    ctx: AdjustmentContext,
) -> AdjustmentScheme:
    """把算法建议收敛成**调整方案**，第2层入口。

    步骤：**取字段取值** → **策略清单排序** → **决策场景策略** → **收集候选**
    → **裁决** → **决策留痕**。

    本层只回答「调哪几个、谁让位、什么口径、为什么这么调」，不回答「改成多少」。

    Args:
        recommendations: 算法给的平级建议，字段为 ``param`` + ``recommended_value``；
            **缺目标值的条目会被静默丢弃**，见 :func:`collect_candidates`；
            **只读**，裁决状态由调用方用 :func:`apply_decision_status` 回填。
        ctx: 裁决输入上下文，见
            :class:`process.services.optimize_chain.context.AdjustmentContext`；
            其 ``feedback`` 须含 ``defect_selection`` 留痕。

    Returns:
        AdjustmentScheme: 调整方案 —— **调哪几个** + **原始目标值** + **口径名**
        + **谁让位 / 谁暂缓** + **依据** + **决策说明**，
        决策说明含采纳依据与落选说明，分别答「为什么走这条路」与「为什么没走那些路」。

    Raises:
        RuntimeError: 场景清单缺兜底场景，无法决策。
    """
    # 取本轮判定取值表 —— 条件 / 守卫 / 退阶判据的事实来源，后续步骤只读它
    fields = collect_fields(ctx)

    # 策略清单按命中顺序排好 —— 取**第一条命中的** ⇒ 顺序即优先级
    strategies = sorted_scenario_strategies()

    # 决策本轮走哪条策略 ⇒ 产出**采纳的**与**落选的**
    strategy, decision_notes = decide_strategy(strategies, fields)

    # 整理候选集 ⇒ 只去无目标值与重复项，业务筛选留给裁决层
    candidates = collect_candidates(recommendations)

    # 裁决候选 ⇒ 产出调整方案，定调哪几个、谁让位、什么口径，带出采纳依据与落选说明
    scheme = judge_candidates(
        candidates,
        fields=fields,
        strategy=strategy,
        decision_notes=decision_notes,
    )

    # 写日志，留一条裁决留痕，含谁让位、谁暂缓、为什么
    if scheme.selection.yielded or scheme.selection.deferred:
        _logger.info('infer scheme: %s', scheme.selection.to_trace())

    return scheme
