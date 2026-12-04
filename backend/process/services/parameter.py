"""
工艺参数服务（parameter service）

业务核心实体：ProcessParameter（工艺参数 / 调机轮次）
依附实体：ProcessCondition（工艺条件）

业务模型：
- parameter 是 condition 的子资源，必须依附 condition（ForeignKey）
- parameter 之间通过 parent_param 自关联，构成版本树
- seq_idx 是模次序号（condition 内全局自增，存储形态是 list），用于指认「第几模」；
  父子关系只由 parent_param 表达，不从 seq_idx 推导（树有分支，父未必是上一模）

软删管理器约定（extensions.models.BaseModel）：
- objects        = SoftDeleteManager，get_queryset() 已自动过滤 is_deleted=False
- all_objects    = 普通 Manager，不过滤软删记录
因此：
- 查未删除记录 → 用 .objects，无需再显式写 is_deleted=False
- 需跨越软删边界（如查“已删记录本身”）→ 用 .all_objects，此时才需显式加 is_deleted 条件
- 例外：跨表 join 过滤（filter(related__field=...)）走 _base_manager（普通 Manager），
  不会自动排除软删，需显式写 related__is_deleted=False（见 condition.py 的用法）

应用场景:
- 按 parameter_id 查单条     (GET 详情)
- 按 condition_id 查版本树    (condition_id 可选, 不传则查本租户全部)
- 写操作                     update_parameter / delete_parameter

设计原则:
- 写操作仅凭 parameter_id 定位，归属校验按所属 condition 的租户（company_id）
- 关系字段不允许通过本服务修改（见 PARAMETER_LOCKED_FIELDS）
- 版本树查询不影响数据（只读）
"""
import logging
from datetime import date, datetime, time
from typing import Dict, Any, List, Tuple

from django.db import transaction
from django.db.models import Max, Q

from extensions.exceptions import (
    BizException, ERROR_ACCESS_DENIED, ERROR_DATA_NOT_FOUND, ERROR_ILLEGAL_ARGUMENT,
)
from .optimize_chain.consistent_params import (  # 导入第3层的入口：让参数集自洽
    build_consistent_params,
    numeric_snapshot,
)
from .optimize_chain.check_params import judge_param_validity  # 第4层：判定参数合理性
from .shared.param_precision import (  # 导入参数精度口径（与优化 / 初始化链路共用同一份档位）
    quantize_params,  # 把数值字段规整成机台设定档位的小数位
)
from process.exceptions import ERROR_PROCESS_ROUND_SEALED
from process.models import ProcessParameter, ProcessCondition, TuningRecord
from utils.db import build_filters, parse_ordering, paginate_queryset, scope_by_tenant

from .tuning import is_round_sealed, snapshot_parameter

_logger = logging.getLogger(__name__)


# ============================================================================
# 业务身份锁：不允许通过 update_parameter 修改的字段
# ============================================================================
# 与 condition.py 的 CONDITION_LOCKED_FIELDS 同一范式（白名单式 allow_fields 扣除）。
#
# 分类依据：
# - 主关联：参数归属的工艺条件，改挂等于换业务对象
# - 调机树：parent_param 父链 + seq_idx 版本序号（由 model.save() 自动分配）
# - 系统生成：parameter_no 编号
# - 来源标记：param_source 记录本轮参数的产生方式，字段编辑不应改变它
# - 软删标记：走 delete_parameter 专用路径
PARAMETER_LOCKED_FIELDS = frozenset({
    # 主键
    "id",
    # 主关联
    "process_condition",
    "process_condition_id",
    # 调机树结构
    "parent_param",
    "parent_param_id",
    "seq_idx",
    # 系统生成
    "parameter_no",
    # 来源标记
    "param_source",
    # 软删标记
    "is_deleted",
    "deleted_at",
})


# ============================================================================
# 私有工具函数
# ============================================================================

