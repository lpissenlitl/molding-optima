/** 工艺模块共享枚举：起源类型 / 参数来源（前端唯一来源，与后端 choices 对齐） */

/** 起源类型中文标签（对应后端 PROCESS_CONDITION_ORIGIN_CHOICES，9 种） */
export const ORIGIN_MAP: Record<string, string> = {
  manual_creation: '手工新建',
  template_based: '基于模板',
  ai_recommendation: 'AI 推荐',
  doe_experiment: 'DOE 实验',
  legacy_import: '历史导入',
  equipment_capture: '设备捕获',
  process_transplant: '工艺移植',
  tuning_archive: '调机归档',
  archive_derivation: '基于现有档案派生',
}

/** 起源类型筛选项（搜索表单下拉） */
export const ORIGIN_OPTIONS = Object.entries(ORIGIN_MAP).map(([value, label]) => ({
  label,
  value,
}))

/** 取起源类型中文标签，未知值原样返回（不臆造） */
export function originLabel(origin?: string | null): string {
  if (!origin) return ''
  return ORIGIN_MAP[origin] ?? origin
}

/** 参数来源中文标签（对应后端 ProcessParameter.PARAMETER_SOURCE_CHOICES） */
export const PARAM_SOURCE_LABEL: Record<string, string> = {
  unknown: '未知',
  manual: '手工录入',
  import: '外部导入',
  algorithm_init: '算法初始化',
  system_inferred: '系统推理',
  manual_adjusted: '人工调整',
  equipment_sync: '设备同步',
  template_copy: '模板复制',
  ai_recommended: 'AI 推荐',
  process_transplant: '工艺移植',
}

/** 取参数来源中文标签，未知值原样返回（不臆造） */
export function paramSourceLabel(source?: string | null): string {
  if (!source) return ''
  return PARAM_SOURCE_LABEL[source] ?? source
}
