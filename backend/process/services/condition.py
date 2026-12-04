"""
工艺条件服务（condition service）

业务核心实体：ProcessCondition（工艺条件）
附属子资源：ProcessParameter（工艺参数 / 调机轮次）

应用场景（按 view_type 区分）：
- view_type='parameter'    工艺参数视图：每条只取最新 parameter
- view_type='optimization' 工艺优化视图：每条取所有 parameters_count + 调机历史
- view_type='all'          完整视图（detail / list 都返回所有字段）

设计原则：
- condition 是核心实体，所有 CRUD 都通过 condition
- parameter 是子资源，必须依附 condition
- 业务上 condition 一旦创建不轻易变更，变更 = 新建 condition
- condition 内容允许重复（同样 mold+polymer+machine 可有多个 condition，标识不同试模事件）
"""
import logging
from datetime import datetime, date, time
from typing import Dict, Optional, List, Tuple

from django.db import transaction
from django.db.models import Q, Count

from extensions.exceptions import (
    BizException, ERROR_DATA_NOT_FOUND, ERROR_ILLEGAL_ARGUMENT,
    ERROR_REQUIRED_FIELD, ERROR_ACCESS_DENIED,
)
from process.exceptions import (
    ERROR_PROCESS_ARCHIVE_VERSION_READONLY, ERROR_PROCESS_PARAMETER_NOT_FOUND,
)
from process.models import (
    ProcessCondition, ProcessParameter, TuningRecord, Recommendation,
)
from masterdata.models import Mold, InjectionMoldingMachine, Polymer
from utils.validation import validate_pk, validate_id_list
from utils.db import build_filters, parse_ordering, paginate_queryset, scope_by_tenant
from utils.objects import safe_get
from utils.code_generator import generate_unique_code
from process.services.tuning import (
    tuning_result_from_record, is_record_sealed, snapshot_parameter,
)
from process.services.parameter_optimize import build_recommendation_suggestion

_logger = logging.getLogger(__name__)


# ============================================================================
# 业务身份锁：condition 哪些字段禁止通过 PUT 修改
# ============================================================================
# 业务划分:
# - 业务身份锁:  origin_type (manual_creation / ai_recommendation / ...) / condition_no
#   改则 == 重写业务身份, 违反历史引用与 单一真相原则
# - 后端快照锁:  process_context_snapshot (创建时锁定)
#   改则覆盖后端入账时的不可变审计数据
# - 主关联锁:    mold_id / shot_index / injection_machine_id / injection_index / polymer_id
#   改则违反"同一三联 (mold+machine+polymer) 应对应不同 condition" 的业务约束
#     如需调整主关联, 应新建 condition 而非修改
#
# 允许修改的业务字段:
# - status           状态流转 (draft / active / archived)
# - process_context  前端可控覆盖输入 (后端不自动改, 仅前端可补)
#
# 注: 锁定字段被传入时**静默忽略**（不抛错），原值保持不变。
CONDITION_LOCKED_FIELDS = frozenset({
    # 系统生成
    "condition_no",
    # 业务身份
    "origin_type",
    # 后端快照
    "process_context_snapshot",
    # 主关联
    "mold_id",
    "injection_machine_id",
    "polymer_id",
    "shot_index",
    "injection_index",
})

# ============================================================================
# 模块级工具：frontend 字段转换
# （合并自 parameter_transformer.py）
# ============================================================================

def _frontend_to_condition_dict(setting_process: dict) -> dict:
    """前端嵌套结构 setting_process → DB 扁平字段。

    Args:
        setting_process: 前端嵌套结构

    Returns:
        dict: 扁平化的字段字典，可直接用于创建/更新工艺参数
    """
    flat = {}

    # --- 注射参数 ---
    injection = setting_process.get("injection", {})
    table_data = injection.get("table_data", [])
    if len(table_data) >= 3:
        flat["inj_pres_1"] = table_data[0]["sections"][0]
        flat["inj_pres_2"] = table_data[0]["sections"][1]
        flat["inj_pres_3"] = table_data[0]["sections"][2]
        flat["inj_pres_4"] = table_data[0]["sections"][3]
        flat["inj_pres_5"] = table_data[0]["sections"][4]
        flat["inj_pres_6"] = table_data[0]["sections"][5]
        flat["inj_spd_1"] = table_data[1]["sections"][0]
        flat["inj_spd_2"] = table_data[1]["sections"][1]
        flat["inj_spd_3"] = table_data[1]["sections"][2]
        flat["inj_spd_4"] = table_data[1]["sections"][3]
        flat["inj_spd_5"] = table_data[1]["sections"][4]
        flat["inj_spd_6"] = table_data[1]["sections"][5]
        flat["inj_pos_1"] = table_data[2]["sections"][0]
        flat["inj_pos_2"] = table_data[2]["sections"][1]
        flat["inj_pos_3"] = table_data[2]["sections"][2]
        flat["inj_pos_4"] = table_data[2]["sections"][3]
        flat["inj_pos_5"] = table_data[2]["sections"][4]
        flat["inj_pos_6"] = table_data[2]["sections"][5]
    flat["inj_t"] = injection.get("injection_time")
    flat["inj_dly_t"] = injection.get("delay_time")
    flat["cool_t"] = injection.get("cooling_time")

    # --- VP 切换 ---
    vp_switch = setting_process.get("vp_switch", {})
    flat["vps_mode"] = vp_switch.get("mode")
    flat["vps_pos"] = vp_switch.get("position")
    flat["vps_t"] = vp_switch.get("time")
    flat["vps_pres"] = vp_switch.get("pressure")
    flat["vps_spd"] = vp_switch.get("velocity")

    # --- 保压参数 ---
    holding = setting_process.get("holding", {})
    table_data = holding.get("table_data", [])
    if len(table_data) >= 3:
        flat["hold_pres_1"] = table_data[0]["sections"][0]
        flat["hold_pres_2"] = table_data[0]["sections"][1]
        flat["hold_pres_3"] = table_data[0]["sections"][2]
        flat["hold_pres_4"] = table_data[0]["sections"][3]
        flat["hold_pres_5"] = table_data[0]["sections"][4]
        flat["hold_spd_1"] = table_data[1]["sections"][0]
        flat["hold_spd_2"] = table_data[1]["sections"][1]
        flat["hold_spd_3"] = table_data[1]["sections"][2]
        flat["hold_spd_4"] = table_data[1]["sections"][3]
        flat["hold_spd_5"] = table_data[1]["sections"][4]
        flat["hold_t_1"] = table_data[2]["sections"][0]
        flat["hold_t_2"] = table_data[2]["sections"][1]
        flat["hold_t_3"] = table_data[2]["sections"][2]
        flat["hold_t_4"] = table_data[2]["sections"][3]
        flat["hold_t_5"] = table_data[2]["sections"][4]

    # --- 熔胶参数 ---
    metering = setting_process.get("metering", {})
    table_data = metering.get("table_data", [])
    if len(table_data) >= 4:
        flat["met_pres_1"] = table_data[0]["sections"][0]
        flat["met_pres_2"] = table_data[0]["sections"][1]
        flat["met_pres_3"] = table_data[0]["sections"][2]
        flat["met_pres_4"] = table_data[0]["sections"][3]
        flat["met_rot_spd_1"] = table_data[1]["sections"][0]
        flat["met_rot_spd_2"] = table_data[1]["sections"][1]
        flat["met_rot_spd_3"] = table_data[1]["sections"][2]
        flat["met_rot_spd_4"] = table_data[1]["sections"][3]
        flat["met_back_pres_1"] = table_data[2]["sections"][0]
        flat["met_back_pres_2"] = table_data[2]["sections"][1]
        flat["met_back_pres_3"] = table_data[2]["sections"][2]
        flat["met_back_pres_4"] = table_data[2]["sections"][3]
        flat["met_pos_1"] = table_data[3]["sections"][0]
        flat["met_pos_2"] = table_data[3]["sections"][1]
        flat["met_pos_3"] = table_data[3]["sections"][2]
        flat["met_pos_4"] = table_data[3]["sections"][3]
    decompress_table = metering.get("decompress_table_data", [])
    if len(decompress_table) >= 2:
        flat["pre_met_decomp_pres"] = decompress_table[0].get("pressure")
        flat["pre_met_decomp_spd"] = decompress_table[0].get("velocity")
        flat["pre_met_decomp_t"] = decompress_table[0].get("time")
        flat["pre_met_decomp_dist"] = decompress_table[0].get("distance")
        flat["pst_met_decomp_pres"] = decompress_table[1].get("pressure")
        flat["pst_met_decomp_spd"] = decompress_table[1].get("velocity")
        flat["pst_met_decomp_t"] = decompress_table[1].get("time")
        flat["pst_met_decomp_dist"] = decompress_table[1].get("distance")
    flat["met_lim_t"] = metering.get("delay_time")
    flat["met_end_pos"] = metering.get("ending_position")

    # --- 料筒温度 ---
    barrel_temp = setting_process.get("barrel_temperature", {})
    table_data = barrel_temp.get("table_data", [])
    if len(table_data) >= 1:
        sections = table_data[0]["sections"]
        if len(sections) >= 10:
            flat["noz_temp"] = sections[0]
            flat["brl_temp_1"] = sections[1]
            flat["brl_temp_2"] = sections[2]
            flat["brl_temp_3"] = sections[3]
            flat["brl_temp_4"] = sections[4]
            flat["brl_temp_5"] = sections[5]
            flat["brl_temp_6"] = sections[6]
            flat["brl_temp_7"] = sections[7]
            flat["brl_temp_8"] = sections[8]
            flat["brl_temp_9"] = sections[9]

    return flat


