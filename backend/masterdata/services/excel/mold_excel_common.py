# -*- coding: utf-8 -*-
"""模具 Excel 导入 / 导出共用底层工具。

底层的「怎么读、怎么写、怎么报错」统一在 ``excel_base``（各实体共用），
本模块只做模具侧的两处适配：

- 错误条目的业务标识字段沿用 ``mold_no``（前端错误表格与既有测试按这个字段读）；
- 枚举字典页的内容取自模具的模块列定义（块状与宽表两套格式同源）。
"""
from masterdata.services.excel import excel_base as base
from masterdata.services.excel import mold_excel_spec as spec


# ==================== 枚举映射 ====================

label_to_code = base.label_to_code
code_to_label = base.code_to_label


# ==================== 模型反射 ====================

model_field = base.model_field
model_max_length = base.model_max_length
model_min_value = base.model_min_value


# ==================== 错误条目 ====================

def make_error(location, row, col, value, message, mold_no=""):
    """构造一条错误记录（模具版：业务标识字段名为 ``mold_no``）。

    ``location`` 为定位标签（块状：模块块名；宽表：列组名）。
    ``row`` 为 Excel 行号（0 表示不指向具体行）。
    """
    error = base.make_error(location, row, col, value, message, mold_no)
    error["mold_no"] = error.pop("record_key")
    return error


# ==================== 单元格取值 ====================

def parse_cell(col, raw, model, errors, location, row, mold_no=""):
    """单元格原始值 → Python 值。返回 ``(value, ok)``。

    ``errors`` 会被就地追加错误条目。
    """
    return base.parse_cell(
        col, raw, model, errors, location, row, mold_no, error_builder=make_error,
    )


export_value = base.export_value


# ==================== 错误清单 ====================

def build_error_workbook_bytes(errors: list, total_molds: int = 0, note: str = "") -> bytes:
    """生成错误清单 Excel（错误明细 + 导入摘要）。

    ``note`` 用于覆盖摘要页的修正提示（块状与宽表的表头提示不同）。
    """
    return base.build_error_workbook_bytes(
        errors,
        total=total_molds,
        note=note,
        entity_label="模具",
        key_field="mold_no",
        location_label="位置(模块块)",
    )


# ==================== 枚举字典页 ====================

def write_dict_sheet(wb, sheet_title: str) -> None:
    """「枚举字典」页：code ↔ 中文对照（导入同时接受 code 与中文）。

    块状与宽表两套格式的枚举集合同源（都来自 ``mold_excel_spec`` 的列定义），
    所以字典页共用一份。
    """
    sections = [(module.title, module.columns) for module in spec.MODULES]
    base.write_dict_sheet(wb, sheet_title, sections)
