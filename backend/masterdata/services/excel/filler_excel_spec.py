# -*- coding: utf-8 -*-
"""填充物（Filler）批量导入 / 导出的宽表结构规范（列组树）。

与模具（``mold_excel_batch_spec``）、材料（``polymer_excel_spec``）宽表共用同一套
引擎规则（``batch_excel_engine``）：列按「组前缀-字段名」一次铺开；行按
「某组出现非空值 = 该层新实例」分层。

填充物是**扁平实体**（没有子表），所以只有一个列组，行分层退化为「一行一条填充物」：

- ``filler``  填充物基本信息（根组：唯一标识 = 名称）

字段长度 / 可空性不在此声明 —— 由校验层从 Django 模型反射取得（见 ``excel_base``）。
"""
from masterdata.models import Filler
from masterdata.services.excel import batch_excel_engine as engine
from masterdata.services.excel import excel_base as base


# ==================== 单元格类型 ====================
# 类型常量与 Column 定义统一在 ``excel_base``（各实体共用），这里转出去。

TEXT = base.TEXT            # 文本
NUMBER = base.NUMBER        # 浮点数
INT = base.INT              # 整数
BOOL = base.BOOL            # 布尔（填 是 / 否）
ENUM = base.ENUM            # 枚举（填中文标签，存 code）

Column = base.Column


# ==================== 工作表名 ====================

# 数据表名（多条填充物纵向排列）
DATA_SHEET_TITLE = "批量填充物"

# 填写说明页 / 枚举字典页
INSTRUCTION_SHEET_TITLE = "填写说明"
DICT_SHEET_TITLE = "枚举字典"

# 表头所在行 / 数据起始行
HEADER_ROW = engine.HEADER_ROW
DATA_START_ROW = engine.DATA_START_ROW

# 单次导入允许的最大行数（防御异常文件）
MAX_ROWS = engine.MAX_ROWS


# ==================== 枚举 ====================

# 形状枚举直接取模型定义，避免规范与模型两处漂移
SHAPE_CHOICES = base.model_choices(Filler, "shape")

# 同一个 code 的两种叫法：模型写「球形」，前端下拉写「颗粒状」。
# 两种写法都接受，落库统一存 code；下拉 / 字典页仍只展示模型里的规范标签。
SHAPE_ALIASES = (("颗粒状", "spherical"),)


# ==================== ① 填充物基本信息 ====================
# 名称 = 填充物在公司内的唯一标识（service 层校验），必填。

FILLER_COLUMNS = (
    Column("name", "名称", TEXT, required=True, help="填充物名称，如：玻璃纤维；公司内唯一标识"),
    Column("abbreviation", "缩写", TEXT, help="如：GF、TALC、CaCO₃"),
    Column("category", "类别", TEXT, help="如：无机填充、增强纤维"),
    Column(
        "shape", "形状", ENUM, SHAPE_CHOICES,
        aliases=SHAPE_ALIASES,
        help="几何形态（球形 / 片状 / 纤维状 / 不规则）；也接受前端下拉的写法「颗粒状」",
    ),
    Column("particle_size_d50", "中位粒径 D50", NUMBER, unit="μm", help="影响分散性和表面光洁度"),
    Column("aspect_ratio", "长径比", NUMBER, help="纤维 / 片状材料关键参数，影响增强效果"),
    Column("moisture_content", "含水率", NUMBER, unit="%", help="烘干前原始含水率，决定烘干工艺"),
    Column("surface_treatment", "表面处理", TEXT, help="如：硅烷偶联剂、硬脂酸处理"),
    Column("density", "密度", NUMBER, unit="g/cm³", help="用于配方计算和成本核算"),
    Column("thermal_stability_temp", "热稳定温度", NUMBER, unit="℃", help="避免加工温度过高导致分解"),
    Column("color", "颜色", TEXT, help="如：白色、灰色"),
)


# ==================== 列组 ====================

BatchGroup = engine.Group
BatchColumn = engine.BatchColumn

# 列组树（顺序 = 表头列组顺序，父组必须排在子组之前）
BATCH_GROUPS = (
    BatchGroup(
        key="filler",
        prefix="填充物",
        title="填充物基本信息",
        columns=FILLER_COLUMNS,
        note="一行一条填充物；名称是唯一标识，每行都要填。",
        many=True,
        model_path="masterdata.models.Filler",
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
    entity_label="填充物",
    root_label="填充物信息",
    error_key_field="filler_name",
    key_fields=("name",),
    # 填充物是一行一条记录 ⇒ 根组（名称）每行都要重填
    require_root_per_row=True,
    root_required_message=(
        "每条填充物都要填写「填充物-名称」（唯一标识），这一行漏填了"
    ),
    instruction_rows=(
        ("表格结构", "一张工作表可放多条填充物。第 1 行是表头（请勿改动），第 2 行起一行一条填充物。"),
        ("列分组", "表头格式为「组前缀-字段名」，只有一个列组：填充物。"),
        (
            "唯一标识",
            "「填充物-名称」是填充物在公司内的唯一标识，必填；"
            "同一个文件里不能出现两条同名填充物。",
        ),
        ("枚举填写", "带下拉框的字段请从下拉里选（填中文）；也可在「枚举字典」页查 code↔中文对照。"),
        (
            "覆盖更新",
            "选择「覆盖更新」时以文件内容为准：文件中未填写的字段会被清空。",
        ),
        ("导入粒度", "一次可导入多条填充物；同一个文件里填充物名称不能重复。"),
    ),
    example_headers=(
        "示例：两条填充物",
        "填充物-名称",
        "填充物-缩写",
        "填充物-形状",
        "说明",
    ),
    example_rows=(
        (
            "第 1 行",
            "玻璃纤维",
            "GF",
            "纤维状",
            "完整的一行：名称 + 分类 + 形态 + 工艺参数",
        ),
        (
            "第 2 行",
            "碳酸钙",
            "CaCO₃",
            "球形",
            "只填必填项与形态，其余列留空 = 未维护",
        ),
    ),
)