def _condition_to_frontend_payload(parameter, injection_unit=None) -> dict:
    """DB 扁平字段 → 前端嵌套结构 setting_process。

    Args:
        parameter: ProcessParameter 模型实例
        injection_unit: 注射单元（用于获取单位系统）

    Returns:
        dict: 前端嵌套结构的 setting_process
    """
    # 获取单位系统
    if injection_unit:
        pressure_unit = injection_unit.pressure_unit or "MPa"
        speed_unit = injection_unit.speed_unit or "mm/s"
        screw_rotation_unit = injection_unit.screw_rotation_unit or "rpm"
        back_pressure_unit = injection_unit.back_pressure_unit or "MPa"
        temperature_unit = injection_unit.temperature_unit or "℃"
    else:
        pressure_unit = "MPa"
        speed_unit = "mm/s"
        screw_rotation_unit = "rpm"
        back_pressure_unit = "MPa"
        temperature_unit = "℃"

    return {
        "injection": {
            "stage": parameter.inj_stg or 1,
            "max_stage": 6,
            "table_data": [
                {
                    "label": "压力",
                    "unit": pressure_unit,
                    "sections": [
                        parameter.inj_pres_1, parameter.inj_pres_2,
                        parameter.inj_pres_3, parameter.inj_pres_4,
                        parameter.inj_pres_5, parameter.inj_pres_6,
                    ],
                },
                {
                    "label": "速度",
                    "unit": speed_unit,
                    "sections": [
                        parameter.inj_spd_1, parameter.inj_spd_2,
                        parameter.inj_spd_3, parameter.inj_spd_4,
                        parameter.inj_spd_5, parameter.inj_spd_6,
                    ],
                },
                {
                    "label": "位置",
                    "unit": "mm",
                    "sections": [
                        parameter.inj_pos_1, parameter.inj_pos_2,
                        parameter.inj_pos_3, parameter.inj_pos_4,
                        parameter.inj_pos_5, parameter.inj_pos_6,
                    ],
                },
            ],
            "injection_time": parameter.inj_t,
            "delay_time": parameter.inj_dly_t,
            "cooling_time": parameter.cool_t,
        },
        "vp_switch": {
            "mode": parameter.vps_mode or 0,
            "position": parameter.vps_pos,
            "time": parameter.vps_t,
            "pressure": parameter.vps_pres,
            "velocity": parameter.vps_spd,
        },
        "holding": {
            "stage": parameter.hold_stg or 1,
            "max_stage": 5,
            "table_data": [
                {
                    "label": "压力",
                    "unit": pressure_unit,
                    "sections": [
                        parameter.hold_pres_1, parameter.hold_pres_2,
                        parameter.hold_pres_3, parameter.hold_pres_4,
                        parameter.hold_pres_5,
                    ],
                },
                {
                    "label": "速度",
                    "unit": speed_unit,
                    "sections": [
                        parameter.hold_spd_1, parameter.hold_spd_2,
                        parameter.hold_spd_3, parameter.hold_spd_4,
                        parameter.hold_spd_5,
                    ],
                },
                {
                    "label": "时间",
                    "unit": "s",
                    "sections": [
                        parameter.hold_t_1, parameter.hold_t_2,
                        parameter.hold_t_3, parameter.hold_t_4,
                        parameter.hold_t_5,
                    ],
                },
            ],
        },
        "metering": {
            "stage": parameter.met_stg or 1,
            "max_stage": 4,
            "table_data": [
                {
                    "label": "压力",
                    "unit": pressure_unit,
                    "sections": [
                        parameter.met_pres_1, parameter.met_pres_2,
                        parameter.met_pres_3, parameter.met_pres_4,
                    ],
                },
                {
                    "label": "螺杆转速",
                    "unit": screw_rotation_unit,
                    "sections": [
                        parameter.met_rot_spd_1, parameter.met_rot_spd_2,
                        parameter.met_rot_spd_3, parameter.met_rot_spd_4,
                    ],
                },
                {
                    "label": "背压",
                    "unit": back_pressure_unit,
                    "sections": [
                        parameter.met_back_pres_1, parameter.met_back_pres_2,
                        parameter.met_back_pres_3, parameter.met_back_pres_4,
                    ],
                },
                {
                    "label": "位置",
                    "unit": "mm",
                    "sections": [
                        parameter.met_pos_1, parameter.met_pos_2,
                        parameter.met_pos_3, parameter.met_pos_4,
                    ],
                },
            ],
            "pre_decompress_mode": parameter.pre_met_decomp_mode or 0,
            "post_decompress_mode": parameter.pst_met_decomp_mode or 0,
            "decompress_table_data": [
                {
                    "label": "储前",
                    "pressure": parameter.pre_met_decomp_pres,
                    "velocity": parameter.pre_met_decomp_spd,
                    "time": parameter.pre_met_decomp_t,
                    "distance": parameter.pre_met_decomp_dist,
                },
                {
                    "label": "储后",
                    "pressure": parameter.pst_met_decomp_pres,
                    "velocity": parameter.pst_met_decomp_spd,
                    "time": parameter.pst_met_decomp_t,
                    "distance": parameter.pst_met_decomp_dist,
                },
            ],
            "delay_time": parameter.met_lim_t,
            "ending_position": parameter.met_end_pos,
        },
        "barrel_temperature": {
            "stage": parameter.brl_temp_stg or 5,
            "max_stage": 10,
            "table_data": [
                {
                    "label": "温度",
                    "unit": temperature_unit,
                    "sections": [
                        parameter.noz_temp,
                        parameter.brl_temp_1, parameter.brl_temp_2,
                        parameter.brl_temp_3, parameter.brl_temp_4,
                        parameter.brl_temp_5, parameter.brl_temp_6,
                        parameter.brl_temp_7, parameter.brl_temp_8,
                        parameter.brl_temp_9,
                    ],
                },
            ],
        },
    }


