"""第2层（结合实际情况，确定明确的调整方案）的护栏。

参照系 = 第2层的机制口径（见 ``services/optimize_chain/decide_adjustment.py``）与分层约定：
「**歧义消解归第2层**（谁让位 / 谁能同调），第3层只应用调整方案」。

这些用例锁的是**机制契约**，不是某张具体优先级表 —— 表由调用方注入。

用例里的 ``_apply`` 就是 **service 层的那条链**：
第2层定方向 → 第3层应用方案（两步行，让用例也能看清「哪层产出什么」）。
"""
from unittest.mock import patch

import pytest

from process.services.optimize_chain import decide_adjustment as _decide_adjustment_mod
from process.services.optimize_chain.anchors import BRT_GROUP_MODE, FILL_RATIO_MODE
from process.services.optimize_chain.decide_adjustment import (
    KnobStep,
    SCENARIO_STRATEGIES,
    ScenarioStrategy,
    apply_decision_status,
    build_adjustment_scheme,
    collect_candidates,
    collect_fields,
    decide_strategy,
    judge_candidates,
    match_conditions,
    priority_table_from_mapping,
)
from process.services.optimize_chain.guards import holding_disabled
from process.services.optimize_chain.defect_selection import select_defect
from process.services.optimize_chain.context import AdjustmentContext
from process.services.optimize_chain.consistent_params import build_adjusted_params, resolve_fill_target


# 基线：ML_N 357.29 + DDAM 3.5 = MEL 360.79（自洽）
BASE = {
    'met_stg': 1,
    'met_pos_1': 357.29,
    'pst_met_decomp_dist': 3.5,
    'met_end_pos': 360.79,
    'inj_spd_1': 50.0,
    'hold_t_1': 3.0,
    'cool_t': 15.0,
}


def _fields(feedback, mold_info=None):
    """收集字段取值表（裁决输入上下文 = 零 ORM 纯 dataclass）。"""
    return collect_fields(AdjustmentContext(
        feedback=feedback,
        mold_info=mold_info or {},
    ))


def _rec(param, value):
    return {'param': param, 'recommended_value': value}


def _apply(baseline, recommendations, feedback=None, mold_info=None, **kwargs):
    """第2层定方案 → 第3层整合（与 service 层同一条链）。

    【注意】``feedback`` / ``mold_info`` 是**原料** —— 第3层自己从里面取
    充填量比例口径要的重量（上层不替它挑）。

    Returns:
        ``(scheme, adjusted_params)`` —— 第2层的调整方案 + 第3层调整后的参数集。
    """
    candidates = collect_candidates(recommendations)
    scheme = judge_candidates(
        candidates,
        **kwargs,
    )
    return scheme, build_adjusted_params(
        baseline, scheme,
        feedback=feedback, mold_info=mold_info,
    )


def test_yielded_candidate_is_not_applied():
    """让位是**显式决定不做** ⇒ 该字段保持旧值，且留痕里能查到为什么。

    参照系：``decide_adjustment.judge_candidates`` 的让位口径（第 2 条）。
    """
    scheme, outcome = _apply(
        BASE,
        [_rec('met_end_pos', 361.0), _rec('pst_met_decomp_dist', 5.0)],
        satisfied=('pst_met_decomp_dist',),   # DDAM 目标已达成 ⇒ 让位
    )

    # 让位的候选没落地
    assert outcome.values['pst_met_decomp_dist'] == pytest.approx(3.5)
    # 让位是显式决策，不静默丢弃
    assert 'pst_met_decomp_dist' in scheme.selection.yielded
    assert 'pst_met_decomp_dist' not in scheme.selection.kept
    # 留痕答得出「为什么没落地」
    assert 'pst_met_decomp_dist' in scheme.selection.to_trace()['yielded']


def test_yielded_mel_is_not_translated():
    """**第2层裁决必须先于 MEL 翻译** —— 被让位的 MEL 不得翻成计量位置。

    参照系：分层约定「歧义消解归第2层」+ 「第2层必须看得见 MEL 的意图」
    （若第2层在翻译之后，它只看得到「调计量位置」，规则无处安放）。
    【注意】翻译在第3层 ⇒ 这里只需验「第2层不把让位的 MEL 带出去」。
    """
    scheme, outcome = _apply(
        BASE,
        [_rec('met_end_pos', 361.0)],
        satisfied=('met_end_pos',),          # MEL 让位
    )

    # MEL 被让位 ⇒ 不进保留集 ⇒ 第3层没东西可翻 ⇒ 计量位置不动
    assert scheme.selection.yielded.keys() == {'met_end_pos'}
    assert 'met_end_pos' not in scheme.target_values
    assert outcome.values['met_pos_1'] == pytest.approx(357.29)
    assert 'met_pos_1' not in outcome.landed


def test_empty_table_keeps_all_candidates_in_order():
    """**空表 ⇒ 不裁决** —— 保留集 = 原候选集，顺序不变（不接第2层时的行为）。

    参照系：``PriorityTable`` 的设计（次序是数据；表为空即无次序）。
    """
    recommendations = [
        _rec('met_end_pos', 361.0),
        _rec('pst_met_decomp_dist', 5.0),
        _rec('inj_spd_1', 45.0),
    ]

    scheme, outcome = _apply(BASE, recommendations)

    assert scheme.selection.kept == ('met_end_pos', 'pst_met_decomp_dist', 'inj_spd_1')
    assert scheme.selection.yielded == {}
    assert scheme.selection.deferred == {}
    # MEL 照常翻译成决策量（先定 ML，再确定 MEL）
    assert outcome.values['met_pos_1'] == pytest.approx(357.5)


