# -*- coding: utf-8 -*-
r"""模具 Excel 批量导入 / 导出护栏（宽表结构）。

覆盖六组口径：

- **A 组 · 规范**：六个列组、表头唯一且带组前缀（区分同名字段）。
- **B 组 · 模板**：表头行 / 填写说明页 / 枚举字典页 / 枚举列整列下拉。
- **C 组 · 分层解析**：1-1-1、1-1-3、1-2-(5,3)、多套模具、型腔无浇口、
  浇注无型腔、续行继承父级。
- **D 组 · 校验**：缺工作表 / 错表头 / 缺列 / 文件内编号重复 / 库内编号重复 /
  浇口缺型腔 / 型腔缺浇注 / 枚举非法 / 模具编号缺失。
- **E 组 · 往返**：导出多套 → 再按同一格式导入解析 ⇒ 数据完全一致。
- **F 组 · 入库**：批量新建、覆盖更新、租户隔离。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_mold_excel_batch.py -q
"""
import os
from io import BytesIO

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from identity.models import Company, User  # noqa: E402
from masterdata.models import Mold  # noqa: E402
from masterdata.services.excel import mold_excel_batch_service as batch  # noqa: E402
from masterdata.services.excel import mold_excel_batch_spec as spec  # noqa: E402

pytestmark = pytest.mark.django_db

# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------

HEADER_INDEX = {item.header: item.index for item in spec.BATCH_COLUMNS}

MOLD_NO = "模具-模具编号"
MOLD_NAME = "模具-模具名称"
MOLD_TYPE = "模具-模具类型"
COOLING_CIRCUIT = "冷却-型腔冷却回路数量"
EJECTION_STROKE = "顶出-顶出行程"
RUNNER_TYPE = "浇注-流道类型"
PRODUCT_NAME = "型腔-制品名称"
CAVITY_COUNT = "型腔-型腔数量"
GATE_SHAPE = "浇口-浇口形状"
GATE_TYPE = "浇口-浇口类型"
GATE_COUNT = "浇口-浇口数量"


def _make_tenant(name="批量导入测试租户", slug="mold-batch-import-test"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="mold_batch_importer"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="批量导入测试",
        is_active=True,
    )


def _make_workbook(rows, sheet_title=None, headers=None):
    """构造只含宽表的 xlsx 字节。

    ``rows`` 每项为 ``{表头文本: 值}``，未给出的列留空。
    ``headers`` 可定制表头（用于「删列 / 加列」等异常场景）。
    """
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title or spec.DATA_SHEET_TITLE

    column_headers = list(headers) if headers is not None else list(HEADER_INDEX)
    index_map = {}
    next_index = len(spec.BATCH_COLUMNS) + 1
    for header in column_headers:
        if header in HEADER_INDEX:
            index_map[header] = HEADER_INDEX[header]
        else:
            index_map[header] = next_index
            next_index += 1

    for header in column_headers:
        ws.cell(row=1, column=index_map[header], value=header)

    for offset, row_values in enumerate(rows):
        row_idx = spec.DATA_START_ROW + offset
        for header, value in row_values.items():
            ws.cell(row=row_idx, column=index_map[header], value=value)

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _row(mold_no=None, runner_type=None, product_name=None, gate_shape=None, **extra):
    """按「层级切换」规则拼一行。

    只把这一行真正出现的层写进字典 —— 传 None 即表示该层留空、沿用上一行。
    """
    row = {}
    if mold_no is not None:
        row[MOLD_NO] = mold_no
    if runner_type is not None:
        row[RUNNER_TYPE] = runner_type
    if product_name is not None:
        row[PRODUCT_NAME] = product_name
    if gate_shape is not None:
        row[GATE_SHAPE] = gate_shape
    row.update(extra)
    return row


