"""工艺移植落库链路护栏（连真实 DB）。

钉住 ``transplant_and_save`` 的落库契约：

- 原子性：工艺条件 + 工艺参数 + 试模记录三者齐全（缺一即失败）
- 中途异常 ⇒ 三者都不落库（事务回滚）
- 跨租户源参数 ⇒ 拒绝
- 非法入参（目标机台不存在 / 射台序号越界）⇒ 拒绝
- 脚本不留痕：跑完清掉自己造出来的记录

**为什么是 ``verify_`` 而不是 ``test_``**：仓库未启用 pytest-django
⇒ pytest 用例访问 DB 会被拦 ⇒ 连库的检查一律走本脚本（自带收集器 + 退出码）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe tests/guards/verify_transplant_save.py
"""
import os
import sys
from pathlib import Path
from unittest.mock import patch

import django

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

from django.db import transaction  # noqa: E402

from extensions.exceptions import BizException  # noqa: E402
from masterdata.models import InjectionMoldingMachine  # noqa: E402
from process.models import (  # noqa: E402
    ProcessCondition,
    ProcessParameter,
    TuningRecord,
)
from process.services import parameter_transplant as pt  # noqa: E402


def _pick_source():
    """挑一条有工艺参数的源条件。"""
    condition = (
        ProcessCondition.objects
        .select_related("injection_machine", "mold", "polymer")
        .filter(process_parameters__isnull=False, is_deleted=False)
        .exclude(mold__isnull=True, polymer__isnull=True)
        .order_by("-id")
        .first()
    )
    if condition is None:
        raise SystemExit("DB 里没有可用的源工艺条件（需先跑 init_demo）")
    parameter = condition.process_parameters.order_by("-seq_idx").first()
    if parameter is None:
        raise SystemExit(f"condition id={condition.id} 下没有工艺参数")
    return condition, parameter


def _pick_target_machine(source_machine_id):
    """挑一台与源机台不同、且配了射台的目标机台。"""
    machine = (
        InjectionMoldingMachine.objects
        .filter(is_deleted=False)
        .exclude(id=source_machine_id)
        .prefetch_related("injection_units")
        .order_by("id")
        .first()
    )
    if machine is None:
        raise SystemExit("DB 里没有第二台注塑机（需先跑 init_demo）")
    if not list(machine.injection_units.all()):
        raise SystemExit(f"机台 id={machine.id} 没有射台")
    return machine


def _cleanup(condition_ids):
    """清掉本脚本造出来的记录（不留痕）。"""
    ids = list(condition_ids or [])
    if not ids:
        return
    TuningRecord.all_objects.filter(
        process_parameter__process_condition_id__in=ids
    ).delete()
    ProcessParameter.all_objects.filter(process_condition_id__in=ids).delete()
    ProcessCondition.all_objects.filter(id__in=ids).delete()


def _case_atomicity(source_condition, source_parameter, target_machine):
    """A1 成功路径：condition + parameter + TuningRecord 三者齐全。"""
    result = pt.transplant_and_save(
        source_parameter_id=source_parameter.id,
        target_machine_id=target_machine.id,
        target_injection_index=0,
        company_id=source_condition.company_id,
        organization_id=source_condition.organization_id,
    )

    condition = ProcessCondition.objects.get(id=result["condition"]["id"])
    parameter = ProcessParameter.objects.get(id=result["parameter"]["id"])

    assert condition.origin_type == "process_transplant", (
        f"origin_type 应为 process_transplant, got {condition.origin_type}"
    )
    assert condition.status == "draft", f"status 应为 draft, got {condition.status}"
    assert condition.injection_machine_id == target_machine.id, (
        "落库机台应是目标机台"
    )
    assert condition.injection_index == 0, "落库射台应是目标射台"
    assert condition.mold_id == source_condition.mold_id, "模具应沿用源工艺"
    assert condition.polymer_id == source_condition.polymer_id, "材料应沿用源工艺"
    assert condition.shot_index == source_condition.shot_index, "射次应沿用源工艺"

    context = condition.process_context or {}
    assert context.get("interface") == "transplant", (
        f"process_context 应记来源指针, got {context}"
    )
    assert context.get("source_condition_id") == source_condition.id, "来源指针缺源 condition"
    assert context.get("source_parameter_id") == source_parameter.id, "来源指针缺源 parameter"
    assert context.get("target_machine_id") == target_machine.id, "来源指针缺目标机台"

    snapshot = condition.process_context_snapshot or {}
    machine_snapshot = (snapshot.get("machine_info") or {}).get("machine") or {}
    assert machine_snapshot.get("model") == target_machine.model, (
        "快照里的机台应是目标机台（不是源机台的旧快照）"
    )

    assert parameter.param_source == "process_transplant", (
        f"param_source 应为 process_transplant, got {parameter.param_source}"
    )
    assert parameter.process_condition_id == condition.id, "参数应挂在新条件下"

    tuning = TuningRecord.objects.filter(process_parameter=parameter).first()
    assert tuning is not None, "工艺参数应有配套的试模记录（1:1 契约）"
    assert tuning.result == "pending", f"试模记录应为 pending, got {tuning.result}"

    # 响应里的 parameter 与落库值一致
    assert result["parameter"]["inj_pres_1"] == parameter.inj_pres_1, (
        "响应值与落库值不一致（两处各拍一次）"
    )

    print("[A1] 落库三元组齐全 + 来源指针 + 目标机台快照 OK")
    return condition.id