def test_trace_records_deferred_candidates():
    """暂缓也要留痕 —— 否则留痕答不出「它为什么没落地」。

    参照系：``StrategyDecision.to_trace`` 的留痕完整性口径。
    """
    scheme, _outcome = _apply(
        BASE,
        [_rec('inj_spd_1', 45.0), _rec('HOLD', 4.0), _rec('cool_t', 18.0)],
        strategy=ScenarioStrategy(max_items=1),
    )

    assert len(scheme.selection.kept) == 1
    assert scheme.selection.deferred
    trace = scheme.selection.to_trace()
    assert trace['deferred'] == dict(scheme.selection.deferred)
    assert set(trace['deferred']) == set(scheme.selection.deferred)


def test_priority_table_is_the_only_source_of_order():
    """次序**只来自数据** —— 换一张表，保留集随之改变。

    参照系：``decide_adjustment`` 模块红线「本模块不内置任何业务次序」。
    """
    table = priority_table_from_mapping(
        {'met_end_pos': 1, 'pst_met_decomp_dist': 2},
        reasons={'met_end_pos': '充填成形优先', 'pst_met_decomp_dist': '松退次之'},
    )

    scheme, _outcome = _apply(
        BASE,
        [_rec('pst_met_decomp_dist', 5.0), _rec('met_end_pos', 361.0)],
        strategy=ScenarioStrategy(priority_table=table, max_items=None),
    )

    assert scheme.selection.kept == ('met_end_pos', 'pst_met_decomp_dist')
    assert scheme.selection.order == ('met_end_pos', 'pst_met_decomp_dist')


# --- 候选集（进第2层之前的准备）--------------------------------------------


def test_candidates_drop_only_non_suggestions():
    """候选集只剔「**根本不算建议**」的条目 —— 无目标值 / 同字段重复。

    参照系：``decide_adjustment.collect_candidates`` 的候选口径：
    **不做业务筛选** —— 「本轮该不该调这个字段」归场景策略（白名单 / 禁入清单）
    在裁决层判；本函数只保证每条候选**结构完整**（有目标值、字段不重复）。
    「本机有没有这个字段的值」也不在这里判（本层不读参数集 ⇒
    是工艺量、但本机没值也照样进）。
    """
    candidates = collect_candidates([
        _rec('inj_spd_1', 45.0),      # 有目标值 ⇒ 进
        _rec('HOLD', None),           # 没有推荐值 ⇒ 不进
        _rec('inj_spd_1', 50.0),      # 同字段重复 ⇒ 取首次
    ])

    assert candidates.names == ('inj_spd_1',)
    assert candidates.targets == {'inj_spd_1': 45.0}


def test_layer2_does_not_check_local_value_presence():
    """**第2层不判「这台机有没有这个字段的值」** —— 规则筛选 ≠ 参数校验。

    参照系：分层约定「第2层只按调机策略筛规则，不掺合参数」——
    第2层不读参数集 ⇒ 「本机有没有值」与「是不是工艺量」分开看。

    ⇒ ``inj_spd_2`` 是**工艺量**、但不在本机基线里 ⇒ 照常进候选、照常落地；
    第3层也**不做存在性兜底**（兜底 = 掩饰错误）。
    """
    candidates = collect_candidates([_rec('inj_spd_2', 45.0)])   # inj_spd_2 ∉ BASE

    # 第2层照样把它当候选
    assert candidates.names == ('inj_spd_2',)

    scheme = judge_candidates(candidates)
    outcome = build_adjusted_params(BASE, scheme)

    # 第3层：照写（不剔除、不留痕）
    assert outcome.values['inj_spd_2'] == pytest.approx(45.0)
    assert 'inj_spd_2' in outcome.landed
    assert not any('inj_spd_2' in item for item in outcome.unresolved)


def test_outside_fields_enter_candidates_and_yield():
    """**表外字段**（工艺参数记录表未定义的字段，如 ``IPOS``）**进候选**，
    由**场景策略**判让位 —— 不在白名单 ⇒ 「本场景不允许」。

    参照系：候选准入**不做业务筛选** ⇒ 「本轮该不该调」由 ``allowed_params`` 判；
    表外字段不在任何场景的白名单里 ⇒ 一律让位并留痕，不静默丢弃。
    """
    candidates = collect_candidates([
        _rec('inj_spd_1', 45.0),  # 工艺量 ⇒ 进
        _rec('IPOS', 1.0),        # 表外字段 ⇒ 也进（字段名原样保留）
        _rec('CUSION', 2.0),      # 表外字段 ⇒ 也进
    ])

    assert candidates.names == ('inj_spd_1', 'IPOS', 'CUSION')
    assert candidates.targets == {'inj_spd_1': 45.0, 'IPOS': 1.0, 'CUSION': 2.0}

    # 裁决层：白名单外 ⇒ 让位 + 留痕（不是「悄悄丢掉」）
    scheme = judge_candidates(
        candidates,
        strategy=ScenarioStrategy(
            scenario_code='test_outside',
            allowed_params=('inj_spd_1',),
            max_items=1,
        ),
    )

    assert scheme.selection.kept == ('inj_spd_1',)
    assert set(scheme.selection.yielded) == {'IPOS', 'CUSION'}
    # 让位项不进 target_values ⇒ 不会流到落地
    assert scheme.target_values == {'inj_spd_1': 45.0}


def test_outside_fields_yield_via_unlandable_channel():
    """**表外字段**在**白名单留空**的场景里也让位 —— 不依赖场景配置。

    参照系：表外字段（工艺参数记录表未定义的字段）由裁决层的 ``yield_criteria``
    的 ``YIELD_UNLANDABLE`` 类判「本轮落不了地」⇒ 让位留痕；白名单留空（= 不限制）的场景同样生效。
    """
    candidates = collect_candidates([
        _rec('inj_spd_1', 45.0),
        _rec('IPOS', 1.0),
    ])

    scheme = judge_candidates(
        candidates,
        strategy=ScenarioStrategy(
            scenario_code='test_no_whitelist',
            allowed_params=(),          # 白名单留空 = 不限制
            max_items=1,
        ),
    )

    assert scheme.selection.kept == ('inj_spd_1',)
    assert 'IPOS' in scheme.selection.yielded
    # 让位项不进 target_values ⇒ 不会流到落地
    assert scheme.target_values == {'inj_spd_1': 45.0}


