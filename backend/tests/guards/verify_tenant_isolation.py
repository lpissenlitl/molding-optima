"""租户隔离护栏（连真实 DB）。

钉住两条租户口径：

1. 跨租户不可见 / 不可写
   - 6 类主数据详情：跨租户按 id 访问一律按「不存在」处理（防枚举）
   - 建档 / 创建工艺条件：不得引用他人主数据
   - 工艺参数：跨租户读 / 改 / 删 / 克隆 / 列表 / 版本树全部不可达
   - 批量删除：只删本公司记录，他人记录静默跳过
2. 超管未接管（company_id=None）⇒ 无可见数据
   - 主数据详情 / 工艺条件详情：按「不存在」处理
   - 工艺条件列表：返回空
   - 接管后（company_id=被接管公司）：正常可读

**为什么是 ``verify_`` 而不是 ``test_``**：仓库未启用 pytest-django
⇒ pytest 用例访问 DB 会被拦 ⇒ 连库的检查一律走本脚本（自带收集器 + 退出码）。

**脚本不留痕**：跑完清掉自己造出来的公司与记录。

运行：
  cd backend
  ..\.venv\Scripts\python.exe tests/guards/verify_tenant_isolation.py
"""
import os
import sys
import uuid
from pathlib import Path

import django

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

from extensions.exceptions import BizException  # noqa: E402
from identity.models import Company  # noqa: E402
from masterdata.models import (  # noqa: E402
    AuxiliaryEquipment,
    Filler,
    InjectionMoldingMachine,
    Mold,
    Polymer,
    Project,
)
from masterdata.services import (  # noqa: E402
    auxiliary_service,
    filler_service,
    injection_service,
    mold_service,
    polymer_service,
    project_service,
)
from process.models import ProcessCondition, ProcessParameter  # noqa: E402
from process.services import condition as condition_service  # noqa: E402
from process.services import parameter as parameter_service  # noqa: E402
from process.services.parameter_initialize import ParameterInitializeService  # noqa: E402


# ============================================================================
# 造数：两个互不相干的租户，各自一份 6 类主数据 + 一条带参数的工艺条件
# ============================================================================


def _build_tenant(tag: str) -> dict:
    """造一个租户：公司 + 6 类主数据 + 一条带工艺参数的工艺条件。"""
    code = f"GUARD{tag}{uuid.uuid4().hex[:6].upper()}"
    company = Company.objects.create(name=f"__护栏租户{tag}__", code=code)

    project = Project.objects.create(
        company=company,
        project_code=f"{code}P",
        project_name=f"护栏项目 {tag}",
    )
    mold = Mold.objects.create(
        company=company,
        mold_no=f"{code}M",
        mold_name=f"护栏模具 {tag}",
    )
    machine = InjectionMoldingMachine.objects.create(
        company=company,
        brand="GUARD",
        model=f"GUARD-{tag}",
        device_no=f"{code}D",
    )
    polymer = Polymer.objects.create(
        company=company,
        abbreviation="ABS",
        grade=f"{code}G",
    )
    auxiliary = AuxiliaryEquipment.objects.create(
        company=company,
        equipment_name=f"护栏辅助装置 {tag}",
        equipment_type="guard",
    )
    filler = Filler.objects.create(
        company=company,
        name=f"护栏填充物 {tag}",
        abbreviation="GF",
    )

    condition = ProcessCondition.objects.create(
        condition_no=f"{code}C",
        status="draft",
        origin_type="manual_creation",
        mold=mold,
        injection_machine=machine,
        polymer=polymer,
        company=company,
    )
    parameter = ProcessParameter.objects.create(
        process_condition=condition,
        param_source="manual",
        company=company,
    )

    return {
        "company": company,
        "project": project,
        "mold": mold,
        "machine": machine,
        "polymer": polymer,
        "auxiliary": auxiliary,
        "filler": filler,
        "condition": condition,
        "parameter": parameter,
    }


def _cleanup(tenant: dict) -> None:
    """清掉本脚本造出来的记录（不留痕）。"""
    company_id = tenant["company"].id
    ProcessParameter.all_objects.filter(
        process_condition__company_id=company_id
    ).delete()
    ProcessCondition.all_objects.filter(company_id=company_id).delete()
    Mold.all_objects.filter(company_id=company_id).delete()
    InjectionMoldingMachine.all_objects.filter(company_id=company_id).delete()
    Polymer.all_objects.filter(company_id=company_id).delete()
    AuxiliaryEquipment.all_objects.filter(company_id=company_id).delete()
    Filler.all_objects.filter(company_id=company_id).delete()
    Project.all_objects.filter(company_id=company_id).delete()
    Company.all_objects.filter(id=company_id).delete()


