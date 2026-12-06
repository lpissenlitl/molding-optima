# -*- coding: utf-8 -*-
"""Excel 导入 / 导出的**业务无关**底层能力。

主数据各实体（模具 / 材料 / 注塑机 / 项目 …）的 Excel 导入导出都共用这里，
业务差异只体现在「有哪些字段、字段属于哪个列组」上。

本模块提供：

- 单元格类型常量与 ``Column`` 字段定义；
- 枚举 code ↔ 中文标签双向映射（Excel 填中文，库里存 code）；
- 从 Django 模型反射字段约束（最大长度、整数下限），避免结构规范与模型漂移；
- 单元格原始值 → Python 值的类型解析与校验；
- 模型值 → 单元格值的导出转换；
- 错误条目构造与错误清单 Excel 生成。

上层结构规范（列组怎么排、表头怎么写）是业务侧的职责，见
``batch_excel_engine``（宽表）与各实体的 spec 模块。
"""
import re
from dataclasses import dataclass
from datetime import date, datetime

from django.db import models
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


# ==================== 单元格类型 ====================

TEXT = "text"            # 文本
NUMBER = "number"        # 浮点数
INT = "int"              # 整数
BOOL = "bool"            # 布尔（填 是 / 否）
ENUM = "enum"            # 枚举（填中文标签，存 code）
JSON_LIST = "json_list"  # 字符串列表（用逗号分隔）
DATE = "date"            # 日期（YYYY-MM-DD）
IP = "ip"                # IPv4 地址

# 布尔列的可填写值
BOOL_TRUE_VALUES = ("是", "true", "TRUE", "True", "1", "Y", "y", "有", "需要")
BOOL_FALSE_VALUES = ("否", "false", "FALSE", "False", "0", "N", "n", "无", "不需要")

# 字符串列表列的分隔符
JSON_LIST_SEPARATOR = ","

# IPv4 地址格式（与 ``InjectionMoldingMachineSchema.validate_ip`` 口径一致）
IPV4_PATTERN = re.compile(
    r"^((25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.){3}(25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)$"
)

# 可接受的日期书写格式（Excel 单元格读出来是 datetime，走第一个分支）
DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d")


# ==================== 列定义 ====================

@dataclass(frozen=True)
class Column:
    """一列的 Excel 语义定义。

    块状结构里「块内一行 = 一个字段」，宽表里「一列 = 一个字段」，
    两种结构共用同一份字段定义 —— 类型、枚举、单位、必填都一样。
    """

    key: str                 # 模型字段名
    label: str               # Excel 中显示的字段名
    type: str = TEXT         # 单元格类型
    choices: tuple = ()      # ((code, 中文标签), ...)，仅 ENUM 类型使用
    unit: str = ""           # 单位，如 "mm"
    help: str = ""           # 填写说明 / 领域知识
    required: bool = False   # 是否必填
    aliases: tuple = ()      # 额外的可接受写法（(中文别名, code), ...），仅 ENUM 使用


# 类型 → 中文名（填写说明页用）
TYPE_LABELS = {
    TEXT: "文本",
    NUMBER: "数值",
    INT: "整数",
    BOOL: "是/否",
    ENUM: "下拉选择",
    JSON_LIST: "文本（逗号分隔）",
    DATE: "日期",
    IP: "IP地址",
}


# ==================== 枚举映射 ====================

def label_to_code(choices, label, aliases=()):
    """中文标签 → code；同时容忍直接填 code。识别不出返回 None。

    ``aliases`` 是额外的可接受写法（``(中文别名, code)``）—— 用于同一 code 在
    不同界面叫法不一致的情况（如模型写「球形」、前端下拉写「颗粒状」）。
    别名只用于**输入**，不进下拉、不进字典页，导出仍按 ``choices`` 的规范标签。
    """
    if label is None:
        return None
    text = str(label).strip()
    if not text:
        return None
    for code, lab in choices:
        if lab == text or code == text:
            return code
    for alias, code in aliases:
        if alias == text or code == text:
            return code
    return None


def code_to_label(choices, code):
    """code → 中文标签；未登记的 code 原样返回。"""
    if code is None or code == "":
        return ""
    for c, lab in choices:
        if c == code:
            return lab
    return str(code)


# ==================== 模型反射 ====================

def model_field(model, key):
    """模型上的字段对象；不存在返回 None。"""
    try:
        return model._meta.get_field(key)
    except Exception:
        return None


def model_max_length(model, key):
    """CharField 的 max_length；非字符字段返回 None。"""
    field = model_field(model, key)
    if isinstance(field, models.CharField):
        return field.max_length
    return None


