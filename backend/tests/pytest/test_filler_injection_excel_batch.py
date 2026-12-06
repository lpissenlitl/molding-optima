# -*- coding: utf-8 -*-
r"""填充物 / 注塑机 Excel 批量导入 / 导出护栏（宽表结构）。

覆盖六组口径：

- **A 组 · 规范**：列组树、表头唯一且带组前缀、唯一键必填。
- **B 组 · 模板**：表头行 / 填写说明页 / 枚举字典页 / 枚举列整列下拉。
- **C 组 · 分层解析**：一行一条填充物；注塑机的机台 + 射台行分层。
- **D 组 · 校验**：缺工作表 / 错表头 / 缺列 / 唯一键重复 / 必填缺失 / 枚举非法。
- **E 组 · 往返**：导出多条 → 再按同一格式导入解析 ⇒ 数据完全一致。
- **F 组 · 入库**：批量新建、覆盖更新（以传入为准）、租户隔离。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_filler_injection_excel_batch.py -q
"""
import os
from io import BytesIO

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from extensions.exceptions import BizException  # noqa: E402
from identity.models import Company, User  # noqa: E402
from masterdata.models import Filler, InjectionMoldingMachine  # noqa: E402
from masterdata.services.excel import filler_excel_service as filler_service  # noqa: E402
from masterdata.services.excel import filler_excel_spec as filler_spec  # noqa: E402
from masterdata.services.excel import injection_excel_service as injection_service  # noqa: E402
from masterdata.services.excel import injection_excel_spec as injection_spec  # noqa: E402

pytestmark = pytest.mark.django_db

# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------

FILLER_HEADER_INDEX = {item.header: item.index for item in filler_spec.BATCH_COLUMNS}
INJECTION_HEADER_INDEX = {item.header: item.index for item in injection_spec.BATCH_COLUMNS}

FILLER_NAME = "填充物-名称"
FILLER_ABBREVIATION = "填充物-缩写"
FILLER_SHAPE = "填充物-形状"
FILLER_DENSITY = "填充物-密度"

MACHINE_DEVICE_NO = "机台-设备编号"
MACHINE_BRAND = "机台-品牌"
MACHINE_COMM = "机台-是否支持通讯"
MACHINE_IP = "机台-通讯 IP"
MACHINE_DATE = "机台-投产日期"

UNIT_CODE = "射台-射台编号"
UNIT_DIAMETER = "射台-螺杆直径"


def _make_tenant(name="导入测试租户", slug="excel-import-test"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="importer"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="导入测试",
        is_active=True,
    )


def _make_workbook(rows, spec, header_index, sheet_title=None, headers=None):
    """构造只含宽表的 xlsx 字节。

    ``rows`` 每项为 ``{表头文本: 值}``，未给出的列留空。
    ``headers`` 可定制表头（用于「删列 / 加列」等异常场景）。
    """
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title or spec.DATA_SHEET_TITLE

    column_headers = list(headers) if headers is not None else list(header_index)
    index_map = {}
    next_index = len(header_index) + 1
    for header in column_headers:
        if header in header_index:
            index_map[header] = header_index[header]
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


def _filler_workbook(rows, **kwargs):
    return _make_workbook(rows, filler_spec, FILLER_HEADER_INDEX, **kwargs)


def _injection_workbook(rows, **kwargs):
    return _make_workbook(rows, injection_spec, INJECTION_HEADER_INDEX, **kwargs)


def _filler_row(name=None, **extra):
    row = {}
    if name is not None:
        row[FILLER_NAME] = name
    row.update(extra)
    return row


def _machine_row(device_no=None, **extra):
    row = {}
    if device_no is not None:
        row[MACHINE_DEVICE_NO] = device_no
    row.update(extra)
    return row


# ---------------------------------------------------------------------------
# A 组 · 规范（填充物）
# ---------------------------------------------------------------------------

