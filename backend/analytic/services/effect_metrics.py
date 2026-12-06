"""molding-optima 效果度量聚合服务（调机效果看板）。

**回答两个问题**：

1. **系统给的建议到底有多大用？** —— 未变差率 / 实际落地率 / 平均收敛轮次
2. **挖掘出来的规则到底有多大用？** —— 按来源分组后的变差率对比

【为什么单独成模块】：聚合分析归 ``analytic``（不属工艺 CRUD 域），
且**所有口径集中在这里** —— 口径一旦散落到各个调用点，迟早漂移。

============================ 口径定义（唯一真相源）============================

**「下一轮」怎么认**
    建议挂在第 N 轮（``Recommendation.process_parameter``），它的效果体现在
    **子轮**（``ProcessParameter.parent_param = 第 N 轮``）上 ⇒ 归因必须顺着
    ``parent_param`` 链**往下**找，不能拿建议轮自己的 ``TuningRecord``。
    调机树**有分支**（父未必是上一模）⇒ 一轮可能有多个子轮 ⇒ 取
    ``seq_idx`` 最小（最早的那一模）。

**「变差」怎么认**
    ``TuningRecord.result == 'worse'``。
    【注意】不是前端枚举的 ``ineffective`` —— 落库前经 ``TUNING_RESULT_MAP``
    映射（``ineffective → worse``），见 ``process/services/tuning.py``。

**「未变差」怎么认**
    子轮结果**不是** ``worse``（含 ``improved`` / ``unchanged`` / ``qualified`` /
    ``unqualified``）。
    【注意】**与 ``Recommendation.is_adopted`` 不是一回事**：后者只在
    ``ineffective`` 时置 False，语义是「训练标签」；且 ``unchanged``
    （没变差但也没变好）同样算「未变差」⇒ 叫「采纳率」会误导。

**「实际落地」怎么认**
    子轮 ``TuningRecord.adjustments.changes[].param`` 里出现了该建议的参数名
    ⇒ 用户**确实改了**。``adjustments`` 是「OLD vs NEW diff」⇒ 它反映的是
    **人改了什么**，与「系统建议了什么」取交集才是「被采纳」。

**「挖掘规则参与」怎么认**
    该轮建议的 ``matched_rules`` 里含**任一** ``rule_source == 'rule_miner'``
    的规则。来源信息只挂在规则级（``matched_rules`` 项）⇒ 建议级的
    ``source_type`` 用不上（挖掘规则走模糊引擎落库实为 ``'fuzzy'``）。

============================ 历史数据的边界 ============================

Q12 之前落库的 ``matched_rules`` **没有** ``rule_source`` 键 ⇒ 那些轮次归为
「未标注来源」⇒ **不猜、不回填**。这意味着「挖掘规则参与轮次」的样本从 Q12
上线后才开始积累 —— 早期数据只会落在「未参与」一侧。

=======================================================================
"""
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Set

from process.models import ProcessParameter, Recommendation, TuningRecord


logger = logging.getLogger(__name__)


#: 规则来源标签（与 ``RuleMethod.SOURCE_TYPES`` 对齐；空串 = 未标注）
SOURCE_LABELS: Dict[str, str] = {
    'expert': '专家经验',
    'rule_miner': '规则挖掘',
    'llm': '大模型生成',
    'portable': '可移植规则',
    '': '未标注来源',
}

#: 「变差」的落库口径（``TuningRecord.result``）
RESULT_WORSE = 'worse'
#: 「待验证」—— 还没试模，不计入任何比率的分母
RESULT_PENDING = 'pending'
#: 「合格」的落库口径
RESULT_QUALIFIED = 'qualified'
#: 挖掘规则的来源标记
MINING_SOURCE = 'rule_miner'

#: 缺陷分布 TOP N
DEFECT_TOP_N = 20


# ============================================================================
# 采集：把「建议轮 → 子轮」配成一条效果记录
# ============================================================================

