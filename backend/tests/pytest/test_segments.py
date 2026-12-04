# -*- coding: utf-8 -*-
r"""**段位组**（``optimize_chain/segments.py``）的护栏。

背景：工艺参数**按段分列**（``inj_pres_1..6`` / ``hold_pres_1..5`` /
``brl_temp_1..9`` …），而「本轮能调几段」是**运行时事实** ——
**设备能力 ∩ 本轮设定** ⇒ 场景清单写**组名**（``inj_pres``），
裁决前再展开成段位字段名。

覆盖：
1. 组表与**参数表** / **命名契约表**一致（静态上界不漂移）；
2. 段数 = **设备能力 ∩ 本轮设定**（任一侧缺失不构成约束、都缺取静态上界）；
3. 料筒温度两侧都是**总档数**（含喷嘴）⇒ 同减 1；
4. 组名展开（白名单 / 旋钮链 / 口径映射）；
5. 场景清单**不写死段位字段名**，裁决时按本轮段数展开。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_segments.py -q
"""
import pytest

from process.algorithms.fuzzy.field_names import PREFIX_FIELD_ALIAS
from process.schemas.parameter import ProcessParameterSchema
from process.services.optimize_chain.anchors import STEP_DOWN_MODE
from process.services.optimize_chain.context import AdjustmentContext
from process.services.optimize_chain.decide_adjustment import (
    SCENARIO_STRATEGIES,
    KnobStep,
    ScenarioStrategy,
    collect_candidates,
    collect_fields,
    judge_candidates,
)
from process.services.optimize_chain.defect_selection import select_defect
from process.services.optimize_chain.segments import (
    SEGMENT_GROUPS,
    expand_modes,
    expand_names,
    is_segment_group,
    resolve_group_stages,
)


#: 场景清单里**不该出现**的段位字段名（组前缀 + 数字后缀）。
SEGMENT_FIELD_NAMES = frozenset(
    '%s_%d' % (group.prefix, index)
    for group in SEGMENT_GROUPS.values()
    for index in range(1, group.max_stages + 1)
)


def _fields(*, machine_info=None, current_params=None):
    """字段取值表（走 ``collect_fields`` ⇒ 结构与生产链路同源）。"""
    return collect_fields(AdjustmentContext(
        feedback=select_defect({'defects': []}),
        machine_info=machine_info or {},
        current_params=current_params or {},
    ))


def _rec(param, value):
    return {'param': param, 'recommended_value': value}


def _strategy(**kwargs):
    """一条只认组名的场景策略（白名单 / 旋钮链 / 自带候选都是组名）。"""
    defaults = {
        'scenario_code': 'test_segments',
        'allowed_params': ('inj_pres',),
        'knob_chain': (KnobStep(param='inj_pres'),),
        'candidate_params': ('inj_pres',),
        'max_items': None,
    }
    defaults.update(kwargs)
    return ScenarioStrategy(**defaults)


# --- 组表与既有契约一致 ---------------------------------------------------


def test_group_upper_bound_matches_parameter_schema():
    """组表的静态上界 = 参数表里该组的段数（不漂移）。"""
    schema_fields = set(ProcessParameterSchema.model_fields)

    for name, group in SEGMENT_GROUPS.items():
        prefix = group.prefix + '_'
        actual = {
            field for field in schema_fields
            if field.startswith(prefix) and field[len(prefix):].isdigit()
        }
        expected = {
            '%s_%d' % (group.prefix, index)
            for index in range(1, group.max_stages + 1)
        }
        assert actual == expected, name


def test_group_table_matches_naming_contract():
    """组表与 ``fuzzy/field_names.py`` 的前缀表**同源**（同一批分段参数）。"""
    assert set(SEGMENT_GROUPS) == set(PREFIX_FIELD_ALIAS)


