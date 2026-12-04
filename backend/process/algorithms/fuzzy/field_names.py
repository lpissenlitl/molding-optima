"""命名契约 —— 业务字段名 ↔ 算法字段名 的双向映射。

**零外部依赖**：本模块不 import Django、不 import ORM ⇒ 可独立 import 与验证。

命名契约的定位
----------------
命名契约是**静态数据**（4 张表 + 映射函数），与引擎的运行时行为
（拉规则 / 推理 / 聚合）完全无关 ⇒ 引擎只管流程，命名只管名字。

算法字段名（``IV0`` / ``IP0`` / ``MEL``）是**模糊规则库的内部命名**，只在
fuzzy 推理网络里成立 ⇒ 命名契约与被命名的算法住同一个包。
规则挖掘链要生成规则串时才显式来取这张表。

四张表的分工
------------
======================================  ======  ==============================
表                                      条数   语义
======================================  ======  ==============================
``PREFIX_FIELD_ALIAS``                  11     分段参数：业务前缀 → 算法前缀
                                                （要拼序号，且序号需按偏移表平移）
``FULL_FIELD_ALIAS``                    12     完整字段名：业务字段名 → 算法字段名
                                                （一对一）
``FIELD_INDEX_OFFSET``                  11     分段参数序号偏移
                                                （见下方「段号基准有两种」）
``GROUP_MAX_STAGES``                    11     分段参数组的静态段数上界
                                                （参数表里该组的最大段号）
======================================  ======  ==============================

对外契约（**结构勿改**）
------------------------
``FIELD_NAME_ALIAS`` = 前缀表 + 完整表 的合并（23 条）。
编排层（``process/services/parameter_optimize.py``）直接拿它做键查表翻译。

段号基准有两种，不能一刀切：
   - **0-based**：注射 / 保压 / 熔胶各段（``inj_spd_1`` → ``IV0``），偏移 -1
   - **1-based**：料筒温度（``brl_temp_1`` → ``BT1``），偏移 0
     （业务侧 ``brl_temp_1..9`` 与规则库 ``BT1..BT9`` 同构）

没有「整段组」映射表：规则库用单一 ``BT`` 表示整体料筒温度，业务侧却是
   ``brl_temp_1..9``，靠组表做「段 1 → BT、段 N → BTN」的特殊翻译 ⇒
   **BT1 段号空缺**，后果是 ``BT1``（料筒温度一段，量程 150~350℃）永远拿不到值、
   以 ``BT`` 为前件的规则恒不命中（``BT`` 档位区间 0~50℃，拿到的却是 230~250℃）。
   段号对齐（``brl_temp_1..9`` ↔ ``BT1..BT9``）后，段号错位与量纲错配一并消失，
   不需要组表。

前缀映射必须与偏移表一一对应：业务 ``inj_spd_1`` → 算法 ``IV0`` 靠的是
   「前缀表给出 IV + 偏移表把 1 平移成 0」。两张表不同步 ⇒ 段号整体错位
   （``inj_spd_1`` 变成 ``IV1``，规则匹配不到）。故 import 时自检，不一致
   直接抛错，不留到运行期才发现。
"""

from typing import Any, Dict, Optional


# ============================================================================
# 表 1：分段参数前缀映射（11 条）
#
# 业务字段是 N 个独立段（inj_spd_1..6），规则库侧只认一个前缀 + 段号。
# 段号基准不统一：多数参数业务 1-based → 规则库 0-based，料筒温度则是两边 1-based 同构，
# 详见 FIELD_INDEX_OFFSET。
# ============================================================================