def _tree_contains(tree: list, parameter_id: int) -> bool:
    """版本树里是否出现指定 parameter_id（递归）。"""
    for node in tree or []:
        if node.get("id") == parameter_id:
            return True
        if _tree_contains(node.get("children") or [], parameter_id):
            return True
    return False


# ============================================================================
# 用例
# ============================================================================


def _case_masterdata_cross_tenant(a: dict, b: dict) -> None:
    """用例 1：A 租户读 B 租户的 6 类主数据详情 ⇒ 全部按「不存在」拒绝。"""
    a_id = a["company"].id
    readers = (
        ("模具", mold_service.get_mold_info, b["mold"].id),
        ("注塑机", injection_service.get_injection_machine_info, b["machine"].id),
        ("材料", polymer_service.get_polymer_info, b["polymer"].id),
        ("辅助装置", auxiliary_service.get_auxiliary_equipment_info, b["auxiliary"].id),
        ("填充物", filler_service.get_filler_info, b["filler"].id),
        ("项目", project_service.get_project_info, b["project"].id),
    )
    for name, reader, target_id in readers:
        try:
            reader(a_id, target_id)
        except BizException as exc:
            assert "不存在" in str(exc), (
                f"[{name}] 跨租户按 id 访问应按「不存在」处理（防枚举）, got {exc}"
            )
        else:
            raise AssertionError(f"[{name}] 跨租户读取主数据详情应被拒绝")
    print("[1] 6 类主数据详情跨租户全部拒绝（按「不存在」语义）OK")


def _case_initialize_cross_tenant(a: dict, b: dict) -> None:
    """用例 2：A 租户用 B 租户的模具走初始化建档 ⇒ 拒绝。"""
    try:
        ParameterInitializeService.initialize_from_masterdata(
            mold_id=b["mold"].id,
            injection_machine_id=b["machine"].id,
            polymer_id=b["polymer"].id,
            company_id=a["company"].id,
        )
    except BizException as exc:
        assert "模具不存在" in str(exc), f"应报模具不存在, got {exc}"
    else:
        raise AssertionError("引用他人模具建档应被拒绝")
    print("[2] 初始化建档引用他人模具被拒绝 OK")


def _case_create_condition_cross_tenant(a: dict, b: dict) -> None:
    """用例 3：A 租户用 B 租户的模具走创建工艺条件 ⇒ 拒绝。"""
    try:
        condition_service.create_condition(
            company_id=a["company"].id,
            organization_id=None,
            condition={
                "mold_id": b["mold"].id,
                "injection_machine_id": b["machine"].id,
                "polymer_id": b["polymer"].id,
            },
        )
    except BizException as exc:
        assert "模具不存在" in str(exc), f"应报模具不存在, got {exc}"
    else:
        raise AssertionError("创建工艺条件引用他人模具应被拒绝")
    print("[3] 创建工艺条件引用他人模具被拒绝 OK")


def _case_parameter_cross_tenant(a: dict, b: dict) -> None:
    """用例 4：A 租户读 / 改 / 删 / 克隆 B 租户的工艺参数 ⇒ 全部拒绝且不生效。"""
    a_id = a["company"].id
    b_id = b["company"].id
    parameter_id = b["parameter"].id

    # 读
    try:
        parameter_service.get_parameter(parameter_id, company_id=a_id)
    except BizException as exc:
        assert "不存在" in str(exc), f"跨租户读参数应按「不存在」处理, got {exc}"
    else:
        raise AssertionError("跨租户读工艺参数应被拒绝")

    # 改（并验证数据没被改掉）
    try:
        parameter_service.update_parameter(
            parameter_id, parameter={"inj_pres_1": 123.45}, company_id=a_id
        )
    except BizException as exc:
        assert "不存在" in str(exc), f"跨租户改参数应按「不存在」处理, got {exc}"
    else:
        raise AssertionError("跨租户改工艺参数应被拒绝")
    b["parameter"].refresh_from_db()
    assert b["parameter"].inj_pres_1 != 123.45, "跨租户改写不应落库"

    # 删（并验证没被软删）
    try:
        parameter_service.delete_parameter(parameter_id, company_id=a_id)
    except BizException as exc:
        assert "不存在" in str(exc), f"跨租户删参数应按「不存在」处理, got {exc}"
    else:
        raise AssertionError("跨租户删工艺参数应被拒绝")
    b["parameter"].refresh_from_db()
    assert not b["parameter"].is_deleted, "跨租户删除不应生效"

    # 克隆
    try:
        parameter_service.clone_round_from_parameter(parameter_id, company_id=a_id)
    except BizException as exc:
        assert "不存在" in str(exc), f"跨租户克隆参数应按「不存在」处理, got {exc}"
    else:
        raise AssertionError("跨租户克隆工艺参数应被拒绝")

    # 列表 / 版本树：不应出现 B 的参数
    total, items = parameter_service.list_parameters(company_id=a_id)
    assert all(item["id"] != parameter_id for item in items), "列表不应出现他人参数"
    tree = parameter_service.get_parameter_tree(company_id=a_id)
    assert not _tree_contains(tree, parameter_id), "版本树不应出现他人参数"

    # B 租户自己看得到自己的参数（正向对照，防「一律拒绝」的假绿）
    own = parameter_service.get_parameter(parameter_id, company_id=b_id)
    assert own["id"] == parameter_id, "本租户应能读到自己的工艺参数"
    print("[4] 工艺参数跨租户读 / 改 / 删 / 克隆 / 列表 / 版本树全部拒绝 OK")


