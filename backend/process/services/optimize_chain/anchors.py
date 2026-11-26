"""锚点关系的事实：字段口径 + 共用判据（第2层 / 第3层 / 第4层共用的**底座**）。

本模块是**纯底座**：只放跨层复用的口径与判据，**不含任何一层的机制** ——
不放策略、不放改值逻辑、不放校验结论；各层拿这里的东西自己用。

同一批锚点关系（谁等于谁、哪些量必须递增、谁的改动要让给谁）**只定义一次**，
三处共用：

- **第2层**（``decide_adjustment.py``）：按调机策略**筛规则**（**不碰参数**）；
- **第3层**（``consistent_params.py``）：按关系**改值**（联动传播）；
- **第4层**（``check_params.py``）：按关系**只读校验**（锚点自检）。

本模块提供：

- **字段口径**：G1 / G2 / G3 涉及的字段名与模板；
- **共用判据**：:func:`find_chain_break`（回抽链断裂判定）、
  :func:`resolve_stage_count`（段数解析）、:func:`last_stage_field`（末段字段名）、
  :func:`unlandable_params`（**落不了地**的物理判据）；
- **充填量口径的输入**：:func:`read_weights`（从反馈与模具上下文取两个重量）——
  「充填量比例口径要哪两个重量」是**口径**的事 ⇒ 第2层（判定重量是否不足）
  与第3层（解算行程目标）都从这里取。

【注意】**目标值求解不在本模块** —— 「把目标值翻成可落地的量」
（充填量比例 / 递减步进）属于第3层 ⇒ 住在 ``consistent_params.py``；
本模块只留**口径名**（:data:`FILL_RATIO_MODE` / :data:`STEP_DOWN_MODE`），
让第2层声明口径、第3层按口径求解。

字段名：**代码侧**业务字段名（与 ``ProcessParameterSchema`` 对齐）；
与算法/工艺侧命名的对照见 ``consistent_params.py`` 模块 docstring。
"""

from typing import Any, Iterable, Mapping, Optional, Sequence, Tuple


# --- G1 计量终止位置 -------------------------------------------------------

#: 计量终止位置（``MEL``）—— **自动计算量**（由 G1 关系算出）。
G1_AUTO_FIELD = 'met_end_pos'

#: 熔胶后松退距离（``DDAM``）—— G1 关系的另一侧。
G1_BACKOFF_FIELD = 'pst_met_decomp_dist'

#: 末段熔胶位置（``ML_N``）的字段模板（``{last}`` = 实际段数）。
G1_LAST_TEMPLATE = 'met_pos_{last}'


# --- G2 回抽链 -------------------------------------------------------------

#: 各段熔胶位置的字段模板（``{i}`` = 段序，从 1 起）。
G2_CHAIN_TEMPLATE = 'met_pos_{i}'

#: VP 切换位置（``VPTL``）—— 回抽链的起点下界。
G2_VPS_FIELD = 'vps_pos'


#: 计量段数字段（``met_stg``）。
STAGE_COUNT_FIELD = 'met_stg'


# --- G3 自由度让位 ---------------------------------------------------------

#: **自由度让位关系**：被让位的量 → 让给谁（业务字段名 → 业务字段名）。
#:
#: G3 口径：注射阶段是**速度控制**，设定时间只是设定值
#: ⇒ 改「注射时间」没有物理意义，真正起作用的是「注射速度」
#: ⇒ 改时间让位给速度（改速度不联动时间）。
#:
#: 【注意】**本关系由第3层执行**（:mod:`process.services.optimize_chain.consistent_params`）：
#:    让位对象本轮不可调（场景禁入 / 基线项）时，被让位的量**也无处可去**
#:    —— 第3层的让位是**值回退**（改了也不生效）⇒ 该量本轮**落不了地**。
#:    ⇒ 关系放**底座**（只定义一次），第3层引用它执行。
#:
#: 【注意】**第2层不预判它**（第2层只按调机策略筛规则，不为单个字段做兜底）
#:    ⇒ 「让位对象不可调 ⇒ 本量落不了地」由第3层回答。
FREEDOM_YIELDS: Mapping[str, str] = {'inj_t': 'inj_spd_1'}


