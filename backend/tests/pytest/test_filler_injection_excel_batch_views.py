# -*- coding: utf-8 -*-
r"""填充物 / 注塑机 Excel 批量导入 / 导出 · HTTP 端点护栏。

service 层（``test_filler_injection_excel_batch.py``）已覆盖宽表结构 / 导出 / 解析 / 校验 / 入库的纯逻辑；
本文件只钉 **端点行为** 这一层：

- **A 组 · 下载端点**：模板端点返回合法 xlsx（宽表 + 说明 + 字典）；
  导出端点返回多条记录的宽表，并支持按 id 过滤 / 租户隔离。
- **B 组 · 两阶段导入**：validate 只校验不写库；commit 才真正入库。
- **C 组 · 模式透传**：``mode=create`` 遇已存在唯一键要拒绝；
  ``mode=update`` 走覆盖更新（以传入为准）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_filler_injection_excel_batch_views.py -q
"""
import hashlib
import json
import os
import secrets
from datetime import datetime, timedelta
from io import BytesIO
from unittest.mock import patch

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from extensions.exceptions import BizException  # noqa: E402
from identity.models import Company, Token, User  # noqa: E402
from masterdata.models import Filler, InjectionMoldingMachine, InjectionUnit  # noqa: E402
from masterdata.services.excel import filler_excel_service as filler_service  # noqa: E402
from masterdata.services.excel import filler_excel_spec as filler_spec  # noqa: E402
from masterdata.services.excel import injection_excel_service as injection_service  # noqa: E402
from masterdata.services.excel import injection_excel_spec as injection_spec  # noqa: E402
from masterdata.utils import XLSX_CONTENT_TYPE  # noqa: E402
from masterdata.views import filllers as filler_views  # noqa: E402
from masterdata.views import injections as injection_views  # noqa: E402

pytestmark = pytest.mark.django_db

FACTORY = RequestFactory()

FILLER_HEADER_INDEX = {item.header: item.index for item in filler_spec.BATCH_COLUMNS}
INJECTION_HEADER_INDEX = {item.header: item.index for item in injection_spec.BATCH_COLUMNS}

FILLER_NAME = "填充物-名称"
FILLER_ABBREVIATION = "填充物-缩写"
FILLER_SHAPE = "填充物-形状"

MACHINE_DEVICE_NO = "机台-设备编号"
MACHINE_BRAND = "机台-品牌"
UNIT_CODE = "射台-射台编号"
UNIT_DIAMETER = "射台-螺杆直径"


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _make_tenant(name="填充物端点租户", slug="filler-batch-view"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="filler_batch_view_user"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="填充物端点测试",
        is_active=True,
    )


def _token(user) -> str:
    """签一个可用 token（与 Token.create 同口径：raw token + sha256 落库）。"""
    raw = secrets.token_urlsafe(48)
    Token.objects.create(
        user=user,
        token=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        expires_at=datetime.now() + timedelta(hours=6),
    )
    return raw


def _authed(method, url, token, **kwargs):
    """构造带 token 的 request（中间件不参与，request.DATA 由调用方补）。"""
    request = getattr(FACTORY, method)(url, **kwargs)
    request.META["HTTP_X_AUTH_TOKEN"] = token
    return request


def _payload_bytes(rows, template_bytes, sheet_title, header_index):
    """在真实模板上填几行数据。

    ``rows`` 每项为 ``{表头文本: 值}``。
    """
    wb = load_workbook(BytesIO(template_bytes))
    ws = wb[sheet_title]
    for offset, row_values in enumerate(rows):
        row_idx = 2 + offset
        for header, value in row_values.items():
            ws.cell(row=row_idx, column=header_index[header], value=value)
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _filler_payload(rows):
    return _payload_bytes(
        rows,
        filler_service.build_template_bytes(),
        filler_spec.DATA_SHEET_TITLE,
        FILLER_HEADER_INDEX,
    )


def _injection_payload(rows):
    return _payload_bytes(
        rows,
        injection_service.build_template_bytes(),
        injection_spec.DATA_SHEET_TITLE,
        INJECTION_HEADER_INDEX,
    )


def _upload_request(token, data, url, mode="create", filename="导入.xlsx"):
    upload = SimpleUploadedFile(filename, data, content_type=XLSX_CONTENT_TYPE)
    request = _authed("post", url, token, data={"mode": mode, "file": upload})
    request.DATA = {"mode": mode}
    return request


def _commit_request(token, import_id, url, mode="create"):
    payload = {"import_id": import_id, "mode": mode}
    request = _authed(
        "post", url, token,
        data=json.dumps(payload),
        content_type="application/json",
    )
    request.DATA = payload
    return request


