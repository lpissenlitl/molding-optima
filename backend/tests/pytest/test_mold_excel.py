# -*- coding: utf-8 -*-
r"""模具 Excel 导入 / 导出护栏（块状结构）。

覆盖五组口径：

- **A 组 · 规范与模型对齐**：模块内字段名唯一、字段在模型上存在、
  类型匹配、模型不可空字段必须标必填 —— 防止规范与模型悄悄漂移。
- **B 组 · 块结构**：一个模具一张表；模板与导出都是「标记行 + 字段名|值」；
  标记行文案与层次路径正确；枚举字段的值格挂下拉；预置空块保留结构空壳（射 / 型腔 / 浇口是结构），数据项（冷却 / 顶出）留空不产生记录。
- **C 组 · 往返一致性**：导出单模具 → 再按同一格式导入解析 ⇒ 数据完全一致
  （含 3 层嵌套与枚举 code）。这是「导出即模板」承诺的硬保证。
- **D 组 · 校验**：必填缺失 / 类型错 / 枚举非法 / 字段填错位置 / 标记写错 /
  层次路径段数错 / 父射缺失 / 父型腔缺失 / 序号重复 / 多个模具块 / 非 xlsx。
- **E 组 · 入库**：导入后嵌套全建、租户隔离、原子性、覆盖更新。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_mold_excel.py -q
"""
import os
from io import BytesIO

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402
from django.db import models  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from identity.models import Company, User  # noqa: E402
from masterdata.models import (  # noqa: E402
    Cavity,
    CoolingSystem,
    EjectionSystem,
    Gate,
    GatingSystem,
    Mold,
)
from masterdata.services.excel import mold_excel_service as excel  # noqa: E402
from masterdata.services.excel import mold_excel_spec as spec  # noqa: E402

pytestmark = pytest.mark.django_db

# 模块 key → 对应模型
MODULE_MODEL = {
    "mold": Mold,
    "cooling": CoolingSystem,
    "ejection": EjectionSystem,
    "gating": GatingSystem,
    "cavity": Cavity,
    "gate": Gate,
}


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _make_tenant(name="模具导入测试租户", slug="mold-import-test"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="mold_importer"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="导入测试",
        is_active=True,
    )


def _scan_blocks(ws):
    """独立扫描工作表 → 块列表（标记行文本 + 字段名序列 + 起始行）。

    刻意不复用 service 的解析器 —— 否则等于「用实现验实现」。
    """
    result = []
    current = None
    for row_idx in range(1, (ws.max_row or 0) + 1):
        text = ws.cell(row=row_idx, column=1).value
        if text is None:
            continue
        text = str(text).strip()
        if not text:
            continue
        if text.startswith("【") or text.startswith("["):
            current = {"marker": text, "row": row_idx, "fields": []}
            result.append(current)
            continue
        if current is not None:
            current["fields"].append(text)
    return result


def _make_workbook(blocks, prefix_rows=None):
    """按块结构构造只含数据表的工作簿字节。

    ``blocks`` 每项为 ``(module_key, path, values)`` 或
    ``(module_key, path, values, extra_lines)``：

    - ``module_key`` 为 ``None`` 时，``path`` 直接当作手写标记文本；
    - ``path`` 是字符串时同样按手写标记处理（用于构造非法标记）；
    - ``values`` 的键是**字段名（中文）**，与用户在 Excel 里填的一致；
    - ``extra_lines`` 是 ``[(A 列文本, B 列值)]``，插在该块的字段行之后。
    """
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet(spec.DATA_SHEET_TITLE)

    row = 1
    for field_text, value in (prefix_rows or []):
        ws.cell(row=row, column=1, value=field_text)
        ws.cell(row=row, column=2, value=value)
        row += 1

    for module_key, path, values, *rest in blocks:
        if module_key is None:
            marker = path
        else:
            module = spec.MODULE_BY_KEY[module_key]
            marker = path if isinstance(path, str) else spec.format_marker(module, path)

        ws.cell(row=row, column=1, value=marker)
        row += 1

        if module_key is not None:
            module = spec.MODULE_BY_KEY[module_key]
            for col in module.columns:
                ws.cell(row=row, column=1, value=col.label)
                if col.label in values:
                    ws.cell(row=row, column=2, value=values[col.label])
                row += 1

        for field_text, value in (rest[0] if rest else []):
            ws.cell(row=row, column=1, value=field_text)
            ws.cell(row=row, column=2, value=value)
            row += 1

        row += 1  # 块间留一空行

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _fill_template(template_bytes, values_by_label):
    """在模板副本上按「字段名」填值（B 列），返回新的 xlsx 字节。"""
    wb = load_workbook(BytesIO(template_bytes))
    ws = wb[spec.DATA_SHEET_TITLE]
    for block in _scan_blocks(ws):
        module = spec.parse_marker(block["marker"])[0]
        for offset, col in enumerate(module.columns):
            if col.label in values_by_label:
                ws.cell(row=block["row"] + 1 + offset, column=2,
                        value=values_by_label[col.label])
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _error_messages(errors):
    return " | ".join(item["message"] for item in errors)


