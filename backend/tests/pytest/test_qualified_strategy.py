# -*- coding: utf-8 -*-
r"""合格态调机 · **策略层契约**。

背景：产品已合格 ⇒ **没有缺陷** ⇒ 缺陷驱动引擎（fuzzy / empirical）零产出
⇒ 候选**由调机策略自带**（``ScenarioStrategy.candidate_params``），
目标值由口径（``brl_temp_group_step_down`` = 料筒温度组递减步进）在第3层解算。

【注意】**合格与否只由 feedback.tuning_result 说了算** ——
「没有缺陷」「引擎零产出」都**不是**合格的判据（前者可能只是没填，
后者成因很多）⇒ 不得拿它们反推合格态。

【注意】**策略层不产建议值** —— 第2层只产「调哪个 + 什么口径」，
算式在第3层（见 ``services/optimize_chain/consistent_params.build_adjusted_params``）。

覆盖：
1. 合格态命中「省能耗」场景；非合格态不命中（合格与缺陷互斥）；
2. 算法零产出时场景自带候选；
3. ``brl_temp_group_step_down`` 口径：目标 = max(现值 − 步长, 材料推荐熔温, 材料下界)；
4. 缺当前值 / 缺材料熔温基准 ⇒ 不动该字段（不臆造），且被零落地守卫拦住；
5. 缺陷态回归：既有场景不被合格态场景抢；
6. **合格态判定只认 feedback**（「没有缺陷」≠「合格」；引擎零产出不改变判定）；
7. **省周期**（合格态 + 实测周期超出目标周期）：命中「省周期」场景，
   调机对象是冷却时间，口径带**物理下界**钳制；条件不满足时落回「省能耗」。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_qualified_strategy.py -q
"""
import pytest

from process.algorithms.common.material_physics import compute_cool_time
from process.services.optimize_chain.anchors import (
    BRT_GROUP_STEP_DOWN_MODE,
    BRT_GROUP_STEP_DOWN_STEP,
    COOL_TIME_STEP_DOWN_MODE,
    COOL_TIME_STEP_DOWN_RATIO,
)
from process.services.optimize_chain.decide_adjustment import (
    collect_candidates,
    collect_fields,
    decide_strategy,
    judge_candidates,
    sorted_scenario_strategies,
)
from process.services.optimize_chain.defect_selection import select_defect
from process.services.optimize_chain.context import AdjustmentContext
from process.services.optimize_chain.consistent_params import (
    build_adjusted_params,
    resolve_brl_temp_floor,
    resolve_brl_temp_group_step_down,
    resolve_brl_temp_reference,
    resolve_cool_time_floor,
    resolve_cool_time_step_down,
)


# 基线：一段注射压力 80 + 三段料筒温度（合格态省能耗的调机对象 = 料筒温度）
BASE = {
    'met_stg': 1,
    'met_pos_1': 357.29,
    'pst_met_decomp_dist': 3.5,
    'met_end_pos': 360.79,
    'inj_spd_1': 50.0,
    'inj_pres_1': 80.0,
    'hold_t_1': 3.0,
    'cool_t': 15.0,
    # 料筒温度：**总档数**（第 1 档是喷嘴）⇒ 3 段料筒
    'brl_temp_stg': 4,
    'brl_temp_1': 240.0,      # 高于推荐熔温 ⇒ 可降
    'brl_temp_2': 235.0,      # 高于推荐熔温 ⇒ 可降
    'brl_temp_3': 230.0,      # 已在推荐熔温 ⇒ 不动
}

#: 材料上下文（PP）—— 熔温基准：**推荐熔温** = 「偏高」的尺子，**最小熔温** = 硬下界
POLYMER = {
    'abbreviation': 'PP',
    'min_melt_temp': 200.0,
    'max_melt_temp': 280.0,
    'recommended_melt_temp': 230.0,
}


def _qualified_fields():
    """合格态字段取值表（本轮评价 = 合格 ⇒ 无缺陷）。

    【注意】上轮评价属**已定结论** ⇒ 落在 ``history`` 段。
    """
    return {'history': {'tuning_result': 'qualified'}}


def _apply(baseline, recommendations, *, context=None, **kwargs):
    """第2层定方案 → 第3层整合（与 service 层同一条链）。

    ``context`` = 第3层要的额外原料（``mold_info`` / ``polymer_info``）。
    """
    candidates = collect_candidates(recommendations)
    scheme = judge_candidates(candidates, **kwargs)
    return scheme, build_adjusted_params(baseline, scheme, **(context or {}))


