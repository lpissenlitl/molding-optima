from django.db import transaction
from masterdata.models import InjectionMoldingMachine, InjectionUnit
from utils.validation import validate_pk, validate_id_list
from utils.db import build_filters, parse_ordering, paginate_queryset, scope_by_tenant
from extensions.exceptions import BizException, ERROR_REQUIRED_FIELD, ERROR_DATA_NOT_FOUND, ERROR_DATA_FOUND


def create_injection_machine(company_id: int, organization_id: int, **kwargs):
    """创建注塑机。

    **最小结构**：射台是注塑机的内在结构，新建时至少要有一个。射台身份 = 射台编号
    （必填），建不出空壳占位，所以缺射台时直接拒绝 —— 与模具「新建必带最小结构」
    是同一条原则（模具的浇注系统身份 = 位置，能建空壳，那边是兜底而非拒绝）。
    """
    device_no = kwargs.get("device_no")
    if not device_no:
        raise BizException(ERROR_REQUIRED_FIELD, "设备编号必须存在，且不能为空")
    if InjectionMoldingMachine.objects.filter(device_no=device_no, company_id=company_id).exists():
        raise BizException(ERROR_DATA_FOUND, f"设备编号 {device_no} 已存在，请勿重复添加！")
    if not kwargs.get("injection_units"):
        raise BizException(ERROR_REQUIRED_FIELD, "注塑机至少要有一个射台，请填写射台信息")

    with transaction.atomic():
        kwargs["company_id"] = company_id
        kwargs["organization_id"] = organization_id
        injection_machine = InjectionMoldingMachine.create_with_check(**kwargs)
        for unit_kwargs in kwargs.get("injection_units", []):
            if "id" in unit_kwargs:
                unit_kwargs.pop("id")
            InjectionUnit.create_with_check(machine=injection_machine, **unit_kwargs)

    return _build_injection_machine_dict(injection_machine)


def _get_injection_machine(injection_machine_id: int, company_id: int) -> InjectionMoldingMachine:
    """获取注塑机对象。

    company_id 为租户过滤条件：跨租户按 id 访问按「不存在」处理，
    口径与列表端点一致 —— 列表里看不到的记录，详情也不允许按 id 直接访问。
    """
    injection_machine_id = validate_pk(injection_machine_id, "注塑机ID")
    injection_machine = scope_by_tenant(InjectionMoldingMachine, company_id).filter(
        pk=injection_machine_id
    ).prefetch_related(
        "injection_units"
    ).first()
    if not injection_machine:
        raise BizException(ERROR_DATA_NOT_FOUND, "注塑机不存在")
    return injection_machine


def _build_injection_machine_dict(injection_machine: InjectionMoldingMachine) -> dict:
    """构建注塑机完整数据（含注射单元和工时标准）。"""
    ret_dict = injection_machine.to_dict()
    ret_dict["injection_units"] = [
        unit.to_dict() for unit in injection_machine.injection_units.all()
    ]
    time_standard = getattr(injection_machine, "time_standard", None)
    ret_dict["time_standard"] = time_standard.to_dict() if time_standard else None
    return ret_dict


def _validate_device_no_unique(company_id: int, device_no: str, exclude_id: int = None):
    """校验设备编号唯一性。"""
    if not device_no:
        raise BizException(ERROR_REQUIRED_FIELD, "设备编号必须存在，且不能为空")
    qs = InjectionMoldingMachine.objects.filter(device_no=device_no, company_id=company_id)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    if qs.exists():
        raise BizException(ERROR_DATA_FOUND, f"设备编号 {device_no} 已存在，请勿重复添加！")


def get_injection_machine_info(company_id: int, injection_machine_id: int) -> dict:
    """获取注塑机信息（仅限本公司）。"""
    injection_machine = _get_injection_machine(injection_machine_id, company_id)
    return _build_injection_machine_dict(injection_machine)