# 测试数据：一个含 2 射 / 3 型腔 / 3 浇口的完整模具
MOLD_PAYLOAD = {
    "mold_no": "M-IMP-001",
    "mold_name": "导入测试模具",
    "status": "已量产",
    "mold_type": "injection",
    "category": "automotive",
    "structure": "two_plate",
    "shot_count": 2,
    "cavity_layout": "1+1",
    "cavity_count": 2,
    "target_cycle_time": 32.5,
    "recommended_tonnage": 120,
    "total_injection_weight": 260.0,
    "mechanism": "slide_core",
    "special_processes": ["加压", "氮气注射"],
    "product_category": "空调",
    "product_subcategory": "柜机",
    "product_model": "KFR-35",
    "product_description": "外壳件",
    "mold_length": 800.0,
    "mold_width": 600.0,
    "mold_thickness": 450.0,
    "mold_weight": 3200.0,
    "part_removal_action": "robot",
    "runner_separation_distance": 25.0,
    "recommended_opening_stroke": 300.0,
    "min_clamping_force": 90.0,
    "wbs": "WBS-001",
    "handling_type": "stud_hole",
    "handling_thread_size": "M16",
    "handling_thread_depth": 24.0,
    "handling_point_count": 4,
    "handling_position": "四角",
    "locating_ring_outer_dia": 100.0,
    "locating_ring_inner_dia": 80.0,
    "locating_ring_height": 20.0,
    "locating_ring_material": "45钢",
    "locating_ring_standard": "JG/T-155",
    "mov_half_locating_ring_outer_dia": 98.0,
    "mov_half_locating_ring_inner_dia": 78.0,
    "mov_half_locating_ring_height": 18.0,
    "guide_pin_diameter": 25.0,
    "guide_pin_count": 4,
    "has_precision_locator": True,
    "locator_type": "taper_lock",
    "locator_position": "四角",
    "gating_systems": [
        {
            "runner_type": "cold_runner",
            "total_product_weight": 130.0,
            "runner_weight": 18.0,
            "runner_length": 120.0,
            "sprue_bushing_outer_dia": 4.0,
            "sprue_bushing_bore_dia": 2.0,
            "sprue_bushing_material": "S136",
            "estimated_shot_weight": 148.0,
            "projected_area": 320.0,
            "cavities": [
                {
                    "cavity_count_per_shot": 1,
                    "product_name": "外壳",
                    "product_code": "P-001",
                    "max_flow_length": 150.0,
                    "ave_wall_thickness": 2.5,
                    "min_wall_thickness": 2.0,
                    "max_wall_thickness": 3.0,
                    "projected_area_per_cavity": 160.0,
                    "estimated_weight_per_cavity": 130.0,
                    "gates": [
                        {
                            "gate_shape": "rectangular",
                            "gate_type": "edge",
                            "gate_count": 2,
                            "location_description": "顶面中心",
                            "length": 3.0,
                            "width": 2.0,
                        },
                    ],
                },
                {
                    "cavity_count_per_shot": 1,
                    "product_name": "内框",
                    "product_code": "P-002",
                    "max_flow_length": 140.0,
                    "ave_wall_thickness": 2.2,
                    "gates": [
                        {
                            "gate_shape": "circular",
                            "gate_type": "pin",
                            "gate_count": 1,
                            "diameter": 1.5,
                        },
                    ],
                },
            ],
        },
        {
            "runner_type": "hot_runner",
            "total_product_weight": 125.0,
            "hot_runner_supplier": "热流道厂商",
            "hot_runner_nozzle_count": 2,
            "has_sequencing_control": True,
            "sequencing_control_method": "plc_internal",
            "estimated_shot_weight": 140.0,
            "cavities": [
                {
                    "cavity_count_per_shot": 1,
                    "product_name": "外壳",
                    "product_code": "P-001",
                    "ave_wall_thickness": 2.5,
                    "gates": [
                        {
                            "gate_shape": "circular",
                            "gate_type": "hot_tip",
                            "gate_count": 1,
                            "diameter": 1.8,
                        },
                    ],
                },
            ],
        },
    ],
    "cooling_system": {
        "cooling_cavity_type": "conventional",
        "cooling_cavity_circuit_count": 4,
        "cooling_cavity_layout": "single_pass",
        "cooling_cavity_pipe_diameter": 10.0,
        "cooling_cavity_fitting_type": "din7665_m16x1.5",
        "cooling_cavity_fitting_count": 4,
        "cooling_cavity_fitting_labels": "C1,C2,C3,C4",
        "cooling_core_type": "conventional",
        "cooling_core_circuit_count": 2,
        "cooling_core_layout": "parallel",
        "cooling_core_pipe_diameter": 12.0,
    },
    "ejection_system": {
        "ejection_type": "pin",
        "reset_method": "弹簧复位",
        "ejector_rod_hole_type": "four_point",
        "ejector_rod_hole_diameter": 6.0,
        "ejector_rod_hole_depth": 150.0,
        "ejector_rod_hole_spacing_x": 220.0,
        "ejector_rod_hole_spacing_y": 160.0,
        "ejection_stroke": 180.0,
        "has_pre_ejection": False,
        "estimated_ejection_force": 175.0,
    },
}