def _json_body(response):
    return json.loads(response.content.decode("utf-8"))


def _file_bytes(response) -> bytes:
    """读 FileResponse 的内容（流式响应没有 .content 属性）。"""
    return b"".join(response.streaming_content)


def _cell(ws, row_idx, header, header_index):
    return ws.cell(row=row_idx, column=header_index[header]).value


# ---------------------------------------------------------------------------
# A 组 · 下载端点（填充物）
# ---------------------------------------------------------------------------

def test_填充物模板端点返回xlsx():
    """模板端点返回宽表 + 说明 + 字典三张表。"""
    company = _make_tenant("填充物模板租户", "filler-view-tpl")
    token = _token(_make_user(company))

    request = _authed("get", "/api/fillers/actions/import-template/", token)
    response = filler_views.FillerImportTemplateView.as_view()(request)

    assert response.status_code == 200
    assert "spreadsheetml" in response["Content-Type"]

    wb = load_workbook(BytesIO(_file_bytes(response)))
    assert wb.sheetnames == [
        filler_spec.DATA_SHEET_TITLE,
        filler_spec.INSTRUCTION_SHEET_TITLE,
        filler_spec.DICT_SHEET_TITLE,
    ]


def test_填充物导出端点返回宽表():
    """导出端点返回多条填充物的宽表（同一张表纵向排列）。"""
    company = _make_tenant("填充物导出租户", "filler-view-exp")
    token = _token(_make_user(company))
    Filler.objects.create(company=company, name="玻璃纤维", abbreviation="GF")
    Filler.objects.create(company=company, name="碳酸钙")

    request = _authed("get", "/api/fillers/actions/export/", token)
    response = filler_views.FillerExportView.as_view()(request)

    assert response.status_code == 200
    ws = load_workbook(BytesIO(_file_bytes(response)))[filler_spec.DATA_SHEET_TITLE]
    assert ws.max_row == filler_spec.DATA_START_ROW + 1
    assert _cell(ws, filler_spec.DATA_START_ROW, FILLER_NAME, FILLER_HEADER_INDEX) == "玻璃纤维"
    assert _cell(ws, filler_spec.DATA_START_ROW + 1, FILLER_NAME, FILLER_HEADER_INDEX) == "碳酸钙"


def test_填充物导出端点按filler_ids过滤():
    """带 filler_ids 时只导出选中的填充物。"""
    company = _make_tenant("填充物筛选租户", "filler-view-filter")
    token = _token(_make_user(company))
    Filler.objects.create(company=company, name="玻璃纤维")
    target = Filler.objects.create(company=company, name="碳酸钙")

    request = _authed(
        "get", "/api/fillers/actions/export/", token,
        data={"filler_ids": str(target.id)},
    )
    response = filler_views.FillerExportView.as_view()(request)

    ws = load_workbook(BytesIO(_file_bytes(response)))[filler_spec.DATA_SHEET_TITLE]
    assert ws.max_row == filler_spec.DATA_START_ROW
    assert _cell(ws, filler_spec.DATA_START_ROW, FILLER_NAME, FILLER_HEADER_INDEX) == "碳酸钙"


def test_填充物导出端点不含其他租户():
    """导出只含本公司填充物（租户隔离）。"""
    company = _make_tenant("填充物租户甲", "filler-view-tenant-a")
    other = _make_tenant("填充物租户乙", "filler-view-tenant-b")
    token = _token(_make_user(company))
    Filler.objects.create(company=company, name="玻璃纤维")
    Filler.objects.create(company=other, name="碳酸钙")

    request = _authed("get", "/api/fillers/actions/export/", token)
    response = filler_views.FillerExportView.as_view()(request)

    ws = load_workbook(BytesIO(_file_bytes(response)))[filler_spec.DATA_SHEET_TITLE]
    assert ws.max_row == filler_spec.DATA_START_ROW
    assert _cell(ws, filler_spec.DATA_START_ROW, FILLER_NAME, FILLER_HEADER_INDEX) == "玻璃纤维"


# ---------------------------------------------------------------------------
# A 组 · 下载端点（注塑机）
# ---------------------------------------------------------------------------

def test_注塑机模板端点返回xlsx():
    """模板端点返回宽表 + 说明 + 字典三张表。"""
    company = _make_tenant("注塑机模板租户", "machine-view-tpl")
    token = _token(_make_user(company))

    request = _authed("get", "/api/injection-machines/actions/import-template/", token)
    response = injection_views.InjectionMachineImportTemplateView.as_view()(request)

    assert response.status_code == 200
    wb = load_workbook(BytesIO(_file_bytes(response)))
    assert wb.sheetnames == [
        injection_spec.DATA_SHEET_TITLE,
        injection_spec.INSTRUCTION_SHEET_TITLE,
        injection_spec.DICT_SHEET_TITLE,
    ]