# --- 场景层（场景策略的落点）-------------------------------------------------

#: 带 VPTL 的基线 —— 充填量比例解算需要注射行程（``ML_N − VPTL``）
FILL_BASE = {
    'met_stg': 1,
    'met_pos_1': 357.29,
    'vps_pos': 300.0,
    'pst_met_decomp_dist': 3.5,
    'met_end_pos': 360.79,
    'inj_spd_1': 50.0,
    'cool_t': 15.0,
}

#: FILL_BASE 的当前注射行程（357.29 − 300.0）
CURRENT_STROKE = 57.29


def test_knob_chain_leads_the_order():
    """场景旋钮链把充填成形提到最前。

    参照系：``ScenarioStrategy.knob_chain`` —— 场景是**轮次级**策略，
    排在字段级优先级之前；次序仍然来自**数据**，不在代码里。
    """
    table = priority_table_from_mapping(
        {'pst_met_decomp_dist': 1, 'met_end_pos': 2},
        reasons={'pst_met_decomp_dist': '松退优先', 'met_end_pos': '终止位置次之'},
    )
    scenario = ScenarioStrategy(
        scenario_code='filling_first',
        knob_chain=(KnobStep(param='met_end_pos'),),
        # 白名单**显式留空** = 不限制（不写则准入范围由旋钮链派生）
        allowed_params=(),
        # 不限名额 —— **显式写出**：本用例要看**两个候选都保留**时的次序
        # （场景名额的默认值是 1，不显式放开就只剩一个，看不出次序）
        max_items=None,
        reason='充填成形优先',
        priority_table=table,
    )

    scheme, _outcome = _apply(
        BASE,
        [_rec('pst_met_decomp_dist', 5.0), _rec('met_end_pos', 361.0)],
        strategy=scenario,
    )

    assert scheme.selection.kept == ('met_end_pos', 'pst_met_decomp_dist')
    assert scheme.selection.scenario_code == 'filling_first'
    assert '场景优先' in scheme.selection.kept_reasons['met_end_pos']


def test_scenario_allowed_params_yield_the_rest():
    """准入白名单外的候选**让位**，且理由与「目标已达成」可分辨。

    参照系：``judge_candidates`` 的准入口径（第 2 条）。
    """
    scenario = ScenarioStrategy(
        scenario_code='filling_first',
        allowed_params=('met_end_pos',),
        reason='充填成形优先',
    )

    scheme, outcome = _apply(
        BASE,
        [_rec('met_end_pos', 361.0), _rec('inj_spd_1', 45.0)],
        strategy=scenario,
    )

    assert scheme.selection.kept == ('met_end_pos',)
    assert 'inj_spd_1' in scheme.selection.yielded
    assert '本场景不允许' in scheme.selection.yielded['inj_spd_1']
    # 让位是真不做：值保持旧值
    assert outcome.values['inj_spd_1'] == pytest.approx(50.0)


def test_scenario_max_items_limits_kept_items():
    """场景名额限定**保留项个数** —— 超出名额的暂缓并留痕。

    参照系：``judge_candidates`` 的名额口径（第 4 条）。
    """
    scenario = ScenarioStrategy(scenario_code='filling_first', max_items=1)

    scheme, _outcome = _apply(
        BASE,
        [_rec('inj_spd_1', 45.0), _rec('cool_t', 18.0)],
        strategy=scenario,
    )

    assert len(scheme.selection.kept) == 1
    assert len(scheme.selection.deferred) == 1
    assert '本轮名额已满 ⇒ 暂缓' in scheme.selection.deferred['cool_t']


def test_kept_reasons_record_the_basis():
    """保留项也带**依据** —— 否则反馈回来只能证伪「调了这些量」。

    参照系：``StrategyDecision.kept_reasons`` 的留痕完整性口径。
    """
    table = priority_table_from_mapping(
        {'met_end_pos': 1},
        reasons={'met_end_pos': '充填成形优先'},
    )

    scheme, _outcome = _apply(
        BASE,
        [_rec('met_end_pos', 361.0)],
        strategy=ScenarioStrategy(priority_table=table, max_items=None),
    )

    assert scheme.selection.kept_reasons['met_end_pos'] == '充填成形优先'
    assert 'kept_reasons' in scheme.selection.to_trace()


def test_no_scenario_keeps_previous_behavior():
    """**无场景 ⇒ 行为与「不接第2层」完全一致**（空表 ⇒ 全保留、原序）。

    参照系：``judge_candidates`` 的「无场景」口径。
    """
    scheme, _outcome = _apply(BASE, [_rec('met_end_pos', 361.0), _rec('pst_met_decomp_dist', 5.0)])

    assert scheme.selection.scenario_code == ''
    assert scheme.selection.kept == ('met_end_pos', 'pst_met_decomp_dist')
    assert scheme.selection.kept_reasons == {}
    assert scheme.selection.yielded == {}


# --- 充填量目标（按重量比例重算行程）---------------------------------


def test_fill_target_scales_stroke_by_weight_ratio():
    """充填量目标 = 当前行程 × 重量比；落点是末段计量位置。

    参照系：``consistent_params.resolve_fill_target`` 的物理口径（行程 ∝ 充填量 ∝ 重量）。
    """
    target = resolve_fill_target(FILL_BASE, target_weight=110.0, actual_weight=100.0)

    assert target is not None
    assert target.field_name == 'met_pos_1'
    assert target.ratio == pytest.approx(1.1)
    assert target.current_stroke == pytest.approx(CURRENT_STROKE)
    assert target.target_value == pytest.approx(300.0 + CURRENT_STROKE * 1.1)