def test_填充物只有一个列组且为根组():
    assert len(filler_spec.BATCH_GROUPS) == 1
    group = filler_spec.BATCH_GROUPS[0]
    assert group.key == "filler"
    assert group.parent == ""
    assert group.many is True


def test_填充物表头唯一且都带组前缀():
    headers = [item.header for item in filler_spec.BATCH_COLUMNS]
    assert len(headers) == len(set(headers))
    for column in filler_spec.GROUP_BY_KEY["filler"].columns:
        assert f"填充物-{column.label}" in headers


def test_填充物唯一键为名称且必填():
    columns = {col.key: col for col in filler_spec.GROUP_BY_KEY["filler"].columns}
    assert columns["name"].required is True
    assert filler_spec.SCHEMA.key_fields == ("name",)
    assert filler_spec.SCHEMA.require_root_per_row is True


# ---------------------------------------------------------------------------
# A 组 · 规范（注塑机）
# ---------------------------------------------------------------------------

def test_注塑机两个列组且射台为1对多():
    assert [group.key for group in injection_spec.BATCH_GROUPS] == [
        "machine", "injection_unit",
    ]
    roots = [group for group in injection_spec.BATCH_GROUPS if not group.parent]
    assert len(roots) == 1
    assert roots[0].key == "machine"

    unit_group = injection_spec.GROUP_BY_KEY["injection_unit"]
    assert unit_group.parent == "machine"
    assert unit_group.many is True


def test_注塑机唯一键为设备编号且必填():
    columns = {col.key: col for col in injection_spec.GROUP_BY_KEY["machine"].columns}
    assert columns["device_no"].required is True
    assert injection_spec.SCHEMA.key_fields == ("device_no",)
    # 射台续行要沿用机台 ⇒ 不能开「根组每行必填」
    assert injection_spec.SCHEMA.require_root_per_row is False

    unit_columns = {col.key: col for col in injection_spec.GROUP_BY_KEY["injection_unit"].columns}
    assert unit_columns["unit_code"].required is True


def test_注塑机枚举列按文本处理避免改写库里数据():
    """前端下拉词表与模型 choices 已漂移 ⇒ 枚举列不能套模型词表。"""
    machine_columns = {col.key: col for col in injection_spec.GROUP_BY_KEY["machine"].columns}
    for key in ("communication_protocol", "clamping_type", "ejection_type", "ejection_mode"):
        assert machine_columns[key].type == filler_spec.TEXT


# ---------------------------------------------------------------------------
# B 组 · 模板
# ---------------------------------------------------------------------------

def test_填充物模板含数据表_说明页_字典页():
    wb = load_workbook(BytesIO(filler_service.build_template_bytes()))
    assert filler_spec.DATA_SHEET_TITLE in wb.sheetnames
    assert filler_spec.INSTRUCTION_SHEET_TITLE in wb.sheetnames
    assert filler_spec.DICT_SHEET_TITLE in wb.sheetnames


def test_填充物模板表头与规范一致():
    wb = load_workbook(BytesIO(filler_service.build_template_bytes()))
    ws = wb[filler_spec.DATA_SHEET_TITLE]
    headers = [
        ws.cell(row=1, column=index).value
        for index in range(1, len(filler_spec.BATCH_COLUMNS) + 1)
    ]
    assert headers == [item.header for item in filler_spec.BATCH_COLUMNS]


def test_填充物模板枚举列挂整列下拉():
    wb = load_workbook(BytesIO(filler_service.build_template_bytes()))
    ws = wb[filler_spec.DATA_SHEET_TITLE]
    formulas = [dv.formula1 for dv in ws.data_validations.dataValidation]
    assert any("纤维状" in formula for formula in formulas)


def test_填充物模板说明页写明唯一标识():
    wb = load_workbook(BytesIO(filler_service.build_template_bytes()))
    ws = wb[filler_spec.INSTRUCTION_SHEET_TITLE]
    text = "\n".join(
        " ".join(str(cell.value) for cell in row if cell.value is not None)
        for row in ws.iter_rows()
    )
    assert "唯一标识" in text
    assert "填充物-名称" in text


