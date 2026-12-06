/** 调机效果度量类型定义：与后端 analytic/services/effect_metrics.py 的出口结构逐字段对齐 */

/**
 * 比率字段
 * ⚠️ 无样本时后端返回 null（**不是 0**）—— 0% 会被读成「最差」
 *    ⇒ 前端必须显示占位符而不是 0%
 */
export type EffectRate = number | null

/** 统计窗口 */
export interface EffectMetricsWindow {
  /** 窗口天数 */
  days: number
  /** 起始日（YYYY-MM-DD） */
  start: string
  /** 结束日（YYYY-MM-DD） */
  end: string
}

/**
 * 采纳侧两个口径（**分母不同，别混**）
 * - not_worse_rate：轮级 —— 已评价的轮里子轮结果不是 worse 的占比
 * - actual_landed_rate：建议条级 —— 建议参数出现在子轮改动清单中的占比
 */
export interface EffectAdoptionMetrics {
  rounds_total: number
  rounds_evaluated: number
  not_worse_rounds: number
  not_worse_rate: EffectRate
  suggestions_total: number
  landed_suggestions: number
  actual_landed_rate: EffectRate
}

/** 收敛轮次（从链首走到 qualified 的轮数） */
export interface EffectConvergenceMetrics {
  qualified_rounds: number
  avg_rounds_to_qualified: number | null
  min_rounds: number | null
  max_rounds: number | null
}

/** 缺陷分布一项（按反馈条数计） */
export interface EffectDefectItem {
  name: string
  count: number
}

/**
 * 规则来源分布一项
 * - rule_count：命中该来源的**规则明细条数**
 * - hit_count：含该来源规则的**建议条数**
 */
export interface EffectRuleSourceItem {
  /** 来源类型（expert / rule_miner / llm / portable / '' 未标注） */
  source: string
  /** 中文标签 */
  label: string
  rule_count: number
  hit_count: number
  hit_rate: EffectRate
}

/** 挖掘规则有效性（**核心指标**）：按「本轮是否命中挖掘规则」分组的变差率对比 */
export interface EffectMiningMetrics {
  rounds_with_mining_rule: number
  worse_rounds: number
  worse_rate: EffectRate
  rounds_without_mining_rule: number
  worse_rounds_without: number
  worse_rate_without: EffectRate
  /** 一句话结论（样本不足时后端明说「样本不足，暂无法比较」） */
  verdict: string
}

/** 效果度量聚合出口 */
export interface EffectMetrics {
  window: EffectMetricsWindow
  adoption: EffectAdoptionMetrics
  convergence: EffectConvergenceMetrics
  defects: EffectDefectItem[]
  rule_sources: EffectRuleSourceItem[]
  mining_effectiveness: EffectMiningMetrics
}
