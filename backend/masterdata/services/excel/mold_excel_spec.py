"""模具导入 / 导出的 Excel 结构规范（单一真理源）。

三处共用本规范，保证结构完全一致：
- 模板生成（标记行 + 字段名/值两列 + 枚举下拉 + 填写说明）
- 单模具导出（同一套块结构，填上数据）
- 导入解析（按同一套块定义读取与校验）

设计约定：
- **一个模具 = 一个工作表**：不再拆成多张平表，填表人不用在多表之间对齐关联键。
- **块状结构**：每个模块（基本信息 / 冷却 / 顶出 / 浇注系统 / 型腔 / 浇口）是一「块」，
  块首是标记行（如 ``【浇注系统 1】``），块内每行一个字段（A 列 = 字段名，B 列 = 填写值）。
- **层次写在标记里**：``【浇注系统 1】`` → ``【型腔 1-1】`` → ``【浇口 1-1-1】``，
  路径段数与模块层级一一对应，填表人不需要自己维护序号列。
- **Excel 里用中文标签，数据库里存 code**：枚举列给中文下拉，导入时反查回 code。
- **关联键不再手打**：射 / 型腔 / 浇口的从属关系由标记中的路径推导。

字段长度 / 可空性不在此声明 —— 由校验层从 Django 模型反射取得，
避免结构规范与模型漂移（参见 ``mold_excel_common.model_max_length``）。
"""
import re
from dataclasses import dataclass

from masterdata import const
from masterdata.services.excel import excel_base as base

# ==================== 单元格类型 ====================
# 类型常量与 Column 定义统一在 ``excel_base``（各实体共用），
# 这里转出去，保证 ``spec.TEXT`` / ``spec.Column`` 这类既有引用照常可用。

TEXT = base.TEXT            # 文本
NUMBER = base.NUMBER        # 浮点数
INT = base.INT              # 整数
BOOL = base.BOOL            # 布尔（填 是 / 否）
ENUM = base.ENUM            # 枚举（填中文标签，存 code）
JSON_LIST = base.JSON_LIST  # 字符串列表（用逗号分隔）

Column = base.Column


@dataclass(frozen=True)
class Module:
    """一个模块块（Excel 里的一段连续行）。

    ``depth`` 决定层次路径的段数：
    - ``0`` 顶层模块（基本信息 / 冷却 / 顶出），无路径；
    - ``1`` 浇注系统，路径 1 段，如 ``1``；
    - ``2`` 型腔，路径 2 段，如 ``1-1``；
    - ``3`` 浇口，路径 3 段，如 ``1-1-1``。
    """

    key: str                 # 内部标识
    title: str               # 标记行里的模块名（中文）
    columns: tuple           # Column 序列
    depth: int = 0           # 层次深度
    path_labels: tuple = ()  # 路径各段含义：("射",) / ("射","型腔") / ("射","型腔","浇口")
    note: str = ""           # 填写说明（写入「填写说明」页）


# ==================== 表结构约定 ====================

# 数据表名（一个模具一张表）
DATA_SHEET_TITLE = "模具信息"

# 填写说明页 / 枚举字典页
INSTRUCTION_SHEET_TITLE = "填写说明"
DICT_SHEET_TITLE = "枚举字典"

# 块内两列：A 列 = 字段名（标记行也占 A 列），B 列 = 填写值
COLUMN_FIELD = 1
COLUMN_VALUE = 2

# 标记行格式：【模块名】或【模块名 层次路径】；[] 写法等价
MARKER_PATTERN = re.compile(
    r"^[\[【]\s*(?P<title>[^\[\]【】\s]+)(?:\s+(?P<path>\d+(?:[-.]\d+)*))?\s*[\]】]$"
)

# 层次路径分隔符（- 与 . 等价）
PATH_SEPARATORS = "-."


def format_marker(module: Module, path=()) -> str:
    """渲染标记行文本，如「【浇注系统 1】」。"""
    if path:
        return f"【{module.title} {'-'.join(str(p) for p in path)}】"
    return f"【{module.title}】"


def parse_marker(text):
    """解析标记行文本 → ``(Module, path tuple)``；不是标记行则返回 ``None``。"""
    if text is None:
        return None
    matched = MARKER_PATTERN.match(str(text).strip())
    if not matched:
        return None

    module = MODULE_BY_TITLE.get(matched.group("title"))
    if module is None:
        return None

    raw_path = matched.group("path")
    if not raw_path:
        return module, ()

    path = []
    for part in re.split(f"[{re.escape(PATH_SEPARATORS)}]", raw_path):
        path.append(int(part))
    return module, tuple(path)


# ==================== ① 模具基本信息 ====================

