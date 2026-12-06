# -*- coding: utf-8 -*-
"""材料（Polymer）批量导入 / 导出的宽表结构规范（列组树）。

与模具宽表（``mold_excel_batch_spec``）共用同一套引擎规则
（``batch_excel_engine``）：列按「组前缀-字段名」一次铺开；行按
「某组出现非空值 = 该层新实例」分层。

材料的列组只有一层附属（全部 1:1），所以行分层退化为「一行一条材料」：

- ``polymer``    材料基本信息（根组：唯一标识 = 缩写 + 牌号）
- ``rheology``   流变属性（与材料 1:1）
- ``pvt``        PVT 属性（与材料 1:1）
- ``mechanical`` 机械属性（与材料 1:1）
- ``shrinkage``  收缩属性（与材料 1:1）

「填充物组成」是**结构化子项**（引用填充物库、逐条维护比例与备注），不是标量
字段，**不进宽表** —— 在材料详情页维护。

字段长度 / 可空性不在此声明 —— 由校验层从 Django 模型反射取得（见 ``excel_base``）。
"""
from masterdata.models import PolymerRheology
from masterdata.services.excel import batch_excel_engine as engine
from masterdata.services.excel import excel_base as base


# ==================== 单元格类型 ====================
# 类型常量与 Column 定义统一在 ``excel_base``（各实体共用），这里转出去。

TEXT = base.TEXT            # 文本
NUMBER = base.NUMBER        # 浮点数
INT = base.INT              # 整数
BOOL = base.BOOL            # 布尔（填 是 / 否）
ENUM = base.ENUM            # 枚举（填中文标签，存 code）
JSON_LIST = base.JSON_LIST  # 字符串列表（用逗号分隔）

Column = base.Column


# ==================== 工作表名 ====================

# 数据表名（多条材料纵向排列）
DATA_SHEET_TITLE = "批量材料"

# 填写说明页 / 枚举字典页
INSTRUCTION_SHEET_TITLE = "填写说明"
DICT_SHEET_TITLE = "枚举字典"

# 表头所在行 / 数据起始行
HEADER_ROW = engine.HEADER_ROW
DATA_START_ROW = engine.DATA_START_ROW

# 单次导入允许的最大行数（防御异常文件）
MAX_ROWS = engine.MAX_ROWS


# ==================== 枚举 ====================

# 粘度模型直接取模型定义，避免规范与模型两处漂移
VISCOSITY_CHOICES = tuple(PolymerRheology.VISCOSITY_MODELS)


# ==================== ① 材料基本信息 ====================
# 缩写 + 牌号 = 材料在公司内的唯一标识（service 层校验），两列都必填。

POLYMER_COLUMNS = (
    Column("abbreviation", "缩写", TEXT, required=True, help="材料简称，如：ABS、PP；与牌号共同构成唯一标识"),
    Column("grade", "牌号", TEXT, required=True, help="如：PP-H040；与缩写共同构成唯一标识"),
    Column("manufacturer", "制造商", TEXT),
    Column("category", "类别", TEXT, help="如：结晶型、无定形"),
    Column("series", "系列", TEXT, help="如：高抗冲"),
    Column("data_source", "数据来源", TEXT, help="如：客户、供应商、内部"),
    Column("data_status", "数据状态", TEXT, help="如：正常、测试、归档"),
    Column("internal_id", "内部编号", TEXT, help="如：PP-H040"),
    Column("level_code", "等级代码", TEXT),
    Column("vendor_code", "供应商代码", TEXT),
    Column("melt_density", "熔体密度", NUMBER, unit="g/cm³"),
    Column("solid_density", "固体密度", NUMBER, unit="g/cm³"),
    Column("min_melt_temp", "最小熔体温度", NUMBER, unit="℃"),
    Column("max_melt_temp", "最大熔体温度", NUMBER, unit="℃"),
    Column("recommended_melt_temp", "推荐熔体温度", NUMBER, unit="℃"),
    Column("min_mold_temp", "最小模具温度", NUMBER, unit="℃"),
    Column("max_mold_temp", "最大模具温度", NUMBER, unit="℃"),
    Column("recommended_mold_temp", "推荐模具温度", NUMBER, unit="℃"),
    Column("min_shear_line_speed", "最小剪切线速度", NUMBER, unit="mm/s"),
    Column("max_shear_line_speed", "最大剪切线速度", NUMBER, unit="mm/s"),
    Column("recommended_shear_line_speed", "推荐剪切线速度", NUMBER, unit="mm/s"),
    Column("degradation_temp", "降解温度", NUMBER, unit="℃"),
    Column("ejection_temp", "顶出温度", NUMBER, unit="℃"),
    Column("barrel_residence_time", "料筒滞留时间", NUMBER, unit="min"),
    Column("max_shear_rate", "最大剪切速率", NUMBER, unit="1/s"),
    Column("max_shear_stress", "最大剪切应力", NUMBER, unit="MPa"),
    Column("recommend_injection_rate", "推荐注塑速率", NUMBER, unit="cm³/s"),
    Column("recommend_back_pressure", "推荐背压", NUMBER, unit="MPa"),
    Column("drying_method", "干燥方式", TEXT, help="如：热风干燥、真空干燥"),
    Column("drying_temp_min", "干燥温度下限", NUMBER, unit="℃"),
    Column("drying_temp_max", "干燥温度上限", NUMBER, unit="℃"),
    Column("drying_time_min", "干燥时间下限", NUMBER, unit="min"),
    Column("drying_time_max", "干燥时间上限", NUMBER, unit="min"),
)