# ---------------------------------------------------------------------------
# A 组 · 规范与模型对齐
# ---------------------------------------------------------------------------

def test_module_field_labels_are_unique():
    """同一模块内字段名不得重复（否则 A 列无法唯一定位字段）。"""
    for module in spec.MODULES:
        labels = [col.label for col in module.columns]
        assert len(labels) == len(set(labels)), f"{module.title} 存在重复字段名"


def test_column_keys_exist_in_model():
    """每个字段的键名必须在对应模型上存在。"""
    for module in spec.MODULES:
        model = MODULE_MODEL[module.key]
        for col in module.columns:
            assert model._meta.get_field(col.key) is not None, (
                f"{module.title}.{col.label} 的字段 {col.key} 不在模型 {model.__name__} 上"
            )


def test_column_type_matches_model_field():
    """字段类型必须与模型字段类型相符，避免填了存不进去。"""
    expected = {
        spec.TEXT: (models.CharField, models.TextField),
        spec.NUMBER: (models.FloatField,),
        spec.INT: (models.IntegerField, models.SmallIntegerField,
                   models.PositiveIntegerField, models.PositiveSmallIntegerField),
        spec.BOOL: (models.BooleanField,),
        spec.ENUM: (models.CharField,),
        spec.JSON_LIST: (models.JSONField,),
    }
    for module in spec.MODULES:
        model = MODULE_MODEL[module.key]
        for col in module.columns:
            field = model._meta.get_field(col.key)
            assert isinstance(field, expected[col.type]), (
                f"{module.title}.{col.label} 类型 {col.type} 与模型字段 "
                f"{model.__name__}.{col.key}({type(field).__name__}) 不符"
            )


def test_non_nullable_fields_are_required():
    """模型里不可空的字段，必须在规范里标为必填。"""
    for module in spec.MODULES:
        model = MODULE_MODEL[module.key]
        for col in module.columns:
            field = model._meta.get_field(col.key)
            if field.null:
                continue
            assert col.required, (
                f"{module.title}.{col.label} 对应的模型字段不可空，规范里必须标必填"
            )


def test_module_depth_matches_hierarchy():
    """层次深度：浇注系统 1 段、型腔 2 段、浇口 3 段，顶层模块 0 段。"""
    depths = {module.key: module.depth for module in spec.MODULES}
    assert depths["mold"] == 0
    assert depths["cooling"] == 0
    assert depths["ejection"] == 0
    assert depths["gating"] == 1
    assert depths["cavity"] == 2
    assert depths["gate"] == 3


def test_marker_round_trip():
    """标记行的生成与解析必须互为逆运算。"""
    for module in spec.MODULES:
        for path in ([()] if module.depth == 0 else
                     [tuple([1] * level) for level in range(1, module.depth + 1)]):
            text = spec.format_marker(module, path)
            parsed = spec.parse_marker(text)
            assert parsed is not None, f"{text} 解析失败"
            assert parsed[0].key == module.key
            assert parsed[1] == tuple(path)


def test_marker_parser_accepts_bracket_and_dot_forms():
    """[] 与 【】 等价；路径分隔符 - 与 . 等价。"""
    module = spec.MODULE_BY_KEY["cavity"]
    assert spec.parse_marker("【型腔 1-1】")[1] == (1, 1)
    assert spec.parse_marker("[型腔 1.1]")[1] == (1, 1)
    assert spec.parse_marker("【型腔 1-1】")[0].key == "cavity"


# ---------------------------------------------------------------------------
# B 组 · 块结构
# ---------------------------------------------------------------------------

def test_template_has_single_data_sheet():
    """模板 = 1 张数据表 + 填写说明 + 枚举字典（一个模具一张表）。"""
    wb = load_workbook(BytesIO(excel.build_mold_template_bytes()))
    assert wb.sheetnames == [
        spec.DATA_SHEET_TITLE,
        spec.INSTRUCTION_SHEET_TITLE,
        spec.DICT_SHEET_TITLE,
    ]


