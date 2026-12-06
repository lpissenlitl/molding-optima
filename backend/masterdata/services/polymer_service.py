"""Polymer（聚合物）服务层。

设计原则
========
1. 数据库关系
   - Polymer 与四张 Moldflow 参数子表（PolymerRheology / PVT / Mechanical / Shrinkage）
     均为普通 ForeignKey，不加 unique
   - 一个 Polymer 在业务上最多对应"一组"仿真参数，由 service 统一保证

2. 业务约束（不允许其他模块绕过）
   - 同步入口：_upsert_property(model_cls, polymer, data)
   - 删除入口：_delete_property(model_cls, polymer)
   - 创建时四张表统一创建（事务）
   - 更新时四张表统一按"是否提供"决定"创建/更新/删除"
   - 唯一键：缩写 + 牌号（公司内唯一），在 service 层校验

3. API 输出
   - 默认输出单对象形式的 rheology / pvt / mechanical / shrinkage
   - 该组装仅在 polymer_service 中进行，to_dict() 不再伪装反向关系
"""
from django.db import transaction
from masterdata.models import (
    Polymer,
    PolymerRheology,
    PolymerPVT,
    PolymerMechanical,
    PolymerShrinkage,
    Filler,
)
from utils.validation import validate_pk, validate_id_list
from utils.db import build_filters, parse_ordering, paginate_queryset, scope_by_tenant
from extensions.exceptions import BizException, ERROR_DATA_NOT_FOUND, ERROR_ILLEGAL_ARGUMENT


# 四张 Moldflow 参数子表，按业务顺序固定
MOLDFLOW_PROPERTY_MODELS = [
    ("rheology",   PolymerRheology),
    ("pvt",        PolymerPVT),
    ("mechanical", PolymerMechanical),
    ("shrinkage",  PolymerShrinkage),
]


# ============================================================
# 内部辅助
# ============================================================

def _get_polymer_by_id(polymer_id: int, company_id: int) -> Polymer:
    """通过ID获取聚合物对象（含 Moldflow 参数预加载）。

    company_id 为租户过滤条件：跨租户按 id 访问按「不存在」处理，
    口径与列表端点一致 —— 列表里看不到的记录，详情也不允许按 id 直接访问。
    """
    polymer_id = validate_pk(polymer_id, "聚合物ID")
    polymer = scope_by_tenant(Polymer, company_id).filter(
        id=polymer_id
    ).prefetch_related(
        "rheology_set", "pvt_set", "mechanical_set", "shrinkage_set"
    ).first()
    if not polymer:
        raise BizException(ERROR_DATA_NOT_FOUND, "该ID对应的聚合物不存在")
    return polymer


def _get_single_property(model_cls, polymer, raise_on_duplicate: bool = True):
    """获取该 Polymer 对应的单条 Moldflow 参数记录。

    业务约束：一个 Polymer 对每种参数最多一条
    - 0 条：返回 None
    - 1 条：返回该对象
    - 多条：默认抛出异常（避免静默吞掉重复数据）
    """
    qs = model_cls.objects.filter(polymer=polymer)
    count = qs.count()
    if count == 0:
        return None
    if count > 1 and raise_on_duplicate:
        raise BizException(
            ERROR_ILLEGAL_ARGUMENT,
            f"{model_cls.__name__} 对应 Polymer 存在 {count} 条记录，请联系管理员修复数据",
        )
    return qs.first()


def _without_none(payload: dict) -> dict:
    """剔除值为 ``None`` 的键（保留空 dict：它表达「删除该类参数」）。

    新建场景用：未填写的字段不落库，让模型自带的默认值生效
    （如 ``PolymerRheology.model_type`` 默认 ``cross_wlf``）。
    """
    return {key: value for key, value in payload.items() if value is not None}


