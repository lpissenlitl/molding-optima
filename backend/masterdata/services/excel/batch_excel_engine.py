# -*- coding: utf-8 -*-
"""宽表（列分组 + 行分层）通用引擎。

宽表的核心是两条规则，导出与解析严格互为镜像：

1. **列**：所有字段横向一次铺开，表头文本 = 「组前缀-字段名」。
   前缀用于消除同名字段歧义（模具有「型腔数量」，型腔也有「型腔数量」）。
   加前缀后表头仍是普通数据行，能直接用 Excel 筛选 / 排序。
2. **行**：一行代表一个最细的实体。从粗到细逐组扫描，
   **某组出现非空值 = 切换到该层的新实例**；细一级留空 = 沿用上一行的父级实例。

引擎只认「列组树」这一种结构（``Group`` + ``parent`` 关系）：

- 根组：一行一条主记录（材料 / 填充物 / …）；
- ``many=False`` 的子组：与父组 1:1（附属信息），父组第一行填一次；
- ``many=True`` 的子组：与父组 1:N，组内出现非空值即切换到新实例，
  可继续往下挂子组（射 → 型腔 → 浇口）。

根组是「主记录」但**不一定一行一条**：带 1:N 子组的实体（模具的浇注系统、
注塑机的射台）一台主记录占多行，续行靠「父组列留空」沿用上一行的父级。

每个组最多挂一个 1:N 子组（行分层是链式的），引擎在构造时校验。

业务侧只需提供：列组定义 + 列定义 + 记录与「列组树」的互转。
"""
import importlib
from dataclasses import dataclass, field
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from masterdata.services.excel import excel_base as base


# ==================== 表结构约定 ====================

# 表头所在行 / 数据起始行
HEADER_ROW = 1
DATA_START_ROW = 2

# 单次导入允许的最大行数（防御异常文件）
MAX_ROWS = 50000

# 表头列宽
COLUMN_WIDTH = 16


# ==================== 样式常量 ====================

HEADER_FILL = PatternFill(start_color="4F81BD", end_color="4F81BD", fill_type="solid")
HEADER_FONT = Font(bold=True, color="FFFFFF")
SECTION_FONT = Font(bold=True, size=12)

# 列组表头底色（按列组顺序取用，与块状结构的标记行配色一致）
GROUP_FILL_COLORS = ("4F81BD", "4BACC6", "8064A2", "F79646", "9BBB59", "C0504D")


# ==================== 列组定义 ====================

@dataclass(frozen=True)
class Group:
    """宽表的一个列组（同一层级的字段集合）。

    ``many`` 决定该组在行里的语义：

    - ``False``（默认）：与父组 1:1，**整组留空 = 没有这项**，
      填了也只能填一次（父组的头一行）；
    - ``True``：与父组 1:N，**出现非空值 = 切换到该层新实例**，
      父级字段只需在切换时填一次，续行留空即沿用。
    """

    key: str                 # 内部标识
    prefix: str              # 表头前缀（消除同名字段歧义）
    title: str               # 中文名（填写说明页 / 错误定位用）
    columns: tuple           # base.Column 序列
    note: str = ""           # 填写说明
    many: bool = False       # 1:N（切换即新实例）
    parent: str = ""         # 父组 key（"" = 根组）
    owner_label: str = ""    # 归属名词（错误提示用，如「套模具」）
    model_path: str = ""     # 对应模型的导入路径，如 "masterdata.models.Mold"


@dataclass(frozen=True)
class BatchColumn:
    """宽表的一列（一个字段占一列）。"""

    group: str               # 所属列组 key
    index: int               # 列序号（从 1 开始，全局连续）
    header: str              # 表头文本「组前缀-字段名」
    column: base.Column      # 字段定义（类型 / 枚举 / 单位等）


# ==================== 列组树 ====================