def test_注塑机模板含三页且表头一致():
    wb = load_workbook(BytesIO(injection_service.build_template_bytes()))
    assert injection_spec.DATA_SHEET_TITLE in wb.sheetnames
    assert injection_spec.INSTRUCTION_SHEET_TITLE in wb.sheetnames
    assert injection_spec.DICT_SHEET_TITLE in wb.sheetnames

    ws = wb[injection_spec.DATA_SHEET_TITLE]
    headers = [
        ws.cell(row=1, column=index).value
        for index in range(1, len(injection_spec.BATCH_COLUMNS) + 1)
    ]
    assert headers == [item.header for item in injection_spec.BATCH_COLUMNS]


# ---------------------------------------------------------------------------
# C 组 · 分层解析（填充物）
# ---------------------------------------------------------------------------

def test_填充物一行一条():
    company = _make_tenant()
    data = _filler_workbook([
        _filler_row("玻璃纤维", **{FILLER_ABBREVIATION: "GF", FILLER_SHAPE: "纤维状"}),
        _filler_row("碳酸钙", **{FILLER_ABBREVIATION: "CaCO₃"}),
    ])
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert errors == []
    assert len(records) == 2
    assert records[0]["fields"]["name"] == "玻璃纤维"
    assert records[0]["fields"]["shape"] == "fibrous"
    assert records[1]["fields"]["name"] == "碳酸钙"


def test_填充物未填写的列为None():
    company = _make_tenant()
    data = _filler_workbook([_filler_row("玻璃纤维", **{FILLER_DENSITY: 2.65})])
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert errors == []
    assert records[0]["fields"]["density"] == 2.65
    assert records[0]["fields"]["color"] is None


# ---------------------------------------------------------------------------
# C 组 · 分层解析（注塑机）
# ---------------------------------------------------------------------------

def test_注塑机机台与射台同行():
    company = _make_tenant()
    data = _injection_workbook([
        _machine_row("SN001", **{MACHINE_BRAND: "海天", UNIT_CODE: "U1", UNIT_DIAMETER: 45}),
    ])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors == []
    assert len(records) == 1
    record = records[0]
    assert record["fields"]["device_no"] == "SN001"
    assert record["fields"]["brand"] == "海天"
    assert len(record["injection_units"]) == 1
    assert record["injection_units"][0]["unit_code"] == "U1"
    assert record["injection_units"][0]["screw_diameter"] == 45


def test_注塑机射台续行沿用上一行的机台():
    company = _make_tenant()
    data = _injection_workbook([
        _machine_row("SN001", **{MACHINE_BRAND: "海天", UNIT_CODE: "U1", UNIT_DIAMETER: 45}),
        _machine_row(None, **{UNIT_CODE: "U2", UNIT_DIAMETER: 40}),
    ])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors == []
    assert len(records) == 1
    assert len(records[0]["injection_units"]) == 2
    assert [u["unit_code"] for u in records[0]["injection_units"]] == ["U1", "U2"]


def test_注塑机机台列有值表示切换到新机台():
    company = _make_tenant()
    data = _injection_workbook([
        _machine_row("SN001", **{MACHINE_BRAND: "海天", UNIT_CODE: "U1"}),
        _machine_row("SN002", **{MACHINE_BRAND: "震雄", UNIT_CODE: "U2"}),
    ])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors == []
    assert len(records) == 2
    assert [r["fields"]["device_no"] for r in records] == ["SN001", "SN002"]
    assert [r["injection_units"][0]["unit_code"] for r in records] == ["U1", "U2"]


