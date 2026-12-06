from extensions.exceptions import BizException, ERROR_DATA_NOT_FOUND, ERROR_DATA_FOUND, ERROR_REQUIRED_FIELD
from identity.models import User
from masterdata.models import (
    Mold,
    GatingSystem,
    Cavity,
    Gate,
    CoolingSystem,
    EjectionSystem,
)
from django.db import transaction
from utils.validation import validate_pk, validate_id_list
from utils.db import (
    parse_ordering,
    paginate_queryset,
    build_filters,
    scope_by_tenant
)
from masterdata.services.project_service import create_project
from masterdata.const import (
    RUNNER_TYPE_COLD,
    RUNNER_TYPE_HOT,
    RUNNER_TYPE_HOT_TO_COLD,
)
from utils.objects import safe_get
import re


# ============================================================
# 辅助函数
# ============================================================

def _get_mold_by_id(mold_id: int, company_id: int) -> Mold:
    """根据模具ID获取模具对象（含关联数据预加载）。

    company_id 为租户过滤条件：跨租户按 id 访问按「不存在」处理，
    口径与列表端点一致 —— 列表里看不到的记录，详情也不允许按 id 直接访问。
    """
    mold_id = validate_pk(mold_id, "模具ID")
    mold = scope_by_tenant(Mold, company_id).filter(
        pk=mold_id
    ).select_related("project").prefetch_related(
        "gating_systems__cavities__gates",
        "cooling_system", "ejection_system",
    ).first()
    if not mold:
        raise BizException(ERROR_DATA_NOT_FOUND, "模具信息不存在")
    return mold


def _build_mold_dict(mold: Mold) -> dict:
    """构建模具完整数据（含关联系统）。"""
    return mold.to_dict(include_rvs=True)


def _validate_mold_no_unique(company_id: int, mold_no: str, exclude_id: int = None):
    """校验模具编号唯一性。"""
    if not mold_no:
        raise BizException(ERROR_REQUIRED_FIELD, "模具编号必须存在，且不能为空")
    qs = Mold.objects.filter(mold_no=mold_no, company_id=company_id)
    if exclude_id:
        qs = qs.exclude(id=exclude_id)
    if qs.exists():
        raise BizException(ERROR_DATA_FOUND, f"模具编号 {mold_no} 已存在，请勿重复添加！")


def _sync_gates(cavity: Cavity, incoming_gates: list):
    """同步浇口数据（按位置对齐，不依赖 id）。

    位置即身份：库里的第 i 条 ↔ 传入的第 i 条。
    传入有库里没有 ⇒ 新增；两边都有 ⇒ 就地更新（id 不变）；库里有传入没有 ⇒ 删除。
    """
    existing = list(cavity.gates.order_by("id"))
    for index, incoming in enumerate(incoming_gates):
        if index < len(existing):
            existing[index].update_info(cavity=cavity, **incoming)
        else:
            Gate.create_with_check(cavity=cavity, **incoming)
    for stale in existing[len(incoming_gates):]:
        stale.delete()


def _sync_cavities(gating_system: GatingSystem, incoming_cavities: list):
    """同步型腔数据（按位置对齐，不依赖 id，含浇口）。"""
    existing = list(gating_system.cavities.order_by("id"))
    for index, incoming in enumerate(incoming_cavities):
        if index < len(existing):
            cavity = existing[index]
            cavity.update_info(gating_system=gating_system, **incoming)
        else:
            cavity = Cavity.create_with_check(gating_system=gating_system, **incoming)
        # 同步浇口
        if "gates" in incoming:
            _sync_gates(cavity, incoming["gates"])
    for stale in existing[len(incoming_cavities):]:
        stale.delete()