def _qualified_scheme(baseline=BASE, *, context=None):
    """走完整一条链：命中合格态场景 → 裁决 → 整合。"""
    fields = _qualified_fields()
    scenario, _notes = decide_strategy(sorted_scenario_strategies(), fields)
    ctx = {'polymer_info': POLYMER}
    ctx.update(context or {})
    return _apply(baseline, [], strategy=scenario, fields=fields, context=ctx)


def test_qualified_scenario_matches():
    """合格态 ⇒ 命中「省能耗」场景。"""
    scenario, _notes = decide_strategy(sorted_scenario_strategies(), _qualified_fields())

    assert scenario is not None
    assert scenario.scenario_code == 'qualified_efficiency'


def test_non_qualified_does_not_match_qualified_scenario():
    """非合格态 ⇒ 不命中合格态场景（合格与缺陷互斥，两条策略不抢）。"""
    strategies = sorted_scenario_strategies()

    for result in ('unqualified', 'effective', 'unchanged', 'ineffective', None):
        fields = {
            'defect_code': 'SHORTSHOT',
            'observation': {'actual_product_weight': 100.0},
            'mold': {'total_product_weight': 110.0},
            'history': {'tuning_result': result} if result else {},
        }
        scenario, _notes = decide_strategy(strategies, fields)
        assert scenario.scenario_code != 'qualified_efficiency', result


def test_qualified_scenario_carries_its_own_candidate():
    """算法零产出 ⇒ 场景自带候选（第2层只产「调哪个」，不产建议值）。"""
    scheme, _outcome = _qualified_scheme()

    # 调机对象 = **整体料筒温度**（教材 CY-01 / CY-02：熔温偏高 ⇒ 降料筒温度）
    assert scheme.kept == ('BT',)
    # 场景候选**不带建议值** ⇒ 不进 target_values ⇒ 目标值由第3层按口径解算
    assert scheme.target_values == {}
    assert scheme.target_modes == {'BT': BRT_GROUP_STEP_DOWN_MODE}


def test_brl_temp_step_down_lowers_barrel_temp():
    """料筒温度组递减步进：目标 = max(现值 − 步长, 材料推荐熔温, 材料下界)。"""
    _scheme, outcome = _qualified_scheme()

    # 高于推荐熔温（230）的段各降一步
    assert outcome.values['brl_temp_1'] == pytest.approx(240.0 - BRT_GROUP_STEP_DOWN_STEP)
    assert outcome.values['brl_temp_2'] == pytest.approx(235.0 - BRT_GROUP_STEP_DOWN_STEP)
    assert 'brl_temp_1' in outcome.landed
    assert 'brl_temp_2' in outcome.landed
    # 已在推荐熔温的段**不动**（不静默写一个没变的目标值）
    assert outcome.values['brl_temp_3'] == pytest.approx(230.0)
    assert 'brl_temp_3' not in outcome.landed
    # 别的一律不动（合格态省能耗只动熔温，不碰充填与冷却）
    assert outcome.values['cool_t'] == pytest.approx(15.0)
    assert outcome.values['inj_pres_1'] == pytest.approx(80.0)
    assert outcome.values['inj_spd_1'] == pytest.approx(50.0)
    assert outcome.values['met_pos_1'] == pytest.approx(357.29)


def test_brl_temp_without_current_value_keeps_old():
    """缺当前值 ⇒ 不动该字段（不臆造），并被零落地守卫拦住。"""
    base = dict(BASE)
    base.pop('brl_temp_1')
    base.pop('brl_temp_2')

    _scheme, outcome = _qualified_scheme(base)

    assert 'brl_temp_1' not in outcome.values
    assert 'brl_temp_1' not in outcome.landed
    # 零落地 ⇒ 被守卫拦住（不会静默「什么都没调」）
    assert 'BT' in (outcome.landing_blocked or ())


def test_brl_temp_not_lowered_without_material_reference():
    """缺材料熔温基准 ⇒ 不知道什么算「偏高」⇒ 不降（缺数据不臆造）。"""
    _scheme, outcome = _qualified_scheme(context={'polymer_info': {'abbreviation': 'PP'}})

    assert outcome.values['brl_temp_1'] == pytest.approx(240.0)
    assert outcome.values['brl_temp_2'] == pytest.approx(235.0)
    assert not outcome.landed
    assert 'BT' in (outcome.landing_blocked or ())