def model_choices(model, key):
    """字段的枚举选项（``((code, 中文标签), ...)``）；非枚举字段返回空元组。

    列定义直接取自模型，避免「结构规范」与「模型定义」两处漂移。
    """
    field = model_field(model, key)
    if field is None:
        return ()
    return tuple(field.choices or ())


def model_min_value(model, key):
    """PositiveIntegerField 的下限 0；其余返回 None。"""
    field = model_field(model, key)
    if isinstance(field, (models.PositiveIntegerField, models.PositiveSmallIntegerField)):
        return 0
    return None


# ==================== 错误条目 ====================

def make_error(location, row, col, value, message, record_key=""):
    """构造一条错误记录（块状 / 宽表 / 各实体统一结构）。

    ``location`` 为定位标签（块状：模块块名；宽表：列组名）。
    ``row`` 为 Excel 行号（0 表示不指向具体行）。
    ``record_key`` 为该行所属主记录的标识（模具编号 / 材料缩写-牌号 …）。
    """
    return {
        "block": location,
        "row": row,
        "column": col.label if col else "",
        "field": col.key if col else "",
        "value": "" if value is None else str(value),
        "message": message,
        "record_key": record_key,
    }


# ==================== 单元格取值 ====================

def parse_cell(col: Column, raw, model, errors, location, row, record_key="",
               error_builder=None):
    """单元格原始值 → Python 值。返回 ``(value, ok)``。

    ``location`` 是错误定位标签（块状为模块块名，宽表为列组名）。
    ``errors`` 会被就地追加错误条目。
    ``error_builder``：错误条目构造函数，默认 ``make_error``；业务侧可传入
    自己的包装（如模具版把 ``record_key`` 改名为 ``mold_no``）。
    """
    build = error_builder or make_error

    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if col.required:
            errors.append(build(location, row, col, raw, "必填项不能为空", record_key))
            return None, False
        return None, True

    text = raw.strip() if isinstance(raw, str) else raw

    if col.type == TEXT:
        max_len = model_max_length(model, col.key)
        if max_len and len(str(text)) > max_len:
            errors.append(
                build(location, row, col, raw, f"长度超出上限（最多 {max_len} 字）", record_key)
            )
            return None, False
        return str(text), True

    if col.type == NUMBER:
        try:
            return float(text), True
        except (TypeError, ValueError):
            errors.append(build(location, row, col, raw, "必须是数字", record_key))
            return None, False

    if col.type == INT:
        try:
            number = float(text)
        except (TypeError, ValueError):
            errors.append(build(location, row, col, raw, "必须是整数", record_key))
            return None, False
        if number != int(number):
            errors.append(build(location, row, col, raw, "必须是整数", record_key))
            return None, False
        value = int(number)
        min_value = model_min_value(model, col.key)
        if min_value is not None and value < min_value:
            errors.append(build(location, row, col, raw, f"不能小于 {min_value}", record_key))
            return None, False
        return value, True

    if col.type == BOOL:
        token = str(text).strip()
        if token in BOOL_TRUE_VALUES:
            return True, True
        if token in BOOL_FALSE_VALUES:
            return False, True
        errors.append(build(location, row, col, raw, "请填写「是」或「否」", record_key))
        return None, False

    if col.type == ENUM:
        code = label_to_code(col.choices, text, col.aliases)
        if code is None:
            allowed = "、".join(lab for _, lab in col.choices)
            errors.append(
                build(location, row, col, raw, f"取值不在可选范围内（可选：{allowed}）", record_key)
            )
            return None, False
        return code, True

    if col.type == JSON_LIST:
        items = [p.strip() for p in str(text).split(JSON_LIST_SEPARATOR) if p.strip()]
        return items, True

    if col.type == DATE:
        # Excel 单元格读出来是 datetime / date；文本则按常见书写格式解析
        if isinstance(text, datetime):
            return text.date(), True
        if isinstance(text, date):
            return text, True
        text_str = str(text).strip()
        for fmt in DATE_FORMATS:
            try:
                return datetime.strptime(text_str, fmt).date(), True
            except ValueError:
                continue
        errors.append(build(location, row, col, raw, "日期格式应为 YYYY-MM-DD", record_key))
        return None, False

    if col.type == IP:
        text_str = str(text).strip()
        if IPV4_PATTERN.match(text_str):
            return text_str, True
        errors.append(
            build(location, row, col, raw, "请填写有效的 IPv4 地址（如 192.168.1.100）", record_key)
        )
        return None, False

    return text, True