class BatchLayout:
    """列组定义 → 横向展开的列清单 + 树形关系。"""

    def __init__(self, groups):
        self.groups = tuple(groups)
        self.by_key = {group.key: group for group in self.groups}
        self.group_order = tuple(group.key for group in self.groups)

        roots = [group for group in self.groups if not group.parent]
        if len(roots) != 1:
            raise ValueError("宽表规范必须且只能有一个根列组（其余列组都要挂父组）")
        self.root = roots[0]

        # 父 → 子（保持列组顺序 = 表头顺序）
        self.children_of = {
            group.key: tuple(child.key for child in self.groups if child.parent == group.key)
            for group in self.groups
        }

        # 行分层是链式的：一个组最多挂一个 1:N 子组
        for group in self.groups:
            many_children = [
                key for key in self.children_of[group.key] if self.by_key[key].many
            ]
            if len(many_children) > 1:
                raise ValueError(f"列组「{group.title}」不能挂多个 1:N 子组")

        # 横向展开的列
        columns = []
        index = 0
        for group in self.groups:
            for col in group.columns:
                index += 1
                columns.append(BatchColumn(
                    group=group.key,
                    index=index,
                    header=f"{group.prefix}-{col.label}",
                    column=col,
                ))
        self.columns = tuple(columns)
        self.header_to_column = {item.header: item for item in self.columns}
        self.group_columns = {
            group.key: tuple(item for item in self.columns if item.group == group.key)
            for group in self.groups
        }

        # 子孙组（切换到新的父实例时，子孙层的「当前实例」要清空）
        self.descendants_of = {
            group.key: self._descendants(group.key) for group in self.groups
        }

    def _descendants(self, key: str) -> tuple:
        result = []
        for group in self.groups:
            parent = group.parent
            while parent:
                if parent == key:
                    result.append(group.key)
                    break
                parent = self.by_key[parent].parent if parent in self.by_key else ""
        return tuple(result)

    def model_of(self, group_key: str):
        """列组对应的 Django 模型（延迟导入，避免模块加载期循环依赖）。"""
        path = self.by_key[group_key].model_path
        if not path:
            return None
        module_name, _, attr = path.rpartition(".")
        return getattr(importlib.import_module(module_name), attr)

    def group_fill(self, group_key: str):
        """列组表头底色（按列组顺序取调色板）。"""
        index = self.group_order.index(group_key)
        color = GROUP_FILL_COLORS[index % len(GROUP_FILL_COLORS)]
        return PatternFill(start_color=color, end_color=color, fill_type="solid")


@dataclass
class BatchSchema:
    """一份宽表规范：列组树 + 表名 + 文案。"""

    groups: tuple                        # Group 序列（顺序 = 表头列组顺序）
    sheet_title: str                     # 数据表名
    instruction_title: str = "填写说明"    # 填写说明页名
    dict_title: str = "枚举字典"           # 枚举字典页名
    entity_label: str = "记录"            # 实体中文名（摘要页 / 提示用）
    root_label: str = ""                 # 根组在错误提示里的称呼（默认用根组标题）
    error_key_field: str = "record_key"  # 错误条目里承载主记录标识的字段名
    key_fields: tuple = ()               # 主记录标识字段（模型字段名）
    require_root_per_row: bool = False   # 「一行一条记录」：根组标识每行都要填（仅扁平实体适用）
    root_required_message: str = ""      # 根组标识漏填时的错误提示
    instruction_rows: tuple = ()         # 填写说明的 (项目, 说明) 列表
    example_headers: tuple = ()          # 分层补充示例的表头
    example_rows: tuple = ()             # 分层补充示例的数据行
    layout: BatchLayout = field(init=False, repr=False)

    def __post_init__(self):
        self.layout = BatchLayout(self.groups)

    @property
    def root_group(self) -> Group:
        return self.layout.root

    @property
    def root_label_text(self) -> str:
        return self.root_label or self.layout.root.title


# ==================== 列组树（业务侧构造记录的中间形态） ====================