def _validate_unique_key(
    company_id: int,
    abbreviation,
    grade,
    exclude_id: int = None,
) -> None:
    """材料唯一键校验：缩写 + 牌号在公司内唯一。

    MySQL 不支持 partial index，且 ``restore()`` 机制与数据库唯一约束冲突
    （软删记录恢复后会撞约束），所以唯一性在 service 层校验 ——
    与 ``Mold`` 的 ``mold_no`` 口径一致。

    标识不完整（缺缩写或缺牌号）时不参与判定。
    """
    abbreviation = str(abbreviation or "").strip()
    grade = str(grade or "").strip()
    if not abbreviation or not grade:
        return

    queryset = Polymer.objects.filter(
        company_id=company_id,
        abbreviation=abbreviation,
        grade=grade,
    )
    if exclude_id is not None:
        queryset = queryset.exclude(id=exclude_id)
    if queryset.exists():
        raise BizException(
            ERROR_ILLEGAL_ARGUMENT,
            f"材料已存在：缩写 {abbreviation} / 牌号 {grade}（公司内唯一）",
        )


def _upsert_property(model_cls, polymer, data: dict):
    """业务唯一的参数同步入口：upsert 语义。

    判定口径与模具的冷却 / 顶出系统（``mold_service._sync_one_to_one_system``）一致：

    - 已存在：更新字段
    - 不存在：创建记录
    - 空 dict / 整块无有效值：删除已有记录（视为"取消该类参数"）
    - 字段值为 ``None``：清空该字段（**以传入为准**）
    """
    if data is None:
        return  # 调用方没有传该类参数，视为"不动"

    allowed = model_cls.get_allowed_fields() - {"polymer", "polymer_id"}
    payload = {key: value for key, value in data.items() if key in allowed}

    existing = _get_single_property(model_cls, polymer)

    if not payload or not any(value not in (None, "") for value in payload.values()):
        # 整块没有任何有效值 ⇒ 这个参数不存在，删掉库里已有的记录
        if existing is not None:
            existing.delete()
        return

    if existing is None:
        model_cls.create_with_check(polymer=polymer, **payload)
    else:
        for field, value in payload.items():
            setattr(existing, field, value)
        existing.save()


def _sync_moldflow_properties(polymer: Polymer, kwargs: dict, is_create: bool = False):
    """同步四张 Moldflow 参数子表。

    - is_create=True：四张表统一 create（kwargs 中只处理提供的 key）
    - is_create=False：根据 kwargs 中每个 key 的值决定 upsert / 删除
    """
    for key, model_cls in MOLDFLOW_PROPERTY_MODELS:
        if key not in kwargs:
            continue
        data = kwargs[key]
        if is_create:
            if not data:
                continue
            model_cls.create_with_check(polymer=polymer, **_without_none(data))
        else:
            _upsert_property(model_cls, polymer, data)


def _assemble_moldflow_properties(polymer: Polymer) -> dict:
    """业务层组装单对象形式的 Moldflow 参数。

    数据库层的关系是 ForeignKey（一对多），prefetch 拿到的是 QuerySet；
    业务层约定最多一条，所以这里取第一条。

    返回：
    {
        "rheology": {...} 或 None,
        "pvt":      {...} 或 None,
        "mechanical": {...} 或 None,
        "shrinkage":  {...} 或 None,
    }
    """
    result = {}
    for key, model_cls in MOLDFLOW_PROPERTY_MODELS:
        obj = _get_single_property(model_cls, polymer, raise_on_duplicate=False)
        if obj is None:
            result[key] = None
        else:
            result[key] = obj.to_dict()
    return result


def _build_polymer_dict(polymer: Polymer) -> dict:
    """构建聚合物完整数据（含 Moldflow 参数）。"""
    data = polymer.to_dict()
    data.update(_assemble_moldflow_properties(polymer))
    return data


# ============================================================
# 公开 API
# ============================================================

def create_polymer(company_id: int, organization_id: int, **kwargs) -> dict:
    """创建聚合物。

    如果传入了 Moldflow 参数（rheology / pvt / mechanical / shrinkage），
    会在同一事务中统一创建。

    唯一键（缩写 + 牌号）在公司内唯一，重复直接报错。
    """
    kwargs["company_id"] = company_id
    kwargs["organization_id"] = organization_id
    _validate_unique_key(company_id, kwargs.get("abbreviation"), kwargs.get("grade"))

    with transaction.atomic():
        polymer = Polymer.create_with_check(**kwargs)
        _sync_moldflow_properties(polymer, kwargs, is_create=True)

    return _build_polymer_dict(polymer)


def get_polymer_info(company_id: int, polymer_id: int) -> dict:
    """获取聚合物信息（含 Moldflow 参数，仅限本公司）。"""
    polymer = _get_polymer_by_id(polymer_id, company_id)
    return _build_polymer_dict(polymer)