@dataclass
class _RoundOutcome:
    """一轮建议的效果（挂在**建议轮**上）。

    Attributes
    ----------
    param_id : int
        建议所在轮的 parameter id。
    next_param_id : int | None
        子轮（效果发生在这一轮）；无子轮 = 建议还没被执行。
    next_result : str | None
        子轮的 ``TuningRecord.result``（``None`` = 子轮没有记录）。
    changed_params : set[str]
        子轮**实际改动**的参数名。
    sources : set[str]
        该轮建议命中过的规则来源类型。
    source_rule_counts : dict[str, int]
        来源类型 → 该来源的**命中规则明细条数**。
    source_hit_counts : dict[str, int]
        来源类型 → 含该来源规则的**建议条数**。
    suggestion_params : list[str]
        该轮建议涉及的参数名。
    suggestions_total : int
        该轮建议条数。
    landed_suggestions : int
        其中**确实被落地**（参数出现在子轮改动清单里）的条数。
    """

    param_id: int
    next_param_id: Optional[int] = None
    next_result: Optional[str] = None
    changed_params: Set[str] = field(default_factory=set)
    sources: Set[str] = field(default_factory=set)
    source_rule_counts: Dict[str, int] = field(default_factory=dict)
    source_hit_counts: Dict[str, int] = field(default_factory=dict)
    suggestion_params: List[str] = field(default_factory=list)
    suggestions_total: int = 0
    landed_suggestions: int = 0

    @property
    def evaluated(self) -> bool:
        """子轮是否已给出**有效结果**。

        ``pending``（还没试模）与缺记录都**不算** —— 否则未试模的轮次
        会被当成「没变差」，把比率系统性拉低。
        """
        return bool(self.next_result) and self.next_result != RESULT_PENDING

    @property
    def worse(self) -> bool:
        """子轮是否变差。"""
        return self.next_result == RESULT_WORSE


def _extract_source_entries(item: Any) -> List[str]:
    """一条建议命中规则明细里的**来源类型列表**（逐条明细，保留重复）。

    【注意】来源信息只挂在 ``matched_rules`` 项上；Q12 之前落库的数据
      **没有**这个键 ⇒ 返回空列表（归「未标注来源」，**不猜、不回填**）。
    """
    entries: List[str] = []
    if not isinstance(item, dict):
        return entries
    matched = item.get('matched_rules')
    if not isinstance(matched, list):
        return entries
    for entry in matched:
        if not isinstance(entry, dict):
            continue
        entries.append(str(entry.get('rule_source') or ''))
    return entries


def _extract_changed_params(adjustments: Any) -> Set[str]:
    """子轮**实际改动**的参数名集合（``adjustments.changes[].param``）。

    【注意】``adjustments`` 是「OLD vs NEW diff」⇒ 它反映的是**人改了什么**，
      而不是「系统建议了什么」⇒ 两者取交集才是「建议被落地了」。
    """
    changed: Set[str] = set()
    if not isinstance(adjustments, dict):
        return changed
    entries = adjustments.get('changes')
    if not isinstance(entries, list):
        return changed
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get('param')
        if name:
            changed.add(str(name))
    return changed