def test_brl_temp_not_lowered_at_recommended_melt_temp():
    """已在材料推荐熔温 ⇒ 不偏高 ⇒ 不降（教材 CY-02「与 setup sheet 一致」）。"""
    base = dict(BASE, brl_temp_1=230.0, brl_temp_2=230.0, brl_temp_3=230.0)

    _scheme, outcome = _qualified_scheme(base)

    assert outcome.values['brl_temp_1'] == pytest.approx(230.0)
    assert not outcome.landed
    assert 'BT' in (outcome.landing_blocked or ())


def test_brl_temp_respects_material_floor():
    """材料下界高于推荐熔温时 ⇒ 下界优先（不降破材料窗口）。"""
    targets = resolve_brl_temp_group_step_down(
        {'brl_temp_1': 210.0},
        reference=230.0,
        floor=250.0,
    )

    # 下界（250）高于推荐熔温 ⇒ 目标被钳在 250 ⇒ 高于现值 ⇒ 不降
    assert targets == {}


def test_brl_temp_reference_and_floor_need_material_data():
    """材料熔温基准来自材料主数据 ⇒ 缺值就是缺基准（不臆造默认值）。"""
    assert resolve_brl_temp_reference(None) is None
    assert resolve_brl_temp_reference({'recommended_melt_temp': 0}) is None
    assert resolve_brl_temp_reference(POLYMER) == pytest.approx(230.0)

    assert resolve_brl_temp_floor(None) is None
    assert resolve_brl_temp_floor({'min_melt_temp': -1}) is None
    assert resolve_brl_temp_floor(POLYMER) == pytest.approx(200.0)


def test_defect_state_unaffected():
    """缺陷态回归：短射 + 重量不足 ⇒ 仍走 ``filling_first``（不被合格态场景抢）。"""
    fields = {
        'defect_code': 'SHORTSHOT',
        'observation': {'actual_product_weight': 100.0},
        'mold': {'total_product_weight': 110.0},
        'history': {'tuning_result': 'ineffective'},
    }

    scenario, _notes = decide_strategy(sorted_scenario_strategies(), fields)

    assert scenario.scenario_code == 'filling_first'


def test_qualified_is_judged_by_feedback_only():
    """**合格与否只由 feedback.tuning_result 说了算**。

    【注意】守卫「不得拿『引擎零产出』或『没有缺陷』反推合格态」：
    ① feedback 明确说合格 ⇒ 命中合格态场景；
    ② feedback **没说**合格（同样没有缺陷）⇒ 不命中；
    ③ 引擎零产出**不改变**判定 ⇒ 非合格 + 零产出 ⇒ 零保留项（由 service 层拒）。
    """
    strategies = sorted_scenario_strategies()

    # ① feedback 明确说合格 ⇒ 命中
    # 【注意】反馈过 ``select_defect`` 整理，与生产链路同一步
    fields = collect_fields(AdjustmentContext(
        feedback=select_defect({'defects': [], 'tuning_result': 'qualified'}),
    ))
    assert fields['history']['tuning_result'] == 'qualified'
    scenario, _notes = decide_strategy(strategies, fields)
    assert scenario.scenario_code == 'qualified_efficiency'

    # ② feedback 没说合格（「没有缺陷」≠「合格」）⇒ 不命中
    fields = collect_fields(AdjustmentContext(
        feedback=select_defect({'defects': []}),
    ))
    assert 'tuning_result' not in fields['history']
    scenario, _notes = decide_strategy(strategies, fields)
    assert scenario.scenario_code != 'qualified_efficiency'

    # ③ 引擎零产出不改变判定 ⇒ 非合格 + 零建议 ⇒ 零保留项（不会误入省能耗）
    scheme, _outcome = _apply(BASE, [], strategy=scenario, fields=fields)
    assert scheme.kept == ()


# --- 省周期（合格态 · 实测周期超出目标周期）---


def _cycle_fields(observed_cycle=30.0, target_cycle=25.0, thickness=3.0):
    """合格态 + 实测周期超出目标周期 + 有壁厚物理基准。"""
    feedback = select_defect({
        'defects': [],
        'observations': [{'param_key': 'cycle_time', 'value': observed_cycle}],
        'tuning_result': 'qualified',
    })
    return collect_fields(AdjustmentContext(
        feedback=feedback,
        mold_info={
            'target_cycle_time': target_cycle,
            'max_wall_thickness': thickness,
        },
    ))


def _cycle_scheme(baseline=BASE, *, context=None):
    """走完整一条链：命中省周期场景 → 裁决 → 整合。"""
    fields = _cycle_fields()
    scenario, _notes = decide_strategy(sorted_scenario_strategies(), fields)
    return _apply(baseline, [], strategy=scenario, fields=fields, context=context)


