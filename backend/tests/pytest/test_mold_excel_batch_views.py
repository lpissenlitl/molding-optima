# -*- coding: utf-8 -*-
r"""模具 Excel **批量**导入 / 导出 · HTTP 端点护栏。

service 层（``test_mold_excel_batch.py``）已覆盖宽表结构 / 导出 / 解析 / 校验 / 入库的纯逻辑；
本文件只钉 **端点行为** 这一层：

- **A 组 · 下载端点**：批量模板端点返回合法 xlsx（宽表 + 说明 + 字典）；
  批量导出端点返回多套模具的宽表，并支持按 ``mold_ids`` 过滤。
- **B 组 · 两阶段导入**：validate 只校验不写库；commit 才真正入库。
- **C 组 · 模式透传**：``mode=create`` 遇已存在编号要拒绝；``mode=update`` 走覆盖更新。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_mold_excel_batch_views.py -q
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
from masterdata.models import Mold  # noqa: E402
from masterdata.services.excel import mold_excel_batch_service as batch  # noqa: E402
from masterdata.services.excel import mold_excel_batch_spec as spec  # noqa: E402
from masterdata.services import mold_service  # noqa: E402
from masterdata.utils import XLSX_CONTENT_TYPE  # noqa: E402
from masterdata.views import molds as molds_views  # noqa: E402

pytestmark = pytest.mark.django_db

FACTORY = RequestFactory()

HEADER_INDEX = {item.header: item.index for item in spec.BATCH_COLUMNS}

MOLD_NO = "模具-模具编号"
MOLD_NAME = "模具-模具名称"
RUNNER_TYPE = "浇注-流道类型"
PRODUCT_NAME = "型腔-制品名称"
GATE_SHAPE = "浇口-浇口形状"


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _make_tenant(name="批量端点租户", slug="mold-batch-view"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="mold_batch_view_user"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="批量端点测试",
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
    """在真实批量模板上填几行数据。

    ``rows`` 每项为 ``{表头文本: 值}``。
    """
    wb = load_workbook(BytesIO(batch.build_batch_template_bytes()))
    ws = wb[spec.DATA_SHEET_TITLE]
    for offset, row_values in enumerate(rows):
        row_idx = spec.DATA_START_ROW + offset
        for header, value in row_values.items():
            ws.cell(row=row_idx, column=HEADER_INDEX[header], value=value)
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _upload_request(token, data: bytes, mode="create", filename="模具批量导入.xlsx"):
    upload = SimpleUploadedFile(filename, data, content_type=XLSX_CONTENT_TYPE)
    request = _authed(
        "post",
        "/api/molds/actions/import-validate/batch/",
        token,
        data={"mode": mode, "file": upload},
    )
    request.DATA = {"mode": mode}
    return request


def _commit_request(token, import_id, mode="create"):
    payload = {"import_id": import_id, "mode": mode}
    request = _authed(
        "post",
        "/api/molds/actions/import-commit/batch/",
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


# ---------------------------------------------------------------------------
# A 组 · 下载端点
# ---------------------------------------------------------------------------

def test_batch_template_endpoint_returns_xlsx():
    """批量模板端点返回宽表 + 说明 + 字典三张表。"""
    company = _make_tenant("批量模板租户", "mold-batch-view-tpl")
    token = _token(_make_user(company))

    request = _authed("get", "/api/molds/actions/import-template/batch/", token)
    response = molds_views.MoldBatchImportTemplateView.as_view()(request)

    assert response.status_code == 200
    assert "spreadsheetml" in response["Content-Type"]

    wb = load_workbook(BytesIO(_file_bytes(response)))
    assert wb.sheetnames == [
        spec.DATA_SHEET_TITLE,
        spec.INSTRUCTION_SHEET_TITLE,
        spec.DICT_SHEET_TITLE,
    ]


def test_batch_template_header_is_single_row():
    """宽表第 1 行就是完整表头（可直接用 Excel 筛选）。"""
    company = _make_tenant("批量表头租户", "mold-batch-view-hdr")
    token = _token(_make_user(company))

    request = _authed("get", "/api/molds/actions/import-template/batch/", token)
    response = molds_views.MoldBatchImportTemplateView.as_view()(request)

    ws = load_workbook(BytesIO(_file_bytes(response)))[spec.DATA_SHEET_TITLE]
    for item in spec.BATCH_COLUMNS:
        assert ws.cell(row=1, column=item.index).value == item.header


def test_batch_export_endpoint_returns_wide_table():
    """批量导出端点返回多套模具的宽表（同一张表纵向排列）。"""
    company = _make_tenant("批量导出租户", "mold-batch-view-exp")
    user = _make_user(company)
    token = _token(user)
    mold_service.create_mold(user=user, mold_no="M-B-001", mold_name="模具一")
    mold_service.create_mold(user=user, mold_no="M-B-002", mold_name="模具二")

    request = _authed("get", "/api/molds/actions/export/batch/", token)
    response = molds_views.MoldBatchExportView.as_view()(request)

    assert response.status_code == 200
    ws = load_workbook(BytesIO(_file_bytes(response)))[spec.DATA_SHEET_TITLE]
    assert ws.max_row == 3
    assert _cell(ws, 2, MOLD_NO) == "M-B-001"
    assert _cell(ws, 3, MOLD_NO) == "M-B-002"


def test_batch_export_endpoint_filters_by_mold_ids():
    """带 mold_ids 时只导出选中的模具。"""
    company = _make_tenant("批量筛选租户", "mold-batch-view-filter")
    user = _make_user(company)
    token = _token(user)
    mold_service.create_mold(user=user, mold_no="M-B-001")
    mold_service.create_mold(user=user, mold_no="M-B-002")
    target = Mold.objects.get(company=company, mold_no="M-B-002")

    request = _authed(
        "get", "/api/molds/actions/export/batch/", token,
        data={"mold_ids": str(target.id)},
    )
    response = molds_views.MoldBatchExportView.as_view()(request)

    ws = load_workbook(BytesIO(_file_bytes(response)))[spec.DATA_SHEET_TITLE]
    assert ws.max_row == 2
    assert _cell(ws, 2, MOLD_NO) == "M-B-002"


# ---------------------------------------------------------------------------
# B 组 · 两阶段导入
# ---------------------------------------------------------------------------

def test_batch_validate_endpoint_returns_ok_without_writing():
    """validate 通过 ⇒ 返回 import_id 与模具清单，但不写库。"""
    company = _make_tenant("批量校验租户", "mold-batch-view-val")
    token = _token(_make_user(company))
    data = _payload_bytes([
        {MOLD_NO: "M-B-001", MOLD_NAME: "模具一", RUNNER_TYPE: "全冷流道",
         PRODUCT_NAME: "外壳", GATE_SHAPE: "矩形截面"},
        {GATE_SHAPE: "圆形截面"},
        {MOLD_NO: "M-B-002", MOLD_NAME: "模具二"},
    ])

    request = _upload_request(token, data)
    with patch.object(molds_views.masterdata_utils, "save_import_staging", return_value="e" * 32):
        response = molds_views.MoldBatchImportValidateView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["count"] == 2
    assert payload["import_id"] == "e" * 32
    assert [item["mold_no"] for item in payload["molds"]] == ["M-B-001", "M-B-002"]
    # 关键：校验阶段不落库
    assert Mold.objects.filter(company=company).count() == 0


def test_batch_validate_endpoint_returns_error_list():
    """校验失败 ⇒ 给出错误清单地址与逐条错误，不写库。"""
    company = _make_tenant("批量校验失败租户", "mold-batch-view-err")
    token = _token(_make_user(company))
    data = _payload_bytes([{MOLD_NO: "M-B-001", RUNNER_TYPE: "非法流道类型"}])

    request = _upload_request(token, data)
    with patch.object(molds_views, "_save_error_workbook", return_value="archives/export_lists/batch_err.xlsx"):
        response = molds_views.MoldBatchImportValidateView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "error"
    assert payload["error_count"] >= 1
    assert payload["error_file_url"] == "archives/export_lists/batch_err.xlsx"
    assert payload["errors"][0]["message"]
    # 错误定位到「列组 + 行号 + 字段」
    assert payload["errors"][0]["block"] == "浇注系统"
    assert payload["errors"][0]["row"] > 0
    assert payload["errors"][0]["column"] == "流道类型"
    assert Mold.objects.filter(company=company).count() == 0


def test_batch_validate_endpoint_requires_file():
    """没传文件必须报错，而不是静默通过。"""
    company = _make_tenant("批量缺文件租户", "mold-batch-view-nofile")
    token = _token(_make_user(company))

    request = _authed("post", "/api/molds/actions/import-validate/batch/", token, data={})
    request.DATA = {}

    with pytest.raises(BizException):
        molds_views.MoldBatchImportValidateView.as_view()(request)


def test_batch_commit_endpoint_creates_molds():
    """commit ⇒ 真正入库，且嵌套结构完整。"""
    company = _make_tenant("批量提交租户", "mold-batch-view-cmt")
    token = _token(_make_user(company))
    data = _payload_bytes([
        {MOLD_NO: "M-B-001", MOLD_NAME: "模具一", RUNNER_TYPE: "全冷流道",
         PRODUCT_NAME: "外壳", GATE_SHAPE: "矩形截面"},
        {GATE_SHAPE: "圆形截面"},
    ])

    request = _commit_request(token, "f" * 32)
    with patch.object(molds_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(molds_views.masterdata_utils, "clear_import_staging") as clear_mock:
        response = molds_views.MoldBatchImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["created"] == ["M-B-001"]
    clear_mock.assert_called_once()

    mold = Mold.objects.get(company=company, mold_no="M-B-001")
    assert mold.mold_name == "模具一"
    assert mold.gating_systems.count() == 1
    assert mold.gating_systems.first().cavities.first().gates.count() == 2


# ---------------------------------------------------------------------------
# C 组 · 模式透传
# ---------------------------------------------------------------------------

def test_batch_commit_endpoint_create_mode_rejects_existing_mold_no():
    """create 模式：编号已存在 ⇒ 拒绝入库，旧数据不被覆盖。"""
    company = _make_tenant("批量冲突租户", "mold-batch-view-dup")
    user = _make_user(company)
    token = _token(user)
    mold_service.create_mold(user=user, mold_no="M-B-001", mold_name="旧名称")

    data = _payload_bytes([{MOLD_NO: "M-B-001", MOLD_NAME: "新名称"}])
    request = _commit_request(token, "g" * 32, mode="create")
    with patch.object(molds_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(molds_views, "_save_error_workbook", return_value="archives/export_lists/batch_err.xlsx"):
        response = molds_views.MoldBatchImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "error"
    assert payload["error_count"] >= 1
    assert Mold.objects.get(company=company, mold_no="M-B-001").mold_name == "旧名称"


def test_batch_commit_endpoint_update_mode_overwrites_existing_mold():
    """update 模式：编号已存在 ⇒ 覆盖更新，不新增。"""
    company = _make_tenant("批量覆盖租户", "mold-batch-view-upd")
    user = _make_user(company)
    token = _token(user)
    mold_service.create_mold(user=user, mold_no="M-B-001", mold_name="旧名称")

    data = _payload_bytes([{MOLD_NO: "M-B-001", MOLD_NAME: "新名称"}])
    request = _commit_request(token, "h" * 32, mode="update")
    with patch.object(molds_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(molds_views.masterdata_utils, "clear_import_staging"):
        response = molds_views.MoldBatchImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["updated"] == ["M-B-001"]
    assert payload["created"] == []
    assert Mold.objects.filter(company=company, mold_no="M-B-001").count() == 1
    assert Mold.objects.get(company=company, mold_no="M-B-001").mold_name == "新名称"
