# -*- coding: utf-8 -*-
r"""材料 Excel 批量导入 / 导出护栏（宽表结构）。

覆盖六组口径：

- **A 组 · 规范**：五个列组、表头唯一且带组前缀（区分同名字段）、唯一键两列必填。
- **B 组 · 模板**：表头行 / 填写说明页 / 枚举字典页 / 枚举列整列下拉。
- **C 组 · 分层解析**：一行一条材料、四个参数组 1:1、整组留空 = 没有该组参数。
- **D 组 · 校验**：缺工作表 / 错表头 / 缺列 / 文件内唯一键重复 / 库内唯一键重复 /
  枚举非法 / 唯一键缺失 / 漏填唯一键的行。
- **E 组 · 往返**：导出多条 → 再按同一格式导入解析 ⇒ 数据完全一致。
- **F 组 · 入库**：批量新建、覆盖更新（以传入为准）、租户隔离。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_polymer_excel_batch.py -q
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
from masterdata.models import Polymer  # noqa: E402
from masterdata.services.excel import polymer_excel_service as service  # noqa: E402
from masterdata.services.excel import polymer_excel_spec as spec  # noqa: E402

pytestmark = pytest.mark.django_db

# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------

HEADER_INDEX = {item.header: item.index for item in spec.BATCH_COLUMNS}

ABBREVIATION = "材料-缩写"
GRADE = "材料-牌号"
MANUFACTURER = "材料-制造商"
MELT_TEMP = "材料-推荐熔体温度"
MODEL_TYPE = "流变-粘度模型"
CROSS_WLF_N = "流变-Cross-WLF n"
TAIT_B5 = "PVT-Tait b5"
ELASTIC_MODULUS_1 = "机械-弹性模量 E1"
AVE_H_SHRINK = "收缩-平均水平收缩率"


def _make_tenant(name="材料导入测试租户", slug="polymer-import-test"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="polymer_importer"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="材料导入测试",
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


def _row(abbreviation=None, grade=None, **extra):
    """拼一行材料（只写真正出现的列）。"""
    row = {}
    if abbreviation is not None:
        row[ABBREVIATION] = abbreviation
    if grade is not None:
        row[GRADE] = grade
    row.update(extra)
    return row


def _create_polymer(company, abbreviation="PP", grade="PP-H040", **kwargs):
    return Polymer.objects.create(
        company=company,
        abbreviation=abbreviation,
        grade=grade,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# A 组 · 规范
# ---------------------------------------------------------------------------

def test_列组共五个且父组唯一():
    assert len(spec.BATCH_GROUPS) == 5
    assert [group.key for group in spec.BATCH_GROUPS] == [
        "polymer", "rheology", "pvt", "mechanical", "shrinkage",
    ]
    roots = [group for group in spec.BATCH_GROUPS if not group.parent]
    assert len(roots) == 1
    assert roots[0].key == "polymer"


def test_表头唯一且都带组前缀():
    headers = [item.header for item in spec.BATCH_COLUMNS]
    assert len(headers) == len(set(headers))
    for group in spec.BATCH_GROUPS:
        for column in group.columns:
            assert any(
                header == f"{group.prefix}-{column.label}" for header in headers
            )


def test_唯一键两列必填():
    polymer_columns = {col.key: col for col in spec.GROUP_BY_KEY["polymer"].columns}
    assert polymer_columns["abbreviation"].required is True
    assert polymer_columns["grade"].required is True
    assert spec.SCHEMA.key_fields == ("abbreviation", "grade")


def test_参数组均为材料的1比1附属():
    for key in spec.PROPERTY_GROUP_KEYS:
        group = spec.GROUP_BY_KEY[key]
        assert group.parent == "polymer"
        assert group.many is False


# ---------------------------------------------------------------------------
# B 组 · 模板
# ---------------------------------------------------------------------------

def test_模板含数据表_说明页_字典页():
    wb = load_workbook(BytesIO(service.build_template_bytes()))
    assert spec.DATA_SHEET_TITLE in wb.sheetnames
    assert spec.INSTRUCTION_SHEET_TITLE in wb.sheetnames
    assert spec.DICT_SHEET_TITLE in wb.sheetnames


def test_模板表头与规范一致():
    wb = load_workbook(BytesIO(service.build_template_bytes()))
    ws = wb[spec.DATA_SHEET_TITLE]
    headers = [ws.cell(row=1, column=index).value for index in range(1, len(spec.BATCH_COLUMNS) + 1)]
    assert headers == [item.header for item in spec.BATCH_COLUMNS]


def test_模板说明页写明唯一键与留空含义():
    wb = load_workbook(BytesIO(service.build_template_bytes()))
    ws = wb[spec.INSTRUCTION_SHEET_TITLE]
    text = "\n".join(
        " ".join(str(cell.value) for cell in row if cell.value is not None)
        for row in ws.iter_rows()
    )
    assert "唯一标识" in text
    assert "留空的含义" in text
    assert "填充物组成" in text


def test_模板枚举列挂整列下拉():
    wb = load_workbook(BytesIO(service.build_template_bytes()))
    ws = wb[spec.DATA_SHEET_TITLE]
    formulas = [dv.formula1 for dv in ws.data_validations.dataValidation]
    assert any("Cross-WLF" in formula for formula in formulas)


# ---------------------------------------------------------------------------
# C 组 · 分层解析
# ---------------------------------------------------------------------------

def test_一行一条材料():
    company = _make_tenant()
    data = _make_workbook([
        _row("PP", "PP-H040", **{MANUFACTURER: "某化工"}),
        _row("ABS", "ABS-750"),
    ])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors == []
    assert len(records) == 2
    assert records[0]["fields"]["abbreviation"] == "PP"
    assert records[0]["fields"]["grade"] == "PP-H040"
    assert records[0]["fields"]["manufacturer"] == "某化工"
    assert records[1]["fields"]["abbreviation"] == "ABS"


def test_参数组与材料同行解析():
    company = _make_tenant()
    data = _make_workbook([
        _row("PP", "PP-H040", **{
            MODEL_TYPE: "Cross-WLF",
            CROSS_WLF_N: 0.72,
            TAIT_B5: 1234.5,
            ELASTIC_MODULUS_1: 2100,
            AVE_H_SHRINK: 1.8,
        }),
    ])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors == []
    record = records[0]
    assert record["rheology"]["model_type"] == "cross_wlf"
    assert record["rheology"]["cross_wlf_n"] == 0.72
    assert record["pvt"]["tait_b5"] == 1234.5
    assert record["mechanical"]["elastic_modulus_1"] == 2100
    assert record["shrinkage"]["ave_h_shrink"] == 1.8


def test_参数组整组留空表示没有该组参数():
    company = _make_tenant()
    data = _make_workbook([_row("PP", "PP-H040")])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors == []
    for key in spec.PROPERTY_GROUP_KEYS:
        assert records[0][key] is None


def test_未填写的列在字段字典里为None():
    company = _make_tenant()
    data = _make_workbook([_row("PP", "PP-H040", **{CROSS_WLF_N: 0.72})])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors == []
    assert records[0]["fields"]["manufacturer"] is None
    # 组在场 ⇒ 未填的列是 None（更新时会被清空）
    assert records[0]["rheology"]["cross_wlf_n"] == 0.72
    assert records[0]["rheology"]["mfr_value"] is None


# ---------------------------------------------------------------------------
# D 组 · 校验
# ---------------------------------------------------------------------------

def test_缺工作表报错():
    company = _make_tenant()
    data = _make_workbook([_row("PP", "PP-H040")], sheet_title="随便一张")
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert records == []
    assert errors and "缺少工作表" in errors[0]["message"]


def test_错表头报错():
    company = _make_tenant()
    headers = list(HEADER_INDEX)
    headers[headers.index(ABBREVIATION)] = "材料-缩写2"
    data = _make_workbook([{"材料-缩写2": "PP", GRADE: "PP-H040"}], headers=headers)
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert records == []
    assert errors and "不在模板中" in errors[0]["message"]


def test_缺列报错():
    company = _make_tenant()
    headers = [h for h in HEADER_INDEX if h != GRADE]
    data = _make_workbook([_row("PP")], headers=headers)
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert records == []
    assert errors and "缺少列" in errors[0]["message"]


def test_文件内唯一键重复报错():
    company = _make_tenant()
    data = _make_workbook([
        _row("PP", "PP-H040"),
        _row("PP", "PP-H040"),
    ])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "重复出现" in errors[0]["message"]
    assert records[0]["valid"] is True
    assert records[1]["valid"] is False


def test_库内唯一键重复_create模式报错():
    company = _make_tenant()
    _create_polymer(company, "PP", "PP-H040")
    data = _make_workbook([_row("PP", "PP-H040")])
    records, errors = service.parse_workbook(data, company_id=company.id, mode="create")
    assert errors
    assert "已存在" in errors[0]["message"]
    assert records[0]["valid"] is False


def test_库内唯一键重复_update模式记为覆盖():
    company = _make_tenant()
    existing = _create_polymer(company, "PP", "PP-H040")
    data = _make_workbook([_row("PP", "PP-H040")])
    records, errors = service.parse_workbook(data, company_id=company.id, mode="update")
    assert errors == []
    assert records[0]["exists"] is True
    assert records[0]["polymer_id"] == existing.id


def test_唯一键缺失报错():
    company = _make_tenant()
    data = _make_workbook([_row(grade="PP-H040")])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "必填项不能为空" in errors[0]["message"]


def test_漏填唯一键的行整行作废():
    company = _make_tenant()
    data = _make_workbook([
        _row("PP", "PP-H040"),
        # 第二行只填了参数组，忘了填「材料-缩写 / 材料-牌号」
        _row(None, None, **{MODEL_TYPE: "Cross-WLF"}),
    ])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "漏填" in errors[0]["message"]
    assert len(records) == 1
    assert records[0]["valid"] is False


def test_枚举非法报错():
    company = _make_tenant()
    data = _make_workbook([_row("PP", "PP-H040", **{MODEL_TYPE: "不存在的模型"})])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "取值不在可选范围内" in errors[0]["message"]


def test_数值列非法值报错():
    company = _make_tenant()
    data = _make_workbook([_row("PP", "PP-H040", **{MELT_TEMP: "两百度"})])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors
    assert "必须是数字" in errors[0]["message"]


def test_错误条目带材料标识():
    company = _make_tenant()
    data = _make_workbook([_row("PP", "PP-H040", **{MELT_TEMP: "两百度"})])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors[0]["material_key"] == "PP / PP-H040"


# ---------------------------------------------------------------------------
# E 组 · 往返
# ---------------------------------------------------------------------------

def test_导出后再解析数据一致():
    company = _make_tenant()
    polymer = _create_polymer(
        company,
        "PP",
        "PP-H040",
        manufacturer="某化工",
        recommended_melt_temp=230.0,
    )
    polymer.rheology_set.create(model_type="cross_wlf", cross_wlf_n=0.72)
    polymer.pvt_set.create(tait_b5=1234.5)
    polymer.mechanical_set.create(elastic_modulus_1=2100.0)
    polymer.shrinkage_set.create(ave_h_shrink=1.8)

    from masterdata.services import polymer_service

    detail = polymer_service.get_polymer_info(company.id, polymer.id)
    exported = service.build_export_bytes([detail])

    records, errors = service.parse_workbook(exported, company_id=company.id, mode="update")
    assert errors == []
    assert len(records) == 1
    record = records[0]
    assert record["fields"]["abbreviation"] == "PP"
    assert record["fields"]["grade"] == "PP-H040"
    assert record["fields"]["manufacturer"] == "某化工"
    assert record["fields"]["recommended_melt_temp"] == 230.0
    assert record["rheology"]["cross_wlf_n"] == 0.72
    assert record["pvt"]["tait_b5"] == 1234.5
    assert record["mechanical"]["elastic_modulus_1"] == 2100.0
    assert record["shrinkage"]["ave_h_shrink"] == 1.8


def test_导出多行且每行一条材料():
    company = _make_tenant()
    from masterdata.services import polymer_service

    first = _create_polymer(company, "PP", "PP-H040")
    second = _create_polymer(company, "ABS", "ABS-750")
    details = [
        polymer_service.get_polymer_info(company.id, first.id),
        polymer_service.get_polymer_info(company.id, second.id),
    ]
    exported = service.build_export_bytes(details)

    wb = load_workbook(BytesIO(exported))
    ws = wb[spec.DATA_SHEET_TITLE]
    assert ws.max_row == spec.DATA_START_ROW + 1  # 表头 + 两行数据

    records, errors = service.parse_workbook(exported, company_id=company.id, mode="update")
    assert errors == []
    assert [r["fields"]["abbreviation"] for r in records] == ["PP", "ABS"]


# ---------------------------------------------------------------------------
# F 组 · 入库
# ---------------------------------------------------------------------------

def test_入库_新建材料与参数组():
    company = _make_tenant()
    user = _make_user(company)
    data = _make_workbook([
        _row("PP", "PP-H040", **{MANUFACTURER: "某化工", MODEL_TYPE: "Cross-WLF", CROSS_WLF_N: 0.72}),
    ])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors == []

    result = service.import_polymers(user, records)
    assert result["count"] == 1
    assert result["created"] == ["PP / PP-H040"]

    polymer = Polymer.objects.get(abbreviation="PP", grade="PP-H040")
    assert polymer.manufacturer == "某化工"
    assert polymer.company_id == company.id
    assert polymer.rheology_set.count() == 1
    assert polymer.rheology_set.first().cross_wlf_n == 0.72


def test_入库_新建时模型默认值生效():
    company = _make_tenant()
    user = _make_user(company)
    data = _make_workbook([
        _row("PP", "PP-H040", **{CROSS_WLF_N: 0.72}),
    ])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors == []

    service.import_polymers(user, records)
    polymer = Polymer.objects.get(abbreviation="PP", grade="PP-H040")
    # 未填「粘度模型」⇒ 用模型默认值 cross_wlf（而不是被 None 覆盖）
    assert polymer.rheology_set.first().model_type == "cross_wlf"


def test_入库_覆盖更新以文件为准():
    company = _make_tenant()
    user = _make_user(company)
    polymer = _create_polymer(
        company, "PP", "PP-H040",
        manufacturer="旧厂商",
        recommended_melt_temp=200.0,
    )
    polymer.rheology_set.create(model_type="cross_wlf", cross_wlf_n=0.5)

    data = _make_workbook([
        _row("PP", "PP-H040", **{CROSS_WLF_N: 0.9}),
    ])
    records, errors = service.parse_workbook(data, company_id=company.id, mode="update")
    assert errors == []

    result = service.import_polymers(user, records)
    assert result["updated"] == ["PP / PP-H040"]

    polymer.refresh_from_db()
    # 文件里没填的字段被清空（以传入为准）
    assert polymer.manufacturer is None
    assert polymer.recommended_melt_temp is None
    # 流变组在场 ⇒ 只保留文件里填的字段，其余清空
    assert polymer.rheology_set.count() == 1
    assert polymer.rheology_set.first().cross_wlf_n == 0.9
    assert polymer.rheology_set.first().model_type is None


def test_入库_覆盖更新时参数组整组留空等于删除():
    company = _make_tenant()
    user = _make_user(company)
    polymer = _create_polymer(company, "PP", "PP-H040")
    polymer.rheology_set.create(model_type="cross_wlf", cross_wlf_n=0.5)

    data = _make_workbook([_row("PP", "PP-H040")])
    records, errors = service.parse_workbook(data, company_id=company.id, mode="update")
    assert errors == []

    service.import_polymers(user, records)
    assert polymer.rheology_set.count() == 0


def test_入库_租户隔离():
    company_a = _make_tenant(name="甲租户", slug="polymer-a")
    company_b = _make_tenant(name="乙租户", slug="polymer-b")
    user_b = _make_user(company_b, username="polymer_b_user")
    _create_polymer(company_a, "PP", "PP-H040")

    # 乙租户导入同名键 ⇒ 公司内不冲突，可以正常新建
    data = _make_workbook([_row("PP", "PP-H040")])
    records, errors = service.parse_workbook(data, company_id=company_b.id)
    assert errors == []
    service.import_polymers(user_b, records)

    assert Polymer.objects.filter(abbreviation="PP", grade="PP-H040").count() == 2


def test_入库_唯一键重复时报错且不写库():
    company = _make_tenant()
    user = _make_user(company)
    _create_polymer(company, "PP", "PP-H040")

    data = _make_workbook([_row("PP", "PP-H040")])
    records, errors = service.parse_workbook(data, company_id=company.id)
    assert errors
    # 校验不通过时不应提交入库
    assert Polymer.objects.filter(abbreviation="PP", grade="PP-H040").count() == 1
