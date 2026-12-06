# -*- coding: utf-8 -*-
"""批量注塑机 Excel 模板 / 导出 / 导入服务（宽表）。

结构规范见 ``injection_excel_spec``，通用引擎见 ``batch_excel_engine``，
唯一键校验见 ``unique_key``。引擎负责「列分组 + 行分层」这两条规则的通用实现，
本模块只保留注塑机特有的三件事：

1. 记录 ↔ 列组树 的互转（注塑机详情 ↔「机台 + 射台」）；
2. 唯一键校验（设备编号：公司内唯一；文件内也不能重复）；
3. 入库（复用 ``injection_service``，保证唯一性校验与射台同步口径一致）。

**以传入为准**：Excel 就是一份完整快照。覆盖更新时，文件里没填的字段会被清空；
某台机台没有射台行时，该机台原有的射台也会被清掉。

**新建时的最小结构**：射台是注塑机的内在结构，新建必须至少有一个射台（与模具
「新建必带最小浇注结构」同一条原则）。射台身份 = 射台编号（必填），建不出空壳，
所以缺射台时报错而不是兜底建一个空射台。
"""
from masterdata.models import InjectionMoldingMachine
from masterdata.services.excel import batch_excel_engine as engine
from masterdata.services.excel import excel_base as base
from masterdata.services.excel import injection_excel_spec as spec
from masterdata.services.excel import unique_key


# 宽表的修正提示（表头是普通数据行，不能改名 / 删列）
ERROR_WORKBOOK_NOTE = "请按「错误明细」修正后在原文件上重新上传；表头行与列请勿改动"


# ==================== 错误条目 ====================

def make_error(location, row, col, value, message, device_no=""):
    """构造一条错误记录（宽表口径：定位标签 = 列组名）。"""
    error = base.make_error(location, row, col, value, message, device_no)
    error["device_no"] = error.pop("record_key")
    return error


# ==================== 记录 → 列组树 ====================

def _machine_tree(machine_data: dict) -> dict:
    """一台注塑机的详情数据 → 列组树（通用引擎的输入形态）。

    与宽表解析规则严格镜像：机台是根组，射台是机台的 1:N 子组，
    一个射台占一行。
    """
    groups = spec.GROUP_BY_KEY

    units = [
        engine.make_instance(base.pick_values(unit, groups["injection_unit"].columns))
        for unit in machine_data.get("injection_units") or []
    ]

    return engine.make_instance(
        base.pick_values(machine_data, groups["machine"].columns),
        {"injection_unit": units},
    )


# ==================== 模板生成 ====================

def build_template_bytes() -> bytes:
    """生成空白导入模板（1 张宽表 + 填写说明 + 枚举字典）。"""
    return engine.build_template_bytes(spec.SCHEMA)


# ==================== 批量导出 ====================

def build_export_bytes(machines_data: list) -> bytes:
    """生成批量导出（多台注塑机 → 一张宽表，与模板同构，可改后回导）。

    Args:
        machines_data: 多台注塑机的详情数据
            （``injection_service.get_injection_machine_info`` 的返回结构）
    """
    return engine.build_export_bytes(spec.SCHEMA, [_machine_tree(item) for item in machines_data])


# ==================== 导入解析与校验 ====================

def _to_machine_record(tree: dict) -> dict:
    """列组树 → 注塑机入库需要的记录结构。

    ``fields`` 是**完整**的字段字典（含 None）—— 更新时未填的列要清空。
    """
    children = tree["children"]
    return {
        "row": tree["row"],
        "fields": tree["values"],
        "valid": tree["valid"],
        "exists": False,
        "machine_id": None,
        "device_no": str(tree["values"].get("device_no") or "").strip(),
        "injection_units": [
            dict(instance["values"])
            for instance in children.get("injection_unit") or []
        ],
    }


