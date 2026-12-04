/** 工艺移植页共享类型（源选择 / 目标选择） */

/** 源工艺选择结果 */
export interface SourceSelection {
  /** 源工艺条件 ID */
  condition_id: number
  /** 源工艺参数 ID（移植的入参） */
  parameter_id: number
  /** 源工艺条件（扁平结构） */
  condition: any
  /** 源工艺参数（flat 字段）—— 用户选中的那一轮参数 */
  parameter: any
  /** 源参数的前端嵌套结构（由选中轮次翻译而来，页面直接在其上做人工修正） */
  setting_process: any
  /** 源机台（机台详情） */
  machine: any
  /** 源射台（射台规格） */
  unit: any
  /** 源射台序号（0-based） */
  injection_index: number
  /** 射台级单位（标准单位口径：MPa / mm/s / rpm / ℃） */
  unit_display: Record<string, string>
}

/** 目标机台选择结果 */
export interface TargetSelection {
  /** 目标注塑机 ID */
  machine_id: number
  /** 目标射台序号（0-based） */
  injection_index: number
  /** 目标机台（机台详情） */
  machine: any
  /** 目标射台（射台规格） */
  unit: any
  /** 射台级单位（标准单位口径） */
  unit_display: Record<string, string>
}