def _sum_cavity_projected_area(cavities) -> float | None:
    """汇总型腔投影面积并换算为 cm²。

    单腔投影面积单位是 mm²，GatingSystem.projected_area 单位是 cm² ⇒ 除以 100。
    任一型腔缺单腔投影面积就无法汇总 ⇒ 返回 None（调用方据此保持原值，不补算）。
    """
    if not cavities:
        return None
    total = 0.0
    for cavity in cavities:
        area = cavity.projected_area_per_cavity
        if area is None:
            return None
        count = cavity.cavity_count_per_shot
        total += area * (1 if count is None else count)
    return round(total / 100.0, 4)


def _derive_gating_process_fields(gating_system: GatingSystem) -> dict:
    """计算浇注系统的后端计算产物（注射重量 / 流道重量 / 投影面积）。

    这三个字段只存库，不进 Excel、不在前端展示，口径只此一处。

    - 注射重量：热流道 = 产品总重量；冷流道 / 热转冷 = 产品总重量 + 流道重量
      （热转冷的冷流道段要冷却后取出，热流道段的料始终在模内、不计入）
    - 流道重量：热流道 = 0（无冷流道残料）；冷流道 / 热转冷 = 主流道重量
    - 投影面积：Σ(单腔投影面积 × 型腔数量)，mm² → cm²

    参数不全时，对应字段不出现于返回值 ⇒ 库中保持原值（None），
    不写 0、不猜数。
    """
    runner_type = gating_system.runner_type
    total_product_weight = gating_system.total_product_weight
    runner_weight = gating_system.runner_weight

    derived = {}

    # --- 注射重量 ---
    if total_product_weight is not None:
        if runner_type == RUNNER_TYPE_HOT:
            derived["estimated_shot_weight"] = total_product_weight
        elif runner_type in (RUNNER_TYPE_COLD, RUNNER_TYPE_HOT_TO_COLD) \
                and runner_weight is not None:
            derived["estimated_shot_weight"] = total_product_weight + runner_weight

    # --- 流道重量 ---
    if runner_type == RUNNER_TYPE_HOT:
        derived["estimated_runner_weight"] = 0.0
    elif runner_type in (RUNNER_TYPE_COLD, RUNNER_TYPE_HOT_TO_COLD) \
            and runner_weight is not None:
        derived["estimated_runner_weight"] = runner_weight

    # --- 投影面积 ---
    projected_area = _sum_cavity_projected_area(
        Cavity.objects.filter(gating_system=gating_system)
    )
    if projected_area is not None:
        derived["projected_area"] = projected_area

    return derived


def _apply_derived_process_fields(gating_system: GatingSystem) -> None:
    """回写浇注系统的后端计算产物（参数完整时才算）。"""
    derived = _derive_gating_process_fields(gating_system)
    if derived:
        gating_system.update_info(**derived)


def _sync_one_to_one_system(model, mold: Mold, incoming):
    """同步「一套模具一条」的系统数据（冷却 / 顶出），以传入为准。

    判定口径与 Excel 解析侧、导出侧一致：**整块没有任何有效值 ⇒ 这个系统不存在**。

    - 传入为 None / 空 dict / 全空字段 ⇒ 文件（表单）里没写 ⇒ 删掉库里已有的记录
    - 否则 ⇒ 不存在则新建，存在则整体覆盖（未填字段写 None，即清空）

    这样「库里有的但传入没提到的」不会残留成幽灵数据，与嵌套结构
    （射 / 型腔 / 浇口）的位置对齐语义保持一致。
    """
    if not isinstance(incoming, dict):
        incoming = {}
    allowed = model.get_allowed_fields() - {"mold", "mold_id"}
    payload = {
        key: value for key, value in incoming.items()
        if key in allowed
    }
    existing = model.objects.filter(mold=mold).first()
    if not any(value not in (None, "") for value in payload.values()):
        if existing:
            existing.delete()
        return
    if existing:
        existing.update_info(**payload)
    else:
        model.create_with_check(mold=mold, **payload)