PREFIX_FIELD_ALIAS: Dict[str, str] = {
    # ---- 注射阶段（inj_*_N → IL/IV/IP，前缀映射；算法侧段号 0-based）----
    "inj_pos":  "IL",   # 注射位置 1-6 → IL0-IL5
    "inj_spd":  "IV",   # 注射速度 1-6 → IV0-IV5
    "inj_pres": "IP",   # 注射压力 1-6 → IP0-IP5
    # ---- 保压阶段（hold_*_N → PP/PV/PT，前缀映射；算法侧段号 0-based）----
    # 注意：保压只有压力/速度/时间三组（无位置字段：算法 ML 实际是熔胶位置）
    "hold_pres": "PP",   # 保压压力 1-5 → PP0-PP4
    "hold_spd":  "PV",   # 保压速度 1-5 → PV0-PV4
    "hold_t":    "PT",   # 保压时间 1-5 → PT0-PT4
    # ---- 熔胶阶段（met_*_N → ML/MP/MBP/MSR，前缀映射；算法侧段号 0-based）----
    "met_pos":      "ML",   # 熔胶位置 1-4 → ML0-ML3（算法侧 ML 实际是熔胶位置）
    "met_pres":     "MP",   # 熔胶压力 1-4 → MP0-MP3
    "met_back_pres":"MBP",  # 背压 1-4 → MBP0-MBP3
    "met_rot_spd":  "MSR",  # 螺杆转速 1-4 → MSR0-MSR3
    # ---- 料筒温度（brl_temp_N → BTN，前缀映射；算法侧段号 1-based，与业务同构）----
    # 段号从 1 起：BT 系列的 0 号位被喷嘴温度占用（BT0 对应 NT），料筒温度是 BT1-BT9
    "brl_temp":  "BT",   # 料筒温度 1-9 → BT1-BT9（1-based，偏移 0）
}


# ============================================================================
# 表 2：完整字段名映射（12 条）
#
# 一对一映射：业务字段名 → 算法字段名，不带序号。
# （分段参数一律走表 1，此表只放「整段一个值」的参数）
# ============================================================================

FULL_FIELD_ALIAS: Dict[str, str] = {
    # ---- 温度 ----
    "noz_temp":  "NT",   # 喷嘴温度 → NT
    "cool_t":    "CT",   # 冷却时间 → CT
    # ---- 熔胶动作 ----
    "pre_met_decomp_dist":    "DDBM", # 熔胶前松退距离 → DDBM
    "pst_met_decomp_dist":    "DDAM", # 熔胶后松退距离 → DDAM
    "met_end_pos":            "MEL",  # 计量终点位置 → MEL
    # ---- 注射耗时 ----
    "inj_t":     "IT",       # 注射时间 → IT
    "inj_dly_t": "ID",       # 注射延迟 → ID
    # ---- VP 切换 ----
    "vps_mode": "VPTM",      # VP 切换模式 → VPTM
    "vps_pos":  "VPTL",      # VP 切换位置 → VPTL
    "vps_pres": "VPTP",      # VP 切换压力 → VPTP
    "vps_spd":  "VPTV",      # VP 切换速度 → VPTV
    "vps_t":    "VPTT",      # VP 切换时间 → VPTT
}


# ============================================================================
# 表 3：分段参数的序号偏移（11 条）
#
# 事实依据：规则库段号分两套基准
#   - 0-based：注射 / 保压 / 熔胶各段，与 RuleKeyword 的 IV0~IV5 / PP0~PP4
#     完全吻合；而业务字段是 1-based（inj_spd_1..6）⇒ 翻译层统一对齐规则库，偏移 -1。
#   - 1-based：料筒温度（BT1=料筒温度一段 150~350℃），与业务 brl_temp_1..9
#     同构 ⇒ 偏移 0（brl_temp_1 ↔ BT1，不平移）。
#
# 不在表里的前缀偏移为 0（整段参数，不带序号）。
# ============================================================================

