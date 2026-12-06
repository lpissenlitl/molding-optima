# -*- coding: utf-8 -*-
r"""「以传入为准」语义护栏。

统一口径：**库里最终状态 ≡ 传入数据所描述的状态** ——
传入没提到的，库里就不该有；传入里清空的，库里就要清掉。

覆盖三条写入路径：

- **A 组 · Excel 覆盖更新**：整块留空的冷却 / 顶出要删记录，块内没填的字段要清空，
  顶层没填的字段要清空，文件里少的射要删掉；
- **B 组 · 导出 ↔ 解析互为镜像**：射 / 型腔 / 浇口是**结构**，有标记行即存在，
  内容全空的空壳也要照实导出 / 解析，保证往返结构分毫不差；
- **C 组 · 前端 PUT**：显式 ``null`` 表达「清空」，``gating_systems: []`` 表达
  「删光所有射」，没传的字段保持原值不动。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_mold_incoming_authoritative.py -q
"""
import hashlib
import json
import os
import secrets
from datetime import datetime, timedelta
from io import BytesIO

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402
from django.test import Client  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from identity.models import Company, Token, User  # noqa: E402
from masterdata.models import (  # noqa: E402
    CoolingSystem,
    EjectionSystem,
    GatingSystem,
    Mold,
)
from masterdata.services.excel import mold_excel_service as excel  # noqa: E402
from masterdata.services.excel import mold_excel_spec as spec  # noqa: E402

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _make_tenant(name="以传入为准测试租户", slug="mold-authoritative"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="mold_authoritative"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="以传入为准测试",
        is_active=True,
    )


def _token(user) -> str:
    """签一个可用 token（raw token + sha256 落库）。"""
    raw = secrets.token_urlsafe(48)
    Token.objects.create(
        user=user,
        token=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        expires_at=datetime.now() + timedelta(hours=6),
    )
    return raw


def _client(user) -> Client:
    client = Client()
    client.defaults["HTTP_X_AUTH_TOKEN"] = _token(user)
    return client


def _make_workbook(blocks):
    """按块结构构造只含数据表的工作簿字节。

    ``blocks`` 每项为 ``(module_key, path, values)``；``values`` 的键是**字段名（中文）**，
    与用户在 Excel 里填的一致。没出现在 ``values`` 里的字段一律留空。
    """
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet(spec.DATA_SHEET_TITLE)

    row = 1
    for module_key, path, values in blocks:
        module = spec.MODULE_BY_KEY[module_key]
        ws.cell(row=row, column=1, value=spec.format_marker(module, path))
        row += 1
        for col in module.columns:
            ws.cell(row=row, column=1, value=col.label)
            if col.label in values:
                ws.cell(row=row, column=2, value=values[col.label])
            row += 1

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _import_update(user, company, blocks):
    """按 update 模式解析并入库（新建 / 覆盖走同一条路径）。"""
    data = _make_workbook(blocks)
    records, errors = excel.parse_mold_workbook(data, company.id, mode="update")
    assert not errors, f"update 模式不应报错：{errors}"
    excel.import_molds(user, records)
    return records


def _markers(data: bytes) -> list:
    """工作簿里的标记行文本列表（按出现顺序）。"""
    ws = load_workbook(BytesIO(data))[spec.DATA_SHEET_TITLE]
    result = []
    for row in range(1, (ws.max_row or 0) + 1):
        text = ws.cell(row=row, column=1).value
        if text and str(text).startswith("【"):
            result.append(str(text).strip())
    return result


def _marker(module_key, path) -> str:
    """模块标记行文本（如「【浇注系统 1】」）。"""
    return spec.format_marker(spec.MODULE_BY_KEY[module_key], path)


def _mold_dict(company, mold) -> dict:
    from masterdata.services import mold_service
    return mold_service.get_mold_info(company_id=company.id, mold_id=mold.id)


# ---------------------------------------------------------------------------
# A 组 · Excel 覆盖更新以文件为准
# ---------------------------------------------------------------------------

