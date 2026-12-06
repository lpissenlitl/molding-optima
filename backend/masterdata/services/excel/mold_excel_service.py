"""模具 Excel 模板 / 单模具导出 / 导入服务。

结构规范统一由 ``mold_excel_spec`` 定义（块状：一个模块一块，块首标记行 + 块内「字段名 | 值」两列），
模板生成、单模具导出、导入解析三处共用，保证「模板 = 导出格式 = 导入格式」完全一致。

约定：
- Excel 里填中文标签，数据库存 code（枚举双向映射见 ``mold_excel_common.label_to_code``）；
- 层次写在标记行里（【浇注系统 1】/【型腔 1-1】/【浇口 1-1-1】），不再手打关联键；
- 一个模具一张工作表；模板与导出在内存中生成（``BytesIO``），不落盘；
- 导入分两阶段：先校验（不写库）产出错误清单，再由调用方确认后事务入库。
"""
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from masterdata.models import Cavity, CoolingSystem, EjectionSystem, Gate, GatingSystem, Mold
from masterdata.services.excel import excel_base as base
from masterdata.services.excel import mold_excel_common as common
from masterdata.services.excel import mold_excel_spec as spec

XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# ==================== 样式常量 ====================

TITLE_FILL = PatternFill(start_color="4F81BD", end_color="4F81BD", fill_type="solid")
HEADER_FILL = PatternFill(start_color="4F81BD", end_color="4F81BD", fill_type="solid")
HEADER_FONT = Font(bold=True, color="FFFFFF")
SECTION_FONT = Font(bold=True, size=12)
MARKER_FONT = Font(bold=True, color="FFFFFF")
FIELD_FILL = PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")

# 各模块的标记行底色（视觉上区分块）
MODULE_FILL = {
    "mold": PatternFill(start_color="4F81BD", end_color="4F81BD", fill_type="solid"),
    "cooling": PatternFill(start_color="4BACC6", end_color="4BACC6", fill_type="solid"),
    "ejection": PatternFill(start_color="8064A2", end_color="8064A2", fill_type="solid"),
    "gating": PatternFill(start_color="F79646", end_color="F79646", fill_type="solid"),
    "cavity": PatternFill(start_color="9BBB59", end_color="9BBB59", fill_type="solid"),
    "gate": PatternFill(start_color="C0504D", end_color="C0504D", fill_type="solid"),
}

# A 列（字段名）宽度 / B 列（值）宽度
FIELD_COLUMN_WIDTH = 30
VALUE_COLUMN_WIDTH = 42

_TYPE_LABEL = {
    spec.TEXT: "文本",
    spec.NUMBER: "数值",
    spec.INT: "整数",
    spec.BOOL: "是/否",
    spec.ENUM: "下拉选择",
    spec.JSON_LIST: "文本（逗号分隔）",
}


# ==================== 块写入 ====================

def _column_comment(col: spec.Column) -> str:
    """字段批注：单位 / 必填 / 可选值 / 领域说明。"""
    parts = []
    if col.unit:
        parts.append(f"单位：{col.unit}")
    if col.required:
        parts.append("必填")
    if col.type == spec.ENUM:
        parts.append("可选值：" + "、".join(lab for _, lab in col.choices))
    if col.help:
        parts.append(col.help)
    return "\n".join(parts)


def _write_block(ws, module: spec.Module, path=(), values=None, start_row=1) -> int:
    """写一个模块块，返回下一个可用行号。

    结构：
        A{start}       【模块名 层次路径】     ← 标记行（合并 A:B + 底色）
        A{start+1}    字段名        B{start+1} 值
        ...
    """
    marker_row = start_row
    marker = ws.cell(row=marker_row, column=spec.COLUMN_FIELD, value=spec.format_marker(module, path))
    marker.font = MARKER_FONT
    marker.fill = MODULE_FILL.get(module.key, TITLE_FILL)
    marker.alignment = Alignment(horizontal="left", vertical="center")
    ws.merge_cells(
        start_row=marker_row, start_column=spec.COLUMN_FIELD,
        end_row=marker_row, end_column=spec.COLUMN_VALUE,
    )
    ws.row_dimensions[marker_row].height = 22

    row = marker_row + 1
    for col in module.columns:
        field_cell = ws.cell(row=row, column=spec.COLUMN_FIELD, value=col.label)
        field_cell.fill = FIELD_FILL
        field_cell.alignment = Alignment(horizontal="left", vertical="center")
        comment = _column_comment(col)
        if comment:
            field_cell.comment = Comment(comment, "molding-optima")

        value_cell = ws.cell(row=row, column=spec.COLUMN_VALUE)
        value_cell.alignment = Alignment(horizontal="left", vertical="center")
        if values is not None:
            value_cell.value = _export_value(col, values.get(col.key))
        row += 1

    return row