def test_fill_target_without_data_returns_none():
    """缺数据 ⇒ 返回 ``None``（回落口径：不臆造），不静默算个假的。

    参照系：``anchors`` 模块的回落约定。
    """
    # 实测重量非正
    assert resolve_fill_target(FILL_BASE, target_weight=110.0, actual_weight=0) is None
    # 缺 VPTL / 缺当前 ML_N
    assert resolve_fill_target(
        {'met_stg': 1, 'met_pos_1': 357.29}, target_weight=110.0, actual_weight=100.0
    ) is None


def test_fill_target_replaces_mel_delta():
    """有充填量目标 ⇒ **不走 MEL 增量**，直接落行程目标值。

    参照系：第3层的充填量目标口径（两种口径互斥）；第2层只把**口径**带出来。
    """
    scenario = ScenarioStrategy(
        scenario_code='filling_first',
        target_modes={'met_end_pos': FILL_RATIO_MODE},
    )
    # 造反馈，实测制品重量放在观察项里，制品总重放在模具上下文里
    # 【注意】反馈过 ``select_defect`` 整理，与生产链路同一步
    feedback = select_defect({
        'observations': [
            {'param_key': 'actual_product_weight', 'value': 100.0},
        ],
    })
    mold_info = {'total_product_weight': 110.0}
    fields = _fields(feedback, mold_info)

    scheme, outcome = _apply(
        FILL_BASE,
        [_rec('met_end_pos', 361.0)],
        strategy=scenario,
        fields=fields,
        feedback=feedback,
        mold_info=mold_info,
    )

    # 第2层：只交「MEL 原始目标值 + 口径」，**不翻值**
    assert scheme.target_values == {'met_end_pos': 361.0}
    assert scheme.target_modes == {'met_end_pos': FILL_RATIO_MODE}
    assert 'met_end_pos' in scheme.kept
    # 第3层：按比例口径落行程目标值
    assert outcome.values['met_pos_1'] == pytest.approx(300.0 + CURRENT_STROKE * 1.1)
    assert outcome.fill_target is not None
    assert outcome.fill_target.ratio == pytest.approx(1.1)
    assert 'met_pos_1' in outcome.landed


def test_without_fill_target_mel_uses_delta():
    """无充填量目标 ⇒ 回落 MEL 增量口径（旧 MEL + ΔMEL）。

    参照系：``consistent_params.resolve_mel_target`` 的两步式推算。
    """
    scheme, outcome = _apply(FILL_BASE, [_rec('met_end_pos', 361.0)])

    assert scheme.target_values == {'met_end_pos': 361.0}
    assert outcome.values['met_pos_1'] == pytest.approx(357.5)
    assert outcome.fill_target is None


def test_layer2_gives_direction_not_landed_values():
    """**第2层只给「方向 + 口径」，不求落地值**。

    参照系：分层约定「**改成多少归第3层**」—— 第2层不碰参数
    ⇒ ``MEL`` 只以「原始目标值 + 口径」的形式带出去，不翻成计量位置。
    """
    scheme, _outcome = _apply(BASE, [_rec('met_end_pos', 361.0)])

    # MEL 保留 ⇒ 带的是「原始目标值 + 口径」，不是「已翻好的计量位置」
    assert 'met_end_pos' in scheme.kept
    assert scheme.target_values == {'met_end_pos': 361.0}
    assert scheme.target_modes == {}


def test_layer2_carries_original_values_of_plain_fields():
    """**非派生量**的目标值是绝对值 ⇒ 第2层原样带出。

    参照系：分层约定「第2层只交**原始目标值**」—— 换算归第3层，
    但绝对值本来就可直接落地。
    """
    scheme, outcome = _apply(BASE, [_rec('pst_met_decomp_dist', 5.0)])

    assert scheme.target_values == {'pst_met_decomp_dist': 5.0}
    assert 'met_end_pos' not in scheme.target_values
    assert outcome.values['pst_met_decomp_dist'] == pytest.approx(5.0)


# --- 场景判定（第2层的入口：这一轮属于哪类情形）-------------------------------


#: 「充填成形优先」触发条件（短射 + 充填不足：实测重量 < 目标重量）
#:
#: 【注意】条件按**键或点号路径**引用字段取值表；重量差用**字段间比较**
#: （``value_field``）⇒ 两个原料在求值那一刻才比，不落中间量。
FILLING_CONDITIONS = [
    {'field': 'defect_code', 'operator': 'in_set', 'value': ('SHORTSHOT',)},
    {'field': 'observation.actual_product_weight',
     'operator': 'lt',
     'value_field': 'mold.total_product_weight'},
]


def _feedback(defect='SHORTSHOT', actual_weight=None):
    """构造一份**已整理**的反馈，含缺陷码与实测观察。

    【注意】过 ``select_defect`` 整理，与生产链路同一步。
    """
    observations = []
    if actual_weight is not None:
        observations.append({'param_key': 'actual_product_weight', 'value': actual_weight})
    return select_defect({
        'defects': [{'keyword_name': defect, 'level': 'low'}] if defect else [],
        'observations': observations,
    })


def test_fields_flatten_defect_and_keep_containers():
    """字段取值表 = **已定结论平铺** + **容器保留一层**。

    【注意】**缺陷码是单值**（本轮处理对象就是明确的一条）⇒ 它与
    ``defect_level`` **一一对应**（只有明确的缺陷才有对应的程度）；
    **段内原样交出**（观测不预选字段）⇒ 取哪几个由条件决定；
    差值型判据（充填缺口）**不入表** ⇒ 只为具体判据服务。

    参照系：``services/optimize_chain/decide_adjustment.py`` 的 ``collect_fields``。
    """
    fields = _fields(
        _feedback(actual_weight=95.0),
        {'total_product_weight': 100.0},
    )

    # 已定结论平铺在顶层
    assert fields['defect_code'] == 'SHORTSHOT'
    assert fields['defect_level'] == 'low'
    # 容器保留一层，段内只有**原料**（不多不少）
    assert fields['observation']['actual_product_weight'] == pytest.approx(95.0)
    assert fields['mold']['total_product_weight'] == pytest.approx(100.0)
    assert set(fields['observation']) == {'actual_product_weight'}
    assert set(fields['mold']) == {'total_product_weight'}
    # 差值只为具体判据服务 ⇒ **不入字段取值表**
    assert 'fill_gap' not in fields


