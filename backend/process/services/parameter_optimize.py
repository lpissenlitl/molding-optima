"""工艺优化服务（调用链路编排层，不含算法实现）。

对外入口：
- optimize_from_condition(condition_id, parent_seq_idx, ...)  → POST /api/processes/algorithms/optimize/
- optimize_from_provided(parameter, feedback, 三维上下文) —— 纯推理，不查库也不落库；
  **尚无 HTTP 路由**，目前仅测试与脚本直接调用

调用链（optimize_from_condition）：
反馈转换与契约校验 → 装配上下文（只读）→ 纯推理 → 原子落库 → 组装响应

设计约束与要点：

- 只负责编排，不实现具体推理，算法侧是接口契约
- 只开一个事务，落库阶段的多次写都在 atomic 内完成，避免半成品落库
- 全部为模块顶层函数，无类封装、不依赖 self/cls；公开入口 optimize_from_condition /
  optimize_from_provided + 私有内核 _infer_kernel（入口共用），入参契约校验
  _validate_optimize_inputs 由 _infer_kernel 统一调用
- 自动维护 is_adopted，被建议轮的下一轮 feedback 为 ineffective 时改 False
- 写回用户手改的工艺参数到父记录，与新建轮次同生共死，详见 _record_tuning_round
"""
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Dict, Any, Iterable, List, Optional, Set, Tuple, TypedDict

from django.db import transaction as db_transaction

from extensions.exceptions import (
    BizException,
    ERROR_DATA_NOT_FOUND,
    ERROR_OPERATION_FAILED,
    ERROR_REQUIRED_FIELD,
)
from process.models import (
    ProcessCondition,
    ProcessParameter,
    Recommendation,
    TuningRecord,
)
from process.exceptions import ERROR_PROCESS_UNFIT_PARAM  # 导入「参数不符合机台设定要求」的异常码
from .optimize_chain.decide_adjustment import (  # 导入第2层的入口：把算法建议收敛成调整方案
    AdjustmentScheme,
    apply_decision_status,
    build_adjustment_scheme,
)
from .optimize_chain.context import (  # 导入第2层的输入上下文（零 ORM 纯 dataclass）
    AdjustmentContext,
    AdjustmentHistory,
)
from .optimize_chain.consistent_params import (  # 导入第3层的入口：把调整方案应用成自洽的参数集
    ConsistentParams,
    build_adjusted_params,
    diff_numeric_fields,  # 差分数值字段的改动，口径与第3层落地自检一致
    is_number,  # 判定字段值是否为数值
    resolve_brl_temp_floor,  # 料筒温度的材料硬下界（诊断文案用）
    resolve_brl_temp_reference,  # 材料推荐熔温（诊断文案用）
    resolve_holding_enable,  # 开保压口径的目标值解算（各段保压时间）
)
from .optimize_chain.check_params import (
    judge_param_validity,  # 导入第4层的参数合理性判定
    resolve_range_limits,  # 差值越限的参照系（机台实测注射行程）
)
from .optimize_chain.anchors import (
    ATTRIBUTION_PAYLOAD_KEY,  # 归因在载荷里的键名（场景级根因声明）
    BRT_GROUP_FIELD,  # 整体料筒温度（算法侧聚合名，工艺参数表没有这一列）
    BRT_GROUP_MODE,  # 料筒温度组口径名
    BRT_GROUP_STEP_DOWN_MODE,  # 料筒温度组递减步进口径名
    resolve_brl_temp_segments,  # 料筒温度组口径的段字段清单（实际配置的段）
)
from process.algorithms.base import AlgorithmRegistry
from process.algorithms.common.defect_codes import to_defect_code  # 导入缺陷码词表，中文名 → 英文码
from .optimize_chain.defect_selection import (  # 导入缺陷选取的实现
    select_defect,
)
from .optimize_chain.position_contract import (  # 导入位置契约校验：位置值与缺陷是否匹配
    check_position_feedback,
)
from .optimize_chain.segments import (  # 导入段位组解析：设备能力 ∩ 本轮设定 → 各组可调段数
    resolve_group_stages,
)
from process.algorithms.fuzzy.specs import (
    OPTIMIZE_FEEDBACK_FIELDS,
    audit_feedback_defects,  # 导入契约层的缺陷反馈校验
    OptimizeDataValidator,  # 导入入参契约校验器
)  # 导入算法入参契约字段字典；service 层按此白名单提取，不传全量 ORM 字段
from .tuning import (  # 导入 tuning_result 映射、参数快照、训练样本组装与上一轮动作，同属一个真相源
    NON_SNAPSHOT_FIELDS,
    TUNING_RESULT_MAP,
    build_adjustments,
    build_last_action,
    is_qualified_result,
    is_round_sealed,
    snapshot_parameter,
)
from process.models.rules import RuleLibrary
from process.algorithms.fuzzy.library.adapters import LibraryRecordAdapter
from process.algorithms.fuzzy.library.contracts import LibraryRecord
from .shared.spec_extract import (  # 导入参数提取 helper，优化与初始化两条链路共用
    extract_machine_info,
    extract_mold_info,
    extract_polymer_info,
)
from .shared.holding_plan import (  # 保压时间计划（保压目标值的来源）
    build_holding_plan,
)
from .shared.param_limits import (  # 参数限值专区（准备 + 校验，两条链路共用同一判据与文案）
    build_limits,  # 机台可设定上限 → {参数名: 允许区间}（**一张表，所有参数一视同仁**）
    format_unfit_param_message,  # 导入「参数超出机台可设定上限」文案
    guard_parameter_limits,  # 统一的参数区间守卫（位置参数与设定值参数同构）
    to_upper_limits,  # 业务键区间表 → 业务键标量上限表（第4层判越限用）
)
from .shared.param_naming import (  # 导入 ORM 工艺字段判据与中文标签
    is_process_field,
    param_label,
)
from .shared.param_precision import (  # 导入参数精度口径（各落库路径共用同一份档位）
    quantize_params,  # 把数值字段规整成机台设定档位的小数位
)

_logger = logging.getLogger(__name__)


class AlgorithmContext(TypedDict):
    """算法引擎输入 context 的标准格式。

    字段：machine_info / polymer_info / mold_info 按 specs 白名单提取；
    process_parameter 是**业务字段名**（ORM 字段名）；feedback 缺陷已收敛；
    libraries 是本轮可见的规则库档案；
    param_limits 是**业务键区间表**（业务字段名 → 允许区间）；
    segment_stages 是**业务组名 → 本轮可调段数**（设备能力 ∩ 本轮设定）。

    **跨层一律业务命名**：算法名（``IV0`` / ``MEL``）只在算法推理
    内部使用 ⇒ 引擎自己译（``fuzzy/engine.py`` 的 ``to_algo_params`` /
    ``to_group_limits``），不外传。

    键恒在、值可空 —— 键缺失 = 契约违规（入口会拦），值为空 = 合法业务状态。
    """
    machine_info: Dict[str, Any]
    polymer_info: Dict[str, Any]
    mold_info: Dict[str, Any]
    process_parameter: Dict[str, Any]
    feedback: Dict[str, Any]
    libraries: Optional[List[LibraryRecord]]
    param_limits: Dict[str, Any]
    segment_stages: Dict[str, int]


# 收集必需 key 集合，供 _call_algorithms 入口验证
# 取 TypedDict 声明的全部 key，键恒在所以全部必填
_REQUIRED_CONTEXT_KEYS = frozenset(AlgorithmContext.__annotations__.keys())


# --- 按 prefix 分组的参数分类，与 Recommendation.recommendations 对齐 ---
_PARAM_CATEGORY_RULES = (
    ('inj_', ('注射参数', 'mdi:speedometer')),
    ('hold_', ('保压参数', 'mdi:gauge')),
    ('met_', ('熔胶参数', 'mdi:screw-machine-flat-top')),
    ('vps_', ('VP 切换', 'mdi:swap-vertical')),
    ('cool_', ('冷却参数', 'mdi:snowflake')),
    ('pre_met_decomp_', ('熔胶前松退', 'mdi:arrow-collapse')),
    ('pst_met_decomp_', ('熔胶后松退', 'mdi:arrow-collapse')),
    ('noz_temp', ('料筒温度', 'mdi:thermometer')),
    ('brl_temp_', ('料筒温度', 'mdi:thermometer')),
)


def _categorize_param(param_name: str) -> Tuple[str, str]:
    """按字段名前缀把参数归类，供前端分组展示。

    Args:
        param_name: 业务字段名。

    Returns:
        Tuple[str, str]: (category, icon) —— 中文分类名与 mdi 图标名；
            匹配不到前缀规则时归入「其他参数」。
    """
    for match_key, (category, icon) in _PARAM_CATEGORY_RULES:
        if match_key.endswith('_'):
            if param_name.startswith(match_key):
                return category, icon
        else:
            if param_name == match_key:
                return category, icon
    return '其他参数', 'mdi:cog-outline'


def _derive_direction(before: Optional[float], after: Optional[float]) -> Optional[str]:
    """根据 before/after 数值推断调整方向。

    Args:
        before: 调整前的值，None 表示未知。
        after: 调整后的值，None 表示未知。

    Returns:
        Optional[str]: 'increase' / 'decrease' / 'hold'；任一端为 None 时返回 None。
    """
    if before is None or after is None:
        return None
    if after > before:
        return 'increase'
    if after < before:
        return 'decrease'
    return 'hold'