def _tenant_parameter_qs(company_id: int = None, include_deleted: bool = False):
    """按所属工艺条件的租户收敛 parameter 查询集。

    parameter 是 condition 的子资源，租户归属以 **condition** 为准
    （parameter 自身的 company_id 可能为空，不足以作归属判据）。
    company_id 为 None（超管未接管）时无可见数据。

    Args:
        company_id: 租户公司 ID；None 表示无租户上下文
        include_deleted: True 时用 all_objects（不过滤软删）——
            写路径需要保留原有的软删语义（幂等删除等场景）

    Returns:
        QuerySet: 已按租户收敛的查询集
    """
    if company_id is None:
        return ProcessParameter.objects.none()
    manager = ProcessParameter.all_objects if include_deleted else ProcessParameter.objects
    return manager.filter(process_condition__company_id=company_id)


def _get_parameter_by_id(parameter_id: int, company_id: int = None) -> ProcessParameter:
    """获取工艺参数对象（带 condition + parent 预加载）。

    租户归属以**所属工艺条件**为准（parameter 是 condition 的子资源）：
    跨租户按 id 访问按「不存在」处理，口径与 condition 详情端点一致。
    company_id 为 None（超管未接管）时无可见数据。

    Raises:
        BizException: 工艺参数不存在
    """
    try:
        return _tenant_parameter_qs(company_id).select_related(
            "process_condition",
            "parent_param",
        ).get(id=parameter_id)
    except ProcessParameter.DoesNotExist:
        raise BizException(ERROR_DATA_NOT_FOUND, f"工艺参数不存在: id={parameter_id}")


def get_parameter_object(
    parameter_id: int, company_id: int = None, include_deleted: bool = False
) -> ProcessParameter:
    """按 id 定位 parameter ORM 对象（归属按所属 condition 的租户校验）。

    供需要原始对象的写路径 / 评价路径使用；只需序列化结果时走 get_parameter。

    Args:
        parameter_id: 工艺参数 ID
        company_id: 租户公司 ID；None 表示无租户上下文（超管未接管）
        include_deleted: True 时不过滤软删记录（写路径保留原有软删语义）

    Returns:
        ProcessParameter: parameter ORM 对象

    Raises:
        BizException: 工艺参数不存在（含跨租户访问）
    """
    parameter_obj = _tenant_parameter_qs(company_id, include_deleted=include_deleted).filter(
        id=parameter_id
    ).first()
    if not parameter_obj:
        raise BizException(ERROR_DATA_NOT_FOUND, f"工艺参数不存在: id={parameter_id}")
    return parameter_obj


# ============================================================================
# 单条 CRUD（按 parameter_id）
# ============================================================================


# ============================================================================
# 版本树查询（只读）
# ============================================================================

def get_parameter_tree(condition_id: int = None, company_id: int = None) -> List[dict]:
    """获取版本树（树形结构）。

    业务: 工艺优化页 / 工艺详情页展示调机历史树。

    condition_id 语义:
      - 传 -> 过滤该 condition 下的 parameter 构造树
      - 不传 -> 查本租户全部构造树 (后台 / 集成 API 场景)

    租户归属以**所属工艺条件**为准（parameter 是 condition 的子资源）：
    跨租户按 id 访问按「不存在」处理，口径与 condition 详情端点一致。
    company_id 为 None（超管未接管）时无可见数据。

    Args:
        condition_id: 工艺条件 ID (可选)
        company_id: 租户公司 ID；None 表示无租户上下文（超管未接管）

    Returns:
        list: 根节点列表（每个节点含 children 字段递归子树）
            [
                {
                    "id": 1,
                    "seq_idx": 1,
                    "parent_param_id": None,
                    "param_source": "algorithm_init",
                    "created_at": "2026-10-09 ...",
                    "updated_at": "2026-10-09 ...",
                    "children": [...]
                }
            ]
    """
    # condition_id 仅在传时才校验存在 (过滤前预检, 避免空结果歧义)
    if condition_id is not None and not scope_by_tenant(ProcessCondition, company_id).filter(
        id=condition_id
    ).exists():
        raise BizException(ERROR_DATA_NOT_FOUND, f"工艺条件不存在: id={condition_id}")

    # 一次性查出所有 parameter（按 seq_idx, id 排序——便于稳定遍历）
    qs = _tenant_parameter_qs(company_id)
    if condition_id is not None:
        qs = qs.filter(process_condition_id=condition_id)
    parameters = qs.order_by("seq_idx", "id").values(
        "id", "seq_idx", "parent_param_id", "param_source",
        "created_at", "updated_at",
    )

    # 构造节点字典
    nodes = {}
    for param in parameters:
        nodes[param["id"]] = {
            "id": param["id"],
            "seq_idx": param["seq_idx"],
            "parent_param_id": param["parent_param_id"],
            "param_source": param["param_source"],
            "created_at": param["created_at"],
            "updated_at": param["updated_at"],
            "children": [],
        }

    # 构造树（O(N) 单次遍历）
    roots = []
    for node in nodes.values():
        parent_id = node["parent_param_id"]
        if parent_id and parent_id in nodes:
            nodes[parent_id]["children"].append(node)
        else:
            # parent 不存在（已删除或孤立）→ 作为 root
            roots.append(node)

    return roots