def _blank_gating_structure() -> list:
    """空壳浇注结构：1 射 1 型腔 1 浇口（内容全空）。

    一套模具的最小结构就是「1 射 1 型腔 1 浇口」—— 射是模具的内在结构，
    多射只是多色模具才需要的扩展。前端新建表单的初始结构与此一致，
    这里保证 Excel / API 建新时也是同一个结构，不会出现「零浇注系统的模具」。

    只在**新建**时兜底：覆盖更新仍以传入为准（传入为空 ⇒ 删光），
    否则「以传入为准」就不成立了。
    """
    return [{"cavities": [{"gates": [{}]}]}]


def _sync_gating_systems(mold: Mold, incoming_gating_systems: list):
    """同步浇注系统数据（按位置对齐，不依赖 id，含型腔、浇口）。

    位置即身份：库里的第 i 条 ↔ 传入的第 i 条。
    传入有库里没有 ⇒ 新增；两边都有 ⇒ 就地更新（id 不变）；库里有传入没有 ⇒ 删除。

    传入项里的 ``id`` 会被忽略（``update_info`` 的白名单本就排除主键）：上游统一
    按位置表达身份 —— 前端「第 N 射」、块状 Excel【浇注系统 N】、宽表 Excel 行序。
    """
    existing = list(mold.gating_systems.order_by("id"))
    for index, incoming in enumerate(incoming_gating_systems):
        if index < len(existing):
            gating_system = existing[index]
            gating_system.update_info(mold=mold, **incoming)
        else:
            gating_system = GatingSystem.create_with_check(mold=mold, **incoming)
        # 同步型腔
        if "cavities" in incoming:
            _sync_cavities(gating_system, incoming["cavities"])
        # 后端计算产物：参数完整时自动补算（型腔已落库，取的是真实值）
        _apply_derived_process_fields(gating_system)
    for stale in existing[len(incoming_gating_systems):]:
        stale.delete()


# ============================================================
# 公开 API
# ============================================================

def create_mold(user: User, **kwargs):
    """创建模具。
    注意：此方法暂时需要 user，因为可能自动创建项目（create_project 需要 operator 写审计字段）
    """
    company_id = user.company_id
    organization_id = user.organization_id
    _validate_mold_no_unique(company_id, kwargs.get("mold_no"))

    with transaction.atomic():
        # 如果没有项目ID，自动创建一个草稿项目
        if not kwargs.get("project_id"):
            project_info = create_project(
                company_id=company_id,
                organization_id=organization_id,
                operator=user,
                is_draft=True
            )
            kwargs["project_id"] = project_info["id"]

        # 创建模具
        kwargs["company_id"] = company_id
        kwargs["organization_id"] = organization_id
        mold = Mold.create_with_check(**kwargs)

        # 创建浇注系统（含型腔、浇口）：结构兜底 —— 传入为空则预置
        # 1 射 1 型腔 1 浇口，与前端新建表单的初始结构一致
        _sync_gating_systems(
            mold, kwargs.get("gating_systems") or _blank_gating_structure()
        )

        # 创建冷却系统（整块为空 ⇒ 不创建）
        _sync_one_to_one_system(CoolingSystem, mold, kwargs.get("cooling_system"))

        # 创建顶出系统（整块为空 ⇒ 不创建）
        _sync_one_to_one_system(EjectionSystem, mold, kwargs.get("ejection_system"))

    # 重新取一次再序列化：新建实例没有 prefetch 缓存，直接 to_dict 会丢掉嵌套结构
    # （浇注系统 / 型腔 / 浇口）
    return _build_mold_dict(_get_mold_by_id(mold.id, company_id))


def get_mold_info(company_id: int, mold_id: int) -> dict:
    """获取模具信息（仅限本公司）。"""
    mold = _get_mold_by_id(mold_id, company_id)
    return _build_mold_dict(mold)