def test_注塑机日期与IP与布尔解析():
    company = _make_tenant()
    data = _injection_workbook([
        _machine_row("SN001", **{
            MACHINE_DATE: "2024-05-01",
            MACHINE_IP: "192.168.1.100",
            MACHINE_COMM: "是",
            UNIT_CODE: "U1",
        }),
    ])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors == []
    fields = records[0]["fields"]
    assert fields["commissioning_date"].isoformat() == "2024-05-01"
    assert fields["communication_ip"] == "192.168.1.100"
    assert fields["is_comm_enabled"] is True


def test_注塑机非法IP报错():
    company = _make_tenant()
    data = _injection_workbook([_machine_row("SN001", **{MACHINE_IP: "999.1.1.1"})])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "IPv4" in errors[0]["message"]


def test_注塑机非法日期报错():
    company = _make_tenant()
    data = _injection_workbook([_machine_row("SN001", **{MACHINE_DATE: "去年某天"})])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "日期格式" in errors[0]["message"]


# ---------------------------------------------------------------------------
# D 组 · 校验（填充物）
# ---------------------------------------------------------------------------

def test_填充物缺工作表报错():
    company = _make_tenant()
    data = _filler_workbook([_filler_row("玻璃纤维")], sheet_title="随便一张")
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert records == []
    assert errors and "缺少工作表" in errors[0]["message"]


def test_填充物错表头报错():
    company = _make_tenant()
    headers = list(FILLER_HEADER_INDEX)
    headers[headers.index(FILLER_NAME)] = "填充物-名称2"
    data = _filler_workbook([{"填充物-名称2": "玻璃纤维"}], headers=headers)
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert records == []
    assert errors and "不在模板中" in errors[0]["message"]


def test_填充物缺列报错():
    company = _make_tenant()
    headers = [h for h in FILLER_HEADER_INDEX if h != FILLER_NAME]
    data = _filler_workbook([{}], headers=headers)
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert records == []
    assert errors and "缺少列" in errors[0]["message"]


def test_填充物唯一键缺失报错():
    company = _make_tenant()
    data = _filler_workbook([_filler_row(None, **{FILLER_ABBREVIATION: "GF"})])
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "必填项不能为空" in errors[0]["message"]


def test_填充物漏填名称的行作废():
    """漏填名称的行**不会并到上一条记录上** —— 根组有值就自成一记录，
    由「名称」必填校验拦下，整行不参与导入。"""
    company = _make_tenant()
    data = _filler_workbook([
        _filler_row("玻璃纤维"),
        _filler_row(None, **{FILLER_ABBREVIATION: "TALC"}),
    ])
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "必填项不能为空" in errors[0]["message"]
    # 两条记录各占一行（第二条未被并到第一条上），但第二条被判无效
    assert len(records) == 2
    assert records[0]["valid"] is True
    assert records[1]["valid"] is False


def test_填充物文件内唯一键重复报错():
    company = _make_tenant()
    data = _filler_workbook([_filler_row("玻璃纤维"), _filler_row("玻璃纤维")])
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "重复出现" in errors[0]["message"]
    assert records[0]["valid"] is True
    assert records[1]["valid"] is False


def test_填充物库内唯一键重复_create模式报错():
    company = _make_tenant()
    Filler.objects.create(company=company, name="玻璃纤维")
    data = _filler_workbook([_filler_row("玻璃纤维")])
    records, errors = filler_service.parse_workbook(data, company_id=company.id, mode="create")
    assert errors
    assert "已存在" in errors[0]["message"]
    assert records[0]["valid"] is False


def test_填充物库内唯一键重复_update模式记为覆盖():
    company = _make_tenant()
    existing = Filler.objects.create(company=company, name="玻璃纤维")
    data = _filler_workbook([_filler_row("玻璃纤维")])
    records, errors = filler_service.parse_workbook(data, company_id=company.id, mode="update")
    assert errors == []
    assert records[0]["exists"] is True
    assert records[0]["filler_id"] == existing.id


def test_填充物枚举非法报错():
    company = _make_tenant()
    data = _filler_workbook([_filler_row("玻璃纤维", **{FILLER_SHAPE: "不存在的形状"})])
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "取值不在可选范围内" in errors[0]["message"]