def _sample_mold_data(mold_no="M-001"):
    """一套完整模具的详情数据（枚举用 code，与库内存法一致）。"""
    return {
        "mold_no": mold_no,
        "mold_name": "外壳模具",
        "mold_type": "injection",
        "status": "设计中",
        "shot_count": 1,
        "cavity_count": 2,
        "cooling_system": {"cooling_cavity_circuit_count": 2},
        "ejection_system": {"ejection_stroke": 120},
        "gating_systems": [
            {
                "runner_type": "cold_runner",
                "cavities": [
                    {
                        "product_name": "外壳",
                        "cavity_count_per_shot": 1,
                        "gates": [
                            {"gate_shape": "rectangular", "gate_type": "edge", "gate_count": 2},
                            {"gate_shape": "circular", "gate_type": "pin", "gate_count": 1},
                        ],
                    },
                    {
                        "product_name": "内框",
                        "cavity_count_per_shot": 1,
                        "gates": [
                            {"gate_shape": "rectangular", "gate_type": "tab", "gate_count": 1},
                        ],
                    },
                ],
            },
        ],
    }


def _parse(data, company_id=1, mode="create"):
    return batch.parse_batch_workbook(data, company_id=company_id, mode=mode)


# ---------------------------------------------------------------------------
# A 组 · 规范
# ---------------------------------------------------------------------------

def test_batch_spec_has_six_groups():
    assert spec.GROUP_ORDER == ("mold", "cooling", "ejection", "gating", "cavity", "gate")


def test_batch_headers_are_unique():
    headers = [item.header for item in spec.BATCH_COLUMNS]
    assert len(headers) == len(set(headers))


def test_batch_column_count_matches_source_spec():
    """宽表列数 = 六组列数之和（与块状结构同源，不允许漂移）。"""
    from masterdata.services.excel import mold_excel_spec as base

    expected = (
        len(base.MOLD_COLUMNS)
        + len(base.COOLING_COLUMNS)
        + len(base.EJECTION_COLUMNS)
        + len(base.GATING_COLUMNS)
        + len(base.CAVITY_COLUMNS)
        + len(base.GATE_COLUMNS)
    )
    assert len(spec.BATCH_COLUMNS) == expected


def test_duplicate_labels_disambiguated_by_group_prefix():
    """模具有「型腔数量」、型腔也有「型腔数量」→ 前缀必须把它们区分开。"""
    headers = {item.header for item in spec.BATCH_COLUMNS}
    assert "模具-型腔数量" in headers
    assert "型腔-型腔数量" in headers


def test_batch_column_index_is_continuous():
    indexes = [item.index for item in spec.BATCH_COLUMNS]
    assert indexes == list(range(1, len(indexes) + 1))


# ---------------------------------------------------------------------------
# B 组 · 模板
# ---------------------------------------------------------------------------

def test_template_has_all_sheets():
    wb = load_workbook(BytesIO(batch.build_batch_template_bytes()))
    assert spec.DATA_SHEET_TITLE in wb.sheetnames
    assert spec.INSTRUCTION_SHEET_TITLE in wb.sheetnames
    assert spec.DICT_SHEET_TITLE in wb.sheetnames


def test_template_header_matches_spec():
    wb = load_workbook(BytesIO(batch.build_batch_template_bytes()))
    ws = wb[spec.DATA_SHEET_TITLE]
    for item in spec.BATCH_COLUMNS:
        assert ws.cell(row=1, column=item.index).value == item.header


def test_template_has_enum_validations():
    """枚举列整列挂下拉（宽表一个字段独占一列，可选值天然一致）。"""
    from masterdata.services.excel import mold_excel_spec as base

    wb = load_workbook(BytesIO(batch.build_batch_template_bytes()))
    ws = wb[spec.DATA_SHEET_TITLE]
    enum_count = sum(
        1 for item in spec.BATCH_COLUMNS if item.column.type == base.ENUM
    )
    assert enum_count > 0
    assert len(ws.data_validations.dataValidation) == enum_count


def test_template_data_rows_are_empty():
    wb = load_workbook(BytesIO(batch.build_batch_template_bytes()))
    ws = wb[spec.DATA_SHEET_TITLE]
    assert (ws.max_row or 1) == 1