def test_is_segment_group_only_accepts_bare_prefix():
    """裸前缀是组名；带段号的是段位字段名（不是组名）。"""
    assert is_segment_group('inj_pres') is True
    assert is_segment_group('inj_pres_1') is False
    assert is_segment_group('cool_t') is False


# --- 段数 = 设备能力 ∩ 本轮设定 -------------------------------------------


def test_static_upper_bound_when_both_sides_missing():
    """两侧都缺 ⇒ 取静态上界（不拦人，也不猜）。"""
    stages = resolve_group_stages(None)

    assert stages == {
        name: group.max_stages for name, group in SEGMENT_GROUPS.items()
    }


def test_stage_count_is_intersection_of_machine_and_current():
    """设备能力 ∩ 本轮设定 ⇒ 取小的那个。"""
    both = resolve_group_stages({
        'machine': {'max_injection_stages': 4},
        'current': {'inj_stg': 3},
    })
    assert both['inj_pres'] == 3

    machine_narrower = resolve_group_stages({
        'machine': {'max_injection_stages': 4},
        'current': {'inj_stg': 6},
    })
    assert machine_narrower['inj_pres'] == 4


def test_missing_side_does_not_constrain():
    """任一侧缺失 ⇒ 该侧不构成约束（由另一侧说了算）。"""
    only_machine = resolve_group_stages({
        'machine': {'max_injection_stages': 2},
    })
    assert only_machine['inj_pres'] == 2

    only_current = resolve_group_stages({
        'current': {'inj_stg': 5},
    })
    assert only_current['inj_pres'] == 5


def test_invalid_stage_value_is_ignored():
    """0 / 负数 / 非整数 / 布尔 ⇒ 当作缺失（不参与约束）。"""
    for invalid in (0, -1, None, '3', 2.5, True):
        stages = resolve_group_stages({
            'machine': {'max_injection_stages': invalid},
            'current': {'inj_stg': invalid},
        })
        assert stages['inj_pres'] == SEGMENT_GROUPS['inj_pres'].max_stages, invalid


def test_barrel_temperature_counts_nozzle_zone():
    """料筒温度两侧都是**总档数**（第 1 档是喷嘴）⇒ 同减 1。"""
    stages = resolve_group_stages({
        'machine': {'max_temperature_control_zones': 6},
        'current': {'brl_temp_stg': 10},
    })
    assert stages['brl_temp'] == 5


def test_nozzle_only_machine_leaves_no_barrel_segment():
    """设备只有喷嘴档 ⇒ 料筒温度**一段都不可调**（0 段，不是兜底 1 段）。"""
    stages = resolve_group_stages({
        'machine': {'max_temperature_control_zones': 1},
    })
    assert stages['brl_temp'] == 0


# --- 组名展开 -------------------------------------------------------------


def test_expand_names_expands_group_and_keeps_others():
    """组名 → 段位字段名；非组名原样保留，顺序不变。"""
    expanded = expand_names(
        ('inj_pres', 'met_end_pos', 'inj_spd'),
        {'inj_pres': 2, 'inj_spd': 1},
    )

    assert expanded == (
        'inj_pres_1', 'inj_pres_2', 'met_end_pos', 'inj_spd_1',
    )


def test_expand_names_of_zero_stage_group_yields_nothing():
    """0 段的组 ⇒ 展开为空（该组本轮整体不可调）。"""
    assert expand_names(('brl_temp', 'cool_t'), {'brl_temp': 0}) == ('cool_t',)


def test_expand_modes_applies_same_mode_to_each_stage():
    """口径映射里的组名 ⇒ 各段位字段名都指向同一口径。"""
    modes = expand_modes(
        {'inj_pres': STEP_DOWN_MODE, 'cool_t': 'cool_time_step_down'},
        {'inj_pres': 3},
    )

    assert modes == {
        'inj_pres_1': STEP_DOWN_MODE,
        'inj_pres_2': STEP_DOWN_MODE,
        'inj_pres_3': STEP_DOWN_MODE,
        'cool_t': 'cool_time_step_down',
    }