# --- ORM 序列化 helper ---
# 字段名一律用 ORM 字段名（业务命名）⇒ 序列化出口不做任何改名
def _to_full_dict(instance: Any) -> Dict[str, Any]:
    """ORM → 完整 dict（仅排除 ORM 关系字段）。

    Args:
        instance: ORM 模型实例，None 表示无实例。

    Returns:
        Dict[str, Any]: 实例的全部普通字段 → 值；instance 为 None 时返回空字典。
    """
    if instance is None:
        return {}
    return {
        f.name: getattr(instance, f.name)
        for f in instance._meta.fields
        if not f.is_relation
    }


# --- 装配推理上下文 ---
class InferContext(TypedDict):
    """装配出的推理上下文。

    全部来自「读 DB + 用户入参覆盖」，**不含任何写操作**。
    """

    condition: ProcessCondition
    parent_param: ProcessParameter
    baseline: Dict[str, Any]
    machine_info: Dict[str, Any]
    polymer_info: Dict[str, Any]
    mold_info: Dict[str, Any]
    # 收集用户手改且与库中原值**确实不同**的字段，供落库阶段精确写回
    user_changed_fields: Dict[str, Any]


def _resolve_infer_context(
    condition_id: int,
    parent_seq_idx: int,
    submitted_parameter: Optional[Dict[str, Any]],
) -> InferContext:
    """反查并装配本轮推理上下文（只读 DB，不落库）。

    这一步只回答一个问题：**本轮推理的起点是什么？**
    - condition / parent_param：从 DB 反查（调机树的当前节点）
    - baseline：以库里的 parent_param 为底，用本次提交的值覆盖
    - machine/polymer/mold_info：三维上下文（按优化链路的 specs 白名单提取）

    Args:
        condition_id: 工艺条件 ID。
        parent_seq_idx: 基准业务编号。
        submitted_parameter: 本次提交的手动覆盖值，None 表示未提交。

    Returns:
        InferContext: 装配好的推理上下文 —— condition / parent_param / baseline /
            三维上下文 / 用户改动字段。

    不在这里落库：写回父记录属于「提交」，与新建轮次同属一次事务。
    放在这里会造出「参数改了但新轮次没建成」的中间态，
    而且写在事务外，推理失败时无法回滚。
    """
    condition_orm = _resolve_condition(condition_id=condition_id)
    parent_param_orm = _resolve_parent_parameter(
        condition=condition_orm,
        parent_seq_idx=parent_seq_idx,
    )
    baseline, changed_fields = _resolve_baseline(
        submitted_parameter=submitted_parameter,
        parent_param_orm=parent_param_orm,
    )
    return InferContext(
        condition=condition_orm,
        parent_param=parent_param_orm,
        baseline=baseline,
        machine_info=extract_machine_info(condition_orm),
        polymer_info=extract_polymer_info(condition_orm),
        mold_info=extract_mold_info(condition_orm),
        user_changed_fields=changed_fields,
    )


# --- 反查与上下文准备 ---
def _resolve_condition(condition_id: int) -> ProcessCondition:
    """反查工艺条件（含关联对象预加载）。

    预加载：injection_machine / polymer / mold（FK 一级）、
    injection_machine__injection_units（FK 二级，避免 N+1）。

    Args:
        condition_id: 工艺条件主键。

    Returns:
        ProcessCondition: 工艺条件实例，关联对象已预加载。

    Raises:
        BizException(ERROR_DATA_NOT_FOUND): 工艺条件不存在。
    """
    try:
        return (
            ProcessCondition.objects
            .select_related('injection_machine', 'polymer', 'mold')
            .prefetch_related('injection_machine__injection_units')
            .get(id=condition_id)
        )
    except ProcessCondition.DoesNotExist as exc:
        raise BizException(ERROR_DATA_NOT_FOUND, f"工艺条件不存在: id={condition_id}") from exc


# 取通用兜底库编码，始终包含在可见库集合内
BASE_LIBRARY_CODE = 'base'


def _filter_visible_libraries(
    libraries: List[LibraryRecord],
    company_id: Optional[int],
) -> List[LibraryRecord]:
    """按租户归属过滤库档案（可见性判据的唯一定义处）。

    Args:
        libraries: 库档案清单。
        company_id: 当前租户公司主键，None 表示无租户上下文。

    Returns:
        List[LibraryRecord]: 可见的库档案，保持入参顺序；无租户时只留系统库。

    库可见 ⟺ 系统库（全平台公用），或归属租户 == 当前租户。
    """
    visible = []
    for lib in libraries:
        owner_type = lib.owner_type or 'system'
        if owner_type == 'system':
            visible.append(lib)
        elif company_id is not None and lib.company_id == company_id:
            visible.append(lib)
    return visible


def _resolve_visible_libraries(
    company_id: Optional[int],
    library_code: Optional[str] = None,
) -> List[LibraryRecord]:
    """解析本轮可见的规则库档案（租户隔离在 service 层完成）。

    Args:
        company_id: 当前租户公司主键，None 表示无租户上下文。
        library_code: 指定的库编码，None 表示不指定。

    Returns:
        List[LibraryRecord]: 可见的模糊库档案，按 priority 降序；指定 library_code 时
            只取该库，并叠加通用兜底库 base。

    company_id 为空（第三方集成 / 离线 runner）时只给系统库。
    """
    records = [
        LibraryRecordAdapter.to_record(lib)
        for lib in RuleLibrary.objects.filter(is_active=True, library_type='fuzzy')
    ]
    if library_code is not None:
        records = [record for record in records
                   if record.library_code in (library_code, BASE_LIBRARY_CODE)]

    visible = _filter_visible_libraries(records, company_id)
    return sorted(visible, key=lambda record: -record.priority)


def _resolve_parent_parameter(
    condition: ProcessCondition,
    parent_seq_idx: int,
) -> ProcessParameter:
    """反查该轮的基准工艺参数（condition + seq_idx 定位）。

    Args:
        condition: 所属工艺条件。
        parent_seq_idx: 基准业务编号。

    Returns:
        ProcessParameter: 该轮的基准工艺参数实例。

    Raises:
        BizException(ERROR_DATA_NOT_FOUND): 基准工艺参数不存在。
    """
    try:
        return ProcessParameter.objects.get(
            process_condition=condition,
            seq_idx=parent_seq_idx,
        )
    except ProcessParameter.DoesNotExist as exc:
        raise BizException(
            ERROR_DATA_NOT_FOUND,
            f"基准工艺参数不存在: condition_id={condition.id}, seq_idx={parent_seq_idx}",
        ) from exc