def test_update_with_blank_cooling_block_deletes_cooling_record():
    """文件里没有冷却块 ⇒ 库里的冷却系统要清掉（不能因为「没提到」而保留）。"""
    company = _make_tenant("冷却清空租户", "mold-clr-cooling")
    user = _make_user(company)

    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-CLR-001", "模具名称": "原名称"}),
        ("cooling", (), {"型腔冷却管径": 8.0}),
        ("gating", (1,), {"流道类型": "全冷流道"}),
    ])
    mold = Mold.objects.get(company=company, mold_no="M-CLR-001")
    assert CoolingSystem.objects.filter(mold=mold).count() == 1

    # 覆盖更新：文件里只有模具基本信息 ⇒ 冷却块留空
    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-CLR-001"}),
    ])

    assert CoolingSystem.objects.filter(mold=mold).count() == 0, \
        "文件里没有冷却块，库里的冷却记录应被删除"


def test_update_with_blank_ejection_block_deletes_ejection_record():
    """文件里没有顶出块 ⇒ 库里的顶出系统要清掉。"""
    company = _make_tenant("顶出清空租户", "mold-clr-ejection")
    user = _make_user(company)

    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-CLR-002"}),
        ("ejection", (), {"复位方式": "弹簧复位"}),
    ])
    mold = Mold.objects.get(company=company, mold_no="M-CLR-002")
    assert EjectionSystem.objects.filter(mold=mold).count() == 1

    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-CLR-002"}),
    ])

    assert EjectionSystem.objects.filter(mold=mold).count() == 0, \
        "文件里没有顶出块，库里的顶出记录应被删除"


def test_update_with_partial_block_clears_unfilled_fields():
    """块里没填的字段要清空 —— 不能保留库里旧值。"""
    company = _make_tenant("部分清空租户", "mold-clr-partial")
    user = _make_user(company)

    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-CLR-003"}),
        ("cooling", (), {"型腔冷却管径": 8.0, "型芯冷却管径": 10.0}),
    ])
    mold = Mold.objects.get(company=company, mold_no="M-CLR-003")
    cooling = CoolingSystem.objects.get(mold=mold)
    assert cooling.cooling_cavity_pipe_diameter == 8.0
    assert cooling.cooling_core_pipe_diameter == 10.0

    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-CLR-003"}),
        ("cooling", (), {"型腔冷却管径": 9.0}),
    ])

    cooling.refresh_from_db()
    assert cooling.cooling_cavity_pipe_diameter == 9.0
    assert cooling.cooling_core_pipe_diameter is None, \
        "文件里没填的字段应被清空，不能保留旧值"


def test_update_clears_unfilled_top_level_fields():
    """顶层字段同理：文件里没填 ⇒ 库里的旧值清空。"""
    company = _make_tenant("顶层清空租户", "mold-clr-top")
    user = _make_user(company)

    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-CLR-004", "模具名称": "原名称"}),
    ])
    mold = Mold.objects.get(company=company, mold_no="M-CLR-004")
    assert mold.mold_name == "原名称"

    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-CLR-004"}),
    ])

    mold.refresh_from_db()
    assert mold.mold_name is None, "文件里没填的顶层字段应被清空"


def test_update_with_fewer_shots_deletes_extra_shots():
    """文件里少写一射 ⇒ 库里多出来的那射要删掉（位置对齐 + 以传入为准）。"""
    company = _make_tenant("少射租户", "mold-clr-shots")
    user = _make_user(company)

    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-CLR-005"}),
        ("gating", (1,), {"流道类型": "全冷流道"}),
        ("gating", (2,), {"流道类型": "全热流道"}),
    ])
    mold = Mold.objects.get(company=company, mold_no="M-CLR-005")
    assert mold.gating_systems.count() == 2

    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-CLR-005"}),
        ("gating", (1,), {"流道类型": "全冷流道"}),
    ])

    assert mold.gating_systems.count() == 1, "文件里只有一射，库里多的那射应被删除"


# ---------------------------------------------------------------------------
# B 组 · 导出 ↔ 解析互为镜像
# ---------------------------------------------------------------------------