def test_填充物形状接受前端的另一种写法():
    """模型写「球形」、前端下拉写「颗粒状」，两者都接受，落库统一存 code。"""
    company = _make_tenant()
    data = _filler_workbook([_filler_row("碳酸钙", **{FILLER_SHAPE: "颗粒状"})])
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert errors == []
    assert records[0]["fields"]["shape"] == "spherical"


def test_填充物模板示例的形状取值在下拉范围内():
    """模板示例本身必须能通过校验（不能给出下拉里没有的写法）。"""
    wb = load_workbook(BytesIO(filler_service.build_template_bytes()))
    ws = wb[filler_spec.INSTRUCTION_SHEET_TITLE]
    labels = {label for _, label in filler_spec.SHAPE_CHOICES}
    for row in ws.iter_rows():
        if row[0].value == "第 2 行":
            assert row[3].value in labels
            return
    pytest.fail("模板示例里没有找到「第 2 行」")


def test_填充物数值列非法值报错():
    company = _make_tenant()
    data = _filler_workbook([_filler_row("玻璃纤维", **{FILLER_DENSITY: "两克"})])
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "必须是数字" in errors[0]["message"]


def test_填充物错误条目带填充物标识():
    company = _make_tenant()
    data = _filler_workbook([_filler_row("玻璃纤维", **{FILLER_DENSITY: "两克"})])
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert errors[0]["filler_name"] == "玻璃纤维"


# ---------------------------------------------------------------------------
# D 组 · 校验（注塑机）
# ---------------------------------------------------------------------------

def test_注塑机射台出现在机台之前报错():
    """第一行只有射台列、没有机台列 ⇒ 射台没有归属，报错而不是被丢弃。"""
    company = _make_tenant()
    data = _injection_workbook([_machine_row(None, **{UNIT_CODE: "U1"})])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "请先填写机台基本信息" in errors[0]["message"]
    assert records == []


def test_注塑机换机台时漏填设备编号报错():
    """机台列填了值就表示「切换到新机台」，此时设备编号必须重填。"""
    company = _make_tenant()
    data = _injection_workbook([
        _machine_row("SN001", **{MACHINE_BRAND: "海天"}),
        _machine_row(None, **{MACHINE_BRAND: "震雄"}),
    ])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "必填项不能为空" in errors[0]["message"]


def test_注塑机射台漏填编号报错():
    company = _make_tenant()
    data = _injection_workbook([_machine_row("SN001", **{UNIT_DIAMETER: 45})])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "必填项不能为空" in errors[0]["message"]


def test_注塑机文件内唯一键重复报错():
    company = _make_tenant()
    data = _injection_workbook([
        _machine_row("SN001", **{UNIT_CODE: "U1"}),
        _machine_row("SN001", **{UNIT_CODE: "U2"}),
    ])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "重复出现" in errors[0]["message"]
    assert records[0]["valid"] is True
    assert records[1]["valid"] is False


def test_注塑机库内唯一键重复_update模式记为覆盖():
    company = _make_tenant()
    existing = InjectionMoldingMachine.objects.create(company=company, device_no="SN001")
    data = _injection_workbook([_machine_row("SN001")])
    records, errors = injection_service.parse_workbook(data, company_id=company.id, mode="update")
    assert errors == []
    assert records[0]["exists"] is True
    assert records[0]["machine_id"] == existing.id


def test_注塑机错误条目带设备编号():
    company = _make_tenant()
    data = _injection_workbook([_machine_row("SN001", **{MACHINE_IP: "999.1.1.1"})])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors[0]["device_no"] == "SN001"


# ---------------------------------------------------------------------------
# E 组 · 往返
# ---------------------------------------------------------------------------

