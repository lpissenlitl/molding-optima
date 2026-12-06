# -*- coding: utf-8 -*-
r"""浇注系统「后端计算产物」自动补算护栏。

三个字段（注射重量 / 流道重量 / 投影面积）只存库，不进 Excel、不在前端展示，
由 ``masterdata.services.mold_service`` 在浇注系统落库后按参数自动补算。

覆盖四组口径：

- **A 组 · 重量口径**：热流道 / 冷流道 / 热转冷三种流道类型的算法分支。
- **B 组 · 参数完整性**：参数不全时不补算（保持空值），不写 0、不猜数。
- **C 组 · 投影面积**：单腔投影面积（mm²）汇总换算成 cm²；缺一个型腔就不算。
- **D 组 · 链路**：新建、编辑重算、Excel 回导重建后仍能算出来；schema 不接受入参。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_mold_gating_derived_fields.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from identity.models import Company, User  # noqa: E402
from masterdata.models import GatingSystem, Mold  # noqa: E402
from masterdata.schemas.mold import GatingSystemSchema  # noqa: E402
from masterdata.services import mold_service  # noqa: E402
from masterdata.services.excel import mold_excel_service as excel  # noqa: E402

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _make_tenant(name="补算测试租户", slug="mold-derived-test"):
    return Company.objects.create(name=name, tenant_slug=slug)


def _make_user(company, username="mold_deriver"):
    return User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="补算测试",
        is_active=True,
    )


def _gating(**overrides) -> dict:
    """构造一条浇注系统入参（默认冷流道、参数齐全）。"""
    payload = {
        "runner_type": "cold_runner",
        "total_product_weight": 130.0,
        "runner_weight": 18.0,
        "cavities": [
            {
                "cavity_count_per_shot": 1,
                "product_name": "外壳",
                "projected_area_per_cavity": 160.0,
            }
        ],
    }
    payload.update(overrides)
    return payload


def _create_mold(user, mold_no, gating_payloads) -> Mold:
    """建模具并返回库里的 Mold 对象。"""
    mold_service.create_mold(
        user=user,
        mold_no=mold_no,
        gating_systems=gating_payloads,
    )
    return Mold.objects.get(company=user.company, mold_no=mold_no)


def _gating_of(mold: Mold, index: int = 0) -> GatingSystem:
    return list(mold.gating_systems.order_by("id"))[index]


# ---------------------------------------------------------------------------
# A 组 · 重量口径
# ---------------------------------------------------------------------------

def test_cold_runner_derives_shot_and_runner_weight():
    """冷流道：注射重量 = 产品总重量 + 流道重量；流道重量 = 主流道重量。"""
    company = _make_tenant("冷流道补算租户", "mold-derived-cold")
    user = _make_user(company)

    mold = _create_mold(user, "M-DER-COLD", [_gating()])
    gating = _gating_of(mold)

    assert gating.estimated_shot_weight == 148.0
    assert gating.estimated_runner_weight == 18.0


def test_hot_runner_derives_shot_weight_without_runner():
    """热流道：注射重量 = 产品总重量；无冷流道残料 ⇒ 流道重量 = 0。"""
    company = _make_tenant("热流道补算租户", "mold-derived-hot")
    user = _make_user(company)

    mold = _create_mold(user, "M-DER-HOT", [
        _gating(runner_type="hot_runner", runner_weight=None)
    ])
    gating = _gating_of(mold)

    assert gating.estimated_shot_weight == 130.0
    assert gating.estimated_runner_weight == 0.0


def test_hot_to_cold_uses_cold_runner_formula():
    """热转冷含冷流道段 ⇒ 与冷流道同口径。"""
    company = _make_tenant("热转冷补算租户", "mold-derived-h2c")
    user = _make_user(company)

    mold = _create_mold(user, "M-DER-H2C", [
        _gating(runner_type="hot_to_cold")
    ])
    gating = _gating_of(mold)

    assert gating.estimated_shot_weight == 148.0
    assert gating.estimated_runner_weight == 18.0


# ---------------------------------------------------------------------------
# B 组 · 参数完整性
# ---------------------------------------------------------------------------

def test_missing_runner_weight_leaves_weight_fields_empty():
    """冷流道缺主流道重量 ⇒ 注射重量与流道重量都不补算（保持空值）。"""
    company = _make_tenant("缺流道重量租户", "mold-derived-norw")
    user = _make_user(company)

    mold = _create_mold(user, "M-DER-NORW", [
        _gating(runner_weight=None)
    ])
    gating = _gating_of(mold)

    assert gating.estimated_shot_weight is None
    assert gating.estimated_runner_weight is None


def test_missing_product_weight_leaves_shot_weight_empty():
    """缺产品总重量 ⇒ 注射重量不补算；流道重量不依赖它，仍按主流道重量算。"""
    company = _make_tenant("缺产品重量租户", "mold-derived-nopw")
    user = _make_user(company)

    mold = _create_mold(user, "M-DER-NOPW", [
        _gating(total_product_weight=None)
    ])
    gating = _gating_of(mold)

    assert gating.estimated_shot_weight is None
    assert gating.estimated_runner_weight == 18.0


def test_missing_runner_type_derives_nothing():
    """流道类型未填 ⇒ 无法分支，两个重量字段都不补算。"""
    company = _make_tenant("缺流道类型租户", "mold-derived-nort")
    user = _make_user(company)

    mold = _create_mold(user, "M-DER-NORT", [
        _gating(runner_type=None)
    ])
    gating = _gating_of(mold)

    assert gating.estimated_shot_weight is None
    assert gating.estimated_runner_weight is None


# ---------------------------------------------------------------------------
# C 组 · 投影面积
# ---------------------------------------------------------------------------

def test_projected_area_sums_cavities_and_converts_to_cm2():
    """投影面积 = Σ(单腔投影面积 mm² × 型腔数量)，再换算成 cm²（÷100）。"""
    company = _make_tenant("投影面积租户", "mold-derived-area")
    user = _make_user(company)

    mold = _create_mold(user, "M-DER-AREA", [
        _gating(cavities=[
            {
                "cavity_count_per_shot": 1,
                "product_name": "外壳",
                "projected_area_per_cavity": 160.0,
            },
            {
                "cavity_count_per_shot": 2,
                "product_name": "内框",
                "projected_area_per_cavity": 240.0,
            },
        ])
    ])
    gating = _gating_of(mold)

    # 160 × 1 + 240 × 2 = 640 mm² ⇒ 6.4 cm²
    assert gating.projected_area == 6.4


def test_projected_area_not_derived_when_one_cavity_missing():
    """任一型腔缺单腔投影面积 ⇒ 无法汇总，不补算（不写 0）。"""
    company = _make_tenant("投影面积缺值租户", "mold-derived-area-miss")
    user = _make_user(company)

    mold = _create_mold(user, "M-DER-AREA-MISS", [
        _gating(cavities=[
            {
                "cavity_count_per_shot": 1,
                "product_name": "外壳",
                "projected_area_per_cavity": 160.0,
            },
            {
                "cavity_count_per_shot": 1,
                "product_name": "内框",
            },
        ])
    ])
    gating = _gating_of(mold)

    assert gating.projected_area is None


def test_projected_area_is_none_when_no_cavity():
    """没有型腔 ⇒ 没有投影面积来源，不补算。"""
    company = _make_tenant("无型腔租户", "mold-derived-area-none")
    user = _make_user(company)

    mold = _create_mold(user, "M-DER-AREA-NONE", [_gating(cavities=[])])
    gating = _gating_of(mold)

    assert gating.projected_area is None


# ---------------------------------------------------------------------------
# D 组 · 链路
# ---------------------------------------------------------------------------

def test_update_recomputes_derived_fields():
    """编辑改了参数 ⇒ 自动重算，不留旧值（同步按位置对齐，不依赖 id）。"""
    company = _make_tenant("编辑重算租户", "mold-derived-update")
    user = _make_user(company)

    mold = _create_mold(user, "M-DER-UPD", [_gating()])
    gating = _gating_of(mold)
    gating_id = gating.id

    mold_service.update_mold_info(
        company.id,
        mold.id,
        mold_no=mold.mold_no,
        gating_systems=[{
            "runner_type": "cold_runner",
            "total_product_weight": 200.0,
            "runner_weight": 30.0,
        }],
    )

    gating.refresh_from_db()
    assert gating.id == gating_id, "就地更新，id 不应变化"
    assert gating.estimated_shot_weight == 230.0
    assert gating.estimated_runner_weight == 30.0


def test_excel_reimport_recomputes_derived_fields():
    """Excel 回导（覆盖模式）会重建浇注系统 ⇒ 补算必须跟着重建走，不能丢值。"""
    company = _make_tenant("回导补算租户", "mold-derived-reimport")
    user = _make_user(company)

    mold = _create_mold(user, "M-DER-REIMP", [_gating()])
    mold_data = mold_service.get_mold_info(company.id, mold.id)

    exported = excel.build_mold_export_bytes(mold_data)
    records, errors = excel.parse_mold_workbook(exported, company.id, mode="update")
    assert not errors, f"导出文件再解析不应有错：{errors}"
    excel.import_molds(user, records)

    gating = _gating_of(mold)
    assert gating.estimated_shot_weight == 148.0
    assert gating.estimated_runner_weight == 18.0
    assert gating.projected_area == 1.6


def test_schema_ignores_derived_fields():
    """后端计算产物不是入参：schema 传了也会被忽略（避免外部写脏值）。"""
    parsed = GatingSystemSchema(
        runner_type="cold_runner",
        total_product_weight=130.0,
        estimated_shot_weight=999.0,
        estimated_runner_weight=999.0,
        projected_area=999.0,
    )

    assert not hasattr(parsed, "estimated_shot_weight")
    assert not hasattr(parsed, "estimated_runner_weight")
    assert not hasattr(parsed, "projected_area")
