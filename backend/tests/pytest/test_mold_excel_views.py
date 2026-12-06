# -*- coding: utf-8 -*-
r"""模具 Excel 导入 / 导出 · HTTP 端点护栏。

service 层（``test_mold_excel.py``）已覆盖块结构 / 导出 / 解析 / 校验 / 入库的纯逻辑；
本文件只钉 **端点行为** 这一层：

- **A 组 · 下载端点**：模板端点返回合法 xlsx（1 张数据表 + 说明 + 字典）；
  导出端点返回该模具的 xlsx（块状结构）；越权取别的租户的模具必须报错。
- **B 组 · 两阶段导入**：validate 只校验不写库，并给出 ``import_id``；
  有错时给出错误清单地址；commit 才真正入库。
- **C 组 · 模式透传**：``mode=create`` 遇已存在编号要拒绝；
  ``mode=update`` 走覆盖更新（对应「导出→改→导回」）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_mold_excel_views.py -q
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
from masterdata.services.excel import mold_excel_service as excel  # noqa: E402
from masterdata.services.excel import mold_excel_spec as spec  # noqa: E402
from masterdata.services import mold_service  # noqa: E402
from masterdata.utils import XLSX_CONTENT_TYPE  # noqa: E402
from masterdata.views import molds as molds_views  # noqa: E402

pytestmark = pytest.mark.django_db

FACTORY = RequestFactory()


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _make_tenant(name="模具端点租户", slug="mold-view-test"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="mold_view_user"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="端点测试",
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


def _read_blocks(ws):
    """扫描工作表 → ``[{"marker": 标记文本, "row": 起始行, "values": {字段名: 值}}]``。"""
    blocks = []
    current = None
    for row_idx in range(1, (ws.max_row or 0) + 1):
        text = ws.cell(row=row_idx, column=1).value
        if text is None:
            continue
        text = str(text).strip()
        if not text:
            continue
        if text.startswith("【"):
            current = {"marker": text, "row": row_idx, "values": {}}
            blocks.append(current)
            continue
        if current is not None:
            current["values"][text] = ws.cell(row=row_idx, column=2).value
    return blocks


def _block_values(ws, marker):
    """取指定标记块的字段值字典。"""
    for block in _read_blocks(ws):
        if block["marker"] == marker:
            return block["values"]
    raise AssertionError(f"未找到标记块 {marker}")


def _payload_bytes(mold_no="M-VIEW-001", **overrides):
    """在真实模板上填一份只含模具编号的 xlsx。"""
    values = {"模具编号": mold_no}
    values.update(overrides)

    wb = load_workbook(BytesIO(excel.build_mold_template_bytes()))
    ws = wb[spec.DATA_SHEET_TITLE]
    for block in _read_blocks(ws):
        module = spec.parse_marker(block["marker"])[0]
        for offset, col in enumerate(module.columns):
            if col.label in values:
                ws.cell(row=block["row"] + 1 + offset, column=2, value=values[col.label])
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _upload_request(token, data: bytes, mode="create", filename="模具导入.xlsx"):
    upload = SimpleUploadedFile(filename, data, content_type=XLSX_CONTENT_TYPE)
    request = _authed(
        "post",
        "/api/molds/actions/import-validate/",
        token,
        data={"mode": mode, "file": upload},
    )
    # 中间件不参与，request.DATA 需手工补（与 ApiMiddleware 的 multipart 分支一致）
    request.DATA = {"mode": mode}
    return request


def _json_body(response):
    return json.loads(response.content.decode("utf-8"))


def _file_bytes(response) -> bytes:
    """读 FileResponse 的内容（流式响应没有 .content 属性）。"""
    return b"".join(response.streaming_content)


def _commit_request(token, import_id, mode="create"):
    payload = {"import_id": import_id, "mode": mode}
    request = _authed(
        "post",
        "/api/molds/actions/import-commit/",
        token,
        data=json.dumps(payload),
        content_type="application/json",
    )
    request.DATA = payload
    return request


# ---------------------------------------------------------------------------
# A 组 · 下载端点
# ---------------------------------------------------------------------------

def test_template_endpoint_returns_xlsx():
    """模板端点返回合法 xlsx，且只有一张数据表（一个模具一张表）。"""
    company = _make_tenant("模板端点租户", "mold-view-tpl")
    token = _token(_make_user(company))

    request = _authed("get", "/api/molds/actions/import-template/", token)
    response = molds_views.MoldImportTemplateView.as_view()(request)

    assert response.status_code == 200
    assert "spreadsheetml" in response["Content-Type"]

    wb = load_workbook(BytesIO(_file_bytes(response)))
    assert wb.sheetnames == [
        spec.DATA_SHEET_TITLE,
        spec.INSTRUCTION_SHEET_TITLE,
        spec.DICT_SHEET_TITLE,
    ]


def test_template_endpoint_contains_marker_blocks():
    """模板数据表内含预置的模块块（标记行 + 字段名）。"""
    company = _make_tenant("模板块租户", "mold-view-tpl-blocks")
    token = _token(_make_user(company))

    request = _authed("get", "/api/molds/actions/import-template/", token)
    response = molds_views.MoldImportTemplateView.as_view()(request)

    wb = load_workbook(BytesIO(_file_bytes(response)))
    markers = [block["marker"] for block in _read_blocks(wb[spec.DATA_SHEET_TITLE])]
    assert markers == [
        "【模具基本信息】",
        "【冷却系统】",
        "【顶出系统】",
        "【浇注系统 1】",
        "【型腔 1-1】",
        "【浇口 1-1-1】",
    ]


def test_export_endpoint_returns_xlsx():
    """导出端点返回该模具的 xlsx（块状结构，含其编号）。"""
    company = _make_tenant("导出端点租户", "mold-view-exp")
    user = _make_user(company)
    token = _token(user)
    mold_service.create_mold(user=user, mold_no="M-EXP-001", mold_name="导出模具")
    mold_id = Mold.objects.get(company=company, mold_no="M-EXP-001").id

    request = _authed("get", f"/api/molds/actions/export/{mold_id}/", token)
    response = molds_views.MoldExportView.as_view()(request, mold_id=mold_id)

    assert response.status_code == 200
    wb = load_workbook(BytesIO(_file_bytes(response)))
    values = _block_values(wb[spec.DATA_SHEET_TITLE], "【模具基本信息】")
    assert values["模具编号"] == "M-EXP-001"
    assert values["模具名称"] == "导出模具"


def test_export_endpoint_rejects_other_tenant_mold():
    """导出别的租户的模具必须报错（租户隔离）。"""
    company_a = _make_tenant("租户A", "mold-view-a")
    company_b = _make_tenant("租户B", "mold-view-b")
    user_b = _make_user(company_b, "user_b")
    mold_service.create_mold(user=user_b, mold_no="M-OTHER-001")
    mold_id = Mold.objects.get(company=company_b, mold_no="M-OTHER-001").id

    token = _token(_make_user(company_a, "user_a"))
    request = _authed("get", f"/api/molds/actions/export/{mold_id}/", token)

    with pytest.raises(BizException):
        molds_views.MoldExportView.as_view()(request, mold_id=mold_id)


# ---------------------------------------------------------------------------
# B 组 · 两阶段导入
# ---------------------------------------------------------------------------

def test_validate_endpoint_returns_ok_without_writing():
    """validate 通过 ⇒ 返回 import_id，但不写库。"""
    company = _make_tenant("校验端点租户", "mold-view-val")
    token = _token(_make_user(company))
    data = _payload_bytes()

    request = _upload_request(token, data)
    with patch.object(molds_views.masterdata_utils, "save_import_staging", return_value="a" * 32):
        response = molds_views.MoldImportValidateView.as_view()(request)

    body = _json_body(response)
    assert body["status"] == 0
    payload = body["data"]
    assert payload["status"] == "ok"
    assert payload["count"] == 1
    assert payload["import_id"] == "a" * 32
    assert payload["molds"][0]["mold_no"] == "M-VIEW-001"
    # 关键：校验阶段不落库
    assert Mold.objects.filter(company=company).count() == 0


def test_validate_endpoint_returns_error_list():
    """校验失败 ⇒ 给出错误清单地址与逐条错误，不写库。"""
    company = _make_tenant("校验失败租户", "mold-view-err")
    token = _token(_make_user(company))
    data = _payload_bytes(mold_no="M-VIEW-002", 应用场景="非法场景")

    request = _upload_request(token, data)
    with patch.object(molds_views, "_save_error_workbook", return_value="archives/export_lists/err.xlsx"):
        response = molds_views.MoldImportValidateView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "error"
    assert payload["error_count"] >= 1
    assert payload["error_file_url"] == "archives/export_lists/err.xlsx"
    assert payload["errors"][0]["message"]
    # 错误定位到「模块块 + 行号 + 字段」
    assert payload["errors"][0]["block"] == "模具基本信息"
    assert payload["errors"][0]["row"] > 0
    assert payload["errors"][0]["column"] == "应用场景"
    assert Mold.objects.filter(company=company).count() == 0


def test_validate_endpoint_requires_file():
    """没传文件必须报错，而不是静默通过。"""
    company = _make_tenant("缺文件租户", "mold-view-nofile")
    token = _token(_make_user(company))

    request = _authed("post", "/api/molds/actions/import-validate/", token, data={})
    request.DATA = {}

    with pytest.raises(BizException):
        molds_views.MoldImportValidateView.as_view()(request)


def test_commit_endpoint_creates_mold():
    """commit ⇒ 真正入库。"""
    company = _make_tenant("提交端点租户", "mold-view-cmt")
    token = _token(_make_user(company))
    data = _payload_bytes(模具名称="端点测试模具", 模具类型="注塑模具")

    request = _commit_request(token, "b" * 32)
    with patch.object(molds_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(molds_views.masterdata_utils, "clear_import_staging") as clear_mock:
        response = molds_views.MoldImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["created"] == ["M-VIEW-001"]
    assert payload["updated"] == []
    clear_mock.assert_called_once()

    mold = Mold.objects.get(company=company, mold_no="M-VIEW-001")
    assert mold.mold_name == "端点测试模具"
    assert mold.mold_type == "injection"


# ---------------------------------------------------------------------------
# C 组 · 模式透传
# ---------------------------------------------------------------------------

def test_commit_endpoint_create_mode_rejects_existing_mold_no():
    """create 模式：编号已存在 ⇒ 拒绝入库。"""
    company = _make_tenant("冲突租户", "mold-view-dup")
    user = _make_user(company)
    token = _token(user)
    mold_service.create_mold(user=user, mold_no="M-VIEW-001", mold_name="旧名称")

    data = _payload_bytes()
    request = _commit_request(token, "c" * 32, mode="create")
    with patch.object(molds_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(molds_views, "_save_error_workbook", return_value="archives/export_lists/err.xlsx"):
        response = molds_views.MoldImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "error"
    assert payload["error_count"] >= 1
    # 旧数据未被覆盖
    mold = Mold.objects.get(company=company, mold_no="M-VIEW-001")
    assert mold.mold_name == "旧名称"


def test_commit_endpoint_update_mode_overwrites_existing_mold():
    """update 模式：编号已存在 ⇒ 覆盖更新，不新增。"""
    company = _make_tenant("覆盖端点租户", "mold-view-upd")
    user = _make_user(company)
    token = _token(user)
    mold_service.create_mold(user=user, mold_no="M-VIEW-001", mold_name="旧名称")

    data = _payload_bytes(模具名称="端点测试模具")
    request = _commit_request(token, "d" * 32, mode="update")
    with patch.object(molds_views.masterdata_utils, "load_import_staging", return_value=data), \
            patch.object(molds_views.masterdata_utils, "clear_import_staging"):
        response = molds_views.MoldImportCommitView.as_view()(request)

    payload = _json_body(response)["data"]
    assert payload["status"] == "ok"
    assert payload["updated"] == ["M-VIEW-001"]
    assert payload["created"] == []

    assert Mold.objects.filter(company=company, mold_no="M-VIEW-001").count() == 1
    mold = Mold.objects.get(company=company, mold_no="M-VIEW-001")
    assert mold.mold_name == "端点测试模具"
