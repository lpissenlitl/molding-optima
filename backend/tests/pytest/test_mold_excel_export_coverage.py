# -*- coding: utf-8 -*-
r"""模具 Excel 导出字段完整性护栏（真实数据路径）。

背景：曾出现「导出字段不完整（冷却系统等没导出）」的反馈。排查结论是导出代码
本身没问题，缺的是**演示数据**：demo 模具只建了浇注系统，没建冷却 / 顶出系统，
于是导出时这两块整块为空，看起来像「字段没导出」。

本文件把三件事固化成护栏，防止再次回归：

- **A 组 · 真实路径导出**：走 ``create_mold → get_mold_info → 导出`` 真实链路，
  断言六个列组（模具 / 冷却 / 顶出 / 浇注 / 型腔 / 浇口）**每一列都有值**。
  这条覆盖了原先 ``test_mold_excel_batch.py`` 用手写假数据绕过的取数环节。
- **B 组 · demo 数据齐备**：断言 ``init_demo`` 的每套演示模具都带冷却与顶出系统，
  且字段与模型 spec 对齐（不会因为改了 spec 而漏字段）。
- **C 组 · 导出→回导闭环**：用演示数据造模具，导出后立刻回导，
  **错误数必须为 0**（枚举值必须落在 const 的合法 code 集合内）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_mold_excel_export_coverage.py -q
"""
import os
from io import BytesIO

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from identity.models import Company, User  # noqa: E402
from masterdata.models import Mold  # noqa: E402
from masterdata.services import mold_service  # noqa: E402
from masterdata.services.excel import mold_excel_batch_service as batch  # noqa: E402
from masterdata.services.excel import mold_excel_batch_spec as batch_spec  # noqa: E402
from masterdata.services.excel import mold_excel_service as single  # noqa: E402
from masterdata.services.excel import mold_excel_spec as spec  # noqa: E402

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------

def _fill(columns):
    """按列类型造一份「每列都有值」的数据（枚举取第一个合法 code）。"""
    data = {}
    for col in columns:
        if col.type == spec.TEXT:
            data[col.key] = f"测试-{col.label}"
        elif col.type == spec.NUMBER:
            data[col.key] = 1.5
        elif col.type == spec.INT:
            data[col.key] = 2
        elif col.type == spec.BOOL:
            data[col.key] = True
        elif col.type == spec.ENUM:
            data[col.key] = col.choices[0][0] if col.choices else ""
        elif col.type == spec.JSON_LIST:
            data[col.key] = "甲,乙"
    return data