# ============================================================================
# 私有工具：创建 condition + 内部查询
# ============================================================================

def _create_process_condition(company_id: int, organization_id: int, **kwargs):
    """创建 ProcessCondition（含 process_context_snapshot 构建）。

    与 molding-expert 差异：
    - 注射单元通过 injection_machine + injection_index 业务规则推导
    """
    mold_id = kwargs.get("mold_id")
    injection_machine_id = kwargs.get("injection_machine_id")
    polymer_id = kwargs.get("polymer_id")

    if not mold_id:
        raise BizException(ERROR_REQUIRED_FIELD, "模具信息必须存在，且不能为空")
    if not injection_machine_id:
        raise BizException(ERROR_REQUIRED_FIELD, "注塑机信息必须存在，且不能为空")
    if not polymer_id:
        raise BizException(ERROR_REQUIRED_FIELD, "材料信息必须存在，且不能为空")

    mold = scope_by_tenant(Mold, company_id).prefetch_related("gating_systems").filter(id=mold_id).first()
    if mold is None:
        raise BizException(ERROR_DATA_NOT_FOUND, f"模具不存在: id={mold_id}")
    gating_systems = mold.gating_systems.all()
    machine = scope_by_tenant(InjectionMoldingMachine, company_id).prefetch_related("injection_units").filter(id=injection_machine_id).first()
    if machine is None:
        raise BizException(ERROR_DATA_NOT_FOUND, f"注塑机不存在: id={injection_machine_id}")
    injection_units = machine.injection_units.all()
    polymer = scope_by_tenant(Polymer, company_id).filter(id=polymer_id).first()
    if polymer is None:
        raise BizException(ERROR_DATA_NOT_FOUND, f"材料不存在: id={polymer_id}")

    # 获取浇注系统信息
    shot_index = kwargs.get("shot_index", 0)
    if gating_systems.count() == 1:
        gating_system = gating_systems.first()
    elif gating_systems.count() > 1 and shot_index < gating_systems.count():
        gating_system = gating_systems[shot_index]
    else:
        raise BizException(ERROR_DATA_NOT_FOUND, "无效注射次序索引")

    # 获取注射单元信息（业务规则：injection_machine + injection_index → InjectionUnit）
    injection_index = kwargs.get("injection_index", 0)
    if injection_units.count() == 1:
        injection_unit = machine.injection_units.first()
    elif injection_units.count() > 1 and injection_index < injection_units.count():
        injection_unit = injection_units[injection_index]
    else:
        raise BizException(ERROR_DATA_NOT_FOUND, "无效注射单元索引")

    # === 后端自动生成的不可变快照（创建时锁定）===
    process_context_snapshot = {
        "version": "1.0",
        "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mold": {
            "mold_no": mold.mold_no,
            "mold_name": mold.mold_name,
            "mold_type": mold.mold_type,
            "cavity_layout": mold.cavity_layout,
            "shot_index": shot_index,
            "gating_system": {
                "runner_type": gating_system.runner_type,
            },
        },
        "machine": {
            "brand": machine.brand,
            "model": machine.model,
            "device_no": machine.device_no,
            "machine_type": machine.machine_type,
            "drive_system": machine.drive_system,
            "unit_count": machine.unit_count,
            "injection_index": injection_index,
            "injection_unit": {
                "screw_diameter": injection_unit.screw_diameter,
            },
        },
        "polymer": {
            "abbreviation": polymer.abbreviation,
            "grade": polymer.grade,
            "manufacturer": polymer.manufacturer,
        },
        "hmi_to_std_mapping": {
            "IP": {"HMI_unit": injection_unit.pressure_unit, "HMI_max": injection_unit.max_set_injection_pressure,
                    "std_unit": "MPa", "std_max": injection_unit.max_injection_pressure},
            "IV": {"HMI_unit": injection_unit.speed_unit, "HMI_max": injection_unit.max_set_injection_speed,
                    "std_unit": "mm/s", "std_max": injection_unit.max_injection_speed},
            "PP": {"HMI_unit": injection_unit.pressure_unit, "HMI_max": injection_unit.max_set_holding_pressure,
                    "std_unit": "MPa", "std_max": injection_unit.max_holding_pressure},
            "PV": {"HMI_unit": injection_unit.speed_unit, "HMI_max": injection_unit.max_set_holding_speed,
                    "std_unit": "MPa", "std_max": injection_unit.max_holding_speed},
            "MP": {"HMI_unit": injection_unit.pressure_unit, "HMI_max": injection_unit.max_set_metering_back_pressure,
                    "std_unit": "MPa", "std_max": injection_unit.max_metering_back_pressure},
            "MSR": {"HMI_unit": injection_unit.screw_rotation_unit, "HMI_max": injection_unit.max_set_screw_rotation_speed,
                     "std_unit": "rpm", "std_max": injection_unit.max_screw_rotation_speed},
            "MBP": {"HMI_unit": injection_unit.back_pressure_unit, "HMI_max": injection_unit.max_set_metering_back_pressure,
                     "std_unit": "MPa", "std_max": injection_unit.max_metering_back_pressure},
            "DP": {"HMI_unit": injection_unit.pressure_unit, "HMI_max": injection_unit.max_set_decompression_pressure,
                    "std_unit": "MPa", "std_max": injection_unit.max_decompression_pressure},
            "DV": {"HMI_unit": injection_unit.speed_unit, "HMI_max": injection_unit.max_set_decompression_speed,
                    "std_unit": "mm/s", "std_max": injection_unit.max_decompression_speed},
        },
    }

    # === 前端传入的上下文覆盖值（业务可调）===
    process_context = kwargs.pop("process_context", None) or {}

    kwargs.update({
        "company_id": company_id,
        "organization_id": organization_id,
        "status": "draft",
        "condition_no": generate_unique_code("PCOND"),
        "process_context": process_context,
        "process_context_snapshot": process_context_snapshot,
    })
    # 起源类型可由调用方指定（如「另建工艺档案」⇒ archive_derivation），
    # 未指定才落默认的「手工新建」—— 硬覆盖会让调用方的意图被吃掉。
    kwargs.setdefault("origin_type", "manual_creation")
    return ProcessCondition.create_with_check(**kwargs)