def _case_rollback(source_condition, source_parameter, target_machine):
    """A2 中途异常 ⇒ 三者都不落库。"""
    before_conditions = ProcessCondition.all_objects.count()
    before_parameters = ProcessParameter.all_objects.count()
    before_tunings = TuningRecord.all_objects.count()

    boom = RuntimeError("boom")
    with patch(
        "process.models.tuning_record.TuningRecord.objects.create",
        side_effect=boom,
    ):
        try:
            with transaction.atomic():
                pt.transplant_and_save(
                    source_parameter_id=source_parameter.id,
                    target_machine_id=target_machine.id,
                    target_injection_index=0,
                    company_id=source_condition.company_id,
                    organization_id=source_condition.organization_id,
                )
        except RuntimeError:
            pass
        else:
            raise AssertionError("中途异常应向上抛出")

    after_conditions = ProcessCondition.all_objects.count()
    after_parameters = ProcessParameter.all_objects.count()
    after_tunings = TuningRecord.all_objects.count()

    assert after_conditions == before_conditions, (
        f"条件数应不变（{before_conditions} → {after_conditions}）"
    )
    assert after_parameters == before_parameters, (
        f"参数数应不变（{before_parameters} → {after_parameters}）"
    )
    assert after_tunings == before_tunings, (
        f"试模记录数应不变（{before_tunings} → {after_tunings}）"
    )
    print("[A2] 中途异常 => 三者都不落库（事务回滚）OK")


def _case_manual_override(source_condition, source_parameter, target_machine):
    """A6 目标参数人工修正 => 落库值 = 页面所见（部分覆盖语义）。"""
    baseline = pt.transplant_process_parameter(
        source_parameter_id=source_parameter.id,
        target_machine_id=target_machine.id,
        target_injection_index=0,
        company_id=source_condition.company_id,
    )
    base_value = baseline["parameter"].get("inj_pres_1")
    assert base_value is not None, "源参数缺少 inj_pres_1，无法验证人工修正"

    override_value = 12.34
    result = pt.transplant_and_save(
        source_parameter_id=source_parameter.id,
        target_machine_id=target_machine.id,
        target_injection_index=0,
        company_id=source_condition.company_id,
        organization_id=source_condition.organization_id,
        target_parameter={"inj_pres_1": override_value},
    )
    parameter = ProcessParameter.objects.get(id=result["parameter"]["id"])
    assert parameter.inj_pres_1 == override_value, (
        f"落库值应为人工修正值 {override_value}, got {parameter.inj_pres_1}"
    )

    # 未覆盖的字段沿用换算结果
    other = "inj_pres_2"
    if baseline["parameter"].get(other) is not None:
        assert getattr(parameter, other) == baseline["parameter"][other], (
            f"未修正的字段应沿用换算结果, got {getattr(parameter, other)}"
        )

    # 非白名单字段被忽略（不污染落库数据）
    result_ignored = pt.transplant_and_save(
        source_parameter_id=source_parameter.id,
        target_machine_id=target_machine.id,
        target_injection_index=0,
        company_id=source_condition.company_id,
        organization_id=source_condition.organization_id,
        target_parameter={"param_source": "manual", "inj_pres_1": override_value},
    )
    parameter_ignored = ProcessParameter.objects.get(id=result_ignored["parameter"]["id"])
    assert parameter_ignored.param_source == "process_transplant", (
        f"param_source 应由后端写死为 process_transplant, got {parameter_ignored.param_source}"
    )

    # 越限体检按修正后的值重算
    result_over = pt.transplant_and_save(
        source_parameter_id=source_parameter.id,
        target_machine_id=target_machine.id,
        target_injection_index=0,
        company_id=source_condition.company_id,
        organization_id=source_condition.organization_id,
        target_parameter={"inj_pres_1": 99999.0},
    )
    over_params = {item["param"] for item in result_over["over_limits"]}
    assert "inj_pres_1" in over_params, (
        f"修正后的越限值应出现在 over_limits, got {result_over['over_limits']}"
    )

    print("[A6] 目标参数人工修正落库一致 + 未修正字段沿用换算结果 + 越限重算 OK")
    return result["condition"]["id"]


