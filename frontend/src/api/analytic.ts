/** 效果度量（analytic）API 封装：后端前缀 /api/analytic/，聚合口径的唯一真相源在 backend/analytic/services/effect_metrics.py */

import request from '@/utils/request'
import type { ApiEnvelope } from '@/types/api'
import type { EffectMetrics } from '@/types/effect-metrics'

/**
 * 调机效果度量聚合（未变差率 / 实际落地率 / 收敛轮次 / 缺陷分布 / 规则来源 / 挖掘规则有效性）
 * @param days 统计窗口天数（后端夹到 1~365，非法值回落默认 30）
 */
export function getEffectMetrics(days: number = 30): Promise<ApiEnvelope<EffectMetrics>> {
  return request({
    url: '/api/analytic/effect-metrics/',
    method: 'get',
    params: { days },
  })
}