def _make_tenant(name="导出门槛测试租户", slug="mold-export-coverage-test"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_full_mold(user, mold_no):
    """造一套「六个模块全字段」的模具（走真实入库链路）。"""
    mold_fields = _fill(spec.MOLD_COLUMNS)
    # 编号 / 名称单独指定，避免与自动填充的假值冲突
    mold_fields.pop("mold_no", None)
    mold_fields.pop("mold_name", None)
    mold_service.create_mold(
        user=user,
        mold_no=mold_no,
        mold_name="导出护栏模具",
        **mold_fields,
        cooling_system=_fill(spec.COOLING_COLUMNS),
        ejection_system=_fill(spec.EJECTION_COLUMNS),
        gating_systems=[{
            **_fill(spec.GATING_COLUMNS),
            "cavities": [{
                **_fill(spec.CAVITY_COLUMNS),
                "gates": [_fill(spec.GATE_COLUMNS)],
            }],
        }],
    )
    return Mold.objects.get(company=user.company, mold_no=mold_no)


# ---------------------------------------------------------------------------
# A 组 · 真实路径导出：六个列组每一列都要有值
# ---------------------------------------------------------------------------

def test_export_contains_every_column_of_every_group():
    """真实数据路径导出 ⇒ 六个列组的所有列都有值（含冷却 / 顶出）。"""
    company = _make_tenant()
    user = User.objects.create(
        username="coverage_user",
        password=hash_pwd("p"),
        company=company,
        engineer_name="导出门槛",
        is_active=True,
    )
    mold = _make_full_mold(user, "M-COVER-001")

    data = mold_service.get_mold_info(company_id=company.id, mold_id=mold.id)

    # 取数环节：顶层就要带上冷却 / 顶出两个模块
    assert "cooling_system" in data
    assert "ejection_system" in data

    xlsx = batch.build_batch_export_bytes([data])
    ws = load_workbook(BytesIO(xlsx))[batch_spec.DATA_SHEET_TITLE]

    empty = []
    for group in batch_spec.BATCH_GROUPS:
        cols = [c for c in batch_spec.BATCH_COLUMNS if c.group == group.key]
        for col in cols:
            value = ws.cell(row=batch_spec.DATA_START_ROW, column=col.index).value
            if value in (None, ""):
                empty.append(col.header)

    assert not empty, f"以下列导出为空：{empty}"


def test_single_mold_export_contains_cooling_and_ejection_blocks():
    """块状导出（单模具）⇒ 冷却 / 顶出两块都在，且字段值非空。"""
    company = _make_tenant(name="导出门槛测试租户2", slug="mold-export-coverage-test2")
    user = User.objects.create(
        username="coverage_user2",
        password=hash_pwd("p"),
        company=company,
        engineer_name="导出门槛",
        is_active=True,
    )
    mold = _make_full_mold(user, "M-COVER-002")

    data = mold_service.get_mold_info(company_id=company.id, mold_id=mold.id)
    xlsx = single.build_mold_export_bytes(data)
    ws = load_workbook(BytesIO(xlsx))[spec.DATA_SHEET_TITLE]

    # A 列是字段名 / 标记行，B 列是值
    markers = set()
    field_rows = {}
    for row_idx in range(1, ws.max_row + 1):
        a = ws.cell(row=row_idx, column=spec.COLUMN_FIELD).value
        b = ws.cell(row=row_idx, column=spec.COLUMN_VALUE).value
        if a is None:
            continue
        if str(a).startswith(("【", "[")):
            markers.add(str(a))
        else:
            field_rows[str(a)] = b

    assert "【冷却系统】" in markers
    assert "【顶出系统】" in markers
    assert "【浇注系统 1】" in markers
    assert "【型腔 1-1】" in markers
    assert "【浇口 1-1-1】" in markers

    for col in spec.COOLING_COLUMNS:
        assert field_rows.get(col.label) not in (None, ""), f"冷却字段为空：{col.label}"
    for col in spec.EJECTION_COLUMNS:
        assert field_rows.get(col.label) not in (None, ""), f"顶出字段为空：{col.label}"


# ---------------------------------------------------------------------------
# B 组 · demo 数据齐备（防「演示数据漏模块」复发）
# ---------------------------------------------------------------------------

def test_demo_molds_have_cooling_and_ejection_systems():
    """init_demo 的每套演示模具都要带冷却 + 顶出系统，且字段覆盖 spec 全列。"""
    from bootstrap.management.commands.init_demo import DEMO_MOLDS

    cooling_keys = {col.key for col in spec.COOLING_COLUMNS}
    ejection_keys = {col.key for col in spec.EJECTION_COLUMNS}

    for item in DEMO_MOLDS:
        label = item.get("mold_no")

        cooling = item.get("cooling_system")
        assert cooling, f"{label} 缺 cooling_system"
        assert cooling_keys <= set(cooling), (
            f"{label} 的 cooling_system 缺字段：{sorted(cooling_keys - set(cooling))}"
        )

        ejection = item.get("ejection_system")
        assert ejection, f"{label} 缺 ejection_system"
        assert ejection_keys <= set(ejection), (
            f"{label} 的 ejection_system 缺字段：{sorted(ejection_keys - set(ejection))}"
        )


def test_demo_mold_enums_use_legal_codes():
    """演示数据里的枚举值必须落在 const 的合法 code 集合内（否则导出时下拉对不上）。"""
    from masterdata import const
    from bootstrap.management.commands.init_demo import DEMO_MOLDS

    legal = {
        "cooling_cavity_type": const.MOLD_COOLING_TYPE,
        "cooling_core_type": const.MOLD_COOLING_TYPE,
        "cooling_cavity_layout": const.MOLD_COOLING_LAYOUT,
        "cooling_core_layout": const.MOLD_COOLING_LAYOUT,
        "cooling_cavity_fitting_type": const.MOLD_COOLING_FITTING_TYPE,
        "cooling_core_fitting_type": const.MOLD_COOLING_FITTING_TYPE,
    }
    ejection_legal = {
        "ejection_type": const.MOLD_EJECTION_TYPE_CHOICES,
        "ejector_rod_hole_type": const.EJECTOR_ROD_HOLE_TYPE,
    }

    for item in DEMO_MOLDS:
        label = item.get("mold_no")
        for key, choices in legal.items():
            value = item["cooling_system"].get(key)
            codes = {code for code, _ in choices}
            assert value in codes, f"{label} 的 {key}={value!r} 不在合法 code 内"
        for key, choices in ejection_legal.items():
            value = item["ejection_system"].get(key)
            codes = {code for code, _ in choices}
            assert value in codes, f"{label} 的 {key}={value!r} 不在合法 code 内"


# ---------------------------------------------------------------------------
# B 组扩展 · demo 枚举口径统一（模具 / 冷却 / 顶出 / 浇注 / 浇口 五层）
# ---------------------------------------------------------------------------

def test_demo_mold_all_enum_fields_use_legal_codes():
    """演示数据所有层级的枚举值都必须是 const 的合法 code。

    背景：早期 demo 用中文自造标签入库（如 mold_type='二板式'、gate_shape='圆点'），
    这些值既不是 code 也不是合法标签 ⇒ 导出后回导报「取值不在可选范围内」（21 条），
    导出→回导闭环断裂。
    """
    from masterdata import const
    from bootstrap.management.commands.init_demo import DEMO_MOLDS

    mold_level = {
        "mold_type": const.MOLD_TYPE_CHOICES,
        "category": const.MOLD_CATEGORY_CHOICES,
        "structure": const.MOLD_STRUCTURE_CHOICES,
        "mechanism": const.MOLD_MECHANISM_CHOICES,
        "part_removal_action": const.PART_REMOVAL_ACTION_CHOICES,
        "handling_type": const.MOLD_HANDLING_TYPE,
        "locator_type": const.LOCATOR_TYPE_CHOICES,
    }
    cooling_level = {
        "cooling_cavity_type": const.MOLD_COOLING_TYPE,
        "cooling_core_type": const.MOLD_COOLING_TYPE,
        "cooling_cavity_layout": const.MOLD_COOLING_LAYOUT,
        "cooling_core_layout": const.MOLD_COOLING_LAYOUT,
        "cooling_cavity_fitting_type": const.MOLD_COOLING_FITTING_TYPE,
        "cooling_core_fitting_type": const.MOLD_COOLING_FITTING_TYPE,
    }
    ejection_level = {
        "ejection_type": const.MOLD_EJECTION_TYPE_CHOICES,
        "ejector_rod_hole_type": const.EJECTOR_ROD_HOLE_TYPE,
    }
    gating_level = {
        "runner_type": const.GATING_SYSTEM_RUNNER_TYPE,
        "sequencing_control_method": const.HOT_RUNNER_SEQUENCING_CONTROL_METHOD,
        "valve_actuation_type": const.HOT_RUNNER_VALVE_DRIVE_TYPE,
    }
    gate_level = {
        "gate_type": const.GATE_TYPE,
        "gate_shape": const.GATE_SHAPE,
    }

    def assert_codes(label, where, data, legal):
        for key, choices in legal.items():
            value = data.get(key)
            if value in (None, ""):
                continue  # 该场景不适用（如冷流道无热流道时序控制）
            codes = {code for code, _ in choices}
            assert value in codes, f"{label} 的 {where}.{key}={value!r} 不在合法 code 内"

    for item in DEMO_MOLDS:
        label = item.get("mold_no")
        assert_codes(label, "模具", item, mold_level)
        assert_codes(label, "冷却", item["cooling_system"], cooling_level)
        assert_codes(label, "顶出", item["ejection_system"], ejection_level)
        for gi, gating in enumerate(item["gating_systems"], start=1):
            assert_codes(label, f"浇注{gi}", gating, gating_level)
            for ci, cavity in enumerate(gating.get("cavities", []), start=1):
                for ki, gate in enumerate(cavity.get("gates", []), start=1):
                    assert_codes(label, f"浇口{gi}-{ci}-{ki}", gate, gate_level)


def test_demo_mold_basic_fields_cover_spec_columns():
    """演示模具的基本信息字段覆盖 spec 全列且非空（导出时不能有空列）。"""
    from bootstrap.management.commands.init_demo import DEMO_MOLDS

    mold_keys = {col.key for col in spec.MOLD_COLUMNS} - {"mold_no", "mold_name"}

    for item in DEMO_MOLDS:
        label = item.get("mold_no")
        missing = mold_keys - set(item)
        assert not missing, f"{label} 缺字段：{sorted(missing)}"
        empty = [key for key in mold_keys if item.get(key) in (None, "", [], {})]
        assert not empty, f"{label} 以下字段值为空：{sorted(empty)}"


# ---------------------------------------------------------------------------
# C 组 · 导出 → 回导闭环（错误数必须为 0）
# ---------------------------------------------------------------------------

def _create_demo_mold(user, item):
    """按 init_demo 的定义造一套模具（走真实入库链路）。"""
    payload = {k: v for k, v in item.items() if k != "project_code_ref"}
    payload.pop("mold_no", None)
    payload.pop("mold_name", None)
    mold_service.create_mold(
        user=user,
        mold_no=item["mold_no"],
        mold_name=item["mold_name"],
        **payload,
    )


def test_demo_mold_export_roundtrip_has_no_errors():
    """演示数据造出的模具 ⇒ 两套格式导出后回导，错误数必须为 0。"""
    from bootstrap.management.commands.init_demo import DEMO_MOLDS

    company = _make_tenant(name="回导闭环测试租户", slug="mold-export-roundtrip-test")
    user = User.objects.create(
        username="roundtrip_user",
        password=hash_pwd("p"),
        company=company,
        engineer_name="回导闭环",
        is_active=True,
    )
    for item in DEMO_MOLDS:
        _create_demo_mold(user, item)

    molds = list(Mold.objects.filter(company=company).order_by("mold_no"))
    data_list = [mold_service.get_mold_info(company.id, m.id) for m in molds]
    assert len(data_list) == len(DEMO_MOLDS)

    # 块状：逐套导出 → 回导
    for mold, data in zip(molds, data_list):
        blob = single.build_mold_export_bytes(data)
        records, errors = single.parse_mold_workbook(blob, company.id, mode="update")
        assert not errors, f"{mold.mold_no} 块状回导报错：{errors}"
        assert records, f"{mold.mold_no} 块状回导没有产出记录"

    # 宽表：整套导出 → 回导
    blob = batch.build_batch_export_bytes(data_list)
    records, errors = batch.parse_batch_workbook(blob, company.id, mode="update")
    assert not errors, f"宽表回导报错：{errors}"
    assert records, "宽表回导没有产出记录"