# ==================== ② 流变属性（1:1） ====================

RHEOLOGY_COLUMNS = (
    Column("model_type", "粘度模型", ENUM, VISCOSITY_CHOICES),
    Column("cross_wlf_n", "Cross-WLF n", NUMBER),
    Column("cross_wlf_tau", "Cross-WLF tau", NUMBER, unit="Pa·s"),
    Column("cross_wlf_d1", "Cross-WLF D1", NUMBER, unit="Pa·s"),
    Column("cross_wlf_d2", "Cross-WLF D2", NUMBER, unit="K"),
    Column("cross_wlf_d3", "Cross-WLF D3", NUMBER, unit="K/Pa"),
    Column("cross_wlf_a1", "Cross-WLF A1", NUMBER),
    Column("cross_wlf_a2", "Cross-WLF A2", NUMBER, unit="K"),
    Column("c1", "接合点损失法 c1", NUMBER),
    Column("c2", "接合点损失法 c2", NUMBER),
    Column("transition_temp", "转换温度", NUMBER, unit="℃"),
    Column("viscosity_index", "粘度指数", TEXT, help="如：高、中、低"),
    Column("mfr_temp", "MFR 测试温度", NUMBER, unit="℃"),
    Column("mfr_load", "MFR 载荷", NUMBER, unit="kg"),
    Column("mfr_value", "MFR 值", NUMBER, unit="g/10min"),
)


# ==================== ③ PVT 属性（1:1） ====================

PVT_COLUMNS = (
    Column("tait_b5", "Tait b5", NUMBER, unit="K"),
    Column("tait_b6", "Tait b6", NUMBER, unit="K/Pa"),
    Column("tait_b1m", "Tait b1m", NUMBER, unit="m³/kg"),
    Column("tait_b2m", "Tait b2m", NUMBER, unit="m³/kg·K"),
    Column("tait_b3m", "Tait b3m", NUMBER, unit="Pa"),
    Column("tait_b4m", "Tait b4m", NUMBER, unit="1/k"),
    Column("tait_b1s", "Tait b1s", NUMBER, unit="m³/kg"),
    Column("tait_b2s", "Tait b2s", NUMBER, unit="m³/kg·K"),
    Column("tait_b3s", "Tait b3s", NUMBER, unit="Pa"),
    Column("tait_b4s", "Tait b4s", NUMBER, unit="1/K"),
    Column("tait_b7", "Tait b7", NUMBER, unit="m³/kg"),
    Column("tait_b8", "Tait b8", NUMBER, unit="1/K"),
    Column("tait_b9", "Tait b9", NUMBER, unit="1/Pa"),
)


# ==================== ④ 机械属性（1:1） ====================

MECHANICAL_COLUMNS = (
    Column("elastic_modulus_1", "弹性模量 E1", NUMBER, unit="MPa"),
    Column("elastic_modulus_2", "弹性模量 E2", NUMBER, unit="MPa"),
    Column("poisson_v12", "泊松比 v12", NUMBER, unit="1/K", help="横向变形系数"),
    Column("poisson_v23", "泊松比 v23", NUMBER, unit="1/K", help="厚度方向变形系数"),
    Column("shear_modulus_g12", "剪切模量 G12", NUMBER, unit="MPa"),
    Column("thermal_expansion_1", "热膨胀系数 α1", NUMBER, unit="1/K"),
    Column("thermal_expansion_2", "热膨胀系数 α2", NUMBER, unit="1/K"),
)


# ==================== ⑤ 收缩属性（1:1） ====================

SHRINKAGE_COLUMNS = (
    Column("ave_h_shrink", "平均水平收缩率", NUMBER, unit="%"),
    Column("ave_v_shrink", "平均垂直收缩率", NUMBER, unit="%"),
    Column("min_h_shrink", "最小水平收缩率", NUMBER, unit="%"),
    Column("max_h_shrink", "最大水平收缩率", NUMBER, unit="%"),
    Column("min_v_shrink", "最小垂直收缩率", NUMBER, unit="%"),
    Column("max_v_shrink", "最大垂直收缩率", NUMBER, unit="%"),
)