# ============================================================================
# 工艺档案：版本链与建档血缘（只读解析）
# ============================================================================
#
# 工艺档案的一个 condition 可挂多版合格工艺，版本关系由 parent_param 表达：
# - 非链首：parent 指向同一 condition 的上一版（版本时间轴）
# - 链首：parent 可跨 condition，指向建档来源（调机结果 / 移植源 / 派生源档案）
#
# 血缘只判一级：源头 = 链首的 parent，不沿链递归。


def resolve_first_parameter(condition: ProcessCondition) -> ProcessParameter | None:
    """取某 condition 下的链首版本（版本时间轴的第一个节点）。

    判定口径：seq_idx 最小者；seq_idx 全空时回落创建时间最早者。
    取参 / 血缘 / 时间轴三处统一走本函数，避免各处自行排序导致口径漂移。
    """
    qs = ProcessParameter.objects.filter(process_condition_id=condition.id)
    first = qs.exclude(seq_idx__isnull=True).order_by("seq_idx", "id").first()
    if first is not None:
        return first
    return qs.order_by("created_at", "id").first()


def resolve_latest_parameter(condition: ProcessCondition) -> ProcessParameter | None:
    """取某 condition 下的最新追加版本（版本时间轴的最后一个节点）。

    判定口径：seq_idx 最大者；seq_idx 全空时回落创建时间最晚者。
    与 resolve_first_parameter 对称，两者共同构成「链首 / 链尾」的唯一口径来源，
    取参（指针失效时）、回填脚本、版本时间轴排序都走这一份规则，避免口径漂移。
    """
    qs = ProcessParameter.objects.filter(process_condition_id=condition.id)
    latest = qs.exclude(seq_idx__isnull=True).order_by("-seq_idx", "-id").first()
    if latest is not None:
        return latest
    return qs.order_by("-created_at", "-id").first()


def resolve_lineage_source(condition: ProcessCondition, company_id: int = None) -> dict | None:
    """解析某 condition 的建档血缘来源。

    口径：链首的 parent_param 属于**另一条** condition 时即建档来源
    （调机结果 / 移植源 / 派生源档案）；链首无 parent 即无外部源头。

    软删兜底：源行被软删后仍要能看出「来源存在但已删除」，
    因此统一走 all_objects 查询，查不到时按「已删除」返回，不冒充无来源。

    租户归属：来源参数必须属于当前租户。跨租户按「查不到」处理
    （与写入侧 _get_lineage_source_parameter 的租户校验同口径）；
    company_id 为 None（超管未接管）时无可见来源。
    """
    first = resolve_first_parameter(condition)
    if first is None:
        return None
    parent_id = first.parent_param_id
    if not parent_id:
        return None

    parent = None
    if company_id is not None:
        parent = ProcessParameter.all_objects.filter(
            id=parent_id,
            process_condition__company_id=company_id,
        ).first()
    if parent is None:
        return {
            "condition_id": None,
            "condition_no": None,
            "parameter_id": parent_id,
            "parameter_no": None,
            "param_source": None,
            "is_deleted": True,
        }

    source_condition = ProcessCondition.all_objects.filter(
        id=parent.process_condition_id
    ).first()
    if source_condition is not None and source_condition.id == condition.id:
        # 链首的父仍在同一 condition 内 ⇒ 不构成跨条目的建档血缘
        return None

    return {
        "condition_id": source_condition.id if source_condition else None,
        "condition_no": source_condition.condition_no if source_condition else None,
        "parameter_id": parent.id,
        "parameter_no": parent.parameter_no,
        "param_source": parent.param_source,
        "is_deleted": parent.is_deleted,
    }