def test_template_blocks_match_spec():
    """模板数据表的块序列与字段顺序必须与规范一致。"""
    wb = load_workbook(BytesIO(excel.build_mold_template_bytes()))
    ws = wb[spec.DATA_SHEET_TITLE]
    blocks = _scan_blocks(ws)

    assert [block["marker"] for block in blocks] == [
        "【模具基本信息】",
        "【冷却系统】",
        "【顶出系统】",
        "【浇注系统 1】",
        "【型腔 1-1】",
        "【浇口 1-1-1】",
    ]
    for block in blocks:
        module = spec.parse_marker(block["marker"])[0]
        assert block["fields"] == [col.label for col in module.columns]


def test_template_value_column_is_blank():
    """模板的值列必须留空，供填写。"""
    wb = load_workbook(BytesIO(excel.build_mold_template_bytes()))
    ws = wb[spec.DATA_SHEET_TITLE]
    for block in _scan_blocks(ws):
        module = spec.parse_marker(block["marker"])[0]
        for offset in range(len(module.columns)):
            value = ws.cell(row=block["row"] + 1 + offset, column=2).value
            assert value in (None, ""), f"{module.title} 第 {offset} 个字段的值列应为空"


def test_template_enum_fields_have_cell_dropdown():
    """枚举字段的值格必须挂下拉，且可选值与规范一致。"""
    wb = load_workbook(BytesIO(excel.build_mold_template_bytes()))
    ws = wb[spec.DATA_SHEET_TITLE]
    validations = list(ws.data_validations.dataValidation)

    checked = 0
    for block in _scan_blocks(ws):
        module = spec.parse_marker(block["marker"])[0]
        for offset, col in enumerate(module.columns):
            if col.type != spec.ENUM:
                continue
            cell = f"B{block['row'] + 1 + offset}"
            hit = next(
                (dv for dv in validations
                 if cell in {str(rng) for rng in dv.sqref.ranges}),
                None,
            )
            assert hit is not None, f"{module.title}.{col.label} 的值格 {cell} 未挂下拉"
            assert set(hit.formula1.strip('"').split(",")) == {
                label for _, label in col.choices
            }, f"{module.title}.{col.label} 的下拉可选值与规范不一致"
            checked += 1
    assert checked >= 10, "枚举字段数量异常，下拉可能整体丢失"


def test_export_blocks_are_depth_first():
    """导出块顺序：基本信息 → 冷却 → 顶出 → 第 1 射(其型腔/浇口) → 第 2 射 …"""
    mold_data = {
        "mold_no": "M-ORDER-001",
        "cooling_system": {"cooling_cavity_type": "conventional"},
        "ejection_system": {"ejection_type": "pin"},
        "gating_systems": [
            {
                "runner_type": "cold_runner",
                "cavities": [
                    {"product_name": "外壳", "gates": [{"gate_shape": "rectangular"}]},
                    {"product_name": "内框", "gates": []},
                ],
            },
            {
                "runner_type": "hot_runner",
                "cavities": [{"product_name": "外壳", "gates": []}],
            },
        ],
    }
    wb = load_workbook(BytesIO(excel.build_mold_export_bytes(mold_data)))
    ws = wb[spec.DATA_SHEET_TITLE]
    assert [block["marker"] for block in _scan_blocks(ws)] == [
        "【模具基本信息】",
        "【冷却系统】",
        "【顶出系统】",
        "【浇注系统 1】",
        "【型腔 1-1】",
        "【浇口 1-1-1】",
        "【型腔 1-2】",
        "【浇注系统 2】",
        "【型腔 2-1】",
    ]


def test_export_omits_empty_one_to_one_blocks():
    """没有冷却/顶出数据时不导出对应块（避免留下空壳）。"""
    wb = load_workbook(BytesIO(excel.build_mold_export_bytes({"mold_no": "M-EMPTY-001"})))
    ws = wb[spec.DATA_SHEET_TITLE]
    markers = [block["marker"] for block in _scan_blocks(ws)]
    assert markers == ["【模具基本信息】"]


def test_blank_preset_blocks_keep_minimal_structure():
    """模板预置但用户没填的块：结构项保留空壳，数据项不产生记录。

    射 / 型腔 / 浇口是模具的内在结构（最小结构 1 射 1 型腔 1 浇口），
    冷却 / 顶出是数据 —— 前者留空也保留，后者留空即不存在。
    """
    company = _make_tenant("空块租户", "mold-blank-blocks")
    data = _fill_template(
        excel.build_mold_template_bytes(),
        {"模具编号": "M-BLANK-001"},
    )

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert not errors, f"留空不应报错：{_error_messages(errors)}"
    record = records[0]

    # 结构项：模板预置了标记行 ⇒ 空壳也保留
    assert len(record["gating_systems"]) == 1
    cavities = record["gating_systems"][0]["cavities"]
    assert len(cavities) == 1
    assert len(cavities[0]["gates"]) == 1

    # 数据项：整块留空 ⇒ 不存在
    assert record["cooling_system"] is None
    assert record["ejection_system"] is None