FIELD_INDEX_OFFSET: Dict[str, int] = {
    "inj_pos": -1,      # 注射位置 1-6 → IL0-IL5
    "inj_spd": -1,      # 注射速度 1-6 → IV0-IV5
    "inj_pres": -1,     # 注射压力 1-6 → IP0-IP5
    "hold_pres": -1,    # 保压压力 1-5 → PP0-PP4
    "hold_spd": -1,     # 保压速度 1-5 → PV0-PV4
    "hold_t": -1,       # 保压时间 1-5 → PT0-PT4
    "met_pos": -1,      # 熔胶位置 1-4 → ML0-ML3
    "met_pres": -1,     # 熔胶压力 1-4 → MP0-MP3
    "met_back_pres": -1,  # 背压 1-4 → MBP0-MBP3
    "met_rot_spd": -1,  # 螺杆转速 1-4 → MSR0-MSR3
    "brl_temp": 0,      # 料筒温度 1-9 → BT1-BT9（1-based，不平移）
}


# ============================================================================
# 表 4：分段参数组的静态段数上界（11 条）
#
# 事实依据：参数表（``ProcessParameterSchema``）里该组的分段列数 ——
#   注射 6 段 / 保压 5 段 / 熔胶 4 段 / 料筒温度 9 段。
#
# 为什么放在算法层：段数上界是**静态事实**（参数表的列数），不是运行期配置。
#   运行期「本轮可调段数」由 service 层按「设备能力 ∩ 本轮设定」算出，
#   静态上界只是它的兜底 ⇒ 单一事实源放在这里，service 层引用，不写两遍。
# ============================================================================

GROUP_MAX_STAGES: Dict[str, int] = {
    "inj_pos": 6,        # 注射位置 1-6
    "inj_spd": 6,        # 注射速度 1-6
    "inj_pres": 6,       # 注射压力 1-6
    "hold_pres": 5,      # 保压压力 1-5
    "hold_spd": 5,       # 保压速度 1-5
    "hold_t": 5,         # 保压时间 1-5
    "met_pos": 4,        # 熔胶位置 1-4
    "met_pres": 4,       # 熔胶压力 1-4
    "met_back_pres": 4,  # 背压 1-4
    "met_rot_spd": 4,    # 螺杆转速 1-4
    "brl_temp": 9,       # 料筒温度 1-9
}


# ============================================================================
# 对外契约：合并表（编排层按它做键查表翻译）
# ============================================================================

FIELD_NAME_ALIAS: Dict[str, str] = {
    **PREFIX_FIELD_ALIAS,
    **FULL_FIELD_ALIAS,
}


# ============================================================================
# 正向映射：业务字段名 → 算法字段名
# ============================================================================

def to_algo_name(business_name: str) -> Optional[str]:
    """业务字段名 → 算法字段名（单名）。

    与「算法 → 业务」共用同一份声明，保证两向一致：

    - 分段参数（业务 1-based → 规则库 0-based）：``inj_spd_1`` → ``IV0``
    - 分段参数（业务与规则库同构 1-based）：``brl_temp_1`` → ``BT1``
    - 完整字段名：``noz_temp`` → ``NT``、``met_end_pos`` → ``MEL``

    编排层（``parameter_optimize``）在**接口入参 → 算法 context** 这条路上用它：
    前端传的是业务字段名（``inj_pos_1``），模糊推理只认算法字段名（``IL0``），
    不翻译 ⇒ 引擎取不到该参数 ⇒ 相关规则恒不命中。

    Args:
        business_name: 业务侧字段名（如 ``inj_spd_1`` / ``noz_temp``）。

    Returns:
        算法字段名；该业务字段没有对应算法字段时返回 None
        （业务控制字段如 ``inj_stg`` / ``hold_stg``，或算法未启用的边界字段），
        调用方应原样保留。
    """
    if not isinstance(business_name, str) or not business_name:
        return None

    name = business_name

    # 1) 完整字段名（noz_temp → NT）
    algo_full = FULL_FIELD_ALIAS.get(name)
    if algo_full:
        return algo_full

    # 2) 分段前缀 + 序号（inj_spd_1 → IV0）
    #    按**最后一个**下划线切分（met_back_pres_1 → met_back_pres + 1），
    #    后缀必须是纯数字，避免把 noz_temp 拆成 noz + temp。
    prefix, sep, suffix = name.rpartition('_')
    if sep and suffix.isdigit():
        algo_prefix = PREFIX_FIELD_ALIAS.get(prefix)
        if algo_prefix:
            return f'{algo_prefix}{int(suffix) + FIELD_INDEX_OFFSET.get(prefix, 0)}'

    # 3) 其余一律不认（**不 trim、不做前缀猜测**）
    #    - 裸前缀（inj_spd / brl_temp）：没有段号，不是有效参数字段。
    #      若按合并表查表会把它翻成算法前缀（brl_temp → **BT**），而 ``BT``
    #      正是 BT 档位（0~50℃ 的料筒温度区间）—— 料筒温度灌进 BT
    #      ⇒ 相关规则恒不命中。现在裸前缀原样保留，引擎侧匹配不到关键字，
    #      等同丢弃（结果一致，更干净）。
    #    - 带空白的名字（' inj_spd_1 '）：不认 ⇒ 原样保留。
    #      若这里做 trim，两个不同键会塌缩成同一个算法名 ⇒ 静默丢值。
    return None