def test_missing_observation_blocks_the_scenario():
    """**缺数据 ⇒ 条件不成立**（不臆造）⇒ 落回更宽松的场景。

    参照系：``match_conditions`` 的「缺数据不命中」口径。
    """
    fields = _fields(_feedback(), {'total_product_weight': 100.0})

    assert 'actual_product_weight' not in fields['observation']
    assert match_conditions(FILLING_CONDITIONS, fields) is False


def test_conditions_are_and_semantics():
    """条件是 **AND**：缺一条不成立 ⇒ 场景不命中。

    参照系：``match_conditions`` 的 AND 口径。
    """
    # 缺陷对、但重量达标（无缺口）⇒ 不命中
    fields = _fields(
        _feedback(actual_weight=105.0),
        {'total_product_weight': 100.0},
    )
    assert match_conditions(FILLING_CONDITIONS, fields) is False

    # 重量有缺口、但缺陷不对 ⇒ 不命中
    fields = _fields(
        _feedback(defect='FLASH', actual_weight=95.0),
        {'total_product_weight': 100.0},
    )
    assert match_conditions(FILLING_CONDITIONS, fields) is False


def test_decide_strategy_picks_the_first_matched():
    """命中多条 ⇒ 取**第一条**（最具体优先，排序由调用方保证）。

    参照系：``decide_strategy`` 的「取第一条而非合并」口径。
    """
    default_spec = ScenarioStrategy(scenario_code='default_one_adjust', conditions=(), max_items=1)
    filling_spec = ScenarioStrategy(
        scenario_code='filling_first',
        conditions=tuple(FILLING_CONDITIONS),
        knob_chain=(KnobStep(param='met_end_pos'),),
        max_items=1,
        target_modes={'met_end_pos': FILL_RATIO_MODE},
    )

    fields = _fields(
        _feedback(actual_weight=95.0),
        {'total_product_weight': 100.0},
    )
    other = _fields(
        _feedback(defect='FLASH', actual_weight=95.0),
        {'total_product_weight': 100.0},
    )

    # 候选已按「归属 → 优先级」排好序：更具体的在前
    strategy, _notes = decide_strategy([filling_spec, default_spec], fields)
    assert strategy is filling_spec
    # 没有短射 ⇒ 只有默认口径命中
    strategy, _notes = decide_strategy([filling_spec, default_spec], other)
    assert strategy is default_spec
    # 清单里没有兜底场景 ⇒ 无法决策 ⇒ 显式失败（生产路径上不会发生）
    with pytest.raises(RuntimeError):
        decide_strategy([filling_spec], other)


def test_empty_scenario_list_is_a_contract_violation():
    """**场景清单为空 ⇒ 契约违规** —— 显式失败，不静默给空方案。

    参照系：``decide_strategy`` 的「必有决策」（兜底场景恒命中 ⇒ 清单恒非空）。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHORTSHOT'),
        current_params={'inj_pres_1': 60.0},
    )
    with patch.object(
        _decide_adjustment_mod, 'sorted_scenario_strategies', return_value=(),
    ):
        with pytest.raises(RuntimeError):
            build_adjustment_scheme([_rec('inj_pres_1', 55.0)], ctx)


def test_unknown_operator_does_not_match():
    """**未知操作符 ⇒ 不命中**（不猜）—— 条件写错时表现为「策略没生效」。

    参照系：``match_conditions`` 的「未知操作符不命中」口径。
    """
    fields = _fields(
        _feedback(actual_weight=95.0),
        {'total_product_weight': 100.0},
    )

    assert match_conditions(
        [{'field': 'defect_code', 'operator': 'starts_with', 'value': 'SHORT'}],
        fields,
    ) is False


# --- 优先级裁决（不经过方向求解的纯机制口径）---------------------------------


def test_satisfied_candidate_yields_with_trace():
    """参照系（业务口径）：目标已达成的项让位，且让位可追溯。"""
    table = priority_table_from_mapping(
        {'met_end_pos': 1, 'hold_pres_1': 2},
        reasons={'hold_pres_1': '充填量已达标'},
        groups={'met_end_pos': 'filling', 'hold_pres_1': 'holding'},
    )

    selection = judge_candidates(
        collect_candidates([_rec('hold_pres_1', 1.0), _rec('met_end_pos', 2.0)]),
        strategy=ScenarioStrategy(priority_table=table, max_items=None),
        satisfied=['hold_pres_1'],
    ).selection

    assert selection.kept == ('met_end_pos',)
    assert 'hold_pres_1' in selection.yielded
    assert '充填量已达标' in selection.yielded['hold_pres_1']
    assert selection.to_trace()['yielded']


def test_candidate_beyond_quota_is_deferred_not_dropped():
    """参照系（业务口径）：名额用满时，多余项暂缓并留痕，不静默丢弃。"""
    table = priority_table_from_mapping(
        {'met_end_pos': 1, 'inj_spd_1': 2, 'hold_pres_1': 3},
    )

    selection = judge_candidates(
        collect_candidates([
            _rec('hold_pres_1', 1.0),
            _rec('inj_spd_1', 2.0),
            _rec('met_end_pos', 3.0),
        ]),
        strategy=ScenarioStrategy(priority_table=table, max_items=2),
    ).selection

    assert selection.kept == ('met_end_pos', 'inj_spd_1')
    assert selection.deferred == {'hold_pres_1': '本轮名额已满 ⇒ 暂缓'}
    # 三项一个都不能少：暂缓项仍在完整次序里
    assert selection.order == ('met_end_pos', 'inj_spd_1', 'hold_pres_1')


# --- 场景守卫（代码可判定的前置条件）----------------------------------------


def test_holding_disabled_judges_by_hold_time_only():
    """**保压未开启只看保压时间** —— 保压时间为 0 即代表未加保压。

    参照系：``guards.holding_disabled`` 的取值规则（三类取值）。
    """
    # 有段保压时间 > 0 ⇒ 保压已开启 ⇒ 放行
    assert holding_disabled({'current': {'hold_t_1': 3.0}}) is None
    # 各段都是 0 ⇒ 未加保压 ⇒ 拦下，并给出原因
    reason = holding_disabled({'current': {'hold_t_1': 0.0, 'hold_t_2': 0.0}})
    assert reason and '保压未开启' in reason
    # 各段都没值 ⇒ 无从判「未开启」⇒ 放行（缺值不是「未加保压」的证据）
    assert holding_disabled({'current': {'hold_t_1': None, 'hold_t_2': None}}) is None


def test_guard_blocks_scenario_and_falls_through():
    """**守卫不通过 ⇒ 本场景不适用** —— 跳到下一条场景，落选原因进决策说明。

    参照系：``decide_strategy`` 的「守卫在命中条件之后再判」口径。
    """
    guarded = ScenarioStrategy(
        scenario_code='shrinking_first',
        conditions=({
            'field': 'defect_code', 'operator': 'in_set', 'value': ('SHRINKAGE',),
        },),
        allowed_params=('hold_pres_1',),
        max_items=1,
        guard=holding_disabled,
    )
    fallback = ScenarioStrategy(
        scenario_code='default_one_adjust', conditions=(), max_items=1,
    )

    fields = {'defect_code': 'SHRINKAGE', 'current': {'hold_t_1': 0.0}}
    strategy, notes = decide_strategy([guarded, fallback], fields)
    assert strategy is fallback
    assert notes and 'shrinking_first' in notes[0]

    # 保压已开启 ⇒ 守卫放行 ⇒ 命中原场景
    opened = {'defect_code': 'SHRINKAGE', 'current': {'hold_t_1': 3.0}}
    strategy, _notes = decide_strategy([guarded, fallback], opened)
    assert strategy is guarded


def test_shrinking_scenario_skipped_when_holding_off():
    """**缩水轮次在保压未开启时落兜底场景** —— 白名单全是保压组，无从调起。

    参照系：``SCENARIO_STRATEGIES`` 里 ``shrinking_first`` 挂的守卫。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHRINKAGE'),
        current_params={'hold_t_1': 0.0, 'hold_t_2': 0.0},
    )
    scheme = build_adjustment_scheme([_rec('hold_pres_1', 45.0)], ctx)

    assert scheme.scenario_code == 'default_one_adjust'
    assert scheme.decision_notes and 'shrinking_first' in scheme.decision_notes[0]