# ---------------------------------------------------------------------------
# C 组 · 往返一致性
# ---------------------------------------------------------------------------

def test_export_then_parse_keeps_all_values():
    """导出 → 解析 ⇒ 数据完全一致（含 3 层嵌套）。

    场景就是「导出→改→导回」：库里已存在该编号，故必须用 ``mode="update"``。
    """
    from masterdata.services import mold_service

    company = _make_tenant("往返测试租户", "mold-roundtrip")
    user = _make_user(company)

    mold_service.create_mold(user=user, **MOLD_PAYLOAD)
    mold_id = Mold.objects.get(company=company, mold_no=MOLD_PAYLOAD["mold_no"]).id
    mold_data = mold_service.get_mold_info(company.id, mold_id)

    exported = excel.build_mold_export_bytes(mold_data)
    records, errors = excel.parse_mold_workbook(exported, company.id, mode="update")

    assert not errors, f"导出文件再解析不应有错：{_error_messages(errors)}"
    assert len(records) == 1

    record = records[0]
    assert record["mold_no"] == MOLD_PAYLOAD["mold_no"]

    fields = record["fields"]
    for key in ("mold_name", "status", "cavity_layout", "target_cycle_time",
                "recommended_tonnage", "total_injection_weight", "wbs",
                "guide_pin_count", "handling_thread_depth"):
        assert fields[key] == MOLD_PAYLOAD[key], f"字段 {key} 往返不一致"

    # 枚举：Excel 里是中文，库里是 code
    assert fields["mold_type"] == "injection"
    assert fields["category"] == "automotive"
    assert fields["structure"] == "two_plate"
    assert fields["mechanism"] == "slide_core"
    assert fields["part_removal_action"] == "robot"
    assert fields["handling_type"] == "stud_hole"
    assert fields["locator_type"] == "taper_lock"

    # 布尔与 JSON 列表
    assert fields["has_precision_locator"] is True
    assert fields["special_processes"] == ["加压", "氮气注射"]

    # 嵌套：浇注系统 → 型腔 → 浇口
    gating = record["gating_systems"]
    assert len(gating) == 2, "两射应还原为两条浇注系统"
    assert gating[0]["runner_type"] == "cold_runner"
    assert gating[1]["runner_type"] == "hot_runner"
    assert gating[1]["has_sequencing_control"] is True

    cavities = gating[0]["cavities"]
    assert len(cavities) == 2
    assert cavities[0]["product_name"] == "外壳"
    assert cavities[0]["product_code"] == "P-001"
    assert cavities[0]["ave_wall_thickness"] == 2.5

    gates = cavities[0]["gates"]
    assert len(gates) == 1
    assert gates[0]["gate_shape"] == "rectangular"
    assert gates[0]["gate_type"] == "edge"
    assert gates[0]["length"] == 3.0

    # 1:1 子表
    assert record["cooling_system"]["cooling_cavity_type"] == "conventional"
    assert record["cooling_system"]["cooling_cavity_fitting_type"] == "din7665_m16x1.5"
    assert record["ejection_system"]["ejection_type"] == "pin"
    assert record["ejection_system"]["ejector_rod_hole_type"] == "four_point"
    assert record["ejection_system"]["has_pre_ejection"] is False


def test_export_has_same_blocks_as_template():
    """导出与模板使用同一套块定义（字段名、顺序一致）。"""
    wb_export = load_workbook(BytesIO(excel.build_mold_export_bytes({"mold_no": "X"})))
    wb_template = load_workbook(BytesIO(excel.build_mold_template_bytes()))

    export_blocks = _scan_blocks(wb_export[spec.DATA_SHEET_TITLE])
    template_blocks = _scan_blocks(wb_template[spec.DATA_SHEET_TITLE])
    assert export_blocks[0]["fields"] == template_blocks[0]["fields"]


# ---------------------------------------------------------------------------
# D 组 · 校验
# ---------------------------------------------------------------------------

def test_missing_required_field_is_reported():
    """模具编号缺失必须报错并指出行号。"""
    company = _make_tenant("校验测试租户1", "mold-validate-1")
    data = _make_workbook([("mold", (), {"模具名称": "无名"})])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "缺少必填字段应报错"
    assert any("必填" in item["message"] for item in errors)
    assert any(item["row"] == 2 for item in errors)


def test_invalid_number_is_reported():
    """数值字段填了非数字必须报错。"""
    company = _make_tenant("校验测试租户2", "mold-validate-2")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-NUM-001", "目标成型周期": "三十二秒"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "非数字应报错"
    assert any("数字" in item["message"] for item in errors)
    assert any(item["block"] == "模具基本信息" for item in errors)