def _get_process_condition_by_id(condition_id: int, company_id: int = None) -> ProcessCondition:
    """获取 ProcessCondition ORM 对象（私有）。

    Args:
        condition_id: 工艺条件 ID
        company_id: 租户 ID。始终按 company_id 严格过滤，
            口径与列表端点 (get_condition_list) 一致 —— 列表里看不到的记录，
            详情也不允许按 id 直接访问（否则可跨租户按 id 枚举）。
            为 None（超管未接管）时无可见数据。
    """
    condition_id = validate_pk(condition_id, "工艺条件ID")
    condition = scope_by_tenant(ProcessCondition, company_id).filter(
        id=condition_id
    ).prefetch_related(
        "process_parameters", "mold__gating_systems", "injection_machine__injection_units",
    ).select_related(
        "mold", "injection_machine", "polymer"
    ).first()
    if not condition:
        raise BizException(ERROR_DATA_NOT_FOUND, "工艺条件不存在")
    return condition


# ============================================================================
# CRUD 基础服务
# ============================================================================


def resolve_active_parameter(condition: ProcessCondition) -> ProcessParameter | None:
    """取 condition 的「当前使用版」。

    口径：读 active_parameter 指针；指针为空或指向的行已软删 ⇒ 回落「最新追加版」
    （seq_idx 最大，全空时按创建时间最晚）。不用「创建时间最新」定位，
    避免同秒写入或时钟偏差导致取错版本。
    """
    active_id = condition.active_parameter_id
    if active_id:
        active = ProcessParameter.all_objects.filter(id=active_id).first()
        if active is not None and not active.is_deleted:
            return active

    # 局部 import 避免循环引用（condition.py 与 parameter.py 互依）
    from process.services.parameter import resolve_latest_parameter
    return resolve_latest_parameter(condition)


def _get_lineage_source_parameter(parent_parameter_id, company_id: int = None):
    """取建档来源版本（跨 condition 的血缘源）。

    校验：来源必须存在、未软删、属于当前租户。
    company_id 为 None（超管未接管）时无可见数据。
    """
    if not parent_parameter_id:
        return None
    if company_id is None:
        raise BizException(
            ERROR_ACCESS_DENIED,
            f"无权引用其他公司的工艺参数: id={parent_parameter_id}",
        )
    source = ProcessParameter.all_objects.filter(
        id=parent_parameter_id,
        process_condition__company_id=company_id,
    ).first()
    if source is None or source.is_deleted:
        raise BizException(
            ERROR_PROCESS_PARAMETER_NOT_FOUND,
            f"建档来源工艺参数不存在: id={parent_parameter_id}",
        )
    return source


@transaction.atomic
def create_condition(company_id: int, organization_id: int, **kwargs):
    """创建工艺条件 + 可选第一条工艺参数。

    Args:
        kwargs:
            - condition: dict 工艺条件字段 (必填)
            - parameter: dict 含 setting_process 的前端嵌套结构 或 flat 字段 (可选)
            - parent_parameter_id: 建档来源版本 ID (可选)
              —— 链首版本的 parent_param 指向它，记录这条工艺的血缘
              （调机结果 / 移植源 / 派生源档案）；不传即无外部源头

    Returns:
        dict: condition 详情（含 parameter, 如有）

    业务场景:
    - 完整创建: condition + parameter 一起传 (用户已填好参数)
    - 骨架创建: 只传 condition (后续调 PUT /api/processes/records/<int:condition_id>/ 填数据)
    """
    condition_kwargs = kwargs.get("condition")
    parameter = kwargs.get("parameter")
    parent_parameter_id = kwargs.get("parent_parameter_id")

    if not condition_kwargs:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "请确定工艺条件信息存在")

    condition = _create_process_condition(company_id, organization_id, **condition_kwargs)

    # 骨架场景: 用户不传 parameter, 只建工艺骨架 (后续调 PUT 填数据)
    if not parameter:
        return get_condition(condition.id, view_type="parameter", company_id=company_id)

    # parameter 自适应 flat / nested
    if "setting_process" in parameter:
        parameter_kwargs = _frontend_to_condition_dict(parameter["setting_process"])
    else:
        parameter_kwargs = dict(parameter)

    parameter_kwargs.update({
        "company_id": company_id,
        "organization_id": organization_id,
        "process_condition_id": condition.id,
    })
    parameter_kwargs.setdefault("param_source", "unknown")
    new_parameter = ProcessParameter.create_with_check(**parameter_kwargs)

    # 建档血缘: 链首版本的 parent 指向来源版本
    source = _get_lineage_source_parameter(parent_parameter_id, company_id=company_id)
    if source is not None:
        new_parameter.update_info(parent_param=source)

    # 当前使用版 = 首条版本
    condition.update_info(active_parameter=new_parameter)

    return get_condition(condition.id, view_type="parameter", company_id=company_id)


@transaction.atomic
def update_condition(condition_id: int, company_id: int = None, **kwargs):
    """更新工艺条件（仅 condition 字段）。

    Args:
        condition_id: 工艺条件 ID
        company_id: 租户 ID（不为 None 时按租户过滤，防跨租户改写）
        kwargs:
            - condition: dict 要更新的 condition 字段

    允许/锁定字段清单与静默忽略策略见本文件 CONDITION_LOCKED_FIELDS 上方说明。
    如需调整主关联 (模具/机器/材料/射次)，请新建一条工艺条件。

    注: parameter 更新走独立端点 (PUT /api/processes/parameters/<int:parameter_id>/),
        详见 services/parameter.py 的 update_parameter。
    """
    condition = _get_process_condition_by_id(condition_id, company_id=company_id)

    condition_data = kwargs.get("condition") or {}

    if condition_data:
        # 过滤业务身份锁字段（不抛错，静默忽略）
        safe_data = {
            k: v for k, v in condition_data.items()
            if k not in CONDITION_LOCKED_FIELDS
        }
        if safe_data:
            condition.update_info(**safe_data)

    return get_condition(condition_id, view_type="parameter", company_id=company_id)


