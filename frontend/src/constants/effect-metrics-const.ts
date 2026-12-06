/** 效果看板常量：统计窗口选项与默认天数（后端 window.days 口径一致） */

/** 可选统计窗口（后端允许 1~365） */
export const EFFECT_METRIC_DAY_OPTIONS = [
  { label: '近 7 天', value: 7 },
  { label: '近 30 天', value: 30 },
  { label: '近 90 天', value: 90 },
]

/** 默认统计窗口天数 */
export const DEFAULT_EFFECT_METRIC_DAYS = 30
