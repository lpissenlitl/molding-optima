// 浇口信息
import { resolveOptionValue, type OptionItem } from '@/utils/array-utils'

export const gateForm = {
  gate_shape: null,
  gate_type: null,
  gate_count: null,
  location_description: null,
  // --- 矩形 --
  length: null,
  width: null,
  // --- 圆形 --
  diameter: null,
  // --- 梯形 ---
  top_length: null,
  bottom_length: null,
  height: null,
  // --- 环形 ---
  outer_diameter: null,
  inner_diameter: null,
  gap: null
}

// 型腔信息
export const cavityForm = {
  id: null,
  cavity_count_per_shot: 1,
  product_name: null,
  product_code: null,
  max_flow_length: null,
  ave_wall_thickness: null,
  min_wall_thickness: null,
  max_wall_thickness: null,
  projected_area_per_cavity: null,
  estimated_weight_per_cavity: null,
  // --- 浇口 ---
  gates: [structuredClone(gateForm)]
}

// 浇注系统信息
export const gatingSystemForm = {
  id: null,
  // --- 流道类型 ---
  runner_type: "hot_runner",
  total_product_weight: null,
  // --- 热流道系统（热流道 & 热转冷） ---
  hot_runner_supplier: null,
  hot_runner_system_type: null,
  valve_actuation_type: null,
  hot_runner_manifold_zones: null,
  hot_runner_nozzle_count: null,
  
  has_sequencing_control: false,
  sequencing_control_method: null,
  // --- 主流道衬套（冷流道 & 热转冷） ---
  runner_weight: null,
  runner_length: null,
  sprue_bushing_outer_dia: null,
  sprue_bushing_bore_dia: null,
  sprue_bushing_radius: null,
  sprue_bushing_angle: null,
  sprue_bushing_material: null,
  sprue_bushing_standard: null,
  // --- 型腔 ---
  cavities: [structuredClone(cavityForm)]
}

// 冷却系统信息
export const coolingSystemForm = {
  id: null,
  // --- 型腔信息 ---
  cooling_cavity_type: null,
  cooling_cavity_circuit_count: null,
  cooling_cavity_layout: null,
  cooling_cavity_pipe_diameter: null,
  cooling_cavity_fitting_type: null,
  cooling_cavity_fitting_count: null,
  cooling_cavity_fitting_labels: null,
  cooling_cavity_fitting_seal_method: null,
  // --- 型芯信息 ---
  cooling_core_type: null,
  cooling_core_circuit_count: null,
  cooling_core_layout: null,
  cooling_core_pipe_diameter: null,
  cooling_core_fitting_type: null,
  cooling_core_fitting_count: null,
  cooling_core_fitting_labels: null,
  cooling_core_fitting_seal_method: null,
}

// 顶出系统信息
export const ejectionSystemForm = {
  id: null,

  ejection_type: null,
  reset_method: null,
  ejector_rod_hole_type: null,
  ejector_rod_hole_diameter: null,
  ejector_rod_hole_depth: null,
  ejector_rod_hole_spacing_x: null,
  ejector_rod_hole_spacing_y: null,
  ejection_stroke: null,
  has_pre_ejection: null,
  pre_ejection_stroke: null,
  estimated_ejection_force: null,
}

// 模具信息
export const moldInfoForm = {
  id: null,
  project_id: null,
  // --- 状态信息 ---
  status: null,
  // --- 基本信息 ---
  mold_no: null,
  mold_name: null,
  mold_type: null,
  category: null,
  structure: null,
  shot_count: 1,
  cavity_layout: null,
  cavity_count: null,
  target_cycle_time: null,
  recommended_tonnage: null,
  total_injection_weight: null,
  // --- 动作机构与特殊加工 ---
  mechanism: null,
  special_processes: [],
  // --- WBS ---
  wbs: null,
  // --- 产品分类 ---
  product_category: null,
  product_subcategory: null,  
  product_model: null,
  product_description: null,
  // --- 模具外形尺寸&重量 ---
  mold_length: null,
  mold_width: null,
  mold_thickness: null,
  mold_weight: null,
  // --- 浇注系统 ---
  gating_systems: [structuredClone(gatingSystemForm)],
  // --- 冷却系统 ---
  cooling_system: structuredClone(coolingSystemForm),
  // --- 顶出系统 ---
  ejection_system: structuredClone(ejectionSystemForm),
  // --- 吊装结构 ---
  handling_type: null,
  handling_thread_size: null,
  handling_thread_depth: null,
  handling_point_count: null,
  handling_position: null,
  // --- 定位圈 ---
  locating_ring_outer_dia: null,
  locating_ring_inner_dia: null,
  locating_ring_height: null,
  locating_ring_material: null,
  locating_ring_standard: null,
  mov_half_locating_ring_outer_dia: null,
  mov_half_locating_ring_inner_dia: null,
  mov_half_locating_ring_height: null,
  // --- 导向与定位结构 ---
  guide_pin_diameter: null,
  guide_pin_count: null,
  has_precision_locator: null,
  locator_type: null,
  locator_position: null,
  // --- 开模与锁模 ---
  part_removal_action: null,
  runner_separation_distance: null,
  recommended_opening_stroke: null,
  min_clamping_force: null,
}