MOLD_COLUMNS = (
    Column("mold_no", "模具编号", TEXT, required=True, help="公司内唯一，重复会报错"),
    Column("mold_name", "模具名称", TEXT),
    Column("status", "模具状态", TEXT, help="如：设计中 / 已量产 / 闲置"),
    Column("mold_type", "模具类型", ENUM, const.MOLD_TYPE_CHOICES),
    Column("category", "应用场景", ENUM, const.MOLD_CATEGORY_CHOICES),
    Column("structure", "开合结构", ENUM, const.MOLD_STRUCTURE_CHOICES),
    Column("shot_count", "注射次数", INT, help="多色成型时 > 1"),
    Column(
        "cavity_layout", "模腔布局", TEXT,
        help="如 1x1 单腔；1+1 两腔参数不同；1*2 两腔参数相同；1&1 双色模具",
    ),
    Column("cavity_count", "型腔数量", INT, help="用于快速筛选与统计"),
    Column("target_cycle_time", "目标成型周期", NUMBER, unit="s"),
    Column("recommended_tonnage", "推荐注塑机吨位", INT, unit="Ton", help="推荐锁模力"),
    Column("total_injection_weight", "总注射重量", NUMBER, unit="g"),
    Column("mechanism", "动作机构", ENUM, const.MOLD_MECHANISM_CHOICES, help="滑块 / 斜顶 / 转盘等"),
    Column(
        "special_processes", "特殊加工", JSON_LIST,
        help="多个用英文逗号分隔，如：加压,氮气注射",
    ),
    Column("product_category", "产品大类", TEXT, help="如：空调、洗衣机"),
    Column("product_subcategory", "产品中类", TEXT, help="如：柜机、挂机"),
    Column("product_model", "产品小类", TEXT, help="具体型号"),
    Column("product_description", "产品描述", TEXT),
    Column("mold_length", "模具长度", NUMBER, unit="mm", help="垂直于开合模方向，卧式机通常为左右尺寸（X 轴）"),
    Column("mold_width", "模具宽度", NUMBER, unit="mm", help="垂直于开合模方向，卧式机通常为上下尺寸（Y 轴）"),
    Column("mold_thickness", "模具厚度", NUMBER, unit="mm", help="垂直于开合模方向，卧式机通常为拉杆轴线延伸方向（Z 轴）"),
    Column("mold_weight", "模具重量", NUMBER, unit="kg"),
    Column("part_removal_action", "取件方式", ENUM, const.PART_REMOVAL_ACTION_CHOICES),
    Column("runner_separation_distance", "流道分离距离", NUMBER, unit="mm", help="流道与定模分离所需的开模距离"),
    Column("recommended_opening_stroke", "所需开模行程", NUMBER, unit="mm", help="产品脱模所需最小开距"),
    Column("min_clamping_force", "最小锁模力", NUMBER, unit="ton", help="防止涨模所需，F = A × P"),
    Column("wbs", "WBS", TEXT),
    Column("handling_type", "吊装类型", ENUM, const.MOLD_HANDLING_TYPE),
    Column("handling_thread_size", "吊装螺纹规格", TEXT, help="如 M16"),
    Column("handling_thread_depth", "吊装螺孔深度", NUMBER, unit="mm", help="建议 ≥1.5 倍螺纹直径"),
    Column("handling_point_count", "吊装点数量", INT),
    Column("handling_position", "吊装点位置", TEXT, help="如：四角、X 方向中点"),
    Column("locating_ring_outer_dia", "定位圈外径", NUMBER, unit="mm"),
    Column("locating_ring_inner_dia", "定位圈内径", NUMBER, unit="mm"),
    Column("locating_ring_height", "定位圈高度", NUMBER, unit="mm"),
    Column("locating_ring_material", "定位圈材质", TEXT),
    Column("locating_ring_standard", "定位圈标准", TEXT),
    Column("mov_half_locating_ring_outer_dia", "动模定位圈外径", NUMBER, unit="mm"),
    Column("mov_half_locating_ring_inner_dia", "动模定位圈内径", NUMBER, unit="mm"),
    Column("mov_half_locating_ring_height", "动模定位圈高度", NUMBER, unit="mm"),
    Column("guide_pin_diameter", "导柱直径", NUMBER, unit="mm", help="如 φ25、φ30"),
    Column("guide_pin_count", "导柱数量", INT, help="通常 4 根，大型模 6~8 根"),
    Column("has_precision_locator", "是否有精定位", BOOL, help="用于高精度或大型模具"),
    Column("locator_type", "精定位类型", ENUM, const.LOCATOR_TYPE_CHOICES),
    Column("locator_position", "精定位位置", TEXT, help="如：四角、长边中点"),
)


# ==================== ② 冷却系统 + 顶出系统（均为 1:1） ====================