def test_shrinking_scenario_kept_when_holding_on():
    """**保压已开启 ⇒ 照旧走补缩场景** —— 守卫不改变原有裁决结果。

    参照系：``SCENARIO_STRATEGIES`` 里 ``shrinking_first`` 的白名单与旋钮链。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHRINKAGE'),
        current_params={'hold_t_1': 6.0},
    )
    scheme = build_adjustment_scheme([_rec('hold_pres_1', 45.0)], ctx)

    assert scheme.scenario_code == 'shrinking_first'
    assert scheme.decision_notes == ()
    # 采纳理由随方案流转（回答「为什么选它」）
    assert '保压' in scheme.scenario_reason
    assert scheme.kept == ('hold_pres_1',)


def test_holding_candidate_yields_when_holding_off():
    """**保压没开 ⇒ 调保压的建议让位** —— 那套参数压根不存在。

    参照系：``guards.holding_veto`` + 裁决层的 ``yield_criteria`` 的 ``YIELD_UNLANDABLE`` 类。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHRINKAGE'),
        current_params={'hold_t_1': 0.0, 'hold_t_2': 0.0},
    )
    scheme = build_adjustment_scheme([_rec('hold_pres_1', 45.0)], ctx)

    # 补缩场景被守卫拦下 ⇒ 落兜底场景
    assert scheme.scenario_code == 'default_one_adjust'
    # 保压候选让位，且留痕答得出为什么
    assert scheme.yielded['hold_pres_1'] == '保压未开启 ⇒ 本轮不适用'
    assert scheme.kept == ()


def test_holding_candidate_kept_when_holding_on():
    """**保压开着 ⇒ 保压候选照旧可调** —— 判据不误伤正常路径。

    参照系：``guards.holding_veto`` 的「保压已开启 ⇒ 空映射」。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHRINKAGE'),
        current_params={'hold_t_1': 6.0},
    )
    scheme = build_adjustment_scheme([_rec('hold_pres_1', 45.0)], ctx)

    assert scheme.scenario_code == 'shrinking_first'
    assert scheme.kept == ('hold_pres_1',)
    assert scheme.yielded == {}


# --- 补保压场景（保压未开启 ⇒ 先把保压时间补出来）--------------------------


def _holding_plan(steps=(5.49, 4.11)):
    """保压时间计划（各段目标保压时间）—— 「补保压」场景的目标值来源。"""
    return {'hold_stg': len(steps), 'base_time': sum(steps), 'steps': list(steps)}


def test_holding_enable_scenario_hit_when_holding_off():
    """**保压未开启 + 缩水 ⇒ 命中补保压场景** —— 目标值 = 重新推理的保压基线。

    参照系：``SCENARIO_STRATEGIES`` 里 ``holding_enable_first`` 的白名单与口径。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHRINKAGE'),
        current_params={'hold_t_1': 0.0, 'hold_t_2': 0.0},
        holding_plan=_holding_plan(),
    )
    scheme = build_adjustment_scheme([_rec('hold_pres_1', 45.0)], ctx)

    assert scheme.scenario_code == 'holding_enable_first'
    # 保留项是保压时间（保压压力不在本场景白名单 ⇒ 让位）
    assert scheme.kept == ('hold_t_1',)
    assert 'hold_pres_1' in scheme.yielded
    # 口径带出去（第3层按它解算目标值）
    assert scheme.target_modes == {'hold_t_1': 'holding_enable'}


