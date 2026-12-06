# -*- coding: utf-8 -*-
"""注塑机（InjectionMoldingMachine）批量导入 / 导出的宽表结构规范（列组树）。

与模具（``mold_excel_batch_spec``）、材料（``polymer_excel_spec``）宽表共用同一套
引擎规则（``batch_excel_engine``）：列按「组前缀-字段名」一次铺开；行按
「某组出现非空值 = 该层新实例」分层。

注塑机有两个列组：

- ``machine``        机台基本信息（根组：唯一标识 = 设备编号）
- ``injection_unit`` 注射单元 / 射台（与机台 1:N，``many=True``）

行分层的用法与模具的「射 / 型腔 / 浇口」一致：

    第 1 行：机台A（设备编号 + 机台参数） + 射台 1
    第 2 行：（机台列留空）             + 射台 2   ← 沿用第 1 行的机台
    第 3 行：机台B（设备编号 + 机台参数） + 射台 1

机台列一旦填了任何值就表示「切换到新的一台机台」，此时「设备编号」必填
（引擎的必填校验会报错）；机台列整行留空则表示「仍是上一行的机台」。

**枚举字段一律按文本处理**：设备详情页的下拉词表与模型 ``choices`` 已经漂移
（前端存中文标签、后端存 code），套用模型词表会把库里已有数据静默改写，
所以这些列不做下拉、不做枚举校验，原样写入、原样导出。

字段长度 / 可空性不在此声明 —— 由校验层从 Django 模型反射取得（见 ``excel_base``）。
"""
from masterdata.services.excel import batch_excel_engine as engine
from masterdata.services.excel import excel_base as base


# ==================== 单元格类型 ====================
# 类型常量与 Column 定义统一在 ``excel_base``（各实体共用），这里转出去。

TEXT = base.TEXT            # 文本
NUMBER = base.NUMBER        # 浮点数
INT = base.INT              # 整数
BOOL = base.BOOL            # 布尔（填 是 / 否）
DATE = base.DATE            # 日期（YYYY-MM-DD）
IP = base.IP                # IPv4 地址

Column = base.Column


# ==================== 工作表名 ====================

# 数据表名（多台注塑机纵向排列）
DATA_SHEET_TITLE = "批量注塑机"

# 填写说明页 / 枚举字典页
INSTRUCTION_SHEET_TITLE = "填写说明"
DICT_SHEET_TITLE = "枚举字典"

# 表头所在行 / 数据起始行
HEADER_ROW = engine.HEADER_ROW
DATA_START_ROW = engine.DATA_START_ROW

# 单次导入允许的最大行数（防御异常文件）
MAX_ROWS = engine.MAX_ROWS


# ==================== ① 机台基本信息 ====================
# 设备编号 = 注塑机在公司内的唯一标识（service 层校验），必填。