def test_填充物导出后再解析数据一致():
    company = _make_tenant()
    filler = Filler.objects.create(
        company=company,
        name="玻璃纤维",
        abbreviation="GF",
        category="增强纤维",
        shape="fibrous",
        density=2.65,
    )
    from masterdata.services import filler_service as filler_biz

    detail = filler_biz.get_filler_info(company.id, filler.id)
    exported = filler_service.build_export_bytes([detail])

    records, errors = filler_service.parse_workbook(exported, company_id=company.id, mode="update")
    assert errors == []
    assert len(records) == 1
    fields = records[0]["fields"]
    assert fields["name"] == "玻璃纤维"
    assert fields["abbreviation"] == "GF"
    assert fields["shape"] == "fibrous"
    assert fields["density"] == 2.65


def test_注塑机导出后再解析数据一致():
    company = _make_tenant()
    machine = InjectionMoldingMachine.objects.create(
        company=company,
        device_no="SN001",
        brand="海天",
        commissioning_date="2024-05-01",
    )
    machine.injection_units.create(unit_code="U1", screw_diameter=45.0)
    machine.injection_units.create(unit_code="U2", screw_diameter=40.0)

    from masterdata.services import injection_service as injection_biz

    detail = injection_biz.get_injection_machine_info(company.id, machine.id)
    exported = injection_service.build_export_bytes([detail])

    records, errors = injection_service.parse_workbook(exported, company_id=company.id, mode="update")
    assert errors == []
    assert len(records) == 1
    record = records[0]
    assert record["fields"]["device_no"] == "SN001"
    assert record["fields"]["brand"] == "海天"
    assert record["fields"]["commissioning_date"].isoformat() == "2024-05-01"
    assert [u["unit_code"] for u in record["injection_units"]] == ["U1", "U2"]
    assert record["injection_units"][0]["screw_diameter"] == 45.0


def test_注塑机导出多台多射台后行数正确():
    company = _make_tenant()
    first = InjectionMoldingMachine.objects.create(company=company, device_no="SN001")
    first.injection_units.create(unit_code="U1")
    first.injection_units.create(unit_code="U2")
    second = InjectionMoldingMachine.objects.create(company=company, device_no="SN002")
    second.injection_units.create(unit_code="U3")

    from masterdata.services import injection_service as injection_biz

    details = [
        injection_biz.get_injection_machine_info(company.id, first.id),
        injection_biz.get_injection_machine_info(company.id, second.id),
    ]
    exported = injection_service.build_export_bytes(details)

    wb = load_workbook(BytesIO(exported))
    ws = wb[injection_spec.DATA_SHEET_TITLE]
    assert ws.max_row == injection_spec.DATA_START_ROW + 2  # 表头 + 3 行射台

    records, errors = injection_service.parse_workbook(exported, company_id=company.id, mode="update")
    assert errors == []
    assert len(records) == 2
    assert [len(r["injection_units"]) for r in records] == [2, 1]


def test_注塑机默认一台机台一个射台():
    """默认 1:1 —— 一台机台只写一个射台 ⇒ 恰好一个射台（不是 0 个、也不是多个）。"""
    company = _make_tenant()
    data = _injection_workbook([
        _machine_row("SN001", **{MACHINE_BRAND: "海天", UNIT_CODE: "U1", UNIT_DIAMETER: 45}),
    ])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors == []
    assert len(records) == 1
    assert len(records[0]["injection_units"]) == 1
    assert records[0]["injection_units"][0]["unit_code"] == "U1"


def test_注塑机没有射台的机台导出时不被丢掉():
    """射台与机台 1:N —— 一台机台一个射台都没写时，导出仍占一行，整台机台不能消失。"""
    company = _make_tenant()
    machine = InjectionMoldingMachine.objects.create(company=company, device_no="SN001")
    assert machine.injection_units.count() == 0

    from masterdata.services import injection_service as injection_biz

    detail = injection_biz.get_injection_machine_info(company.id, machine.id)
    exported = injection_service.build_export_bytes([detail])

    wb = load_workbook(BytesIO(exported))
    ws = wb[injection_spec.DATA_SHEET_TITLE]
    assert ws.max_row == injection_spec.DATA_START_ROW  # 表头 + 1 行机台

    records, errors = injection_service.parse_workbook(exported, company_id=company.id, mode="update")
    assert errors == []
    assert len(records) == 1
    assert records[0]["fields"]["device_no"] == "SN001"
    assert records[0]["injection_units"] == []