def make_instance(values: dict, children: dict = None) -> dict:
    """构造一个列组实例。

    ``values``：该组的字段值（``{字段名: 值}``）；
    ``children``：该组的子实例（``{子组 key: [实例, ...]}``）。
    """
    return {"values": values, "children": children or {}}


def pick_values(data: dict, columns) -> dict:
    """按列定义挑出模型值（只取 columns 覆盖到的字段，空值剔除）。"""
    return base.pick_values(data, columns)


# ==================== 表头与下拉 ====================

def _column_comment(layout: BatchLayout, item: BatchColumn) -> str:
    """表头批注：单位 / 必填 / 可选值 / 领域说明。"""
    col = item.column
    parts = [f"列组：{layout.by_key[item.group].title}"]
    if col.unit:
        parts.append(f"单位：{col.unit}")
    if col.required:
        parts.append("必填")
    if col.type == base.ENUM:
        parts.append("可选值：" + "、".join(lab for _, lab in col.choices))
    if col.help:
        parts.append(col.help)
    return "\n".join(parts)


def _write_header(ws, schema: BatchSchema) -> None:
    """写表头行（普通数据行，可直接用 Excel 筛选 / 排序）。"""
    layout = schema.layout
    for item in layout.columns:
        cell = ws.cell(row=HEADER_ROW, column=item.index, value=item.header)
        cell.font = HEADER_FONT
        cell.fill = layout.group_fill(item.group)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        comment = _column_comment(layout, item)
        if comment:
            cell.comment = Comment(comment, "molding-optima")
        ws.column_dimensions[get_column_letter(item.index)].width = COLUMN_WIDTH
    ws.row_dimensions[HEADER_ROW].height = 34
    ws.freeze_panes = ws.cell(row=DATA_START_ROW, column=1)


def _add_column_validations(ws, schema: BatchSchema) -> None:
    """给枚举列挂整列下拉。

    宽表里一个字段独占一列，列内可选值天然一致，所以可以整列绑定。
    """
    for item in schema.layout.columns:
        col = item.column
        if col.type != base.ENUM:
            continue
        labels = ",".join(lab for _, lab in col.choices)
        formula = f'"{labels}"'
        if len(formula) > 255:
            continue
        dv = DataValidation(
            type="list",
            formula1=formula,
            allow_blank=True,
            showDropDown=False,
        )
        dv.promptTitle = col.label
        dv.prompt = "可选值：" + "、".join(lab for _, lab in col.choices)
        dv.errorTitle = "取值不合法"
        dv.error = "请从下拉列表中选择"
        ws.add_data_validation(dv)
        letter = get_column_letter(item.index)
        dv.add(f"{letter}{DATA_START_ROW}:{letter}1048576")


# ==================== 说明页 ====================

def _write_instruction_sheet(wb: Workbook, schema: BatchSchema) -> None:
    """「填写说明」页：宽表规则 + 分层补充示例 + 逐字段说明。"""
    ws = wb.create_sheet(schema.instruction_title)
    ws.append(["项目", "说明"])
    for cell in ws[1]:
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL

    for key, text in schema.instruction_rows:
        ws.append([key, text])

    # --- 分层补充示例 ---
    if schema.example_headers:
        ws.append([])
        ws.append(list(schema.example_headers))
        for cell in ws[ws.max_row]:
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
        for row in schema.example_rows:
            ws.append(list(row))

    # --- 逐字段说明 ---
    ws.append([])
    ws.append(["列组", "字段名", "字段", "填写类型", "单位", "必填", "说明", "可选值"])
    for cell in ws[ws.max_row]:
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL

    for group in schema.layout.groups:
        title_row = ws.max_row + 1
        ws.append([f"【{group.title}】{group.note}"] + [""] * 7)
        ws.cell(row=title_row, column=1).font = SECTION_FONT

        for col in group.columns:
            ws.append([
                group.title,
                col.label,
                col.key,
                base.TYPE_LABELS.get(col.type, col.type),
                col.unit,
                "是" if col.required else "",
                col.help,
                "、".join(lab for _, lab in col.choices) if col.type == base.ENUM else "",
            ])

    for index, width in enumerate([16, 26, 24, 14, 8, 6, 46, 40], start=1):
        ws.column_dimensions[get_column_letter(index)].width = width
    ws.freeze_panes = "A2"


