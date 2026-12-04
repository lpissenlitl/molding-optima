# -*- coding: utf-8 -*-
r"""合格态走 **optimize 接口** 的链路护栏。

契约：**合格态不短路** —— 与其它评价档位走同一条链路（推理 → 落库 → 建新轮次），
响应形状与其它档位完全相同。

覆盖：
1. 合格态（``feedback.tuning_result == 'qualified'``，无缺陷）+ **引擎零产出**
   ⇒ **不 fail-fast**，产出真实的工艺变更（省能耗：按教材 CY-01 / CY-02
   下调高于材料推荐熔温的料筒温度段）；
2. 响应里**没有** ``skipped`` 字段（短路方案的产物，已否决）；
3. 对照：非合格态 + 引擎零产出 ⇒ 仍报「推荐算法暂不可用」
   （移位 fail-fast **不误伤**非合格态）；
4. 合格态 + 引擎零产出 ⇒ **场景自带候选要出现在建议里**（``suggestion.groups``
   非空，且有 ``inj_pres_1`` 条目）⇒ 前端硬校验不丢这一轮。
5. 场景被守卫拦下 ⇒ **落选说明进载荷**（``suggestion.decision_notes``）
   ⇒ 前端能回答「为什么没走那条路」（决策的另一半也要有出口）。

策略：桩 ``_call_algorithms`` 为**零产出**（模拟合格态下缺陷驱动引擎全沉默）；
**不桩** ``sorted_scenario_strategies``（要真实命中 ``qualified_efficiency``）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_qualified_optimize_path.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

from unittest.mock import patch  # noqa: E402

import pytest  # noqa: E402

from extensions.exceptions import BizException  # noqa: E402
from process.algorithms.base import AlgorithmRecommendation  # noqa: E402
from process.algorithms.common.material_physics import compute_cool_time  # noqa: E402
from process.services import parameter_optimize as _opt_mod  # noqa: E402
from process.services.optimize_chain.anchors import (  # noqa: E402
    BRT_GROUP_STEP_DOWN_STEP,
    COOL_TIME_STEP_DOWN_RATIO,
)

#: 基线：一段注射压力 60 + 一段**偏高**的料筒温度（合格态省能耗的调机对象）
BASELINE = {
    "inj_pres_1": 60.0,
    "inj_pres_2": 55.0,
    "brl_temp_3": 240.0,
}
#: 合格态反馈：**无缺陷** + 明确说合格（判据源 = ``feedback.tuning_result``）
QUALIFIED_FEEDBACK = {
    "defects": [],
    "tuning_result": "qualified",
}
#: 对照用反馈：有缺陷 + **非合格** ⇒ 引擎零产出时应当被拒（不误伤非合格态）
DEFECT_FEEDBACK = {
    "defects": [{"keyword_id": 15, "keyword_name": "短射", "level": "high", "position": "DL1"}],
    "tuning_result": "unqualified",
}
#: 缩水类反馈 ⇒ ``defect_code = 'SHRINKAGE'``（命中补缩类场景的条件）
SHRINKAGE_FEEDBACK = {
    "defects": [{"keyword_id": 15, "keyword_name": "缩水", "level": "high", "position": "DL1"}],
    "tuning_result": "unqualified",
}
#: 保压**未开启**的基线（各段保压时间均为 0）⇒ 补缩场景的守卫拦下它
SHRINKAGE_BASELINE = dict(BASELINE, hold_t_1=0.0)
MOLD_INFO = {"product_category": "空调"}
#: **省周期**场景的模具上下文：**目标成型周期** + 制品最大壁厚（物理基准）
CYCLE_MOLD_INFO = {
    "product_category": "空调",
    "target_cycle_time": 25.0,
    "max_wall_thickness": 3.0,
}
#: 设备设定上限 = 判级论域上界的**必需来源**（缺任何一项都会被契约校验拒）
MACHINE_INFO = {
    "drive_system": "hydraulic",
    "max_set_injection_pressure": 180.0,
    "max_set_injection_speed": 300.0,
    "max_set_holding_pressure": 120.0,
    "max_set_holding_speed": 150.0,
    "max_set_screw_rotation_speed": 200.0,
    "max_set_metering_pressure": 100.0,
    "max_set_metering_back_pressure": 15.0,
    "max_injection_stroke": 200.0,
}
#: 材料上下文（PP）—— 熔温基准：**推荐熔温** = 「偏高」的尺子，**最小熔温** = 硬下界
POLYMER_INFO = {
    "abbreviation": "PP",
    "min_melt_temp": 200.0,
    "max_melt_temp": 280.0,
    "recommended_melt_temp": 230.0,
}

#: 引擎零产出（合格态下缺陷驱动引擎全沉默的真实形态）
_SILENT_ALGORITHM_RESULT = {
    "recommendations": [],
    "algorithm_sources": {},
    "best_recommendation": None,
}


def _make_rec(param, current, recommended, source="fuzzy"):
    return AlgorithmRecommendation(
        param_name=param,
        current_value=current,
        recommended_value=recommended,
        confidence=0.85,
        reason="引擎建议",
        source=source,
    )


#: 引擎**有产出**（2 条命中 baseline 的推荐）—— 落选说明的载体：
#: 引擎零产出且零保留项 ⇒ 整轮 fail-fast ⇒ 没有载荷可挂落选说明。
_ENGINE_OUTPUT = {
    "recommendations": [
        _make_rec("inj_pres_1", 60.0, 75.0).to_dict(),
        _make_rec("inj_pres_2", 55.0, 70.0).to_dict(),
    ],
    "algorithm_sources": {
        "fuzzy": [
            _make_rec("inj_pres_1", 60.0, 75.0).to_dict(),
            _make_rec("inj_pres_2", 55.0, 70.0).to_dict(),
        ],
    },
    "best_recommendation": _make_rec("inj_pres_1", 60.0, 75.0).to_dict(),
}


def _optimize(feedback, baseline=None, algorithm_result=None, mold_info=None):
    """跑一次 ``optimize_from_provided``（规则库可见性离线）。

    Args:
        feedback: 本轮反馈。
        baseline: 本轮基线参数（默认 ``BASELINE``）。
        algorithm_result: 引擎返回结果（默认**零产出**）。
        mold_info: 模具上下文（默认 ``MOLD_INFO``）。
    """
    with patch.object(
        _opt_mod, "_call_algorithms",
        return_value=dict(algorithm_result or _SILENT_ALGORITHM_RESULT),
    ), patch.object(
        _opt_mod, "_resolve_visible_libraries", return_value=[],
    ):
        return _opt_mod.optimize_from_provided(
            parameter=dict(baseline or BASELINE),
            feedback=dict(feedback),
            mold_info=dict(mold_info or MOLD_INFO),
            machine_info=MACHINE_INFO,
            polymer_info=POLYMER_INFO,
        )


def test_qualified_does_not_fail_fast_when_engines_are_silent():
    """合格态 + 引擎零产出 ⇒ **不 fail-fast**，仍能产出工艺变更。

    【注意】这是「合格态不短路」契约的**核心守卫** —— 移位 fail-fast 之后，
    合格态的产出**不再依赖 L1 有没有出声**：候选由场景自带（``candidate_params``），
    目标值由口径解算（``brl_temp_group_step_down``）。
    """
    result = _optimize(QUALIFIED_FEEDBACK)

    # 有真实的工艺变更：偏高熔温按步长下调（省能耗，教材 CY-01 / CY-02）
    assert result["parameter"]["brl_temp_3"] == pytest.approx(
        240.0 - BRT_GROUP_STEP_DOWN_STEP
    ), result["parameter"].get("brl_temp_3")
    # 方向是「降」—— 合格态省能耗，不是升熔温
    assert result["parameter"]["brl_temp_3"] < BASELINE["brl_temp_3"]
    # 别的参数不动（合格态省能耗只动熔温，不碰压力）
    assert result["parameter"]["inj_pres_1"] == pytest.approx(60.0)
    assert result["parameter"]["inj_pres_2"] == pytest.approx(55.0)


def test_qualified_response_has_no_skipped_field():
    """响应里**没有** ``skipped`` —— 合格态短路方案（已否决）的产物不得复现。

    参照系：**合格态不短路**。
    """
    result = _optimize(QUALIFIED_FEEDBACK)

    assert "skipped" not in result, list(result.keys())
    assert "skip_reason" not in result, list(result.keys())
    # 响应形状与其它档位一致（§5.1）：parameter + suggestion
    assert set(result.keys()) == {"parameter", "suggestion"}, list(result.keys())


def test_qualified_scenario_candidate_produces_a_suggestion_item():
    """合格态 + 引擎零产出 ⇒ 场景自带候选**要出现在建议里**。

    「建议」= **本轮实际发生的调整**（L1 说的话 + 场景自带的调整）。
    场景候选改了料筒温度 ⇒ 必须有对应条目 ⇒ 载荷 ``suggestion.groups`` 非空
    ⇒ 前端硬校验（``groups`` 非空）不丢这一轮。

    参照系：**合格态不短路** —— 产出不能「算得出、看不见」。
    """
    result = _optimize(QUALIFIED_FEEDBACK)

    groups = result["suggestion"]["groups"]
    assert groups, "场景自带候选产生了变更 ⇒ 必须有建议条目"

    items = [item for group in groups for item in group["items"]]
    assert len(items) == 1, items

    entry = items[0]
    assert entry["param"] == "brl_temp_3", entry
    assert entry["current_value"] == pytest.approx(BASELINE["brl_temp_3"]), entry
    assert entry["recommended_value"] == pytest.approx(
        240.0 - BRT_GROUP_STEP_DOWN_STEP
    ), entry
    assert entry["direction"] == "decrease", entry
    assert entry["decision_status"] == "adopted", entry
    assert entry["applied_value"] == pytest.approx(
        240.0 - BRT_GROUP_STEP_DOWN_STEP
    ), entry

    # 引擎没出声、建议来自场景自带候选 ⇒ 来源记「调机策略」
    # （不是域外值 ``none`` —— 那不在 ``SOURCE_TYPE_CHOICES`` 里）
    assert result["suggestion"]["source_type"] == "strategy", result["suggestion"]


def test_non_qualified_with_silent_engines_is_still_rejected():
    """对照：非合格态 + 引擎零产出 ⇒ 仍报「推荐算法暂不可用」。

    【注意】守卫「移位 fail-fast **不误伤**非合格态」—— 拒绝判据是
    **L2 零保留项**（这一轮确实没有可落地的调整），与合格态无关。
    """
    with pytest.raises(BizException) as exc:
        _optimize(DEFECT_FEEDBACK)

    assert "推荐算法暂不可用" in str(exc.value), str(exc.value)


def test_rejected_scenario_reason_reaches_the_payload():
    """场景被守卫拦下 ⇒ **落选说明要进载荷**（前端能回答「为什么没走那条路」）。

    缩水类 + 保压未开启 ⇒ 补缩场景（``shrinking_first``）被 ``holding_disabled``
    拦下 ⇒ 落选原因（场景码 + 原因）进 ``suggestion.decision_notes``。

    【注意】引擎**必须有产出** —— 引擎零产出且零保留项时整轮 fail-fast
    ⇒ 没有载荷可挂 ⇒ 落选说明随整轮一起不存在（既有行为，不是本条契约）。

    参照系：**决策的另一半也要有出口** —— 前端不只展示「采纳了什么」，
    还要能看见「没走什么、为什么」（否则工艺员不知为何没调保压）。
    """
    result = _optimize(
        SHRINKAGE_FEEDBACK,
        baseline=SHRINKAGE_BASELINE,
        algorithm_result=_ENGINE_OUTPUT,
    )

    notes = result["suggestion"]["decision_notes"]
    assert notes, result["suggestion"]
    assert any("shrinking_first" in note for note in notes), notes


# --- 省周期（合格态 · 实测周期超出目标周期）---

#: 省周期场景的基线：**冷却时间** 20s（省周期的调机对象）
CYCLE_BASELINE = dict(BASELINE, cool_t=20.0)
#: 合格态 + **实测周期超出目标周期**（30s > 25s ⇒ 还有压缩空间）
CYCLE_FEEDBACK = {
    "defects": [],
    "observations": [{"param_key": "cycle_time", "value": 30.0}],
    "tuning_result": "qualified",
}


def test_qualified_cycle_lowers_cooling_time():
    """合格态 + 实测周期超出目标 ⇒ **下调冷却时间**（省周期）。

    【注意】调机对象是**冷却时间**而不是熔温 ⇒ 周期优先于能耗。
    """
    result = _optimize(
        CYCLE_FEEDBACK,
        baseline=CYCLE_BASELINE,
        mold_info=CYCLE_MOLD_INFO,
    )

    assert result["parameter"]["cool_t"] == pytest.approx(
        20.0 * (1 - COOL_TIME_STEP_DOWN_RATIO)
    ), result["parameter"].get("cool_t")
    # 省周期只动冷却时间，**不碰熔温**（两条场景互斥）
    assert result["parameter"]["brl_temp_3"] == pytest.approx(240.0)
    assert result["parameter"]["inj_pres_1"] == pytest.approx(60.0)


def test_qualified_cycle_item_reaches_suggestion():
    """省周期的变更**要出现在建议里** ⇒ 前端硬校验不丢这一轮。"""
    result = _optimize(
        CYCLE_FEEDBACK,
        baseline=CYCLE_BASELINE,
        mold_info=CYCLE_MOLD_INFO,
    )

    items = [item for group in result["suggestion"]["groups"] for item in group["items"]]
    assert len(items) == 1, items
    assert items[0]["param"] == "cool_t", items[0]
    assert items[0]["direction"] == "decrease", items[0]


def test_qualified_cycle_at_physical_floor_is_not_landed():
    """冷却时间已贴着物理下界 ⇒ **不动** ⇒ 本轮零落地（**明确报错**，不静默空转）。

    参照系：**缺数据 / 无空间就不硬降** —— 低于物理下界就是顶出过早 ⇒ 变形。
    """
    floor = compute_cool_time(3.0, "PP")

    with pytest.raises(BizException) as exc:
        _optimize(
            CYCLE_FEEDBACK,
            baseline=dict(BASELINE, cool_t=floor),
            mold_info=CYCLE_MOLD_INFO,
        )

    assert "本轮调整无法落地" in str(exc.value), str(exc.value)