def to_algo_group(business_key: str) -> Optional[str]:
    """业务参数键（裸前缀 / 整段全名）→ 算法组前缀。

    **纯命名映射**：只回答「这一组参数在算法侧叫什么」，
    **不涉及任何上下限** —— 上限从哪来、允许多大，是 service 层的判断。

    与 :func:`to_algo_name` 的区别（易混点，务必看清再选）：

    ================================  ==============================  ================
    函数                              输入                             输出
    ================================  ==============================  ================
    :func:`to_algo_name`              具体参数字段（``inj_spd_1``）  算法字段名（``IV0``）
    :func:`to_algo_group`             参数组（``inj_spd``）          算法组前缀（``IV``）
    ================================  ==============================  ================

    ⇒ :func:`to_algo_name` 翻译的是**某一个参数字段**，裸前缀（``inj_spd``）
      **不认**（没有段号，不是有效参数字段）；
    ⇒ :func:`to_algo_group` 翻译的是**一组参数**，裸前缀正是它的输入形态。

    返回值既可能是**组前缀**（``IV``），也可能是**整段参数名**
    （``MEL`` / ``VPTL``）—— 与 ``device_limits.lookup_limit`` 的两级匹配口径
    一致（上限表的键 = 组前缀 **或** 整段参数名）。

    Args:
        business_key: 业务侧参数键（``inj_spd`` / ``met_end_pos``）。

    Returns:
        算法组前缀（``IV`` / ``MEL``）；该参数没有对应算法组时返回 None。
    """
    if not isinstance(business_key, str) or not business_key:
        return None

    # 1) 分段参数前缀（inj_spd → IV）
    algo_prefix = PREFIX_FIELD_ALIAS.get(business_key)
    if algo_prefix:
        return algo_prefix

    # 2) 整段参数（met_end_pos → MEL / vps_pos → VPTL）
    return FULL_FIELD_ALIAS.get(business_key)


def to_algo_params(params: Dict[str, Any]) -> Dict[str, Any]:
    """整份工艺参数：业务字段名 → 算法字段名（批量）。

    规则与 :func:`to_algo_name` 完全一致，只是批量执行。
    没有对应算法字段的业务字段（业务控制字段 / 算法未启用的边界字段 / 裸前缀）
    **原样保留**：不丢键、不改名（裸前缀的处理见 :func:`to_algo_name`）。

    Args:
        params: 业务命名的参数字典。

    Returns:
        算法命名的参数字典。
    """
    if not params:
        return {}

    normalized: Dict[str, Any] = {}
    for key, value in params.items():
        algo_name = to_algo_name(key)
        normalized[algo_name if algo_name else key] = value
    return normalized


# ============================================================================
# 反向映射：算法字段名 → 业务字段名
# ============================================================================