def test_注塑机导出端点按射台摊平为多行():
    """一台机台两个射台 ⇒ 导出两行，机台列只出现在第一行。"""
    company = _make_tenant("注塑机导出租户", "machine-view-exp")
    token = _token(_make_user(company))
    machine = InjectionMoldingMachine.objects.create(
        company=company, device_no="SN001", brand="海天",
    )
    InjectionUnit.objects.create(machine=machine, unit_code="U1", screw_diameter=45)
    InjectionUnit.objects.create(machine=machine, unit_code="U2", screw_diameter=40)

    request = _authed("get", "/api/injection-machines/actions/export/", token)
    response = injection_views.InjectionMachineExportView.as_view()(request)

    assert response.status_code == 200
    ws = load_workbook(BytesIO(_file_bytes(response)))[injection_spec.DATA_SHEET_TITLE]
    assert ws.max_row == injection_spec.DATA_START_ROW + 1
    # 机台列只在第一行
    assert _cell(ws, injection_spec.DATA_START_ROW, MACHINE_DEVICE_NO, INJECTION_HEADER_INDEX) == "SN001"
    assert _cell(ws, injection_spec.DATA_START_ROW + 1, MACHINE_DEVICE_NO, INJECTION_HEADER_INDEX) is None
    # 射台列两行都有
    assert _cell(ws, injection_spec.DATA_START_ROW, UNIT_CODE, INJECTION_HEADER_INDEX) == "U1"
    assert _cell(ws, injection_spec.DATA_START_ROW + 1, UNIT_CODE, INJECTION_HEADER_INDEX) == "U2"


def test_注塑机导出端点按machine_ids过滤():
    """带 machine_ids 时只导出选中的注塑机。"""
    company = _make_tenant("注塑机筛选租户", "machine-view-filter")
    token = _token(_make_user(company))
    InjectionMoldingMachine.objects.create(company=company, device_no="SN001")
    target = InjectionMoldingMachine.objects.create(company=company, device_no="SN002")

    request = _authed(
        "get", "/api/injection-machines/actions/export/", token,
        data={"machine_ids": str(target.id)},
    )
    response = injection_views.InjectionMachineExportView.as_view()(request)

    ws = load_workbook(BytesIO(_file_bytes(response)))[injection_spec.DATA_SHEET_TITLE]
    assert ws.max_row == injection_spec.DATA_START_ROW
    assert _cell(ws, injection_spec.DATA_START_ROW, MACHINE_DEVICE_NO, INJECTION_HEADER_INDEX) == "SN002"


# ---------------------------------------------------------------------------
# B 组 · 两阶段导入（填充物）
# ---------------------------------------------------------------------------

def test_填充物校验端点通过但不写库():
    """validate 通过 ⇒ 返回 import_id 与填充物清单，但不写库。"""
    company = _make_tenant("填充物校验租户", "filler-view-val")
    token = _token(_make_user(company))
    data = _filler_payload([
        {FILLER_NAME: "玻璃纤维", FILLER_ABBREVIATION: "GF", FILLER_SHAPE: "纤维状"},
        {FILLER_NAME: "碳酸钙"},
    ])

    request = _upload_request(token, data, "/api/fillers/actions/import-validate/")
    with patch.object(
        filler_views.masterdata_utils, "save_import_staging", return_value="e" * 32
    ):
        response = filler_views.FillerImportValidateView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["count"] == 2
    assert payload["import_id"] == "e" * 32
    assert [item["filler_name"] for item in payload["fillers"]] == ["玻璃纤维", "碳酸钙"]
    # 关键：校验阶段不落库
    assert Filler.objects.filter(company=company).count() == 0


def test_填充物校验端点返回错误清单():
    """校验失败 ⇒ 给出错误清单地址与逐条错误，不写库。"""
    company = _make_tenant("填充物校验失败租户", "filler-view-err")
    token = _token(_make_user(company))
    data = _filler_payload([{FILLER_NAME: "玻璃纤维", FILLER_SHAPE: "不存在的形状"}])

    request = _upload_request(token, data, "/api/fillers/actions/import-validate/")
    with patch.object(
        filler_views.masterdata_utils, "save_error_workbook",
        return_value="archives/export_lists/filler_err.xlsx",
    ):
        response = filler_views.FillerImportValidateView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "error"
    assert payload["error_count"] >= 1
    assert payload["error_file_url"] == "archives/export_lists/filler_err.xlsx"
    assert payload["errors"][0]["message"]
    # 错误定位到「列组 + 行号 + 字段」
    assert payload["errors"][0]["block"] == filler_spec.GROUP_BY_KEY["filler"].title
    assert payload["errors"][0]["row"] > 0
    assert payload["errors"][0]["column"] == "形状"
    assert payload["errors"][0]["filler_name"] == "玻璃纤维"
    assert Filler.objects.filter(company=company).count() == 0