// 模具类型
export const moldTypeOptions = [
  { label: "注塑模具", value: "injection" },
  { label: "冲压模具", value: "stamping" },
  // 暂未启用的模具类型（预留）
  // 压铸模具(die_casting) / 吹塑模具(blow_molding) / 挤出模具(extrusion) / 压缩成型模具(compression) / 传递模(transfer) / 滚塑模具(rotational) / 热成型模具(thermoforming) / 发泡模具(foam) / 硅胶模具(silicone) / 其他(others)

]

// 模具类别
export const moldCategoryOptions = [
  { label: "汽车", value: "automotive" },
  { label: "家电", value: "home_appliance" },
  { label: "白电", value: "white_goods" },
  { label: "黑电", value: "black_goods" },
  { label: "医疗", value: "medical" },
  { label: "消费电子", value: "consumer_electronics" },
  { label: "包装", value: "packaging" },
  { label: "工业零部件", value: "industrial_component" },
  { label: "连接器/接插件", value: "connector" },
  { label: "光学镜片", value: "optical_lens" },
  { label: "日用品", value: "daily_necessities" },
  { label: "其他", value: "others" }
]

// 开合结构
export const moldStructureOptions = [
  { label: "两板模", value: "two_plate" },
  { label: "三板模", value: "three_plate" },
  { label: "热流道模", value: "hot_runner" },
  { label: "冷流道模", value: "cold_runner" },
  { label: "叠层模", value: "stack_mold" },
  { label: "家族模", value: "family_mold" },
  { label: "镶件模", value: "insert_mold" },
  { label: "脱螺纹模", value: "unscrewing_mold" },
  { label: "气体辅助成型模", value: "gas_assist" },
  { label: "其他", value: "others" }
]

// 成型次数
export const shotCountOptions = [
  { label: "1次", value: 1 },
  { label: "2次", value: 2 },
  { label: "3次", value: 3 },
  { label: "4次", value: 4 },
  { label: "5次", value: 5 },
]

// 推荐成型吨位
export const recommendedTonnageOptions = [
  { label: "260T", value: 260 },
  { label: "470T", value: 470 },
  { label: "900T", value: 900 },
  { label: "1000T", value: 1000 },
  { label: "2000T", value: 2000 },
  { label: "4000T", value: 4000 },
]

// 取件方式
export const partRemovalActionOptions = [
  { label: "手工取件", value: "manual" },
  { label: "机械手取件", value: "robot" },
  { label: "自动掉落", value: "drop" }
]

// 精定位类型
export const locatorTypeOptions = [
  { label: "锥形锁", value: "taper_lock" },
  { label: "边锁", value: "side_lock" },
  { label: "楔形锁", value: "heel_block" }
]

// 动作机构
export const mechanismOptions = [
  { label: "无", value: "none" },
  { label: "滑块", value: "slide_core" },
  { label: "斜顶", value: "lift_core" },
  { label: "转盘式", value: "rotary_table" },
  { label: "转轴式", value: "rotary_core" },
  { label: "油缸抽芯", value: "hydraulic_cylinder" },
  { label: "电机驱动", value: "motor_driven" }
]

// 特殊加工（后端为字符串列表字段，存中文标签）
export const specialProcessOptions = [
  { label: "气体辅助", value: "气体辅助" },
  { label: "嵌件成型", value: "嵌件成型" },
  { label: "发泡成型", value: "发泡成型" },
  { label: "包胶成型", value: "包胶成型" },
  { label: "加压", value: "加压" },
  { label: "氮气注射", value: "氮气注射" },
  { label: "延时", value: "延时" },
  { label: "加压延时", value: "加压延时" },
  { label: "氮气延时", value: "氮气延时" }
]

// 流道类别
export const runnerTypeOptions = [
  { label: "全热流道", value: "hot_runner" },
  { label: "全冷流道", value: "cold_runner" },
  { label: "热转冷", value: "hot_to_cold" }
]