def _write_dict_sheet(wb: Workbook, schema: BatchSchema) -> None:
    """「枚举字典」页：code ↔ 中文对照。"""
    sections = [(group.title, group.columns) for group in schema.layout.groups]
    base.write_dict_sheet(wb, schema.dict_title, sections)


# ==================== 模板生成 ====================

def build_template_bytes(schema: BatchSchema) -> bytes:
    """生成空白导入模板（1 张宽表 + 填写说明 + 枚举字典）。"""
    wb = Workbook()
    ws = wb.active
    ws.title = schema.sheet_title
    _write_header(ws, schema)
    _add_column_validations(ws, schema)

    _write_instruction_sheet(wb, schema)
    _write_dict_sheet(wb, schema)

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# ==================== 导出（记录 → 行） ====================

def _is_empty(layout: BatchLayout, group: Group, instance: dict) -> bool:
    """该实例是否「没有任何内容」（自身无值且子孙无内容）。"""
    if base.has_value(instance["values"]):
        return False
    for child_key in layout.children_of[group.key]:
        child = layout.by_key[child_key]
        for child_instance in instance["children"].get(child_key) or []:
            if not _is_empty(layout, child, child_instance):
                return False
    return True


def _instance_rows(layout: BatchLayout, group: Group, instance: dict) -> list:
    """该列组实例产生的行序列（每行 = ``{列组 key: 字段值 dict}``）。

    行分层规则：

    - 本组的值写在**本组区间的第一行**；
    - 1:1 子组的值同样写在这一行；
    - 1:N 子组从这一行开始往下铺。
    """
    one_values = {}
    many_rows = []
    for child_key in layout.children_of[group.key]:
        child = layout.by_key[child_key]
        for child_instance in instance["children"].get(child_key) or []:
            if _is_empty(layout, child, child_instance):
                continue
            if child.many:
                many_rows.extend(_instance_rows(layout, child, child_instance))
            else:
                one_values[child_key] = child_instance["values"]

    if not many_rows:
        return [{group.key: instance["values"], **one_values}]

    head = {group.key: instance["values"], **one_values}
    head.update(many_rows[0])
    return [head] + many_rows[1:]


def _write_line(ws, row: int, line: dict, schema: BatchSchema) -> None:
    """写一行：``{列组 key: {字段: 值}}`` → 对应的列。"""
    for group_key, values in line.items():
        for item in schema.layout.group_columns[group_key]:
            value = values.get(item.column.key)
            if value is None or value == "":
                continue
            cell = ws.cell(
                row=row,
                column=item.index,
                value=base.export_value(item.column, value),
            )
            cell.alignment = Alignment(horizontal="left", vertical="center")


def build_export_bytes(schema: BatchSchema, trees: list) -> bytes:
    """生成批量导出（多条记录 → 一张宽表，与模板同构，可改后回导）。

    Args:
        schema: 宽表规范
        trees: 各条记录的列组树（见 ``make_instance``）
    """
    wb = Workbook()
    ws = wb.active
    ws.title = schema.sheet_title
    _write_header(ws, schema)
    _add_column_validations(ws, schema)

    root = schema.layout.root
    row = DATA_START_ROW
    for tree in trees:
        for line in _instance_rows(schema.layout, root, tree):
            _write_line(ws, row, line, schema)
            row += 1

    _write_instruction_sheet(wb, schema)
    _write_dict_sheet(wb, schema)

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# ==================== 导入解析（行 → 记录） ====================