def test_填充物校验端点缺文件报错():
    """没传文件必须报错，而不是静默通过。"""
    company = _make_tenant("填充物缺文件租户", "filler-view-nofile")
    token = _token(_make_user(company))

    request = _authed("post", "/api/fillers/actions/import-validate/", token, data={})
    request.DATA = {}

    with pytest.raises(BizException):
        filler_views.FillerImportValidateView.as_view()(request)


def test_填充物提交端点入库():
    """commit ⇒ 真正入库。"""
    company = _make_tenant("填充物提交租户", "filler-view-cmt")
    token = _token(_make_user(company))
    data = _filler_payload([
        {FILLER_NAME: "玻璃纤维", FILLER_ABBREVIATION: "GF", FILLER_SHAPE: "纤维状"},
    ])

    request = _commit_request(token, "f" * 32, "/api/fillers/actions/import-commit/")
    with patch.object(filler_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(filler_views.masterdata_utils, "clear_import_staging") as clear_mock:
        response = filler_views.FillerImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["created"] == ["玻璃纤维"]
    clear_mock.assert_called_once()

    filler = Filler.objects.get(company=company, name="玻璃纤维")
    assert filler.abbreviation == "GF"
    assert filler.shape == "fibrous"


def test_填充物提交端点缺import_id报错():
    """缺 import_id 必须报错。"""
    company = _make_tenant("填充物缺 id 租户", "filler-view-noid")
    token = _token(_make_user(company))

    request = _authed(
        "post", "/api/fillers/actions/import-commit/", token,
        data=json.dumps({"mode": "create"}),
        content_type="application/json",
    )
    request.DATA = {"mode": "create"}

    with pytest.raises(BizException):
        filler_views.FillerImportCommitView.as_view()(request)


# ---------------------------------------------------------------------------
# B 组 · 两阶段导入（注塑机）
# ---------------------------------------------------------------------------

def test_注塑机校验端点通过但不写库():
    """validate 通过 ⇒ 返回 import_id 与机台清单，但不写库。"""
    company = _make_tenant("注塑机校验租户", "machine-view-val")
    token = _token(_make_user(company))
    data = _injection_payload([
        {MACHINE_DEVICE_NO: "SN001", MACHINE_BRAND: "海天", UNIT_CODE: "U1", UNIT_DIAMETER: 45},
        {UNIT_CODE: "U2", UNIT_DIAMETER: 40},
    ])

    request = _upload_request(token, data, "/api/injection-machines/actions/import-validate/")
    with patch.object(
        injection_views.masterdata_utils, "save_import_staging", return_value="e" * 32
    ):
        response = injection_views.InjectionMachineImportValidateView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["count"] == 1  # 射台续行沿用上一行的机台 ⇒ 仍然只有一台
    assert payload["import_id"] == "e" * 32
    assert [item["device_no"] for item in payload["machines"]] == ["SN001"]
    # 关键：校验阶段不落库
    assert InjectionMoldingMachine.objects.filter(company=company).count() == 0


def test_注塑机校验端点返回错误清单():
    """校验失败 ⇒ 给出错误清单地址与逐条错误，不写库。"""
    company = _make_tenant("注塑机校验失败租户", "machine-view-err")
    token = _token(_make_user(company))
    data = _injection_payload([
        {MACHINE_DEVICE_NO: "SN001", UNIT_CODE: "U1", "机台-通讯 IP": "999.1.1.1"},
    ])

    request = _upload_request(token, data, "/api/injection-machines/actions/import-validate/")
    with patch.object(
        injection_views.masterdata_utils, "save_error_workbook",
        return_value="archives/export_lists/machine_err.xlsx",
    ):
        response = injection_views.InjectionMachineImportValidateView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "error"
    assert payload["error_count"] >= 1
    assert payload["error_file_url"] == "archives/export_lists/machine_err.xlsx"
    assert "IPv4" in payload["errors"][0]["message"]
    assert payload["errors"][0]["device_no"] == "SN001"
    assert InjectionMoldingMachine.objects.filter(company=company).count() == 0


def test_注塑机提交端点入库机台与射台():
    """commit ⇒ 机台与两个射台一并入库。"""
    company = _make_tenant("注塑机提交租户", "machine-view-cmt")
    token = _token(_make_user(company))
    data = _injection_payload([
        {MACHINE_DEVICE_NO: "SN001", MACHINE_BRAND: "海天", UNIT_CODE: "U1", UNIT_DIAMETER: 45},
        {UNIT_CODE: "U2", UNIT_DIAMETER: 40},
    ])

    request = _commit_request(token, "f" * 32, "/api/injection-machines/actions/import-commit/")
    with patch.object(injection_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(injection_views.masterdata_utils, "clear_import_staging") as clear_mock:
        response = injection_views.InjectionMachineImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["created"] == ["SN001"]
    clear_mock.assert_called_once()

    machine = InjectionMoldingMachine.objects.get(company=company, device_no="SN001")
    assert machine.brand == "海天"
    assert machine.injection_units.count() == 2
    assert [u.unit_code for u in machine.injection_units.all()] == ["U1", "U2"]


# ---------------------------------------------------------------------------
# C 组 · 模式透传
# ---------------------------------------------------------------------------

def test_填充物create模式拒绝已存在的唯一键():
    """create 模式：名称已存在 ⇒ 拒绝入库，旧数据不被覆盖。"""
    company = _make_tenant("填充物冲突租户", "filler-view-dup")
    token = _token(_make_user(company))
    Filler.objects.create(company=company, name="玻璃纤维", abbreviation="旧缩写")

    data = _filler_payload([{FILLER_NAME: "玻璃纤维", FILLER_ABBREVIATION: "新缩写"}])
    request = _commit_request(token, "g" * 32, "/api/fillers/actions/import-commit/", mode="create")
    with patch.object(filler_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(
                filler_views.masterdata_utils, "save_error_workbook",
                return_value="archives/export_lists/filler_err.xlsx",
            ):
        response = filler_views.FillerImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "error"
    assert payload["error_count"] >= 1
    assert Filler.objects.get(company=company, name="玻璃纤维").abbreviation == "旧缩写"


def test_填充物update模式覆盖且以传入为准():
    """update 模式：名称已存在 ⇒ 覆盖更新；文件里没填的列被清空。"""
    company = _make_tenant("填充物覆盖租户", "filler-view-upd")
    token = _token(_make_user(company))
    Filler.objects.create(
        company=company, name="玻璃纤维", abbreviation="旧缩写", color="白色",
    )

    data = _filler_payload([{FILLER_NAME: "玻璃纤维", FILLER_ABBREVIATION: "新缩写"}])
    request = _commit_request(token, "h" * 32, "/api/fillers/actions/import-commit/", mode="update")
    with patch.object(filler_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(filler_views.masterdata_utils, "clear_import_staging"):
        response = filler_views.FillerImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["updated"] == ["玻璃纤维"]
    assert payload["created"] == []
    assert Filler.objects.filter(company=company, name="玻璃纤维").count() == 1

    filler = Filler.objects.get(company=company, name="玻璃纤维")
    assert filler.abbreviation == "新缩写"
    # 文件里没填的列 ⇒ 以传入为准 ⇒ 清空
    assert filler.color is None


def test_注塑机update模式覆盖且射台按位置重建():
    """update 模式：射台按文件重建，库里多余的旧射台被删除。"""
    company = _make_tenant("注塑机覆盖租户", "machine-view-upd")
    token = _token(_make_user(company))
    machine = InjectionMoldingMachine.objects.create(
        company=company, device_no="SN001", brand="旧品牌",
    )
    InjectionUnit.objects.create(machine=machine, unit_code="U1", screw_diameter=45)
    InjectionUnit.objects.create(machine=machine, unit_code="U2", screw_diameter=40)

    data = _injection_payload([
        {MACHINE_DEVICE_NO: "SN001", MACHINE_BRAND: "新品牌", UNIT_CODE: "U1", UNIT_DIAMETER: 50},
    ])
    request = _commit_request(token, "i" * 32, "/api/injection-machines/actions/import-commit/", mode="update")
    with patch.object(injection_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(injection_views.masterdata_utils, "clear_import_staging"):
        response = injection_views.InjectionMachineImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["updated"] == ["SN001"]
    assert payload["created"] == []
    assert InjectionMoldingMachine.objects.filter(company=company, device_no="SN001").count() == 1

    machine = InjectionMoldingMachine.objects.get(company=company, device_no="SN001")
    assert machine.brand == "新品牌"
    assert machine.injection_units.count() == 1
    unit = machine.injection_units.first()
    assert unit.unit_code == "U1"
    assert unit.screw_diameter == 50