COOLING_COLUMNS = (
    Column("cooling_cavity_type", "型腔冷却类型", ENUM, const.MOLD_COOLING_TYPE),
    Column("cooling_cavity_circuit_count", "型腔冷却回路数量", INT),
    Column("cooling_cavity_layout", "型腔冷却布局", ENUM, const.MOLD_COOLING_LAYOUT),
    Column("cooling_cavity_pipe_diameter", "型腔冷却管径", NUMBER, unit="mm"),
    Column("cooling_cavity_fitting_type", "型腔冷却管连接器类型", ENUM, const.MOLD_COOLING_FITTING_TYPE),
    Column("cooling_cavity_fitting_count", "型腔冷却管连接器数量", INT),
    Column("cooling_cavity_fitting_labels", "型腔冷却管连接器标签", TEXT, help="如：C1,C2,C3（标识回路）"),
    Column("cooling_cavity_fitting_seal_method", "型腔冷却水嘴密封方式", TEXT),
    Column("cooling_core_type", "型芯冷却类型", ENUM, const.MOLD_COOLING_TYPE),
    Column("cooling_core_circuit_count", "型芯冷却回路数量", INT),
    Column("cooling_core_layout", "型芯冷却布局", ENUM, const.MOLD_COOLING_LAYOUT),
    Column("cooling_core_pipe_diameter", "型芯冷却管径", NUMBER, unit="mm"),
    Column("cooling_core_fitting_type", "型芯冷却管连接器类型", ENUM, const.MOLD_COOLING_FITTING_TYPE),
    Column("cooling_core_fitting_count", "型芯冷却管连接器数量", INT),
    Column("cooling_core_fitting_labels", "型芯冷却管连接器标签", TEXT, help="如：C1,C2,C3（标识回路）"),
    Column("cooling_core_fitting_seal_method", "型芯冷却水嘴密封方式", TEXT),
)

EJECTION_COLUMNS = (
    Column("ejection_type", "顶出类型", ENUM, const.MOLD_EJECTION_TYPE_CHOICES),
    Column("reset_method", "复位方式", TEXT),
    Column("ejector_rod_hole_type", "顶棍孔类型", ENUM, const.EJECTOR_ROD_HOLE_TYPE),
    Column("ejector_rod_hole_diameter", "顶棍孔直径", NUMBER, unit="mm", help="建议比顶棍大 0.2~0.5mm"),
    Column("ejector_rod_hole_depth", "顶棍孔深度", NUMBER, unit="mm", help="从尾板表面到孔底的距离"),
    Column("ejector_rod_hole_spacing_x", "顶棍孔 x 向间隔", NUMBER, unit="mm"),
    Column("ejector_rod_hole_spacing_y", "顶棍孔 y 向间隔", NUMBER, unit="mm"),
    Column("ejection_stroke", "顶出行程", NUMBER, unit="mm"),
    Column("has_pre_ejection", "是否有预顶出", BOOL),
    Column("pre_ejection_stroke", "预顶出行程", NUMBER, unit="mm"),
    Column("estimated_ejection_force", "预估顶出力", NUMBER, unit="kgf", help="F = P × A × μ"),
)


# ==================== ③ 浇注系统（1:N，每射一块） ====================
# 注：estimated_shot_weight / estimated_runner_weight / projected_area 三个字段
#     只在库里存储（供后端计算用），不进 Excel —— 前端与 Excel 都不暴露。

GATING_COLUMNS = (
    Column("runner_type", "流道类型", ENUM, const.GATING_SYSTEM_RUNNER_TYPE, help="全冷流道 / 热转冷 / 全热流道"),
    Column("total_product_weight", "产品总重量", NUMBER, unit="g"),
    Column("hot_runner_supplier", "热流道供应商", TEXT),
    Column("hot_runner_system_type", "热流道类型", TEXT),
    Column("hot_runner_manifold_zones", "分流板温控区数", INT),
    Column("hot_runner_nozzle_count", "热喷嘴数量", INT),
    Column("has_sequencing_control", "是否有序流控制", BOOL),
    Column("sequencing_control_method", "时序控制方式", ENUM, const.HOT_RUNNER_SEQUENCING_CONTROL_METHOD),
    Column("valve_actuation_type", "针阀驱动方式", ENUM, const.HOT_RUNNER_VALVE_DRIVE_TYPE),
    Column("runner_weight", "主流道重量", NUMBER, unit="g"),
    Column("runner_length", "主流道长度", NUMBER, unit="mm"),
    Column("sprue_bushing_outer_dia", "衬套外径 D1", NUMBER, unit="mm"),
    Column("sprue_bushing_bore_dia", "衬套孔径 D2", NUMBER, unit="mm"),
    Column("sprue_bushing_radius", "球面半径 R", NUMBER, unit="mm"),
    Column("sprue_bushing_angle", "密封锥角 θ", NUMBER, unit="°"),
    Column("sprue_bushing_material", "主流道衬套材质", TEXT),
    Column("sprue_bushing_standard", "主流道衬套标准", TEXT),
)


