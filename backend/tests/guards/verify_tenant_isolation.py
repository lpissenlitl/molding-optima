"""租户隔离护栏（连真实 DB）。

钉住两条租户口径：

1. 跨租户不可见 / 不可写
   - 6 类主数据详情：跨租户按 id 访问一律按「不存在」处理（防枚举）
   - 建档 / 创建工艺条件：不得引用他人主数据
   - 工艺参数：跨租户读 / 改 / 删 / 克隆 / 列表 / 版本树全部不可达
   - 批量删除：只删本公司记录，他人记录静默跳过
   - 射台（注射单元）：不得借他人射台 id 改挂到本公司机台
   - identity 域（用户 / 角色 / 组织）：跨租户读 / 改 / 删 / 启停 / 批量删全部不可达，
     且不得把用户绑到他人角色 / 组织（跨租户提权）
   - 文件（filecenter）：跨租户读元信息 / 删文件不可达；
     文件归属 = 本公司 或 本人上传（超管未接管时仍可管理本人上传的文件）
   - 建档血缘：跨租户来源按「来源已删除」处理，不泄露他租户编号
2. 超管未接管（company_id=None）⇒ 无可见数据
   - 主数据详情 / 工艺条件详情：按「不存在」处理
   - 工艺条件列表：返回空
   - 接管后（company_id=被接管公司）：正常可读
   - identity 域：看不到任何租户用户 / 角色 / 组织
     （层次口径：超管未接管不得处理租户业务信息）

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
from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from filecenter.models import File  # noqa: E402
from filecenter.services import file_service  # noqa: E402
from identity.models import Company, Organization, Role, User  # noqa: E402
from identity.services import (  # noqa: E402
    company_service,
    role_service,
    user_service,
)
from masterdata.models import (  # noqa: E402
    AuxiliaryEquipment,
    Filler,
    InjectionMoldingMachine,
    InjectionUnit,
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
    """造一个租户：公司 + 6 类主数据 + 一条带工艺参数的工艺条件 + identity 域对象 + 射台。"""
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

    # 同租户派生档案：血缘指向本租户的上一条档案（血缘解析正向对照）
    derived_condition = ProcessCondition.objects.create(
        condition_no=f"{code}D",
        status="draft",
        origin_type="manual_creation",
        mold=mold,
        injection_machine=machine,
        polymer=polymer,
        company=company,
    )
    derived_parameter = ProcessParameter.objects.create(
        process_condition=derived_condition,
        param_source="manual",
        company=company,
        parent_param=parameter,
    )

    # identity 域：组织 / 角色 / 租户管理员 / 普通用户
    organization = Organization.objects.create(
        company=company,
        name=f"护栏组织 {tag}",
        code=f"{code}O",
        org_type="department",
        level=0,
        path=f"/{code}O",
        sort_order=1,
    )
    role = Role.objects.create(
        company=company,
        name=f"护栏角色 {tag}",
        code=f"{code}R",
        is_active=True,
    )
    admin_user = User.objects.create(
        company=company,
        organization=organization,
        username=f"guard_admin_{tag}_{uuid.uuid4().hex[:6]}",
        password=hash_pwd("Guard@123456"),
        engineer_name=f"护栏管理员 {tag}",
        is_active=True,
        is_tenant_admin=True,
    )
    member_user = User.objects.create(
        company=company,
        organization=organization,
        username=f"guard_member_{tag}_{uuid.uuid4().hex[:6]}",
        password=hash_pwd("Guard@123456"),
        engineer_name=f"护栏成员 {tag}",
        is_active=True,
    )

    # 射台（注射单元）：挂在本公司机台上
    unit = InjectionUnit.objects.create(
        machine=machine,
        unit_code=f"S{tag}",
    )

    # 文件：本公司文件（上传者为本公司管理员）
    file_obj = File.objects.create(
        company=company,
        organization=organization,
        filename=f"guard_{tag}.txt",
        mime_type="text/plain",
        size=128,
        md5=uuid.uuid4().hex,
        storage_path=f"guard/{code}.txt",
        uploaded_by=admin_user,
        owner_business_type="mold",
        owner_business_id=mold.id,
        usage_type="mold",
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
        "derived_condition": derived_condition,
        "derived_parameter": derived_parameter,
        "organization": organization,
        "role": role,
        "admin_user": admin_user,
        "member_user": member_user,
        "unit": unit,
        "file": file_obj,
    }


def _build_platform_superuser() -> dict:
    """造一个不属任何租户的平台超管 —— 用于校验「超管未接管」口径。"""
    username = f"guard_super_{uuid.uuid4().hex[:8]}"
    user = User.objects.create(
        username=username,
        password=hash_pwd("Guard@123456"),
        engineer_name="护栏平台超管",
        is_active=True,
        is_staff=False,
        is_superuser=True,
    )
    # 超管未接管时上传的文件：无租户归属，应仍由上传者本人管理
    guard_mold = Mold.objects.create(company=None, mold_no=f"GUARD_SUPER_{uuid.uuid4().hex[:6]}")
    file_obj = File.objects.create(
        company=None,
        filename="guard_super.txt",
        mime_type="text/plain",
        size=64,
        md5=uuid.uuid4().hex,
        storage_path="guard/super.txt",
        uploaded_by=user,
        owner_business_type="mold",
        owner_business_id=guard_mold.id,
        usage_type="mold",
    )
    return {"user": user, "username": username, "file": file_obj, "mold": guard_mold}


def _build_cross_lineage(a: dict, b: dict) -> dict:
    """造一条跨租户血缘：A 的派生档案指向 B 的参数。

    绕过写入侧校验（写入侧已按租户拦截），
    直接落库模拟脏数据 / 历史遗留数据，用于校验读取侧的防泄露。
    """
    code = f"GUARDX{uuid.uuid4().hex[:6].upper()}"
    condition = ProcessCondition.objects.create(
        condition_no=f"{code}C",
        status="draft",
        origin_type="manual_creation",
        mold=a["mold"],
        injection_machine=a["machine"],
        polymer=a["polymer"],
        company=a["company"],
    )
    parameter = ProcessParameter.objects.create(
        process_condition=condition,
        param_source="manual",
        company=a["company"],
        parent_param=b["parameter"],
    )
    return {"condition": condition, "parameter": parameter}


def _cleanup(tenant: dict) -> None:
    """清掉本脚本造出来的记录（不留痕）。"""
    company_id = tenant["company"].id
    # identity 域：先删引用方（User.organization / Organization.manager 均为 SET_NULL）
    User.all_objects.filter(company_id=company_id).delete()
    Role.all_objects.filter(company_id=company_id).delete()
    Organization.all_objects.filter(company_id=company_id).delete()
    # 射台：机台删除会 CASCADE 连带，显式清理更稳
    InjectionUnit.objects.filter(machine__company_id=company_id).delete()
    # 文件：uploaded_by 为 SET_NULL，显式清理更稳
    File.all_objects.filter(company_id=company_id).delete()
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


def _case_injection_unit_cross_tenant(a: dict, b: dict) -> None:
    """用例 7：A 租户改机台时传入 B 租户的射台 id ⇒ 拒绝，且 B 的射台未被改挂。"""
    a_id = a["company"].id
    b_unit = b["unit"]
    original_code = b_unit.unit_code

    try:
        injection_service.update_injection_machine(
            company_id=a_id,
            injection_machine_id=a["machine"].id,
            device_no=a["machine"].device_no,
            injection_units=[{"id": b_unit.id, "unit_code": "HACKED"}],
        )
    except BizException as exc:
        assert "不存在" in str(exc), f"跨租户改挂射台应按「不存在」处理, got {exc}"
    else:
        raise AssertionError("跨租户改挂射台应被拒绝")

    b_unit.refresh_from_db()
    assert b_unit.machine_id == b["machine"].id, "他人射台不应被改挂到本公司机台"
    assert b_unit.unit_code == original_code, "他人射台不应被篡改"

    # 不存在的射台 id：按「不存在」处理，不应抛 500
    try:
        injection_service.update_injection_machine(
            company_id=a_id,
            injection_machine_id=a["machine"].id,
            device_no=a["machine"].device_no,
            injection_units=[{"id": 999999999, "unit_code": "X"}],
        )
    except BizException as exc:
        assert "不存在" in str(exc), f"非法射台 id 应按「不存在」处理, got {exc}"
    else:
        raise AssertionError("不存在的射台 id 应被拒绝")

    # 正向对照：本租户射台可正常更新
    a_unit = a["unit"]
    injection_service.update_injection_machine(
        company_id=a_id,
        injection_machine_id=a["machine"].id,
        device_no=a["machine"].device_no,
        injection_units=[{"id": a_unit.id, "unit_code": "OWN1"}],
    )
    a_unit.refresh_from_db()
    assert a_unit.unit_code == "OWN1", "本租户射台应能正常更新"
    print("[7] 射台跨租户改挂被拒 / 他人射台未被篡改 / 非法 id 不 500 OK")


def _case_identity_cross_tenant(a: dict, b: dict, platform_super: User) -> None:
    """用例 8：identity 域（用户 / 角色 / 组织）跨租户读写一律拒绝。"""
    a_id = a["company"].id
    a_admin = a["admin_user"]
    b_member = b["member_user"]

    # --- 用户：读 ---
    try:
        user_service.get_user_info(user_id=b_member.id, company_id=a_id)
    except BizException as exc:
        assert "不存在" in str(exc), f"跨租户读用户应按「不存在」处理, got {exc}"
    else:
        raise AssertionError("跨租户读用户应被拒绝")

    # --- 用户：写（改 / 删 / 启停 / 重置密码）---
    user_calls = (
        ("改", lambda: user_service.update_user_info(
            operator=a_admin, user_id=b_member.id, engineer_name="HACK")),
        ("删", lambda: user_service.delete_user(
            operator=a_admin, user_id=b_member.id)),
        ("启用", lambda: user_service.enable_user(
            operator=a_admin, user_id=b_member.id)),
        ("禁用", lambda: user_service.disable_user(
            operator=a_admin, user_id=b_member.id)),
        ("重置密码", lambda: user_service.reset_password(
            operator=a_admin, user_id=b_member.id, password="Guard@123456")),
    )
    for label, call in user_calls:
        try:
            call()
        except BizException as exc:
            assert "不存在" in str(exc), \
                f"跨租户{label}用户应按「不存在」处理, got {exc}"
        else:
            raise AssertionError(f"跨租户{label}用户应被拒绝")

    b_member.refresh_from_db()
    assert b_member.engineer_name != "HACK", "跨租户改写不应落库"
    assert b_member.is_active, "跨租户禁用不应生效"
    assert not b_member.is_deleted, "跨租户删除不应软删他人用户"

    # --- 批量删除只作用本公司 ---
    assert user_service.batch_delete_user(
        a_admin, [b_member.id]) == 0, "批量删除不应删到他人用户"
    b_member.refresh_from_db()
    assert not b_member.is_deleted, "批量删除不应软删他人用户"

    # --- 跨租户绑定角色（提权）---
    try:
        user_service.update_user_info(
            operator=a_admin, user_id=a["member_user"].id, roles=[b["role"].id]
        )
    except BizException as exc:
        assert "角色不存在" in str(exc), f"跨租户绑定角色应被拒绝, got {exc}"
    else:
        raise AssertionError("跨租户绑定角色应被拒绝")
    assert not b["role"].belong_users.filter(
        id=a["member_user"].id).exists(), "不应绑上他人角色"

    # --- 跨租户绑定组织 ---
    try:
        user_service.update_user_info(
            operator=a_admin,
            user_id=a["member_user"].id,
            extra_accessible_orgs=[b["organization"].id],
        )
    except BizException as exc:
        assert "组织不存在" in str(exc), f"跨租户绑定组织应被拒绝, got {exc}"
    else:
        raise AssertionError("跨租户绑定组织应被拒绝")

    # --- 建用户指定外租户组织 ---
    try:
        user_service.create_user(
            operator=a_admin,
            organization_id=b["organization"].id,
            username=f"guard_x_{uuid.uuid4().hex[:8]}",
            password="Guard@123456",
        )
    except BizException as exc:
        assert "组织不存在" in str(exc), f"建用户指定外租户组织应被拒绝, got {exc}"
    else:
        raise AssertionError("建用户指定外租户组织应被拒绝")

    # --- 角色 ---
    role_calls = (
        ("读", lambda: role_service.get_role_info(
            role_id=b["role"].id, company_id=a_id)),
        ("改", lambda: role_service.update_role_info(
            role_id=b["role"].id, company_id=a_id, name="HACK")),
        ("启用", lambda: role_service.enable_role(
            role_id=b["role"].id, company_id=a_id)),
        ("禁用", lambda: role_service.disable_role(
            role_id=b["role"].id, company_id=a_id)),
        ("删", lambda: role_service.delete_role(
            role_id=b["role"].id, company_id=a_id)),
    )
    for label, call in role_calls:
        try:
            call()
        except BizException as exc:
            assert "不存在" in str(exc), \
                f"跨租户{label}角色应按「不存在」处理, got {exc}"
        else:
            raise AssertionError(f"跨租户{label}角色应被拒绝")

    b["role"].refresh_from_db()
    assert b["role"].name != "HACK", "跨租户改写不应落库"
    assert b["role"].is_active, "跨租户禁用不应生效"
    assert not b["role"].is_deleted, "跨租户删除不应软删他人角色"
    assert role_service.batch_delete_role(
        [b["role"].id], a_id) == 0, "批量删除不应删到他人角色"

    # --- 组织 ---
    org_calls = (
        ("读", lambda: company_service.get_organization_info(
            organization_id=b["organization"].id, company_id=a_id)),
        ("改", lambda: company_service.update_organization_info(
            organization_id=b["organization"].id, company_id=a_id, name="HACK")),
        ("删", lambda: company_service.delete_organization(
            organization_id=b["organization"].id, company_id=a_id)),
    )
    for label, call in org_calls:
        try:
            call()
        except BizException as exc:
            assert "不存在" in str(exc), \
                f"跨租户{label}组织应按「不存在」处理, got {exc}"
        else:
            raise AssertionError(f"跨租户{label}组织应被拒绝")

    b["organization"].refresh_from_db()
    assert b["organization"].name != "HACK", "跨租户改写不应落库"
    assert not b["organization"].is_deleted, "跨租户删除不应软删他人组织"
    assert company_service.batch_delete_organization(
        [b["organization"].id], a_id) == 0, "批量删除不应删到他人组织"

    # --- 建组织挂外租户父节点 ---
    try:
        company_service.create_organization(
            operator=a_admin,
            company_id=a_id,
            name="HACK组织",
            code=f"HACK{uuid.uuid4().hex[:6].upper()}",
            parent_id=b["organization"].id,
        )
    except BizException as exc:
        assert "父组织不存在" in str(exc), f"建组织挂外租户父节点应被拒绝, got {exc}"
    else:
        raise AssertionError("建组织挂外租户父节点应被拒绝")

    # --- 超管未接管（company_id=None）：看不到任何租户用户 / 角色 / 组织 ---
    try:
        user_service.get_user_info(user_id=b_member.id, company_id=None)
    except BizException as exc:
        assert "不存在" in str(exc), f"超管未接管应查不到用户, got {exc}"
    else:
        raise AssertionError("超管未接管不应看到租户用户")

    total, items = user_service.get_user_list(company_id=None)
    assert all(item.get("company_id") is None for item in items), \
        "超管未接管时用户列表不应出现任何租户用户"
    assert all(item["id"] != b_member.id for item in items), \
        "超管未接管不应看到他人用户"

    try:
        role_service.get_role_info(role_id=b["role"].id, company_id=None)
    except BizException as exc:
        assert "不存在" in str(exc), f"超管未接管应查不到角色, got {exc}"
    else:
        raise AssertionError("超管未接管不应看到租户角色")

    try:
        company_service.get_organization_info(
            organization_id=b["organization"].id, company_id=None)
    except BizException as exc:
        assert "不存在" in str(exc), f"超管未接管应查不到组织, got {exc}"
    else:
        raise AssertionError("超管未接管不应看到租户组织")

    # --- 超管未接管不得借 parent_id 把组织建到租户下 ---
    try:
        company_service.create_organization(
            operator=platform_super,
            name="HACK组织",
            code=f"HACK{uuid.uuid4().hex[:6].upper()}",
            parent_id=b["organization"].id,
        )
    except BizException as exc:
        assert "公司不存在" in str(exc), f"超管未接管不应建组织到租户下, got {exc}"
    else:
        raise AssertionError("超管未接管不应把组织建到租户下")

    # --- 正向对照：本租户可读 ---
    assert user_service.get_user_info(
        user_id=a["member_user"].id, company_id=a_id
    )["id"] == a["member_user"].id, "本租户应能读到自己的用户"
    assert role_service.get_role_info(
        role_id=a["role"].id, company_id=a_id
    )["id"] == a["role"].id, "本租户应能读到自己的角色"
    assert company_service.get_organization_info(
        organization_id=a["organization"].id, company_id=a_id
    )["id"] == a["organization"].id, "本租户应能读到自己的组织"
    print("[8] identity 域（用户 / 角色 / 组织）跨租户读写全部拒绝 OK")


def _case_lineage_cross_tenant(a: dict, b: dict) -> None:
    """用例 9：跨租户血缘不泄露他租户的参数编号 / 条件编号。"""
    a_id = a["company"].id
    b_id = b["company"].id
    cross = a["cross"]

    result = parameter_service.resolve_lineage_source(
        cross["condition"], company_id=a_id)
    assert result is not None, "跨租户血缘应落入「来源已删除」形态而非无来源"
    assert result["is_deleted"] is True, "跨租户血缘应按「来源已删除」处理"
    assert result["parameter_no"] is None, "不应泄露他租户的参数编号"
    assert result["condition_no"] is None, "不应泄露他租户的条件编号"

    # 超管未接管：同样不泄露
    result_none = parameter_service.resolve_lineage_source(
        cross["condition"], company_id=None)
    assert result_none is not None and result_none["is_deleted"] is True, \
        "超管未接管不应看到血缘来源"
    assert result_none["parameter_no"] is None, "超管未接管不应泄露参数编号"
    assert result_none["condition_no"] is None, "超管未接管不应泄露条件编号"

    # 正向对照：同租户血缘可解析
    same = parameter_service.resolve_lineage_source(
        a["derived_condition"], company_id=a_id)
    assert same is not None, "同租户血缘应可解析"
    assert same["condition_id"] == a["condition"].id, "同租户血缘应指向源档案"
    assert same["parameter_no"] == a["parameter"].parameter_no, \
        "同租户血缘应返回源参数编号"

    other = parameter_service.resolve_lineage_source(
        b["derived_condition"], company_id=b_id)
    assert other is not None and other["condition_id"] == b["condition"].id, \
        "本租户应能解析自己的血缘"
    print("[9] 跨租户血缘不泄露他租户编号 / 超管未接管同样不泄露 OK")


def _case_file_cross_tenant(a: dict, b: dict, platform_super: dict) -> None:
    """用例 10：文件元信息 / 删除按归属隔离 —— 跨租户不可读、不可删。"""
    a_id = a["company"].id
    a_member = a["member_user"]
    b_file = b["file"]

    # --- 跨租户读元信息 ---
    try:
        file_service.get_file_info(
            uuid=str(b_file.uuid), company_id=a_id, user_id=a_member.id)
    except BizException as exc:
        assert "不存在" in str(exc), f"跨租户读文件信息应按「不存在」处理, got {exc}"
    else:
        raise AssertionError("跨租户读文件信息应被拒绝")

    # --- 跨租户删除 ---
    try:
        file_service.delete_file(
            uuid=str(b_file.uuid), company_id=a_id, user_id=a_member.id)
    except BizException as exc:
        assert "不存在" in str(exc), f"跨租户删文件应按「不存在」处理, got {exc}"
    else:
        raise AssertionError("跨租户删文件应被拒绝")

    b_file.refresh_from_db()
    assert not b_file.is_deleted, "跨租户删除不应软删他人文件"

    # --- 超管未接管：看不到租户文件 ---
    super_user = platform_super["user"]
    try:
        file_service.get_file_info(
            uuid=str(b_file.uuid), company_id=None, user_id=super_user.id)
    except BizException as exc:
        assert "不存在" in str(exc), f"超管未接管应查不到租户文件, got {exc}"
    else:
        raise AssertionError("超管未接管不应看到租户文件")

    # --- 超管未接管：仍可管理本人上传的文件（无租户归属）---
    own = file_service.get_file_info(
        uuid=str(platform_super["file"].uuid),
        company_id=None,
        user_id=super_user.id,
    )
    assert own["id"] == platform_super["file"].id, \
        "超管未接管应能读到本人上传的文件"

    # --- 正向对照：本租户可读 ---
    info = file_service.get_file_info(
        uuid=str(a["file"].uuid), company_id=a_id, user_id=a_member.id)
    assert info["id"] == a["file"].id, "本租户应能读到本公司的文件"
    print("[10] 文件跨租户读 / 删均不可达 / 本人上传的文件仍可管理 OK")


def main():
    print("=" * 70)
    print("租户隔离验证（连真实 DB）")
    print("=" * 70)

    tenant_a = _build_tenant("A")
    tenant_b = _build_tenant("B")
    platform_super = _build_platform_superuser()
    # 跨租户血缘脏数据：需两个租户都造完后才能建
    tenant_a["cross"] = _build_cross_lineage(tenant_a, tenant_b)
    print(f"租户 A: company_id={tenant_a['company'].id}")
    print(f"租户 B: company_id={tenant_b['company'].id}")

    try:
        _case_masterdata_cross_tenant(tenant_a, tenant_b)
        _case_initialize_cross_tenant(tenant_a, tenant_b)
        _case_create_condition_cross_tenant(tenant_a, tenant_b)
        _case_parameter_cross_tenant(tenant_a, tenant_b)
        _case_batch_delete_cross_tenant(tenant_a, tenant_b)
        _case_injection_unit_cross_tenant(tenant_a, tenant_b)
        _case_identity_cross_tenant(tenant_a, tenant_b, platform_super["user"])
        _case_lineage_cross_tenant(tenant_a, tenant_b)
        _case_file_cross_tenant(tenant_a, tenant_b, platform_super)
        _case_superuser_without_assume(tenant_a, tenant_b)
        _case_positive(tenant_a, tenant_b)
    finally:
        for tenant in (tenant_a, tenant_b):
            _cleanup(tenant)
        File.all_objects.filter(uploaded_by=platform_super["user"]).delete()
        User.all_objects.filter(username=platform_super["username"]).delete()
        print("[清理] 已清掉本次造出的公司与记录")

    print("\n=== verify_tenant_isolation PASSED ===")
    return True


if __name__ == "__main__":
    ok = main()
    sys.exit(0 if ok else 1)