# ==================== 列组 ====================

BatchGroup = engine.Group
BatchColumn = engine.BatchColumn

# 列组树（顺序 = 表头列组顺序，父组必须排在子组之前）
BATCH_GROUPS = (
    BatchGroup(
        key="polymer",
        prefix="材料",
        title="材料基本信息",
        columns=POLYMER_COLUMNS,
        note="一行一条材料；缩写与牌号共同构成唯一标识，每行都要填。",
        many=True,
        model_path="masterdata.models.Polymer",
    ),
    BatchGroup(
        key="rheology",
        prefix="流变",
        title="流变属性",
        columns=RHEOLOGY_COLUMNS,
        note="与材料 1:1，填在材料所在行的同一行；整组留空 = 没有流变参数。",
        parent="polymer",
        owner_label="材料",
        model_path="masterdata.models.PolymerRheology",
    ),
    BatchGroup(
        key="pvt",
        prefix="PVT",
        title="PVT 属性",
        columns=PVT_COLUMNS,
        note="与材料 1:1，填在材料所在行的同一行；整组留空 = 没有 PVT 参数。",
        parent="polymer",
        owner_label="材料",
        model_path="masterdata.models.PolymerPVT",
    ),
    BatchGroup(
        key="mechanical",
        prefix="机械",
        title="机械属性",
        columns=MECHANICAL_COLUMNS,
        note="与材料 1:1，填在材料所在行的同一行；整组留空 = 没有机械参数。",
        parent="polymer",
        owner_label="材料",
        model_path="masterdata.models.PolymerMechanical",
    ),
    BatchGroup(
        key="shrinkage",
        prefix="收缩",
        title="收缩属性",
        columns=SHRINKAGE_COLUMNS,
        note="与材料 1:1，填在材料所在行的同一行；整组留空 = 没有收缩参数。",
        parent="polymer",
        owner_label="材料",
        model_path="masterdata.models.PolymerShrinkage",
    ),
)

# 列组 key → 列组
GROUP_BY_KEY = {group.key: group for group in BATCH_GROUPS}

# 附属组 key（与材料的 1:1 参数组，顺序 = 业务顺序）
PROPERTY_GROUP_KEYS = ("rheology", "pvt", "mechanical", "shrinkage")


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
    entity_label="材料",
    root_label="材料信息",
    error_key_field="material_key",
    key_fields=("abbreviation", "grade"),
    # 材料是一行一条记录 ⇒ 根组（缩写 + 牌号）每行都要重填
    require_root_per_row=True,
    root_required_message=(
        "每条材料都要填写「材料-缩写」与「材料-牌号」（唯一标识），这一行漏填了"
    ),
    instruction_rows=(
        ("表格结构", "一张工作表可放多条材料。第 1 行是表头（请勿改动），第 2 行起一行一条材料。"),
        ("列分组", "表头格式为「组前缀-字段名」，共五个列组：材料 | 流变 | PVT | 机械 | 收缩。"),
        (
            "唯一标识",
            "「材料-缩写」+「材料-牌号」是材料在公司内的唯一标识，两列都必填；"
            "同一个文件里不能出现两组相同的缩写+牌号。",
        ),
        ("属性分组", "流变 / PVT / 机械 / 收缩四组与材料 1:1，填在材料所在行的同一行即可。"),
        (
            "留空的含义",
            "某个属性组整组留空 = 该材料没有这组参数（导入时会清掉库里已有的这组参数）。",
        ),
        ("枚举填写", "带下拉框的字段请从下拉里选（填中文）；也可在「枚举字典」页查 code↔中文对照。"),
        (
            "覆盖更新",
            "选择「覆盖更新」时以文件内容为准：文件中未填写的字段与属性组都会被清空。",
        ),
        (
            "填充物组成",
            "填充物组成是结构化子项（引用填充物库、逐条维护比例与备注），不在本表内维护，"
            "请在材料详情页配置。",
        ),
        ("导入粒度", "一次可导入多条材料；同一个文件里「缩写 + 牌号」不能重复。"),
    ),
    example_headers=(
        "示例：两条材料",
        "材料-缩写",
        "材料-牌号",
        "材料-制造商",
        "流变-粘度模型",
        "说明",
    ),
    example_rows=(
        (
            "第 1 行",
            "PP",
            "PP-H040",
            "某化工",
            "Cross-WLF",
            "完整的一行：材料信息 + 流变参数",
        ),
        (
            "第 2 行",
            "ABS",
            "ABS-750",
            "某化工",
            "",
            "只填材料信息：流变组整组留空 = 没有流变参数",
        ),
    ),
)