# ---------------------------------------------------------------------------
# C 组 · 分层解析
# ---------------------------------------------------------------------------

def test_single_row_full_hierarchy():
    """一行填全 ⇒ 1 模具 / 1 射 / 1 型腔 / 1 浇口。"""
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面"),
    ]))
    assert errors == []
    assert len(records) == 1
    record = records[0]
    assert record["mold_no"] == "M-001"
    assert record["fields"]["mold_no"] == "M-001"
    assert len(record["gating_systems"]) == 1
    assert record["gating_systems"][0]["runner_type"] == "cold_runner"
    cavities = record["gating_systems"][0]["cavities"]
    assert len(cavities) == 1
    assert cavities[0]["product_name"] == "外壳"
    assert len(cavities[0]["gates"]) == 1
    assert cavities[0]["gates"][0]["gate_shape"] == "rectangular"


def test_continuation_row_inherits_parent():
    """第 2 行只补浇口 ⇒ 沿用上一行的射与型腔。"""
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面"),
        _row(gate_shape="圆形截面"),
    ]))
    assert errors == []
    cavities = records[0]["gating_systems"][0]["cavities"]
    assert len(records[0]["gating_systems"]) == 1
    assert len(cavities) == 1
    assert len(cavities[0]["gates"]) == 2
    assert cavities[0]["gates"][1]["gate_shape"] == "circular"


def test_one_cavity_three_gates():
    """1 射 1 型腔 3 浇口 ⇒ 3 行。"""
    rows = [_row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面")]
    rows.append(_row(gate_shape="圆形截面"))
    rows.append(_row(gate_shape="矩形截面"))
    records, errors = _parse(_make_workbook(rows))
    assert errors == []
    cavities = records[0]["gating_systems"][0]["cavities"]
    assert len(cavities) == 1
    assert len(cavities[0]["gates"]) == 3


def test_two_cavities_with_different_gate_counts():
    """1 射 2 型腔（5 浇口 + 3 浇口）⇒ 8 行，型腔组在第 6 行切换。"""
    rows = [_row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面")]
    for _ in range(4):
        rows.append(_row(gate_shape="圆形截面"))
    # 换型腔：型腔组重新填；浇注组留空 ⇒ 仍是同一射
    rows.append(_row(product_name="内框", gate_shape="矩形截面"))
    for _ in range(2):
        rows.append(_row(gate_shape="圆形截面"))

    records, errors = _parse(_make_workbook(rows))
    assert errors == []
    gating = records[0]["gating_systems"]
    assert len(gating) == 1
    cavities = gating[0]["cavities"]
    assert len(cavities) == 2
    assert cavities[0]["product_name"] == "外壳"
    assert len(cavities[0]["gates"]) == 5
    assert cavities[1]["product_name"] == "内框"
    assert len(cavities[1]["gates"]) == 3


def test_two_shots():
    """2 射 ⇒ 浇注组切换处开新射。"""
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面"),
        _row(runner_type="全热流道", product_name="内框", gate_shape="圆形截面"),
    ]))
    assert errors == []
    gating = records[0]["gating_systems"]
    assert len(gating) == 2
    assert gating[0]["runner_type"] == "cold_runner"
    assert gating[1]["runner_type"] == "hot_runner"
    assert gating[1]["cavities"][0]["product_name"] == "内框"


def test_multiple_molds_in_one_file():
    """一张表放两套模具，各自独立。"""
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面"),
        _row(gate_shape="圆形截面"),
        _row(mold_no="M-002", runner_type="全热流道", product_name="外壳", gate_shape="圆形截面"),
    ]))
    assert errors == []
    assert len(records) == 2
    assert records[0]["mold_no"] == "M-001"
    assert records[1]["mold_no"] == "M-002"
    assert len(records[0]["gating_systems"][0]["cavities"][0]["gates"]) == 2
    assert len(records[1]["gating_systems"][0]["cavities"][0]["gates"]) == 1