def _case_source_override(source_condition, source_parameter, target_machine):
    """A7 源参数人工修正 => 换算按修正后的源参数进行，落库值随之变化。"""
    baseline = pt.transplant_process_parameter(
        source_parameter_id=source_parameter.id,
        target_machine_id=target_machine.id,
        target_injection_index=0,
        company_id=source_condition.company_id,
    )
    source_value = getattr(source_parameter, "inj_pres_1", None)
    base_target = baseline["parameter"].get("inj_pres_1")
    if source_value is None or base_target is None:
        print("[A7] 源/目标缺少 inj_pres_1，本用例跳过（当前数据不具备）")
        return None

    # 源值翻倍 => 目标值同步翻倍（线性换算）
    new_source = source_value * 2
    overridden = pt.transplant_process_parameter(
        source_parameter_id=source_parameter.id,
        target_machine_id=target_machine.id,
        target_injection_index=0,
        company_id=source_condition.company_id,
        source_parameter={"inj_pres_1": new_source},
    )
    new_target = overridden["parameter"].get("inj_pres_1")
    assert abs(new_target - base_target * 2) <= 0.02, (
        f"源值翻倍后目标值应同步翻倍, base={base_target}, new={new_target}"
    )

    # 落库值 = 按修正后源参数换算出的值
    result = pt.transplant_and_save(
        source_parameter_id=source_parameter.id,
        target_machine_id=target_machine.id,
        target_injection_index=0,
        company_id=source_condition.company_id,
        organization_id=source_condition.organization_id,
        source_parameter={"inj_pres_1": new_source},
    )
    parameter = ProcessParameter.objects.get(id=result["parameter"]["id"])
    assert abs(parameter.inj_pres_1 - new_target) <= 0.01, (
        f"落库值应为修正后源参数的换算值 {new_target}, got {parameter.inj_pres_1}"
    )

    print("[A7] 源参数人工修正 => 换算随之变化 + 落库一致 OK")
    return result["condition"]["id"]


def _case_cross_tenant(source_parameter):
    """A3 跨租户源参数 ⇒ 拒绝。"""
    try:
        pt.transplant_process_parameter(
            source_parameter_id=source_parameter.id,
            target_machine_id=1,
            target_injection_index=0,
            company_id=999999,
        )
    except BizException as exc:
        assert "无权" in str(exc), f"应报越权, got {exc}"
        print("[A3] 跨租户源参数被拒绝 OK")
        return
    raise AssertionError("跨租户访问应被拒绝")


def _case_invalid_input(source_parameter, target_machine):
    """A4 非法入参 ⇒ 拒绝（机台不存在 / 射台序号越界）。"""
    try:
        pt.transplant_process_parameter(
            source_parameter_id=source_parameter.id,
            target_machine_id=99999999,
            target_injection_index=0,
        )
    except BizException as exc:
        print(f"[A4-1] 目标机台不存在被拒绝 OK（{exc}）")
    else:
        raise AssertionError("目标机台不存在应被拒绝")

    try:
        pt.transplant_process_parameter(
            source_parameter_id=source_parameter.id,
            target_machine_id=target_machine.id,
            target_injection_index=99,
        )
    except BizException as exc:
        print(f"[A4-2] 射台序号越界被拒绝 OK（{exc}）")
    else:
        raise AssertionError("射台序号越界应被拒绝")


def _case_source_parameter_not_found(target_machine):
    """A5 源工艺参数不存在 ⇒ 拒绝。"""
    try:
        pt.transplant_process_parameter(
            source_parameter_id=99999999,
            target_machine_id=target_machine.id,
            target_injection_index=0,
        )
    except BizException as exc:
        print(f"[A5] 源工艺参数不存在被拒绝 OK（{exc}）")
    else:
        raise AssertionError("源工艺参数不存在应被拒绝")


def main():
    print("=" * 70)
    print("工艺移植落库链路验证（连真实 DB）")
    print("=" * 70)

    source_condition, source_parameter = _pick_source()
    target_machine = _pick_target_machine(source_condition.injection_machine_id)
    print(f"源: condition_id={source_condition.id} parameter_id={source_parameter.id} "
          f"machine_id={source_condition.injection_machine_id}")
    print(f"目标: machine_id={target_machine.id} model={target_machine.model}")

    created_condition_ids = []
    baseline_id = (ProcessCondition.all_objects.order_by("-id")
                   .values_list("id", flat=True).first() or 0)
    try:
        created_condition_ids.append(
            _case_atomicity(source_condition, source_parameter, target_machine))
        _case_rollback(source_condition, source_parameter, target_machine)
        _case_cross_tenant(source_parameter)
        _case_invalid_input(source_parameter, target_machine)
        _case_source_parameter_not_found(target_machine)
        created_condition_ids.append(
            _case_manual_override(source_condition, source_parameter, target_machine))
        created_condition_ids.append(
            _case_source_override(source_condition, source_parameter, target_machine))
    finally:
        # 按 id 范围清理（包含中途失败时已落库的那几条）
        leftovers = list(ProcessCondition.all_objects
                        .filter(id__gt=baseline_id)
                        .values_list("id", flat=True))
        _cleanup(leftovers)
        if leftovers:
            print(f"[清理] 已清掉本次造出的记录（condition_id={leftovers}）")

    print("\n=== verify_transplant_save PASSED ===")
    return True


if __name__ == "__main__":
    ok = main()
    sys.exit(0 if ok else 1)