def to_business_name(algo_name: str) -> Optional[str]:
    """算法字段名 → 业务字段名。

    与「业务 → 算法」的翻译共用同一份声明，保证两向一致：

    - 分段参数（业务 1-based → 规则库 0-based）：``IV0`` → ``inj_spd_1``
    - 分段参数（业务与规则库同构 1-based）：``BT1`` → ``brl_temp_1``
    - 完整字段名：``NT`` → ``noz_temp``、``MEL`` → ``met_end_pos``

    ``BT``（无段号的整体料筒温度）**不是业务侧字段**：
    本函数对它返回 None ⇒ 编排层会原样保留该算法名，推荐值写不回 baseline。
    规则库若要表达「第一段料筒温度」，请用 ``BT1``（与 ``brl_temp_1`` 一一对应）。

    编排层（``parameter_optimize``）用它把算法推荐写回业务字段：
    算法名与业务字段名不在同一个命名空间，直接覆盖 baseline 必然落空。

    Args:
        algo_name: 算法侧字段名（如 ``IV0`` / ``BT`` / ``NT``）。

    Returns:
        业务字段名；无对应业务字段时返回 None
        （如 ``IPOS`` / ``CUSION`` 这类规则库专用参数，ProcessParameter
        里没有对应列），调用方应原样保留。
    """
    name = (algo_name or '').strip()
    if not name:
        return None

    # 1) 分段参数（IV0 → inj_spd_1；BT1 → brl_temp_1）
    for business_prefix, offset in FIELD_INDEX_OFFSET.items():
        algo_prefix = PREFIX_FIELD_ALIAS.get(business_prefix)
        if not algo_prefix or not name.startswith(algo_prefix):
            continue
        suffix = name[len(algo_prefix):]
        if not suffix.isdigit():
            continue
        return f'{business_prefix}_{int(suffix) - offset}'

    # 2) 完整字段名（NT → noz_temp）
    #    只查完整表 —— 不用「遍历总表再排除前缀」的减法写法，
    #    免得以后新增前缀映射时忘了同步偏移表、把前缀误判成完整字段名。
    for business_key, algo_full in FULL_FIELD_ALIAS.items():
        if algo_full == name:
            return business_key

    return None


# ============================================================================
# import 时自检（不一致直接抛错，不留到运行期）
# ============================================================================

def _validate_round_trip() -> None:
    """校验两向映射闭合：正向译出的算法名，反向必须能译回原业务名。

    段号偏移一旦写反（该 -1 写成 0，或反之），两张表**各自看都没错**，
    只有走完「正向 → 反向」才会暴露 —— 而这类错位的后果是规则永远匹配不上
    参数（静默失效，最难查）。
    料筒温度若用整段组映射导致 ``BT1`` 段号空缺，就是这类静默失效。
    """
    # 1) 分段参数：业务 1 段 → 算法段 → 回译
    for business_prefix, offset in FIELD_INDEX_OFFSET.items():
        algo_prefix = PREFIX_FIELD_ALIAS.get(business_prefix)
        if not algo_prefix:
            continue

        business_name = f'{business_prefix}_1'
        algo_name = to_algo_name(business_name)
        expected = f'{algo_prefix}{1 + offset}'

        if algo_name != expected:
            raise RuntimeError(
                '[field_names] 正向映射与偏移表不一致：'
                f'{business_name} → {algo_name}，期望 {expected}。'
            )

        back = to_business_name(algo_name or '')
        if back != business_name:
            raise RuntimeError(
                '[field_names] 两向映射不闭合：'
                f'{business_name} → {algo_name} → {back}，回不到原名。'
            )

    # 2) 完整字段名：业务名 → 算法名 → 回译
    for business_key, algo_full in FULL_FIELD_ALIAS.items():
        forward = to_algo_name(business_key)
        if forward != algo_full:
            raise RuntimeError(
                '[field_names] 正向映射与完整字段名表不一致：'
                f'{business_key} → {forward}，期望 {algo_full}。'
            )

        back = to_business_name(algo_full)
        if back != business_key:
            raise RuntimeError(
                '[field_names] 两向映射不闭合：'
                f'{business_key} → {algo_full} → {back}，回不到原名。'
            )