MACHINE_COLUMNS = (
    Column("device_no", "设备编号", TEXT, required=True, help="设备唯一编号，如：SN1234567890；公司内唯一标识"),
    Column("asset_no", "资产编号", TEXT, help="如：A01"),
    Column("brand", "品牌", TEXT),
    Column("model", "设备型号", TEXT),
    Column("manufacturer", "制造商", TEXT),
    Column("location", "位置", TEXT, help="如：xx工厂-一车间-注塑区"),
    Column("machine_type", "设备类型", TEXT),
    Column("drive_system", "驱动系统", TEXT),
    Column("unit_count", "射台数量", INT, help="如：1=单射台、2=双射台"),
    Column("controller_model", "控制器型号", TEXT, help="如：Fanuc ROBOshot"),
    Column("controller_version", "控制器版本", TEXT, help="如：V3.2.1"),
    Column("is_comm_enabled", "是否支持通讯", BOOL),
    Column("communication_protocol", "通讯协议", TEXT, help="如：OPC UA、Modbus TCP；可参考设备详情页下拉"),
    Column("communication_ip", "通讯 IP", IP, help="如：192.168.1.100"),
    # --- 默认单位系统 ---
    Column("pressure_unit", "压力单位", TEXT, help="如：bar、MPa"),
    Column("speed_unit", "速度单位", TEXT, help="如：mm/s"),
    Column("position_unit", "位置单位", TEXT, help="如：mm"),
    Column("time_unit", "时间单位", TEXT, help="如：s"),
    Column("back_pressure_unit", "背压单位", TEXT, help="如：bar、MPa"),
    Column("screw_rotation_unit", "螺杆转速单位", TEXT, help="如：rpm"),
    Column("temperature_unit", "温度单位", TEXT, help="如：℃"),
    Column("clamping_force_unit", "锁模力单位", TEXT, help="如：ton、kN"),
    # --- 模板参数 ---
    Column("fixed_platen_width", "定模板宽度", NUMBER, unit="mm"),
    Column("fixed_platen_height", "定模板高度", NUMBER, unit="mm"),
    Column("fixed_platen_thickness", "定模板厚度", NUMBER, unit="mm"),
    Column("locating_hole_diameter", "定位孔直径", NUMBER, unit="mm"),
    Column("moving_platen_width", "动模板宽度", NUMBER, unit="mm"),
    Column("moving_platen_height", "动模板高度", NUMBER, unit="mm"),
    Column("moving_platen_thickness", "动模板厚度", NUMBER, unit="mm"),
    # --- 拉杆（哥林柱）---
    Column("tie_bar_spacing_width", "拉杆水平间距", NUMBER, unit="mm"),
    Column("tie_bar_spacing_height", "拉杆垂直间距", NUMBER, unit="mm"),
    Column("tie_bar_diameter", "拉杆直径", NUMBER, unit="mm"),
    Column("tie_bar_count", "拉杆数量", INT),
    # --- 模板间距 ---
    Column("min_platen_spacing", "最小模板间距", NUMBER, unit="mm"),
    Column("max_platen_spacing", "最大模板间距", NUMBER, unit="mm"),
    # --- 容模参数 ---
    Column("min_mold_length", "最小容模水平尺寸", NUMBER, unit="mm"),
    Column("max_mold_length", "最大容模水平尺寸", NUMBER, unit="mm"),
    Column("min_mold_width", "最小容模垂直尺寸", NUMBER, unit="mm"),
    Column("max_mold_width", "最大容模垂直尺寸", NUMBER, unit="mm"),
    Column("min_mold_thickness", "最小容模厚度", NUMBER, unit="mm"),
    Column("max_mold_thickness", "最大容模厚度", NUMBER, unit="mm"),
    Column("max_opening_stroke", "最大开模行程", NUMBER, unit="mm"),
    # --- 锁模性能 ---
    Column("clamping_type", "锁模类型", TEXT, help="如：肘杆式、直压式（全液压）；可参考设备详情页下拉"),
    Column("max_clamping_force", "最大锁模力", NUMBER, unit="ton"),
    # --- 顶出系统 ---
    Column("ejection_type", "顶出类型", TEXT, help="如：液压顶出、机械顶出；可参考设备详情页下拉"),
    Column("ejection_mode", "顶出模式", TEXT, help="如：单中心顶出、双侧对称顶出；可参考设备详情页下拉"),
    Column("ejection_stroke", "顶出行程", NUMBER, unit="mm"),
    Column("ejection_force", "顶出力", NUMBER, unit="kN"),
    # --- 尺寸与功率 ---
    Column("size_length", "机台外形长", NUMBER, unit="mm"),
    Column("size_width", "机台外形宽", NUMBER, unit="mm"),
    Column("size_height", "机台外形高", NUMBER, unit="mm"),
    Column("machine_weight", "机台重量", NUMBER, unit="kg"),
    Column("motor_power", "电机功率", NUMBER, unit="kW"),
    Column("heater_power", "电热功率", NUMBER, unit="kW"),
    Column("rated_power", "额定功率", NUMBER, unit="kW"),
    # --- 日期 ---
    Column("manufacture_date", "制造日期", DATE),
    Column("commissioning_date", "投产日期", DATE),
)


# ==================== ② 注射单元 / 射台（1:N） ====================