def test_export_keeps_fully_blank_shot_block():
    """全空的射也是结构项 —— 要照实导出，回导后结构才不丢。"""
    mold_data = {
        "mold_no": "M-EXP-001",
        "gating_systems": [
            {"runner_type": "cold_runner", "cavities": []},
            {"runner_type": None, "cavities": []},
        ],
    }
    markers = _markers(excel.build_mold_export_bytes(mold_data))

    assert markers.count(_marker("gating", (1,))) == 1
    assert _marker("gating", (2,)) in markers, "全空的射也是结构项，应照实导出"


def test_export_keeps_fully_blank_cavity_and_gate_blocks():
    """全空的型腔 / 浇口同样是结构项，照实导出。"""
    mold_data = {
        "mold_no": "M-EXP-002",
        "gating_systems": [
            {
                "runner_type": "cold_runner",
                "cavities": [
                    {"product_name": None, "gates": [{"gate_shape": None}]},
                ],
            },
        ],
    }
    markers = _markers(excel.build_mold_export_bytes(mold_data))

    assert _marker("cavity", (1, 1)) in markers, "全空的型腔也是结构项，应照实导出"
    assert _marker("gate", (1, 1, 1)) in markers, "全空的浇口也是结构项，应照实导出"


def test_export_keeps_blank_cavity_that_has_gate():
    """型腔自身留空但下面挂了浇口 ⇒ 型腔要留着（否则浇口成了孤儿）。"""
    mold_data = {
        "mold_no": "M-EXP-004",
        "gating_systems": [
            {
                "runner_type": "cold_runner",
                "cavities": [
                    {"product_name": None, "gates": [{"location_description": "顶面中心"}]},
                ],
            },
        ],
    }
    markers = _markers(excel.build_mold_export_bytes(mold_data))

    assert _marker("cavity", (1, 1)) in markers, "有浇口的型腔不应被丢掉"
    assert _marker("gate", (1, 1, 1)) in markers


def test_export_then_reimport_is_stable():
    """导出 → 回导（update）→ 再导出：两次导出内容一致，且不丢数据。"""
    company = _make_tenant("往返一致租户", "mold-roundtrip")
    user = _make_user(company)

    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-EXP-003", "模具名称": "往返"}),
        ("cooling", (), {"型腔冷却管径": 8.0}),
        ("gating", (1,), {"流道类型": "全冷流道"}),
        ("cavity", (1, 1), {"制品名称": "外壳"}),
        ("gate", (1, 1, 1), {"浇口位置描述": "顶面中心"}),
    ])
    mold = Mold.objects.get(company=company, mold_no="M-EXP-003")
    # 补一条全空的射（空壳结构）：导出时应保留，回导后仍在
    GatingSystem.objects.create(mold=mold)

    first = excel.build_mold_export_bytes(_mold_dict(company, mold))
    records, errors = excel.parse_mold_workbook(first, company.id, mode="update")
    assert not errors, f"导出文件应能被原样回导：{errors}"
    excel.import_molds(user, records)

    mold.refresh_from_db()
    assert mold.gating_systems.count() == 2, "空壳射是结构项，回导后不该消失"

    second = excel.build_mold_export_bytes(_mold_dict(company, mold))
    assert _markers(first) == _markers(second), "导出→回导→再导出应完全一致"