def update_polymer_info(company_id: int, polymer_id: int, **kwargs) -> dict:
    """
    更新聚合物信息（仅限本公司）

    同步策略：
    - kwargs 中包含的 Moldflow key：根据其值（非空 dict=更新，空 dict=删除，None=不变）
    - kwargs 中未包含的 Moldflow key：保持不变

    **以传入为准**：kwargs 中没传的字段保持原值不动；显式传 ``None`` 的字段被清空
    （调用方用 ``validate_parameters(..., exclude_unset=True)`` 表达这个语义）。
    """
    polymer = Polymer.objects.filter(pk=polymer_id, company_id=company_id, is_deleted=False).first()
    if polymer is None:
        raise BizException(ERROR_DATA_NOT_FOUND, f"聚合物不存在: id={polymer_id}")

    # 唯一键（缩写 + 牌号）改了才需要重新校验
    new_abbreviation = kwargs.get("abbreviation", polymer.abbreviation)
    new_grade = kwargs.get("grade", polymer.grade)
    if (new_abbreviation, new_grade) != (polymer.abbreviation, polymer.grade):
        _validate_unique_key(
            company_id,
            new_abbreviation,
            new_grade,
            exclude_id=polymer.id,
        )

    with transaction.atomic():
        polymer.update_info(**kwargs)
        _sync_moldflow_properties(polymer, kwargs, is_create=False)

    return _build_polymer_dict(polymer)


def delete_polymer(company_id: int, polymer_id: int) -> None:
    """
    删除聚合物（软删除）

    Moldflow 参数子表通过 on_delete=CASCADE 一并删除（物理删除，因为子表本身不维护软删除状态）
    """
    polymer = Polymer.objects.filter(pk=polymer_id, company_id=company_id, is_deleted=False).first()
    if polymer is None:
        raise BizException(ERROR_DATA_NOT_FOUND, f"聚合物不存在: id={polymer_id}")
    polymer.soft_delete()

    # 对象退场 ⇒ 走租户删除策略（设计文档 §4.9）
    # 回调失败**不阻断**主数据软删（降级策略）
    from filecenter.space.services import notify_owner_exit

    notify_owner_exit(
        company_id=company_id,
        owner_business_type="polymer",
        owner_business_id=polymer_id,
    )


def get_polymer_list(
    company_id: int,
    abbreviation: str = None,
    grade: str = None,
    manufacturer: str = None,
    category: str = None,
    data_source: str = None,
    level_code: str = None,
    vendor_code: str = None,
    page_no: int = None,
    page_size: int = None,
    sort: str = None
) -> tuple:
    """获取聚合物列表（不含 Moldflow 参数）。"""
    filter_map = {
        "company_id": {"input": company_id, "column": "company_id", "lookup": "exact"},
        "manufacturer": {"input": manufacturer, "column": "manufacturer", "lookup": "icontains"},
        "grade": {"input": grade, "column": "grade", "lookup": "icontains"},
        "abbreviation": {"input": abbreviation, "column": "abbreviation", "lookup": "icontains"},
        "category": {"input": category, "column": "category", "lookup": "icontains"},
        "data_source": {"input": data_source, "column": "data_source", "lookup": "icontains"},
        "level_code": {"input": level_code, "column": "level_code", "lookup": "icontains"},
        "vendor_code": {"input": vendor_code, "column": "vendor_code", "lookup": "icontains"},
    }
    filters = build_filters(filter_map)
    qs = Polymer.objects.filter(**filters)

    # 排序
    ordering = parse_ordering(sort or "-id")
    qs = qs.order_by(*ordering)

    # 分页
    pagination = paginate_queryset(qs, page_no, page_size)
    results = [item.to_dict() for item in pagination["items"]]
    return pagination["total_count"], results


def batch_delete_polymer(company_id: int, ids: list) -> int:
    """批量删除聚合物（软删除，仅删本公司存在的）。"""
    ids = validate_id_list(ids, "聚合物ID")
    # 按 company_id 过滤出本公司的 id（防止跨公司删除）
    valid_ids = list(
        Polymer.objects.filter(pk__in=ids, company_id=company_id, is_deleted=False).values_list('id', flat=True)
    )
    if valid_ids:
        Polymer.batch_soft_delete(valid_ids)
    return len(valid_ids)
