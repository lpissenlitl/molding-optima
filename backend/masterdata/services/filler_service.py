from masterdata.models import Filler
from utils.validation import validate_id_list, validate_pk
from utils.db import build_filters, parse_ordering, paginate_queryset, scope_by_tenant
from extensions.exceptions import BizException, ERROR_DATA_NOT_FOUND, ERROR_ILLEGAL_ARGUMENT


def _validate_unique_key(company_id: int, name, exclude_id: int = None) -> None:
    """填充物唯一键校验：名称在公司内唯一。

    MySQL 不支持 partial index，且 ``restore()`` 机制与数据库唯一约束冲突
    （软删记录恢复后会撞约束），所以唯一性在 service 层校验 ——
    与 ``Mold.mold_no`` 口径一致。

    名称为空时不参与判定（允许未命名的填充物）。
    """
    name = str(name or "").strip()
    if not name:
        return

    queryset = Filler.objects.filter(company_id=company_id, name=name)
    if exclude_id is not None:
        queryset = queryset.exclude(id=exclude_id)
    if queryset.exists():
        raise BizException(
            ERROR_ILLEGAL_ARGUMENT,
            f"填充物已存在：名称 {name}（公司内唯一）",
        )


def create_filler(company_id: int, organization_id: int, **kwargs):
    """创建填充物（名称在公司内唯一，重复直接报错）。"""
    _validate_unique_key(company_id, kwargs.get("name"))
    kwargs["company_id"] = company_id
    kwargs["organization_id"] = organization_id
    filler = Filler.create_with_check(**kwargs)
    return filler.to_dict()


def _get_filler_by_id(filler_id: int, company_id: int) -> Filler:
    """通过 id 获取填充物对象。

    company_id 为租户过滤条件：跨租户按 id 访问按「不存在」处理，
    口径与列表端点一致 —— 列表里看不到的记录，详情也不允许按 id 直接访问。
    """
    filler_id = validate_pk(filler_id, "填充物ID")
    filler = scope_by_tenant(Filler, company_id).filter(
        id=filler_id
    ).first()
    if not filler:
        raise BizException(ERROR_DATA_NOT_FOUND, "填充物不存在")
    return filler


def get_filler_info(company_id: int, filler_id: int) -> dict:
    """获取填充物信息（仅限本公司）。"""
    filler = _get_filler_by_id(filler_id, company_id)
    return filler.to_dict()


def update_filler_info(company_id: int, filler_id: int, **kwargs) -> dict:
    """更新填充物信息（仅限本公司）。

    **以传入为准**：没传的字段保持原值不动；显式传 ``None`` 的字段被清空。
    """
    filler = Filler.objects.filter(pk=filler_id, company_id=company_id, is_deleted=False).first()
    if filler is None:
        raise BizException(ERROR_DATA_NOT_FOUND, f"填充物不存在: id={filler_id}")

    # 唯一键（名称）改了才需要重新校验
    new_name = kwargs.get("name", filler.name)
    if new_name != filler.name:
        _validate_unique_key(company_id, new_name, exclude_id=filler_id)

    filler.update_info(**kwargs)
    return filler.to_dict()


def delete_filler(company_id: int, filler_id: int) -> None:
    """删除填充物（仅限本公司）。"""
    filler = Filler.objects.filter(pk=filler_id, company_id=company_id, is_deleted=False).first()
    if filler is None:
        raise BizException(ERROR_DATA_NOT_FOUND, f"填充物不存在: id={filler_id}")
    filler.soft_delete()

    # 对象退场 ⇒ 走租户删除策略（设计文档 §4.9）
    # 回调失败**不阻断**主数据软删（降级策略）
    from filecenter.space.services import notify_owner_exit

    notify_owner_exit(
        company_id=company_id,
        owner_business_type="filler",
        owner_business_id=filler_id,
    )


def get_filler_list(
    company_id: int,
    name: str = None,
    category: str = None,
    shape: str = None,
    color: str = None,
    abbreviation: str = None,
    page_no: int = None,
    page_size: int = None,
    sort: str = None
):
    """获取填充物成材列表。"""
    filter_map = {
        "company_id": {"input": company_id, "column": "company_id", "lookup": "exact"},
        "name": {"input": name, "column": "name", "lookup": "icontains"},
        "category": {"input": category, "column": "category", "lookup": "icontains"},
        "shape": {"input": shape, "column": "shape", "lookup": "icontains"},
        "color": {"input": color, "column": "color", "lookup": "icontains"},
        "abbreviation": {"input": abbreviation, "column": "abbreviation", "lookup": "icontains"},
    }
    filters = build_filters(filter_map)
    qs = Filler.objects.filter(**filters)

    # 排序
    ordering = parse_ordering(sort or "-id")
    qs = qs.order_by(*ordering)

    # 分页
    pagination = paginate_queryset(qs, page_no, page_size)
    results = [item.to_dict() for item in pagination["items"]]
    return pagination["total_count"], results


def batch_delete_filler(company_id: int, ids: list) -> int:
    """批量删除填充物（仅删本公司存在的）。"""
    ids = validate_id_list(ids, "填充物ID")
    # 按 company_id 过滤出本公司的 id（防止跨公司删除）
    valid_ids = list(
        Filler.objects.filter(pk__in=ids, company_id=company_id, is_deleted=False).values_list('id', flat=True)
    )
    if valid_ids:
        Filler.batch_soft_delete(valid_ids)
    return len(valid_ids)