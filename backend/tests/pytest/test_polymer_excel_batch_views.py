# -*- coding: utf-8 -*-
r"""材料 Excel 批量导入 / 导出 · HTTP 端点护栏。

service 层（``test_polymer_excel_batch.py``）已覆盖宽表结构 / 导出 / 解析 / 校验 / 入库的纯逻辑；
本文件只钉 **端点行为** 这一层：

- **A 组 · 下载端点**：模板端点返回合法 xlsx（宽表 + 说明 + 字典）；
  导出端点返回多条材料的宽表，并支持按 ``polymer_ids`` 过滤。
- **B 组 · 两阶段导入**：validate 只校验不写库；commit 才真正入库。
- **C 组 · 模式透传**：``mode=create`` 遇已存在唯一键要拒绝；
  ``mode=update`` 走覆盖更新。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_polymer_excel_batch_views.py -q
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
from masterdata.models import Polymer  # noqa: E402
from masterdata.services.excel import polymer_excel_service as service  # noqa: E402
from masterdata.services.excel import polymer_excel_spec as spec  # noqa: E402
from masterdata.utils import XLSX_CONTENT_TYPE  # noqa: E402
from masterdata.views import polymers as polymers_views  # noqa: E402

pytestmark = pytest.mark.django_db

FACTORY = RequestFactory()

HEADER_INDEX = {item.header: item.index for item in spec.BATCH_COLUMNS}

ABBREVIATION = "材料-缩写"
GRADE = "材料-牌号"
MANUFACTURER = "材料-制造商"
MODEL_TYPE = "流变-粘度模型"
CROSS_WLF_N = "流变-Cross-WLF n"


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _make_tenant(name="材料端点租户", slug="polymer-batch-view"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="polymer_batch_view_user"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="材料端点测试",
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


def _payload_bytes(rows):
    """在真实模板上填几行数据。

    ``rows`` 每项为 ``{表头文本: 值}``。
    """
    wb = load_workbook(BytesIO(service.build_template_bytes()))
    ws = wb[spec.DATA_SHEET_TITLE]
    for offset, row_values in enumerate(rows):
        row_idx = spec.DATA_START_ROW + offset
        for header, value in row_values.items():
            ws.cell(row=row_idx, column=HEADER_INDEX[header], value=value)
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _upload_request(token, data: bytes, mode="create", filename="材料批量导入.xlsx"):
    upload = SimpleUploadedFile(filename, data, content_type=XLSX_CONTENT_TYPE)
    request = _authed(
        "post",
        "/api/polymers/actions/import-validate/",
        token,
        data={"mode": mode, "file": upload},
    )
    request.DATA = {"mode": mode}
    return request


def _commit_request(token, import_id, mode="create"):
    payload = {"import_id": import_id, "mode": mode}
    request = _authed(
        "post",
        "/api/polymers/actions/import-commit/",
        token,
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


def _cell(ws, row_idx, header):
    return ws.cell(row=row_idx, column=HEADER_INDEX[header]).value


def _create_polymer(company, abbreviation="PP", grade="PP-H040", **kwargs):
    return Polymer.objects.create(
        company=company,
        abbreviation=abbreviation,
        grade=grade,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# A 组 · 下载端点
# ---------------------------------------------------------------------------

def test_template_endpoint_returns_xlsx():
    """模板端点返回宽表 + 说明 + 字典三张表。"""
    company = _make_tenant("材料模板租户", "polymer-view-tpl")
    token = _token(_make_user(company))

    request = _authed("get", "/api/polymers/actions/import-template/", token)
    response = polymers_views.PolymerImportTemplateView.as_view()(request)

    assert response.status_code == 200
    assert "spreadsheetml" in response["Content-Type"]

    wb = load_workbook(BytesIO(_file_bytes(response)))
    assert wb.sheetnames == [
        spec.DATA_SHEET_TITLE,
        spec.INSTRUCTION_SHEET_TITLE,
        spec.DICT_SHEET_TITLE,
    ]


def test_template_header_is_single_row():
    """宽表第 1 行就是完整表头（可直接用 Excel 筛选）。"""
    company = _make_tenant("材料表头租户", "polymer-view-hdr")
    token = _token(_make_user(company))

    request = _authed("get", "/api/polymers/actions/import-template/", token)
    response = polymers_views.PolymerImportTemplateView.as_view()(request)

    ws = load_workbook(BytesIO(_file_bytes(response)))[spec.DATA_SHEET_TITLE]
    for item in spec.BATCH_COLUMNS:
        assert ws.cell(row=1, column=item.index).value == item.header


def test_export_endpoint_returns_wide_table():
    """导出端点返回多条材料的宽表（同一张表纵向排列）。"""
    company = _make_tenant("材料导出租户", "polymer-view-exp")
    token = _token(_make_user(company))
    _create_polymer(company, "PP", "PP-H040", manufacturer="某化工")
    _create_polymer(company, "ABS", "ABS-750")

    request = _authed("get", "/api/polymers/actions/export/", token)
    response = polymers_views.PolymerExportView.as_view()(request)

    assert response.status_code == 200
    ws = load_workbook(BytesIO(_file_bytes(response)))[spec.DATA_SHEET_TITLE]
    assert ws.max_row == spec.DATA_START_ROW + 1
    assert _cell(ws, spec.DATA_START_ROW, ABBREVIATION) == "PP"
    assert _cell(ws, spec.DATA_START_ROW, GRADE) == "PP-H040"
    assert _cell(ws, spec.DATA_START_ROW + 1, ABBREVIATION) == "ABS"


def test_export_endpoint_filters_by_polymer_ids():
    """带 polymer_ids 时只导出选中的材料。"""
    company = _make_tenant("材料筛选租户", "polymer-view-filter")
    token = _token(_make_user(company))
    _create_polymer(company, "PP", "PP-H040")
    target = _create_polymer(company, "ABS", "ABS-750")

    request = _authed(
        "get",
        "/api/polymers/actions/export/",
        token,
        data={"polymer_ids": str(target.id)},
    )
    response = polymers_views.PolymerExportView.as_view()(request)

    ws = load_workbook(BytesIO(_file_bytes(response)))[spec.DATA_SHEET_TITLE]
    assert ws.max_row == spec.DATA_START_ROW
    assert _cell(ws, spec.DATA_START_ROW, ABBREVIATION) == "ABS"


def test_export_endpoint_excludes_other_tenant():
    """导出只含本公司材料（租户隔离）。"""
    company = _make_tenant("材料租户甲", "polymer-view-tenant-a")
    other = _make_tenant("材料租户乙", "polymer-view-tenant-b")
    token = _token(_make_user(company))
    _create_polymer(company, "PP", "PP-H040")
    _create_polymer(other, "ABS", "ABS-750")

    request = _authed("get", "/api/polymers/actions/export/", token)
    response = polymers_views.PolymerExportView.as_view()(request)

    ws = load_workbook(BytesIO(_file_bytes(response)))[spec.DATA_SHEET_TITLE]
    assert ws.max_row == spec.DATA_START_ROW
    assert _cell(ws, spec.DATA_START_ROW, ABBREVIATION) == "PP"


# ---------------------------------------------------------------------------
# B 组 · 两阶段导入
# ---------------------------------------------------------------------------

def test_validate_endpoint_returns_ok_without_writing():
    """validate 通过 ⇒ 返回 import_id 与材料清单，但不写库。"""
    company = _make_tenant("材料校验租户", "polymer-view-val")
    token = _token(_make_user(company))
    data = _payload_bytes([
        {ABBREVIATION: "PP", GRADE: "PP-H040", MANUFACTURER: "某化工",
         MODEL_TYPE: "Cross-WLF", CROSS_WLF_N: 0.72},
        {ABBREVIATION: "ABS", GRADE: "ABS-750"},
    ])

    request = _upload_request(token, data)
    with patch.object(polymers_views.masterdata_utils, "save_import_staging", return_value="e" * 32):
        response = polymers_views.PolymerImportValidateView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["count"] == 2
    assert payload["import_id"] == "e" * 32
    assert [item["material_key"] for item in payload["materials"]] == [
        "PP / PP-H040", "ABS / ABS-750",
    ]
    # 关键：校验阶段不落库
    assert Polymer.objects.filter(company=company).count() == 0


def test_validate_endpoint_returns_error_list():
    """校验失败 ⇒ 给出错误清单地址与逐条错误，不写库。"""
    company = _make_tenant("材料校验失败租户", "polymer-view-err")
    token = _token(_make_user(company))
    data = _payload_bytes([{ABBREVIATION: "PP", GRADE: "PP-H040", MODEL_TYPE: "不存在的模型"}])

    request = _upload_request(token, data)
    with patch.object(polymers_views, "_save_error_workbook", return_value="archives/export_lists/polymer_err.xlsx"):
        response = polymers_views.PolymerImportValidateView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "error"
    assert payload["error_count"] >= 1
    assert payload["error_file_url"] == "archives/export_lists/polymer_err.xlsx"
    assert payload["errors"][0]["message"]
    # 错误定位到「列组 + 行号 + 字段」
    assert payload["errors"][0]["block"] == "流变属性"
    assert payload["errors"][0]["row"] > 0
    assert payload["errors"][0]["column"] == "粘度模型"
    assert payload["errors"][0]["material_key"] == "PP / PP-H040"
    assert Polymer.objects.filter(company=company).count() == 0


def test_validate_endpoint_requires_file():
    """没传文件必须报错，而不是静默通过。"""
    company = _make_tenant("材料缺文件租户", "polymer-view-nofile")
    token = _token(_make_user(company))

    request = _authed("post", "/api/polymers/actions/import-validate/", token, data={})
    request.DATA = {}

    with pytest.raises(BizException):
        polymers_views.PolymerImportValidateView.as_view()(request)


def test_commit_endpoint_creates_polymers():
    """commit ⇒ 真正入库，且参数组一并落库。"""
    company = _make_tenant("材料提交租户", "polymer-view-cmt")
    token = _token(_make_user(company))
    data = _payload_bytes([
        {ABBREVIATION: "PP", GRADE: "PP-H040", MANUFACTURER: "某化工",
         MODEL_TYPE: "Cross-WLF", CROSS_WLF_N: 0.72},
    ])

    request = _commit_request(token, "f" * 32)
    with patch.object(polymers_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(polymers_views.masterdata_utils, "clear_import_staging") as clear_mock:
        response = polymers_views.PolymerImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["created"] == ["PP / PP-H040"]
    clear_mock.assert_called_once()

    polymer = Polymer.objects.get(company=company, abbreviation="PP", grade="PP-H040")
    assert polymer.manufacturer == "某化工"
    assert polymer.rheology_set.count() == 1
    assert polymer.rheology_set.first().cross_wlf_n == 0.72


def test_commit_endpoint_requires_import_id():
    """缺 import_id 必须报错。"""
    company = _make_tenant("材料缺 id 租户", "polymer-view-noid")
    token = _token(_make_user(company))

    request = _authed(
        "post",
        "/api/polymers/actions/import-commit/",
        token,
        data=json.dumps({"mode": "create"}),
        content_type="application/json",
    )
    request.DATA = {"mode": "create"}

    with pytest.raises(BizException):
        polymers_views.PolymerImportCommitView.as_view()(request)


# ---------------------------------------------------------------------------
# C 组 · 模式透传
# ---------------------------------------------------------------------------

def test_commit_endpoint_create_mode_rejects_existing_key():
    """create 模式：唯一键已存在 ⇒ 拒绝入库，旧数据不被覆盖。"""
    company = _make_tenant("材料冲突租户", "polymer-view-dup")
    user = _make_user(company)
    token = _token(user)
    _create_polymer(company, "PP", "PP-H040", manufacturer="旧厂商")

    data = _payload_bytes([{ABBREVIATION: "PP", GRADE: "PP-H040", MANUFACTURER: "新厂商"}])
    request = _commit_request(token, "g" * 32, mode="create")
    with patch.object(polymers_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(polymers_views, "_save_error_workbook", return_value="archives/export_lists/polymer_err.xlsx"):
        response = polymers_views.PolymerImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "error"
    assert payload["error_count"] >= 1
    assert Polymer.objects.get(company=company, abbreviation="PP").manufacturer == "旧厂商"


def test_commit_endpoint_update_mode_overwrites_existing_polymer():
    """update 模式：唯一键已存在 ⇒ 覆盖更新，不新增。"""
    company = _make_tenant("材料覆盖租户", "polymer-view-upd")
    user = _make_user(company)
    token = _token(user)
    _create_polymer(company, "PP", "PP-H040", manufacturer="旧厂商")

    data = _payload_bytes([{ABBREVIATION: "PP", GRADE: "PP-H040", MANUFACTURER: "新厂商"}])
    request = _commit_request(token, "h" * 32, mode="update")
    with patch.object(polymers_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(polymers_views.masterdata_utils, "clear_import_staging"):
        response = polymers_views.PolymerImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["updated"] == ["PP / PP-H040"]
    assert payload["created"] == []
    assert Polymer.objects.filter(company=company, abbreviation="PP").count() == 1
    assert Polymer.objects.get(company=company, abbreviation="PP").manufacturer == "新厂商"


def test_commit_endpoint_update_mode_clears_missing_columns():
    """update 模式以传入为准：文件里没填的列会被清空。"""
    company = _make_tenant("材料以传入为准租户", "polymer-view-clear")
    user = _make_user(company)
    token = _token(user)
    _create_polymer(company, "PP", "PP-H040", manufacturer="旧厂商", category="结晶型")

    data = _payload_bytes([{ABBREVIATION: "PP", GRADE: "PP-H040", MANUFACTURER: "新厂商"}])
    request = _commit_request(token, "i" * 32, mode="update")
    with patch.object(polymers_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(polymers_views.masterdata_utils, "clear_import_staging"):
        response = polymers_views.PolymerImportCommitView.as_view()(request)

    assert _json_body(response)["data"]["status"] == "ok"
    polymer = Polymer.objects.get(company=company, abbreviation="PP")
    assert polymer.manufacturer == "新厂商"
    # 文件里没填的列 ⇒ 以传入为准 ⇒ 清空
    assert polymer.category is None
