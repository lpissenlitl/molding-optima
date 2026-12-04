# -*- coding: utf-8 -*-
r"""零落地诊断文案 · **给工艺员看的说法**。

背景：第3层一个字段都没落地 ⇒ service 层抛「本轮调整无法落地（…）」——
括号里的话是**原因说明**，不是内部术语 ⇒ 必须说清「为什么调不下去」。

【注意】**表外保留项要按展开后的字段诊断** —— 整体料筒温度（``BT``）在工艺参数表里
没有这一列，落地时展开成各段（``brl_temp_*``）⇒ 拿「保留项名 ∩ 落地字段名」比对
永远为空 ⇒ 表外保留项在诊断里给不出任何说明。

覆盖：
1. 合格态省能耗口径解不出目标（各段料筒温度均不高于材料推荐熔温）
   ⇒ 文案点明推荐熔温与材料下界；
2. 材料缺推荐熔温 ⇒ 文案点明「无法判断是否偏高」；
3. 表外保留项落地到各段但值与现值相同 ⇒ 文案按展开后的段名报；
4. 线上实况（PA6-GF30 + 四段递进料筒）⇒ 文案报出 270℃ / 250℃ 两个基准。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_zero_landing_message.py -q
"""
import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', '_moldx.settings')
django.setup()

from process.services.optimize_chain.anchors import (  # noqa: E402
    BRT_GROUP_MODE,
    BRT_GROUP_STEP_DOWN_MODE,
)
from process.services.optimize_chain.consistent_params import build_adjusted_params  # noqa: E402
from process.services.optimize_chain.decide_adjustment import (  # noqa: E402
    AdjustmentScheme,
    StrategyDecision,
)
from process.services.parameter_optimize import _zero_landing_detail  # noqa: E402


# 基线：四档料筒（第 1 档是喷嘴）⇒ 三段料筒，各段都贴着材料推荐熔温
BASE = {
    'brl_temp_stg': 4,
    'brl_temp_1': 230.0,
    'brl_temp_2': 230.0,
    'brl_temp_3': 230.0,
}

#: 材料上下文（PP）—— 推荐熔温 = 「偏高」的尺子，最小熔温 = 硬下界
POLYMER = {
    'abbreviation': 'PP',
    'min_melt_temp': 200.0,
    'max_melt_temp': 280.0,
    'recommended_melt_temp': 230.0,
}


def _bt_scheme(mode, adjustment=None):
    """合格态省能耗的调整方案：保留项 = 整体料筒温度（**表外字段**）。"""
    target_values = {} if adjustment is None else {'BT': adjustment}
    return AdjustmentScheme(
        selection=StrategyDecision(kept=('BT',)),
        target_values=target_values,
        target_modes={'BT': mode},
    )


def test_zero_landing_message_reports_melt_temp_ceiling():
    """各段料筒温度均不高于推荐熔温 ⇒ 文案点明熔温基准（不是「未产生实际变化」）。"""
    scheme = _bt_scheme(BRT_GROUP_STEP_DOWN_MODE)
    baseline = dict(BASE)
    outcome = build_adjusted_params(baseline, scheme, polymer_info=POLYMER)

    assert not outcome.landed
    assert outcome.landing_blocked == ('BT',)

    message = _zero_landing_detail(outcome, baseline, scheme, POLYMER)

    assert '未解出可落地的目标值' in message
    assert '料筒温度各段均不高于材料推荐熔温 230℃' in message
    assert '保留项未产生实际变化' not in message


def test_zero_landing_message_reports_missing_melt_temp_reference():
    """材料缺推荐熔温 ⇒ 口径无从判断「偏高」⇒ 文案要说明这一点。"""
    scheme = _bt_scheme(BRT_GROUP_STEP_DOWN_MODE)
    baseline = dict(BASE)
    polymer = {'abbreviation': 'PP', 'min_melt_temp': 200.0}
    outcome = build_adjusted_params(baseline, scheme, polymer_info=polymer)

    message = _zero_landing_detail(outcome, baseline, scheme, polymer)

    assert '材料未配置推荐熔温' in message


def test_zero_landing_message_reports_expanded_brl_segments():
    """表外保留项落地到各段 ⇒ 「目标值与当前值相同」按**展开后的段**报。"""
    scheme = _bt_scheme(BRT_GROUP_MODE, adjustment=0.0)
    baseline = dict(BASE)
    outcome = build_adjusted_params(baseline, scheme, polymer_info=POLYMER)

    assert outcome.landed
    assert outcome.landing_blocked == ('BT',)

    message = _zero_landing_detail(outcome, baseline, scheme, POLYMER)

    assert '目标值与当前值相同' in message
    assert 'brl_temp_1' in message


def test_zero_landing_message_reports_real_case_benchmarks():
    """线上实况：PA6-GF30 + 四段递进料筒（各段都不高于推荐熔温）⇒ 报出两个熔温基准。"""
    scheme = _bt_scheme(BRT_GROUP_STEP_DOWN_MODE)
    baseline = {
        'brl_temp_stg': 5,
        'brl_temp_1': 270.0,
        'brl_temp_2': 262.0,
        'brl_temp_3': 251.6,
        'brl_temp_4': 240.1,
    }
    polymer = {
        'abbreviation': 'PA6-GF30',
        'min_melt_temp': 250.0,
        'max_melt_temp': 290.0,
        'recommended_melt_temp': 270.0,
    }
    outcome = build_adjusted_params(baseline, scheme, polymer_info=polymer)

    assert not outcome.landed

    message = _zero_landing_detail(outcome, baseline, scheme, polymer)

    assert '未解出可落地的目标值' in message
    assert '料筒温度各段均不高于材料推荐熔温 270℃' in message
    assert '材料下界 250℃' in message
