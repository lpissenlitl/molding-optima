"""批量模具 Excel 模板 / 导出 / 导入服务（宽表）。

结构规范见 ``mold_excel_batch_spec``，通用引擎见 ``batch_excel_engine``。
引擎负责「列分组 + 行分层」这两条规则的通用实现，本模块只保留模具特有的三件事：

1. 记录 ↔ 列组树 的互转（导出时把「模具 → 射 → 型腔 → 浇口」摊平成行）；
2. 模具编号的唯一性校验（文件内重复 / 库内已存在）；
3. 入库（复用单模具版的 ``mold_excel_service.import_molds``，
   保证唯一性校验与嵌套同步口径一致）。
"""
from masterdata.models import Mold
from masterdata.services.excel import batch_excel_engine as engine
from masterdata.services.excel import excel_base as base
from masterdata.services.excel import mold_excel_batch_spec as spec
from masterdata.services.excel import mold_excel_common as common
from masterdata.services.excel import mold_excel_service as single


# 宽表的修正提示（表头是普通数据行，不能改名 / 删列）
ERROR_WORKBOOK_NOTE = "请按「错误明细」修正后在原文件上重新上传；表头行与列请勿改动"


# ==================== 记录 → 列组树 ====================

def _pick(data: dict, columns) -> dict:
    """按列定义挑出模型值（只取 columns 覆盖到的字段，空值剔除）。"""
    return base.pick_values(data, columns)


def _mold_tree(mold_data: dict) -> dict:
    """一套模具的详情数据 → 列组树（通用引擎的输入形态）。

    与宽表解析规则严格镜像：模具 / 冷却 / 顶出挂在根组下，浇注 → 型腔 → 浇口
    逐层嵌套。引擎按「父组第一行带值、细一级切换才带值」的规则摊平成行。
    """
    groups = spec.GROUP_BY_KEY

    def gate_instance(gate):
        return engine.make_instance(_pick(gate, groups["gate"].columns))

    def cavity_instance(cavity):
        return engine.make_instance(
            _pick(cavity, groups["cavity"].columns),
            {"gate": [gate_instance(gate) for gate in cavity.get("gates") or []]},
        )

    def gating_instance(gating):
        return engine.make_instance(
            _pick(gating, groups["gating"].columns),
            {"cavity": [cavity_instance(c) for c in gating.get("cavities") or []]},
        )

    cooling = _pick(mold_data.get("cooling_system") or {}, groups["cooling"].columns)
    ejection = _pick(mold_data.get("ejection_system") or {}, groups["ejection"].columns)

    children = {
        "cooling": [engine.make_instance(cooling)] if cooling else [],
        "ejection": [engine.make_instance(ejection)] if ejection else [],
        "gating": [gating_instance(gating) for gating in mold_data.get("gating_systems") or []],
    }
    return engine.make_instance(_pick(mold_data, groups["mold"].columns), children)


# ==================== 模板生成 ====================

def build_batch_template_bytes() -> bytes:
    """生成空白批量导入模板（1 张宽表 + 填写说明 + 枚举字典）。"""
    return engine.build_template_bytes(spec.SCHEMA)


# ==================== 批量导出 ====================

def build_batch_export_bytes(molds_data: list) -> bytes:
    """生成批量导出（多套模具 → 一张宽表，与批量模板同构，可改后回导）。

    Args:
        molds_data: 多套模具的详情数据（``get_mold_info`` 的返回结构）
    """
    return engine.build_export_bytes(spec.SCHEMA, [_mold_tree(item) for item in molds_data])


# ==================== 导入解析与校验 ====================

def _single_payload(instances) -> dict:
    """1:1 子组 → 一个 dict（没有则 None）。"""
    if not instances:
        return None
    return instances[0]["values"]


def _cavity_payload(instance: dict) -> dict:
    """型腔 → ``{**values, "gates": [...]}``。"""
    return {
        **instance["values"],
        "gates": [dict(gate["values"]) for gate in instance["children"].get("gate") or []],
    }


def _gating_payload(instance: dict) -> dict:
    """射 → ``{**values, "cavities": [...]}``。"""
    return {
        **instance["values"],
        "cavities": [
            _cavity_payload(cavity) for cavity in instance["children"].get("cavity") or []
        ],
    }


def _to_mold_record(tree: dict) -> dict:
    """列组树 → 模具入库需要的记录结构。"""
    children = tree["children"]
    return {
        "mold_no": tree["values"].get("mold_no") or "",
        "row": tree["row"],
        "fields": tree["values"],
        "valid": tree["valid"],
        "exists": False,
        "mold_id": None,
        "gating_systems": [_gating_payload(item) for item in children.get("gating") or []],
        "cooling_system": _single_payload(children.get("cooling")),
        "ejection_system": _single_payload(children.get("ejection")),
    }


def _check_unique_keys(records: list, company_id: int, mode: str, errors: list) -> None:
    """模具编号唯一性：文件内不能重复；库内已存在时按导入模式处理。

    - ``create``：库内已存在 ⇒ 报错，不覆盖；
    - ``update``：库内已存在 ⇒ 记为待覆盖更新，支撑「导出→改→导回」。
    """
    seen = {}
    key_column = spec.HEADER_TO_COLUMN["模具-模具编号"].column
    for record in records:
        mold_no = record["mold_no"]
        if not mold_no:
            continue
        if mold_no in seen:
            errors.append(common.make_error(
                "模具基本信息", record["row"], key_column, mold_no,
                f"模具编号 {mold_no} 在文件里重复出现（第 {seen[mold_no]} 行已用过）",
                mold_no,
            ))
            record["valid"] = False
            continue
        seen[mold_no] = record["row"]

        existing = Mold.objects.filter(
            company_id=company_id, mold_no=mold_no,
        ).values_list("id", flat=True).first()
        if existing is None:
            continue
        if mode == "update":
            record["exists"] = True
            record["mold_id"] = existing
        else:
            errors.append(common.make_error(
                "模具基本信息", record["row"], key_column, mold_no,
                f"模具编号 {mold_no} 已存在，请勿重复导入", mold_no,
            ))
            record["valid"] = False


def parse_batch_workbook(data: bytes, company_id: int, mode: str = "create") -> tuple:
    """解析并校验上传的批量模具 Excel（宽表结构）。

    Args:
        data: xlsx 文件字节
        company_id: 当前租户（编号唯一性按公司内判定）
        mode: ``"create"`` = 编号已存在即报错；
              ``"update"`` = 已存在则记为待覆盖更新（不报错），支撑「导出→改→导回」

    Returns:
        (records, errors) —— records 为待导入记录列表；errors 为错误明细列表。
        errors 非空时 records 不应被提交入库。
    """
    trees, errors = engine.parse_workbook(spec.SCHEMA, data)
    records = [_to_mold_record(tree) for tree in trees]
    _check_unique_keys(records, company_id, mode, errors)
    return records, errors


# ==================== 导入入库 ====================

def import_batch_molds(user, records: list) -> dict:
    """批量入库（复用单模具版入库逻辑，保证唯一性校验与嵌套同步口径一致）。"""
    return single.import_molds(user, records)


def build_error_workbook_bytes(errors: list, total_molds: int = 0) -> bytes:
    """生成错误清单 Excel（宽表口径的修正提示）。"""
    return base.build_error_workbook_bytes(
        errors,
        total=total_molds,
        note=ERROR_WORKBOOK_NOTE,
        entity_label="模具",
        key_field="mold_no",
        location_label="位置(列组)",
    )