@transaction.atomic
def update_record(
    condition_id: int,
    condition_data: dict = None,
    parameter_data: dict = None,
    company_id: int = None,
) -> dict:
    """业务级更新工艺记录 (condition [+ 最新 parameter], 业务身份锁)。

    业务身份锁字段被 update_condition **静默忽略**（不抛错），
    允许/锁定字段清单见本文件 CONDITION_LOCKED_FIELDS 上方说明。

    Args:
        condition_id: 工艺条件 ID
        condition_data: condition 字段（业务身份锁字段被 update_condition 静默忽略）
        parameter_data: parameter 业务容器 (Optional)
            - 不传或空 → 仅改 condition
            - 传 setting_process → 改 condition + 改 condition 下"最新 parameter"
              (latest parameter_id 按 created_at desc 取第一条)

    Returns:
        dict: condition 详情（get_condition_frontend 格式）

    注: 写操作在事务中（@transaction.atomic）保证 condition + parameter 双写原子性。

    实现:
    - condition 部分复用 update_condition（业务身份锁逻辑仅维护一处）
    - parameter 部分复用 parameter_service.update_parameter（单段 PUT, 按 parameter_id 定位,
      NEST 格式自动识别 + 转 FLAT）
    """
    # 1. condition 部分（走 update_condition 的业务身份锁逻辑）
    if condition_data:
        # 业务身份锁字段被 update_condition 静默忽略 (不抛错), 前端可无脑发整个 condition
        update_condition(condition_id, company_id=company_id, condition=condition_data)

    # 2. parameter 部分（改当前使用版）
    if parameter_data and "setting_process" in parameter_data:
        # 局部 import 避免循环引用
        from process.services.parameter import update_parameter
        condition = _get_process_condition_by_id(condition_id, company_id=company_id)
        active = resolve_active_parameter(condition)
        if not active:
            raise BizException(ERROR_DATA_NOT_FOUND, "工艺参数不存在")
        # 历史版本只读：只允许改当前使用版；历史版要改请基于它生成新版本
        target_id = parameter_data.get("parameter_id")
        if target_id is not None and int(target_id) != active.id:
            raise BizException(
                ERROR_PROCESS_ARCHIVE_VERSION_READONLY,
                f"parameter_id={target_id} 是历史版本，只读不可修改；如需调整请基于该版本生成新版本",
            )
        update_parameter(active.id, parameter_data, company_id=company_id)

    return get_condition_frontend(condition_id, company_id=company_id)


def _parameter_field_label(field_name: str) -> str:
    """取工艺参数字段的中文标签（变更摘要展示用）。"""
    for f in ProcessParameter._meta.fields:
        if f.name == field_name:
            return f.verbose_name
    return field_name


@transaction.atomic
def append_parameter_version(
    condition_id: int,
    base_parameter_id: int,
    parameter_data: dict,
    change_note: str = None,
    param_source: str = "manual_adjusted",
    company_id: int = None,
) -> dict:
    """基于某一版追加一个新版本（工艺档案的「基于此版本调整」）。

    与 update_record 的分工：
    - update_record：就地覆盖**当前使用版**（改小错不留旧值）
    - 本函数：追加新版本，基准版原样保留（任何改动都留痕）

    新版本自动成为当前使用版；基准版降为历史版本（只读不可改）。

    Args:
        condition_id: 工艺条件 ID
        base_parameter_id: 基准版本 ID（必须属于该 condition）
        parameter_data: parameter 业务容器（含 setting_process，NEST 格式）
        change_note: 人工写的调整说明，选填
        param_source: 新版本的参数来源标记
        company_id: 租户 ID（不为 None 时按租户过滤）

    Returns:
        dict: 新版本信息 + 变更摘要 changed_fields
    """
    from .optimize_chain.consistent_params import (
        build_consistent_params, diff_numeric_fields, numeric_snapshot,
    )
    from .optimize_chain.check_params import judge_param_validity
    from .shared.param_precision import quantize_params

    valid_sources = {code for code, _label in ProcessParameter.PARAMETER_SOURCE_CHOICES}
    if param_source not in valid_sources:
        raise BizException(
            ERROR_ILLEGAL_ARGUMENT,
            f"param_source 取值非法: {param_source}",
        )

    condition = _get_process_condition_by_id(condition_id, company_id=company_id)
    base = ProcessParameter.objects.filter(
        id=base_parameter_id,
        process_condition_id=condition_id,
        is_deleted=False,
    ).first()
    if not base:
        raise BizException(
            ERROR_PROCESS_PARAMETER_NOT_FOUND,
            f"基准版本不属于该工艺条件或已删除: parameter_id={base_parameter_id}",
        )

    if not parameter_data:
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "parameter 不能为空")
    if "setting_process" in parameter_data:
        setting_process = parameter_data["setting_process"]
        if not setting_process:
            raise BizException(
                ERROR_ILLEGAL_ARGUMENT,
                "parameter.setting_process 不能为空 (NEST 透传需含 5 段设置)",
            )
        parameter_kwargs = _frontend_to_condition_dict(setting_process)
    else:
        parameter_kwargs = dict(parameter_data)

    # 第3层：让参数集自洽（基准版旧值 = 传导依据）
    base_snapshot = numeric_snapshot(base)
    consistent_params = build_consistent_params(parameter_kwargs, base_snapshot)
    if consistent_params.touched:
        _logger.info('append_parameter_version consistent params: %s', consistent_params.summary())

    # 第4层 · 规范化：统一小数位（落库与校验同用这一份值）
    final_values = quantize_params(consistent_params.values)

    # 第4层：判定参数合理性（只报不阻断）
    check_report = judge_param_validity(final_values)
    if not check_report.ok:
        _logger.info('append_parameter_version check report: %s', check_report.summary())

    new_parameter = ProcessParameter.create_with_check(
        process_condition=condition,
        parent_param=base,
        param_source=param_source,
        change_note=change_note or None,
        company_id=condition.company_id,
        organization_id=condition.organization_id,
        **final_values,
    )

    # 新版本成为当前使用版
    condition.update_info(active_parameter=new_parameter)

    # 变更摘要：与基准版实时比对（不落库）
    changed = diff_numeric_fields(base_snapshot, final_values)
    changed_fields = [
        {
            "field": name,
            "label": _parameter_field_label(name),
            "old": base_snapshot.get(name),
            "new": final_values.get(name),
        }
        for name in sorted(changed)
    ]

    result = new_parameter.to_dict()
    result.setdefault("parent_param_id", new_parameter.parent_param_id)
    result["is_active"] = True
    result["changed_fields"] = changed_fields
    return result


@transaction.atomic
def create_condition_from_version(
    source_parameter_id: int,
    condition_data: dict,
    company_id: int = None,
    organization_id: int = None,
    parameter_data: dict = None,
) -> dict:
    """基于某个版本另建一条工艺条件（新的档案条目）。

    场景：用户不想在原档案上继续调，想另起一条独立档案。
    新条目的链首版本 parent 指向源版本 ⇒ 建档血缘可追。

    Args:
        source_parameter_id: 源版本 ID（任意 condition 的任意版本，历史版也可）
        condition_data: 新工艺条件的字段
        parameter_data: 新条目的参数（不传则沿用源版本的参数值）
        company_id / organization_id: 租户上下文

    Returns:
        dict: 新 condition 详情
    """
    source = _get_lineage_source_parameter(source_parameter_id, company_id=company_id)
    if source is None:
        raise BizException(ERROR_PROCESS_PARAMETER_NOT_FOUND, "源工艺参数不存在")

    from process.services.tuning import snapshot_parameter

    condition_fields = dict(condition_data or {})
    condition_fields.setdefault("origin_type", "archive_derivation")

    if parameter_data:
        payload = dict(parameter_data)
    else:
        # 沿用源版本参数值（只拷工艺标量字段）
        payload = {
            k: v for k, v in snapshot_parameter(source).items()
            if k not in ("parameter_no", "seq_idx", "param_source", "change_note")
        }
    payload.setdefault("param_source", "manual_adjusted")

    return create_condition(
        company_id=company_id,
        organization_id=organization_id,
        condition=condition_fields,
        parameter=payload,
        parent_parameter_id=source.id,
    )