// 浇口类别
export const gateTypeOptions = [
  { label: "侧浇口", value: "edge" },
  { label: "针点浇口", value: "pin" },
  { label: "扇形浇口", value: "fan" },
  { label: "搭接浇口", value: "tab" },
  { label: "直接浇口", value: "direct" },
  { label: "潜伏式浇口", value: "sub" },
  { label: "热流道喷嘴", value: "hot_tip" },
  { label: "阀浇口", value: "valve" }
]

// 热流道浇口类别
export const hotNozzleTypeOptions = [
  { label: "开放式", value: "开放式" }, // en: open_nozzle
  { label: "尖点式", value: "尖点式" }, // en: sharp_tip_nozzle
  { label: "针阀式", value: "针阀式" } // en: valve_gate_nozzle
]

//时序控制方式
export const sequencingControlMethodOptions = [
  { label: "注塑机PLC控制", value: "plc_internal" },
  { label: "热流道系统PLC控制", value: "hot_runner_plc" },
  { label: "气动时序器", value: "pneumatic_timer" }
]

// 针阀驱动方式
export const valveActuationTypeOptions = [
  { label: "气动", value: "pneumatic" },
  { label: "液压", value: "hydraulic" },
  { label: "电动", value: "electric" }
]

// 吊模孔规格
export const hangingMoldHoleSpeOptions = [
  { value: "M12", label: "M12" },
  { value: "M16", label: "M16" },
  { value: "M20", label: "M20" },
  { value: "M24", label: "M24" },
  { value: "M30", label: "M30" },
  { value: "M36", label: "M36" },
  { value: "M42", label: "M42" },
  { value: "M48", label: "M48" },
  { value: "M64", label: "M64" }
]

// 浇口套外径 D1
export const sprueBushingOuterDiaOptions = [
  { label: "20mm", value: 20 },
  { label: "25mm", value: 25 },
  { label: "30mm", value: 30 },
  { label: "35mm", value: 35 },
  { label: "40mm", value: 40 },
  { label: "50mm", value: 50 },
  { label: "60mm", value: 60 },
  { label: "70mm", value: 70 },
  { label: "80mm", value: 80 }
]

// 浇口套孔径 D2
export const sprueBushingBoreDiaOptions  = [
  { label: "3mm", value: 3 },
  { label: "3.5mm", value: 3.5 },
  { label: "4mm", value: 4 },
  { label: "5mm", value: 5 },
  { label: "6mm" ,value: 6 },
  { label: "8mm", value: 8 },
  { label: "10mm", value: 10 },  
  { label: "12mm", value: 12 },
  { label: "14mm", value: 14 },
  { label: "16mm", value: 16 }
]

// 浇口套球半径 R
export const sprueBushingRadiusOptions = [
  { label: "12.5mm", value: 12.5 }, // en: r12_5
  { label: "15.5mm", value: 15.5 }, // en: r15_5
  { label: "20mm", value: 20 },     // en: r20
  { label: "25mm", value: 25 },     // en: r25
  { label: "40mm", value: 40 },     // en: r40
  { label: "90mm", value: 90 }      // en: r90
]

// 浇口形状
export const gateShapeOptions = [
  { label: "矩形截面", value: "rectangular" },
  { label: "圆形截面", value: "circular" },
  { label: "梯形", value: "trapezoid" },
  { label: "环形", value: "annular" },
  { label: "膜片", value: "diaphragm" }
]

// 冷却类型
export const coolingTypeOptions = [
  { label: "无冷却", value: "none" },
  { label: "传统钻孔式", value: "conventional" },
  { label: "随形冷却", value: "conformal" },
  { label: "混合式", value: "hybrid" },
  { label: "喷流/喷管式", value: "bubbler_spray" },
  { label: "热虹吸", value: "thermal_siphon" }
]

// 冷却布局
export const coolingLayoutOptions = [
  { label: "单程直通", value: "single_pass" },
  { label: "多程U型", value: "multi_pass" },
  { label: "层叠式", value: "cascade" },
  { label: "并联", value: "parallel" },
  { label: "串联", value: "series" }
]

// 冷却管道直径（单位：mm）
export const coolingChannelDiameterOptions = [
  { label: "6mm", value: 6 },
  { label: "8mm", value: 8 },     // 默认推荐
  { label: "10mm", value: 10 },
  { label: "12mm", value: 12 },
  { label: "14mm", value: 14 },
  { label: "16mm", value: 16 }
]