# ==================== ④ 型腔（1:N，每「射-型腔」一块） ====================

CAVITY_COLUMNS = (
    Column("cavity_count_per_shot", "型腔数量", INT, help="本次注射时该类型产品的型腔数量"),
    Column("product_name", "制品名称", TEXT),
    Column("product_code", "制品编号", TEXT),
    Column("max_flow_length", "最大流动长度", NUMBER, unit="mm"),
    Column("ave_wall_thickness", "平均壁厚", NUMBER, unit="mm"),
    Column("min_wall_thickness", "最小壁厚", NUMBER, unit="mm"),
    Column("max_wall_thickness", "最大壁厚", NUMBER, unit="mm"),
    Column("projected_area_per_cavity", "单腔投影面积", NUMBER, unit="mm²"),
    Column("estimated_weight_per_cavity", "单腔制品预估重量", NUMBER, unit="g"),
    Column("flow_ratio", "L/t 比", NUMBER, help="流动长度 / 平均壁厚"),
    Column("thickness_variation", "壁厚变化率", NUMBER, help="（最大 - 最小）/ 平均"),
)


# ==================== ⑤ 浇口（1:N，每「射-型腔-浇口」一块） ====================

GATE_COLUMNS = (
    Column("gate_shape", "浇口形状", ENUM, const.GATE_SHAPE),
    Column("gate_type", "浇口类型", ENUM, const.GATE_TYPE),
    Column("gate_count", "浇口数量", INT, help="该型腔使用此类型浇口的数量"),
    Column("location_description", "浇口位置描述", TEXT, help="如：顶面中心、侧面距边缘10mm处"),
    Column("length", "长度", NUMBER, unit="mm", help="矩形类"),
    Column("width", "宽度", NUMBER, unit="mm", help="矩形类"),
    Column("diameter", "直径", NUMBER, unit="mm", help="圆形类"),
    Column("top_length", "顶边长度", NUMBER, unit="mm", help="梯形类"),
    Column("bottom_length", "底边长度", NUMBER, unit="mm", help="梯形类"),
    Column("height", "高度", NUMBER, unit="mm", help="梯形类"),
    Column("outer_diameter", "外径", NUMBER, unit="mm", help="环形类"),
    Column("inner_diameter", "内径", NUMBER, unit="mm", help="环形类"),
    Column("gap", "间隔", NUMBER, unit="mm", help="环形类"),
)


# ==================== 模块清单 ====================

MODULES = (
    Module(
        key="mold",
        title="模具基本信息",
        columns=MOLD_COLUMNS,
        note="一个模具只有一块，模具编号必填且公司内唯一。",
    ),
    Module(
        key="cooling",
        title="冷却系统",
        columns=COOLING_COLUMNS,
        note="与模具 1:1，只需要一块；不需要冷却信息时可整块留空。",
    ),
    Module(
        key="ejection",
        title="顶出系统",
        columns=EJECTION_COLUMNS,
        note="与模具 1:1，只需要一块；不需要顶出信息时可整块留空。",
    ),
    Module(
        key="gating",
        title="浇注系统",
        columns=GATING_COLUMNS,
        depth=1,
        path_labels=("射",),
        note="一「射」一块，标记写成【浇注系统 1】；需要多射就整块复制并改标记里的序号。",
    ),
    Module(
        key="cavity",
        title="型腔",
        columns=CAVITY_COLUMNS,
        depth=2,
        path_labels=("射", "型腔"),
        note="标记写成【型腔 1-1】，前一段是所属射的序号；父射必须先有【浇注系统 N】块。",
    ),
    Module(
        key="gate",
        title="浇口",
        columns=GATE_COLUMNS,
        depth=3,
        path_labels=("射", "型腔", "浇口"),
        note="标记写成【浇口 1-1-1】，逐段对应射 / 型腔 / 浇口序号；父型腔必须先有【型腔 N-M】块。",
    ),
)

# 模块标题 → 模块（解析标记行用）
MODULE_BY_TITLE = {module.title: module for module in MODULES}

# 模块 key → 模块
MODULE_BY_KEY = {module.key: module for module in MODULES}

# 模块 key → {字段名: 列}（块内按 A 列字段名反查列）
COLUMN_BY_MODULE_LABEL = {
    module.key: {col.label: col for col in module.columns}
    for module in MODULES
}


# ==================== 特殊加工（JSON 列表）分隔符 ====================

JSON_LIST_SEPARATOR = base.JSON_LIST_SEPARATOR

# 布尔列的可填写值
BOOL_TRUE_VALUES = base.BOOL_TRUE_VALUES
BOOL_FALSE_VALUES = base.BOOL_FALSE_VALUES