# --- 目标值求解口径 ---------------------------------------------------------

#: 目标值求解口径名 —— 按**充填量比例**解算注射行程
#: （:func:`process.services.optimize_chain.consistent_params.resolve_fill_target`）。
#:
#: 【注意】**口径名的唯一出处** —— 第2层（场景策略声明用哪个口径）与
#: 第3层（按口径求解）都从这里取 ⇒ 不会两边各写一个字面量。
FILL_RATIO_MODE = 'fill_ratio'

#: 目标值求解口径名 —— **递减步进**
#: （:func:`process.services.optimize_chain.consistent_params.resolve_step_down`）。
#:
#: 【注意】**不依赖物理模型** —— 目标 = 当前设定 × (1 − 步长)：
#: 「上一模合格」只说明「当前设定够用」，**不说明能降到哪** ⇒ 只能小步试探，
#: 靠试模反馈逼近够用线（省能耗 / 省周期场景用）。
#:
#: 【注意】口径名的唯一出处（同 :data:`FILL_RATIO_MODE`）。
STEP_DOWN_MODE = 'step_down'

#: 递减步进的默认步长比例（**待实测标定**）。
#:
#: 【注意】**初值不是结论** —— 只表达「一次只走一小步」这个原则；
#: 实际步长需按设备与材料标定（见 ``docs/open-questions.md`` Q12 R2）。
STEP_DOWN_RATIO = 0.05


# --- 充填量口径的输入 -------------------------------------------------------

#: 观察项键：实测制品重量（``feedback.observations[].param_key``）。
ACTUAL_WEIGHT_KEY = 'actual_product_weight'

#: 制品总重在 ``mold_info`` 里的键（契约见 ``fuzzy/specs.py``）。
TARGET_WEIGHT_KEY = 'total_product_weight'


# --- 共用判据 --------------------------------------------------------------