# ============================================================================
# parameter 独立服务
# parameter 是独立业务对象, URL 不嵌套 condition_id (/api/processes/parameters/<int:parameter_id>/)
# - service 函数一律不带 _in_condition 后缀
# - condition_id 退化为可选过滤条件 (列查询 / 树查询 场景)
# - 单条 CRUD 仅凭 parameter_id 定位, 不需 condition_id
# ============================================================================


def list_parameters(
    company_id: int = None,
    condition_id: int = None,
    parent_seq_idx: int = None,
    seq_idx: int = None,
    parameter_no: str = None,
    param_source: str = None,
    created_after: date = None,
    created_before: date = None,
    sort: str = None,
    page_no: int = None,
    page_size: int = None,
) -> Tuple[int, List[dict]]:
    """列出 parameter（GET 端点用，支持过滤 + 分页）。

    condition_id 语义:
      - 传 -> 过滤该 condition 下的 parameter
      - 不传 -> 查本租户全部 (后台 / 集成 API 场景)

    与 get_parameter_tree 的区别:
    - 本函数返回平铺列表 (用于参数详情页列出全部版本)
    - get_parameter_tree 返回树形结构 (用于调机树展示)

    与 records list 风格一致: 过滤 (param_source / seq_idx / time range) + 分页。

    Args:
        company_id:     租户公司 ID（按所属 condition 收敛；None 时无可见数据）
        condition_id:   工艺条件 ID (可选, 不传 = 查本租户全部)
        parent_seq_idx: 按父参数模次序号过滤 (父节点的 seq_idx，调机树定位场景)
        seq_idx:        按序列序号过滤 (找特定版本)
        parameter_no:   工艺参数编号 (icontains 模糊匹配)
        param_source:   参数来源 (manual / algorithm_init / system_inferred / ...)
        created_after:  创建起始日期
        created_before: 创建结束日期
        sort:           排序规则 (+字段 升 / -字段 降, 多字段逗号分隔, 默认 -id)
        page_no:        页码 (默认 1)
        page_size:      每页数量 (默认 30, max 1000)

    Returns:
        (total, items) 元组, 由 view 包装为 PaginationResponse

    Raises:
        BizException: condition_id 存在但 condition 不存在
    """
    # condition_id 仅在传时才校验存在 (过滤前预检, 避免返回空结果歧义)
    if condition_id is not None and not scope_by_tenant(ProcessCondition, company_id).filter(
        id=condition_id, is_deleted=False
    ).exists():
        raise BizException(ERROR_DATA_NOT_FOUND, f"工艺条件不存在: id={condition_id}")

    # 过滤映射
    filter_map = {
        "parent_seq_idx": {"input": parent_seq_idx, "column": "parent_param__seq_idx", "lookup": "exact"},
        "seq_idx":        {"input": seq_idx,        "column": "seq_idx",        "lookup": "exact"},
        "parameter_no":   {"input": parameter_no,   "column": "parameter_no",   "lookup": "icontains"},
        "param_source":   {"input": param_source,   "column": "param_source",   "lookup": "exact"},
    }
    filter_kwargs = build_filters(filter_map)

    # 只列未删除记录：objects 是 SoftDeleteManager（自动过滤 is_deleted=False）；
    # all_objects 是普通 Manager，会把已删版本一并返回
    qs = _tenant_parameter_qs(company_id).filter(**filter_kwargs)
    if condition_id is not None:
        qs = qs.filter(process_condition_id=condition_id)

    # 创建时间区间
    if created_after is not None or created_before is not None:
        date_filters = Q()
        if created_after is not None:
            date_filters &= Q(created_at__gte=datetime.combine(created_after, time.min))
        if created_before is not None:
            date_filters &= Q(created_at__lte=datetime.combine(created_before, time.max))
        qs = qs.filter(date_filters)

    # 排序
    ordering = parse_ordering(sort or "-id")
    qs = qs.order_by(*ordering)

    # 分页
    pagination = paginate_queryset(qs, page_no, page_size)
    return (
        pagination["total_count"],
        [p.to_dict() for p in pagination["items"]],
    )