def update_mold_info(company_id: int, mold_id: int, **kwargs) -> dict:
    """更新模具信息（仅限本公司）。"""
    mold = _get_mold_by_id(mold_id, company_id)
    _validate_mold_no_unique(company_id, kwargs.get("mold_no"), exclude_id=mold_id)

    with transaction.atomic():
        mold.update_info(**kwargs)

        # 更新浇注系统（含型腔、浇口）
        if "gating_systems" in kwargs:
            _sync_gating_systems(mold, kwargs["gating_systems"])

        # 更新冷却系统：以传入为准 —— 传入为空表示「没有冷却系统」，删掉旧记录
        if "cooling_system" in kwargs:
            _sync_one_to_one_system(CoolingSystem, mold, kwargs["cooling_system"])

        # 更新顶出系统：以传入为准 —— 传入为空表示「没有顶出系统」，删掉旧记录
        if "ejection_system" in kwargs:
            _sync_one_to_one_system(EjectionSystem, mold, kwargs["ejection_system"])

    # 重新取一次再序列化：mold 的 prefetch 缓存里是更新前的旧值，
    # 直接 to_dict 会返回陈旧的嵌套数据
    return _build_mold_dict(_get_mold_by_id(mold_id, company_id))


def delete_mold(company_id: int, mold_id: int) -> None:
    """删除模具（仅限本公司）。"""
    mold = Mold.objects.filter(pk=mold_id, company_id=company_id, is_deleted=False).first()
    if mold is None:
        raise BizException(ERROR_DATA_NOT_FOUND, f"模具不存在: id={mold_id}")
    mold.soft_delete()

    # 对象退场 ⇒ 走租户删除策略（设计文档 §4.9）
    # 回调失败**不阻断**主数据软删（降级策略）
    from filecenter.space.services import notify_owner_exit

    notify_owner_exit(
        company_id=company_id,
        owner_business_type="mold",
        owner_business_id=mold_id,
    )


def get_mold_list(
    company_id: int,
    mold_no: str = None,
    mold_name: str = None,
    category: str = None,
    structure: str = None,
    cavity_layout: str = None,
    manufacturing_method: str = None,
    status: str = None,
    page_no: int = None,
    page_size: int = None,
    sort: str = None,
) -> tuple:
    """获取模具列表。"""
    filter_map = {
        "company_id": {"input": company_id, "column": "company_id", "lookup": "exact"},
        "mold_no": {"input": mold_no, "column": "mold_no", "lookup": "icontains"},
        "mold_name": {"input": mold_name, "column": "mold_name", "lookup": "icontains"},
        "category": {"input": category, "column": "category", "lookup": "icontains"},
        "structure": {"input": structure, "column": "structure", "lookup": "exact"},
        "cavity_layout": {"input": cavity_layout, "column": "cavity_layout", "lookup": "exact"},
        "manufacturing_method": {"input": manufacturing_method, "column": "project__manufacturing_method", "lookup": "exact"},
        "status": {"input": status, "column": "status", "lookup": "exact"},
    }

    filters = build_filters(filter_map)
    qs = Mold.objects.filter(**filters).select_related("project")

    # 排序
    ordering = parse_ordering(sort or "-id")
    qs = qs.order_by(*ordering)

    # 分页
    pagination = paginate_queryset(qs, page_no, page_size)
    results = [
        {
            **item.to_dict(),
            "manufacturing_method": safe_get(item, "project.manufacturing_method"),
        }
        for item in pagination["items"]
    ]
    return pagination["total_count"], results


def batch_delete_mold(company_id: int, ids: list) -> int:
    """批量删除模具（仅删本公司存在的）。"""
    ids = validate_id_list(ids, "模具ID列表")
    # 按 company_id 过滤出本公司的 id（防止跨公司删除）
    valid_ids = list(
        Mold.objects.filter(pk__in=ids, company_id=company_id, is_deleted=False).values_list('id', flat=True)
    )
    if valid_ids:
        Mold.batch_soft_delete(valid_ids)
    return len(valid_ids)