def _collect_rounds(company_id: int, start_date: date) -> List[_RoundOutcome]:
    """采集时间窗内的「建议轮 → 子轮」效果记录。"""
    recs = list(
        Recommendation.objects
        .filter(process_parameter__company_id=company_id,
                process_parameter__created_at__date__gte=start_date)
        .order_by('id')
    )
    if not recs:
        return []

    param_ids = [r.process_parameter_id for r in recs]

    # 子轮：调机树有分支 ⇒ 一轮可能有多个子轮 ⇒ 取最早的那一模
    first_child: Dict[int, ProcessParameter] = {}
    for child in (
        ProcessParameter.objects
        .filter(parent_param_id__in=param_ids)
        .order_by('seq_idx', 'created_at', 'id')
    ):
        first_child.setdefault(child.parent_param_id, child)

    records = {
        row['process_parameter_id']: row
        for row in (
            TuningRecord.objects
            .filter(process_parameter_id__in=[c.id for c in first_child.values()])
            .values('process_parameter_id', 'result', 'adjustments')
        )
    }

    rounds: List[_RoundOutcome] = []
    for rec in recs:
        outcome = _RoundOutcome(param_id=rec.process_parameter_id)
        items = rec.recommendations if isinstance(rec.recommendations, list) else []
        outcome.suggestions_total = len(items)

        params: List[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get('param')
            if name:
                params.append(str(name))
            entries = _extract_source_entries(item)
            outcome.sources.update(entries)
            for source in entries:
                outcome.source_rule_counts[source] = (
                    outcome.source_rule_counts.get(source, 0) + 1)
            # 同一来源在同一建议里命中多条规则 ⇒ **建议条数只算一次**
            for source in set(entries):
                outcome.source_hit_counts[source] = (
                    outcome.source_hit_counts.get(source, 0) + 1)
        outcome.suggestion_params = params

        child = first_child.get(rec.process_parameter_id)
        if child is not None:
            outcome.next_param_id = child.id
            row = records.get(child.id)
            if row is not None:
                outcome.next_result = row.get('result')
                outcome.changed_params = _extract_changed_params(
                    row.get('adjustments'))
                outcome.landed_suggestions = sum(
                    1 for name in params if name in outcome.changed_params)
        rounds.append(outcome)
    return rounds


# ============================================================================
# 指标
# ============================================================================

def _rate(numerator: int, denominator: int) -> Optional[float]:
    """比率；**无样本时返回 ``None``**（不返回 0.0 —— 0% 会被读成「最差」）。"""
    if denominator <= 0:
        return None
    return round(numerator / denominator, 4)


def _adoption_metrics(rounds: List[_RoundOutcome]) -> Dict[str, Any]:
    """采纳侧两个口径（**分母不同，别混**）。

    - **未变差率**：轮级 —— 已评价的轮里，子轮结果不是 ``worse`` 的占比。
    - **实际落地率**：建议条级 —— 建议涉及的参数里，确实出现在子轮改动
      清单中的占比。

    【注意】**为什么不叫「采纳率」**：``Recommendation.is_adopted`` 只在
      ``ineffective`` 时置 False，语义是「训练标签」；且 ``unchanged``
      （没变差但也没变好）也计入「未变差」⇒ 叫「采纳率」会误导。
    """
    evaluated = [r for r in rounds if r.evaluated]
    not_worse = [r for r in evaluated if not r.worse]
    suggestions_total = sum(r.suggestions_total for r in rounds)
    landed = sum(r.landed_suggestions for r in rounds)
    return {
        'rounds_total': len(rounds),
        'rounds_evaluated': len(evaluated),
        'not_worse_rounds': len(not_worse),
        'not_worse_rate': _rate(len(not_worse), len(evaluated)),
        'suggestions_total': suggestions_total,
        'landed_suggestions': landed,
        'actual_landed_rate': _rate(landed, suggestions_total),
    }


def _chain_length(param_id: int, parents: Dict[int, Optional[int]]) -> int:
    """从该轮回溯到链首的**轮数**（含自身）。

    【注意】**防环**：脏数据可能让 ``parent_param`` 指回祖先 ⇒ 用 ``seen`` 兜住。
    """
    length = 1
    seen = {param_id}
    current = parents.get(param_id)
    while current is not None and current in parents and current not in seen:
        seen.add(current)
        length += 1
        current = parents.get(current)
    return length


def _convergence_metrics(company_id: int, start_date: date) -> Dict[str, Any]:
    """平均收敛轮次：**从链首走到 ``qualified`` 用了多少轮**。

    【注意】**怎么算链长**：沿 ``parent_param`` 向上回溯到根（父为空 /
      不在时间窗内为止）⇒ 链长 = 收敛轮数。用 ``seq_idx`` 差值会因
      **调机树有分支**（父未必是上一模）而算错。
    """
    qualified_ids = list(
        TuningRecord.objects
        .filter(process_parameter__company_id=company_id,
                process_parameter__created_at__date__gte=start_date,
                result=RESULT_QUALIFIED)
        .values_list('process_parameter_id', flat=True)
    )
    if not qualified_ids:
        return {
            'qualified_rounds': 0,
            'avg_rounds_to_qualified': None,
            'min_rounds': None,
            'max_rounds': None,
        }
    parents = {
        row['id']: row['parent_param_id']
        for row in (
            ProcessParameter.objects
            .filter(company_id=company_id, created_at__date__gte=start_date)
            .values('id', 'parent_param_id')
        )
    }
    lengths = [_chain_length(pid, parents) for pid in qualified_ids]
    return {
        'qualified_rounds': len(lengths),
        'avg_rounds_to_qualified': round(sum(lengths) / len(lengths), 2),
        'min_rounds': min(lengths),
        'max_rounds': max(lengths),
    }


def _defect_distribution(company_id: int, start_date: date) -> List[Dict[str, Any]]:
    """缺陷类型分布（TOP N）—— 按反馈**条数**计。"""
    counter: Counter = Counter()
    rows = (
        TuningRecord.objects
        .filter(process_parameter__company_id=company_id,
                process_parameter__created_at__date__gte=start_date)
        .values_list('defect_feedbacks', flat=True)
    )
    for feedbacks in rows:
        for feedback in feedbacks or []:
            if not isinstance(feedback, dict):
                continue
            name = feedback.get('keyword_name')
            if name:
                counter[str(name)] += 1
    return [
        {'name': name, 'count': count}
        for name, count in counter.most_common(DEFECT_TOP_N)
    ]


def _rule_source_metrics(rounds: List[_RoundOutcome]) -> List[Dict[str, Any]]:
    """规则来源分布与命中率。

    - ``rule_count``：该来源的**命中规则明细条数**
      （一条建议命中 3 条同来源规则 ⇒ +3）
    - ``hit_count``：含该来源规则的**建议条数**
      （同上那条建议 ⇒ +1）
    - ``hit_rate``：``hit_count`` / 建议总条数
    """
    rule_counts: Counter = Counter()
    hit_counts: Counter = Counter()
    suggestions_total = 0
    for outcome in rounds:
        suggestions_total += outcome.suggestions_total
        rule_counts.update(outcome.source_rule_counts)
        hit_counts.update(outcome.source_hit_counts)

    items = [
        {
            'source': source,
            'label': SOURCE_LABELS.get(source, source),
            'rule_count': count,
            'hit_count': hit_counts.get(source, 0),
            'hit_rate': _rate(hit_counts.get(source, 0), suggestions_total),
        }
        for source, count in rule_counts.most_common()
    ]
    return items


def _mining_verdict(rate_with: Optional[float],
                    rate_without: Optional[float]) -> str:
    """一句话结论（**样本不足时明说**，不硬凑结论）。"""
    if rate_with is None or rate_without is None:
        return '样本不足，暂无法比较'
    if rate_with < rate_without:
        return ('挖掘规则参与时变差率更低（%.1f%% < %.1f%%）⇒ 参与轮次表现更好'
                % (rate_with * 100, rate_without * 100))
    if rate_with > rate_without:
        return ('挖掘规则参与时变差率更高（%.1f%% > %.1f%%）⇒ 参与轮次表现更差'
                % (rate_with * 100, rate_without * 100))
    return '两者变差率相同（%.1f%%）' % (rate_with * 100)


def _mining_effectiveness(rounds: List[_RoundOutcome]) -> Dict[str, Any]:
    """**核心指标**：挖掘规则参与的那些轮次，变差率是不是更低。

    口径：

    - 「参与」= 该轮建议命中了至少一条**挖掘规则**
      （``rule_source == 'rule_miner'``）
    - 「变差」= 子轮 ``TuningRecord.result == 'worse'``
    - 只统计**已评价**的轮（子轮有结果且不是 ``pending``）
      ⇒ 否则未试模的轮次会被算进分母，把比率系统性拉低
    """
    evaluated = [r for r in rounds if r.evaluated]
    with_mining = [r for r in evaluated if MINING_SOURCE in r.sources]
    without_mining = [r for r in evaluated if MINING_SOURCE not in r.sources]
    worse_with = sum(1 for r in with_mining if r.worse)
    worse_without = sum(1 for r in without_mining if r.worse)
    rate_with = _rate(worse_with, len(with_mining))
    rate_without = _rate(worse_without, len(without_mining))
    return {
        'rounds_with_mining_rule': len(with_mining),
        'worse_rounds': worse_with,
        'worse_rate': rate_with,
        'rounds_without_mining_rule': len(without_mining),
        'worse_rounds_without': worse_without,
        'worse_rate_without': rate_without,
        'verdict': _mining_verdict(rate_with, rate_without),
    }


# ============================================================================
# 出口
# ============================================================================

def get_effect_metrics(company_id: int, days: int = 30) -> Dict[str, Any]:
    """调机效果度量聚合（dashboard 效果看板的数据源）。

    Args:
        company_id: 公司 ID（多租户隔离）。
        days: 统计窗口天数（默认 30）。

    Returns:
        见模块文档「口径定义」段；各比率字段在**无样本时为 ``None``**
        （不返回 0.0 —— 0% 会被读成「最差」）。
    """
    days = max(1, int(days))
    start_date = date.today() - timedelta(days=days - 1)
    rounds = _collect_rounds(company_id, start_date)
    return {
        'window': {
            'days': days,
            'start': start_date.isoformat(),
            'end': date.today().isoformat(),
        },
        'adoption': _adoption_metrics(rounds),
        'convergence': _convergence_metrics(company_id, start_date),
        'defects': _defect_distribution(company_id, start_date),
        'rule_sources': _rule_source_metrics(rounds),
        'mining_effectiveness': _mining_effectiveness(rounds),
    }