//冷却管连接器类型、水路接口类型
export const coolingFittingTypeOptions = [
  { label: "DIN 7665 M14×1.5", value: "din7665_m14x1.5" },
  { label: "DIN 7665 M16×1.5", value: "din7665_m16x1.5" },
  { label: "1/8\" NPT", value: "npt_1_8" },
  { label: "1/4\" NPT", value: "npt_1_4" },
  { label: "快插接头", value: "quick_disconnect" },
  { label: "无", value: "none" }
]

// 顶出类型
export const ejectionTypeOptions = [
  { label: "顶针式", value: "pin" },
  { label: "司筒式", value: "sleeve" },
  { label: "推板式", value: "stripper" },
  { label: "扁顶针", value: "blade" },
  { label: "气顶", value: "air" },
  { label: "旋转脱螺纹", value: "unscrewing" },
  { label: "斜顶", value: "lifter" }
]

// 顶棍孔类型
export const ejectorRodHoleTypeOptions = [
  { label: "中心单孔", value: "center_single" },
  { label: "四点分布", value: "four_point" },
  { label: "自定义", value: "custom" }
]

// 复位方式
export const resetMethodOptions = [
  { label: "弹簧复位", value: "弹簧复位" },       // en: spring_return
  { label: "强回位螺丝", value: "强回位螺丝" },   // en: return_screw
  { label: "油缸复位", value: "油缸复位" },       // en: hydraulic_return
  { label: "强压回", value: "强压回" }            // en: forced_return
]

// 吊装类型
export const liftingTypeOptions = [
  { label: "吊环螺钉", value: "lifting_stud" },
  { label: "吊装螺孔", value: "stud_hole" },
  { label: "吊装槽", value: "lifting_slot" },
  { label: "自定义", value: "custom" }
]

// 吊环规格（按螺纹公称直径）
export const liftingEyeBoltOptions = [
  { label: "M8", value: "M8" },     // en: m8
  { label: "M10", value: "M10" },   // en: m10
  { label: "M12", value: "M12" },   // en: m12
  { label: "M16", value: "M16" },   // en: m16
  { label: "M20", value: "M20" },   // en: m20
  { label: "M24", value: "M24" },   // en: m24
  { label: "M30", value: "M30" },   // en: m30
  { label: "M36", value: "M36" },
  { label: "M40", value: "M40" },
  { label: "M42", value: "M42" },
  { label: "M48", value: "M48" },
  { label: "M56", value: "M56" },
  { label: "M64", value: "M64" }
]

// 定位圈外径（标准值）
export const locatingRingOuterDiaOptions = [
  { label: "80mm", value: 80 },
  { label: "100mm", value: 100 },
  { label: "120mm", value: 120 },
  { label: "125mm", value: 125 },
  { label: "160mm", value: 160 },
  { label: "200mm", value: 200 }
]

// 动模定位圈外径（标准值）
export const movingLocatingRingOuterDiaOptions = [
  { label: "80mm", value: 80 },
  { label: "100mm", value: 100 },
  { label: "120mm", value: 120 },
  { label: "125mm", value: 125 },
  { label: "160mm", value: 160 },
  { label: "200mm", value: 200 }
]

// 模温控制
export const moldTempControlOptions = [
  { label: "常温水", value: "常温水" }, // en: ambient_water
  { label: "冻水", value: "冻水" },     // en: chilled_water
  { label: "热水", value: "热水" },     // en: hot_water
  { label: "热油", value: "热油" },     // en: hot_oil
  { label: "发热管", value: "发热管" }  // en: cartridge_heater
]

/**
 * 历史中文枚举值 → const code 的别名表
 * - 旧前端把中文标签直接写进 DB（如 runner_type='热流道'、gate_shape='矩形'），读侧靠本表容错
 * - 仅用于读取时的规范化，不影响写入（写入一律用 code）
 */
export const moldEnumAliases: Record<string, Record<string, string>> = {
  runner_type: { '热流道': 'hot_runner', '冷流道': 'cold_runner' },
  gate_shape: { '矩形': 'rectangular', '圆形': 'circular', '梯形': 'trapezoid', '环形': 'annular' },
  gate_type: { '针阀式热浇口': 'valve', '点浇口': 'pin', '热针点浇口': 'hot_tip' },
}

/**
 * 枚举值规范化（读侧）
 * - 入参是 code → 原样返回
 * - 入参是中文标签 → 反查为 code
 * - 入参是历史中文值 → 查别名表转 code
 * - 未登记值 → 原样返回（容忍脏数据）
 */
export function normalizeEnumValue(field: string, value: any, options: OptionItem[]): any {
  if (value === null || value === undefined || value === '') return value
  const resolved = resolveOptionValue(value, options)
  if (resolved !== value) return resolved
  return moldEnumAliases[field]?.[value] ?? value
}