@transaction.atomic
def archive_tuning_round_to_archive(
    source_parameter_id: int,
    condition_data: dict,
    company_id: int = None,
    organization_id: int = None,
) -> dict:
    """把某一轮调机结果归档为一条独立的工艺档案条目。

    场景：智能调机页的「归档为工艺档案」。

    为什么归档 = 另起一条独立档案（而不是把调机 condition 就地转正）：
    - 调机链路存的是「试过什么」（含不合格轮次、缺陷记录、迭代轨迹），
      档案库存的是「合格且可复用的工艺」，两者是不同业务对象；
    - 就地转正会把调机轨迹一并带进档案，破坏「档案只收合格工艺」的口径。

    前置口径（后端强制，前端禁用按钮只是提示层）：
    - 源轮次必须已保存评价（不能是 pending）
    - 源轮次评价必须为「合格」

    落库结果：
    - 新档案 origin_type='tuning_archive'（调机归档），condition_no 由后端生成
    - 首版参数沿用源轮次的**落库值**（不用前端快照），parent 指向源版本 ⇒ 血缘可追
    """
    source = _get_lineage_source_parameter(source_parameter_id, company_id=company_id)
    if source is None:
        raise BizException(ERROR_PROCESS_PARAMETER_NOT_FOUND, "源调机轮次不存在")

    record = (
        TuningRecord.objects
        .filter(process_parameter=source)
        .order_by("-created_at")
        .first()
    )
    if record is None or record.result == "pending":
        raise BizException(
            ERROR_ILLEGAL_ARGUMENT, "该轮尚未保存试模结果，无法归档为工艺档案"
        )
    if record.result != "qualified":
        raise BizException(
            ERROR_ILLEGAL_ARGUMENT,
            f"该轮评价为「{record.get_result_display()}」，工艺档案只收合格工艺",
        )

    # 首版参数：沿用源轮次的落库值（工艺标量字段），来源标记继承源轮次
    payload = {
        k: v for k, v in snapshot_parameter(source).items()
        if k not in ("parameter_no", "seq_idx", "change_note")
    }
    payload["param_source"] = source.param_source or "manual_adjusted"
    payload["change_note"] = (
        f"由调机第 {source.seq_idx} 轮归档" if source.seq_idx is not None else "由调机归档"
    )

    condition_fields = dict(condition_data or {})
    # 强制：归档来源固定为「调机归档」，不接受调用方改写
    condition_fields["origin_type"] = "tuning_archive"

    return create_condition_from_version(
        source_parameter_id=source_parameter_id,
        condition_data=condition_fields,
        parameter_data=payload,
        company_id=company_id,
        organization_id=organization_id,
    )


@transaction.atomic
def delete_condition(condition_id: int, company_id: int = None):
    """软删工艺条件（级联软删 parameter）。"""
    condition = _get_process_condition_by_id(condition_id, company_id=company_id)
    condition.soft_delete()


@transaction.atomic
def batch_delete_condition(ids: list, company_id: int = None):
    """批量软删工艺条件。

    只软删属于当前租户的记录（其他租户的 id 静默跳过）；
    company_id 为 None（超管未接管）时不删除任何记录。
    """
    ids = validate_id_list(ids, "工艺条件ID列表")
    scoped_ids = list(
        scope_by_tenant(ProcessCondition, company_id)
        .filter(id__in=ids)
        .values_list("id", flat=True)
    )
    return ProcessCondition.batch_soft_delete(scoped_ids)


# ============================================================================
# 详情 / 列表查询
# ============================================================================

def _fk_info(obj) -> dict | None:
    """FK 关联对象 → dict；关联为空时返回 None。

    condition 的 mold / injection_machine / polymer 三个 FK 都允许为空
    （如 mining demo 种子只建编号不挂主数据）。直接 obj.to_dict() 会在
    None 上抛 AttributeError ⇒ 接口 500，调用方（如「继续调机」重建轮次）
    整条链路静默失败，页面回落到草稿里的其它 condition ⇒ 显示错误信息。
    """
    return obj.to_dict(include_rvs=True) if obj else None


def get_condition(condition_id: int, view_type: str = "parameter", company_id: int = None) -> dict:
    """获取工艺条件详情。

    Args:
        condition_id: 工艺条件 ID
        view_type:
            - 'parameter'    返回 condition + 关联 parameter（取最新）
            - 'optimization' 返回 condition + parameters_count
            - 'all'          返回 condition + 所有 parameters 详情
        company_id: 租户 ID（不为 None 时按租户过滤，防跨租户读取）
    """
    condition = _get_process_condition_by_id(condition_id, company_id=company_id)

    if view_type == "optimization":
        return {
            "condition_id": condition_id,
            "status": condition.status,
            "origin_type": condition.origin_type,
            "process_context_snapshot": condition.process_context_snapshot,
            "parameters_count": condition.process_parameters.count(),
        }

    if view_type == "all":
        return {
            **condition.to_dict(include_rvs=True),
            "mold_info": _fk_info(condition.mold),
            "machine_info": _fk_info(condition.injection_machine),
            "polymer_info": _fk_info(condition.polymer),
            "parameters": [p.to_dict() for p in condition.process_parameters.all()],
        }

    # default: 'parameter'
    ret_dict = condition.to_dict(include_rvs=True)
    ret_dict.update({
        "mold_info": _fk_info(condition.mold),
        "machine_info": _fk_info(condition.injection_machine),
        "polymer_info": _fk_info(condition.polymer),
    })
    return ret_dict


def get_condition_frontend(condition_id: int, company_id: int = None) -> dict:
    """获取工艺条件详情（前端嵌套结构格式）。

    company_id 不为 None 时按租户过滤（防跨租户读取）。

    用于"移植（Transplant）"页和"参数表单（ProcessParameterForm）"加载前端结构。
    """
    condition = _get_process_condition_by_id(condition_id, company_id=company_id)
    # 档案参数 = 当前使用版（指针；为空或指向软删行时回落 seq_idx 最大）
    parameter = resolve_active_parameter(condition)
    if not parameter:
        raise BizException(ERROR_DATA_NOT_FOUND, "工艺参数不存在")

    # 推导注射单元（业务规则：injection_machine + injection_index）
    injection_unit = None
    if condition.injection_machine and condition.injection_index is not None:
        units = condition.injection_machine.injection_units.all()
        idx = condition.injection_index or 0
        if 0 <= idx < units.count():
            injection_unit = units[idx]

    return {
        "condition": {
            "id": condition.id,
            "mold_info": _fk_info(condition.mold),
            "shot_index": condition.shot_index,
            "gating_system": (condition.process_context_snapshot or {}).get("mold", {}).get("gating_system"),
            "machine_info": _fk_info(condition.injection_machine),
            "injection_index": condition.injection_index,
            "injection_unit": injection_unit.to_dict() if injection_unit else None,
            "polymer_info": _fk_info(condition.polymer),
        },
        "parameter": {
            "setting_process": _condition_to_frontend_payload(parameter, injection_unit),
        },
    }