def test_cycle_over_target_is_compared_at_evaluation_time():
    """「实测周期 > 目标周期」用**两个原料直接比较**（``value_field``）。

    【注意】实测与目标**在求值这一刻才比**，不落字段取值表
    ⇒ 字段取值表里**没有** ``derived`` 这一段（同 ``filling_first`` 的重量判据）。
    """
    assert 'derived' not in _cycle_fields()
    # 实测没超目标 ⇒ 没有压缩空间 ⇒ 不命中省周期
    scenario, _notes = decide_strategy(
        sorted_scenario_strategies(), _cycle_fields(observed_cycle=24.0),
    )
    assert scenario.scenario_code != 'qualified_cycle_time'
    # 缺任一项 ⇒ 比较做不了 ⇒ 不命中
    for fields in (_cycle_fields(observed_cycle=None), _cycle_fields(target_cycle=None)):
        scenario, _notes = decide_strategy(sorted_scenario_strategies(), fields)
        assert scenario.scenario_code != 'qualified_cycle_time'


def test_cycle_scenario_matches_when_cycle_exceeds_target():
    """合格态 + 周期超目标 ⇒ 命中「省周期」场景（**周期优先**于省能耗）。"""
    scenario, _notes = decide_strategy(sorted_scenario_strategies(), _cycle_fields())

    assert scenario.scenario_code == 'qualified_cycle_time'


def test_cycle_scenario_falls_back_to_efficiency():
    """周期没超目标 ⇒ 不命中省周期 ⇒ 落回「省能耗」。"""
    scenario, _notes = decide_strategy(
        sorted_scenario_strategies(), _cycle_fields(observed_cycle=24.0),
    )

    assert scenario.scenario_code == 'qualified_efficiency'


def test_cycle_scenario_requires_wall_thickness():
    """没壁厚 ⇒ 连物理基准都没有 ⇒ 不命中省周期。"""
    scenario, _notes = decide_strategy(
        sorted_scenario_strategies(), _cycle_fields(thickness=None),
    )

    assert scenario.scenario_code == 'qualified_efficiency'


def test_cycle_scenario_carries_cool_time_candidate():
    """省周期的调机对象 = **冷却时间**（场景自带候选，不带建议值）。"""
    scheme, _outcome = _cycle_scheme()

    assert scheme.kept == ('cool_t',)
    # 场景候选**不带建议值** ⇒ 目标值由第3层按口径解算
    assert scheme.target_values == {}
    assert scheme.target_modes == {'cool_t': COOL_TIME_STEP_DOWN_MODE}


def test_cool_time_step_down_lowers_cooling_time():
    """口径：目标 = 当前 × (1 − 步长)，且**不低于物理冷却下界**。"""
    floor = compute_cool_time(3.0)
    _scheme, outcome = _cycle_scheme(
        context={'mold_info': {'max_wall_thickness': 3.0}},
    )

    assert outcome.values['cool_t'] == pytest.approx(
        15.0 * (1 - COOL_TIME_STEP_DOWN_RATIO)
    )
    assert outcome.values['cool_t'] >= floor
    assert 'cool_t' in outcome.landed
    # 别的一律不动（省周期只动冷却时间）
    assert outcome.values['inj_pres_1'] == pytest.approx(80.0)
    assert outcome.values['inj_spd_1'] == pytest.approx(50.0)


def test_cool_time_respects_physical_floor():
    """已贴着物理下界 ⇒ 不动（不静默写一个没变的目标值）。"""
    floor = compute_cool_time(3.0)

    assert resolve_cool_time_step_down('cool_t', floor, floor=floor) is None


def test_cool_time_floor_needs_wall_thickness():
    """缺壁厚 ⇒ 算不出物理下界 ⇒ 不降（缺数据不臆造）。"""
    assert resolve_cool_time_floor(None) is None
    assert resolve_cool_time_floor({'max_wall_thickness': 0}) is None
    assert resolve_cool_time_floor({'max_wall_thickness': 3.0}) == pytest.approx(
        compute_cool_time(3.0)
    )


def test_cool_time_kept_when_floor_missing():
    """第3层拿不到壁厚 ⇒ 该字段不动（并被零落地守卫拦住）。"""
    _scheme, outcome = _cycle_scheme(context=None)

    assert outcome.values['cool_t'] == pytest.approx(15.0)
    assert 'cool_t' not in outcome.landed
    assert 'cool_t' in (outcome.landing_blocked or ())