def test_cavity_without_gate_is_kept():
    """型腔组有值、浇口组全空 ⇒ 型腔存在、其下无浇口（先建结构后补细节）。"""
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", runner_type="全冷流道", product_name="外壳"),
    ]))
    assert errors == []
    cavities = records[0]["gating_systems"][0]["cavities"]
    assert len(cavities) == 1
    assert cavities[0]["gates"] == []


def test_gating_without_cavity():
    """浇注组有值、型腔组全空 ⇒ 射存在、其下无型腔。"""
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", runner_type="全冷流道"),
    ]))
    assert errors == []
    gating = records[0]["gating_systems"]
    assert len(gating) == 1
    assert gating[0]["cavities"] == []


def test_mold_without_any_nested_structure():
    """只有基本信息 ⇒ 无射 / 型腔 / 浇口。"""
    records, errors = _parse(_make_workbook([
        {MOLD_NO: "M-001", MOLD_NAME: "模具A"},
    ]))
    assert errors == []
    assert len(records) == 1
    assert records[0]["gating_systems"] == []
    assert records[0]["cooling_system"] is None


def test_cooling_and_ejection_attached_to_mold():
    """冷却 / 顶出只在模具的第一行出现一次。"""
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面",
             **{COOLING_CIRCUIT: 2, EJECTION_STROKE: 120}),
        _row(gate_shape="圆形截面"),
    ]))
    assert errors == []
    assert records[0]["cooling_system"]["cooling_cavity_circuit_count"] == 2
    assert records[0]["ejection_system"]["ejection_stroke"] == 120


def test_blank_rows_are_skipped():
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面"),
        {},
        _row(gate_shape="圆形截面"),
    ]))
    assert errors == []
    assert len(records) == 1
    assert len(records[0]["gating_systems"][0]["cavities"][0]["gates"]) == 2


# ---------------------------------------------------------------------------
# D 组 · 校验
# ---------------------------------------------------------------------------

def test_missing_sheet_rejected():
    records, errors = _parse(_make_workbook([_row(mold_no="M-001")], sheet_title="随便"))
    assert records == []
    assert any("缺少工作表" in item["message"] for item in errors)


def test_unknown_header_rejected():
    headers = list(HEADER_INDEX) + ["我的备注列"]
    records, errors = _parse(_make_workbook([_row(mold_no="M-001")], headers=headers))
    assert records == []
    assert any("不在模板中" in item["message"] for item in errors)


def test_missing_column_rejected():
    headers = [item for item in HEADER_INDEX if item != GATE_SHAPE]
    records, errors = _parse(_make_workbook([_row(mold_no="M-001")], headers=headers))
    assert records == []
    assert any("缺少列" in item["message"] for item in errors)


def test_missing_mold_no_rejected():
    records, errors = _parse(_make_workbook([
        {MOLD_NAME: "没有编号的模具"},
    ]))
    assert errors
    assert any("必填" in item["message"] for item in errors)


def test_duplicate_mold_no_in_file_rejected():
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面"),
        _row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面"),
    ]))
    assert errors
    assert any("重复出现" in item["message"] for item in errors)


def test_existing_mold_no_rejected_in_create_mode():
    company = _make_tenant()
    Mold.objects.create(company=company, mold_no="M-001")
    records, errors = _parse(
        _make_workbook([_row(mold_no="M-001")]), company_id=company.id, mode="create",
    )
    assert errors
    assert any("已存在" in item["message"] for item in errors)


def test_existing_mold_no_marked_as_update_in_update_mode():
    company = _make_tenant()
    Mold.objects.create(company=company, mold_no="M-001")
    records, errors = _parse(
        _make_workbook([_row(mold_no="M-001")]), company_id=company.id, mode="update",
    )
    assert errors == []
    assert records[0]["exists"] is True
    assert records[0]["mold_id"] is not None


