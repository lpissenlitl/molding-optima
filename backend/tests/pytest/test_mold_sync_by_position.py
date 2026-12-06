# -*- coding: utf-8 -*-
r"""浇注系统嵌套同步「按位置对齐」护栏。

同步语义：**位置即身份**，不依赖 id。

- 库里的第 i 条 ↔ 传入的第 i 条
- 传入有、库里没有 ⇒ 新增
- 两边都有 ⇒ 就地更新（id 不变，不再删旧建新）
- 库里有、传入没有 ⇒ 删除

上游三条链路统一按位置表达身份：前端「第 N 射」、块状 Excel【浇注系统 N】、
宽表 Excel 行序。

覆盖四组：

- **A 组 · 不重建**：同内容重复提交 ⇒ 全部 id 不变（不再删旧建新、id 不再无限增长）
- **B 组 · 增删改判定**：位置对齐下正确区分新增 / 更新 / 删除
- **C 组 · 顺序语义**：删除中间项 ⇒ 内容前移；新增项 ⇒ 追加在尾部
- **D 组 · 端到端**：Excel 回导 ⇒ id 不变、内容正确

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_mold_sync_by_position.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from identity.models import Company, User  # noqa: E402
from masterdata.models import Cavity, Gate, GatingSystem, Mold  # noqa: E402
from masterdata.services import mold_service  # noqa: E402
from masterdata.services.excel import mold_excel_service as excel  # noqa: E402

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _make_tenant(name, slug):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="sync_user"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="同步测试",
        is_active=True,
    )


def _shot(tag: str, cavities: int = 1) -> dict:
    """构造一射（浇注系统）入参：tag 用于区分内容。"""
    return {
        "runner_type": "cold_runner",
        "total_product_weight": 100.0,
        "runner_weight": 10.0,
        "cavities": [
            {
                "cavity_count_per_shot": 1,
                "product_name": f"{tag}-型腔{i + 1}",
                "gates": [
                    {
                        "gate_shape": "circular",
                        "gate_type": "pin",
                        "gate_count": 1,
                        "location_description": f"{tag}-浇口{i + 1}",
                    }
                ],
            }
            for i in range(cavities)
        ],
    }


def _create_mold(user, mold_no, shots) -> Mold:
    mold_service.create_mold(user=user, mold_no=mold_no, gating_systems=shots)
    return Mold.objects.get(company=user.company, mold_no=mold_no)


def _snapshot(mold: Mold) -> dict:
    """收集全部子记录的 id 与内容，用于比对。"""
    gating = list(mold.gating_systems.order_by("id"))
    return {
        "gating_ids": [item.id for item in gating],
        "gating_contents": [item.total_product_weight for item in gating],
        "cavity_ids": [c.id for c in Cavity.objects.filter(gating_system__mold=mold).order_by("id")],
        "cavity_names": [
            c.product_name for c in Cavity.objects.filter(gating_system__mold=mold).order_by("id")
        ],
        "gate_ids": [g.id for g in Gate.objects.filter(cavity__gating_system__mold=mold).order_by("id")],
    }


def _product_names(mold: Mold) -> list:
    return [
        c.product_name
        for c in Cavity.objects.filter(gating_system__mold=mold).order_by("id")
    ]


# ---------------------------------------------------------------------------
# A 组 · 不重建
# ---------------------------------------------------------------------------

def test_repeated_sync_keeps_all_ids_stable():
    """同内容重复提交 ⇒ 全部子记录 id 不变（不再删旧建新）。"""
    company = _make_tenant("位置对齐租户A", "mold-pos-a")
    user = _make_user(company)

    mold = _create_mold(user, "M-POS-A", [_shot("A"), _shot("B", cavities=2)])
    before = _snapshot(mold)

    mold_service.update_mold_info(
        company.id,
        mold.id,
        mold_no=mold.mold_no,
        gating_systems=[_shot("A"), _shot("B", cavities=2)],
    )

    after = _snapshot(mold)
    assert after["gating_ids"] == before["gating_ids"], "浇注系统不应被重建"
    assert after["cavity_ids"] == before["cavity_ids"], "型腔不应被重建"
    assert after["gate_ids"] == before["gate_ids"], "浇口不应被重建"
    assert len(after["gating_ids"]) == 2
    assert len(after["cavity_ids"]) == 3


def test_update_returns_current_content():
    """更新接口返回的必须是当前内容（不能是更新前的缓存值）。"""
    company = _make_tenant("位置对齐租户A2", "mold-pos-a2")
    user = _make_user(company)

    mold = _create_mold(user, "M-POS-A2", [_shot("A")])

    result = mold_service.update_mold_info(
        company.id,
        mold.id,
        mold_no=mold.mold_no,
        gating_systems=[_shot("A", cavities=2)],
    )

    assert len(result["gating_systems"]) == 1
    assert len(result["gating_systems"][0]["cavities"]) == 2


def test_create_returns_nested_structure():
    """新建接口返回体应包含完整嵌套结构（浇注系统 / 型腔 / 浇口）。"""
    company = _make_tenant("位置对齐租户A3", "mold-pos-a3")
    user = _make_user(company)

    result = mold_service.create_mold(
        user=user,
        mold_no="M-POS-A3",
        gating_systems=[_shot("A", cavities=2)],
    )

    assert len(result["gating_systems"]) == 1
    assert len(result["gating_systems"][0]["cavities"]) == 2
    assert len(result["gating_systems"][0]["cavities"][0]["gates"]) == 1


# ---------------------------------------------------------------------------
# B 组 · 增删改判定
# ---------------------------------------------------------------------------

def test_extra_incoming_appends_new_shot():
    """传入比库里多一射 ⇒ 追加新增，库里的旧 id 保持不变。"""
    company = _make_tenant("位置对齐租户B1", "mold-pos-b1")
    user = _make_user(company)

    mold = _create_mold(user, "M-POS-B1", [_shot("A")])
    before = _snapshot(mold)

    mold_service.update_mold_info(
        company.id,
        mold.id,
        mold_no=mold.mold_no,
        gating_systems=[_shot("A"), _shot("B")],
    )

    after = _snapshot(mold)
    assert after["gating_ids"][0] == before["gating_ids"][0], "原有射不应被重建"
    assert len(after["gating_ids"]) == 2
    assert after["cavity_names"] == ["A-型腔1", "B-型腔1"]


def test_missing_incoming_deletes_tail():
    """传入比库里少一射 ⇒ 尾部那射被删除。"""
    company = _make_tenant("位置对齐租户B2", "mold-pos-b2")
    user = _make_user(company)

    mold = _create_mold(user, "M-POS-B2", [_shot("A"), _shot("B")])
    before = _snapshot(mold)

    mold_service.update_mold_info(
        company.id,
        mold.id,
        mold_no=mold.mold_no,
        gating_systems=[_shot("A")],
    )

    after = _snapshot(mold)
    assert after["gating_ids"] == before["gating_ids"][:1], "尾部那射应被删除"
    assert after["cavity_names"] == ["A-型腔1"]


def test_incoming_ids_are_ignored():
    """传入项里带的 id 不参与匹配（位置说了算）。"""
    company = _make_tenant("位置对齐租户B3", "mold-pos-b3")
    user = _make_user(company)

    mold = _create_mold(user, "M-POS-B3", [_shot("A"), _shot("B")])
    before = _snapshot(mold)

    # 故意把两射的 id 对调传进来：按位置对齐 ⇒ 仍按位置落库
    swapped = [
        {**_shot("A"), "id": before["gating_ids"][1]},
        {**_shot("B"), "id": before["gating_ids"][0]},
    ]
    mold_service.update_mold_info(
        company.id,
        mold.id,
        mold_no=mold.mold_no,
        gating_systems=swapped,
    )

    after = _snapshot(mold)
    assert after["gating_ids"] == before["gating_ids"], "id 不应决定匹配"
    assert after["cavity_names"] == ["A-型腔1", "B-型腔1"], "内容应按位置落库"


# ---------------------------------------------------------------------------
# C 组 · 顺序语义
# ---------------------------------------------------------------------------

def test_deleting_middle_shifts_content_forward():
    """删掉中间一射 ⇒ 其后内容前移（位置即身份，删除即前移）。"""
    company = _make_tenant("位置对齐租户C1", "mold-pos-c1")
    user = _make_user(company)

    mold = _create_mold(user, "M-POS-C1", [_shot("A"), _shot("B"), _shot("C")])

    mold_service.update_mold_info(
        company.id,
        mold.id,
        mold_no=mold.mold_no,
        gating_systems=[_shot("A"), _shot("C")],
    )

    assert _product_names(mold) == ["A-型腔1", "C-型腔1"], "内容应前移且无重复"
    assert mold.gating_systems.count() == 2


def test_cavity_and_gate_follow_same_rule():
    """型腔 / 浇口层级同样按位置对齐（增删改判定一致）。"""
    company = _make_tenant("位置对齐租户C2", "mold-pos-c2")
    user = _make_user(company)

    mold = _create_mold(user, "M-POS-C2", [_shot("A", cavities=3)])

    # 型腔从 3 个减到 2 个 ⇒ 尾部那个被删
    mold_service.update_mold_info(
        company.id,
        mold.id,
        mold_no=mold.mold_no,
        gating_systems=[_shot("A", cavities=2)],
    )
    assert _product_names(mold) == ["A-型腔1", "A-型腔2"]

    # 浇口从 1 个加到 2 个 ⇒ 追加
    shot = _shot("A", cavities=2)
    shot["cavities"][0]["gates"].append({
        "gate_shape": "rectangular",
        "gate_type": "edge",
        "gate_count": 1,
        "location_description": "追加浇口",
    })
    mold_service.update_mold_info(
        company.id,
        mold.id,
        mold_no=mold.mold_no,
        gating_systems=[shot],
    )
    gating = mold.gating_systems.first()
    assert gating.cavities.first().gates.count() == 2


# ---------------------------------------------------------------------------
# D 组 · 端到端
# ---------------------------------------------------------------------------

def test_excel_reimport_keeps_ids_and_content():
    """Excel 回导 ⇒ 子记录 id 不变、内容与文件一致（不再重建）。"""
    company = _make_tenant("位置对齐租户D", "mold-pos-d")
    user = _make_user(company)

    mold = _create_mold(user, "M-POS-D", [_shot("A", cavities=2)])
    before = _snapshot(mold)

    mold_data = mold_service.get_mold_info(company.id, mold.id)
    exported = excel.build_mold_export_bytes(mold_data)
    records, errors = excel.parse_mold_workbook(exported, company.id, mode="update")
    assert not errors, f"导出文件再解析不应有错：{errors}"
    excel.import_molds(user, records)

    after = _snapshot(mold)
    assert after["gating_ids"] == before["gating_ids"], "回导不应重建浇注系统"
    assert after["cavity_ids"] == before["cavity_ids"], "回导不应重建型腔"
    assert after["gate_ids"] == before["gate_ids"], "回导不应重建浇口"
    assert after["cavity_names"] == before["cavity_names"]
