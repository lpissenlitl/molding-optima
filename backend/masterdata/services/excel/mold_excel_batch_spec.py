"""模具批量导入 / 导出的宽表结构规范（列组树）。

与块状结构（``mold_excel_spec``）**并存**，各服务各场景：

- **块状（单模具）**：一张工作表放一套模具，模块用标记行分隔，层次写在标记里
  （【浇注系统 1】→【型腔 1-1】→【浇口 1-1-1】）。适合单套精填，层次显式可见。
- **宽表（批量）**：一张工作表放多套模具，列按「模具 | 冷却 | 顶出 | 浇注 | 型腔 | 浇口」
  六个列组一次铺开，行按「分层补充」展开。适合批量录入与筛选统计。

宽表的两条核心规则（导出与解析互为镜像）由 ``batch_excel_engine`` 统一实现：

1. **列**：横向一次铺开全部字段，组内顺序固定。表头文本 = 「组前缀-字段名」，
   前缀用于消除同名字段歧义 —— 模具有「型腔数量」，型腔也有「型腔数量」，
   不加前缀无法区分。加前缀后表头仍是普通数据行，能直接用 Excel 筛选 / 排序。
2. **行**：一行代表一个叶子实体。从粗到细逐组扫描，**某组出现非空值 = 切换到该层的新实例**：

   - 模具组非空 → 新的一套模具
   - 浇注组非空 → 新的射（属于当前模具）
   - 型腔组非空 → 新的型腔（属于当前射）
   - 浇口组非空 → 新的浇口（属于当前型腔）

   细一级的组留空 = **沿用上一行的父级实例**，所以父级字段只需在切换时填一次，
   续行只补更细的字段，不必每行重复手打关联键。

字段长度 / 可空性不在此声明 —— 由校验层从 Django 模型反射取得（见 ``excel_base``）。
"""
from masterdata.services.excel import batch_excel_engine as engine
from masterdata.services.excel import mold_excel_spec as spec


# ==================== 工作表名 ====================

# 数据表名（多套模具纵向排列）
DATA_SHEET_TITLE = "批量模具"

# 填写说明页 / 枚举字典页（与块状结构同名，便于用户对照）
INSTRUCTION_SHEET_TITLE = "填写说明"
DICT_SHEET_TITLE = "枚举字典"

# 表头所在行 / 数据起始行
HEADER_ROW = engine.HEADER_ROW
DATA_START_ROW = engine.DATA_START_ROW

# 单次导入允许的最大行数（防御异常文件）
MAX_ROWS = engine.MAX_ROWS


# ==================== 列组 ====================

BatchGroup = engine.Group
BatchColumn = engine.BatchColumn

# 列组树（顺序 = 表头列组顺序，父组必须排在子组之前）
BATCH_GROUPS = (
    BatchGroup(
        key="mold",
        prefix="模具",
        title="模具基本信息",
        columns=spec.MOLD_COLUMNS,
        note="一套模具一行开始填写；换一套模具时，模具组要重新填（模具编号必填且公司内唯一）。",
        many=True,
        model_path="masterdata.models.Mold",
    ),
    BatchGroup(
        key="cooling",
        prefix="冷却",
        title="冷却系统",
        columns=spec.COOLING_COLUMNS,
        note="与模具 1:1，只在该套模具的第一行填一次。",
        parent="mold",
        owner_label="套模具",
        model_path="masterdata.models.CoolingSystem",
    ),
    BatchGroup(
        key="ejection",
        prefix="顶出",
        title="顶出系统",
        columns=spec.EJECTION_COLUMNS,
        note="与模具 1:1，只在该套模具的第一行填一次。",
        parent="mold",
        owner_label="套模具",
        model_path="masterdata.models.EjectionSystem",
    ),
    BatchGroup(
        key="gating",
        prefix="浇注",
        title="浇注系统",
        columns=spec.GATING_COLUMNS,
        note="一「射」一组；换射时浇注组要重新填，同一射的后续行留空表示沿用。",
        many=True,
        parent="mold",
        owner_label="套模具",
        model_path="masterdata.models.GatingSystem",
    ),
    BatchGroup(
        key="cavity",
        prefix="型腔",
        title="型腔",
        columns=spec.CAVITY_COLUMNS,
        note="换型腔时型腔组要重新填，同一型腔的后续行留空表示沿用。",
        many=True,
        parent="gating",
        owner_label="射",
        model_path="masterdata.models.Cavity",
    ),
    BatchGroup(
        key="gate",
        prefix="浇口",
        title="浇口",
        columns=spec.GATE_COLUMNS,
        note="换浇口时浇口组要重新填；同一型腔的多个浇口，除第一行外只填浇口组。",
        many=True,
        parent="cavity",
        owner_label="型腔",
        model_path="masterdata.models.Gate",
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


# ==================== 模块 key → 对应模型 ====================

def group_model(group_key: str):
    """列组对应的 Django 模型（延迟导入，避免模块加载期循环依赖）。"""
    return LAYOUT.model_of(group_key)


# ==================== 宽表规范 ====================

SCHEMA = engine.BatchSchema(
    groups=BATCH_GROUPS,
    sheet_title=DATA_SHEET_TITLE,
    instruction_title=INSTRUCTION_SHEET_TITLE,
    dict_title=DICT_SHEET_TITLE,
    entity_label="模具",
    root_label="模具信息",
    error_key_field="mold_no",
    key_fields=("mold_no",),
    instruction_rows=(
        ("表格结构", "一张工作表可放多套模具。第 1 行是表头（请勿改动），第 2 行起一行一条记录。"),
        ("列分组", "表头格式为「组前缀-字段名」，共六个列组：模具 | 冷却 | 顶出 | 浇注 | 型腔 | 浇口。"),
        (
            "分层补充",
            "一行代表一个最细的实体。父级字段只在「切换」时填一次，后续行留空即表示沿用上一行的父级。",
        ),
        ("换一套模具", "重新填模具组的列（尤其模具编号），其余组随之切换到新的一套模具。"),
        ("加更多射", "在浇注组填新的射信息，型腔组随之切换到新射；同一射的多个型腔靠型腔组切换区分。"),
        ("加更多浇口", "同一型腔的多个浇口：第一行填全（射 + 型腔 + 浇口），后续行只填浇口组的列。"),
        ("枚举填写", "带下拉框的字段请从下拉里选（填中文）；也可在「枚举字典」页查 code↔中文对照。"),
        ("留空的含义", "某组整组留空 = 沿用上一行的父级；想结束当前这套，请换一行重新填模具组。"),
        ("导入粒度", "一次可导入多套模具；同一个文件里模具编号不能重复。"),
    ),
    example_headers=(
        "示例：一套模具 1 射 1 型腔 3 个浇口",
        "模具-模具编号",
        "浇注-流道类型",
        "型腔-制品名称",
        "浇口-浇口形状",
        "说明",
    ),
    example_rows=(
        ("第 1 行", "M-001", "全冷流道", "外壳", "矩形截面", "完整的一行：模具 + 射 + 型腔 + 浇口"),
        ("第 2 行", "", "", "", "圆形截面", "只补浇口：射 / 型腔沿用第 1 行"),
        ("第 3 行", "", "", "", "矩形截面", "只补浇口：射 / 型腔沿用第 1 行"),
    ),
)