def test_holding_enable_scenario_skipped_when_holding_on():
    """**保压已开启 ⇒ 照旧走补缩场景** —— 不重复补保压。

    参照系：``guards.holding_enable_applicable`` 的「保压已开启 ⇒ 拦下」。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHRINKAGE'),
        current_params={'hold_t_1': 6.0},
        holding_plan=_holding_plan(),
    )
    scheme = build_adjustment_scheme([_rec('hold_pres_1', 45.0)], ctx)

    assert scheme.scenario_code == 'shrinking_first'
    assert scheme.kept == ('hold_pres_1',)


def test_holding_enable_scenario_skipped_without_plan():
    """**算不出保压时间计划 ⇒ 本场景不适用** —— 没有目标值就无从落地。

    参照系：``guards.holding_plan_ready`` 的取值规则（缺计划 ⇒ 拦下）。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHRINKAGE'),
        current_params={'hold_t_1': 0.0, 'hold_t_2': 0.0},
    )
    scheme = build_adjustment_scheme([_rec('hold_pres_1', 45.0)], ctx)

    # 两条保压路径都不适用 ⇒ 落兜底场景（与本轮改动前一致）
    assert scheme.scenario_code == 'default_one_adjust'
    assert scheme.decision_notes
    assert any('holding_enable_first' in note for note in scheme.decision_notes)


def test_holding_enable_candidate_not_unlandable():
    """**补保压场景自带候选不受让位约束** —— 保压没开正是它要解决的事。

    参照系：``guards.holding_veto`` 的 ``exempt_fields`` 豁免通道。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHRINKAGE'),
        current_params={'hold_t_1': 0.0, 'hold_t_2': 0.0},
        holding_plan=_holding_plan(),
    )
    scheme = build_adjustment_scheme([_rec('hold_pres_1', 45.0)], ctx)

    assert 'hold_t_1' not in scheme.yielded
    assert scheme.kept == ('hold_t_1',)


def test_decision_status_backfill_is_caller_side():
    """回填裁决状态是**调用方**的事 —— 第2层入口不改入参。

    参照系：``build_adjustment_scheme`` 的「只返回、不改入参」契约；
    回填出口 ``apply_decision_status`` 独立暴露。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHRINKAGE'),
        current_params={'hold_t_1': 6.0},
    )
    recommendations = [_rec('hold_pres_1', 45.0)]

    scheme = build_adjustment_scheme(recommendations, ctx)

    # 校验第2层入口没改建议条目，回填由调用方显式做
    assert 'decision_status' not in recommendations[0]

    apply_decision_status(recommendations, scheme.selection)
    assert recommendations[0]['decision_status'] == 'adopted'
    assert recommendations[0]['decision_reason']


# --- 场景清单（短射场景的调机对象与次序）------------------------------------


def test_shortshot_keeps_injection_speed():
    """**短射场景保留充填速度** —— 胶量端调过仍短射时，提速是充填阶段的抓手。

    参照系：``SCENARIO_STRATEGIES`` 里 ``filling_first`` 的白名单与旋钮链。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHORTSHOT', actual_weight=95.0),
        mold_info={'total_product_weight': 100.0},
        current_params={'inj_spd_1': 50.0},
    )
    scheme = build_adjustment_scheme([_rec('inj_spd_1', 55.0)], ctx)

    assert scheme.scenario_code == 'filling_first'
    assert scheme.kept == ('inj_spd_1',)
    assert scheme.target_values == {'inj_spd_1': 55.0}


def test_shortshot_without_weight_keeps_injection_speed():
    """**缺重量口径的短射轮次也保留充填速度** —— 另一条短射场景同口径。

    参照系：``SCENARIO_STRATEGIES`` 里 ``filling_stage_first`` 的白名单与旋钮链。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHORTSHOT'),
        current_params={'inj_spd_1': 50.0},
    )
    scheme = build_adjustment_scheme([_rec('inj_spd_1', 55.0)], ctx)

    assert scheme.scenario_code == 'filling_stage_first'
    assert scheme.kept == ('inj_spd_1',)


def test_shortshot_prefers_material_end_over_injection_speed():
    """**胶量端排在充填速度之前** —— 充填量不足先补料，不是先提速。

    参照系：``SCENARIO_STRATEGIES`` 里 ``filling_first`` 的旋钮链次序。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHORTSHOT', actual_weight=95.0),
        mold_info={'total_product_weight': 100.0},
        current_params={'inj_spd_1': 50.0},
    )
    scheme = build_adjustment_scheme(
        [_rec('inj_spd_1', 55.0), _rec('met_end_pos', 361.0)], ctx)

    assert scheme.kept == ('met_end_pos',)
    # 充填速度在本场景可调 ⇒ 名额满时是**暂缓**，不是让位
    assert 'inj_spd_1' in scheme.selection.deferred


def test_shortshot_prefers_injection_speed_over_injection_time():
    """**充填速度排在注射时间之前** —— G3 让位方向：时间让位给速度。

    参照系：``anchors.FREEDOM_YIELDS``（``inj_t`` 让位给 ``inj_spd_1``）
    与 ``filling_stage_first`` 的旋钮链次序。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='SHORTSHOT'),
        current_params={'inj_spd_1': 50.0},
    )
    scheme = build_adjustment_scheme(
        [_rec('inj_t', 1.5), _rec('inj_spd_1', 55.0)], ctx)

    assert scheme.scenario_code == 'filling_stage_first'
    assert scheme.kept == ('inj_spd_1',)


# --- 补充字段（整体料筒温度）------------------------------------------------