def test_gate_without_cavity_rejected():
    """浇口组有值但前面没有型腔 ⇒ 报错。"""
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", gate_shape="矩形截面"),
    ]))
    assert errors
    assert any("缺少所属型腔" in item["message"] for item in errors)


def test_cavity_without_gating_rejected():
    """型腔组有值但前面没有浇注系统 ⇒ 报错。"""
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", product_name="外壳"),
    ]))
    assert errors
    assert any("缺少所属浇注系统" in item["message"] for item in errors)


def test_invalid_enum_value_rejected():
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", runner_type="不存在的流道类型"),
    ]))
    assert errors
    assert any("不在可选范围内" in item["message"] for item in errors)


def test_invalid_number_rejected():
    records, errors = _parse(_make_workbook([
        _row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面",
             **{"浇口-浇口数量": "不是数字"}),
    ]))
    assert errors
    assert any("必须是整数" in item["message"] for item in errors)


def test_non_xlsx_rejected():
    records, errors = _parse(b"not an excel file")
    assert records == []
    assert errors


# ---------------------------------------------------------------------------
# E 组 · 往返一致性
# ---------------------------------------------------------------------------

def test_export_row_layout():
    """导出：样本模具有 2 型腔（2 + 1 浇口）⇒ 表头 + 3 行。

    只有每层的「第一行」带父级字段，后续行只补更细的组。
    """
    data = batch.build_batch_export_bytes([_sample_mold_data()])
    ws = load_workbook(BytesIO(data))[spec.DATA_SHEET_TITLE]
    assert ws.max_row == 4
    # 第 1 行：模具 + 射 + 型腔 + 浇口 齐全
    assert ws.cell(row=2, column=HEADER_INDEX[MOLD_NO]).value == "M-001"
    assert ws.cell(row=2, column=HEADER_INDEX[RUNNER_TYPE]).value == "全冷流道"
    assert ws.cell(row=2, column=HEADER_INDEX[PRODUCT_NAME]).value == "外壳"
    assert ws.cell(row=2, column=HEADER_INDEX[GATE_SHAPE]).value == "矩形截面"
    # 第 2 行：同一型腔的第 2 个浇口 ⇒ 只补浇口组
    assert ws.cell(row=3, column=HEADER_INDEX[MOLD_NO]).value is None
    assert ws.cell(row=3, column=HEADER_INDEX[RUNNER_TYPE]).value is None
    assert ws.cell(row=3, column=HEADER_INDEX[PRODUCT_NAME]).value is None
    assert ws.cell(row=3, column=HEADER_INDEX[GATE_SHAPE]).value == "圆形截面"
    # 第 3 行：换型腔（型腔组重新填，浇注组仍留空 ⇒ 同一射）
    assert ws.cell(row=4, column=HEADER_INDEX[RUNNER_TYPE]).value is None
    assert ws.cell(row=4, column=HEADER_INDEX[PRODUCT_NAME]).value == "内框"
    assert ws.cell(row=4, column=HEADER_INDEX[GATE_SHAPE]).value == "矩形截面"


def test_export_then_parse_preserves_structure():
    """导出 → 解析 ⇒ 数据完全一致（含枚举 code 与三层嵌套）。"""
    mold_data = _sample_mold_data()
    data = batch.build_batch_export_bytes([mold_data])
    records, errors = _parse(data)
    assert errors == []
    assert len(records) == 1
    record = records[0]
    assert record["fields"]["mold_no"] == "M-001"
    assert record["fields"]["mold_name"] == "外壳模具"
    assert record["fields"]["mold_type"] == "injection"
    assert record["fields"]["shot_count"] == 1
    assert record["cooling_system"]["cooling_cavity_circuit_count"] == 2
    assert record["ejection_system"]["ejection_stroke"] == 120
    gating = record["gating_systems"]
    assert len(gating) == 1
    assert gating[0]["runner_type"] == "cold_runner"
    cavities = gating[0]["cavities"]
    assert len(cavities) == 2
    assert cavities[0]["product_name"] == "外壳"
    assert cavities[0]["gates"][0]["gate_shape"] == "rectangular"
    assert cavities[0]["gates"][0]["gate_type"] == "edge"
    assert cavities[0]["gates"][0]["gate_count"] == 2
    assert cavities[0]["gates"][1]["gate_shape"] == "circular"
    assert cavities[1]["product_name"] == "内框"
    assert len(cavities[1]["gates"]) == 1