def _check_unique_keys(records: list, company_id: int, mode: str, errors: list) -> None:
    """唯一键校验：设备编号在公司内唯一（通用实现见 ``unique_key``）。"""
    unique_key.check_unique_keys(
        records,
        company_id,
        mode,
        errors,
        model=InjectionMoldingMachine,
        key_fields=("device_no",),
        key_label="设备编号",
        key_column=spec.HEADER_TO_COLUMN["机台-设备编号"].column,
        location_title=spec.GROUP_BY_KEY["machine"].title,
        id_field="machine_id",
        error_builder=make_error,
    )


def _check_units_present(records: list, errors: list) -> None:
    """新建的注塑机至少要有一个射台（最小结构）。

    与 ``injection_service.create_injection_machine`` 的校验同一条规则；放在解析层
    是为了在**校验阶段**就报出来（带行号定位），而不是等到入库才失败。

    覆盖更新以传入为准 —— 文件里没写射台行 = 清空该机台原有射台，不算错。
    """
    unit_column = spec.HEADER_TO_COLUMN["射台-射台编号"].column
    for record in records:
        if record["injection_units"] or record.get("exists"):
            continue
        errors.append(make_error(
            spec.GROUP_BY_KEY["injection_unit"].title,
            record["row"],
            unit_column,
            "",
            "这台注塑机至少要有一个射台，请填写射台组的列",
            record["device_no"],
        ))
        record["valid"] = False


def parse_workbook(data: bytes, company_id: int, mode: str = "create") -> tuple:
    """解析并校验上传的注塑机 Excel（宽表结构）。

    Args:
        data: xlsx 文件字节
        company_id: 当前租户（唯一键按公司内判定）
        mode: ``"create"`` = 设备编号已存在即报错；
              ``"update"`` = 已存在则记为待覆盖更新（不报错），支撑「导出→改→导回」

    Returns:
        (records, errors) —— records 为待导入记录列表；errors 为错误明细列表。
        errors 非空时 records 不应被提交入库。
    """
    trees, errors = engine.parse_workbook(spec.SCHEMA, data)
    records = [_to_machine_record(tree) for tree in trees]
    _check_unique_keys(records, company_id, mode, errors)
    _check_units_present(records, errors)
    return records, errors


# ==================== 导入入库 ====================

def import_machines(user, records: list) -> dict:
    """事务导入注塑机。

    - 新键 → ``injection_service.create_injection_machine``（新建）
    - 已存在键（``record["exists"]``）→ ``injection_service.update_injection_machine``（覆盖更新）

    两者均走既有 service，保证设备编号唯一性校验与租户隔离口径一致。

    **新建**：剔除未填写的字段（``None``），让模型自带的默认值生效
    （如 ``pressure_unit`` 默认 ``bar``）。

    **覆盖更新一律以文件为准**：文件里没填的字段会被清空；射台按**位置对齐**
    重建 —— 文件里第几个射台就对应库里第几个射台，多余的旧射台会被删除。
    """
    from django.db import transaction

    from masterdata.services import injection_service

    created = []
    updated = []

    with transaction.atomic():
        for record in records:
            kwargs = dict(record["fields"])
            # 射台：文件里没有射台行 = 这台机台没有射台（旧的会被清掉）
            kwargs["injection_units"] = [dict(unit) for unit in record["injection_units"]]
            device_no = record["device_no"]

            if record.get("exists") and record.get("machine_id"):
                injection_service.update_injection_machine(
                    company_id=user.company_id,
                    injection_machine_id=record["machine_id"],
                    **kwargs,
                )
                updated.append(device_no)
            else:
                injection_service.create_injection_machine(
                    company_id=user.company_id,
                    organization_id=user.organization_id,
                    **base.drop_none(kwargs),
                )
                created.append(device_no)

    return {
        "count": len(created) + len(updated),
        "device_nos": created + updated,
        "created": created,
        "updated": updated,
    }


# ==================== 错误清单 ====================

def build_error_workbook_bytes(errors: list, total_machines: int = 0) -> bytes:
    """生成错误清单 Excel（错误明细 + 导入摘要）。"""
    return base.build_error_workbook_bytes(
        errors,
        total=total_machines,
        note=ERROR_WORKBOOK_NOTE,
        entity_label="注塑机",
        key_field="device_no",
        location_label="位置(列组)",
    )