def _case_batch_delete_cross_tenant(a: dict, b: dict) -> None:
    """用例 4b：A 租户批量删除时，B 租户的记录静默跳过。"""
    condition_service.batch_delete_condition(
        [b["condition"].id], company_id=a["company"].id
    )
    b["condition"].refresh_from_db()
    assert not b["condition"].is_deleted, "批量删除不应软删他人记录"
    print("[4b] 批量删除只作用于本公司记录 OK")


def _case_superuser_without_assume(a: dict, b: dict) -> None:
    """用例 5：超管未接管（company_id=None）⇒ 无可见数据。"""
    # 主数据详情
    try:
        mold_service.get_mold_info(None, a["mold"].id)
    except BizException as exc:
        assert "不存在" in str(exc), f"超管未接管应查不到, got {exc}"
    else:
        raise AssertionError("超管未接管不应看到主数据详情")

    # 工艺条件详情
    try:
        condition_service.get_condition(a["condition"].id, company_id=None)
    except BizException as exc:
        assert "不存在" in str(exc), f"超管未接管应查不到, got {exc}"
    else:
        raise AssertionError("超管未接管不应看到工艺条件详情")

    # 工艺条件列表
    total, items = condition_service.get_condition_list(company_id=None)
    assert total == 0 and not items, "超管未接管时工艺条件列表应为空"

    # 工艺参数列表
    total, items = parameter_service.list_parameters(company_id=None)
    assert total == 0 and not items, "超管未接管时工艺参数列表应为空"
    print("[5] 超管未接管：详情按「不存在」/ 列表为空 OK")


def _case_positive(a: dict, b: dict) -> None:
    """用例 6：正向对照 —— 本租户可读；接管后只跟被接管租户。"""
    a_id = a["company"].id
    b_id = b["company"].id

    info = mold_service.get_mold_info(a_id, a["mold"].id)
    assert info["id"] == a["mold"].id, "本租户应能读到自己的模具"

    condition = condition_service.get_condition(a["condition"].id, company_id=a_id)
    assert condition["id"] == a["condition"].id, "本租户应能读到自己的工艺条件"

    parameter = parameter_service.get_parameter(a["parameter"].id, company_id=a_id)
    assert parameter["id"] == a["parameter"].id, "本租户应能读到自己的工艺参数"

    # 接管视角：company_id=被接管公司 ⇒ 只看得到被接管公司的数据
    adopted = mold_service.get_mold_info(b_id, b["mold"].id)
    assert adopted["id"] == b["mold"].id, "接管后应能读到被接管公司的模具"
    try:
        mold_service.get_mold_info(b_id, a["mold"].id)
    except BizException:
        pass
    else:
        raise AssertionError("接管后不应看到未接管公司的模具")

    total, items = parameter_service.list_parameters(company_id=b_id)
    assert total >= 1, "接管后应能列出被接管公司的工艺参数"
    print("[6] 正向对照：本租户可读 / 接管后只跟被接管租户 OK")


def main():
    print("=" * 70)
    print("租户隔离验证（连真实 DB）")
    print("=" * 70)

    tenant_a = _build_tenant("A")
    tenant_b = _build_tenant("B")
    print(f"租户 A: company_id={tenant_a['company'].id}")
    print(f"租户 B: company_id={tenant_b['company'].id}")

    try:
        _case_masterdata_cross_tenant(tenant_a, tenant_b)
        _case_initialize_cross_tenant(tenant_a, tenant_b)
        _case_create_condition_cross_tenant(tenant_a, tenant_b)
        _case_parameter_cross_tenant(tenant_a, tenant_b)
        _case_batch_delete_cross_tenant(tenant_a, tenant_b)
        _case_superuser_without_assume(tenant_a, tenant_b)
        _case_positive(tenant_a, tenant_b)
    finally:
        for tenant in (tenant_a, tenant_b):
            _cleanup(tenant)
        print("[清理] 已清掉本次造出的公司与记录")

    print("\n=== verify_tenant_isolation PASSED ===")
    return True


if __name__ == "__main__":
    ok = main()
    sys.exit(0 if ok else 1)
