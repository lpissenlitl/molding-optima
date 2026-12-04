/**
 * 缺陷域的公共常量 —— 缺陷口径的单一来源：类别 / 程度 / 位置
 *
 * - 类别：常见缺陷的业务展示顺序（现场经验排序）
 * - 程度：缺陷档位的中文标签（档位词 low/medium/high 由 rule-const.ts 的 LEVEL_WORDS 给出）
 * - 位置：缺陷位置契约（前端侧定义，与后端 services/optimize_chain/position_contract.py 同源）
 */
import { settingProcessForm } from './process-const'

// ---- 缺陷类别 ----

/**
 * 缺陷类型业务展示顺序（前端展示规则）
 * - 常见缺陷排前面（现场经验排序），顺序变更只改本文件、不改 DB
 * - 匹配用 keyword_alias（中文显示名）而非 keyword_name（英文 code），需完全一致才命中
 * - 后端 listRuleKeywords 只按 id/created_at 排序、不保证业务顺序；后端返回中未在本表的 keyword 视为「不常见」排到末尾
 */
export const COMMON_DEFECT_ORDER: string[] = [
  '短射',     // SHORTSHOT
  '缩水',     // SHRINKAGE
  '飞边',     // FLASH
  '气纹',     // GASVEINS
  '熔接痕',   // WELDLINE
  '料花',     // MATERIALFLOWER
  '困气',     // AIRTRAP
  '色差',     // ABERRATION
  '烧焦',     // BURN
  '水波纹',   // WATERRIPPLE
  '脱模不良', // HARDDEMOLDING
  '顶白',     // TOPWHITE
  '变形',     // WARPING
  '尺寸偏大', // OVERSIZE
  '尺寸偏小', // UNDERSIZE
  '浇口印',   // GATEMARK
  '阴阳面',   // SHADING
]

/**
 * 对 RuleKeyword[] 按常见缺陷顺序排序
 * 排序规则：双方都命中 COMMON_DEFECT_ORDER → 按该顺序排；只有一方命中 → 命中方排前；都不命中 → 保持原顺序
 * 注意：不修改原数组，返回新数组（computed 中更安全）；匹配 key 是 keyword_alias（为空时降级为 keyword_name），完全等价比较不做模糊匹配
 */
export function sortDefectsByCommon<
  T extends { keyword_name: string; keyword_alias?: string | null },
>(defects: T[]): T[] {
  const orderMap = new Map<string, number>()
  COMMON_DEFECT_ORDER.forEach((name, idx) => orderMap.set(name, idx))

  // 用 indexed 包装以保证原顺序稳定性（都不在表中时按原顺序）
  const indexed = defects.map((d, originalIdx) => ({ d, originalIdx }))
  indexed.sort((a, b) => {
    const aKey = a.d.keyword_alias || a.d.keyword_name
    const bKey = b.d.keyword_alias || b.d.keyword_name
    const aOrder = orderMap.get(aKey)
    const bOrder = orderMap.get(bKey)
    if (aOrder !== undefined && bOrder !== undefined) return aOrder - bOrder
    if (aOrder !== undefined) return -1
    if (bOrder !== undefined) return 1
    // 都不在表中：保持原顺序（stable）
    return a.originalIdx - b.originalIdx
  })
  return indexed.map(({ d }) => d)
}

// ---- 缺陷程度 ----

/**
 * 缺陷档位词 → 中文标签
 * - 与 PARAMETER_LEVEL_LABELS 同源分叉：同一个 `low` 在缺陷侧是「轻微」、在参数侧是「偏小」
 * - 5/7 档标签是 fuzzy_level=5/7 的兜底标签表，业务下拉只出 3 档
 */
export const DEFECT_LEVEL_LABELS: Record<string, string> = {
  low: '轻微',
  medium: '中等',
  high: '严重',
  very_low: '极轻微',
  very_high: '极严重',
  extremely_low: '极其轻微',
  extremely_high: '极其严重',
}

// ---- 缺陷位置（契约）----

/** 契约版本 —— 与后端契约版本对应，定义变更时两侧同步递增 */
export const POSITION_CONTRACT_VERSION = '1.0'

/** 位置组 —— 前缀承载工艺动作组，不承载单个缺陷 */
export type PositionGroup = 'fill' | 'pack'

/** 段位来源组 —— 段数上界取自工艺参数记录表的哪一组 */
export type PositionStageGroup = 'injection' | 'holding'

export interface PositionGroupSpec {
  /** 位置编码前缀，提交给后端的值以此开头 */
  prefix: string
  /** 组的中文动作名，用于展示与提示 */
  actionLabel: string
  /** 下拉显示名模板，{n} 是段号 */
  labelTemplate: string
  /** 段号方向说明 */
  orderNote: string
  /** 段数上界取自工艺参数记录表的哪一组 */
  stageGroup: PositionStageGroup
  /** 本轮段数取自哪个扁平工艺参数 */
  boundParam: 'inj_stg' | 'hold_stg'
}

