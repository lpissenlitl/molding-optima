/** 创建长度为 length 的数组，每个元素是 value 的独立副本：基本类型直接复用，数组/普通对象走浅拷贝，null/undefined/非对象直接使用 */

export function initArray<T>(length: number, value: T): T[] {
  if (length <= 0) return []

  // 提前判断一次 value 类型，避免在循环中重复判断
  let factory: () => T

  if (value === null || typeof value !== "object") {
    // 基本类型或 null：直接复用
    factory = () => value
  } else if (Array.isArray(value)) {
    // 数组：返回新数组（浅拷贝）
    factory = () => [...value] as T
  } else if (value instanceof Date) {
    // 可选：特殊对象处理（如 Date）
    factory = () => new Date(value) as unknown as T
  } else if (value instanceof RegExp) {
    factory = () => new RegExp(value.source, value.flags) as unknown as T
  } else {
    // 普通对象：返回新对象（浅拷贝）
    factory = () => ({ ...value })
  }

  return Array.from({ length }, factory)
}

// 拷贝array的内容，不要改变source array的长度
export function deepCopyArray(source: any, target: any) {
  for (let i = 0;i < target.length;++i) {
    const item = target[i]
    if (Array.isArray(item)) {
      deepCopyArray(source[i], item)
    } else {
      source[i] = item
    }
  }
}

// 拷贝object，不要修改object中array的长度
export function deepCopyObject(source: any, target: any) {
  for (const item in target) {
    if (Array.isArray(target[item])) {
      deepCopyArray(source[item], target[item])
    } else {
      if (Object.prototype.hasOwnProperty.call(source, item)) {
        source[item] = target[item]
      }
    }
  }
}


export function arrayToMap(array: any[]) {
  return Object.fromEntries(array.map(item => [item.value, item.label]))
}

/** 选项项的最小结构：value 为后端 code，label 为中文标签 */
export interface OptionItem {
  value: string | number | boolean
  label: string
}

/**
 * 反查规范 value（code）：入参既可以是 code，也可以是中文标签
 * - 命中 code → 原样返回
 * - 命中 label → 返回该 label 对应的 code
 * - 未命中 → 原样返回（容忍后端写入的未登记值）
 */
export function resolveOptionValue(value: any, options: OptionItem[]): any {
  if (value === null || value === undefined || value === '') return value
  const hit = options.find((opt) => opt.value === value || opt.label === value)
  return hit ? hit.value : value
}

/** 取中文标签：入参既可以是 code，也可以是中文标签；未命中时回退为原值 */
export function getOptionLabel(value: any, options: OptionItem[]): string {
  if (value === null || value === undefined || value === '') return ''
  const hit = options.find((opt) => opt.value === value || opt.label === value)
  return hit ? hit.label : String(value)
}