UNIT_COLUMNS = (
    Column("unit_code", "射台编号", TEXT, required=True, help="射台唯一编号，如：S000123"),
    # --- 喷嘴参数 ---
    Column("nozzle_type", "喷嘴类型", TEXT, help="如：直通式、倒锥式、针阀式"),
    Column("nozzle_protrusion", "喷嘴伸出量", NUMBER, unit="mm"),
    Column("nozzle_hole_diameter", "喷嘴孔直径", NUMBER, unit="mm"),
    Column("nozzle_sphere_radius", "喷嘴球半径", NUMBER, unit="mm"),
    Column("nozzle_contact_force", "喷嘴接触力", NUMBER, unit="kN"),
    # --- 螺杆参数 ---
    Column("screw_type", "螺杆类型", TEXT, help="如：通用型、屏障型、混炼型"),
    Column("screw_diameter", "螺杆直径", NUMBER, unit="mm"),
    Column("screw_length_to_diameter_ratio", "长径比 L/D", NUMBER),
    Column("screw_cross_sectional_area", "螺杆截面积", NUMBER, unit="mm²"),
    Column("screw_circumference", "螺杆周长", NUMBER, unit="mm"),
    Column("screw_compression_ratio", "压缩比", NUMBER),
    Column("screw_enhancement_ratio", "增强比", NUMBER),
    # --- 塑化与注射能力 ---
    Column("plasticizing_capacity", "塑化能力", NUMBER, unit="g/h"),
    Column("max_injection_stroke", "最大注射行程", NUMBER, unit="mm"),
    Column("max_injection_volume", "理论射胶量", NUMBER, unit="cm³"),
    Column("max_injection_weight", "理论射胶量", NUMBER, unit="g"),
    Column("barrel_heating_power", "料筒加热功率", NUMBER, unit="kW"),
    # --- 控制系统能力（最大段数）---
    Column("max_injection_stages", "最大注射段数", INT),
    Column("max_holding_stages", "最大保压段数", INT),
    Column("max_metering_stages", "最大计量段数", INT),
    Column("max_temperature_control_zones", "最大温控区域", INT),
    # --- 单位设置 ---
    Column("pressure_unit", "压力单位", TEXT, help="如：MPa、bar"),
    Column("speed_unit", "速度单位", TEXT, help="如：mm/s"),
    Column("position_unit", "位置单位", TEXT, help="如：mm"),
    Column("time_unit", "时间单位", TEXT, help="如：s"),
    Column("back_pressure_unit", "背压单位", TEXT, help="如：MPa、bar"),
    Column("screw_rotation_unit", "螺杆转速单位", TEXT, help="如：rpm"),
    Column("temperature_unit", "温度单位", TEXT, help="如：℃"),
    # --- 成型能力（设备极限）---
    Column("max_injection_pressure", "最大注射压力", NUMBER, unit="MPa"),
    Column("max_injection_speed", "最大注射速度", NUMBER, unit="mm/s"),
    Column("max_holding_pressure", "最大保压压力", NUMBER, unit="MPa"),
    Column("max_holding_speed", "最大保压速度", NUMBER, unit="mm/s"),
    Column("max_metering_pressure", "最大计量压力", NUMBER, unit="MPa"),
    Column("max_screw_rotation_speed", "最大螺杆转速", NUMBER, unit="rpm"),
    Column("max_metering_back_pressure", "最大计量背压", NUMBER, unit="MPa"),
    Column("max_decompression_pressure", "最大松退压力", NUMBER, unit="MPa"),
    Column("max_decompression_speed", "最大松退速度", NUMBER, unit="mm/s"),
    # --- HMI 可设定范围 ---
    Column("max_set_injection_pressure", "最大可设定注射压力", NUMBER, unit="MPa"),
    Column("max_set_injection_speed", "最大可设定注射速度", NUMBER, unit="mm/s"),
    Column("max_set_holding_pressure", "最大可设定保压压力", NUMBER, unit="MPa"),
    Column("max_set_holding_speed", "最大可设定保压速度", NUMBER, unit="mm/s"),
    Column("max_set_metering_pressure", "最大可设定计量压力", NUMBER, unit="MPa"),
    Column("max_set_screw_rotation_speed", "最大可设定螺杆转速", NUMBER, unit="rpm"),
    Column("max_set_metering_back_pressure", "最大可设定计量背压", NUMBER, unit="MPa"),
    Column("max_set_decompression_pressure", "最大可设定松退压力", NUMBER, unit="MPa"),
    Column("max_set_decompression_speed", "最大可设定松退速度", NUMBER, unit="mm/s"),
)


# ==================== 列组 ====================

BatchGroup = engine.Group
BatchColumn = engine.BatchColumn

# 列组树（顺序 = 表头列组顺序，父组必须排在子组之前）
BATCH_GROUPS = (
    BatchGroup(
        key="machine",
        prefix="机台",
        title="机台基本信息",
        columns=MACHINE_COLUMNS,
        note="一台注塑机从这一行开始填写；换一台注塑机时，机台组要重新填（设备编号必填且公司内唯一）。",
        many=True,
        model_path="masterdata.models.InjectionMoldingMachine",
    ),
    BatchGroup(
        key="injection_unit",
        prefix="射台",
        title="注射单元（射台）",
        columns=UNIT_COLUMNS,
        note="与机台 1:N。换射台时射台组要重新填（射台编号必填），同一机台的后续行留空机台列即沿用。",
        many=True,
        parent="machine",
        owner_label="注塑机",
        model_path="masterdata.models.InjectionUnit",
    ),
)