def get_condition_with_parameter_list(condition_id: int, company_id: int = None) -> dict:
    """获取工艺条件 + 该条件下全部 parameter (平铺)。

    业务 (/api/processes/records/<int:condition_id>/parameter-list/ 端点支撑):
    - 响应: {condition, parameters[]}
    - parameters 按 seq_idx, id 排序 (稳定序列)
    - 不分页, 一次返回该 condition 下所有 parameter (1–50 条, 性能可接受)

    与现有接口区别:
    - /api/processes/records/<int:condition_id>/                -> condition + 最新 1 条 (摘要视图)
    - /api/processes/parameters/                                 -> 仅 parameter 列表 (数据级, 含分页/过滤)
    - /api/processes/records/<int:condition_id>/parameter-list/ -> condition + 全部 parameter (业务级一体化)
    """
    condition = _get_process_condition_by_id(condition_id, company_id=company_id)
    parameters = ProcessParameter.objects.filter(
        process_condition_id=condition_id,
        is_deleted=False,
    ).order_by("seq_idx", "id").all()

    # 局部 import 避免循环引用
    from process.services.parameter import resolve_lineage_source

    active = resolve_active_parameter(condition)
    active_id = active.id if active else None
    parameter_items = []
    for p in parameters:
        item = p.to_dict()
        item.setdefault("parent_param_id", p.parent_param_id)
        item.setdefault("seq_idx", p.seq_idx)
        item.setdefault("param_source", p.param_source)
        item.setdefault("change_note", p.change_note)
        item["is_active"] = (p.id == active_id)
        parameter_items.append(item)

    return {
        "condition": condition.to_dict(),
        "active_parameter_id": active_id,
        "lineage": resolve_lineage_source(condition, company_id=company_id),
        "parameters": parameter_items,
    }


def get_condition_with_parameter_tree(condition_id: int, company_id: int = None) -> dict:
    """获取工艺条件 + 该条件下全部 parameter (树形)。

    业务 (/api/processes/records/<int:condition_id>/parameter-tree/ 端点支撑):
    - 响应: {condition, parameter_tree[]}
    - parameter_tree 复用 parameter_service.get_parameter_tree 的树形输出

    与现有接口区别:
    - /api/processes/records/<int:condition_id>/parameter-tree/ -> condition + parameter 树 (业务级一体化)
    - 数据级 parameter 树路由暂未挂出 (view + service 保留)
    """
    condition = _get_process_condition_by_id(condition_id, company_id=company_id)
    # 局部引用避免循环导入风险 (condition.py 与 parameter.py 互依)
    from process.services.parameter import get_parameter_tree
    # 透传同一 company_id：parameter 的租户归属以 condition 为准，
    # 不传则按「无可见数据」处理，树会整体为空
    tree = get_parameter_tree(condition_id, company_id=company_id)

    return {
        "condition": condition.to_dict(),
        "parameter_tree": tree,
    }


# ============================================================================
# 调机起源归一（前端列表按 origin 过滤时的语义映射）
# 与 ProcessParameter.PARAMETER_SOURCE_CHOICES 保持一致
# ============================================================================

# 人工调机 = 人工录入 + 人工调整 + 外部导入
MANUAL_PARAM_SOURCES = ("manual", "manual_adjusted", "import")

# 算法调机 = 算法初始化 + 系统推理 + AI 推荐
ALGORITHM_PARAM_SOURCES = ("algorithm_init", "system_inferred", "ai_recommended")


def get_condition_list(
    view_type: str = "parameter",
    company_id: int = None,
    status: str = None,
    origin_type: str = None,
    exclude_origin_type: str = None,
    param_source: List[str] = None,
    mold_no: str = None,
    machine_model: str = None,
    polymer_abbreviation: str = None,
    start_date: date = None,
    end_date: date = None,
    sort: str = None,
    page_no: int = None,
    page_size: int = None,
) -> Tuple[int, List[dict]]:
    """获取工艺条件列表（按 view_type 区分应用场景）。

    Args:
        view_type:
            - 'parameter'    工艺参数视图：每条 condition + 最新 parameter
            - 'optimization' 工艺优化视图：每条 condition + parameters_count
        param_source:
            可选 List[str], 用于过滤"该 condition 至少有一条 matching param_source 的 parameter"
            (人工调机 = MANUAL_PARAM_SOURCES, 算法调机 = ALGORITHM_PARAM_SOURCES)
        exclude_origin_type:
            可选 str, 精确排除某个 origin_type 的记录。
            工艺档案列表据此排除调机建档记录（origin_type=ai_recommendation）；
            origin_type 为 NULL 的记录保留（Django exclude 不命中 NULL）。
        company_id, status, origin_type, ...   过滤条件
    """
    filter_map = {
        "company_id": {"input": company_id, "column": "company_id", "lookup": "exact"},
        "status": {"input": status, "column": "status", "lookup": "exact"},
        "origin_type": {"input": origin_type, "column": "origin_type", "lookup": "icontains"},
        "mold_no": {"input": mold_no, "column": "mold__mold_no", "lookup": "icontains"},
        "machine_model": {"input": machine_model, "column": "injection_machine__model", "lookup": "icontains"},
        "polymer_abbreviation": {"input": polymer_abbreviation, "column": "polymer__abbreviation", "lookup": "icontains"},
    }
    filter_kwargs = build_filters(filter_map)
    qs = scope_by_tenant(ProcessCondition, company_id).filter(
        **filter_kwargs
    ).select_related(
        "mold", "injection_machine", "polymer"
    ).prefetch_related(
        "process_parameters"
    ).annotate(
        parameters_count=Count("process_parameters"),
    )

    # 排除指定起源类型（精确匹配）：工艺档案列表据此排除调机建档记录
    if exclude_origin_type:
        qs = qs.exclude(origin_type=exclude_origin_type)

    # 单独处理日期范围：created_at 在 [start_date, end_date] 之间
    if start_date is not None or end_date is not None:
        date_filters = Q()
        if start_date is not None:
            date_filters &= Q(created_at__gte=datetime.combine(start_date, time.min))
        if end_date is not None:
            date_filters &= Q(created_at__lte=datetime.combine(end_date, time.max))
        qs = qs.filter(date_filters)

    # 按 parameter.param_source 过滤（保留至少有一行 matching param_source 的 condition）
    if param_source:
        qs = qs.filter(
            process_parameters__param_source__in=list(param_source),
            process_parameters__is_deleted=False,
        ).distinct()

    # 排序
    ordering = parse_ordering(sort or "-id")
    qs = qs.order_by(*ordering)

    # 数据分页
    pagination = paginate_queryset(qs, page_no, page_size)

    # 构造结果（按 view_type 区分返回字段）
    results = []
    for item in pagination["items"]:
        result = {
            **item.to_dict(),
            "mold_no": safe_get(item, "mold.mold_no"),
            "mold_name": safe_get(item, "mold.mold_name"),
            "mold_type": safe_get(item, "mold.mold_type"),
            "cavity_layout": safe_get(item, "mold.cavity_layout"),
            "product_category": safe_get(item, "mold.product_category"),
            "machine_brand": safe_get(item, "injection_machine.brand"),
            "machine_model": safe_get(item, "injection_machine.model"),
            "machine_device_code": safe_get(item, "injection_machine.device_no"),
            "polymer_abbreviation": safe_get(item, "polymer.abbreviation"),
            "polymer_grade": safe_get(item, "polymer.grade"),
            "parameters_count": item.parameters_count,
        }
        params = list(item.process_parameters.all())
        # 档案参数 = 当前使用版（指针；为空或指向软删行时回落 seq_idx 最大），
        # 与 update_record / get_condition_frontend 的定位口径保持一致
        latest = resolve_active_parameter(item)

        # 归一化“起源”：档案视角只算档案参数（1 条），调机视角算全部轮次
        origin_params = [latest] if (view_type == "parameter" and latest is not None) else params
        origin_summary = {"manual": 0, "algorithm": 0, "system": 0, "unknown": 0}
        for p in origin_params:
            category = _param_source_to_origin_category(p.param_source)
            origin_summary[category] = origin_summary.get(category, 0) + 1
        result["origin_summary"] = origin_summary

        if view_type == "parameter" and latest is not None:
            # 工艺参数模式：附加档案参数 (当前使用版)
            param_data = latest.to_dict()
            # 补 parent_param_id（to_dict 会排除反向关系）
            if "parent_param_id" not in param_data:
                param_data["parent_param_id"] = latest.parent_param_id
            result["parameter"] = param_data
        result["active_parameter_id"] = latest.id if latest else None
        results.append(result)

    return pagination["total_count"], results


