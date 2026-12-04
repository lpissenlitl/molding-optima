# -*- coding: utf-8 -*-
r"""调机归档为工艺档案 · 护栏用例。

背景：智能调机页的「归档为工艺档案」——
调机链路存的是「试过什么」（含不合格轮次、缺陷记录、迭代轨迹），
工艺档案库存的是「合格且可复用的工艺」，两者是不同业务对象，
故归档 = 另起一条独立档案，而不是把原调机 condition 就地转正。

口径（逐条钉住）：
1. 只有**已保存评价且评价为「合格」**的轮次可归档（后端强制，前端禁用按钮只是提示层）；
2. 归档档 origin_type 固定 'tuning_archive'（调机归档），condition_no 由后端生成；
3. 首版参数沿用源轮次的**落库值**（不用前端快照），parent 指向源版本 ⇒ 血缘可追；
4. 归档不影响原调机 condition（origin_type / 指针 / 轮次数都不变）；
5. 归档档能进工艺档案列表（列表只排除调机建档记录 ai_recommendation，不排除 tuning_archive）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_tuning_archive.py -q

【注意】**用例连真实库** ⇒ 打 ``@pytest.mark.django_db``：
pytest-django 会建 test 库，并把每个用例包在事务里（用例结束回滚）⇒ 不污染开发库。
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from extensions.exceptions import BizException  # noqa: E402
from identity.models import Company  # noqa: E402
from masterdata.models import (  # noqa: E402
    GatingSystem,
    InjectionMoldingMachine,
    InjectionUnit,
    Mold,
    Polymer,
)
from process.exceptions import ERROR_PROCESS_PARAMETER_NOT_FOUND  # noqa: E402
from process.models import ProcessCondition, TuningRecord  # noqa: E402
from process.services import condition as cond  # noqa: E402

# 本文件所有用例都要真库（建档 / 归档 / 列表过滤都落在 ORM 上）
pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 测试数据
# ---------------------------------------------------------------------------


@pytest.fixture
def masterdata():
    """最小主数据：1 公司 + 1 模具（带 1 个浇口）+ 1 机台（带 1 个射台）+ 1 材料。

    公司归属是必填前提：service 层按 company_id 收敛可见数据
    （company_id 为 None 意为「无租户上下文」⇒ 查不到任何记录）。
    """
    company = Company.objects.create(name="归档测试公司", code="TUN-ARCH-TEST")
    mold = Mold.objects.create(
        company=company, mold_no="ARCH-M1", mold_name="归档测试模具",
    )
    GatingSystem.objects.create(mold=mold)
    machine = InjectionMoldingMachine.objects.create(
        company=company, brand="TEST", model="ARCH-100", device_no="DEV-ARCH",
    )
    InjectionUnit.objects.create(machine=machine, unit_code="U1")
    polymer = Polymer.objects.create(
        company=company, abbreviation="PP", grade="ARCH-GP", manufacturer="TEST",
    )
    return {"company": company, "mold": mold, "machine": machine, "polymer": polymer}


def _condition_payload(masterdata) -> dict:
    """建档用的 condition 字段（身份键：模具 + 机台 + 材料）。"""
    return {
        "mold_id": masterdata["mold"].id,
        "injection_machine_id": masterdata["machine"].id,
        "polymer_id": masterdata["polymer"].id,
    }


@pytest.fixture
def tuning_round(masterdata):
    """一条调机档：condition(origin_type=ai_recommendation) + 首轮 parameter。"""
    info = cond.create_condition(
        company_id=masterdata["company"].id,
        organization_id=None,
        condition={
            **_condition_payload(masterdata),
            "origin_type": "ai_recommendation",
        },
        parameter={"inj_pres_1": 50.0, "inj_spd_1": 80.0},
    )
    condition = ProcessCondition.objects.get(id=info["id"])
    parameter = condition.process_parameters.order_by("seq_idx", "id").first()
    return {"condition": condition, "parameter": parameter}


def _mark_result(parameter, result: str) -> None:
    """给某一轮补一条试模评价（result 决定该轮是否可归档）。"""
    TuningRecord.objects.create(
        process_parameter=parameter, result=result, company_id=parameter.company_id,
    )


def _archive(parameter, masterdata) -> dict:
    """执行归档（测试里的统一入口）。"""
    return cond.archive_tuning_round_to_archive(
        source_parameter_id=parameter.id,
        condition_data=_condition_payload(masterdata),
        company_id=masterdata["company"].id,
        organization_id=None,
    )


# ---------------------------------------------------------------------------
# 1. 合格轮次 ⇒ 归档成功
# ---------------------------------------------------------------------------


def test_archive_qualified_round_creates_independent_archive(masterdata, tuning_round):
    """合格轮次 ⇒ 另起一条独立档案：origin_type 固定、编号自动生成、指针指向链首。"""
    parameter = tuning_round["parameter"]
    _mark_result(parameter, "qualified")

    info = _archive(parameter, masterdata)

    archived = ProcessCondition.objects.get(id=info["id"])
    assert archived.id != tuning_round["condition"].id, "归档 = 另起一条独立档案，不改原 condition"
    assert archived.origin_type == "tuning_archive", archived.origin_type
    assert archived.condition_no, "归档档案应有后端自动生成的工艺编号"

    head = archived.process_parameters.order_by("seq_idx", "id").first()
    assert archived.active_parameter_id == head.id, archived.active_parameter_id


def test_archive_copies_source_values_and_lineage(masterdata, tuning_round):
    """首版参数沿用源轮次落库值 + parent 指向源版本（血缘可追）。"""
    parameter = tuning_round["parameter"]
    _mark_result(parameter, "qualified")

    info = _archive(parameter, masterdata)
    archived = ProcessCondition.objects.get(id=info["id"])
    head = archived.process_parameters.order_by("seq_idx", "id").first()

    assert head.inj_pres_1 == 50.0, head.inj_pres_1
    assert head.inj_spd_1 == 80.0, head.inj_spd_1
    assert head.parent_param_id == parameter.id, head.parent_param_id
    assert head.param_source == parameter.param_source, head.param_source
    assert "调机" in (head.change_note or ""), head.change_note
    # 源轮次本身不被改动
    parameter.refresh_from_db()
    assert parameter.inj_pres_1 == 50.0, parameter.inj_pres_1


def test_archive_does_not_touch_source_condition(masterdata, tuning_round):
    """归档不影响调机链路：原 condition 的起源 / 指针 / 轮次数都不变。"""
    parameter = tuning_round["parameter"]
    _mark_result(parameter, "qualified")
    source = tuning_round["condition"]

    _archive(parameter, masterdata)

    source.refresh_from_db()
    assert source.origin_type == "ai_recommendation", source.origin_type
    assert source.active_parameter_id == parameter.id, source.active_parameter_id
    assert source.process_parameters.count() == 1, source.process_parameters.count()


# ---------------------------------------------------------------------------
# 2. 前置口径（后端强制）
# ---------------------------------------------------------------------------


def test_archive_rejects_unqualified_round(masterdata, tuning_round):
    """不合格轮次 ⇒ 拒绝归档（档案只收合格工艺）。"""
    parameter = tuning_round["parameter"]
    _mark_result(parameter, "unqualified")

    with pytest.raises(BizException) as exc:
        _archive(parameter, masterdata)
    assert "合格" in str(exc.value), str(exc.value)


def test_archive_rejects_pending_round(masterdata, tuning_round):
    """评价仍是 pending ⇒ 拒绝归档（该轮还没保存试模结果）。"""
    parameter = tuning_round["parameter"]
    _mark_result(parameter, "pending")

    with pytest.raises(BizException) as exc:
        _archive(parameter, masterdata)
    assert "试模结果" in str(exc.value), str(exc.value)


def test_archive_rejects_round_without_feedback(masterdata, tuning_round):
    """完全没有评价记录 ⇒ 拒绝归档（与 pending 同分支）。"""
    parameter = tuning_round["parameter"]

    with pytest.raises(BizException) as exc:
        _archive(parameter, masterdata)
    assert "试模结果" in str(exc.value), str(exc.value)


def test_archive_rejects_missing_source(masterdata, tuning_round):
    """源轮次不存在 ⇒ 报「源调机轮次不存在」。"""
    with pytest.raises(BizException) as exc:
        cond.archive_tuning_round_to_archive(
            source_parameter_id=99999999,
            condition_data=_condition_payload(masterdata),
            company_id=masterdata["company"].id,
            organization_id=None,
        )
    assert exc.value.code == ERROR_PROCESS_PARAMETER_NOT_FOUND.code, exc.value


# ---------------------------------------------------------------------------
# 3. 归档档进工艺档案列表
# ---------------------------------------------------------------------------


def test_archived_entry_appears_in_archive_list(masterdata, tuning_round):
    """归档档进档案列表；调机建档记录仍被列表排除。"""
    parameter = tuning_round["parameter"]
    _mark_result(parameter, "qualified")
    info = _archive(parameter, masterdata)

    total, items = cond.get_condition_list(
        company_id=masterdata["company"].id, exclude_origin_type="ai_recommendation",
    )
    ids = [item["id"] for item in items]
    assert info["id"] in ids, "归档档应出现在工艺档案列表"
    assert tuning_round["condition"].id not in ids, "调机建档记录仍被档案列表排除"
    assert total >= 1, total