def _read_header(ws):
    """读表头 → ``{表头文本: 列号}``。"""
    header_map = {}
    for index in range(1, (ws.max_column or 0) + 1):
        text = ws.cell(row=HEADER_ROW, column=index).value
        if text is None:
            continue
        text = str(text).strip()
        if not text:
            continue
        header_map[text] = index
    return header_map


def _check_header(header_map, schema: BatchSchema):
    """校验表头。

    宽表列多且密，列名写错 / 删列都会造成「值静默落错列」或「字段静默丢失」，
    所以这里从严：模板外的表头与缺失的列都报错，让用户回模板重新填。
    """
    layout = schema.layout
    errors = []
    unknown = [text for text in header_map if text not in layout.header_to_column]
    if unknown:
        errors.append({
            "block": "", "row": HEADER_ROW, "column": "", "field": "", "value": "",
            "message": (
                f"表头「{unknown[0]}」不在模板中，请勿改动表头行"
                f"（如需增减请从最新模板重新开始）"
            ),
            "record_key": "",
        })
    missing = [item.header for item in layout.columns if item.header not in header_map]
    if missing:
        errors.append({
            "block": "", "row": HEADER_ROW, "column": "", "field": "", "value": "",
            "message": f"缺少列「{missing[0]}」，请使用最新模板",
            "record_key": "",
        })
    return errors


def _read_row(ws, row_idx, header_map, schema: BatchSchema):
    """读一行 → ``{列组 key: {字段名: 原始值}}``。"""
    group_raws = {group.key: {} for group in schema.layout.groups}
    for item in schema.layout.columns:
        column_index = header_map.get(item.header)
        if column_index is None:
            continue
        group_raws[item.group][item.column.key] = ws.cell(row=row_idx, column=column_index).value
    return group_raws


def _parse_group_values(schema: BatchSchema, group: Group, raws: dict, row_idx, errors,
                        record_key=""):
    """一行的某个列组 → ``(字段值 dict, 是否通过)``。"""
    values = {}
    ok = True
    model = schema.layout.model_of(group.key)
    for item in schema.layout.group_columns[group.key]:
        raw = raws.get(item.column.key)
        value, cell_ok = base.parse_cell(
            item.column, raw, model, errors, group.title, row_idx, record_key,
        )
        values[item.column.key] = value
        ok = ok and cell_ok
    return values, ok


def _record_key(schema: BatchSchema, root_instance: dict) -> str:
    """主记录标识（用于错误条目定位到具体记录）。"""
    if root_instance is None or not schema.key_fields:
        return ""
    values = root_instance["values"]
    parts = [str(values.get(key) or "").strip() for key in schema.key_fields]
    return " / ".join(part for part in parts if part)