def _param_source_to_origin_category(param_source: str) -> str:
    """将 ProcessParameter.param_source 归一为 origin_category。

    业务语义:
    - manual        人工调机 (人工录入 + 人工调整 + 外部导入)
    - algorithm     算法调机 (算法初始化 + 系统推理 + AI 推荐)
    - system        系统同步 (设备同步 + 模板复制)
    - unknown       其他 (unknown + 未识别)
    """
    if param_source in MANUAL_PARAM_SOURCES:
        return "manual"
    if param_source in ALGORITHM_PARAM_SOURCES:
        return "algorithm"
    if param_source in ("equipment_sync", "template_copy"):
        return "system"
    return "unknown"


# ============================================================================
# 工艺优化相关查询
# ============================================================================

def get_condition_with_history(condition_id: int) -> dict:
    """获取工艺条件详情（含调机轮次）。

    业务：工艺优化页加载时使用，展示 condition + 关联的 parameter 数量。
    """
    condition = ProcessCondition.objects.filter(
        id=condition_id, is_deleted=False,
    ).first()
    if not condition:
        raise BizException(ERROR_DATA_NOT_FOUND, "该工艺条件不存在")

    parameters = ProcessParameter.objects.filter(
        process_condition_id=condition_id,
        is_deleted=False,
    ).order_by("sequence_index")

    return {
        "condition_id": condition_id,
        "status": condition.status,
        "origin_type": condition.origin_type,
        "process_context_snapshot": condition.process_context_snapshot,
        "parameters_count": parameters.count(),
    }


def _build_tuning_payload(
    record: Optional[TuningRecord],
    parameter: Optional[ProcessParameter] = None,
    recommendation: Optional[Recommendation] = None,
) -> dict:
    """单个 parameter 的回显 payload：该轮自身的试模反馈 + 该轮自身的算法建议。

    配对语义：界面上的「第 N 轮」= 参数(N) + 反馈(N) —— 反馈是该轮参数自身的试模结果，
    因此一条 TuningRecord 只对应它自己那一个 parameter，不跨轮。

    tuning_result 已从库内存储词反映射为前端枚举；pending 回 None（未评价）。

    recommendation 同样按锚点语义归本轮：Recommendation 挂在**被建议的那个参数**上，
    重建为前端 Suggestion 结构（含 is_adopted 训练标签）。
    """
    if record is None:
        payload = {
            "tuning_result": None,
            "result": None,
            "defect_feedbacks": [],
            "observations": [],
            "result_detail": None,
        }
    else:
        payload = {
            "tuning_result": tuning_result_from_record(record.result),
            "result": record.result,
            "defect_feedbacks": record.defect_feedbacks or [],
            "observations": record.observations or [],
            "result_detail": record.result_detail,
        }

    if recommendation is not None and parameter is not None:
        payload["suggestion"] = build_recommendation_suggestion(recommendation, parameter)

    return payload


def get_condition_history(condition_id: int, company_id: int = None) -> dict:
    """获取某工艺的调机历史（时间线，按 created_at 倒序）。

    业务: 调机记录页的弹窗数据源 + 智能调机页的历史轮次回显数据源
    (每个 parameter = 一轮调机), 按发生时间从新到旧排列。

    每条记录附带 tuning 字段（该轮自身的试模反馈），见 _build_tuning_payload。

    Args:
        condition_id: 工艺条件 ID
        company_id: 租户 ID（不为 None 时按租户过滤，防跨租户读取）

    Returns:
        {condition: {...}, count: n, history: [{..., tuning: {...}}, ...]}
    """
    condition = _get_process_condition_by_id(condition_id, company_id=company_id)

    history = ProcessParameter.objects.filter(
        process_condition_id=condition_id,
        is_deleted=False,
    ).order_by("-created_at", "-id")

    # 一次取回全部 TuningRecord（ProcessParameter ↔ TuningRecord 业务 1:1）后建索引，
    # 避免逐轮查询的 N+1；同一 parameter 若有多条则取最新（created_at 升序遍历覆盖）
    records: Dict[int, TuningRecord] = {}
    for rec in TuningRecord.objects.filter(
        process_parameter__in=history
    ).order_by("created_at", "id"):
        records[rec.process_parameter_id] = rec

    # 同理取回 Recommendation（锚在它所属的那一轮 parameter 上）
    recommendations: Dict[int, Recommendation] = {}
    for rec in Recommendation.objects.filter(
        process_parameter__in=history
    ).order_by("created_at", "id"):
        recommendations[rec.process_parameter_id] = rec

    items = []
    for h in history:
        item = h.to_dict()
        item["tuning"] = _build_tuning_payload(
            record=records.get(h.id),
            parameter=h,
            recommendation=recommendations.get(h.id),
        )
        # 归档标记：已落库评价的轮次参数锁死（前端只读展示 + 禁用编辑入口）。
        # 判据取自服务层的同一口径，避免前后端各写一份而漂移。
        item["sealed"] = is_record_sealed(records.get(h.id))
        items.append(item)

    return {
        "condition": condition.to_dict(),
        "count": len(items),
        "history": items,
    }


@transaction.atomic
def update_condition_info(condition_id: int, **params):
    """更新工艺条件字段（不涉及 parameter）。

    注：业务上 condition 一旦创建不轻易变更；如需调整建议新建 condition。
    """
    condition = ProcessCondition.objects.filter(
        id=condition_id, is_deleted=False,
    ).first()
    if not condition:
        raise BizException(ERROR_DATA_NOT_FOUND, "该工艺条件不存在")
    condition.update_info(**params)
    return condition.to_dict()
