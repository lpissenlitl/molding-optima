# -*- coding: utf-8 -*-
r"""工艺档案多版本模型 · 护栏用例。

背景：工艺档案 = 一个工艺条件 (condition) + 一组「都是合格工艺」的版本 (parameter)
+ 一个「当前使用」指针 (condition.active_parameter)。

口径（逐条钉住）：
1. 当前使用版 = 指针指向的那条；追加新版本后指针自动指向新条；
2. 历史版本**只读**：就地修改只对当前使用版开放，要改历史版请基于它追加新版本；
3. 血缘 = 链首的 parent 指向的跨 condition 源版本（一级判断，不递归）；
4. 指针为空或指向软删行 ⇒ 取参回落「最新追加版」（seq_idx 最大）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_archive_versions.py -q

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
from process.exceptions import (  # noqa: E402
    ERROR_PROCESS_ARCHIVE_VERSION_READONLY,
    ERROR_PROCESS_PARAMETER_NOT_FOUND,
)
from process.models import ProcessCondition, ProcessParameter  # noqa: E402
from process.services import condition as cond  # noqa: E402
from process.services.parameter import resolve_lineage_source  # noqa: E402

# 本文件所有用例都要真库（建档 / 追加版本 / 指针校验都落在 ORM 上）
pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 测试数据
# ---------------------------------------------------------------------------


def _setting_process(pres1: float = 50.0) -> dict:
    """前端 NEST 结构（setting_process）—— 只给一组压力值，其余取固定基准。

    形态与前端「参数表单」提交的结构一致：注射 / VP / 保压 / 熔胶 / 料筒 5 段。
    """
    return {
        "injection": {
            "table_data": [
                {"label": "压力", "sections": [pres1, 45.0, 40.0, 35.0, 30.0, 25.0]},
                {"label": "速度", "sections": [80.0] * 6},
                {"label": "位置", "sections": [10.0] * 6},
            ],
            "injection_time": 2.0,
            "delay_time": 0.5,
            "cooling_time": 15.0,
        },
        "vp_switch": {
            "mode": 0, "position": 50.0, "time": 1.0, "pressure": 30.0, "velocity": 40.0,
        },
        "holding": {
            "table_data": [
                {"label": "压力", "sections": [60.0] * 6},
                {"label": "速度", "sections": [50.0] * 6},
                {"label": "时间", "sections": [1.0] * 6},
            ],
        },
        "metering": {
            "table_data": [
                {"label": "压力", "sections": [80.0] * 6},
                {"label": "转速", "sections": [120.0] * 6},
                {"label": "背压", "sections": [10.0] * 6},
                {"label": "位置", "sections": [5.0] * 6},
            ],
            "delay_time": 1.0,
            "ending_position": 30.0,
        },
        "barrel_temperature": {
            "table_data": [{"label": "温度", "sections": [230.0] * 10}],
        },
    }


@pytest.fixture
def masterdata():
    """最小主数据：1 公司 + 1 模具（带 1 个浇口）+ 1 机台（带 1 个射台）+ 1 材料。

    公司归属是必填前提：service 层按 company_id 收敛可见数据
    （company_id 为 None 意为「无租户上下文」⇒ 查不到任何记录）。
    """
    company = Company.objects.create(name="档案测试公司", code="ARCH-TEST")
    mold = Mold.objects.create(
        company=company, mold_no="ARCH-M1", mold_name="档案测试模具",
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


def _create_archive(masterdata, parent_parameter_id=None) -> ProcessCondition:
    """建一条工艺档案（condition + 首条 parameter），返回 condition 实例。"""
    info = cond.create_condition(
        company_id=masterdata["company"].id,
        organization_id=None,
        condition=_condition_payload(masterdata),
        parameter={"inj_pres_1": 50.0, "inj_spd_1": 80.0},
        parent_parameter_id=parent_parameter_id,
    )
    return ProcessCondition.objects.get(id=info["id"])


@pytest.fixture
def archive(masterdata):
    """一条有 2 个版本的档案：v1（链首）+ v2（当前使用版）。"""
    condition = _create_archive(masterdata)
    v1 = condition.process_parameters.order_by("seq_idx", "id").first()
    v2 = ProcessParameter.objects.create(
        process_condition=condition, inj_pres_1=52.0, company=masterdata["company"],
    )
    condition.update_info(active_parameter=v2)
    return {"condition": condition, "v1": v1, "v2": v2}


# ---------------------------------------------------------------------------
# 1. 追加版本（基于此版本调整）
# ---------------------------------------------------------------------------


def test_append_version_moves_pointer_and_increments_seq(masterdata, archive):
    """追加新版本 ⇒ 指针指向新条、seq_idx 递增、parent 指向基准版。"""
    condition = archive["condition"]
    base = archive["v1"]

    result = cond.append_parameter_version(
        condition_id=condition.id,
        base_parameter_id=base.id,
        parameter_data={"setting_process": _setting_process(pres1=55.0)},
        change_note="设备磨损，微调一段注射压力",
        param_source="manual_adjusted",
        company_id=masterdata["company"].id,
    )

    new_id = result["id"]
    assert new_id not in (base.id, archive["v2"].id), result

    condition.refresh_from_db()
    assert condition.active_parameter_id == new_id, "追加后指针必须指向新版本"

    new_param = ProcessParameter.objects.get(id=new_id)
    assert new_param.seq_idx > archive["v2"].seq_idx, new_param.seq_idx
    assert new_param.parent_param_id == base.id, "新版本的 parent 必须是基准版本"
    assert new_param.change_note == "设备磨损，微调一段注射压力", new_param.change_note
    assert new_param.param_source == "manual_adjusted", new_param.param_source


def test_append_version_returns_changed_fields_summary(masterdata, archive):
    """追加版本返回变更摘要（字段名 + 中文标签 + 旧值 → 新值）。"""
    result = cond.append_parameter_version(
        condition_id=archive["condition"].id,
        base_parameter_id=archive["v1"].id,
        parameter_data={"setting_process": _setting_process(pres1=55.0)},
        company_id=masterdata["company"].id,
    )

    changed = {item["field"]: item for item in result["changed_fields"]}
    assert "inj_pres_1" in changed, result["changed_fields"]
    assert changed["inj_pres_1"]["old"] == 50.0, changed["inj_pres_1"]
    assert changed["inj_pres_1"]["new"] == 55.0, changed["inj_pres_1"]
    assert changed["inj_pres_1"]["label"] == "一段注射压力", changed["inj_pres_1"]


def test_append_version_rejects_base_from_other_archive(masterdata, archive):
    """基准版本必须属于该档案 —— 不允许跨档案追加。"""
    other = _create_archive(masterdata)
    other_param = other.process_parameters.order_by("seq_idx", "id").first()

    with pytest.raises(BizException) as exc:
        cond.append_parameter_version(
            condition_id=archive["condition"].id,
            base_parameter_id=other_param.id,
            parameter_data={"setting_process": _setting_process()},
            company_id=masterdata["company"].id,
        )
    assert exc.value.code == ERROR_PROCESS_PARAMETER_NOT_FOUND.code, exc.value


# ---------------------------------------------------------------------------
# 2. 历史版本只读（覆盖护栏）
# ---------------------------------------------------------------------------


def test_update_record_rejects_history_version(masterdata, archive):
    """就地改历史版本 ⇒ 报「历史版本只读」，并提示基于该版本生成新版本。"""
    with pytest.raises(BizException) as exc:
        cond.update_record(
            archive["condition"].id,
            parameter_data={
                "parameter_id": archive["v1"].id,
                "setting_process": _setting_process(pres1=60.0),
            },
            company_id=masterdata["company"].id,
        )
    assert exc.value.code == ERROR_PROCESS_ARCHIVE_VERSION_READONLY.code, exc.value
    assert "只读" in str(exc.value), str(exc.value)


def test_update_record_allows_active_version(masterdata, archive):
    """就地改当前使用版 ⇒ 成功（历史版只读的另一半：当前版可改）。"""
    cond.update_record(
        archive["condition"].id,
        parameter_data={
            "parameter_id": archive["v2"].id,
            "setting_process": _setting_process(pres1=60.0),
        },
        company_id=masterdata["company"].id,
    )

    archive["v2"].refresh_from_db()
    assert archive["v2"].inj_pres_1 == 60.0, archive["v2"].inj_pres_1
    # 指针不因修改而漂移
    archive["condition"].refresh_from_db()
    assert archive["condition"].active_parameter_id == archive["v2"].id


# ---------------------------------------------------------------------------
# 3. 血缘（链首 parent → 跨 condition 源版本）
# ---------------------------------------------------------------------------


def test_lineage_is_none_without_external_source(archive):
    """链首无 parent ⇒ 无外部源头（手工新建 / 导入）。"""
    assert resolve_lineage_source(
        archive["condition"], company_id=archive["condition"].company_id
    ) is None


def test_lineage_resolves_cross_condition_source(masterdata, archive):
    """链首 parent 指向另一条档案的版本 ⇒ 血缘可解析到源档案。"""
    source_param = archive["v1"]
    derived = _create_archive(masterdata, parent_parameter_id=source_param.id)

    lineage = resolve_lineage_source(derived, company_id=masterdata["company"].id)
    assert lineage is not None, lineage
    assert lineage["condition_id"] == archive["condition"].id, lineage
    assert lineage["parameter_id"] == source_param.id, lineage
    assert lineage["is_deleted"] is False, lineage


def test_lineage_reports_deleted_source(masterdata, archive):
    """来源被软删 ⇒ 仍要显示「来源已删除」，不冒充「无源头」。"""
    source_param = archive["v1"]
    derived = _create_archive(masterdata, parent_parameter_id=source_param.id)

    source_param.soft_delete()

    lineage = resolve_lineage_source(derived, company_id=masterdata["company"].id)
    assert lineage is not None, lineage
    assert lineage["is_deleted"] is True, lineage
    assert lineage["parameter_id"] == source_param.id, lineage


def test_create_condition_with_parent_sets_chain_head_and_active(masterdata, archive):
    """create_condition(parent_parameter_id=…) ⇒ 链首 parent 正确、指针指向链首。"""
    source_param = archive["v1"]
    derived = _create_archive(masterdata, parent_parameter_id=source_param.id)

    chain_head = derived.process_parameters.order_by("seq_idx", "id").first()
    assert chain_head.parent_param_id == source_param.id, chain_head.parent_param_id
    assert derived.active_parameter_id == chain_head.id, derived.active_parameter_id


def test_create_condition_from_version_marks_derivation_origin(masterdata, archive):
    """另建工艺档案 ⇒ origin_type='archive_derivation'、链首 parent = 源版本。"""
    source_param = archive["v1"]
    info = cond.create_condition_from_version(
        source_parameter_id=source_param.id,
        condition_data=_condition_payload(masterdata),
        company_id=masterdata["company"].id,
        organization_id=None,
    )

    derived = ProcessCondition.objects.get(id=info["id"])
    assert derived.origin_type == "archive_derivation", derived.origin_type

    chain_head = derived.process_parameters.order_by("seq_idx", "id").first()
    assert chain_head.parent_param_id == source_param.id, chain_head.parent_param_id
    assert derived.active_parameter_id == chain_head.id, derived.active_parameter_id


# ---------------------------------------------------------------------------
# 4. 指针失效时的回落
# ---------------------------------------------------------------------------


def test_active_pointer_falls_back_when_null(archive):
    """指针为空 ⇒ 取参回落「最新追加版」（seq_idx 最大）。"""
    condition = archive["condition"]
    ProcessCondition.objects.filter(id=condition.id).update(active_parameter_id=None)
    condition.refresh_from_db()

    active = cond.resolve_active_parameter(condition)
    assert active.id == archive["v2"].id, active.id


def test_active_pointer_falls_back_when_target_deleted(archive):
    """指针指向软删行 ⇒ 取参回落「最新追加版」，不返回已删版本。"""
    condition = archive["condition"]
    archive["v2"].soft_delete()
    condition.refresh_from_db()

    active = cond.resolve_active_parameter(condition)
    assert active.id == archive["v1"].id, active.id
    assert active.is_deleted is False, active.is_deleted