def get_parameter(parameter_id: int, company_id: int = None) -> dict:
    """获取指定 parameter（GET 详情端点用）。

    仅凭 parameter_id 定位，归属按所属 condition 的租户校验。

    区别于 condition.get_condition(condition_id)：
    - condition.get_condition 返回 condition + 最新 parameter
    - 本函数返回**具体某一条** parameter（任意版本）

    Returns:
        dict: parameter 序列化字典（含 process_condition_id / parent_param_id / seq_idx 等）

    Raises:
        BizException: parameter 不存在或已软删
    """
    parameter_obj = _get_parameter_by_id(parameter_id, company_id)
    return parameter_obj.to_dict()


def update_parameter(parameter_id: int, parameter: dict, company_id: int = None) -> dict:
    """更新指定 parameter（PUT 端点用）。

    仅凭 parameter_id 定位，归属按所属 condition 的租户校验。

    parameter 自适应两种格式, 由本函数智能识别:
    - 含 'setting_process' key → NEST (前端 UI 格式), 调 _frontend_to_condition_dict 转 FLAT
    - 否则 → FLAT (算法/移植直传), 透传给 parameter.update_info

    两者都经 PARAMETER_LOCKED_FIELDS 过滤：关系字段 / 版本序号 / 来源标记
    不允许通过本服务修改（见模块 docstring 设计原则）。

    归档轮次锁：已落库试模评价的轮次，其参数是「当时实际用的工艺」这一历史事实，
    不允许再改（抛 ERROR_PROCESS_ROUND_SEALED）。评价仍可改 —— 评价走
    tuning-feedback，不经过本函数；要调整参数请新开一轮，而不是改写归档。

    Returns:
        dict: 更新后的 parameter 序列化字典

    Raises:
        BizException: parameter 不存在 / parameter.setting_process 为空 / 该轮次已封存
    """
    parameter_obj = _tenant_parameter_qs(company_id, include_deleted=True).filter(id=parameter_id).first()
    if not parameter_obj:
        raise BizException(
            ERROR_DATA_NOT_FOUND,
            f"parameter 不存在: id={parameter_id}",
        )

    # 归档轮次锁：参数是历史事实，不允许改写（评价可改，走另一条通道）
    if is_round_sealed(parameter_obj):
        raise BizException(
            ERROR_PROCESS_ROUND_SEALED,
            f"parameter_id={parameter_id}，如需调整参数请新建一轮",
        )

    if not parameter:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "parameter 不能为空")

    # 智能识别: 有 setting_process → NEST, 否则 → FLAT
    if "setting_process" in parameter:
        setting_process = parameter["setting_process"]
        if not setting_process:
            raise BizException(
                ERROR_ILLEGAL_ARGUMENT,
                "parameter.setting_process 不能为空 (NEST 透传需含 5 段设置)",
            )
        # 局部 import 避免循环引用
        from process.services.condition import _frontend_to_condition_dict
        parameter_kwargs = _frontend_to_condition_dict(setting_process)
    else:
        parameter_kwargs = parameter

    # 业务身份锁：白名单式扣除受保护字段
    allowed_fields = ProcessParameter.get_allowed_fields() - PARAMETER_LOCKED_FIELDS

    # 第3层：让参数集自洽（只对数据负责：不论谁写的，落库前都过一遍）
    # 旧值 = 数据库里的当前值 ⇒ 差分出「这次改动了哪些量」⇒ 走锚点传导
    consistent_params = build_consistent_params(parameter_kwargs, numeric_snapshot(parameter_obj))
    if consistent_params.touched:
        _logger.info('update_parameter consistent params: %s', consistent_params.summary())

    # 第4层 · 规范化：统一 2 位小数（落库与校验同用这一份值）
    final_values = quantize_params(consistent_params.values)

    # 第4层：判定参数合理性（只报不阻断）
    check_report = judge_param_validity(final_values)
    if not check_report.ok:
        _logger.info('update_parameter check report: %s', check_report.summary())

    parameter_obj.update_info(allow_fields=allowed_fields, **final_values)
    return parameter_obj.to_dict()