def export_value(col: Column, value):
    """模型值 → Excel 单元格值（枚举转中文、布尔转是/否、列表转逗号串）。"""
    if value is None or value == "":
        return ""
    if col.type == ENUM:
        return code_to_label(col.choices, value)
    if col.type == BOOL:
        return "是" if value else "否"
    if col.type == JSON_LIST:
        if isinstance(value, (list, tuple)):
            return JSON_LIST_SEPARATOR.join(str(v) for v in value)
        return str(value)
    if col.type == DATE:
        if isinstance(value, datetime):
            return value.date()
        return value
    if col.type == IP:
        return str(value)
    return value


def pick_values(data: dict, columns) -> dict:
    """按列定义挑出模型值（只取 columns 覆盖到的字段，空值剔除）。"""
    picked = {}
    for col in columns:
        value = data.get(col.key)
        if value is None or value == "":
            continue
        picked[col.key] = value
    return picked


def has_value(values: dict) -> bool:
    """一组字段值里是否有任何非空值。"""
    return any(value not in (None, "") for value in values.values())


def drop_none(payload: dict) -> dict:
    """递归剔除值为 ``None`` 的键（保留空列表 / 空字典，它们有业务含义）。

    用于「新建」场景：未填写的字段不落库，让模型自带的默认值生效
    （如 ``PolymerRheology.model_type`` 默认 ``cross_wlf``）。
    与「以传入为准」的更新场景相反 —— 更新时 ``None`` 要保留，表达「清空」。
    """
    result = {}
    for key, value in payload.items():
        if value is None:
            continue
        if isinstance(value, dict):
            result[key] = drop_none(value)
        elif isinstance(value, list):
            result[key] = [
                drop_none(item) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            result[key] = value
    return result


# ==================== 枚举字典页 ====================

def write_dict_sheet(wb, sheet_title: str, sections) -> None:
    """「枚举字典」页：code ↔ 中文对照（导入同时接受 code 与中文）。

    ``sections`` 为 ``[(区块标题, 列序列), ...]`` —— 各实体的枚举集合都从
    列定义推导，字典页因此与模板、导出共用同一份数据，不会漂移。
    """
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="4F81BD", end_color="4F81BD", fill_type="solid")

    ws = wb.create_sheet(sheet_title)
    ws.append(["模块.字段名", "代码值(code)", "显示值(中文)"])
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for title, columns in sections:
        for col in columns:
            if col.type != ENUM:
                continue
            for code, label in col.choices:
                ws.append([f"{title}.{col.label}", code, label])

    for index, width in enumerate([32, 26, 26], start=1):
        ws.column_dimensions[get_column_letter(index)].width = width
    ws.freeze_panes = "A2"


# ==================== 错误清单 ====================

def build_error_workbook_bytes(
    errors: list,
    total: int = 0,
    note: str = "",
    entity_label: str = "记录",
    key_field: str = "record_key",
    location_label: str = "位置",
) -> bytes:
    """生成错误清单 Excel（错误明细 + 导入摘要）。

    Args:
        errors: 错误条目列表
        total: 待导入记录数
        note: 摘要页的修正提示
        entity_label: 实体中文名（摘要页用，如「模具」「材料」）
        key_field: 错误条目里承载主记录标识的字段名
        location_label: 明细页第一列的表头（如「位置(列组)」）
    """
    from io import BytesIO

    from openpyxl import Workbook

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="4F81BD", end_color="4F81BD", fill_type="solid")

    wb = Workbook()

    ws = wb.active
    ws.title = "错误明细"
    ws.append([location_label, "行号", "字段", "原值", "错误原因"])
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for item in errors:
        ws.append([
            item.get("block", ""),
            item.get("row", 0),
            item.get("column", ""),
            item.get("value", ""),
            item.get("message", ""),
        ])

    for idx, width in enumerate([22, 8, 22, 24, 70], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.freeze_panes = "A2"

    summary = wb.create_sheet("导入摘要")
    summary.append(["检查项", "数值"])
    for cell in summary[1]:
        cell.font = header_font
        cell.fill = header_fill
    summary.append([f"待导入{entity_label}数", total])
    summary.append(["错误条数", len(errors)])
    summary.append([f"涉及{entity_label}数", len({e.get(key_field) for e in errors if e.get(key_field)})])
    summary.append(["说明", note or "请按「错误明细」修正后在原文件上重新上传"])
    summary.column_dimensions["A"].width = 18
    summary.column_dimensions["B"].width = 60

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
