# -*- coding: utf-8 -*-
r"""归属对象类型 / 业务种类受控枚举 · 护栏用例。

背景（2026-12-04 拍板）：

1. **业务种类（``UsageKind``）只保留本项目在跑的**
   —— ``mold`` / ``process`` 两类；
   ``moldflow`` / ``self_insp`` / ``trial_*`` 属**另一个项目**（上游模块不在本仓库）
   ⇒ 不进本项目的枚举。
2. **归属对象类型（``BusinessKind``）= masterdata 的六个主数据**
   —— ``mold`` / ``project`` / ``polymer`` / ``filler`` /
   ``injection_machine`` / ``auxiliary_equipment``；
   旧的 ``process`` 行已删 —— masterdata 里没有「工艺」这个主数据，
   旧代码那个分支的 ``business_id`` 是自由值（不查库）⇒ 归属校验对它是空的。
3. **交叉授权**：模具资料只挂模具（归属单层，不沿链向上）；
   工艺资料挂模具 / 注塑机 / 常用材料（依据 ``ProcessCondition`` 的三个外键）。
4. **退场回调不空转** —— 挂得上文件的归属类型，对象退场时文件真被处置。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_filecenter_owner_kinds.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from extensions.exceptions import BizException  # noqa: E402
from extensions.models import BusinessBaseModel  # noqa: E402
from filecenter.models import (  # noqa: E402
    ArchivePackageIndex,
    BusinessKind,
    File,
    UsageKind,
)
from filecenter.services import file_service  # noqa: E402
from identity.models import Company, User  # noqa: E402
from masterdata.models import (  # noqa: E402
    AuxiliaryEquipment,
    Filler,
    InjectionMoldingMachine,
    Mold,
    Polymer,
    Project,
)
from masterdata.services import injection_service  # noqa: E402

# 本文件所有用例都要真库
pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 本项目实际存在的归属对象类型（masterdata 六个主数据）
# ---------------------------------------------------------------------------

# masterdata 六个主数据 ⇒ 归属对象类型代码（一一对应）
MASTERDATA_OWNER_MODELS = {
    "mold": Mold,
    "project": Project,
    "polymer": Polymer,
    "filler": Filler,
    "injection_machine": InjectionMoldingMachine,
    "auxiliary_equipment": AuxiliaryEquipment,
}
MASTERDATA_OWNER_CODES = set(MASTERDATA_OWNER_MODELS)

# 上游模块遗留的取值（属另一个项目，不进本项目枚举）
UPSTREAM_USAGE_CODES = {"moldflow", "self_insp", "trial_issue", "trial_record"}


# ---------------------------------------------------------------------------
# 1. 枚举内容与项目实际对齐
# ---------------------------------------------------------------------------


def test_business_kinds_match_masterdata_models():
    """归属对象类型枚举 = masterdata 六个主数据（不多不少 ⇒ 不混进外来类型）。"""
    codes = set(
        BusinessKind.objects.filter(enabled=True).values_list("code", flat=True)
    )
    assert codes == MASTERDATA_OWNER_CODES


def test_process_is_not_registered_as_owner_type():
    """`process` 是业务种类，不是归属对象 —— masterdata 里没有「工艺」主数据。"""
    assert not BusinessKind.objects.filter(code="process").exists()


def test_usage_kinds_are_project_scoped_only():
    """业务种类只保留本项目在跑的两类；上游模块遗留的一个都不许混入。"""
    codes = set(UsageKind.objects.filter(enabled=True).values_list("code", flat=True))
    assert codes == {"mold", "process"}
    assert not codes & UPSTREAM_USAGE_CODES


@pytest.mark.parametrize(
    "code,model", sorted(MASTERDATA_OWNER_MODELS.items())
)
def test_every_owner_code_maps_to_a_masterdata_model(code, model):
    """每个归属代码对应一个真实主数据业务模型（映射不得指向抽象类或别的 app）。"""
    assert issubclass(model, BusinessBaseModel)
    assert model._meta.abstract is False
    assert model._meta.app_label == "masterdata"
    # 枚举行在册且启用
    assert BusinessKind.objects.filter(code=code, enabled=True).exists()


# ---------------------------------------------------------------------------
# 2. 交叉授权
# ---------------------------------------------------------------------------


def test_mold_docs_only_attach_to_mold():
    """模具资料只挂模具 —— 归属单层，模具自己挂项目，资料不沿链向上。"""
    with pytest.raises(BizException) as exc:
        file_service._resolve_owner("project", 1, "mold")
    assert "不接受归属对象类型" in exc.value.detail_message


@pytest.mark.parametrize("owner_type", ["mold", "injection_machine", "polymer"])
def test_process_docs_attach_to_supported_owners(owner_type):
    """工艺资料挂模具 / 注塑机 / 常用材料（依据 ProcessCondition 的三个外键）。"""
    owner = file_service._resolve_owner(owner_type, 1, "process")
    assert owner["owner_business_type"] == owner_type
    assert owner["usage_type"] == "process"


@pytest.mark.parametrize(
    "owner_type", ["project", "filler", "auxiliary_equipment"]
)
def test_owners_without_business_kind_are_rejected(owner_type):
    """在册但暂无业务种类可挂的归属类型 ⇒ 拒绝（不静默放行）。

    这三类将来要能挂文件 ⇒ 往 ``UsageKind`` 加对应业务种类行即可（数据驱动，不改代码）。
    """
    with pytest.raises(BizException) as exc:
        file_service._resolve_owner(owner_type, 1, "process")
    assert "不接受归属对象类型" in exc.value.detail_message


# ---------------------------------------------------------------------------
# 3. 退场回调不空转
# ---------------------------------------------------------------------------


def test_owner_exit_disposes_files_for_injection_machine(settings, tmp_path):
    """射台退场 ⇒ 其工艺资料被随对象归档（证明退场回调不是空转）。"""
    settings.STORE_PATH = str(tmp_path)
    company = Company.objects.create(name="射台退场租户")
    user = User.objects.create(
        username=f"u_{company.id}",
        password=hash_pwd("test-pass"),
        company=company,
        engineer_name="退场测试",
    )
    machine = InjectionMoldingMachine.objects.create(company_id=company.id)

    uploaded = SimpleUploadedFile(
        "proc.txt", b"process attachment", content_type="text/plain"
    )
    created = file_service._handle_single_file_upload(
        tenant_slug=company.tenant_slug,
        user=user,
        file=uploaded,
        filename="proc.txt",
        business_id=machine.id,
        business_type="injection_machine",
        usage_type="process",
    )
    record = File.objects.get(uuid=created["uuid"])
    abs_path = os.path.join(
        str(tmp_path), company.tenant_slug, *record.storage_path.split("/")
    )
    assert os.path.exists(abs_path)

    injection_service.delete_injection_machine(
        company_id=company.id, injection_machine_id=machine.id
    )

    record.refresh_from_db()
    # 字节已进归档包（活跃区不再有）
    assert not os.path.exists(abs_path)
    assert ArchivePackageIndex.objects.filter(file=record).count() == 1
    # 标为历史留存 ⇒ 默认列表不展示
    assert record.is_historical is True
    assert (
        file_service.get_file_list_by_business(
            company_id=company.id,
            business_id=machine.id,
            business_type="injection_machine",
            usage_type="process",
        )["files"]
        == []
    )