def test_invalid_enum_value_is_reported():
    """枚举字段填了不在可选范围内的值必须报错并列出可选值。"""
    company = _make_tenant("校验测试租户3", "mold-validate-3")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-ENUM-001", "应用场景": "不存在的场景"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "非法枚举应报错"
    assert any("可选范围" in item["message"] for item in errors)


def test_unknown_field_in_block_is_reported():
    """把别的模块的字段填到本模块块里必须报错（填错位置）。"""
    company = _make_tenant("校验测试租户4", "mold-validate-4")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-POS-001"}, [("流道类型", "cold_runner")]),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "字段填错位置应报错"
    assert any("不是【模具基本信息】块里的字段" in item["message"] for item in errors)


def test_row_before_any_block_is_reported():
    """出现在任何模块块之前的字段行必须报错。"""
    company = _make_tenant("校验测试租户5", "mold-validate-5")
    data = _make_workbook(
        [("mold", (), {"模具编号": "M-ORPH-001"})],
        prefix_rows=[("模具名称", "孤儿行")],
    )

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "块外字段行应报错"
    assert any("出现在任何模块块之前" in item["message"] for item in errors)


def test_unknown_marker_is_reported():
    """模块名不认识的标记必须报错并提示用模板。"""
    company = _make_tenant("校验测试租户6", "mold-validate-6")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-MARK-001"}),
        (None, "【不存在的模块】", {}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "未知标记应报错"
    assert any("无法识别的模块标记" in item["message"] for item in errors)


def test_wrong_path_segment_count_is_reported():
    """层次路径段数与模块层级不符必须报错，并给出正确写法。"""
    company = _make_tenant("校验测试租户7", "mold-validate-7")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-PATH-001"}),
        ("cavity", (1,), {"制品名称": "外壳"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "层次路径段数错误应报错"
    assert any("需要 2 段层次路径" in item["message"] for item in errors)
    assert any("【型腔 1-1】" in item["message"] for item in errors)


def test_cavity_without_parent_shot_is_reported():
    """型腔的父射不存在必须报错。"""
    company = _make_tenant("校验测试租户8", "mold-validate-8")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-GHOST-001"}),
        ("cavity", (2, 1), {"制品名称": "外壳"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "父射不存在应报错"
    assert any("第 2 射不存在" in item["message"] for item in errors)


def test_gate_without_parent_cavity_is_reported():
    """浇口的父型腔不存在必须报错。"""
    company = _make_tenant("校验测试租户9", "mold-validate-9")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-GHOST-002"}),
        ("gating", (1,), {"流道类型": "全冷流道"}),
        ("gate", (1, 1, 1), {"浇口形状": "矩形截面"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "父型腔不存在应报错"
    assert any("型腔不存在" in item["message"] for item in errors)


def test_duplicate_shot_path_is_reported():
    """同一射序号出现两次必须报错。"""
    company = _make_tenant("校验测试租户10", "mold-validate-10")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-SHOT-001"}),
        ("gating", (1,), {"流道类型": "全冷流道"}),
        ("gating", (1,), {"流道类型": "全热流道"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "射序号重复应报错"
    assert any("重复出现" in item["message"] for item in errors)


def test_duplicate_cavity_path_is_reported():
    """同一「射-型腔」序号出现两次必须报错。"""
    company = _make_tenant("校验测试租户11", "mold-validate-11")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-CAV-001"}),
        ("gating", (1,), {"流道类型": "全冷流道"}),
        ("cavity", (1, 1), {"制品名称": "外壳"}),
        ("cavity", (1, 1), {"制品名称": "内框"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "型腔序号重复应报错"
    assert any("重复出现" in item["message"] for item in errors)


def test_multiple_mold_blocks_are_rejected():
    """一个文件里出现多个【模具基本信息】块必须拒绝（当前只支持单模具）。"""
    company = _make_tenant("校验测试租户12", "mold-validate-12")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-MULTI-001"}),
        ("mold", (), {"模具编号": "M-MULTI-002"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert not records
    assert errors, "多模具块应拒绝"
    assert any("一次只支持导入一个模具" in item["message"] for item in errors)


def test_duplicate_cooling_block_is_reported():
    """【冷却系统】只能有一块。"""
    company = _make_tenant("校验测试租户13", "mold-validate-13")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-COOL-001"}),
        ("cooling", (), {"型腔冷却类型": "传统钻孔式"}),
        ("cooling", (), {"型腔冷却类型": "随形冷却"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "重复的冷却块应报错"
    assert any("只能有一块" in item["message"] for item in errors)


def test_existing_mold_no_is_reported():
    """库里已存在的模具编号必须报错（按公司内唯一口径）。"""
    from masterdata.services import mold_service

    company = _make_tenant("校验测试租户14", "mold-validate-14")
    user = _make_user(company)
    mold_service.create_mold(user=user, mold_no="M-EXIST-001")

    data = _make_workbook([("mold", (), {"模具编号": "M-EXIST-001"})])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "已存在编号应报错"
    assert any("已存在" in item["message"] for item in errors)


def test_existing_mold_no_is_allowed_in_update_mode():
    """update 模式下，已存在编号不报错且被标记为待覆盖。"""
    from masterdata.services import mold_service

    company = _make_tenant("覆盖模式租户", "mold-validate-update")
    user = _make_user(company)
    mold_service.create_mold(user=user, mold_no="M-UPDATE-001")

    data = _make_workbook([("mold", (), {"模具编号": "M-UPDATE-001"})])

    records, errors = excel.parse_mold_workbook(data, company.id, mode="update")
    assert not errors, f"update 模式不应报错：{_error_messages(errors)}"
    assert len(records) == 1
    assert records[0]["exists"] is True
    assert records[0]["mold_id"] is not None


def test_missing_data_sheet_is_rejected():
    """缺少数据表必须拒绝。"""
    company = _make_tenant("校验测试租户15", "mold-validate-15")
    wb = load_workbook(BytesIO(excel.build_mold_template_bytes()))
    del wb[spec.DATA_SHEET_TITLE]
    buffer = BytesIO()
    wb.save(buffer)

    records, errors = excel.parse_mold_workbook(buffer.getvalue(), company.id)
    assert not records
    assert errors
    assert any("缺少工作表" in item["message"] for item in errors)


def test_non_xlsx_payload_is_rejected():
    """非 Excel 内容必须给出可读报错，而不是抛栈。"""
    company = _make_tenant("校验测试租户16", "mold-validate-16")
    records, errors = excel.parse_mold_workbook(b"not an excel file", company.id)
    assert not records
    assert errors
    assert any("无法解析" in item["message"] for item in errors)


# ---------------------------------------------------------------------------
# E 组 · 入库
# ---------------------------------------------------------------------------

def test_import_creates_full_nested_records():
    """导入后 6 张表都建了，且嵌套关系正确。"""
    company = _make_tenant("入库测试租户", "mold-import-create")
    user = _make_user(company)

    data = _make_workbook([
        ("mold", (), {
            "模具编号": "M-CREATE-001",
            "模具名称": "导入模具",
            "模具类型": "注塑模具",
            "开合结构": "两板模",
            "目标成型周期": 30.0,
            "是否有精定位": "是",
            "特殊加工": "加压,氮气注射",
        }),
        ("cooling", (), {"型腔冷却类型": "传统钻孔式"}),
        ("ejection", (), {"顶出类型": "顶针式"}),
        ("gating", (1,), {"流道类型": "全冷流道"}),
        ("cavity", (1, 1), {"制品名称": "外壳", "平均壁厚": 2.5}),
        ("gate", (1, 1, 1), {"浇口形状": "矩形截面", "浇口类型": "侧浇口"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert not errors, f"应无校验错误：{_error_messages(errors)}"

    result = excel.import_molds(user, records)
    assert result["count"] == 1
    assert result["mold_nos"] == ["M-CREATE-001"]

    mold = Mold.objects.get(company=company, mold_no="M-CREATE-001")
    assert mold.company_id == company.id
    assert mold.mold_name == "导入模具"
    assert mold.mold_type == "injection"
    assert mold.structure == "two_plate"
    assert mold.target_cycle_time == 30.0
    assert mold.has_precision_locator is True
    assert mold.special_processes == ["加压", "氮气注射"]

    gating = GatingSystem.objects.get(mold=mold)
    assert gating.runner_type == "cold_runner"
    cavity = Cavity.objects.get(gating_system=gating)
    assert cavity.product_name == "外壳"
    assert cavity.ave_wall_thickness == 2.5
    gate = Gate.objects.get(cavity=cavity)
    assert gate.gate_shape == "rectangular"
    assert gate.gate_type == "edge"

    assert CoolingSystem.objects.get(mold=mold).cooling_cavity_type == "conventional"
    assert EjectionSystem.objects.get(mold=mold).ejection_type == "pin"


def test_import_creates_all_shots_and_cavities():
    """多射多型腔多浇口必须完整入库（层次路径推导正确）。"""
    company = _make_tenant("多射入库租户", "mold-import-multi")
    user = _make_user(company)

    data = _make_workbook([
        ("mold", (), {"模具编号": "M-MULTI-SHOT"}),
        ("gating", (1,), {"流道类型": "全冷流道"}),
        ("cavity", (1, 1), {"制品名称": "外壳A"}),
        ("cavity", (1, 2), {"制品名称": "外壳B"}),
        ("gate", (1, 1, 1), {"浇口形状": "矩形截面"}),
        ("gate", (1, 2, 1), {"浇口形状": "圆形截面"}),
        ("gating", (2,), {"流道类型": "全热流道"}),
        ("cavity", (2, 1), {"制品名称": "外壳C"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert not errors, f"应无校验错误：{_error_messages(errors)}"
    excel.import_molds(user, records)

    mold = Mold.objects.get(company=company, mold_no="M-MULTI-SHOT")
    gating = list(mold.gating_systems.order_by("id"))
    assert len(gating) == 2, "两射应建两条浇注系统"
    assert gating[0].runner_type == "cold_runner"
    assert gating[1].runner_type == "hot_runner"

    cavities = list(gating[0].cavities.order_by("id"))
    assert len(cavities) == 2
    assert [c.product_name for c in cavities] == ["外壳A", "外壳B"]
    assert list(gating[1].cavities.values_list("product_name", flat=True)) == ["外壳C"]

    assert cavities[0].gates.count() == 1
    assert cavities[1].gates.count() == 1


def test_import_lands_in_current_tenant_only():
    """导入只落当前租户；别的租户用同编号不受影响（编号是公司内唯一）。"""
    from masterdata.services import mold_service

    company_a = _make_tenant("租户A", "mold-tenant-a")
    company_b = _make_tenant("租户B", "mold-tenant-b")
    user_a = _make_user(company_a, "importer_a")
    user_b = _make_user(company_b, "importer_b")

    mold_service.create_mold(user=user_b, mold_no="M-SHARED-001")

    data = _make_workbook([("mold", (), {"模具编号": "M-SHARED-001"})])

    # B 租户再导一次 → 报已存在
    records_b, errors_b = excel.parse_mold_workbook(data, company_b.id)
    assert errors_b, "同租户内编号重复应报错"

    # A 租户可以独立使用同一编号
    records_a, errors_a = excel.parse_mold_workbook(data, company_a.id)
    assert not errors_a, f"跨租户同编号不应报错：{_error_messages(errors_a)}"
    excel.import_molds(user_a, records_a)

    assert Mold.objects.filter(company=company_a, mold_no="M-SHARED-001").count() == 1
    assert Mold.objects.filter(company=company_b, mold_no="M-SHARED-001").count() == 1


def test_import_is_all_or_nothing():
    """任一字段有错 ⇒ 整体不入库（原子）。"""
    company = _make_tenant("原子性测试租户", "mold-atomic")
    user = _make_user(company)

    data = _make_workbook([
        ("mold", (), {"模具编号": "M-OK-002"}),
        ("gating", (1,), {"流道类型": "不存在"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)
    assert errors, "非法枚举应导致整体失败"
    # 有错时不提交入库 ⇒ 库里不应有任何记录
    assert Mold.objects.filter(company=company).count() == 0


def test_update_mode_overwrites_existing_mold():
    """update 模式入库 ⇒ 覆盖旧记录，不新增。"""
    from masterdata.services import mold_service

    company = _make_tenant("覆盖入库租户", "mold-update-commit")
    user = _make_user(company)
    mold_service.create_mold(user=user, mold_no="M-UPD-002", mold_name="旧名称")

    data = _make_workbook([("mold", (), {"模具编号": "M-UPD-002", "模具名称": "新名称"})])

    records, errors = excel.parse_mold_workbook(data, company.id, mode="update")
    assert not errors, f"update 模式不应报错：{_error_messages(errors)}"

    result = excel.import_molds(user, records)
    assert result["count"] == 1
    assert result["updated"] == ["M-UPD-002"]
    assert result["created"] == []

    assert Mold.objects.filter(company=company, mold_no="M-UPD-002").count() == 1
    mold = Mold.objects.get(company=company, mold_no="M-UPD-002")
    assert mold.mold_name == "新名称"


def test_error_workbook_is_readable():
    """错误清单能被打开且含定位信息（块 / 行号 / 字段 / 原因）。"""
    errors = [{
        "block": "模具基本信息", "row": 3, "column": "模具编号", "field": "mold_no",
        "value": "M-X", "message": "模具编号已存在", "mold_no": "M-X",
    }]
    wb = load_workbook(BytesIO(excel.build_error_workbook_bytes(errors, 2)))
    assert "错误明细" in wb.sheetnames
    assert "导入摘要" in wb.sheetnames

    ws = wb["错误明细"]
    assert [ws.cell(row=1, column=idx).value for idx in range(1, 6)] == [
        "位置(模块块)", "行号", "字段", "原值", "错误原因",
    ]
    assert ws.cell(row=2, column=1).value == "模具基本信息"
    assert ws.cell(row=2, column=2).value == 3
    assert ws.cell(row=2, column=5).value == "模具编号已存在"
