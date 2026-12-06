r"""效果度量聚合（`analytic/services/effect_metrics.py`）口径护栏。

覆盖：
1. 「未变差率」只算**已评价**的轮（``pending`` 不进分母）
2. 「实际落地率」按**建议参数 ∩ 子轮实际改动参数**判定
3. 「挖掘规则参与轮次的变差率」按来源分组（**核心指标**）
4. 规则来源：**明细条数**与**建议条数**分开算
5. 存量数据（无 ``rule_source`` 键）归「未标注来源」，**不猜、不回填**
6. 收敛轮数沿 ``parent`` 链回溯（调机树有分支 ⇒ 不能用 ``seq_idx`` 差值）
7. 无样本时比率返回 ``None``（不返回 0.0 —— 0% 会被读成「最差」）

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_effect_metrics.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

from datetime import date  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from unittest.mock import patch  # noqa: E402

from analytic.services import effect_metrics as em  # noqa: E402


# --------------------------------------------------------------------------
# 测试替身
# --------------------------------------------------------------------------

def _item(param, sources=()):
    """一条建议（带命中规则明细与来源标注）。"""
    matched = [
        {'rule': 'r1', 'weight': 1.0, 'raw_activation': 1.0,
         'rule_source': source, 'confidence': 0.9}
        for source in sources
    ]
    return {'param': param, 'matched_rules': matched}


def _make_rec(param_id, items):
    """一条 Recommendation 替身。"""
    return SimpleNamespace(
        id=param_id, process_parameter_id=param_id, recommendations=items)


def _make_child(param_id, parent_id, seq_idx=1):
    """一个子轮 ProcessParameter 替身。"""
    return SimpleNamespace(id=param_id, parent_param_id=parent_id,
                            seq_idx=seq_idx)


class _Ordered:
    """模拟 ORM 的 ``order_by`` —— 按给定键**真排序**。

    【注意】不能直接返回 list：那样测的就不是「取最早子轮」，
      而是「取列表第一个」⇒ 测试就变成空转。
    """

    def __init__(self, data, key):
        self._data = sorted(data, key=key)

    def __iter__(self):
        return iter(self._data)


# --------------------------------------------------------------------------
# 1. 未变差率：pending 不进分母
# --------------------------------------------------------------------------

def test_adoption_excludes_pending_rounds():
    """未评价的轮（pending / 缺记录）**不进分母**。

    【为什么】未试模的轮子既不能算「变差」也不能算「未变差」⇒
      混进分母会把比率系统性拉低（看着「都很稳」，其实根本没试）。
    """
    rounds = [
        em._RoundOutcome(param_id=1, next_result='improved'),
        em._RoundOutcome(param_id=2, next_result='worse'),
        em._RoundOutcome(param_id=3, next_result='pending'),
        em._RoundOutcome(param_id=4, next_result=None),
    ]
    metrics = em._adoption_metrics(rounds)

    assert metrics['rounds_total'] == 4, metrics
    assert metrics['rounds_evaluated'] == 2, metrics
    assert metrics['not_worse_rounds'] == 1, metrics
    assert metrics['not_worse_rate'] == 0.5, metrics


def test_rate_is_none_without_samples():
    """无样本 ⇒ 比率返回 ``None``（不返回 0.0）。

    【为什么】0% 会被读成「全部变差」⇒ 那是**假信息**。
    """
    assert em._rate(0, 0) is None
    assert em._rate(3, 4) == 0.75


# --------------------------------------------------------------------------
# 2. 实际落地率：建议参数 ∩ 子轮实际改动参数
# --------------------------------------------------------------------------

def test_actual_landed_rate_counts_param_intersection():
    """落地率按**参数交集**判定（不是按轮、也不是按条数比例）。"""
    rounds = [
        em._RoundOutcome(
            param_id=1, suggestions_total=2,
            suggestion_params=['inj_pres_1', 'hold_time'],
            landed_suggestions=1,
        ),
    ]
    metrics = em._adoption_metrics(rounds)

    assert metrics['suggestions_total'] == 2, metrics
    assert metrics['landed_suggestions'] == 1, metrics
    assert metrics['actual_landed_rate'] == 0.5, metrics


def test_extract_changed_params_reads_adjustments():
    """子轮实际改动 = ``adjustments.changes[].param``（人改了什么）。"""
    adjustments = {'changes': [
        {'param': 'inj_pres_1', 'before': 50, 'after': 60},
        {'param': 'hold_time', 'before': 3, 'after': 4},
    ]}
    assert em._extract_changed_params(adjustments) == {'inj_pres_1', 'hold_time'}
    assert em._extract_changed_params(None) == set()
    assert em._extract_changed_params({'changes': 'not-a-list'}) == set()
    assert em._extract_changed_params({'changes': [None, 'x']}) == set()


# --------------------------------------------------------------------------
# 3. 核心指标：挖掘规则参与轮次的变差率
# --------------------------------------------------------------------------

def test_mining_effectiveness_splits_by_source():
    """按「本轮是否命中挖掘规则」分组，比较两组的变差率。"""
    rounds = [
        em._RoundOutcome(param_id=1, next_result='improved',
                         sources={'rule_miner'}),
        em._RoundOutcome(param_id=2, next_result='worse',
                         sources={'rule_miner'}),
        em._RoundOutcome(param_id=3, next_result='improved',
                         sources={'expert'}),
        em._RoundOutcome(param_id=4, next_result='worse',
                         sources={'expert'}),
        em._RoundOutcome(param_id=5, next_result='worse',
                         sources={'expert'}),
    ]
    metrics = em._mining_effectiveness(rounds)

    assert metrics['rounds_with_mining_rule'] == 2, metrics
    assert metrics['worse_rounds'] == 1, metrics
    assert metrics['worse_rate'] == 0.5, metrics
    assert metrics['rounds_without_mining_rule'] == 3, metrics
    assert metrics['worse_rounds_without'] == 2, metrics
    assert metrics['worse_rate_without'] == round(2 / 3, 4), metrics
    # 0.5 < 0.6667 ⇒ 挖掘规则参与时变差率**更低** ⇒ 参与轮次表现更好
    assert '挖掘规则参与时变差率更低' in metrics['verdict'], metrics['verdict']


def test_mining_verdict_reports_insufficient_samples():
    """对照组没有样本 ⇒ **明说样本不足**，不硬凑结论。"""
    rounds = [em._RoundOutcome(param_id=1, next_result='improved',
                               sources={'rule_miner'})]
    metrics = em._mining_effectiveness(rounds)

    assert metrics['worse_rate_without'] is None, metrics
    assert metrics['verdict'] == '样本不足，暂无法比较', metrics['verdict']


# --------------------------------------------------------------------------
# 4. 规则来源：明细条数 vs 建议条数
# --------------------------------------------------------------------------

def test_rule_source_metrics_separates_detail_and_suggestion_counts():
    """``rule_count``（规则明细条数）与 ``hit_count``（建议条数）**分开算**。

    【为什么】一条建议命中 3 条同来源规则 ⇒ 明细 +3、建议 +1
      ⇒ 两者混用会把「一条建议命中很多规则」说成「很多建议命中了它」。
    """
    rounds = [
        em._RoundOutcome(
            param_id=1, suggestions_total=2,
            sources={'rule_miner', 'expert'},
            source_rule_counts={'rule_miner': 3, 'expert': 1},
            source_hit_counts={'rule_miner': 1, 'expert': 2},
        ),
    ]
    metrics = em._rule_source_metrics(rounds)
    by_source = {m['source']: m for m in metrics}

    assert by_source['rule_miner']['rule_count'] == 3, by_source
    assert by_source['rule_miner']['hit_count'] == 1, by_source
    assert by_source['rule_miner']['hit_rate'] == 0.5, by_source
    assert by_source['expert']['rule_count'] == 1, by_source
    assert by_source['expert']['hit_count'] == 2, by_source


def test_legacy_matched_rules_have_no_source():
    """Q12 之前落库的明细**没有** ``rule_source`` ⇒ 归「未标注」，不猜。

    【注意】返回的是 ``['']`` 而不是 ``[]``：那条规则**确实存在**、确实被命中
      ⇒ 明细条数要计入；只是**来源未知**（空串）⇒ 在来源分布里单列为
      「未标注来源」，且**不**被当成「挖掘规则参与」。
    """
    item = {'param': 'inj_pres_1',
            'matched_rules': [{'rule': 'r1', 'weight': 1.0,
                               'raw_activation': 1.0}]}
    assert em._extract_source_entries(item) == ['']

    # 脏数据（非 dict / 非 list）也不能炸
    assert em._extract_source_entries(None) == []
    assert em._extract_source_entries({'matched_rules': 'x'}) == []
    assert em._extract_source_entries({'matched_rules': [None]}) == []


def test_legacy_round_is_not_counted_as_mining_participation():
    """存量轮次**不算**「挖掘规则参与」⇒ 早期数据不会污染 M5 的分子。"""
    rounds = [
        em._RoundOutcome(param_id=1, next_result='worse', sources={''}),
    ]
    metrics = em._mining_effectiveness(rounds)

    assert metrics['rounds_with_mining_rule'] == 0, metrics
    assert metrics['rounds_without_mining_rule'] == 1, metrics


# --------------------------------------------------------------------------
# 5. 收敛轮数：沿 parent 链回溯
# --------------------------------------------------------------------------

def test_chain_length_follows_parent_chain():
    """链长 = 沿 ``parent_param`` 回溯到链首的轮数（含自身）。"""
    parents = {1: None, 2: 1, 3: 2}
    assert em._chain_length(3, parents) == 3
    assert em._chain_length(1, parents) == 1


def test_chain_length_stops_at_cycle():
    """脏数据（父指回祖先）⇒ 不能死循环。"""
    parents = {1: 2, 2: 1}
    assert em._chain_length(1, parents) == 2


# --------------------------------------------------------------------------
# 6. 采集：建议轮 → 子轮 配对
# --------------------------------------------------------------------------

def test_collect_rounds_pairs_suggestion_with_child_round():
    """建议轮的效果**记在子轮**上（不是建议轮自己）。"""
    recs = [
        _make_rec(10, [_item('inj_pres_1', ['rule_miner'])]),
        _make_rec(20, [_item('inj_pres_1', ['expert'])]),
    ]
    children = [_make_child(11, 10), _make_child(21, 20)]
    tuning_rows = [
        {'process_parameter_id': 11, 'result': 'worse',
         'adjustments': {'changes': [{'param': 'inj_pres_1'}]}},
        {'process_parameter_id': 21, 'result': 'improved',
         'adjustments': {'changes': [{'param': 'other_param'}]}},
    ]
    with patch.object(em.Recommendation.objects, 'filter') as mf, \
            patch.object(em.ProcessParameter.objects, 'filter') as mp, \
            patch.object(em.TuningRecord.objects, 'filter') as mt:
        mf.return_value.order_by.return_value = recs
        mp.return_value.order_by.return_value = _Ordered(
            children, key=lambda c: (c.seq_idx, c.id))
        mt.return_value.values.return_value = tuning_rows
        rounds = em._collect_rounds(1, date.today())

    by_param = {r.param_id: r for r in rounds}

    mining = by_param[10]
    assert mining.next_param_id == 11, mining
    assert mining.next_result == 'worse', mining
    assert mining.worse is True, mining
    assert mining.sources == {'rule_miner'}, mining
    # 建议的参数**确实被改了** ⇒ 落地了（尽管结果变差）
    assert mining.landed_suggestions == 1, mining

    expert = by_param[20]
    assert expert.next_result == 'improved', expert
    assert expert.worse is False, expert
    assert expert.landed_suggestions == 0, expert


def test_collect_rounds_takes_earliest_child():
    """一轮有多个子轮 ⇒ 取**最早**的那一模（调机树有分支）。"""
    recs = [_make_rec(10, [_item('inj_pres_1', ['expert'])])]
    children = [_make_child(12, 10, seq_idx=3), _make_child(11, 10, seq_idx=1)]
    tuning_rows = [
        {'process_parameter_id': 12, 'result': 'worse', 'adjustments': {}},
        {'process_parameter_id': 11, 'result': 'improved', 'adjustments': {}},
    ]
    with patch.object(em.Recommendation.objects, 'filter') as mf, \
            patch.object(em.ProcessParameter.objects, 'filter') as mp, \
            patch.object(em.TuningRecord.objects, 'filter') as mt:
        mf.return_value.order_by.return_value = recs
        mp.return_value.order_by.return_value = _Ordered(
            children, key=lambda c: (c.seq_idx, c.id))
        mt.return_value.values.return_value = tuning_rows
        rounds = em._collect_rounds(1, date.today())

    assert len(rounds) == 1, rounds
    assert rounds[0].next_param_id == 11, rounds[0]
    assert rounds[0].next_result == 'improved', rounds[0]


# --------------------------------------------------------------------------
# 7. 出口：结构完整 + 空数据不炸
# --------------------------------------------------------------------------

def test_get_effect_metrics_returns_full_structure_when_empty():
    """没有任何调机记录时 ⇒ 结构完整、比率为空（**不 500**）。"""
    with patch.object(em.Recommendation.objects, 'filter') as mf, \
            patch.object(em.ProcessParameter.objects, 'filter') as mp, \
            patch.object(em.TuningRecord.objects, 'filter') as mt:
        mf.return_value.order_by.return_value = []
        mp.return_value.order_by.return_value = _Ordered(
            [], key=lambda c: (c.seq_idx, c.id))
        mp.return_value.values.return_value = []
        mt.return_value.values.return_value = []
        mt.return_value.values_list.return_value = []
        data = em.get_effect_metrics(1, days=30)

    for key in ('window', 'adoption', 'convergence', 'defects',
                'rule_sources', 'mining_effectiveness'):
        assert key in data, key
    assert data['adoption']['not_worse_rate'] is None, data
    assert data['adoption']['actual_landed_rate'] is None, data
    assert data['convergence']['avg_rounds_to_qualified'] is None, data
    assert data['defects'] == [], data
    assert data['rule_sources'] == [], data
    assert data['mining_effectiveness']['verdict'] == '样本不足，暂无法比较', data


def main():
    """独立跑法（不依赖 pytest）。"""
    cases = [
        test_adoption_excludes_pending_rounds,
        test_rate_is_none_without_samples,
        test_actual_landed_rate_counts_param_intersection,
        test_extract_changed_params_reads_adjustments,
        test_mining_effectiveness_splits_by_source,
        test_mining_verdict_reports_insufficient_samples,
        test_rule_source_metrics_separates_detail_and_suggestion_counts,
        test_legacy_matched_rules_have_no_source,
        test_legacy_round_is_not_counted_as_mining_participation,
        test_chain_length_follows_parent_chain,
        test_chain_length_stops_at_cycle,
        test_collect_rounds_pairs_suggestion_with_child_round,
        test_collect_rounds_takes_earliest_child,
        test_get_effect_metrics_returns_full_structure_when_empty,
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