def _validate_tables() -> None:
    """校验四张表自洽。

    前缀表与偏移表必须**一一对应**（key 集合相同）：
    少一条 ⇒ 该参数段号不平移；多一条 ⇒ 该参数段号整体错位。

    段数上界表也必须与前缀表**一一对应**：多一条 ⇒ 该组没有对应字段名，
    段数上界无从落地；少一条 ⇒ 该组取不到兜底上界，运行期段数会被猜。
    """
    prefix_keys = set(PREFIX_FIELD_ALIAS)
    offset_keys = set(FIELD_INDEX_OFFSET)

    missing_offset = sorted(prefix_keys - offset_keys)
    extra_offset = sorted(offset_keys - prefix_keys)
    if missing_offset or extra_offset:
        raise RuntimeError(
            '[field_names] 前缀映射与序号偏移表不一致：'
            f'缺偏移 {missing_offset}，多偏移 {extra_offset}。'
            '分段参数翻译会错位（inj_spd_1 会变成 IV1 而不是 IV0）。'
        )

    stage_keys = set(GROUP_MAX_STAGES)
    missing_stage = sorted(prefix_keys - stage_keys)
    extra_stage = sorted(stage_keys - prefix_keys)
    if missing_stage or extra_stage:
        raise RuntimeError(
            '[field_names] 前缀映射与段数上界表不一致：'
            f'缺上界 {missing_stage}，多上界 {extra_stage}。'
            '缺上界 ⇒ 该组取不到静态兜底段数（会被猜）；'
            '多上界 ⇒ 该组没有对应字段名，上界无从落地。'
        )


def _validate_prefix_uniqueness() -> None:
    """校验**反向**翻译的前缀不会互相抢名。

    只有反向有风险：
      - 正向 `to_algo_name` 用 `rpartition('_')` **精确切分**后查表 ⇒ 无前缀包含问题；
      - 反向 `to_business_name` 用「以该前缀开头 + 后缀是数字」的**前缀匹配**，
        且**分段表先于完整表** ⇒ 前缀 A 若 是 前缀 B 的真前缀，B 的名字会被 A 抢走。

    后果是**静默错译**（不报错）：被抢走的名字会被译成另一个参数
    ⇒ 推荐值写回 baseline 时写到错的字段上 ⇒ 现场表现是「改了没效果」。

    现状：算法前缀两两互不为前缀（``MP`` 与 ``MBP`` 前缀长度不同，不冲突），
    且完整字段名都不是「分段前缀 + 数字」形态 ⇒ 本校验当前**通过**。
    它防的是**将来新增前缀**时的静默错译。
    """
    algo_prefixes = sorted(set(PREFIX_FIELD_ALIAS.values()))

    # 1) 分段前缀之间互不为前缀
    for i, short in enumerate(algo_prefixes):
        for long in algo_prefixes[i + 1:]:
            if long.startswith(short) or short.startswith(long):
                raise RuntimeError(
                    '[field_names] 算法前缀互不为前缀的约束被破坏：'
                    f'{short!r} 与 {long!r} 存在前缀包含关系 ⇒ '
                    '反向翻译会把其中一个的名字抢走（静默错译）。'
                )

    # 2) 完整字段名不得形如「分段前缀 + 数字」（否则被分段表先命中）
    for business_key, algo_full in FULL_FIELD_ALIAS.items():
        for prefix in algo_prefixes:
            if not algo_full.startswith(prefix):
                continue
            if not algo_full[len(prefix):].isdigit():
                continue      # 后缀非数字 ⇒ 分段表会 continue，落到完整表 ⇒ 安全
            raise RuntimeError(
                '[field_names] 完整字段名与分段前缀冲突：'
                f'{business_key} → {algo_full!r} 以分段前缀 {prefix!r} 开头'
                '且后缀是数字 ⇒ 反向翻译会把它误译成分段参数（静默错译）。'
            )


_validate_tables()
_validate_prefix_uniqueness()
_validate_round_trip()