def test_supplement_field_is_not_vetoed_as_unlandable():
    """**补充字段**（表外字段，但第3层有落地策略）不判「本轮落不了地」。

    整体料筒温度（``BT``）在工艺参数表里没有对应列，但第3层会把它**展开到各段**
    ⇒ 不该被「表外字段 ⇒ 本轮落不了地」判死。

    参照系：``guards.outside_field_veto`` 的豁免通道 +
    ``anchors.LANDABLE_SUPPLEMENT_FIELDS``。
    """
    candidates = collect_candidates([
        _rec('inj_spd_1', 45.0),
        _rec('BT', -2.0),
    ])

    scheme = judge_candidates(
        candidates,
        strategy=ScenarioStrategy(
            scenario_code='test_supplement_field',
            allowed_params=('inj_spd_1', 'BT'),
            max_items=2,
        ),
    )

    assert 'BT' in scheme.kept
    assert scheme.target_values['BT'] == -2.0


def test_supplement_field_still_yields_when_not_in_whitelist():
    """**白名单仍然管得住补充字段** —— 场景没列它 ⇒ 照样让位。

    参照系：让位位次 —— 准入判据在「落不了地」判据**之前**。
    """
    candidates = collect_candidates([
        _rec('inj_spd_1', 45.0),
        _rec('BT', -2.0),
    ])

    scheme = judge_candidates(
        candidates,
        strategy=ScenarioStrategy(
            scenario_code='test_without_supplement_field',
            allowed_params=('inj_spd_1',),
            max_items=2,
        ),
    )

    assert 'BT' not in scheme.kept
    assert 'BT' in scheme.selection.yielded


def test_burn_prefers_overall_barrel_temperature():
    """**烧焦 ⇒ 熔温优先** —— 整体料筒温度排旋钮链首位，且带「料筒温度组」口径。

    参照系：``SCENARIO_STRATEGIES`` 里 ``burn_first`` 的旋钮链与口径声明。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='BURN'),
        current_params={'brl_temp_1': 230.0},
    )
    scheme = build_adjustment_scheme([_rec('BT', -2.0)], ctx)

    assert scheme.scenario_code == 'burn_first'
    assert scheme.kept == ('BT',)
    assert scheme.target_modes['BT'] == BRT_GROUP_MODE


def test_burn_barrel_temperature_expands_to_segments():
    """**整体料筒温度 ⇒ 各段同量下调** —— 一条链跑通（第2层 → 第3层）。

    参照系：料筒温度呈递进状态 ⇒ 各段同量增减 ⇒ 段间差值保持不变。
    """
    ctx = AdjustmentContext(
        feedback=_feedback(defect='BURN'),
        current_params={'brl_temp_1': 230.0},
    )
    baseline = {
        'brl_temp_stg': 5,          # 5 档 = 喷嘴 1 档 + 料筒 4 段
        'brl_temp_1': 230.0,
        'brl_temp_2': 220.0,
        'brl_temp_3': 210.0,
        'brl_temp_4': 200.0,
    }
    scheme = build_adjustment_scheme([_rec('BT', -2.0)], ctx)
    outcome = build_adjusted_params(baseline, scheme)

    assert scheme.kept == ('BT',)
    assert outcome.values['brl_temp_1'] == pytest.approx(228.0)
    assert outcome.values['brl_temp_2'] == pytest.approx(218.0)
    assert outcome.values['brl_temp_3'] == pytest.approx(208.0)
    assert outcome.values['brl_temp_4'] == pytest.approx(198.0)
    # 表外字段本身不落库（它没有参数列）
    assert 'BT' not in outcome.values


#: 外观类缺陷码 ⇒ 专属场景码（扁平化后直接写在场景清单里）
EXTERIOR_SCENARIO_CODES = {
    'WELDLINE': 'weldline_first',
    'AIRTRAP': 'airtrap_first',
    'TOPWHITE': 'topwhite_first',
    'MATERIALFLOWER': 'materialflower_first',
    'HARDDEMOLDING': 'harddemolding_first',
    'ABERRATION': 'aberration_first',
    'WATERRIPPLE': 'waterripple_first',
    'GATEMARK': 'gatemark_first',
    'SHADING': 'shading_first',
}


def test_knob_chain_stays_inside_the_declared_whitelist():
    """每个场景的旋钮链都落在自己的准入范围内。

    白名单未写 ⇒ 范围由链派生（天然一致）；显式写了白名单 ⇒ 链必须在其中，
    否则链上的旋钮会被「本策略不允许」挡掉（链形同虚设）。
    """
    for strategy in SCENARIO_STRATEGIES:
        chain = [step.param for step in strategy.knob_chain]
        assert len(chain) == len(set(chain)), f'{strategy.scenario_code} 链上有重复旋钮'
        if strategy.allowed_params is None:
            continue
        assert set(chain) <= set(strategy.allowed_params), strategy.scenario_code


def test_exterior_defects_hit_their_own_scenario():
    """9 个外观缺陷码 ⇒ 命中专属场景，而不是落进兜底。

    参照系：``SCENARIO_STRATEGIES`` 里按缺陷码展开的 9 条外观场景。
    """
    ordered = sorted(SCENARIO_STRATEGIES, key=lambda item: item.priority)
    for defect_code, scenario_code in EXTERIOR_SCENARIO_CODES.items():
        fields = _fields(_feedback(defect=defect_code))
        assert fields.get('defect_code') == defect_code
        strategy, _notes = decide_strategy(ordered, fields)
        assert strategy is not None
        assert strategy.scenario_code == scenario_code


def test_exterior_scenarios_declare_attribution():
    """9 个外观场景都带 4M 归因声明（根因域 + 该不该调参）。

    归因**只声明、不拦建议** ⇒ 这里只查声明齐全。
    """
    exterior = {
        item.scenario_code: item
        for item in SCENARIO_STRATEGIES
        if item.scenario_code in EXTERIOR_SCENARIO_CODES.values()
    }
    assert set(exterior) == set(EXTERIOR_SCENARIO_CODES.values())
    for scenario_code, strategy in exterior.items():
        assert strategy.attribution is not None, scenario_code
        assert strategy.attribution.domain in ('mold', 'machine', 'material', 'process')
        assert strategy.attribution.remedy, scenario_code