def update_injection_machine(company_id: int, injection_machine_id: int, **kwargs) -> dict:
    """更新注塑机信息（仅限本公司）。"""
    injection_machine = _get_injection_machine(injection_machine_id, company_id)
    _validate_device_no_unique(company_id, kwargs.get("device_no"), exclude_id=injection_machine_id)

    with transaction.atomic():
        injection_machine.update_info(**kwargs)
        # 删除前端未传入的注射单元
        incoming_ids = {
            u["id"] for u in kwargs.get("injection_units", [])
            if u.get("id") is not None
        }
        for unit in injection_machine.injection_units.all():
            if unit.id not in incoming_ids:
                unit.delete()
        # 添加/更新注射单元
        for unit_kwargs in kwargs.get("injection_units", []):
            if unit_kwargs.get("id") is not None:
                # 射台归属以「所属机台」判定：InjectionUnit 自身无 company 字段，
                # 限定 machine 即可阻断跨租户改挂 —— 机台已按 company_id 收敛。
                # 跨租户 / 错机台的射台 id 按「不存在」处理（防枚举）。
                unit_id = validate_pk(unit_kwargs["id"], "注射单元ID")
                unit = InjectionUnit.objects.filter(
                    pk=unit_id, machine=injection_machine
                ).first()
                if unit is None:
                    raise BizException(
                        ERROR_DATA_NOT_FOUND, f"注射单元不存在: id={unit_id}"
                    )
                unit.update_info(machine=injection_machine, **unit_kwargs)
            else:
                InjectionUnit.create_with_check(machine=injection_machine, **unit_kwargs)

    return _build_injection_machine_dict(injection_machine)


def delete_injection_machine(company_id: int, injection_machine_id: int) -> None:
    """删除注塑机（仅限本公司）。"""
    injection_machine = InjectionMoldingMachine.objects.filter(pk=injection_machine_id, company_id=company_id, is_deleted=False).first()
    if injection_machine is None:
        raise BizException(ERROR_DATA_NOT_FOUND, f"注塑机不存在: id={injection_machine_id}")
    injection_machine.soft_delete()

    # 对象退场 ⇒ 走租户删除策略（设计文档 §4.9）
    # 回调失败**不阻断**主数据软删（降级策略）
    from filecenter.space.services import notify_owner_exit

    notify_owner_exit(
        company_id=company_id,
        owner_business_type="injection_machine",
        owner_business_id=injection_machine_id,
    )


def get_injection_machine_list(
    company_id: int,
    brand: str = None,
    model: str = None,
    location: str = None,
    device_no: str = None,
    asset_no: str = None,
    machine_type: str = None,
    unit_count: str = None,
    drive_system: str = None,
    manufacturer: str = None,
    status: str = None,
    page_no: int = None,
    page_size: int = None,
    sort: str = None
) -> tuple:
    """获取注塑机列表。"""
    filter_map = {
        "company_id": {"input": company_id, "column": "company_id", "lookup": "exact"},
        "brand": {"input": brand, "column": "brand", "lookup": "icontains"},
        "model": {"input": model, "column": "model", "lookup": "icontains"},
        "location": {"input": location, "column": "location", "lookup": "icontains"},
        "device_no": {"input": device_no, "column": "device_no", "lookup": "icontains"},
        "asset_no": {"input": asset_no, "column": "asset_no", "lookup": "icontains"},
        "machine_type": {"input": machine_type, "column": "machine_type", "lookup": "icontains"},
        "drive_system": {"input": drive_system, "column": "drive_system", "lookup": "icontains"},
        "unit_count": {"input": unit_count, "column": "unit_count", "lookup": "icontains"},
        "status": {"input": status, "column": "status", "lookup": "icontains"},
    }
    filters = build_filters(filter_map)
    qs = InjectionMoldingMachine.objects.filter(**filters).prefetch_related("injection_units")

    # 排序
    ordering = parse_ordering(sort or "-id")
    qs = qs.order_by(*ordering)

    # 分页
    pagination = paginate_queryset(qs, page_no, page_size)
    results = [item.to_dict(include_rvs=True) for item in pagination["items"]]
    return pagination["total_count"], results


def batch_delete_injection_machine(company_id: int, ids: list) -> int:
    """批量删除注塑机（仅删本公司存在的）。"""
    ids = validate_id_list(ids, "注塑机ID")
    # 按 company_id 过滤出本公司的 id（防止跨公司删除）
    valid_ids = list(
        InjectionMoldingMachine.objects.filter(pk__in=ids, company_id=company_id, is_deleted=False).values_list('id', flat=True)
    )
    if valid_ids:
        InjectionMoldingMachine.batch_soft_delete(valid_ids)
    return len(valid_ids)