def parse_workbook(schema: BatchSchema, data: bytes) -> tuple:
    """解析并校验上传的宽表 Excel。

    Returns:
        (records, errors) —— records 为待导入记录列表（列组树形态），
        errors 为错误明细列表。errors 非空时 records 不应被提交入库。
    """
    errors = []
    records = []

    try:
        wb = load_workbook(BytesIO(data), data_only=True)
    except Exception as exc:
        return [], [{
            "block": "", "row": 0, "column": "", "field": "", "value": "",
            "message": f"无法解析该文件，请确认是 .xlsx 格式（{type(exc).__name__}）",
            "record_key": "",
        }]

    if schema.sheet_title not in wb.sheetnames:
        return [], [{
            "block": "", "row": 0, "column": "", "field": "", "value": "",
            "message": f"缺少工作表「{schema.sheet_title}」。请使用最新模板",
            "record_key": "",
        }]

    ws = wb[schema.sheet_title]
    header_map = _read_header(ws)
    header_errors = _check_header(header_map, schema)
    if header_errors:
        return [], header_errors

    last_row = ws.max_row or DATA_START_ROW
    if last_row - DATA_START_ROW + 1 > MAX_ROWS:
        return [], [{
            "block": "", "row": 0, "column": "", "field": "", "value": "",
            "message": f"文件内容过多（超过 {MAX_ROWS} 行）",
            "record_key": "",
        }]

    layout = schema.layout
    root = layout.root
    current = {}          # 列组 key → 当前实例
    current_record = None  # 当前主记录（根组实例）

    for row_idx in range(DATA_START_ROW, last_row + 1):
        group_raws = _read_row(ws, row_idx, header_map, schema)
        if not any(base.has_value(raws) for raws in group_raws.values()):
            continue

        # ---------- 根组：出现非空值即新的一条主记录 ----------
        root_has_value = base.has_value(group_raws[root.key])
        error_mark = len(errors)
        if root_has_value:
            values, ok = _parse_group_values(schema, root, group_raws[root.key], row_idx, errors)
            current_record = {"row": row_idx, "valid": ok, "values": values, "children": {}}
            records.append(current_record)
            current = {root.key: current_record}

        record_key = _record_key(schema, current_record)

        # 根组自身的字段错误发生在 record_key 算出来之前 ⇒ 回填标识，
        # 否则「这一行是哪条主记录」就定位不到了
        for item in errors[error_mark:]:
            if not item.get("record_key"):
                item["record_key"] = record_key

        # ---------- 「一行一条记录」：根组标识每行都得重填 ----------
        # 扁平实体（材料 / 填充物）每行是一条独立记录，根组（唯一标识）必须每行都有。
        # 漏填时整行作废 —— 否则这行会被并到上一条记录上（父组「沿用上一行」的规则）。
        # 带 1:N 子组的实体（模具的浇注系统、注塑机的射台）**不能用**这个开关：
        # 它们的续行要沿用上一行的父级，根组留空是合法的 —— 改由根组自身的必填列兜底。
        if schema.require_root_per_row and not root_has_value:
            if current_record is None:
                message = f"这一行出现在{schema.root_label_text}之前，请先填写{root.title}"
            else:
                message = schema.root_required_message or (
                    f"每行都要填写{root.title}（唯一标识），这一行漏填了"
                )
            errors.append(base.make_error(root.title, row_idx, None, "", message, record_key))
            if current_record is not None:
                current_record["valid"] = False
            continue

        # ---------- 其余列组：按列组顺序推进 ----------
        for group in layout.groups:
            if group.key == root.key:
                continue
            raws = group_raws[group.key]
            if not base.has_value(raws):
                continue

            parent = layout.by_key[group.parent]
            parent_instance = current.get(group.parent)
            if parent_instance is None:
                if group.parent == root.key:
                    message = f"这一行出现在{schema.root_label_text}之前，请先填写{parent.title}"
                else:
                    message = f"{group.title}缺少所属{parent.title}，请先填写{parent.title}的列"
                errors.append(base.make_error(group.title, row_idx, None, "", message, record_key))
                if current_record is not None:
                    current_record["valid"] = False
                continue

            values, ok = _parse_group_values(schema, group, raws, row_idx, errors, record_key)
            if current_record is not None:
                current_record["valid"] = current_record["valid"] and ok

            instance = make_instance(values)
            parent_instance["children"].setdefault(group.key, []).append(instance)
            current[group.key] = instance

            if group.many:
                # 切换到新的父实例 ⇒ 子孙层重新开始
                for key in layout.descendants_of[group.key]:
                    current.pop(key, None)
            elif len(parent_instance["children"][group.key]) > 1:
                owner = group.owner_label or parent.title
                errors.append(base.make_error(
                    group.title, row_idx, None, "",
                    f"同一{owner}的{group.title}只能填一次", record_key,
                ))
                if current_record is not None:
                    current_record["valid"] = False
                # 撤掉重复的那一条，保留第一次填的
                parent_instance["children"][group.key].pop()
                current.pop(group.key, None)

    if schema.error_key_field != "record_key":
        for item in errors:
            item[schema.error_key_field] = item.pop("record_key")

    return records, errors
