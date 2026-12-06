# -*- coding: utf-8 -*-
"""批量填充物 Excel 模板 / 导出 / 导入服务（宽表）。

结构规范见 ``filler_excel_spec``，通用引擎见 ``batch_excel_engine``，
唯一键校验见 ``unique_key``。引擎负责「列分组 + 行分层」这两条规则的通用实现，
本模块只保留填充物特有的三件事：

1. 记录 ↔ 列组树 的互转（填充物详情 ↔「填充物基本信息」）；
2. 唯一键校验（名称：公司内唯一；文件内也不能重复）；
3. 入库（复用 ``filler_service``，保证唯一性校验与租户隔离口径一致）。

**以传入为准**：Excel 就是一份完整快照。覆盖更新时，文件里没填的字段会被清空，
库里不会残留「文件里并不存在的内容」。
"""
from masterdata.models import Filler
from masterdata.services.excel import batch_excel_engine as engine
from masterdata.services.excel import excel_base as base
from masterdata.services.excel import filler_excel_spec as spec
from masterdata.services.excel import unique_key


# 宽表的修正提示（表头是普通数据行，不能改名 / 删列）
ERROR_WORKBOOK_NOTE = "请按「错误明细」修正后在原文件上重新上传；表头行与列请勿改动"


# ==================== 错误条目 ====================

def make_error(location, row, col, value, message, filler_name=""):
    """构造一条错误记录（宽表口径：定位标签 = 列组名）。"""
    error = base.make_error(location, row, col, value, message, filler_name)
    error["filler_name"] = error.pop("record_key")
    return error


# ==================== 记录 → 列组树 ====================

def _filler_tree(filler_data: dict) -> dict:
    """一条填充物的详情数据 → 列组树（通用引擎的输入形态）。

    填充物是扁平实体，只有一个列组，所以树就是「一组字段值」。
    """
    return engine.make_instance(
        base.pick_values(filler_data, spec.GROUP_BY_KEY["filler"].columns)
    )


# ==================== 模板生成 ====================

def build_template_bytes() -> bytes:
    """生成空白导入模板（1 张宽表 + 填写说明 + 枚举字典）。"""
    return engine.build_template_bytes(spec.SCHEMA)


# ==================== 批量导出 ====================

def build_export_bytes(fillers_data: list) -> bytes:
    """生成批量导出（多条填充物 → 一张宽表，与模板同构，可改后回导）。

    Args:
        fillers_data: 多条填充物的详情数据（``filler_service.get_filler_info`` 的返回结构）
    """
    return engine.build_export_bytes(spec.SCHEMA, [_filler_tree(item) for item in fillers_data])


# ==================== 导入解析与校验 ====================

def _to_filler_record(tree: dict) -> dict:
    """列组树 → 填充物入库需要的记录结构。

    ``fields`` 是**完整**的字段字典（含 None）—— 更新时未填的列要清空。
    """
    return {
        "row": tree["row"],
        "fields": tree["values"],
        "valid": tree["valid"],
        "exists": False,
        "filler_id": None,
        "name": str(tree["values"].get("name") or "").strip(),
    }


def _check_unique_keys(records: list, company_id: int, mode: str, errors: list) -> None:
    """唯一键校验：填充物名称在公司内唯一（通用实现见 ``unique_key``）。"""
    unique_key.check_unique_keys(
        records,
        company_id,
        mode,
        errors,
        model=Filler,
        key_fields=("name",),
        key_label="填充物名称",
        key_column=spec.HEADER_TO_COLUMN["填充物-名称"].column,
        location_title=spec.GROUP_BY_KEY["filler"].title,
        id_field="filler_id",
        error_builder=make_error,
    )


def parse_workbook(data: bytes, company_id: int, mode: str = "create") -> tuple:
    """解析并校验上传的填充物 Excel（宽表结构）。

    Args:
        data: xlsx 文件字节
        company_id: 当前租户（唯一键按公司内判定）
        mode: ``"create"`` = 名称已存在即报错；
              ``"update"`` = 已存在则记为待覆盖更新（不报错），支撑「导出→改→导回」

    Returns:
        (records, errors) —— records 为待导入记录列表；errors 为错误明细列表。
        errors 非空时 records 不应被提交入库。
    """
    trees, errors = engine.parse_workbook(spec.SCHEMA, data)
    records = [_to_filler_record(tree) for tree in trees]
    _check_unique_keys(records, company_id, mode, errors)
    return records, errors


# ==================== 导入入库 ====================

def import_fillers(user, records: list) -> dict:
    """事务导入填充物。

    - 新键 → ``filler_service.create_filler``（新建）
    - 已存在键（``record["exists"]``）→ ``filler_service.update_filler_info``（覆盖更新）

    两者均走既有 service，保证唯一性校验与租户隔离口径一致。

    **新建**：剔除未填写的字段（``None``），让模型自带的默认值生效。
    **覆盖更新一律以文件为准**：文件里没填的字段，库里也要清掉。
    """
    from django.db import transaction

    from masterdata.services import filler_service

    created = []
    updated = []

    with transaction.atomic():
        for record in records:
            kwargs = dict(record["fields"])
            name = record["name"]

            if record.get("exists") and record.get("filler_id"):
                filler_service.update_filler_info(
                    company_id=user.company_id,
                    filler_id=record["filler_id"],
                    **kwargs,
                )
                updated.append(name)
            else:
                filler_service.create_filler(
                    company_id=user.company_id,
                    organization_id=user.organization_id,
                    **base.drop_none(kwargs),
                )
                created.append(name)

    return {
        "count": len(created) + len(updated),
        "filler_names": created + updated,
        "created": created,
        "updated": updated,
    }


# ==================== 错误清单 ====================

def build_error_workbook_bytes(errors: list, total_fillers: int = 0) -> bytes:
    """生成错误清单 Excel（错误明细 + 导入摘要）。"""
    return base.build_error_workbook_bytes(
        errors,
        total=total_fillers,
        note=ERROR_WORKBOOK_NOTE,
        entity_label="填充物",
        key_field="filler_name",
        location_label="位置(列组)",
    )