# --- 场景清单：不写死段位字段名 --------------------------------------------


def test_scenario_list_does_not_hardcode_segment_fields():
    """场景清单写**组名** —— 写死段位字段名就等于把段数钉死。

    参照系：``decide_adjustment.SCENARIO_STRATEGIES``。
    """
    for strategy in SCENARIO_STRATEGIES:
        declared = []
        declared.extend(strategy.allowed_params or ())
        declared.extend(strategy.blocked_params or ())
        declared.extend(strategy.candidate_params or ())
        declared.extend(strategy.target_modes or {})
        declared.extend(step.param for step in strategy.knob_chain)

        hardcoded = set(declared) & SEGMENT_FIELD_NAMES
        assert not hardcoded, (strategy.scenario_code, sorted(hardcoded))


# --- 裁决时按本轮段数展开 --------------------------------------------------


def test_candidates_expand_to_current_stage_count():
    """组名候选 ⇒ 按本轮可调段数展开（设备能力 ∩ 本轮设定）。"""
    fields = _fields(
        machine_info={'max_injection_stages': 6},
        current_params={'inj_stg': 3},
    )
    scheme = judge_candidates(
        collect_candidates([]), fields=fields, strategy=_strategy(),
    )

    assert scheme.kept == ('inj_pres_1', 'inj_pres_2', 'inj_pres_3')


def test_machine_capability_narrows_candidates():
    """设备只支持 2 段 ⇒ 第 3 段不进候选（写死段位就做不到）。"""
    fields = _fields(
        machine_info={'max_injection_stages': 2},
        current_params={'inj_stg': 6},
    )
    scheme = judge_candidates(
        collect_candidates([]), fields=fields, strategy=_strategy(),
    )

    assert scheme.kept == ('inj_pres_1', 'inj_pres_2')


def test_target_mode_expands_with_group():
    """口径映射随组一起展开（各段各带同一口径）。"""
    fields = _fields(current_params={'inj_stg': 2})
    scheme = judge_candidates(
        collect_candidates([]),
        fields=fields,
        strategy=_strategy(target_modes={'inj_pres': STEP_DOWN_MODE}),
    )

    assert scheme.target_modes == {
        'inj_pres_1': STEP_DOWN_MODE,
        'inj_pres_2': STEP_DOWN_MODE,
    }


def test_knob_chain_expands_in_stage_order():
    """旋钮链里的组名 ⇒ 按**段号升序**展开（次序即组内段序）。"""
    fields = _fields(current_params={'inj_stg': 3})
    candidates = collect_candidates([
        _rec('inj_pres_3', 70.0),
        _rec('inj_pres_1', 75.0),
    ])
    scheme = judge_candidates(
        candidates,
        fields=fields,
        strategy=_strategy(candidate_params=()),
    )

    assert scheme.kept == ('inj_pres_1', 'inj_pres_3')


def test_expansion_does_not_leak_group_names():
    """展开后**组名一个不剩**（否则会被当成表外字段让位）。"""
    fields = _fields(current_params={'inj_stg': 2})
    scheme = judge_candidates(
        collect_candidates([]), fields=fields, strategy=_strategy(),
    )

    declared = set(scheme.kept) | set(scheme.target_modes)
    assert 'inj_pres' not in declared


@pytest.mark.parametrize('stage_count', [1, 2, 6])
def test_stage_count_drives_whitelist(stage_count):
    """本轮启用几段 ⇒ 白名单里就有几段（段数变了不用改场景清单）。"""
    fields = _fields(current_params={'inj_stg': stage_count})
    scheme = judge_candidates(
        collect_candidates([]), fields=fields, strategy=_strategy(),
    )

    assert scheme.kept == tuple(
        'inj_pres_%d' % index for index in range(1, stage_count + 1)
    )