def test_blank_shot_block_with_cavity_is_kept():
    """射块留空但下面挂了型腔 ⇒ 保留这一射（否则型腔会变成孤儿）。"""
    company = _make_tenant("空父块租户", "mold-orphan-shot")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-ORPH-001"}),
        ("gating", (1,), {}),
        ("cavity", (1, 1), {"制品名称": "外壳"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)

    assert not errors, f"空父块 + 有子块不应报错：{errors}"
    gating = records[0]["gating_systems"]
    assert len(gating) == 1
    assert gating[0]["cavities"][0]["product_name"] == "外壳"


def test_blank_cavity_block_with_gate_is_kept():
    """型腔块留空但下面挂了浇口 ⇒ 保留这一型腔。"""
    company = _make_tenant("空型腔块租户", "mold-orphan-cavity")
    data = _make_workbook([
        ("mold", (), {"模具编号": "M-ORPH-002"}),
        ("gating", (1,), {"流道类型": "全冷流道"}),
        ("cavity", (1, 1), {}),
        ("gate", (1, 1, 1), {"浇口位置描述": "顶面中心"}),
    ])

    records, errors = excel.parse_mold_workbook(data, company.id)

    assert not errors, f"空型腔块 + 有浇口不应报错：{errors}"
    gating = records[0]["gating_systems"]
    assert len(gating) == 1
    assert len(gating[0]["cavities"]) == 1
    assert gating[0]["cavities"][0]["gates"][0]["location_description"] == "顶面中心"


# ---------------------------------------------------------------------------
# D 组 · 结构底底：新建时预置最小结构
# ---------------------------------------------------------------------------

def test_create_falls_back_to_minimal_structure():
    """新建时没给浇注结构 ⇒ 底底预置 1 射 1 型腔 1 浇口（与前端新建一致）。"""
    company = _make_tenant("结构底底租户", "mold-struct-fallback")
    user = _make_user(company)

    _import_update(user, company, [
        ("mold", (), {"模具编号": "M-STRUCT-001"}),
    ])

    mold = Mold.objects.get(company=company, mold_no="M-STRUCT-001")
    assert mold.gating_systems.count() == 1, "新建应预置一套浇注结构"
    gating = mold.gating_systems.first()
    assert gating.cavities.count() == 1, "应预置一个型腔"
    assert gating.cavities.first().gates.count() == 1, "应预置一个浇口"


# ---------------------------------------------------------------------------
# C 组 · 前端 PUT：显式 null / 空数组表达清空
# ---------------------------------------------------------------------------

def test_put_with_null_clears_cooling_system():
    """PUT 显式传 ``cooling_system: null`` ⇒ 冷却系统被删除。"""
    company = _make_tenant("PUT清空租户", "mold-put-null")
    user = _make_user(company)
    mold = Mold.objects.create(company=company, mold_no="M-PUT-001")
    CoolingSystem.objects.create(mold=mold, cooling_cavity_pipe_diameter=8.0)

    response = _client(user).put(
        f"/api/molds/{mold.id}/",
        data=json.dumps({"mold_no": "M-PUT-001", "cooling_system": None}),
        content_type="application/json",
    )

    assert response.status_code == 200
    assert response.json()["status"] == 0
    assert CoolingSystem.objects.filter(mold=mold).count() == 0, \
        "显式传 null 表示清空，冷却记录应被删除"


def test_put_with_empty_gating_systems_deletes_all_shots():
    """PUT 传 ``gating_systems: []`` ⇒ 删光所有射。"""
    company = _make_tenant("PUT删光租户", "mold-put-empty")
    user = _make_user(company)
    mold = Mold.objects.create(company=company, mold_no="M-PUT-002")
    GatingSystem.objects.create(mold=mold, runner_type="cold_runner")

    response = _client(user).put(
        f"/api/molds/{mold.id}/",
        data=json.dumps({"mold_no": "M-PUT-002", "gating_systems": []}),
        content_type="application/json",
    )

    assert response.status_code == 200
    assert response.json()["status"] == 0
    assert mold.gating_systems.count() == 0, "空数组表示删光所有射"


def test_put_without_field_keeps_existing_value():
    """PUT 没传的字段保持原值不动 —— 「以传入为准」不等于「没传也清空」。"""
    company = _make_tenant("PUT保留租户", "mold-put-keep")
    user = _make_user(company)
    mold = Mold.objects.create(company=company, mold_no="M-PUT-003", mold_name="保留名称")

    response = _client(user).put(
        f"/api/molds/{mold.id}/",
        data=json.dumps({"mold_no": "M-PUT-003"}),
        content_type="application/json",
    )

    assert response.status_code == 200
    assert response.json()["status"] == 0
    mold.refresh_from_db()
    assert mold.mold_name == "保留名称", "没传的字段不应被动到"