# 列组 key → 列组
GROUP_BY_KEY = {group.key: group for group in BATCH_GROUPS}


# ==================== 横向展开（列清单） ====================

LAYOUT = engine.BatchLayout(BATCH_GROUPS)

# 全部列按组顺序横向展开
BATCH_COLUMNS = LAYOUT.columns

# 表头文本 → 列定义（解析时按表头反查）
HEADER_TO_COLUMN = LAYOUT.header_to_column

# 列组 key → 该组的列
GROUP_COLUMNS = LAYOUT.group_columns

# 列组顺序（由粗到细），解析与导出都按这个顺序推进
GROUP_ORDER = LAYOUT.group_order


# ==================== 列组 key → 对应模型 ====================

def group_model(group_key: str):
    """列组对应的 Django 模型（延迟导入，避免模块加载期循环依赖）。"""
    return LAYOUT.model_of(group_key)


# ==================== 宽表规范 ====================

SCHEMA = engine.BatchSchema(
    groups=BATCH_GROUPS,
    sheet_title=DATA_SHEET_TITLE,
    instruction_title=INSTRUCTION_SHEET_TITLE,
    dict_title=DICT_SHEET_TITLE,
    entity_label="注塑机",
    root_label="机台信息",
    error_key_field="device_no",
    key_fields=("device_no",),
    # 机台组是 many 的父组：射台的续行要沿用上一行的机台，
    # 所以这里不能开「根组每行必填」—— 那会把射台的续行整行作废。
    # 改由「设备编号」列自身的必填校验兜底：
    # 机台列一旦填了任何值就表示切换到新机台，此时设备编号漏填会直接报错。
    require_root_per_row=False,
    root_required_message=(
        "每台注塑机都要填写「机台-设备编号」（唯一标识），这一行漏填了"
    ),
    instruction_rows=(
        ("表格结构", "一张工作表可放多台注塑机。第 1 行是表头（请勿改动），第 2 行起一行一个射台。"),
        ("列分组", "表头格式为「组前缀-字段名」，共两个列组：机台 | 射台。"),
        (
            "唯一标识",
            "「机台-设备编号」是注塑机在公司内的唯一标识，必填；"
            "同一个文件里不能出现两台相同设备编号的注塑机。",
        ),
        (
            "分层补充",
            "一行代表一个射台。机台列只在「切换到新机台」时填一次，"
            "后续行留空机台列即表示仍是上一行的机台。",
        ),
        ("加更多射台", "在射台组填新的射台编号与参数，机台列留空表示沿用上一行的机台。"),
        (
            "射台必填",
            "每台注塑机至少要有一个射台：射台组至少填一行，射台编号必填。",
        ),
        (
            "射台数量",
            "机台组的「射台数量」照该机台实际的射台行数填："
            "默认 1（单射台），多射台时填对应数量（如 2 = 双射台）。",
        ),
        ("枚举填写", "通讯协议 / 锁模类型 / 顶出类型等列是自由文本，可参考设备详情页的下拉选项填写。"),
        ("布尔填写", "「是否支持通讯」填「是」或「否」。"),
        ("日期填写", "日期列填 YYYY-MM-DD（如 2024-05-01）。"),
        (
            "覆盖更新",
            "选择「覆盖更新」时以文件内容为准：文件中未填写的字段会被清空；"
            "某台机台没有射台行时，该机台原有的射台也会被清掉。",
        ),
        ("导入粒度", "一次可导入多台注塑机；同一个文件里设备编号不能重复。"),
    ),
    example_headers=(
        "示例：两台注塑机",
        "机台-设备编号",
        "机台-品牌",
        "射台-射台编号",
        "射台-螺杆直径",
        "说明",
    ),
    example_rows=(
        (
            "第 1 行",
            "SN001",
            "海天",
            "S000123",
            "45",
            "完整的一行：机台 + 第 1 个射台",
        ),
        (
            "第 2 行",
            "",
            "",
            "S000124",
            "40",
            "只补射台：机台沿用第 1 行",
        ),
        (
            "第 3 行",
            "SN002",
            "震雄",
            "S000125",
            "35",
            "换了一台注塑机：机台列重新填",
        ),
    ),
)