# ---------------------------------------------------------------------------
# F 组 · 入库
# ---------------------------------------------------------------------------

def test_填充物入库_新建():
    company = _make_tenant()
    user = _make_user(company)
    data = _filler_workbook([
        _filler_row("玻璃纤维", **{FILLER_ABBREVIATION: "GF", FILLER_SHAPE: "纤维状", FILLER_DENSITY: 2.65}),
    ])
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert errors == []

    result = filler_service.import_fillers(user, records)
    assert result["count"] == 1
    assert result["created"] == ["玻璃纤维"]

    filler = Filler.objects.get(name="玻璃纤维")
    assert filler.abbreviation == "GF"
    assert filler.shape == "fibrous"
    assert filler.density == 2.65
    assert filler.company_id == company.id


def test_填充物入库_覆盖更新以文件为准():
    company = _make_tenant()
    user = _make_user(company)
    filler = Filler.objects.create(
        company=company, name="玻璃纤维", abbreviation="GF", color="白色", density=2.5,
    )

    data = _filler_workbook([_filler_row("玻璃纤维", **{FILLER_DENSITY: 2.65})])
    records, errors = filler_service.parse_workbook(data, company_id=company.id, mode="update")
    assert errors == []

    result = filler_service.import_fillers(user, records)
    assert result["updated"] == ["玻璃纤维"]

    filler.refresh_from_db()
    assert filler.density == 2.65
    # 文件里没填的字段被清空（以传入为准）
    assert filler.abbreviation is None
    assert filler.color is None


def test_填充物入库_租户隔离():
    company_a = _make_tenant(name="甲租户", slug="filler-a")
    company_b = _make_tenant(name="乙租户", slug="filler-b")
    user_b = _make_user(company_b, username="filler_b_user")
    Filler.objects.create(company=company_a, name="玻璃纤维")

    data = _filler_workbook([_filler_row("玻璃纤维")])
    records, errors = filler_service.parse_workbook(data, company_id=company_b.id)
    assert errors == []
    filler_service.import_fillers(user_b, records)

    assert Filler.objects.filter(name="玻璃纤维").count() == 2


def test_填充物入库_唯一键冲突时报错且不写库():
    company = _make_tenant()
    user = _make_user(company)
    Filler.objects.create(company=company, name="玻璃纤维")

    data = _filler_workbook([_filler_row("玻璃纤维")])
    records, errors = filler_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert Filler.objects.filter(name="玻璃纤维").count() == 1


def test_注塑机入库_新建机台与射台():
    company = _make_tenant()
    user = _make_user(company)
    data = _injection_workbook([
        _machine_row("SN001", **{MACHINE_BRAND: "海天", UNIT_CODE: "U1", UNIT_DIAMETER: 45}),
        _machine_row(None, **{UNIT_CODE: "U2", UNIT_DIAMETER: 40}),
    ])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors == []

    result = injection_service.import_machines(user, records)
    assert result["count"] == 1
    assert result["created"] == ["SN001"]

    machine = InjectionMoldingMachine.objects.get(device_no="SN001")
    assert machine.brand == "海天"
    assert machine.company_id == company.id
    assert machine.injection_units.count() == 2
    assert list(
        machine.injection_units.order_by("id").values_list("unit_code", flat=True)
    ) == ["U1", "U2"]