def _resolve_baseline(
    submitted_parameter: Optional[Dict[str, Any]],
    parent_param_orm: ProcessParameter,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """解析 baseline（本轮推理的起始参数）。

    Args:
        submitted_parameter: 本次提交的手动覆盖值，None 表示未提交。
        parent_param_orm: 库里的父轮参数。

    Returns:
        Tuple[Dict[str, Any], Dict[str, Any]]: (baseline, changed_fields)。
            baseline 以提交值为优先；changed_fields 只含本次提交且与原值确实不同的字段。

    本函数只在内存里覆盖，不写库（写回由落库阶段在事务内完成）。
    """
    changed_fields: Dict[str, Any] = {}
    if submitted_parameter is not None:
        allowed = {
            f.name for f in parent_param_orm._meta.fields
            if not f.is_relation and f.name not in NON_SNAPSHOT_FIELDS
        }
        for key, value in submitted_parameter.items():
            if value is None:
                continue
            if key not in allowed:
                continue
            if getattr(parent_param_orm, key) == value:
                continue
            setattr(parent_param_orm, key, value)
            changed_fields[key] = value
    return _to_full_dict(parent_param_orm) or {}, changed_fields


# --- 算法调用与上下文构造 ---
def _empty_algorithm_result() -> Dict[str, Any]:
    """统一空返回结构（避免在 _call_algorithms 里重复字面量）。

    Returns:
        Dict[str, Any]: 空结果骨架 —— recommendations 空列表、algorithm_sources 为空、best 为 None。
    """
    return {
        "recommendations": [],
        "algorithm_sources": {},
        "best_recommendation": None,
    }


def _select_algorithm_result(
    algorithm_sources: Dict[str, List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """汇总后选优：最终建议集只取优先级最高的那个有产出的引擎。

    Args:
        algorithm_sources: {subtype: 该引擎的推荐列表}，含全部引擎的产出。

    Returns:
        List[Dict[str, Any]]: 选中的推荐列表；所有引擎都无产出时为空列表。

    经验推理只作兜底 —— 模糊推理有产出就整体让位，否则同一参数会出现
        「模糊数值建议 + 经验方向建议」两条；落选引擎的原始产出仍留在 algorithm_sources。
    """
    for subtype, payload in sorted(
        algorithm_sources.items(),
        key=lambda kv: AlgorithmRegistry.get_priority(kv[0]),
    ):
        if payload:
            _logger.info(
                "[optimize] 选优: 采用 %s 的 %d 条建议（各引擎产出: %s）",
                subtype, len(payload),
                {k: len(v) for k, v in algorithm_sources.items()},
            )
            return payload
    return []


def _call_algorithms(context: AlgorithmContext) -> Dict[str, Any]:
    """调用已注册引擎（各引擎互不影响）→ 汇总后选优，不查 DB。

    Args:
        context: 装配好的算法上下文。

    Returns:
        Dict[str, Any]: 含 recommendations（选优后的建议列表）、algorithm_sources
            （按 subtype 分组）、best_recommendation。

    algorithm_sources 的 key 必须是 subtype —— 下游按 subtype 优先级表匹配
        primary source，用中文 name 当 key 会匹配不到。
    """
    if not context:
        _logger.warning("[optimize] _call_algorithms context 为空")
        return _empty_algorithm_result()
    missing = _REQUIRED_CONTEXT_KEYS - set(context.keys())
    if missing:
        _logger.warning("[optimize] _call_algorithms context 缺字段: %s", missing)
        return _empty_algorithm_result()

    engines = AlgorithmRegistry.get_available_algorithms(context)
    engines = sorted(
        engines,
        key=lambda a: AlgorithmRegistry.get_priority(a.algorithm_subtype),
    )
    if not engines:
        # 记 warning 而非 info —— 引擎全沉默是排查线索
        # **不一定抛异常** —— 零产出交第2层场景策略裁决，只有「场景也零保留项」才拒
        _logger.warning("[optimize] 无可用引擎")
        return _empty_algorithm_result()

    algorithm_sources: Dict[str, List[Dict[str, Any]]] = {}
    for algorithm in engines:
        try:
            recs = algorithm.recommend(context) or []
        except Exception as e:  # noqa: BLE001
            _logger.warning("[optimize] 引擎 %s 推理失败: %s", algorithm.algorithm_name, e)
            recs = []
        payload = [r.to_dict() for r in recs]
        algorithm_sources[algorithm.algorithm_subtype] = payload

    # 汇总后选优：各引擎互不影响（单个引擎异常不牵连其它），
    # 但最终建议集只采用优先级最高的那个有产出的引擎
    merged = _select_algorithm_result(algorithm_sources)
    return {
        "recommendations": merged,
        "algorithm_sources": algorithm_sources,
        "best_recommendation": merged[0] if merged else None,
    }


def _compose_algorithm_context(
    *,
    machine_info: Dict[str, Any],
    polymer_info: Dict[str, Any],
    mold_info: Dict[str, Any],
    parameter: Dict[str, Any],
    feedback: Dict[str, Any],
    libraries: Optional[List[LibraryRecord]] = None,
) -> AlgorithmContext:
    """装成 AlgorithmContext（Port-Adapter 模式）。

    上下文字段按 optimize 契约挑选（挑选在 spec_extract 侧完成）；
    上限表与段数在 service 层取好，算法层只收「已经取好的值」。

    Args:
        machine_info: 设备上下文。
        polymer_info: 材料上下文。
        mold_info: 模具上下文。
        parameter: 业务命名的参数字典。
        feedback: **已收敛**的缺陷反馈（由 ``optimize_chain.defect_selection.select_defect`` 收敛）。
        libraries: 本轮可见的规则库档案，None 表示不限定。

    Returns:
        AlgorithmContext: 算法引擎的标准输入 context。

    `libraries` **由 service 层按租户归属决定** ——
    算法侧只按这份清单取规则，不持有租户概念。
    """
    return {
        'machine_info': machine_info,
        'polymer_info': polymer_info,
        'mold_info': mold_info,
        # 传工艺参数，业务字段名（ORM 字段名），算法名由引擎内部译
        'process_parameter': parameter,
        'feedback': feedback,
        'libraries': libraries,
        # 取机台可设定上限表，缺值时为空表，算法层按「缺权威源」处理
        'param_limits': build_limits(machine_info),
        # 取本轮各组**可调的段数**（业务组名 → 段数），设备能力 ∩ 本轮设定
        'segment_stages': resolve_group_stages({
            'machine': machine_info,
            'current': parameter,
        }),
    }


# --- 越限守卫，设备安全红线与参数超可设定上限 ---
# 初始化与优化两条链路共用同一判据。


# --- 应用推荐 + 构造 suggestion ---
def _zero_landing_detail(
    adjusted_params: ConsistentParams,
    baseline: Mapping[str, Any],
    scheme: AdjustmentScheme,
    polymer_info: Optional[Mapping[str, Any]] = None,
) -> str:
    """拼零落地的原因说明，让位回退 / 硬约束未处理 / 目标值与当前值相同 / 口径无解。

    给工艺员看的**人话**：告诉用户「为什么这一轮调不下去」，
    而不是抛一个无参的「操作失败」。

    Args:
        adjusted_params: 第3层应用调整方案的产出。
        baseline: 本轮改动前的参数集。
        scheme: 第2层给出的调整方案。
        polymer_info: 材料上下文（诊断文案要报出推荐熔温 / 熔温下界）。

    Returns:
        str: 原因说明文案；无具体原因时给默认说明。
    """
    parts: List[str] = []
    if adjusted_params.superseded_fields:
        parts.append('让位回退：%s' % '、'.join(
            '%s→%s' % item for item in adjusted_params.superseded_fields))
    if adjusted_params.unresolved:
        parts.append('硬约束未处理：%s' % '；'.join(adjusted_params.unresolved))
    unchanged = _unchanged_kept_fields(baseline, scheme, adjusted_params)
    if unchanged:
        parts.append('目标值与当前值相同：%s' % '；'.join(unchanged))
    if not adjusted_params.landed:
        parts.append(_no_target_reason(scheme, polymer_info))
    return '；'.join(parts) or '保留项未产生实际变化'


def _no_target_reason(
    scheme: AdjustmentScheme,
    polymer_info: Optional[Mapping[str, Any]],
) -> str:
    """保留项**解不出可落地目标**时的原因说明。

    口径解不出目标 ⇒ 第3层一个字段都没落地 ⇒ 这一轮等于白跑，
    但用户看到的必须是**人话**（「为什么降不下去」），
    不能是「保留项未产生实际变化」这种内部说法。

    Args:
        scheme: 第2层给出的调整方案（保留项 + 各自的目标值口径）。
        polymer_info: 材料上下文（取推荐熔温 / 熔温下界）。

    Returns:
        str: 原因说明文案。
    """
    kept = list(scheme.kept)
    step_down_kept = [
        field for field in kept
        if scheme.target_modes.get(field) == BRT_GROUP_STEP_DOWN_MODE
    ]
    if step_down_kept:
        reference = resolve_brl_temp_reference(polymer_info)
        if reference is None:
            return '未解出可落地的目标值：材料未配置推荐熔温，无法判断料筒温度是否偏高'
        floor = resolve_brl_temp_floor(polymer_info)
        lower = '（材料下界 %s℃）' % _format_value(floor) if floor is not None else ''
        return (
            '未解出可落地的目标值：料筒温度各段均不高于材料推荐熔温 %s℃%s，无可下调空间'
            % (_format_value(reference), lower)
        )
    return '未解出可落地的目标值（保留项 %s 的调整口径在当前参数/材料条件下无解）' % '、'.join(kept)


def _unchanged_kept_fields(
    baseline: Mapping[str, Any],
    scheme: AdjustmentScheme,
    adjusted_params: ConsistentParams,
) -> List[str]:
    """列出保留项里**落地值**与当前值相同的字段，这些项等于没调。

    比的是**第3层的落地结果**（:attr:`ConsistentParams.values`）与现状值 ——
    第2层给的是**原始目标值**，口径解算（``MEL`` 反推 / 充填量比例 /
    递减步进）的最终值只有第3层算得出来。

    只列**落地字段名与保留项同名**的项（:attr:`ConsistentParams.landed`）——
    ``MEL`` 这类「保留项落到另一个字段」的情形不在此列。

    判定复用 :func:`diff_numeric_fields` 的差分口径，
    避免文案说相等、第3层说不等。

    Args:
        baseline: 本轮改动前的参数集。
        scheme: 第2层给出的调整方案。
        adjusted_params: 第3层应用调整方案的产出（落地值 + 落地字段名）。

    Returns:
        List[str]: 每个字段一条「字段名 目标值 X = 当前值 Y」说明。
    """
    landed = set(adjusted_params.landed)
    if not landed:
        return []
    landed_values = adjusted_params.values
    targets = {
        field: landed_values[field]
        for field in _kept_landing_fields(scheme, landed, baseline)
        if field in landed_values
    }
    if not targets:
        return []
    changed = diff_numeric_fields(baseline, targets)
    unchanged: List[str] = []
    for field in targets:
        if field in changed:
            continue
        target = targets[field]
        current = baseline.get(field)
        if not is_number(target) or not is_number(current):
            continue
        unchanged.append('%s 目标值 %s = 当前值 %s' % (
            field, _format_value(target), _format_value(current)))
    return unchanged


def _kept_landing_fields(
    scheme: AdjustmentScheme,
    landed: Set[str],
    baseline: Mapping[str, Any],
) -> Set[str]:
    """保留项 → 实际落地字段。

    **表外保留项要展开** —— 整体料筒温度（``BT``）在工艺参数表里没有这一列，
    第3层落地时展开成各段（``brl_temp_*``）⇒ 直接拿「保留项名 ∩ 落地字段名」
    比对会永远为空 ⇒ 表外保留项在诊断里给不出任何说明。

    Args:
        scheme: 第2层给出的调整方案（保留项 + 各自的目标值口径）。
        landed: 第3层实际写入的字段名集合。
        baseline: 本轮改动前的参数集（取料筒各段字段清单）。

    Returns:
        Set[str]: 用于比对的落地字段名集合。
    """
    fields: Set[str] = set()
    brl_segments = set(resolve_brl_temp_segments(baseline))
    for field in scheme.kept:
        if field in landed:
            fields.add(field)
            continue
        mode = scheme.target_modes.get(field)
        if field == BRT_GROUP_FIELD and mode in (BRT_GROUP_MODE, BRT_GROUP_STEP_DOWN_MODE):
            fields |= (landed & brl_segments)
    return fields


def _resolve_primary_source(algorithm_sources: Dict[str, List[Dict[str, Any]]]) -> Optional[str]:
    """选取主要算法来源（引擎 subtype）。

    按 :meth:`AlgorithmRegistry.get_priority` 的优先级取第一个有产出的引擎
    —— 与选优（:func:`_select_algorithm_result`）**用同一份优先级表**。

    Args:
        algorithm_sources: {subtype: 该引擎的推荐列表}，含全部引擎的产出。

    Returns:
        Optional[str]: 引擎 subtype（fuzzy / llm / empirical ...）；全部引擎都无产出时返回 None。

    未登记优先级的 subtype（如 expert / rule_miner）一律取默认 99 ⇒ 排在最后。
    """
    for subtype, recs in sorted(
        algorithm_sources.items(),
        key=lambda kv: AlgorithmRegistry.get_priority(kv[0]),
    ):
        if recs:
            return subtype
    return None


def _format_value(value: Any) -> str:
    """数值 → 建议文案用的短字符串（最多 2 位小数，去掉尾随 0）。

    例：``5.61938912816577`` → ``5.62``；``70.0`` → ``70``。

    模糊推理的推荐值是浮点运算结果，直接渲染会是一长串小数，
    工艺员读不动也没法照着调机。

    Args:
        value: 待渲染的值，None 表示空值。

    Returns:
        str: 渲染后的短字符串；None 渲染成空串，非数值按原样转字符串。
    """
    if value is None:
        return ''
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(num - round(num)) < 1e-9:
        return str(int(round(num)))
    return f"{num:.2f}".rstrip('0').rstrip('.')


def _build_description(rec: Dict[str, Any]) -> str:
    """构造面向用户的建议文案。

    契约（前端 types/optimization.ts 的 SuggestionItem.description）：
    形如 ``降低一段注射压力：70 → 60``，而不是算法内部状态。

    - 参数名用中文标签（``一段注射压力``），不用 ``inj_pres_1``
    - 方向优先取 ``rec['direction']``（经验推理只给方向不给数值，
      从 before/after 推不出来）；没有则从数值差推
    - 经验推理无数值（recommended_value=None）→ 只说方向
    - 检查/弹窗类（``fuzzy.check``）→ 保留算法给出的提示文本

    Args:
        rec: 单条推荐记录。

    Returns:
        str: 面向工艺员的中文建议文案。
    """
    label = rec.get("param_label") or rec.get("param", "")
    before = rec.get("current_value")
    after = rec.get("recommended_value")
    direction = rec.get("direction") or _derive_direction(before, after)
    source = rec.get("source") or ""

    # 处理检查/弹窗类建议，算法已给出提示文本，直接用
    if source == "fuzzy.check":
        return rec.get("reason") or f"建议检查{label}"

    prefix = "经验推理建议" if source.startswith("empirical") else "模糊推理建议"
    action_cn = _DIRECTION_CN.get(direction or "", "调整")

    if before is not None and after is not None and before != after:
        return (
            f"{prefix}{action_cn}{label}："
            f"{_format_value(before)} → {_format_value(after)}"
        )
    return f"{prefix}{action_cn}{label}"


#: 口径切换后的文案标注 —— 目标值来自**重新推理的保压基线**，不是引擎给的建议值。
_RECOMPUTED_BASIS_NOTE = "按初始化保压基线重新推理"


def _build_landed_description(
    rec: Dict[str, Any],
    landed_value: Any,
    note: str = "",
) -> str:
    """构造「目标值口径切换」后的建议文案。

    **什么时候用**：第2层把该字段声明成 ``holding_enable`` 口径 ⇒
    第3层的目标值是**重新推理**出来的（保压根没有现值 ⇒「现值 + 增量」无从谈起）
    ⇒ 引擎给的建议值**根本没参与落地**
    ⇒ 文案里的目标值必须用**落地值**，且不能挂「模糊推理建议」的前缀
    （那不是它的来源）。

    Args:
        rec: 单条推荐记录。
        landed_value: 本轮**实际落地**的值。
        note: 口径说明（追加在文案末尾）。

    Returns:
        str: 面向工艺员的中文建议文案。
    """
    label = rec.get("param_label") or rec.get("param", "")
    before = rec.get("current_value")
    direction = rec.get("direction") or _derive_direction(before, landed_value)
    action_cn = _DIRECTION_CN.get(direction or "", "调整")

    if before is not None and landed_value is not None and before != landed_value:
        text = (
            f"{action_cn}{label}："
            f"{_format_value(before)} → {_format_value(landed_value)}"
        )
    else:
        text = f"{action_cn}{label}"
    return f"{text}（{note}）" if note else text


def _extract_rule_refs(rec: Dict[str, Any]) -> List[str]:
    """提取规则引用（该建议命中了哪几条规则）。

    来源优先级：
    1. ``matched_rules`` —— 模糊推理引擎透出的**命中规则明细**（开发者模式）。
       每项 = ``{'rule': 规则串, 'weight': 组内占比, 'raw_activation': 原始激活度}``
       ⇒ 取其中的 ``rule`` 字段（**完整规则串**，一眼能看懂命中逻辑）。
    2. ``rule_refs`` —— 算法侧直接给的规则引用列表（兼容其他引擎 / 存量数据）。

    Args:
        rec: 单条推荐记录。

    Returns:
        List[str]: 命中的规则串列表；两种来源都没有时为空列表。

    **只取规则串，不改任何数值** —— 本函数只影响展示，不参与建议值计算。
    """
    matched = rec.get("matched_rules")
    refs: List[str] = []
    if isinstance(matched, list):
        for item in matched:
            if isinstance(item, dict):
                rule = item.get("rule")
                if rule:
                    refs.append(str(rule))
            elif isinstance(item, str) and item:
                refs.append(item)
    if refs:
        return refs
    raw = rec.get("rule_refs") or []
    if isinstance(raw, list):
        return [str(r) for r in raw]
    return []


# --- 建议来源类型（与 ``Recommendation.SOURCE_TYPE_CHOICES`` 同源）---
#: **调机策略** —— 引擎没出声、建议来自第2层场景自带候选。
#: 两侧字面量必须一致（模型 choices 与本常量）。
_STRATEGY_SOURCE_TYPE = "strategy"


# --- 调整方向译成中文，供建议文案用 ---
_DIRECTION_CN = {
    "increase": "提高",
    "decrease": "降低",
    "hold": "保持",
    "check": "检查",
}


def build_recommendation_suggestion(recommendation, parameter) -> dict:
    """Recommendation → 前端 Suggestion 结构（历史轮次回显用）。

    Args:
        recommendation: Recommendation 实例。
        parameter: 该建议所针对的 ProcessParameter，用于还原 baseline。

    Returns:
        dict: {source_type, groups, adopted, decision_notes}。

    不传 applied_values —— 落地值在「按建议调整后的那一轮」上，被建议轮的
        记录里没有它 ⇒ 历史轮次的 applied_value 直接不填（前端按「有则用」处理）。

    ``source_type``：库里存的是引擎 subtype 或「调机策略」⇒ **没有「无来源」**
        （存量数据里的 ``none`` = 引擎没出声 ⇒ 建议实际来自调机策略 ⇒ 归一过去）。
    ``decision_notes``：落选说明（场景码 ⇒ 原因）—— 随 ``Recommendation`` 落库
        ⇒ 历史轮次回显也能回答「为什么没走那条路」。
    """
    recs = recommendation.recommendations or []
    source_type = recommendation.source_type or _STRATEGY_SOURCE_TYPE
    if source_type == "none":
        source_type = _STRATEGY_SOURCE_TYPE
    notes = list(getattr(recommendation, "decision_notes", None) or [])
    if not recs:
        return {
            "source_type": source_type,
            "groups": [],
            "adopted": recommendation.is_adopted,
            "decision_notes": notes,
        }

    baseline = {
        f.name: getattr(parameter, f.name, None)
        for f in parameter._meta.fields
        if not f.is_relation
    }
    payload = _build_suggestion_payload(recs, {}, baseline, applied_values=None)
    return {
        "source_type": source_type,
        "groups": payload.get("groups", []),
        "adopted": recommendation.is_adopted,
        "decision_notes": notes,
    }


def _annotate_recommendations(
    algorithm_recommendations: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """给算法推荐补上人可读的表达：中文参数标签 + 中文业务文案。

    Args:
        algorithm_recommendations: 算法给的推荐列表，元素就地修改。

    Returns:
        List[Dict[str, Any]]: 补完表达的推荐列表（落库与展示共用这一份）。

    **零变化项已在算法层丢掉**（``algorithms/base.py::filter_unchanged``）
        —— 本函数只做表达转换，不做取舍。
    """
    annotated: List[Dict[str, Any]] = []
    for rec in algorithm_recommendations:
        # ``param`` 已是业务字段名（算法层出口译好）⇒ 这里只补中文标签；
        #   不是工艺字段的（规则库专用参数）不给标签，原样保留。
        param = rec.get("param")
        rec["param_label"] = param_label(param) if is_process_field(param) else param
        rec["reason"] = _build_description(rec)
        annotated.append(rec)
    return annotated


def _append_scenario_recommendations(
    recommendations: List[Dict[str, Any]],
    scheme: AdjustmentScheme,
    baseline: Dict[str, Any],
    applied_values: Dict[str, Any],
    extra_params: Optional[Iterable[str]] = None,
) -> List[Dict[str, Any]]:
    """把**场景自带候选**产生的调整补成建议条目。

    「建议」= **本轮实际发生的调整**（L1 说的话 + 场景自带的调整）。
    场景候选**不带建议值**（目标值由第3层按口径解算）⇒ 引擎零产出时建议列表为空
    ⇒ 载荷（``suggestion.groups``）与落库（``Recommendation``）**两处都缺这一条**
    ⇒ 前端硬校验 ``groups`` 非空 ⇒ 整轮被丢弃。

    **补一次即可** —— 载荷组装与落库共用同一份列表。

    Args:
        recommendations: L1 的建议列表（就地追加）。
        scheme: 第2层裁决出的调整方案。
        baseline: 本轮基线参数（业务字段名 → 原值）。
        applied_values: 本轮落地后的参数值。
        extra_params: **方案保留集之外、但本轮确实落地了**的字段
            （典型：开保压口径下第3层顺带写出的第2段保压时间）
            ⇒ 一并补成建议条目，避免「落地了但建议区看不见」。

    Returns:
        List[Dict[str, Any]]: 追加后的建议列表。

    **只补真正变了的字段** —— 保留项没变 ⇒ 本轮没动它 ⇒ 不是建议。
    """
    # 保留集与额外落地字段**都空**才早退 —— 保留集为空但有额外落地字段时
    # 仍要补（方案保留集之外的字段也可能落地，如第2段保压时间）
    if not scheme.kept and not extra_params:
        return recommendations

    covered = {rec.get("param") for rec in recommendations}
    # 方案保留集 + 本轮额外落地的字段（去重、保序）
    candidates = list(scheme.kept)
    for name in extra_params or ():
        if name not in candidates:
            candidates.append(name)
    for name in candidates:
        if name in covered:
            continue
        before = baseline.get(name)
        applied = applied_values.get(name)
        if before is None or applied is None or applied == before:
            continue
        label = param_label(name) if is_process_field(name) else name
        scenario_reason = scheme.scenario_reason or "调机策略自带候选"
        rec: Dict[str, Any] = {
            "param": name,
            "param_label": label,
            "current_value": before,
            "recommended_value": applied,
            "direction": _derive_direction(before, applied),
            # 场景自带候选**本轮就保留** ⇒ 状态恒为 adopted
            "decision_status": "adopted",
            "decision_reason": scenario_reason,
            # 场景候选不来自规则库 ⇒ 没有规则引用
            "rule_refs": [],
        }
        rec["reason"] = (
            f"{label}：{_format_value(before)} → {_format_value(applied)}"
            f"（{scenario_reason}）"
        )
        recommendations.append(rec)
    return recommendations


def _build_suggestion_payload(
    algorithm_recommendations: List[Dict[str, Any]],
    algorithm_sources: Dict[str, List[Dict[str, Any]]],
    baseline: Optional[Dict[str, Any]] = None,
    applied_values: Optional[Dict[str, Any]] = None,
    decision_notes: Tuple[str, ...] = (),
    recomputed_params: Optional[Set[str]] = None,
    attribution: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """扁平推荐按 category 分组，构建 SuggestionGroup。

    Args:
        algorithm_recommendations: 规范化后的推荐列表。
        algorithm_sources: {subtype: 该引擎的推荐列表}，用于取主要来源。
        baseline: 本轮基线参数，None 表示不过滤。
        applied_values: 已采用项的实际落地值，None 表示不填落地值。
        decision_notes: **落选说明**（场景码 ⇒ 原因）—— 本轮**没走**的那些
            场景及原因；随载荷带给前端（回答「为什么没走那条路」）。
        recomputed_params: **目标值口径被切换**的字段（字段名集合）——
            典型是保压组：第2层声明 ``holding_enable`` 口径 ⇒ 目标值由第3层
            **重新推理**得出 ⇒ 引擎给的建议值没参与落地
            ⇒ 这批字段的文案改用落地值、依据规则改用场景理由
            （避免「建议 0.74 / 落地 1.79」这种自相矛盾的展示）。
        attribution: **4M 归因**（场景级）—— 根因域 + 该不该调参 + 提示话术。
            **只声明、不据此拦下建议** ⇒ 归因不改变建议集合，只随载荷带给前端
            （回答「这到底是参数问题还是模具问题」）。

    Returns:
        Dict[str, Any]: {"source_type": ..., "groups": [...], "decision_notes": [...]};
            无可见推荐时 groups 为空列表。

    baseline 不为 None 时只保留在 baseline 中存在的推荐字段
    （**展示层过滤** —— 与候选准入的「是不是工艺量」同口径）。

    ``applied_values``：**已采用项的实际落地值**（字段名 → 值）。
    当轮响应传**量化后的最终参数集**（与落库值同源 ⇒ 工艺员看到的「实际落地」
    就是参数表里的那个值）；历史轮次回显**不传**（落地值在「按建议调整后的那一轮」上
    ⇒ 被建议轮没有它）。
    **只给已采用项**：未采用项的「落地值」就是原值，没有意义。

    ``decision_notes``：**引擎零产出时尤其重要** —— 那时 groups 可能为空，
    而落选说明是唯一能解释「这一轮为什么这么调」的信息 ⇒ 早退分支也带上。

    ``attribution``：**场景级归因** —— 放在**载荷顶层**（不是每个建议项上），
    因为它是**整个方案**的根因判断，不是某个字段的。**可选** ——
    无归因的场景（存量场景）不带这个键 ⇒ 前端按「有则用」处理。
    """
    source_type = _resolve_primary_source(algorithm_sources)
    if not source_type:
        # 引擎没出声，但**有建议** ⇒ 这些建议只可能来自第2层场景自带候选
        # ⇒ 来源记「调机策略」，不记「无来源」（后者不在允许取值域内）
        source_type = _STRATEGY_SOURCE_TYPE if algorithm_recommendations else "none"
    notes = list(decision_notes)
    attribution_block = (
        {ATTRIBUTION_PAYLOAD_KEY: attribution} if attribution else {}
    )

    if not algorithm_recommendations:
        return {
            **attribution_block,
            "source_type": source_type,
            "groups": [],
            "decision_notes": notes,
        }

    # 做展示层过滤，本机没有的字段不展示
    # 过滤与分类都按**业务字段名**，算法命名空间的前缀规则匹配不到
    if baseline is not None:
        filtered_recs = [
            rec for rec in algorithm_recommendations
            if rec.get("param") in baseline
        ]
    else:
        filtered_recs = algorithm_recommendations

    if not filtered_recs:
        return {
            **attribution_block,
            "source_type": source_type,
            "groups": [],
            "decision_notes": notes,
        }

    grouped: Dict[str, Dict[str, Any]] = {}
    for rec in filtered_recs:
        param_name = rec.get("param", "")
        category, icon = _categorize_param(param_name)

        if category not in grouped:
            grouped[category] = {"category": category, "icon": icon, "items": []}

        item = {
            "param": param_name,
            "description": rec.get("reason") or _build_description(rec),
            "direction": (
                rec.get("direction")
                or _derive_direction(
                    rec.get("current_value"),
                    rec.get("recommended_value"),
                )
            ),
            "current_value": rec.get("current_value"),
            "recommended_value": rec.get("recommended_value"),
            "rule_refs": _extract_rule_refs(rec),
        }
        # 回填裁决状态，adopted 已采用 / yielded 让位 / deferred 暂缓。
        # **无状态就不给字段**，历史轮次没有该字段或未进候选集 ⇒ 前端按「有则用」处理。
        status = rec.get("decision_status")
        if status:
            item["decision_status"] = status
            reason = rec.get("decision_reason")
            if reason:
                item["decision_reason"] = reason
            if status == "adopted" and applied_values is not None:
                applied = applied_values.get(param_name)
                if applied is not None:
                    item["applied_value"] = applied
                    # 口径切换：目标值来自重新推理的保压基线，不是引擎给的建议值
                    # ⇒ 文案用落地值、依据规则换成场景理由（引擎规则并未参与落地）
                    if recomputed_params and param_name in recomputed_params:
                        item["recommended_value"] = applied
                        item["description"] = _build_landed_description(
                            rec, applied, note=_RECOMPUTED_BASIS_NOTE,
                        )
                        item["rule_refs"] = [reason] if reason else []
        grouped[category]["items"].append(item)

    return {
        **attribution_block,
        "source_type": source_type,
        "groups": list(grouped.values()),
        "decision_notes": notes,
    }


def _to_algorithm_feedback(feedback: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """把接口反馈整理成算法入参（转换接头）。

    Args:
        feedback: 接口形态的反馈字典。

    Returns:
        Dict[str, Any]: 算法契约形态的反馈字典。

    Raises:
        BizException(ERROR_REQUIRED_FIELD): 转换结果不满足算法契约。

    缺陷列表可以为空 —— 前提是给了「合格」（tuning_result=qualified）。
    """
    feedback = feedback or {}
    defects = []
    for item in feedback.get("defects") or []:
        if not isinstance(item, Mapping):
            # 非法项原样带过去，交给契约校验报「第 N 项」
            defects.append(item)
            continue
        defect = {k: item.get(k) for k in OPTIMIZE_FEEDBACK_FIELDS}
        # 缺陷码规范化：中文名 → 英文码 —— 在转换头做**一次**，
        # 引擎查规则与第 2 层（阶段 / 场景裁决）因此拿到同一份英文码。
        if defect.get("keyword_name"):
            defect["keyword_name"] = to_defect_code(defect["keyword_name"])
        defects.append(defect)

    algorithm_feedback = {
        "defects": defects,
        "observations": list(feedback.get("observations") or []),
        "tuning_result": feedback.get("tuning_result"),
    }
    issues = audit_feedback_defects(
        algorithm_feedback["defects"],
        allow_empty=is_qualified_result(feedback.get("tuning_result")),
    )
    if issues:
        raise BizException(ERROR_REQUIRED_FIELD, issues[0])
    return algorithm_feedback


def _validate_optimize_inputs(
    machine_info: Dict[str, Any],
    polymer_info: Dict[str, Any],
    mold_info: Dict[str, Any],
) -> None:
    """校验三维上下文的入参契约（契约层 ``OptimizeDataValidator``）。

    Args:
        machine_info: 设备上下文。
        polymer_info: 材料上下文。
        mold_info: 模具上下文。

    Raises:
        BizException(ERROR_REQUIRED_FIELD): 入参缺失必填字段

    校验器抛 ``ValueError``，本函数转成 ``BizException``（400）——
       错误码与文案由 service 层决定（算法层不依赖业务异常）。
    """
    try:
        OptimizeDataValidator.validate(
            machine_info=machine_info or {},
            polymer_info=polymer_info or {},
            mold_info=mold_info or {},
        )
    except ValueError as exc:
        raise BizException(ERROR_REQUIRED_FIELD, str(exc)) from exc


# --- 落库 helper，DB 操作 ---
@dataclass(frozen=True)
class _RoundSuggestion:
    """**本轮建议内容**（落库与载荷同源的一份）。

    三件同源的东西打包在一起：建议条目（落库的**扁平**列表）、来源类型、
    落选说明。

    Attributes:
        items: 建议条目（业务字段名 → 目标值等），落库存这一份。
        source_type: 来源类型（引擎 subtype 或「调机策略」）。
        decision_notes: 落选说明（场景码 ⇒ 原因）—— 决策的另一半。
    """

    items: List[Dict[str, Any]]
    source_type: str
    decision_notes: List[str]


def _record_tuning_round(
    parent_param: ProcessParameter,
    changed_fields: Dict[str, Any],
    defect_feedbacks: List[Dict[str, Any]],
    observations: List[Dict[str, Any]],
    tuning_result: Optional[str],
    suggestion: _RoundSuggestion,
) -> Recommendation:
    """记录这一轮调机：明确 base parameter，把反馈写入它的 TuningRecord，并挂上算法推荐。

    Args:
        parent_param: 当前活动轮，本轮三个动作都落在它身上。
        changed_fields: 用户手改且与库中原值确实不同的字段。
        defect_feedbacks: 本轮缺陷反馈，业务原样。
        observations: 本轮实测观察，业务原样。
        tuning_result: 本轮试模评价。
        suggestion: 本轮建议内容（条目 / 来源类型 / 落选说明，见 :class:`_RoundSuggestion`）。

    Returns:
        Recommendation: 挂在本轮上的算法推荐。

    三个动作互不阻断 —— 「用户没改字段」是最常见路径，任一段提前退出都会把
        整轮反馈与推荐丢掉。
    """
    # ---- parameter：确定成「这一轮实际在用的值」----
    # parent_param 指的是【本次提交反馈的那一轮】也就是第 N 轮，不是「上一轮已完成的轮次」
    # 这一段**不 return**：tuning_record 的写入与「参数改没改」无关。
    if changed_fields:
        if is_round_sealed(parent_param):
            _logger.warning(
                "[optimize/infer] 父轮已封存，跳过参数写回: parameter_id=%s",
                parent_param.id,
            )
        else:
            for key, value in changed_fields.items():
                setattr(parent_param, key, value)
            parent_param.save(update_fields=[*changed_fields.keys(), "updated_at"])

    # ---- tuning_record：反馈落到它上面，创建或更新 ----
    record = (
        TuningRecord.objects
        .filter(process_parameter=parent_param)
        .order_by("-created_at")
        .first()
    )
    if record is None:
        # 补建记录，previous_parameter 取父节点**派生时**的快照，即 diff 的 OLD 侧。
        base_record = None
        if parent_param.parent_param_id:
            base_record = (
                TuningRecord.objects
                .filter(process_parameter_id=parent_param.parent_param_id)
                .order_by("-created_at")
                .first()
            )
        _logger.warning(
            "[optimize] 父参数缺少 TuningRecord，补建: parameter_id=%s（业务层应保证 1:1）",
            parent_param.id,
        )
        record = TuningRecord(
            process_parameter=parent_param,
            defect_feedbacks=[],
            result="pending",
            previous_parameter=(base_record.previous_parameter if base_record else None),
        )

    # 丢弃合格态的缺陷信息，合格态产品无缺陷。
    # 必须**显式置空**，不能靠 `if defect_feedbacks:` 守卫跳过：
    #    守卫会让空数组不写入，于是「先填过缺陷、后改判合格」时历史缺陷会残留。
    if is_qualified_result(tuning_result):
        record.defect_feedbacks = []
    elif defect_feedbacks:
        record.defect_feedbacks = defect_feedbacks

    # 分开处理实测观察与缺陷，合格态**保留**实测观察
    # 合格与否与实测值无关，充填缺口等派生量在合格态同样有意义
    record.observations = observations

    # 查映射表 tuning.TUNING_RESULT_MAP，唯一真相源
    # 未命中（如 null）⇒ 保持原值不动，避免误写
    mapped_result = TUNING_RESULT_MAP.get(tuning_result) if tuning_result else None
    if mapped_result:
        record.result = mapped_result

    # 规范化训练样本，含变更、本轮缺陷与上下文，变更取两快照差异
    # record 若是新建的，其 process_parameter 会重新读库
    #    ⇒ 拿到的是本轮最新值
    record.adjustments = build_adjustments(record)

    record.save()

    # ---- recommendation：针对本 parameter 的算法推荐，照它调就是下一轮参数 ----
    return Recommendation.objects.create(
        process_parameter=parent_param,
        source_type=suggestion.source_type,
        recommendations=suggestion.items,
        decision_notes=suggestion.decision_notes,
        is_adopted=True,
    )


def _load_adopted_params(parent_param: ProcessParameter) -> Tuple[str, ...]:
    """取上一轮**实际落地**的参数（业务字段名）—— 退阶的事实来源。

    上一轮 = ``parent_param`` 的父轮（被建议的那一轮）⇒ 它的建议记录里
    裁决状态为 ``adopted`` 的那些，就是实际调过、可以被本轮检验的量。

    **取不到就返回空** —— 纯推理入口没有上一轮，历史记录里也可能
    没有裁决状态字段 ⇒ 本轮不做退阶（行为与「不接第2层」一致）。
    """
    advised_param_id = parent_param.parent_param_id
    if not advised_param_id:
        return ()
    recommendation = (
        Recommendation.objects
        .filter(process_parameter_id=advised_param_id)
        .order_by("-created_at")
        .first()
    )
    if recommendation is None:
        return ()
    names: List[str] = []
    for item in recommendation.recommendations or ():
        if not isinstance(item, Mapping):
            continue
        if item.get('decision_status') != 'adopted':
            continue
        name = item.get('param')
        if name and name not in names:
            names.append(str(name))
    return tuple(names)


def _load_adjustment_history(
    parent_param: ProcessParameter,
    feedback: Optional[Dict[str, Any]],
) -> AdjustmentHistory:
    """取上一轮三件套（= **本次提交反馈的那一轮**，第 N 轮）。

    | 件 | 事实来源 |
    |---|---|
    | 现象 | 本轮反馈的缺陷**第一条**（算法形态：缺陷码已规范化） |
    | 动作 | 该轮相对父轮派生时的变更（参数名 → before/after/direction） |
    | 实际落地的参数 | 父轮建议里裁决状态为 ``adopted`` 的那些 |

    Args:
        parent_param: 调机树的当前节点（第 N 轮）。
        feedback: **算法形态**的本轮反馈（上一轮现象的来源）。

    Returns:
        AdjustmentHistory: 上一轮三件套。取不到的部分留空 ⇒ 字段取值表里
            对应的键**根本不存在** ⇒ 条件引用不到 ⇒ 不命中。
    """
    source = feedback or {}
    defect = None
    # 合格态无缺陷（落库口径：合格态清空 defect_feedbacks）⇒ 现象也取不到
    if not is_qualified_result(source.get('tuning_result')):
        for item in source.get('defects') or ():
            if isinstance(item, Mapping) and item.get('keyword_name'):
                defect = item
                break
    return AdjustmentHistory(
        advised_params=_load_adopted_params(parent_param),
        defect=defect,
        action=build_last_action(parent_param),
    )


def _settle_recommendation_adoption(
    parent_param: ProcessParameter,
    tuning_result: Optional[str],
) -> None:
    """结算**父轮**的建议采纳状态（用本轮 feedback 完成反馈标记）。

    判定对象 = **parent_param 的父轮**（被建议的那一轮）：
    建那一轮时给出的建议，决定了本轮参数长什么样 ⇒ 本轮 feedback 反映的就是它的成败。

    Args:
        parent_param: 当前活动轮（其父轮才是被建议的那一轮）。
        tuning_result: 本轮试模评价。

    锚点语义：Recommendation 挂在**被建议的参数**上 ⇒
    「P_N 是否被采纳」= 查 P_N 自己的 Recommendation；
    反过来，要更新「P_{N-1} 给出的建议」的采纳状态，就得查 parent_param 的父轮。

    只在 ineffective 时置 False：本轮变差 ⇒ 那条建议没被采纳。
    """
    if tuning_result != "ineffective":
        return

    advised_param_id = parent_param.parent_param_id
    if not advised_param_id:
        return

    recommendation = (
        Recommendation.objects
        .filter(process_parameter_id=advised_param_id)
        .order_by("-created_at")
        .first()
    )
    if recommendation is None:
        return

    if recommendation.is_adopted:
        recommendation.is_adopted = False
        recommendation.save(update_fields=["is_adopted", "updated_at"])


def _create_new_round(
    condition: ProcessCondition,
    parent_param: ProcessParameter,
    parameters_dict: Dict[str, Any],
) -> ProcessParameter:
    """创建新轮次：ProcessParameter + 它自己的 TuningRecord（业务上两者 1:1，同批建）。

    Args:
        condition: 所属工艺条件。
        parent_param: 父轮参数。
        parameters_dict: 本轮参数值，须已是收口后的自洽参数集。

    Returns:
        ProcessParameter: 新轮次的 ProcessParameter，其 TuningRecord 同批建好。

    收口在算法内核统一做（那里同时产出落库值与响应值 ⇒ 两者同源），此处不重复收口。
    """
    writable = {
        k: v for k, v in parameters_dict.items()
        if k not in NON_SNAPSHOT_FIELDS
    }
    # 继承父记录的租户归属，同 condition 内必一致
    writable["company_id"] = parent_param.company_id
    writable["organization_id"] = parent_param.organization_id

    new_param = ProcessParameter.objects.create(
        process_condition=condition,
        parent_param=parent_param,
        param_source="system_inferred",
        **writable,
    )

    TuningRecord.objects.create(
        process_parameter=new_param,
        defect_feedbacks=[],
        observations=[],
        result="pending",
        previous_parameter=snapshot_parameter(parent_param),
    )

    return new_param


def optimize_from_condition(
    condition_id: int,
    parent_seq_idx: int,
    parameter: Optional[Dict[str, Any]] = None,
    feedback: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """工艺优化主入口（基于已有 condition 开启调优轮次）。

    Args:
        condition_id: 工艺条件 ID（必填）。
        parent_seq_idx: 基准业务编号（必填）。
        parameter: 手动修改覆盖（可选），flat 字段需先由前端 parameterToFlat 翻译；
            None 表示从 ORM 反查 parent_param 作 baseline。
        feedback: 反馈信息（嵌套 dict，可选）。

    Returns:
        Dict[str, Any]: {"parameter": {...}, "suggestion": {"source_type",
            "recommendation_id", "groups"}}。

    Raises:
        BizException: 入参缺失、三维上下文不满足、或本轮无可用推荐。
    """
    feedback = feedback or {}
    # ---------- Step 0：转换接口反馈为算法入参，并做契约校验 ----------
    algorithm_feedback = _to_algorithm_feedback(feedback)

    # ---------- Step 1：装配推理上下文，只读 DB 不落库 ----------
    ctx = _resolve_infer_context(
        condition_id=condition_id,
        parent_seq_idx=parent_seq_idx,
        submitted_parameter=parameter,
    )
    condition_orm = ctx["condition"]
    parent_param_orm = ctx["parent_param"]
    baseline = ctx["baseline"]
    machine_info = ctx["machine_info"]
    polymer_info = ctx["polymer_info"]
    mold_info = ctx["mold_info"]

    # ---------- Step 2：纯推理，与 DB 无关 ----------
    new_parameter_dict, suggestion_payload, algorithm_recommendations = _infer_kernel(
        machine_info=machine_info,
        mold_info=mold_info,
        polymer_info=polymer_info,
        baseline=baseline,
        feedback=algorithm_feedback,
        interface_tag=f"infer(condition_id={condition_id}, parent_seq_idx={parent_seq_idx})",
        # 取本轮可见的规则库，租户隔离在 service 层完成
        libraries=_resolve_visible_libraries(condition_orm.company_id),
        # 上一轮三件套（现象 / 动作 / 实际落地的参数）—— 历史轴的原料；
        # 纯推理入口没有上一轮 ⇒ 传空
        adjustment_history=_load_adjustment_history(parent_param_orm, algorithm_feedback),
    )

    # ---------- Step 3：原子事务落库 ----------
    with db_transaction.atomic():
        # 取本轮试模评价，取自接口反馈原文，转换接头对它只做透传
        tuning_result = feedback.get("tuning_result")

        # 3.1 结算父轮的建议采纳状态，用本轮 feedback 完成反馈标记
        _settle_recommendation_adoption(
            parent_param=parent_param_orm,
            tuning_result=tuning_result,
        )

        # 3.2 记录这一轮，同步参数、写入用户反馈 TuningRecord、挂上算法推荐 Recommendation
        recommendation = _record_tuning_round(
            parent_param=parent_param_orm,
            changed_fields=ctx["user_changed_fields"],
            # 落库留痕用**业务原样**缺陷，保留 3D 坐标等业务字段，不用算法那份投影
            defect_feedbacks=feedback.get("defects") or [],
            # 实测观察同样落业务原样，转换头对 observations 不做投影
            observations=feedback.get("observations") or [],
            tuning_result=tuning_result,
            suggestion=_RoundSuggestion(
                items=algorithm_recommendations,
                source_type=suggestion_payload.get("source_type") or "fuzzy",
                decision_notes=list(suggestion_payload.get("decision_notes") or []),
            ),
        )

        # 3.3 创建下一轮，ProcessParameter 与它自己的 TuningRecord 天然 1:1
        new_param = _create_new_round(
            condition=condition_orm,
            parent_param=parent_param_orm,
            parameters_dict=new_parameter_dict,
        )

    # ---------- Step 4：组装响应 ----------
    return {
        "parameter": new_param.to_dict(),
        "suggestion": {
            **suggestion_payload,
            "recommendation_id": recommendation.id,
        },
    }


def optimize_from_provided(
    parameter: Dict[str, Any],
    feedback: Dict[str, Any],
    mold_info: Dict[str, Any],
    machine_info: Dict[str, Any],
    polymer_info: Dict[str, Any],
) -> Dict[str, Any]:
    """纯推理入口 —— 不查 DB、不落库（第三方集成 / 前端试算 / 单元测试用）。

    Args:
        parameter: 参数字典，作为本轮推理的 baseline。
        feedback: 反馈信息。
        mold_info: 模具上下文，由调用方直传。
        machine_info: 设备上下文，由调用方直传。
        polymer_info: 材料上下文，由调用方直传。

    Returns:
        Dict[str, Any]: 与 optimize_from_condition 同结构，但无 recommendation_id、
            parameter 里无 id / seq_idx（未落库）。

    与主入口的差异：不传 condition_id / parent_seq_idx，不反查父轮、不落库。
    """
    feedback = feedback or {}
    # ---------- Step 0：转换接口反馈为算法入参，与 optimize_from_condition() 同一套转换与校验 ----------
    algorithm_feedback = _to_algorithm_feedback(feedback)
    # 调 _infer_kernel 纯推理，与 optimize_from_condition() 走同一函数
    # 第 3 个返回值 algorithm_recommendations 无需落库，FromProvided 是纯推理
    new_parameter_dict, suggestion_payload, _ = _infer_kernel(
        machine_info=machine_info or {},
        polymer_info=polymer_info or {},
        mold_info=mold_info or {},
        baseline=parameter,
        feedback=algorithm_feedback,
        interface_tag="infer_from_provided",
        # **无租户上下文**，第三方集成 / 算法试算 / 烟测都属此类
        #    ⇒ 只取系统公共库，租户私库不外泄
        libraries=_resolve_visible_libraries(None),
        # 纯推理入口无上一轮 ⇒ 历史轴三件套为空
        adjustment_history=AdjustmentHistory(),
    )

    return {
        "parameter": new_parameter_dict,       # 未落库，所以无 id / seq_idx
        "suggestion": suggestion_payload,      # 未落库，所以无 recommendation_id
    }

# --- 纯算法内核 —— 私有方法，入口共用 ---
def _infer_kernel(
    *,
    machine_info: Dict[str, Any],
    polymer_info: Dict[str, Any],
    mold_info: Dict[str, Any],
    baseline: Dict[str, Any],
    feedback: Dict[str, Any],
    interface_tag: str,
    libraries: Optional[List[LibraryRecord]] = None,
    adjustment_history: Optional[AdjustmentHistory] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]:
    """推理一轮调优，算出应用推荐后的参数、建议分组和推荐明细。

    Args:
        machine_info: 设备上下文（按 ``OPTIMIZE_MACHINE_INFO_FIELDS`` 契约提取）。
        polymer_info: 材料上下文（按 ``OPTIMIZE_POLYMER_INFO_FIELDS`` 契约提取）。
        mold_info: 模具上下文（按 ``OPTIMIZE_MOLD_INFO_FIELDS`` 契约提取）。
        baseline: 调优基线参数，扁平字段名对应数值。
        feedback: 缺陷反馈。接口形态转算法形态见 :func:`_to_algorithm_feedback`。
        interface_tag: 日志前缀。
        libraries: 本轮可见的规则库档案。
        adjustment_history: 上一轮三件套（现象 / 动作 / 实际落地的参数）——
            历史轴的原料（缺 ⇒ 字段取值表里对应键不存在 ⇒ 条件引用不到）。

    Returns:
        Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]: 应用推荐后的参数、
            建议分组载荷、推荐明细列表。

    Raises:
        BizException: 三维上下文缺失、当前设定值超机台可设定上限、算法无可用推荐、
            本轮无任何参数变化、产出位置类超出行程。
    """
    # ---------- 预处理层：入参校验 + 缺陷选取 ----------
    # 校验设备、材料、模具的必填字段，缺失则不进行推理
    _validate_optimize_inputs(machine_info, polymer_info, mold_info)

    # 校验缺陷位置，取出与该缺陷不匹配的位置值，只诊断不拦截
    position_issues = check_position_feedback(
        (feedback or {}).get('defects') or [], baseline)

    # 选取缺陷，按调机阶段从入参里挑出本轮要处理的那一条（预处理层只做一次，L1 / L2 共用）
    feedback = select_defect(feedback)
    if position_issues:
        feedback['defect_selection']['position_issues'] = position_issues
    _logger.info(
        '[optimize] %s 缺陷选取: %s',
        interface_tag, feedback.get('defect_selection'),
    )
    # 校验基线越限：当前设定值超出允许区间则直接拒（位置参数同样是设定值，不分类）
    guard_parameter_limits(
        parameters=baseline,
        limits=build_limits(machine_info),
        scope='optimize',
        interface_tag=interface_tag,
    )

    # 装配保压时间计划（补保压时的目标值来源）：保压没开时各段保压时间都是 0
    # ⇒ 没有「现值 + 增量」可言 ⇒ 目标值只能重新推理。原料取 optimize 自己的
    # 三维上下文（键 = ORM 属性名），算式与初始化同一份 ⇒ 与初始化开着保压同值。
    holding_plan = build_holding_plan(
        mold_info=mold_info,
        polymer_info=polymer_info,
        hold_stg=baseline.get("hold_stg"),
    )

    # ---------- 第1层：产出平级建议 ----------
    # 组装算法入参，把三维上下文与基线参数装成引擎接口需要的结构
    # **无条件调用**，不在本层预判该不该调 —— 该不该由引擎自己的
    #    `is_available(context)` 判定，无缺陷时缺陷驱动引擎不产出推荐
    algorithm_context = _compose_algorithm_context(
        machine_info=machine_info,
        polymer_info=polymer_info,
        mold_info=mold_info,
        parameter=baseline,
        feedback=feedback,
        libraries=libraries,
    )
    algorithm_result = _call_algorithms(algorithm_context)
    raw_recommendations = algorithm_result.get("recommendations", []) or []
    algorithm_sources = algorithm_result.get("algorithm_sources", {}) or {}

    # 标记引擎零产出，不在此拒绝，改由第2层调机策略裁决
    # **零产出 ≠ 合格态** —— 零产出只说明缺陷驱动引擎没有可用输入
    #    （无缺陷 / 规则库无匹配 / 引擎不适用），合格与否只看 `feedback.tuning_result`
    engine_silent = not raw_recommendations
    if engine_silent:
        _logger.warning(
            "[optimize] %s 引擎零产出，交由调机策略裁决 (algorithm_sources=%s)",
            interface_tag, algorithm_sources,
        )

    # 补中文参数标签与业务文案，落库与展示共用这一份
    algorithm_recommendations = _annotate_recommendations(raw_recommendations)

    # ---------- 第2层：裁决调整方案 ----------
    # 裁决调整方案，按调机场景把平级建议收敛成可落地的一份，定下调哪几个、谁让位、谁暂缓
    # 裁决输入上下文 = 原料载体（零 ORM）：历史轴来自上一轮三件套，
    # 现状轴来自当前参数现值 / 机台能力 / 模具上下文
    ctx = AdjustmentContext(
        feedback=feedback,
        mold_info=mold_info,
        machine_info=machine_info,
        current_params=baseline,
        holding_plan=holding_plan,
        history=adjustment_history or AdjustmentHistory(),
    )
    scheme = build_adjustment_scheme(algorithm_recommendations, ctx)
    # 回填裁决状态到建议条目
    apply_decision_status(algorithm_recommendations, scheme.selection)
    # 判失败，引擎零产出且策略零保留项时没有任何可落地调整
    # **只在引擎零产出时判** —— 引擎有产出但全被让位时落到第3层的
    #    「零落地」守卫，报「本轮调整无法落地」，能看出让位原因
    if engine_silent and not scheme.kept:
        _logger.warning(
            '[optimize] %s fail-fast: 调机策略无保留项 (scenario=%s, sources=%s)',
            interface_tag, scheme.scenario_code, algorithm_sources,
        )
        raise BizException(
            ERROR_OPERATION_FAILED,
            "推荐算法暂不可用，请稍后重试或联系管理员",
        )
        
    # ---------- 第3层：应用调整方案，写入参数并保证锚点传导自洽 ----------
    # 把第2层裁决出的方案写进参数，并按物理联动把连带量算出来
    # **不在上层预取重量** —— 充填量比例口径要哪两个重量是第3层自己的事
    adjusted_params = build_adjusted_params(
        baseline, scheme, previous=baseline,
        feedback=feedback, mold_info=mold_info,
        polymer_info=polymer_info,
        holding_plan=holding_plan,
    )
    if adjusted_params.touched:
        _logger.info('infer adjusted params: %s', adjusted_params.summary())

    # 保压组的目标值口径：第3层按 holding_enable 口径解算 ⇒ 目标是**重新推理**的
    # 保压基线（保压根没有现值 ⇒「现值 + 增量」无从谈起）
    # ⇒ 引擎给的建议值没参与落地 ⇒ 这批字段在展示层以落地值为准、归因改用场景理由
    # **只取真正落地了的段** —— 计划算出来但本轮没写进去的不算
    holding_landed = {
        name for name in (resolve_holding_enable(holding_plan) or {})
        if name in adjusted_params.landed
    }

    # 料筒温度组口径：保留项是**整体料筒温度**（表外字段），落地的是**展开后的各段**
    # ⇒ 这几段不在方案保留集里 ⇒ 一并补成建议条目，否则「落地了但建议区看不见」
    brl_segments = resolve_brl_temp_segments(baseline)
    brl_landed = {
        name for name in adjusted_params.landed
        if name in brl_segments
    }

    # 检查落地情况，一个值都没变说明白跑了一轮，中止
    if adjusted_params.landing_blocked:
        detail = _zero_landing_detail(adjusted_params, baseline, scheme, polymer_info)
        _logger.warning(
            '[optimize] %s 零落地（保留项=%s，但无任何参数变化）: %s',
            interface_tag, list(adjusted_params.landing_blocked), detail,
        )
        raise BizException(
            ERROR_OPERATION_FAILED,
            '本轮调整无法落地（%s）' % detail,
        )

    # ---------- 第4层：参数合理性（规范化 → 判定 → 处置） ----------
    # 规范化：统一 2 位小数（机台设定支持小数 ⇒ 不分档、不取整）
    # 规范化**只规第 3 位及以后的小数**（63.756 → 63.76）⇒ 不改物理量，
    # 第3层的目标值与最终落库值一致 ⇒ 落库 / 响应 / 校验判据共用这一份值
    new_parameter_dict = quantize_params(adjusted_params.values)

    # 场景自带候选：L1 没出声，但本轮确实改了它 ⇒ 补成建议条目
    # 「建议」= 本轮实际发生的调整 ⇒ 载荷与落库同源，补一次两处都有
    algorithm_recommendations = _append_scenario_recommendations(
        algorithm_recommendations,
        scheme,
        baseline,
        new_parameter_dict,
        extra_params=holding_landed | brl_landed,
    )

    # 判定：参数合理性（第4层模块只识别不改值）
    check_report = judge_param_validity(
        new_parameter_dict,
        limits=resolve_range_limits(machine_info),
        machine_limits=to_upper_limits(build_limits(machine_info)),
    )
    if not check_report.ok:
        _logger.info('infer check report: %s', check_report.summary())

    # 处置：参数超出机台对它设定的可设定上限 ⇒ 机台设不进去 ⇒ 拒绝本轮
    # **判定在第4层模块、处置在编排层**（分层异常管理与守卫归属判据）
    if check_report.over_limit_violations:
        message = format_unfit_param_message(check_report.over_limit_violations)
        _logger.warning(
            '[optimize] %s 参数超出机台可设定上限，拒绝处理: %s ｜ %s',
            interface_tag,
            [item.to_trace() for item in check_report.over_limit_violations],
            message,
        )
        raise BizException(ERROR_PROCESS_UNFIT_PARAM, message)

    # ---------- 出口：载荷组装与返回 ----------
    # 组装建议分组，按分类归拢后交给前端
    suggestion_payload = _build_suggestion_payload(
        algorithm_recommendations=algorithm_recommendations,
        algorithm_sources=algorithm_sources,
        baseline=baseline,
        applied_values=new_parameter_dict,
        decision_notes=scheme.decision_notes,
        recomputed_params=holding_landed,
        attribution=(scheme.attribution.to_dict() if scheme.attribution else None),
    )
    return new_parameter_dict, suggestion_payload, algorithm_recommendations