def _add_enum_validation(ws, module: spec.Module, value_start_row: int) -> None:
    """给块内的枚举字段挂 Excel 下拉（按预置行位置逐格绑定）。

    逐格绑定而非整列绑定：同一列 B 上不同字段的可选值不同。
    用户整块复制时 Excel 会连同数据验证一起复制，下拉不会丢。
    """
    for offset, col in enumerate(module.columns):
        if col.type != spec.ENUM:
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
        row = value_start_row + offset
        dv.add(f"{get_column_letter(spec.COLUMN_VALUE)}{row}")


def _setup_sheet(ws) -> None:
    """固定列宽 + 视图设置。"""
    ws.column_dimensions[get_column_letter(spec.COLUMN_FIELD)].width = FIELD_COLUMN_WIDTH
    ws.column_dimensions[get_column_letter(spec.COLUMN_VALUE)].width = VALUE_COLUMN_WIDTH


# ==================== 说明页 / 字典页 ====================

def _write_instruction_sheet(wb: Workbook) -> None:
    """「填写说明」页：结构说明 + 逐字段说明。"""
    ws = wb.create_sheet(spec.INSTRUCTION_SHEET_TITLE)
    ws.append(["结构", "说明"])
    for cell in ws[1]:
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL

    rows = [
        ("表格结构", "一张工作表 = 一个模具。A 列是字段名（请勿改动），B 列填写内容。"),
        ("模块块", "每个模块是一块，块首是标记行（如【模具基本信息】）。标记行与字段名请勿改动。"),
        (
            "层次路径",
            "【浇注系统 1】= 第 1 射；【型腔 1-1】= 第 1 射的第 1 个型腔；"
            "【浇口 1-1-1】= 第 1 射第 1 型腔的第 1 个浇口。",
        ),
        (
            "加更多射 / 型腔",
            "把【浇注系统 1】整块（含标记行与下面的字段行）复制一份，"
            "把标记改成【浇注系统 2】；型腔、浇口同理改成【型腔 2-1】、【浇口 2-1-1】。",
        ),
        ("枚举填写", "带下拉框的字段请从下拉里选（填中文）；也可在「枚举字典」页查 code↔中文对照。"),
        ("可选项留空", "不需要的模块（如冷却系统）整块留空即可，导入时自动跳过。"),
        ("导入粒度", "当前版本一次导入一个模具；一个文件里出现多个【模具基本信息】块会被拒绝。"),
    ]
    for key, text in rows:
        ws.append([key, text])

    ws.append([])
    ws.append(["模块", "字段名", "字段", "填写类型", "单位", "必填", "说明", "可选值"])
    for cell in ws[ws.max_row]:
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL

    for module in spec.MODULES:
        title_row = ws.max_row + 1
        ws.append([f"【{module.title}】{module.note}"] + [""] * 7)
        ws.cell(row=title_row, column=1).font = SECTION_FONT

        for col in module.columns:
            ws.append([
                module.title,
                col.label,
                col.key,
                _TYPE_LABEL.get(col.type, col.type),
                col.unit,
                "是" if col.required else "",
                col.help,
                "、".join(lab for _, lab in col.choices) if col.type == spec.ENUM else "",
            ])

    for idx, width in enumerate([16, 18, 26, 16, 8, 6, 46, 40], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.freeze_panes = "A2"


def _write_dict_sheet(wb: Workbook) -> None:
    """「枚举字典」页：code ↔ 中文对照（与宽表共用同一份枚举集合）。"""
    common.write_dict_sheet(wb, spec.DICT_SHEET_TITLE)


# ==================== 模板生成 ====================

def _template_blocks():
    """模板预置的块序列：一个模具的最小完整结构（1 射 1 型腔 1 浇口）。"""
    return [
        (spec.MODULE_BY_KEY["mold"], ()),
        (spec.MODULE_BY_KEY["cooling"], ()),
        (spec.MODULE_BY_KEY["ejection"], ()),
        (spec.MODULE_BY_KEY["gating"], (1,)),
        (spec.MODULE_BY_KEY["cavity"], (1, 1)),
        (spec.MODULE_BY_KEY["gate"], (1, 1, 1)),
    ]


def build_mold_template_bytes() -> bytes:
    """生成空白导入模板（1 张数据表 + 填写说明 + 枚举字典）。"""
    wb = Workbook()
    wb.remove(wb.active)

    ws = wb.create_sheet(spec.DATA_SHEET_TITLE)
    _setup_sheet(ws)

    row = 1
    for module, path in _template_blocks():
        row = _write_block(ws, module, path, values=None, start_row=row)
        _add_enum_validation(ws, module, value_start_row=row - len(module.columns))
        row += 1  # 块间留一行空行，便于阅读与复制

    _write_instruction_sheet(wb)
    _write_dict_sheet(wb)

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# ==================== 单模具导出 ====================

def _export_value(col: spec.Column, value):
    """模型值 → Excel 单元格值（枚举转中文、布尔转是/否、列表转逗号串）。"""
    return common.export_value(col, value)


def _has_any_value(data: dict, columns) -> bool:
    return any(data.get(col.key) not in (None, "") for col in columns)


def build_mold_export_bytes(mold_data: dict) -> bytes:
    """生成单模具详情导出（与导入模板同构，可改后回导）。

    块顺序：基本信息 → 冷却 → 顶出 → 第 1 射（其型腔、浇口）→ 第 2 射 ……
    """
    wb = Workbook()
    wb.remove(wb.active)

    ws = wb.create_sheet(spec.DATA_SHEET_TITLE)
    _setup_sheet(ws)

    def emit(module, path, values):
        nonlocal row
        row = _write_block(ws, module, path, values=values, start_row=row)
        _add_enum_validation(ws, module, value_start_row=row - len(module.columns))
        row += 1

    row = 1
    mold_module = spec.MODULE_BY_KEY["mold"]
    emit(mold_module, (), mold_data)

    cooling_module = spec.MODULE_BY_KEY["cooling"]
    cooling = mold_data.get("cooling_system") or {}
    if _has_any_value(cooling, spec.COOLING_COLUMNS):
        emit(cooling_module, (), cooling)

    ejection_module = spec.MODULE_BY_KEY["ejection"]
    ejection = mold_data.get("ejection_system") or {}
    if _has_any_value(ejection, spec.EJECTION_COLUMNS):
        emit(ejection_module, (), ejection)

    gating_module = spec.MODULE_BY_KEY["gating"]
    cavity_module = spec.MODULE_BY_KEY["cavity"]
    gate_module = spec.MODULE_BY_KEY["gate"]

    # 射 / 型腔 / 浇口是**结构**：库里存在的就照实导出，内容全空的空壳也导出。
    # 回导侧把「有标记行的块」一律当作存在 ⇒ 导出 → 回导结构分毫不差。
    # （冷却 / 顶出是数据不是结构 —— 整块留空就不建记录，也不导出）
    shot_index = 0
    for gating in mold_data.get("gating_systems") or []:
        shot_index += 1
        emit(gating_module, (shot_index,), gating)
        cavity_index = 0
        for cavity in gating.get("cavities") or []:
            cavity_index += 1
            emit(cavity_module, (shot_index, cavity_index), cavity)
            gate_index = 0
            for gate in cavity.get("gates") or []:
                gate_index += 1
                emit(gate_module, (shot_index, cavity_index, gate_index), gate)

    _write_instruction_sheet(wb)
    _write_dict_sheet(wb)

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# ==================== 导入解析与校验 ====================

# 模块 key -> 对应模型
MODULE_MODEL = {
    "mold": Mold,
    "cooling": CoolingSystem,
    "ejection": EjectionSystem,
    "gating": GatingSystem,
    "cavity": Cavity,
    "gate": Gate,
}

# 单次导入允许的最大模块块数（防御异常文件）
MAX_BLOCKS = 2000


def _err(block, row, col, value, message, mold_no=""):
    """构造一条错误记录。

    ``block`` 为模块块的定位标签（如「浇注系统 1」），``row`` 为 Excel 行号。
    """
    return common.make_error(block, row, col, value, message, mold_no)


def _block_label(module: spec.Module, path) -> str:
    """模块块的定位标签，如「浇注系统 1」。"""
    if path:
        return f"{module.title} {'-'.join(str(p) for p in path)}"
    return module.title


def _parse_cell(col: spec.Column, raw, model, block, row, errors, mold_no=""):
    """单元格原始值 → Python 值。返回 (value, ok)。"""
    return common.parse_cell(col, raw, model, errors, block, row, mold_no)


def _read_blocks(ws, errors):
    """扫描工作表 → 模块块列表。

    返回 ``[{"module", "path", "row", "fields"}]``，其中 ``fields`` 为
    ``{字段名: (行号, 原始值)}``。

    规则：
    - A 列是标记行 → 开始一个新块；
    - A 列是已知字段名 → 该行的值取 B 列；
    - A 列为空 → 跳过（块间空行、复制块时多出来的行）；
    - A 列非空且既不是标记也不是字段名 → 记错（多半是值填错列了）。
    """
    blocks = []
    current = None

    for row_idx in range(1, (ws.max_row or 0) + 1):
        raw_field = ws.cell(row=row_idx, column=spec.COLUMN_FIELD).value
        raw_value = ws.cell(row=row_idx, column=spec.COLUMN_VALUE).value
        field_text = "" if raw_field is None else str(raw_field).strip()
        if not field_text:
            continue

        marker = spec.parse_marker(field_text)
        if marker is not None:
            module, path = marker
            current = {"module": module, "path": path, "row": row_idx, "fields": {}}
            blocks.append(current)
            continue

        # 形如【xxx】但模块名不认识 → 标记写错了
        if field_text.startswith("【") or field_text.startswith("["):
            errors.append({
                "block": "", "row": row_idx, "column": "", "field": "", "value": field_text,
                "message": f"无法识别的模块标记「{field_text}」，请使用模板中的标记行", "mold_no": "",
            })
            current = None
            continue

        if current is None:
            errors.append({
                "block": "", "row": row_idx, "column": "", "field": "", "value": field_text,
                "message": f"第 {row_idx} 行出现在任何模块块之前，请检查是否缺少标记行", "mold_no": "",
            })
            continue

        column = spec.COLUMN_BY_MODULE_LABEL[current["module"].key].get(field_text)
        if column is None:
            errors.append({
                "block": _block_label(current["module"], current["path"]),
                "row": row_idx, "column": "", "field": "", "value": field_text,
                "message": f"「{field_text}」不是【{current['module'].title}】块里的字段，请检查是否填错位置",
                "mold_no": "",
            })
            continue

        if field_text in current["fields"]:
            errors.append({
                "block": _block_label(current["module"], current["path"]),
                "row": row_idx, "column": column.label, "field": column.key,
                "value": "" if raw_value is None else str(raw_value),
                "message": f"字段「{field_text}」重复填写", "mold_no": "",
            })
            continue

        current["fields"][field_text] = (row_idx, raw_value)

    return blocks


def _check_path(module: spec.Module, path, row, errors) -> bool:
    """校验层次路径：段数与模块层级一致、每段为正整数。"""
    if len(path) != module.depth:
        example = "-".join("1" for _ in range(module.depth))
        errors.append({
            "block": "", "row": row, "column": "", "field": "", "value": "",
            "message": (
                f"【{module.title}】的标记需要 {module.depth} 段层次路径，"
                f"应为【{module.title} {example}】"
            ),
            "mold_no": "",
        })
        return False
    if any(segment < 1 for segment in path):
        errors.append({
            "block": "", "row": row, "column": "", "field": "", "value": "",
            "message": f"【{module.title}】的层次路径序号必须从 1 开始", "mold_no": "",
        })
        return False
    return True


def _parse_block_values(module: spec.Module, path, block, errors, mold_no=""):
    """块 → (字段值 dict, 是否通过)。"""
    values = {}
    ok = True
    model = MODULE_MODEL[module.key]
    label = _block_label(module, path)
    for col in module.columns:
        row_idx, raw = block["fields"].get(col.label, (None, None))
        value, cell_ok = _parse_cell(col, raw, model, label, row_idx, errors, mold_no)
        values[col.key] = value
        ok = ok and cell_ok
    return values, ok


def parse_mold_workbook(data: bytes, company_id: int, mode: str = "create") -> tuple:
    """解析并校验上传的模具 Excel（块状结构）。

    Args:
        data: xlsx 文件字节
        company_id: 当前租户（编号唯一性按公司内判定）
        mode: ``"create"`` = 编号已存在即报错；
              ``"update"`` = 已存在则记为待覆盖更新（不报错），支撑「导出→改→导回」

    Returns:
        (records, errors) —— records 为待导入记录列表；errors 为错误明细列表。
        errors 非空时 records 不应被提交入库。
    """
    errors = []
    records = []

    try:
        wb = load_workbook(BytesIO(data), data_only=True)
    except Exception as exc:
        return [], [{
            "block": "", "row": 0, "column": "", "field": "", "value": "",
            "message": f"无法解析该文件，请确认是 .xlsx 格式（{type(exc).__name__}）",
            "mold_no": "",
        }]

    if spec.DATA_SHEET_TITLE not in wb.sheetnames:
        return [], [{
            "block": "", "row": 0, "column": "", "field": "", "value": "",
            "message": f"缺少工作表「{spec.DATA_SHEET_TITLE}」。请使用最新模板",
            "mold_no": "",
        }]

    ws = wb[spec.DATA_SHEET_TITLE]
    blocks = _read_blocks(ws, errors)
    if len(blocks) > MAX_BLOCKS:
        return [], [{
            "block": "", "row": 0, "column": "", "field": "", "value": "",
            "message": f"文件内容过多（{len(blocks)} 个模块块）", "mold_no": "",
        }]

    # ---------- 按模块归组 ----------
    by_key = {key: [] for key in MODULE_MODEL}
    for block in blocks:
        module = block["module"]
        if not _check_path(module, block["path"], block["row"], errors):
            continue
        by_key[module.key].append(block)

    # ---------- ① 模具基本信息（整表只允许一块） ----------
    mold_blocks = by_key["mold"]
    if not mold_blocks:
        errors.append({
            "block": "", "row": 0, "column": "", "field": "", "value": "",
            "message": "缺少【模具基本信息】块", "mold_no": "",
        })
        return [], errors
    if len(mold_blocks) > 1:
        errors.append({
            "block": "", "row": mold_blocks[1]["row"], "column": "", "field": "", "value": "",
            "message": "当前版本一次只支持导入一个模具，请勿在同一个文件中放多个【模具基本信息】块",
            "mold_no": "",
        })
        return [], errors

    mold_block = mold_blocks[0]
    mold_fields, mold_ok = _parse_block_values(
        spec.MODULE_BY_KEY["mold"], (), mold_block, errors,
    )

    mold_no = mold_fields.get("mold_no")
    if not mold_no:
        return [], errors

    record = {
        "mold_no": mold_no,
        "row": mold_block["row"],
        "fields": mold_fields,
        "valid": mold_ok,
        "exists": False,
        "mold_id": None,
        "gating_systems": [],
        "cooling_system": None,
        "ejection_system": None,
    }
    records.append(record)

    # ---------- 数据库侧校验：编号已存在 ----------
    existing = Mold.objects.filter(
        company_id=company_id, mold_no=mold_no,
    ).values_list("id", flat=True).first()
    if existing is not None:
        if mode == "update":
            record["exists"] = True
            record["mold_id"] = existing
        else:
            errors.append(_err(
                spec.MODULE_BY_KEY["mold"].title, mold_block["row"],
                spec.COLUMN_BY_MODULE_LABEL["mold"]["模具编号"], mold_no,
                f"模具编号 {mold_no} 已存在，请勿重复导入", mold_no,
            ))
            record["valid"] = False

    # ---------- ②③ 冷却 / 顶出（1:1，各至多一块） ----------
    for module_key, field_name in (("cooling", "cooling_system"), ("ejection", "ejection_system")):
        module = spec.MODULE_BY_KEY[module_key]
        module_blocks = by_key[module_key]
        if not module_blocks:
            continue
        if len(module_blocks) > 1:
            errors.append({
                "block": module.title, "row": module_blocks[1]["row"],
                "column": "", "field": "", "value": "",
                "message": f"【{module.title}】块只能有一块", "mold_no": mold_no,
            })
            record["valid"] = False
            continue

        block = module_blocks[0]
        values, ok = _parse_block_values(module, (), block, errors, mold_no)
        record["valid"] = record["valid"] and ok
        # 整块未填写 ⇒ 视为没有该系统
        if any(value not in (None, "") for value in values.values()):
            record[field_name] = values

    # ---------- ④ 浇注系统（1:N，按路径分组） ----------
    gating_module = spec.MODULE_BY_KEY["gating"]
    gating_groups = {}
    seen_gating_paths = set()
    for block in by_key["gating"]:
        path = block["path"]
        if path in seen_gating_paths:
            errors.append({
                "block": _block_label(gating_module, path), "row": block["row"],
                "column": "", "field": "", "value": "",
                "message": f"【{gating_module.title} {path[0]}】重复出现，请修改标记里的序号",
                "mold_no": mold_no,
            })
            record["valid"] = False
            continue
        seen_gating_paths.add(path)
        values, ok = _parse_block_values(gating_module, path, block, errors, mold_no)
        record["valid"] = record["valid"] and ok
        # 射是**结构**：有标记行 ⇒ 这一射存在，即使内容全空。
        # 一套模具的最小结构是 1 射 1 型腔 1 浇口（前端新建表单的初始结构），
        # 空壳也要保留，否则模板原样导入会得到「零浇注系统的模具」。
        gating_groups[path] = {
            "values": values,
            "cavities": [],
            "path": path,
        }

    # ---------- ⑤ 型腔（1:N，父射必须存在） ----------
    cavity_module = spec.MODULE_BY_KEY["cavity"]
    cavity_groups = {}
    seen_cavity_paths = set()
    for block in by_key["cavity"]:
        path = block["path"]
        parent_path = (path[0],)
        if path in seen_cavity_paths:
            errors.append({
                "block": _block_label(cavity_module, path), "row": block["row"],
                "column": "", "field": "", "value": "",
                "message": f"【{cavity_module.title} {path[0]}-{path[1]}】重复出现，请修改标记里的序号",
                "mold_no": mold_no,
            })
            record["valid"] = False
            continue
        seen_cavity_paths.add(path)
        values, ok = _parse_block_values(cavity_module, path, block, errors, mold_no)
        record["valid"] = record["valid"] and ok
        if parent_path not in gating_groups:
            # 父射块不存在 ⇒ 报错（标记行是显式的结构声明，父级必须齐备）
            errors.append({
                "block": _block_label(cavity_module, path), "row": block["row"],
                "column": "", "field": "", "value": "",
                "message": f"第 {path[0]} 射不存在，请先填写【{gating_module.title} {path[0]}】块",
                "mold_no": mold_no,
            })
            record["valid"] = False
            continue
        # 型腔也是**结构**：有标记行 ⇒ 存在，内容全空也保留（空壳）
        cavity_groups[path] = {"values": values, "gates": [], "path": path}
        gating_groups[parent_path]["cavities"].append(cavity_groups[path])

    # ---------- ⑥ 浇口（1:N，父型腔必须存在） ----------
    gate_module = spec.MODULE_BY_KEY["gate"]
    seen_gate_paths = set()
    for block in by_key["gate"]:
        path = block["path"]
        parent_path = (path[0], path[1])
        if path in seen_gate_paths:
            errors.append({
                "block": _block_label(gate_module, path), "row": block["row"],
                "column": "", "field": "", "value": "",
                "message": f"【{gate_module.title} {path[0]}-{path[1]}-{path[2]}】重复出现，请修改标记里的序号",
                "mold_no": mold_no,
            })
            record["valid"] = False
            continue
        seen_gate_paths.add(path)
        values, ok = _parse_block_values(gate_module, path, block, errors, mold_no)
        record["valid"] = record["valid"] and ok
        if parent_path not in cavity_groups:
            errors.append({
                "block": _block_label(gate_module, path), "row": block["row"],
                "column": "", "field": "", "value": "",
                "message": (
                    f"第 {path[0]} 射第 {path[1]} 型腔不存在，"
                    f"请先填写【{cavity_module.title} {path[0]}-{path[1]}】块"
                ),
                "mold_no": mold_no,
            })
            record["valid"] = False
            continue
        # 浇口也是**结构**：有标记行 ⇒ 存在，内容全空也保留（空壳）
        cavity_groups[parent_path]["gates"].append({"path": path, "values": values})

    # ---------- 组装嵌套结构（与 mold_service 期望的结构一致） ----------
    # 射 / 型腔 / 浇口都是**结构**：有标记行即存在，内容全空也保留（空壳）。
    record["gating_systems"] = [
        {
            **gating["values"],
            "cavities": [
                {
                    **cavity["values"],
                    "gates": [dict(gate["values"]) for gate in cavity["gates"]],
                }
                for cavity in gating["cavities"]
            ],
        }
        for gating in sorted(gating_groups.values(), key=lambda item: item["path"])
    ]

    return records, errors


# ==================== 错误清单 ====================

def build_error_workbook_bytes(errors: list, total_molds: int = 0, note: str = "") -> bytes:
    """生成错误清单 Excel（错误明细 + 导入摘要）。

    ``note`` 用于覆盖摘要页的修正提示（块状与宽表的表头提示不同）。
    """
    return common.build_error_workbook_bytes(errors, total_molds, note=note)


# ==================== 导入入库 ====================

def _drop_none(payload: dict) -> dict:
    """递归剔除值为 ``None`` 的键（保留空列表 / 空字典，它们有业务含义）。"""
    return base.drop_none(payload)

def import_molds(user, records: list) -> dict:
    """事务导入模具。

    - 新编号 → ``mold_service.create_mold``（新建，无项目时自动建草稿项目）
    - 已存在编号（``record["exists"]``）→ ``mold_service.update_mold_info``（覆盖更新）

    两者均走既有 service，保证唯一性校验、租户隔离与嵌套同步口径一致。

    **覆盖更新一律以文件为准**：文件里没填 / 整块留空的内容，库里也要清掉 ——
    顶层字段写 None、冷却 / 顶出整块留空视为「没有这个系统」、射 / 型腔 / 浇口
    按位置对齐（多删少补）。避免库里残留一份传入数据里并不存在的内容。

    **结构项例外**：射 / 型腔 / 浇口是模具的内在结构（最小结构 1 射 1 型腔 1 浇口），
    文件里有标记行就视为「有这一项」，即使内容全空也保留（空壳）；冷却 / 顶出
    是数据，整块留空即视为「没有」。

    新建时剔除未填写的字段（``None``），让模型自带的默认值生效
    （如 ``Cavity.cavity_count_per_shot`` 默认 1）—— 新建没有旧值，不存在
    「保留」的问题；射 / 型腔 / 浇口的空壳结构由 service 层兜底预置。
    """
    from django.db import transaction

    from masterdata.services import mold_service

    created = []
    updated = []
    with transaction.atomic():
        for record in records:
            kwargs = dict(record["fields"])
            kwargs["gating_systems"] = record.get("gating_systems") or []
            # 冷却 / 顶出：以传入为准 —— 整块留空就等于「没有这个系统」，
            # 库里已有的旧记录必须清掉，不能因为「文件里没提到」而保留
            kwargs["cooling_system"] = record.get("cooling_system")
            kwargs["ejection_system"] = record.get("ejection_system")

            if record.get("exists") and record.get("mold_id"):
                mold_service.update_mold_info(
                    company_id=user.company_id,
                    mold_id=record["mold_id"],
                    **kwargs,
                )
                updated.append(record["mold_no"])
            else:
                mold_service.create_mold(user=user, **_drop_none(kwargs))
                created.append(record["mold_no"])

    return {
        "count": len(created) + len(updated),
        "mold_nos": created + updated,
        "created": created,
        "updated": updated,
    }