def test_注塑机入库_覆盖更新时射台按位置重建():
    company = _make_tenant()
    user = _make_user(company)
    machine = InjectionMoldingMachine.objects.create(
        company=company, device_no="SN001", brand="旧品牌",
    )
    machine.injection_units.create(unit_code="U1", screw_diameter=45.0)
    machine.injection_units.create(unit_code="U2", screw_diameter=40.0)

    data = _injection_workbook([
        _machine_row("SN001", **{UNIT_CODE: "U1", UNIT_DIAMETER: 50}),
    ])
    records, errors = injection_service.parse_workbook(data, company_id=company.id, mode="update")
    assert errors == []

    injection_service.import_machines(user, records)

    machine.refresh_from_db()
    # 文件里没填的机台字段被清空（以传入为准）
    assert machine.brand is None
    # 射台按位置重建：文件里第 1 个射台覆盖旧第 1 个，多余的旧射台被删
    assert machine.injection_units.count() == 1
    unit = machine.injection_units.first()
    assert unit.unit_code == "U1"
    assert unit.screw_diameter == 50.0


def test_注塑机入库_覆盖更新时没有射台行等于清空射台():
    company = _make_tenant()
    user = _make_user(company)
    machine = InjectionMoldingMachine.objects.create(company=company, device_no="SN001")
    machine.injection_units.create(unit_code="U1")

    data = _injection_workbook([_machine_row("SN001")])
    records, errors = injection_service.parse_workbook(data, company_id=company.id, mode="update")
    assert errors == []

    injection_service.import_machines(user, records)
    assert machine.injection_units.count() == 0


def test_注塑机新建缺射台在校验阶段报错():
    """射台是注塑机的最小结构 —— 新建时没有射台行 ⇒ 校验阶段就报错（带行号定位）。

    与模具「新建必带最小浇注结构」是同一条原则；射台编号必填，建不出空壳，
    所以这里是拒绝而不是兜底建空射台。
    """
    company = _make_tenant()
    data = _injection_workbook([_machine_row("SN001", **{MACHINE_BRAND: "海天"})])
    records, errors = injection_service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "至少要有一个射台" in errors[0]["message"]
    assert errors[0]["block"] == injection_spec.GROUP_BY_KEY["injection_unit"].title
    assert errors[0]["device_no"] == "SN001"
    assert records[0]["valid"] is False


def test_注塑机覆盖更新时没有射台行不报缺射台错误():
    """覆盖更新以传入为准 —— 没有射台行 = 清空原有射台，不算错误。"""
    company = _make_tenant()
    machine = InjectionMoldingMachine.objects.create(company=company, device_no="SN001")
    machine.injection_units.create(unit_code="U1")

    data = _injection_workbook([_machine_row("SN001")])
    records, errors = injection_service.parse_workbook(data, company_id=company.id, mode="update")
    assert errors == []


def test_注塑机service层新建缺射台被拒绝():
    """单条 API 与 Excel 导入同一条规则：新建注塑机至少要有一个射台。"""
    from masterdata.services import injection_service as injection_biz

    company = _make_tenant()
    with pytest.raises(BizException) as excinfo:
        injection_biz.create_injection_machine(
            company_id=company.id,
            organization_id=None,
            device_no="SN001",
        )
    assert "至少要有一个射台" in str(excinfo.value)
    assert InjectionMoldingMachine.objects.filter(device_no="SN001").count() == 0


def test_注塑机入库_租户隔离():
    company_a = _make_tenant(name="甲租户", slug="machine-a")
    company_b = _make_tenant(name="乙租户", slug="machine-b")
    user_b = _make_user(company_b, username="machine_b_user")
    InjectionMoldingMachine.objects.create(company=company_a, device_no="SN001")

    data = _injection_workbook([_machine_row("SN001", **{UNIT_CODE: "U1"})])
    records, errors = injection_service.parse_workbook(data, company_id=company_b.id)
    assert errors == []
    injection_service.import_machines(user_b, records)

    assert InjectionMoldingMachine.objects.filter(device_no="SN001").count() == 2
