# -*- coding: utf-8 -*-
"""批量材料 Excel 模板 / 导出 / 导入服务（宽表）。

结构规范见 ``polymer_excel_spec``，通用引擎见 ``batch_excel_engine``。
引擎负责「列分组 + 行分层」这两条规则的通用实现，本模块只保留材料特有的三件事：

1. 记录 ↔ 列组树 的互转（材料详情 ↔「材料 + 四个参数组」）；
2. 唯一键校验（缩写 + 牌号：公司内唯一；文件内也不能重复）；
3. 入库（复用 ``polymer_service``，保证唯一性校验与「以传入为准」的同步口径一致）。

**以传入为准**：Excel 就是一份完整快照。覆盖更新时，文件里没填的字段与
整组留空的参数组都会被清掉，库里不会残留「文件里并不存在的内容」。
"""
from masterdata.models import Polymer
from masterdata.services.excel import batch_excel_engine as engine
from masterdata.services.excel import excel_base as base
from masterdata.services.excel import polymer_excel_spec as spec


# 宽表的修正提示（表头是普通数据行，不能改名 / 删列）
ERROR_WORKBOOK_NOTE = "请按「错误明细」修正后在原文件上重新上传；表头行与列请勿改动"


# ==================== 错误条目 ====================

def make_error(location, row, col, value, message, material_key=""):
    """构造一条错误记录（宽表口径：定位标签 = 列组名）。"""
    error = base.make_error(location, row, col, value, message, material_key)
    error["material_key"] = error.pop("record_key")
    return error


# ==================== 记录 → 列组树 ====================

def _polymer_tree(polymer_data: dict) -> dict:
    """一条材料的详情数据 → 列组树（通用引擎的输入形态）。

    与宽表解析规则严格镜像：材料组是根组，四个参数组与它 1:1，
    都落在材料所在行的同一行。
    """
    groups = spec.GROUP_BY_KEY

    children = {}
    for key in spec.PROPERTY_GROUP_KEYS:
        values = base.pick_values(polymer_data.get(key) or {}, groups[key].columns)
        children[key] = [engine.make_instance(values)] if values else []

    return engine.make_instance(
        base.pick_values(polymer_data, groups["polymer"].columns),
        children,
    )


# ==================== 模板生成 ====================

def build_template_bytes() -> bytes:
    """生成空白导入模板（1 张宽表 + 填写说明 + 枚举字典）。"""
    return engine.build_template_bytes(spec.SCHEMA)


# ==================== 批量导出 ====================

def build_export_bytes(polymers_data: list) -> bytes:
    """生成批量导出（多条材料 → 一张宽表，与模板同构，可改后回导）。

    Args:
        polymers_data: 多条材料的详情数据（``polymer_service.get_polymer_info`` 的返回结构）
    """
    return engine.build_export_bytes(spec.SCHEMA, [_polymer_tree(item) for item in polymers_data])


# ==================== 导入解析与校验 ====================

def _single_payload(instances) -> dict:
    """1:1 子组 → 一个 dict（该组整组留空则 None，表示「没有这组参数」）。"""
    if not instances:
        return None
    return instances[0]["values"]


def _to_polymer_record(tree: dict) -> dict:
    """列组树 → 材料入库需要的记录结构。

    ``fields`` 是**完整**的字段字典（含 None）—— 更新时未填的列要清空。
    """
    children = tree["children"]
    record = {
        "row": tree["row"],
        "fields": tree["values"],
        "valid": tree["valid"],
        "exists": False,
        "polymer_id": None,
    }
    for key in spec.PROPERTY_GROUP_KEYS:
        record[key] = _single_payload(children.get(key))
    return record


def _polymer_key(fields: dict) -> tuple:
    """材料的唯一键：缩写 + 牌号（空值归一化成空串）。"""
    abbreviation = str(fields.get("abbreviation") or "").strip()
    grade = str(fields.get("grade") or "").strip()
    return abbreviation, grade