def to_float(value: Any) -> Optional[float]:
    """转 float；不可解析 / 非数值 ⇒ ``None``（``bool`` 先排除，它是 ``int`` 子类）。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _observation_value(
    observations: Optional[Sequence[Mapping[str, Any]]],
    param_key: str,
) -> Optional[float]:
    """从观察项列表里取某个键的实测值；缺 / 不可解析 ⇒ ``None``。"""
    for item in observations or ():
        if not isinstance(item, Mapping):
            continue
        if item.get('param_key') != param_key:
            continue
        value = to_float(item.get('value'))
        if value is not None:
            return value
    return None


def read_weights(
    feedback: Optional[Mapping[str, Any]] = None,
    mold_info: Optional[Mapping[str, Any]] = None,
) -> Tuple[Optional[float], Optional[float]]:
    """从反馈与模具上下文取两个重量：``(制品总重, 实测制品重量)``；缺的项为 ``None``。

    【注意】**充填量比例口径的输入契约** —— 「要哪两个重量」是口径的事
    （:func:`process.services.optimize_chain.consistent_params.resolve_fill_target`
    的入参）⇒ 取数放在**底座**这里，
    第2层拿它派生「充填缺口」、第3层拿它解算行程目标，两边不各取各的。

    Args:
        feedback: 缺陷反馈 —— 实测重量在 ``observations[]`` 里。
        mold_info: 模具上下文 —— 制品总重在 ``total_product_weight``。

    Returns:
        Tuple[Optional[float], Optional[float]]: ``(制品总重, 实测制品重量)``。
    """
    actual = _observation_value(
        (feedback or {}).get('observations'), ACTUAL_WEIGHT_KEY,
    )
    target = to_float((mold_info or {}).get(TARGET_WEIGHT_KEY))
    return target, actual


def resolve_stage_count(params: Mapping[str, object]) -> Optional[int]:
    """计量段数；缺或不可解析 ⇒ ``None``（回落口径：缺数据不臆造）。"""
    raw = params.get(STAGE_COUNT_FIELD)
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def last_stage_field(stage_count: int) -> str:
    """末段熔胶位置的字段名（``ML_N``）。"""
    return G1_LAST_TEMPLATE.format(last=stage_count)


def chain_stage_fields(stage_count: int) -> Tuple[str, ...]:
    """各段熔胶位置的字段名（按段序）。"""
    return tuple(G2_CHAIN_TEMPLATE.format(i=index) for index in range(1, stage_count + 1))


def find_chain_break(
    values: Mapping[str, float],
    stage_count: int,
) -> Optional[Tuple[str, str, str]]:
    """回抽链断裂判定（**共用判据**）：返回 ``(较低段, 较高段, 说明)``；无断裂 ⇒ ``None``。

    判据（物理事实）：螺杆分多次往回抽，各段终点必须**严格递增**，
    否则某段变成往前推，回抽过程不成立；第一段还必须大于 ``VPTL``
    （否则首段回抽量 ≤ 0）。

    Args:
        values: 当前参数集（业务字段名 → 数值）。
        stage_count: 计量段数。

    Returns:
        ``(较低段, 较高段, 说明)``；无断裂 ⇒ ``None``。
    """
    names = chain_stage_fields(stage_count)
    present = [name for name in names if name in values]
    if len(present) < 2:
        return None

    for lower, higher in zip(present, present[1:]):
        if values[higher] <= values[lower]:
            return lower, higher, f'{higher}({values[higher]}) ≤ {lower}({values[lower]})'

    first = present[0]
    vps = values.get(G2_VPS_FIELD)
    if vps is not None and values[first] <= vps:
        return G2_VPS_FIELD, first, f'{first}({values[first]}) ≤ {G2_VPS_FIELD}({vps})'
    return None


def unlandable_params(
    blocked_params: Iterable[str] = (),
    available_params: Iterable[str] = (),
) -> Mapping[str, str]:
    """本轮**落不了地**的候选项（让位对象不可调 ⇒ 本量无处可去）。

    背景：:data:`FREEDOM_YIELDS` 声明「被让位的量 → 让给谁」。
    第3层的让位是**值回退**（改了也让位 ⇒ 不生效），
    所以当让位对象本轮**不可调**（场景禁入 / 基线项）时，
    被让位的量**改了也是白改**。

    【注意】**让位对象缺值时不算数**：让位对象在参数集里没有值 ⇒
    第3层不会触发让位（:func:`process.services.optimize_chain.consistent_params.propagate`
    的让位前提是让位对象有值）⇒ 本量仍可落地 ⇒ 不排除。

    【注意】**第2层不预判它**：第2层只按调机策略筛规则，不为单个字段做兜底
    ⇒ 本函数是**底座的物理判据**，供第3层 / 规则层在需要时引用。

    Args:
        blocked_params: 本轮**不可调**的字段名（场景禁入清单）。
        available_params: 当前参数集里**有值**的字段名。

    Returns:
        落不了地的字段名 → 让位对象字段名（按 :data:`FREEDOM_YIELDS` 声明序）。
    """
    blocked = set(blocked_params or ())
    available = set(available_params or ())
    return {
        name: free
        for name, free in FREEDOM_YIELDS.items()
        if free in blocked and free in available
    }


__all__ = [
    'G1_AUTO_FIELD',
    'G1_BACKOFF_FIELD',
    'G1_LAST_TEMPLATE',
    'G2_CHAIN_TEMPLATE',
    'G2_VPS_FIELD',
    'STAGE_COUNT_FIELD',
    'FILL_RATIO_MODE',
    'STEP_DOWN_MODE',
    'STEP_DOWN_RATIO',
    'ACTUAL_WEIGHT_KEY',
    'TARGET_WEIGHT_KEY',
    'to_float',
    'read_weights',
    'resolve_stage_count',
    'last_stage_field',
    'chain_stage_fields',
    'find_chain_break',
]