def clone_round_from_parameter(parameter_id: int, company_id: int = None) -> dict:
    """以某一轮为基线，在同一 condition 下新建一轮（clone）。

    业务语义：历史轮次一旦落库评价即归档，参数不可改写；
    但用户可能想「回到某一轮重来」—— 本函数以源轮参数为起点新建第 N+1 轮
    （parent 指向源轮），**源轮不被改写** ⇒ 同时满足「归档不可变」与「可以从任一轮重来」。

    新轮状态：
    - 工艺参数：源轮逐字段复制（快照口径，只拷工艺标量字段）
    - 无缺陷、无评价：同步建一条 pending 的 TuningRecord，维持 ProcessParameter ↔ TuningRecord 1:1
      ⇒ 按归档判据（result != 'pending'）新轮**未封存** ⇒ 参数可编辑
    - param_source='manual_adjusted'（人工以历史轮为基线）

    Args:
        parameter_id: 源轮（基线轮）ID
        company_id: 租户 ID（不为 None 时校验归属，防跨租户克隆）

    Returns:
        dict: 新轮的序列化信息（parameter_id / seq_idx / parent_param_id ...）

    Raises:
        BizException: 源轮不存在 / 跨租户访问
    """
    if company_id is None:
        raise BizException(
            ERROR_ACCESS_DENIED,
            f"无权克隆其他公司的工艺参数: parameter_id={parameter_id}",
        )
    source = _tenant_parameter_qs(company_id).filter(id=parameter_id).first()
    if not source:
        raise BizException(
            ERROR_DATA_NOT_FOUND,
            f"parameter 不存在: id={parameter_id}",
        )

    # 只拷工艺标量字段（快照口径：排除元数据 / 关系 / 来源标记 / 版本序号）
    snapshot = snapshot_parameter(source)

    # 第3层：让参数集自洽（克隆是「原样复制」⇒ 没有数值改动 ⇒ 不传导）
    consistent_params = build_consistent_params(snapshot, numeric_snapshot(source))

    # 第4层 · 规范化：统一 2 位小数（落库与校验同用这一份值）
    final_values = quantize_params(consistent_params.values)

    # 第4层：判定参数合理性（只报不阻断）
    check_report = judge_param_validity(final_values)
    if not check_report.ok:
        _logger.warning('clone_round check report: %s', check_report.summary())

    new_param = ProcessParameter.objects.create(
        process_condition=source.process_condition,
        parent_param=source,
        param_source="manual_adjusted",
        company_id=source.company_id,
        organization_id=source.organization_id,
        **final_values,
    )

    # 1:1 契约：同步建 pending 的 TuningRecord（新轮未评价 ⇒ 未封存 ⇒ 参数可编辑）
    TuningRecord.objects.create(
        process_parameter=new_param,
        defect_feedbacks=[],
        observations=[],
        result="pending",
        company_id=source.company_id,
        organization_id=source.organization_id,
    )

    return new_param.to_dict()


def delete_parameter(parameter_id: int, company_id: int = None) -> None:
    """软删指定 parameter（DELETE 端点用）。

    仅凭 parameter_id 定位，归属按所属 condition 的租户校验。

    调机树完整性：存在未删除子节点时拒绝删除——否则子节点会被 get_parameter_tree
    当作孤儿“提根”，丢失其版本归属。需先删子节点。
    """
    parameter_obj = _tenant_parameter_qs(company_id, include_deleted=True).filter(id=parameter_id).first()
    if not parameter_obj:
        raise BizException(
            ERROR_DATA_NOT_FOUND,
            f"parameter 不存在: id={parameter_id}",
        )

    has_children = ProcessParameter.objects.filter(
        parent_param_id=parameter_id,
    ).exists()
    if has_children:
        raise BizException(
            ERROR_ILLEGAL_ARGUMENT,
            f"该工艺参数存在子版本，请先删除子版本: id={parameter_id}",
        )

    parameter_obj.soft_delete()