/**
 * 位置组定义
 * - 充填序：注射多段对应产品沿充填方向的空间分段，1 = 近浇口 → n = 充填末端
 * - 保压序：保压多段按时间与固化进程序列划分补偿区域，1 = 远端末端 → n = 近浇口
 * - 两套坐标系方向相反，同一个段号在两组里指的是不同位置，不可互换
 */
export const POSITION_GROUPS: Record<PositionGroup, PositionGroupSpec> = {
  fill: {
    prefix: 'POS_FILL_',
    actionLabel: '充填',
    labelTemplate: '充填{n}段',
    orderNote: '1 = 近浇口 → n = 充填末端',
    stageGroup: 'injection',
    boundParam: 'inj_stg',
  },
  pack: {
    prefix: 'POS_PACK_',
    actionLabel: '保压',
    labelTemplate: '保压{n}段',
    orderNote: '1 = 远端末端 → n = 近浇口',
    stageGroup: 'holding',
    boundParam: 'hold_stg',
  },
}

/**
 * 缺陷码到位置组的映射
 * - 归属哪个组由位置语义决定，不由调机阶段决定
 * - 未登记的缺陷码不出候选，用户仍可手填自定义位置
 */
export const DEFECT_POSITION_GROUPS: Record<string, PositionGroup[]> = {
  SHORTSHOT: ['fill'],
  FLASH: ['fill'],
  SHRINKAGE: ['pack'],
  UNDERSIZE: ['pack'],
  OVERSIZE: ['pack'],
  WARPING: ['fill'],
  WELDLINE: ['fill'],
  TOPWHITE: ['fill'],
  GASVEINS: ['fill'],
  WATERRIPPLE: ['fill'],
  AIRTRAP: ['fill'],
  MATERIALFLOWER: ['fill'],
  BURN: ['fill'],
  HARDDEMOLDING: ['fill'],
  ABERRATION: ['fill'],
  GATEMARK: ['fill'],
  SHADING: ['fill'],
}

export interface DefectPositionOption {
  /** 位置编码，提交给后端的值 */
  value: string
  /** 下拉显示名 */
  label: string
  /** 所属位置组 */
  group: PositionGroup
  /** 段号，从 1 起 */
  order: number
}

/**
 * 本轮工艺参数 —— 决定各组实际可选到第几段
 * - 键名用扁平工艺参数名，与后端契约的 boundParam 同名
 */
export interface PositionStageContext {
  /** 本轮注射段数 */
  inj_stg?: number | null
  /** 本轮保压段数 */
  hold_stg?: number | null
}

/** 取位置组在工艺参数记录表里的最大段号 */
function maxSlotsOf(group: PositionGroup): number {
  const stageGroup = POSITION_GROUPS[group].stageGroup
  return stageGroup === 'injection'
    ? settingProcessForm.injection.max_stage
    : settingProcessForm.holding.max_stage
}

/** 取本轮实际段数；缺失或非正数时返回 null，表示不构成约束 */
function boundOf(group: PositionGroup, context: PositionStageContext): number | null {
  const stage = Number(context[POSITION_GROUPS[group].boundParam])
  if (!Number.isFinite(stage) || stage <= 0) return null
  return Math.floor(stage)
}

/**
 * 生成某缺陷的位置候选
 * - 候选集合由缺陷归属的位置组决定，缺陷不归属的组不出
 * - 每组段数上界取工艺参数记录表的最大段号，再按本轮实际段数截断
 * - 本轮段数缺失时只按最大段号出候选，不把用户挡在门外
 */
export function getDefectPositionOptions(
  defectCode?: string | null,
  context: PositionStageContext = {},
): DefectPositionOption[] {
  const groups = DEFECT_POSITION_GROUPS[String(defectCode || '')] || []
  const options: DefectPositionOption[] = []
  for (const group of groups) {
    const spec = POSITION_GROUPS[group]
    const bound = boundOf(group, context)
    const limit = bound === null
      ? maxSlotsOf(group)
      : Math.min(maxSlotsOf(group), bound)
    for (let order = 1; order <= limit; order++) {
      options.push({
        value: `${spec.prefix}${order}`,
        label: spec.labelTemplate.replace('{n}', String(order)),
        group,
        order,
      })
    }
  }
  return options
}

/** 判断一个位置值是不是契约位置值（用于自定义值的提示） */
export function isKnownDefectPosition(value?: string | null): boolean {
  if (!value) return true
  return Object.values(POSITION_GROUPS).some(spec => {
    if (!value.startsWith(spec.prefix)) return false
    const tail = value.slice(spec.prefix.length)
    return /^\d+$/.test(tail) && Number(tail) >= 1
  })
}