def test_export_multiple_molds_round_trip():
    """导出两套 → 解析 ⇒ 两套各自的嵌套完整。"""
    data = batch.build_batch_export_bytes([
        _sample_mold_data("M-001"),
        _sample_mold_data("M-002"),
    ])
    records, errors = _parse(data)
    assert errors == []
    assert [record["mold_no"] for record in records] == ["M-001", "M-002"]
    for record in records:
        assert len(record["gating_systems"]) == 1
        assert len(record["gating_systems"][0]["cavities"]) == 2


def test_export_mold_without_nested_structure():
    """只有基本信息的模具也能导出成宽表（不丢数据）。

    注意：导出入参是**模型字段名**（与宽表表头文本不是一回事）。
    """
    data = batch.build_batch_export_bytes([{"mold_no": "M-001", "mold_name": "模具A"}])
    ws = load_workbook(BytesIO(data))[spec.DATA_SHEET_TITLE]
    assert ws.max_row == 2
    records, errors = _parse(data)
    assert errors == []
    assert records[0]["fields"]["mold_name"] == "模具A"
    assert records[0]["gating_systems"] == []


# ---------------------------------------------------------------------------
# F 组 · 入库
# ---------------------------------------------------------------------------

def test_batch_import_creates_molds_with_nested_records():
    company = _make_tenant()
    user = _make_user(company)
    data = _make_workbook([
        _row(mold_no="M-001", runner_type="全冷流道", product_name="外壳", gate_shape="矩形截面"),
        _row(gate_shape="圆形截面"),
        _row(mold_no="M-002", runner_type="全热流道", product_name="内框", gate_shape="圆形截面"),
    ])
    records, errors = _parse(data, company_id=company.id)
    assert errors == []
    result = batch.import_batch_molds(user, records)
    assert result["count"] == 2
    assert sorted(result["created"]) == ["M-001", "M-002"]

    mold = Mold.objects.get(company=company, mold_no="M-001")
    assert mold.gating_systems.count() == 1
    gating = mold.gating_systems.first()
    assert gating.cavities.count() == 1
    assert gating.cavities.first().gates.count() == 2


def test_batch_import_update_mode_overwrites():
    company = _make_tenant()
    user = _make_user(company)
    Mold.objects.create(company=company, mold_no="M-001", mold_name="旧名字")
    data = _make_workbook([{MOLD_NO: "M-001", MOLD_NAME: "新名字"}])
    records, errors = _parse(data, company_id=company.id, mode="update")
    assert errors == []
    result = batch.import_batch_molds(user, records)
    assert result["updated"] == ["M-001"]
    mold = Mold.objects.get(company=company, mold_no="M-001")
    assert mold.mold_name == "新名字"


def test_batch_import_is_tenant_scoped():
    """A 公司导入的模具不影响 B 公司的同名模具。"""
    company_a = _make_tenant("公司A", "tenant-a-batch")
    company_b = _make_tenant("公司B", "tenant-b-batch")
    user_a = _make_user(company_a, username="importer_a")
    Mold.objects.create(company=company_b, mold_no="M-001", mold_name="B公司的")

    data = _make_workbook([{MOLD_NO: "M-001", MOLD_NAME: "A公司的"}])
    records, errors = _parse(data, company_id=company_a.id, mode="create")
    assert errors == []
    batch.import_batch_molds(user_a, records)

    assert Mold.objects.get(company=company_a, mold_no="M-001").mold_name == "A公司的"
    assert Mold.objects.get(company=company_b, mold_no="M-001").mold_name == "B公司的"