def _check_unique_keys(records: list, company_id: int, mode: str, errors: list) -> None:
    """唯一键校验：缩写 + 牌号在公司内唯一。

    - 文件内不能重复；
    - 库内已存在时按导入模式处理：
      ``create`` ⇒ 报错；``update`` ⇒ 记为待覆盖更新，支撑「导出→改→导回」。
    """
    abbreviation_column = spec.HEADER_TO_COLUMN["材料-缩写"].column
    seen = {}

    for record in records:
        abbreviation, grade = _polymer_key(record["fields"])
        if not abbreviation and not grade:
            continue  # 标识缺失（引擎已报错），不参与重复判定

        key = (abbreviation, grade)
        material_key = f"{abbreviation} / {grade}"

        if key in seen:
            errors.append(make_error(
                spec.GROUP_BY_KEY["polymer"].title,
                record["row"],
                abbreviation_column,
                material_key,
                f"缩写 {abbreviation} + 牌号 {grade} 在文件里重复出现（第 {seen[key]} 行已用过）",
                material_key,
            ))
            record["valid"] = False
            continue
        seen[key] = record["row"]

        existing = Polymer.objects.filter(
            company_id=company_id,
            abbreviation=abbreviation,
            grade=grade,
        ).values_list("id", flat=True).first()
        if existing is None:
            continue

        if mode == "update":
            record["exists"] = True
            record["polymer_id"] = existing
        else:
            errors.append(make_error(
                spec.GROUP_BY_KEY["polymer"].title,
                record["row"],
                abbreviation_column,
                material_key,
                f"缩写 {abbreviation} + 牌号 {grade} 已存在，请勿重复导入",
                material_key,
            ))
            record["valid"] = False


def parse_workbook(data: bytes, company_id: int, mode: str = "create") -> tuple:
    """解析并校验上传的材料 Excel（宽表结构）。

    Args:
        data: xlsx 文件字节
        company_id: 当前租户（唯一键按公司内判定）
        mode: ``"create"`` = 唯一键已存在即报错；
              ``"update"`` = 已存在则记为待覆盖更新（不报错），支撑「导出→改→导回」

    Returns:
        (records, errors) —— records 为待导入记录列表；errors 为错误明细列表。
        errors 非空时 records 不应被提交入库。
    """
    trees, errors = engine.parse_workbook(spec.SCHEMA, data)
    records = [_to_polymer_record(tree) for tree in trees]
    _check_unique_keys(records, company_id, mode, errors)
    return records, errors


# ==================== 导入入库 ====================

def import_polymers(user, records: list) -> dict:
    """事务导入材料。

    - 新键 → ``polymer_service.create_polymer``（新建）
    - 已存在键（``record["exists"]``）→ ``polymer_service.update_polymer_info``（覆盖更新）

    两者均走既有 service，保证唯一性校验、租户隔离与参数同步口径一致。

    **新建**：剔除未填写的字段（``None``），让模型自带的默认值生效
    （如 ``PolymerRheology.model_type`` 默认 ``cross_wlf``）。

    **覆盖更新一律以文件为准**：文件里没填 / 整组留空的内容，库里也要清掉 ——
    顶层字段写 None、四个参数组整组留空视为「没有这组参数」。
    """
    from django.db import transaction

    from masterdata.services import polymer_service

    created = []
    updated = []

    with transaction.atomic():
        for record in records:
            kwargs = dict(record["fields"])
            # 参数组：以传入为准 —— 整组留空就等于「没有这组参数」，
            # 库里已有的旧记录必须清掉，不能因为「文件里没提到」而保留
            for key in spec.PROPERTY_GROUP_KEYS:
                payload = record.get(key)
                kwargs[key] = dict(payload) if payload else {}

            material_key = " / ".join(part for part in _polymer_key(record["fields"]) if part)

            if record.get("exists") and record.get("polymer_id"):
                polymer_service.update_polymer_info(
                    company_id=user.company_id,
                    polymer_id=record["polymer_id"],
                    **kwargs,
                )
                updated.append(material_key)
            else:
                polymer_service.create_polymer(
                    company_id=user.company_id,
                    organization_id=user.organization_id,
                    **base.drop_none(kwargs),
                )
                created.append(material_key)

    return {
        "count": len(created) + len(updated),
        "material_keys": created + updated,
        "created": created,
        "updated": updated,
    }


# ==================== 错误清单 ====================

def build_error_workbook_bytes(errors: list, total_polymers: int = 0) -> bytes:
    """生成错误清单 Excel（错误明细 + 导入摘要）。"""
    return base.build_error_workbook_bytes(
        errors,
        total=total_polymers,
        note=ERROR_WORKBOOK_NOTE,
        entity_label="材料",
        key_field="material_key",
        location_label="位置(列组)",
    )
