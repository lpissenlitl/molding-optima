# -*- coding: utf-8 -*-
r"""**段配置连线**（service 层 → engine → 规则查询契约）的护栏。

段配置是可移植规则铺开的**唯一依据** ⇒ 它算错 ⇒ 铺到不该铺的段
（前件无门控 ⇒ 恒触发）或铺不到该铺的段（第 2 段永远没经验）。

流动链路：

``resolve_group_stages``（service 层，设备能力 ∩ 本轮设定）
→ ``algo_context['segment_stages']``（业务组名 → 段数）
→ ``engine._resolve_segment_stages``（算法组前缀 → 规则库侧段号）
→ ``RuleQueryContext.segment_stages``

【注意】**段数在 service 层算**：段数的唯一真相源
（``optimize_chain/segments.py``）在 service 层，而算法层不得反向
import service 层 ⇒ 由 service 层算出后作为**数据**下传，引擎只做
命名空间翻译与「本轮有取值」的过滤。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_segment_stages_wiring.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

from unittest.mock import patch  # noqa: E402

from process.algorithms.fuzzy import FuzzyEngine  # noqa: E402
from process.services.optimize_chain.defect_selection import (  # noqa: E402
    select_defect,
)
from process.services.parameter_optimize import (  # noqa: E402
    _compose_algorithm_context,
)

#: `ResourceRepository` 在 `engine` 里是**函数内延迟导入** ⇒ patch 指向真实定义处。
_GET_RULES_TARGET = (
    'process.algorithms.fuzzy.library.repository.ResourceRepository.get_rules'
)

#: 机台能力：注射 6 段 / 保压 5 段 / 计量 4 段。
MACHINE_INFO = {
    'max_injection_stages': 6,
    'max_holding_stages': 5,
    'max_metering_stages': 4,
}


def _algo_context(parameter):
    feedback = select_defect(
        {'defects': [{'keyword_name': 'FLASH', 'level': 'high'}]})
    return _compose_algorithm_context(
        machine_info=MACHINE_INFO,
        polymer_info={},
        mold_info={},
        parameter=parameter,
        feedback=feedback,
        libraries=None,
    )


def _capture_query_context(algo_context):
    captured = []

    def _spy(ctx, *args, **kwargs):
        captured.append(ctx)
        return []

    with patch(_GET_RULES_TARGET, side_effect=_spy):
        FuzzyEngine().recommend(dict(algo_context))
    return captured[0] if captured else None


def test_service_computes_segment_stages():
    """段数 = 设备能力 ∩ 本轮设定。"""
    ctx = _algo_context({'inj_stg': 3, 'hold_stg': 2})
    stages = ctx['segment_stages']
    assert stages['inj_spd'] == 3, stages      # 设备 6 ∩ 本轮 3
    assert stages['hold_pres'] == 2, stages    # 设备 5 ∩ 本轮 2
    assert stages['inj_pos'] == 3, stages


def test_service_uses_static_upper_bound_when_both_sides_missing():
    """两侧都缺 ⇒ 取静态上界（不臆造，也不报错）。"""
    ctx = _algo_context({})
    assert ctx['segment_stages']['inj_spd'] == 6, ctx['segment_stages']


def test_engine_translates_to_rule_side_segments():
    """业务组名 → 算法组前缀 + **规则库侧**段号（0-based）。"""
    ctx = _algo_context({
        'inj_stg': 3,
        'inj_spd_1': 50.0, 'inj_spd_2': 55.0, 'inj_spd_3': 60.0,
    })
    qctx = _capture_query_context(ctx)
    assert qctx is not None
    assert qctx.segment_stages == {'IV': (0, 1, 2)}, qctx.segment_stages


def test_segments_without_values_are_not_expanded():
    """本轮没有取值的段**不铺** —— 铺过去则前件无门控 ⇒ 恒触发。"""
    ctx = _algo_context({
        'inj_stg': 3,
        'inj_spd_1': 50.0, 'inj_spd_2': 55.0,
    })
    qctx = _capture_query_context(ctx)
    assert qctx.segment_stages == {'IV': (0, 1)}, qctx.segment_stages


def test_groups_without_values_are_absent():
    """本轮没启用取值的组**整个不出现**（保压段数在，但无逐段取值）。"""
    ctx = _algo_context({
        'inj_stg': 3,
        'inj_spd_1': 50.0, 'inj_spd_2': 55.0, 'inj_spd_3': 60.0,
        'hold_stg': 3,
    })
    qctx = _capture_query_context(ctx)
    assert qctx.segment_stages == {'IV': (0, 1, 2)}, qctx.segment_stages
    assert 'PP' not in qctx.segment_stages