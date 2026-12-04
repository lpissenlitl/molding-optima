# -*- coding: utf-8 -*-
r"""保压组「口径切换」的展示口径护栏。

背景：保压压根没开启时（各段 ``hold_t_*`` 都是 0），第2层把保压组声明成
``holding_enable`` 口径 ⇒ 第3层的目标值是**重新推理**出来的保压基线
（``shared/holding_plan.py``），而不是引擎给的「现值 + 增量」建议值。

⇒ 引擎的建议值（如 0.74，多条 PT0 规则的加权平均）**根本没参与落地**
   （实际落地 1.79，来自 expert 规则库的保压基线）。

若展示层把两者并排，就会出现「建议 0.74 / 实际落地 1.79」的自相矛盾，
且「依据规则」列出的引擎规则并不是真正的归因。

覆盖：
1. _build_suggestion_payload：口径切换字段 ⇒ 建议值改用落地值、文案里不再出现
   引擎建议值、依据规则换成场景理由
2. _build_suggestion_payload：非口径切换字段 ⇒ 建议值 / 依据规则保持原样（回归）
3. _append_scenario_recommendations：方案保留集之外、但本轮确实落地的字段
   （第2段保压时间）也要补成建议条目 ⇒ 落地范围与展示范围一致
4. _append_scenario_recommendations：额外落地字段值没变 ⇒ 不是本轮的调整，不补

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_holding_basis_display.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

from unittest.mock import MagicMock  # noqa: E402

from process.services import parameter_optimize as po  # noqa: E402

#: 场景理由（第2层命中 holding_enable_first 时写下的采纳理由）
SCENE_REASON = (
    "缩水类且保压未开启 ⇒ 先把保压时间补出来"
    "（目标值 = 重新推理的保压基线） ⇒ 场景优先"
)

#: 引擎规则（模糊推理命中；口径切换后它**不再**是归因）
ENGINE_RULE = "IF SHRINKAGE_medium AND PT0_low THEN PT0_add_0.75"


def _fuzzy_rec():
    """一条 L1 模糊建议：引擎建议 0 → 0.74（多条 PT0 规则的加权平均）。"""
    return {
        "param": "hold_t_1",
        "param_label": "一段保压时间",
        "current_value": 0,
        "recommended_value": 0.74,
        "direction": "increase",
        "source": "fuzzy",
        "decision_status": "adopted",
        "decision_reason": SCENE_REASON,
        "matched_rules": [{"rule": ENGINE_RULE}],
    }


def _items(payload):
    """拍平分组里的建议条目。"""
    return [item for group in payload["groups"] for item in group["items"]]


def _build(recs, applied, recomputed=None):
    return po._build_suggestion_payload(
        algorithm_recommendations=recs,
        algorithm_sources={"fuzzy": recs},
        baseline={"hold_t_1": 0},
        applied_values=applied,
        recomputed_params=recomputed,
    )


def test_recomputed_param_shows_landed_value_not_engine_suggestion():
    """口径切换 ⇒ 建议值改用落地值，文案里不再出现引擎建议值。"""
    recs = [_fuzzy_rec()]
    payload = _build(recs, {"hold_t_1": 1.79}, recomputed={"hold_t_1"})

    item = _items(payload)[0]
    assert item["recommended_value"] == 1.79, item
    assert item["applied_value"] == 1.79, item
    assert "1.79" in item["description"], item["description"]
    assert "0.74" not in item["description"], item["description"]
    # 落地值与建议值一致 ⇒ 前端不再显示「实际落地」提示
    assert item["applied_value"] == item["recommended_value"], item


def test_recomputed_param_replaces_rule_refs_with_scene_reason():
    """口径切换 ⇒ 「依据规则」换成场景理由（引擎规则并未参与落地）。"""
    recs = [_fuzzy_rec()]
    payload = _build(recs, {"hold_t_1": 1.79}, recomputed={"hold_t_1"})

    item = _items(payload)[0]
    assert item["rule_refs"] == [SCENE_REASON], item["rule_refs"]
    assert ENGINE_RULE not in " ".join(item["rule_refs"]), item["rule_refs"]


def test_normal_param_keeps_engine_suggestion_and_rules():
    """回归：非口径切换字段 ⇒ 建议值 / 依据规则保持原样。"""
    recs = [_fuzzy_rec()]
    payload = _build(recs, {"hold_t_1": 0.74})

    item = _items(payload)[0]
    assert item["recommended_value"] == 0.74, item
    assert item["rule_refs"] == [ENGINE_RULE], item["rule_refs"]
    assert "0.74" in item["description"], item["description"]


def _scheme():
    scheme = MagicMock()
    scheme.kept = ("hold_t_1",)
    scheme.scenario_reason = (
        "缩水类且保压未开启 ⇒ 先把保压时间补出来（目标值 = 重新推理的保压基线）"
    )
    return scheme


def test_extra_landed_param_is_appended_as_suggestion():
    """方案保留集之外、但本轮确实落地的字段 ⇒ 也要补成建议条目。"""
    out = po._append_scenario_recommendations(
        [_fuzzy_rec()],
        _scheme(),
        {"hold_t_1": 0, "hold_t_2": 0},
        {"hold_t_1": 1.79, "hold_t_2": 1.79},
        extra_params={"hold_t_2"},
    )

    assert len(out) == 2, out
    second = out[1]
    assert second["param"] == "hold_t_2", second
    assert second["recommended_value"] == 1.79, second
    assert second["decision_status"] == "adopted", second


def test_extra_param_without_change_is_not_appended():
    """额外落地字段的值没变 ⇒ 本轮没动它 ⇒ 不是建议，不补。"""
    out = po._append_scenario_recommendations(
        [_fuzzy_rec()],
        _scheme(),
        {"hold_t_1": 0, "hold_t_2": 0},
        {"hold_t_1": 1.79, "hold_t_2": 0},
        extra_params={"hold_t_2"},
    )

    assert [rec["param"] for rec in out] == ["hold_t_1"], out


def test_extra_param_only_still_appends_without_kept_items():
    """保留集为空但有额外落地字段 ⇒ 仍要补（早退条件只看两者都空）。"""
    scheme = MagicMock()
    scheme.kept = ()
    scheme.scenario_reason = "缩水类且保压未开启 ⇒ 先把保压时间补出来"

    out = po._append_scenario_recommendations(
        [],
        scheme,
        {"hold_t_1": 0},
        {"hold_t_1": 1.79},
        extra_params={"hold_t_1"},
    )

    assert len(out) == 1, out
    assert out[0]["param"] == "hold_t_1", out
    assert out[0]["recommended_value"] == 1.79, out


def main():
    """独立跑法（不依赖 pytest）：``python -m tests.test_holding_basis_display``。"""
    cases = [
        test_recomputed_param_shows_landed_value_not_engine_suggestion,
        test_recomputed_param_replaces_rule_refs_with_scene_reason,
        test_normal_param_keeps_engine_suggestion_and_rules,
        test_extra_landed_param_is_appended_as_suggestion,
        test_extra_param_without_change_is_not_appended,
        test_extra_param_only_still_appends_without_kept_items,
    ]
    failed = []
    for fn in cases:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - 独立跑法需要汇总全部失败
            print(f'[FAIL] {fn.__name__}: {exc}')
            failed.append(fn.__name__)
    print('\n' + '=' * 60)
    if failed:
        print(f'[FAIL] {len(failed)}/{len(cases)} 个用例失败：{failed}')
        return 1
    print(f'[PASS] {len(cases)}/{len(cases)} 个用例通过')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
