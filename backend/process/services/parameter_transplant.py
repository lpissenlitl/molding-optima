"""工艺参数移植 service —— 把源机台的工艺参数按物理比例换算到目标机台。

对外入口：
- ``transplant_process_parameter(...)``：纯换算（不落库）—— 前端试算用
- ``transplant_and_save(...)``：换算 + 落库（新建一条工艺条件 + 首轮参数）

换算口径：
- 压力 / 速度 / 背压：按「HMI 可设定上限」归一化（源值 ÷ 源上限 × 目标上限）
- 位置类（注射位置 / 计量位置 / VP 位置 / 计量终止位置 / 松退距离）：按螺杆面积比
- 螺杆转速：螺杆直径比 + 转速上下限归一
- 计量压力：源电驱 → 目标液压时取目标设备极限的 75%；液压 → 液压按归一化
- 保压速度：取目标机台「可设定保压速度」的 30%
- 料筒温度：目标温控区不足时线性内插收敛

单位口径：
  全程标准单位（MPa / mm/s / rpm / mm / ℃ / s）。
  【注意】``InjectionUnit.pressure_unit`` 等字段是机台 HMI 的**显示单位**；
  ORM 里的能力上限（``max_*`` / ``max_set_*``）与工艺参数值一律按标准单位存
  （见 ``bootstrap/management/commands/init_demo.py`` 的口径注释）
  ⇒ 换算两侧单位一致，**不需要单位换算**。

数据结构口径：
- 源参数 → 前端嵌套结构（``setting_process``）→ 换算 → 前端嵌套结构 → ORM 扁平字段
- 对外响应的 ``parameter`` 一律是 **ORM 扁平字段**（与 initialize / optimize 同形），
  前端 ``parameterFromFlat`` 可直接还原。

人工修正口径：
- 源侧 ``source_parameter``：页面改过的源参数字段（部分覆盖）⇒ **换算输入**按修正后的源参数
- 目标侧 ``target_parameter``：页面改过的目标参数字段（部分覆盖）⇒ **落库值**按修正后的目标参数
"""
import logging
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from django.db import transaction

from extensions.exceptions import BizException, ERROR_DATA_NOT_FOUND, ERROR_ACCESS_DENIED
from masterdata.models import InjectionMoldingMachine
from process.models import ProcessCondition, ProcessParameter, TuningRecord

# 复用初始化链路的快照构建器 —— 同一份结构 ⇒ 移植产生的快照与初始化产生的快照同构
from .parameter_initialize import (
    _auto_condition_no,
    _build_machine_snapshot,
    _build_mold_snapshot,
    _build_polymer_snapshot,
    _build_process_context_snapshot,
)
# 复用条件层的两个互逆翻译：DB 扁平 → 前端嵌套 / 前端嵌套 → DB 扁平
from .condition import _condition_to_frontend_payload, _frontend_to_condition_dict
from .optimize_chain.consistent_params import build_consistent_params
from .optimize_chain.check_params import judge_param_validity
from .shared.param_limits import (
    build_limits,
    detect_over_limits,
    format_unfit_param_message,
    to_upper_limits,
)
from .shared.param_precision import quantize_params
from process.exceptions import (
    ERROR_MACHINE_NOT_FOUND,
    ERROR_MACHINE_UNIT_MISSING,
    ERROR_MACHINE_INJECTION_INDEX_OUT_OF_RANGE,
    ERROR_PROCESS_PARAMETER_NOT_FOUND,
    ERROR_PROCESS_UNFIT_PARAM,
)

_logger = logging.getLogger(__name__)

__all__ = [
    'transplant_process_parameter',
    'transplant_and_save',
]


# ============================================================
# 常量
# ============================================================

#: 参数来源标记（写入 ProcessParameter.param_source）
_TRANSPLANT_PARAM_SOURCE = 'process_transplant'

#: 工艺起源标记（写入 ProcessCondition.origin_type）
_TRANSPLANT_ORIGIN_TYPE = 'process_transplant'

#: 换算涉及的射台规格字段（用于构造机台能力上下文，供限值守卫读取）
_UNIT_LIMIT_FIELDS = (
    # 设备极限
    'max_injection_pressure',
    'max_injection_speed',
    'max_holding_pressure',
    'max_holding_speed',
    'max_metering_pressure',
    'max_screw_rotation_speed',
    'max_metering_back_pressure',
    'max_decompression_pressure',
    'max_decompression_speed',
    'max_injection_stroke',
    # HMI 可设定上限
    'max_set_injection_pressure',
    'max_set_injection_speed',
    'max_set_holding_pressure',
    'max_set_holding_speed',
    'max_set_metering_pressure',
    'max_set_screw_rotation_speed',
    'max_set_metering_back_pressure',
    'max_set_decompression_pressure',
    'max_set_decompression_speed',
    # 段数能力
    'max_injection_stages',
    'max_holding_stages',
    'max_metering_stages',
    'max_temperature_control_zones',
    # 几何
    'screw_diameter',
)

#: 料筒温度 sections 的固定长度（第 1 档是喷嘴，其后 9 档是料筒）
_BARREL_TEMP_SLOTS = 10

#: 各工艺段的**固定槽位数** —— 前端嵌套结构按固定下标取段位
#: （注射取到 ``sections[5]``、保压取到 ``[4]``、计量取到 ``[3]``）
#: ⇒ sections 长度恒定，实际生效段数由 ``stage`` 表达。
_INJECTION_SLOTS = 6
_HOLDING_SLOTS = 5
_METERING_SLOTS = 4

#: 前端嵌套结构里「段数」字段 —— ``_frontend_to_condition_dict`` 不翻译这 4 个字段，
#: 移植链路自己补（否则前端拿到结果后渲染不出段数）。
_STAGE_FIELDS = (
    ('injection', 'stage', 'inj_stg'),
    ('holding', 'stage', 'hold_stg'),
    ('metering', 'stage', 'met_stg'),
    ('barrel_temperature', 'stage', 'brl_temp_stg'),
)

#: 松退模式字段（``_frontend_to_condition_dict`` 同样不翻译）
_DECOMPRESS_MODE_FIELDS = (
    ('metering', 'pre_decompress_mode', 'pre_met_decomp_mode'),
    ('metering', 'post_decompress_mode', 'pst_met_decomp_mode'),
)

#: 工艺字段白名单（83 个 flat 字段，与前端 parameterTransform.ts 的 PROCESS_FLAT_FIELDS 同口径）
#: —— 人工修正只允许改这批字段；元数据（parameter_no / param_source / seq_idx 等）不接受前端传入
_PROCESS_FLAT_FIELDS = (
    'inj_stg', 'inj_t', 'inj_dly_t', 'cool_t',
    *[f'inj_spd_{i}' for i in range(1, 7)],
    *[f'inj_pres_{i}' for i in range(1, 7)],
    *[f'inj_pos_{i}' for i in range(1, 7)],
    'vps_mode', 'vps_pos', 'vps_t', 'vps_pres', 'vps_spd',
    'hold_stg',
    *[f'hold_pres_{i}' for i in range(1, 6)],
    *[f'hold_spd_{i}' for i in range(1, 6)],
    *[f'hold_t_{i}' for i in range(1, 6)],
    'met_stg', 'met_lim_t', 'met_end_pos',
    *[f'met_pres_{i}' for i in range(1, 5)],
    *[f'met_rot_spd_{i}' for i in range(1, 5)],
    *[f'met_back_pres_{i}' for i in range(1, 5)],
    *[f'met_pos_{i}' for i in range(1, 5)],
    'pre_met_decomp_mode', 'pre_met_decomp_pres', 'pre_met_decomp_spd',
    'pre_met_decomp_t', 'pre_met_decomp_dist',
    'pst_met_decomp_mode', 'pst_met_decomp_pres', 'pst_met_decomp_spd',
    'pst_met_decomp_t', 'pst_met_decomp_dist',
    'brl_temp_stg', 'noz_temp',
    *[f'brl_temp_{i}' for i in range(1, 10)],
)

#: 白名单的集合形式（合并人工修正时做 O(1) 判定）
_PROCESS_FLAT_FIELD_SET = frozenset(_PROCESS_FLAT_FIELDS)


# ============================================================
# 工具函数
# ============================================================

def _is_valid_number(val: Any) -> bool:
    """检查是否为有效数值（None / 非数值 / NaN 都算无效）。"""
    if val is None or isinstance(val, bool):
        return False
    if not isinstance(val, (int, float)):
        return False
    return val == val


def _get_drive_type_category(drive_system: Optional[str]) -> str:
    """驱动方式归类：``"electric"`` | ``"hydraulic"``。

    识别不出时按液压处理 —— 计量压力等分支里液压口径更保守。
    """
    if not drive_system:
        return 'hydraulic'

    if any(kw in drive_system for kw in ('电动机', '全电')):
        return 'electric'
    if any(kw in drive_system for kw in ('液压机', '油压', '油电混', '电动/油压')):
        return 'hydraulic'

    return 'hydraulic'


def _round(value: Optional[float], digits: int = 2) -> Optional[float]:
    """数值规整（无效值原样返回 None）。"""
    if not _is_valid_number(value):
        return None
    return round(float(value), digits)


def _convert_ratio_value(
    input_val: Optional[float],
    curr_unit: Dict[str, Any],
    conv_unit: Dict[str, Any],
    max_set_key: str,
    max_key: str,
) -> Optional[float]:
    """通用比例转换（压力、速度、背压等需双重归一化的参数）。

    口径：``源值 × (目标可设定上限 ÷ 源可设定上限) × (源设备极限 ÷ 目标设备极限)``
    —— 前一项把「设定比例」搬过去，后一项把「设备能力」差异补回来。
    任一侧缺数据 ⇒ 不换算（返回 None），不臆造数值。
    """
    if not _is_valid_number(input_val):
        return None

    curr_max_set = curr_unit.get(max_set_key)
    curr_max = curr_unit.get(max_key)
    conv_max_set = conv_unit.get(max_set_key)
    conv_max = conv_unit.get(max_key)

    if not all(_is_valid_number(v) for v in (curr_max_set, curr_max, conv_max_set, conv_max)):
        return None
    if curr_max_set == 0 or conv_max == 0:
        return None

    ratio = (conv_max_set / curr_max_set) * (curr_max / conv_max)
    return _round(input_val * ratio)


def _convert_position_by_screw(
    input_val: Optional[float],
    curr_unit: Dict[str, Any],
    conv_unit: Dict[str, Any],
) -> Optional[float]:
    """螺杆面积比转换（位置类参数）。

    口径：位置与螺杆截面积成反比 ⇒ ``源位置 × (源螺杆直径 ÷ 目标螺杆直径)²``。
    """
    if not _is_valid_number(input_val):
        return None

    curr_d = curr_unit.get('screw_diameter')
    conv_d = conv_unit.get('screw_diameter')

    if not _is_valid_number(curr_d) or not _is_valid_number(conv_d) or conv_d == 0:
        return None

    return _round(input_val * (curr_d ** 2) / (conv_d ** 2))


def _convert_screw_rotation(
    input_val: Optional[float],
    curr_unit: Dict[str, Any],
    conv_unit: Dict[str, Any],
) -> Optional[float]:
    """螺杆转速转换。

    口径：线速度守恒（周长 × 转速）叠加设备转速上下限的归一化。
    """
    if not _is_valid_number(input_val):
        return None

    curr_d = curr_unit.get('screw_diameter')
    curr_max_set = curr_unit.get('max_set_screw_rotation_speed')
    curr_max = curr_unit.get('max_screw_rotation_speed')
    conv_d = conv_unit.get('screw_diameter')
    conv_max_set = conv_unit.get('max_set_screw_rotation_speed')
    conv_max = conv_unit.get('max_screw_rotation_speed')

    if not all(_is_valid_number(v) for v in (
        curr_d, curr_max_set, curr_max, conv_d, conv_max_set, conv_max,
    )):
        return None
    if conv_d == 0 or conv_max == 0:
        return None

    ratio = (curr_d / conv_d) * (conv_max_set / curr_max_set) * (curr_max / conv_max)
    return _round(input_val * ratio)


def _pick_row(table_data: Any, label: str) -> List[Any]:
    """按 label 取表格行（前端嵌套结构里表格行靠 label 定位，不靠下标）。"""
    if not isinstance(table_data, list):
        return []
    for row in table_data:
        if isinstance(row, dict) and row.get('label') == label:
            sections = row.get('sections')
            return sections if isinstance(sections, list) else []
    return []


def _source_slot(row: List[Any], index: int, origin_stage: int) -> Any:
    """取源参数的某一槽位值。

    超出源生效段数（``origin_stage``）或源数组长度 ⇒ 返回 ``None``
    —— 段数之外的槽位不是设定值，不参与换算。
    """
    if index >= origin_stage or index >= len(row):
        return None
    return row[index]


def _merge_manual_parameter(
    base: Dict[str, Any],
    override: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """把前端人工修正的工艺参数合并进换算结果。

    合并语义：**部分覆盖** —— 前端只传自己改过的字段；未出现的字段沿用换算结果。
    非白名单字段（元数据等）忽略并记日志，避免误传污染落库数据。
    空串 / None 归一为 None（表示「该段不设定」）。
    """
    if not override:
        return dict(base)

    merged = dict(base)
    for key, value in override.items():
        if key not in _PROCESS_FLAT_FIELD_SET:
            _logger.warning('transplant 忽略非工艺字段的人工修正: %s', key)
            continue
        if value is None or (isinstance(value, str) and not value.strip()):
            merged[key] = None
        else:
            merged[key] = value
    return merged


def _apply_source_override(parameter: Any, override: Optional[Dict[str, Any]]) -> Any:
    """把人工修正的源参数合并进源参数（返回只读替身，**不写库**）。

    源侧修正落在**换算输入**上 ⇒ 换算按页面改过的源参数进行。
    返回 ``SimpleNamespace``（只带 83 个工艺字段）——
    下游 ``_condition_to_frontend_payload`` 只读这些字段，不需要 ORM 实例。
    """
    if not override:
        return parameter

    base = {field: getattr(parameter, field, None) for field in _PROCESS_FLAT_FIELDS}
    merged = _merge_manual_parameter(base, override)
    return SimpleNamespace(**{field: merged.get(field) for field in _PROCESS_FLAT_FIELDS})


def _unit_context(unit: Any) -> Dict[str, Any]:
    """射台 ORM 实例 → 换算用的能力 dict（键名 = ORM 字段名）。"""
    if unit is None:
        return {}
    return {field: getattr(unit, field, None) for field in _UNIT_LIMIT_FIELDS}


# ============================================================
# 各工艺段转换
# ============================================================

def _transplant_injection(origin_inj, origin_unit, target_unit):
    """转换注射参数。

    【注意】sections 恒为 6 槽（前端嵌套结构按固定下标取段位）⇒ 实际生效段数
    由 ``stage`` 表达；超出源段数或超出目标机台段数的槽位留空。
    """
    max_stage = target_unit.get('max_injection_stages') or _INJECTION_SLOTS
    origin_stage = origin_inj.get('stage') or 1
    stage = min(origin_stage, max_stage)

    src_pres = _pick_row(origin_inj.get('table_data'), '压力')
    src_spd = _pick_row(origin_inj.get('table_data'), '速度')
    src_pos = _pick_row(origin_inj.get('table_data'), '位置')

    new_pres, new_spd, new_pos = [], [], []
    for i in range(_INJECTION_SLOTS):
        if i >= stage:
            new_pres.append(None)
            new_spd.append(None)
            new_pos.append(None)
            continue
        new_pres.append(_convert_ratio_value(
            _source_slot(src_pres, i, origin_stage),
            origin_unit, target_unit,
            'max_set_injection_pressure', 'max_injection_pressure',
        ))
        new_spd.append(_convert_ratio_value(
            _source_slot(src_spd, i, origin_stage),
            origin_unit, target_unit,
            'max_set_injection_speed', 'max_injection_speed',
        ))
        new_pos.append(_convert_position_by_screw(
            _source_slot(src_pos, i, origin_stage),
            origin_unit, target_unit,
        ))

    return {
        'stage': stage,
        'max_stage': max_stage,
        'table_data': [
            {'label': '压力', 'unit': 'MPa', 'sections': new_pres},
            {'label': '速度', 'unit': 'mm/s', 'sections': new_spd},
            {'label': '位置', 'unit': 'mm', 'sections': new_pos},
        ],
        # 时间类参数不随机台换算（注射时间 / 延时 / 冷却时间由工艺节拍决定）
        'injection_time': origin_inj.get('injection_time'),
        'delay_time': origin_inj.get('delay_time'),
        'cooling_time': origin_inj.get('cooling_time'),
    }


def _transplant_vp_switch(origin_vp, origin_unit, target_unit):
    """转换 VP 切换参数。"""
    return {
        'mode': origin_vp.get('mode'),
        'position': _convert_position_by_screw(
            origin_vp.get('position'), origin_unit, target_unit),
        'time': origin_vp.get('time'),
        'pressure': _convert_ratio_value(
            origin_vp.get('pressure'), origin_unit, target_unit,
            'max_set_injection_pressure', 'max_injection_pressure',
        ),
        'velocity': _convert_ratio_value(
            origin_vp.get('velocity'), origin_unit, target_unit,
            'max_set_injection_speed', 'max_injection_speed',
        ),
    }


def _transplant_holding(origin_holding, origin_unit, target_unit):
    """转换保压参数。

    【注意】sections 恒为 5 槽；实际生效段数由 ``stage`` 表达。
    """
    max_stage = target_unit.get('max_holding_stages') or _HOLDING_SLOTS
    origin_stage = origin_holding.get('stage') or 1
    stage = min(origin_stage, max_stage)

    src_pres = _pick_row(origin_holding.get('table_data'), '压力')
    src_time = _pick_row(origin_holding.get('table_data'), '时间')

    # 保压速度取目标机台可设定上限的 30%（经验口径：保压段不追求速度）
    target_hold_speed = target_unit.get('max_set_holding_speed')
    hold_speed = _round(target_hold_speed * 0.3) if _is_valid_number(target_hold_speed) else None

    new_pres, new_spd, new_time = [], [], []
    for i in range(_HOLDING_SLOTS):
        if i >= stage:
            new_pres.append(None)
            new_spd.append(None)
            new_time.append(None)
            continue
        new_pres.append(_convert_ratio_value(
            _source_slot(src_pres, i, origin_stage),
            origin_unit, target_unit,
            'max_set_holding_pressure', 'max_holding_pressure',
        ))
        new_spd.append(hold_speed)
        new_time.append(_source_slot(src_time, i, origin_stage))

    return {
        'stage': stage,
        'max_stage': max_stage,
        'table_data': [
            {'label': '压力', 'unit': 'MPa', 'sections': new_pres},
            {'label': '速度', 'unit': 'mm/s', 'sections': new_spd},
            {'label': '时间', 'unit': 's', 'sections': new_time},
        ],
    }


def _transplant_metering(origin_metering, origin_drive, origin_unit,
                         target_drive, target_unit):
    """转换计量参数。

    【注意】sections 恒为 4 槽；实际生效段数由 ``stage`` 表达。
    """
    max_stage = target_unit.get('max_metering_stages') or _METERING_SLOTS
    origin_stage = origin_metering.get('stage') or 1
    stage = min(origin_stage, max_stage)

    src_pres = _pick_row(origin_metering.get('table_data'), '压力')
    src_rot_spd = _pick_row(origin_metering.get('table_data'), '螺杆转速')
    src_back_pres = _pick_row(origin_metering.get('table_data'), '背压')
    src_pos = _pick_row(origin_metering.get('table_data'), '位置')

    # 计量压力：电驱 → 液压时液压回路无法按比例复现，取目标设备极限的 75%
    target_max_metering_pres = target_unit.get('max_metering_pressure')
    electric_to_hydraulic = origin_drive == 'electric' and target_drive == 'hydraulic'

    new_pres, new_rot_spd, new_back_pres, new_pos = [], [], [], []
    for i in range(_METERING_SLOTS):
        if i >= stage:
            new_pres.append(None)
            new_rot_spd.append(None)
            new_back_pres.append(None)
            new_pos.append(None)
            continue
        src = _source_slot(src_pres, i, origin_stage)
        if electric_to_hydraulic:
            new_pres.append(
                _round(target_max_metering_pres * 0.75)
                if _is_valid_number(target_max_metering_pres) else None
            )
        elif origin_drive == 'hydraulic' and target_drive == 'hydraulic':
            new_pres.append(_convert_ratio_value(
                src, origin_unit, target_unit,
                'max_set_metering_pressure', 'max_metering_pressure',
            ))
        else:
            new_pres.append(None)

        new_rot_spd.append(_convert_screw_rotation(
            _source_slot(src_rot_spd, i, origin_stage),
            origin_unit, target_unit,
        ))
        new_back_pres.append(_convert_ratio_value(
            _source_slot(src_back_pres, i, origin_stage),
            origin_unit, target_unit,
            'max_set_metering_back_pressure', 'max_metering_back_pressure',
        ))
        new_pos.append(_convert_position_by_screw(
            _source_slot(src_pos, i, origin_stage),
            origin_unit, target_unit,
        ))

    # 松退（储前 / 储后）
    src_decomp = origin_metering.get('decompress_table_data') or []
    new_decomp = []
    for idx in range(2):
        item = src_decomp[idx] if idx < len(src_decomp) else {}
        item = item if isinstance(item, dict) else {}
        new_decomp.append({
            'label': '储前' if idx == 0 else '储后',
            'pressure': _convert_ratio_value(
                item.get('pressure'), origin_unit, target_unit,
                'max_set_decompression_pressure', 'max_decompression_pressure',
            ),
            'velocity': _convert_ratio_value(
                item.get('velocity'), origin_unit, target_unit,
                'max_set_decompression_speed', 'max_decompression_speed',
            ),
            'distance': _convert_position_by_screw(
                item.get('distance'), origin_unit, target_unit),
            'time': item.get('time'),
        })

    return {
        'stage': stage,
        'max_stage': max_stage,
        'table_data': [
            {'label': '压力', 'unit': 'MPa', 'sections': new_pres},
            {'label': '螺杆转速', 'unit': 'rpm', 'sections': new_rot_spd},
            {'label': '背压', 'unit': 'MPa', 'sections': new_back_pres},
            {'label': '位置', 'unit': 'mm', 'sections': new_pos},
        ],
        'pre_decompress_mode': origin_metering.get('pre_decompress_mode'),
        'post_decompress_mode': origin_metering.get('post_decompress_mode'),
        'decompress_table_data': new_decomp,
        'delay_time': origin_metering.get('delay_time'),
        'ending_position': _convert_position_by_screw(
            origin_metering.get('ending_position'), origin_unit, target_unit),
    }


def _transplant_barrel_temperature(origin_temp, target_unit):
    """转换料筒温度。

    【注意】前端嵌套结构里 ``sections[0]`` 是**喷嘴温度**，``sections[1..9]``
    才是料筒 1~9 段；``stage``（档数）含喷嘴这一档 ⇒ 料筒段数 = 档数 - 1。

    目标温控区不足时：料筒段线性内插收敛（首段 → 末段铺满目标可用段数）。
    """
    max_stage = target_unit.get('max_temperature_control_zones') or _BARREL_TEMP_SLOTS
    origin_stage = origin_temp.get('stage') or 1
    stage = min(origin_stage, max_stage)

    src_sections = _pick_row(origin_temp.get('table_data'), '温度')
    nozzle_temp = src_sections[0] if src_sections else None

    # 源料筒段（去掉喷嘴那一档）
    src_barrel = list(src_sections[1:])
    src_barrel_count = max(origin_stage - 1, 0)
    src_barrel = src_barrel[:src_barrel_count]

    # 目标料筒段数 = 目标档数 - 1（至少 0）
    target_barrel_count = max(stage - 1, 0)
    target_barrel: List[Optional[float]] = [None] * (_BARREL_TEMP_SLOTS - 1)

    if src_barrel and target_barrel_count > 0:
        if len(src_barrel) <= target_barrel_count:
            # 段数够：原样搬过来
            for i in range(target_barrel_count):
                target_barrel[i] = src_barrel[i] if i < len(src_barrel) else None
        else:
            # 段数不够：从源首段到源末段线性内插到目标可用段数
            start_temp = src_barrel[0]
            end_temp = src_barrel[len(src_barrel) - 1]
            if _is_valid_number(start_temp) and _is_valid_number(end_temp):
                span = target_barrel_count - 1
                for i in range(target_barrel_count):
                    ratio = (i / span) if span > 0 else 0.0
                    target_barrel[i] = _round(
                        start_temp + (end_temp - start_temp) * ratio, 1)

    sections = [nozzle_temp] + target_barrel
    return {
        'stage': stage,
        'max_stage': max_stage,
        'table_data': [
            {'label': '温度', 'unit': '℃', 'sections': sections},
        ],
    }


# ============================================================
# 换算主函数（纯计算，不碰数据库）
# ============================================================

def transplant_process(
    origin_setting: Dict[str, Any],
    origin_unit: Dict[str, Any],
    origin_drive: str,
    target_unit: Dict[str, Any],
    target_drive: str,
) -> Dict[str, Any]:
    """源参数（前端嵌套结构）→ 目标参数（前端嵌套结构）。

    Args:
        origin_setting: 源参数的前端嵌套结构（``setting_process``）。
        origin_unit: 源射台能力 dict（键名 = ORM 字段名）。
        origin_drive: 源机驱动方式（``electric`` / ``hydraulic``）。
        target_unit: 目标射台能力 dict。
        target_drive: 目标机驱动方式。

    Returns:
        目标参数的前端嵌套结构。
    """
    return {
        'injection': _transplant_injection(
            origin_setting.get('injection') or {},
            origin_unit, target_unit,
        ),
        'vp_switch': _transplant_vp_switch(
            origin_setting.get('vp_switch') or {},
            origin_unit, target_unit,
        ),
        'holding': _transplant_holding(
            origin_setting.get('holding') or {},
            origin_unit, target_unit,
        ),
        'metering': _transplant_metering(
            origin_setting.get('metering') or {},
            origin_drive, origin_unit,
            target_drive, target_unit,
        ),
        'barrel_temperature': _transplant_barrel_temperature(
            origin_setting.get('barrel_temperature') or {},
            target_unit,
        ),
    }


def _nested_to_flat(setting_process: Dict[str, Any]) -> Dict[str, Any]:
    """前端嵌套结构 → ORM 扁平字段（含段数与松退模式这两组「结构字段」）。"""
    flat = _frontend_to_condition_dict(setting_process)

    for section, key, flat_key in _STAGE_FIELDS:
        value = (setting_process.get(section) or {}).get(key)
        if value is not None:
            flat[flat_key] = value

    for section, key, flat_key in _DECOMPRESS_MODE_FIELDS:
        value = (setting_process.get(section) or {}).get(key)
        if value is not None:
            flat[flat_key] = value

    return flat


# ============================================================
# 上下文加载
# ============================================================

def _load_source_context(source_parameter_id: int, company_id: Optional[int]):
    """加载源工艺参数 + 源条件 + 源射台规格。"""
    parameter = (
        ProcessParameter.objects
        .select_related(
            'process_condition__mold',
            'process_condition__injection_machine',
            'process_condition__polymer',
        )
        .filter(id=source_parameter_id, is_deleted=False)
        .first()
    )
    if parameter is None:
        raise BizException(
            ERROR_PROCESS_PARAMETER_NOT_FOUND,
            f'源工艺参数不存在: id={source_parameter_id}',
        )

    condition = parameter.process_condition
    if condition is None:
        raise BizException(
            ERROR_PROCESS_PARAMETER_NOT_FOUND,
            f'源工艺参数未挂工艺条件: parameter_id={source_parameter_id}',
        )

    if (company_id is not None
            and parameter.company_id is not None
            and parameter.company_id != company_id):
        raise BizException(
            ERROR_ACCESS_DENIED,
            f'无权访问其他公司的工艺参数: parameter_id={source_parameter_id}',
        )

    source_machine = condition.injection_machine
    source_unit = None
    if source_machine is not None:
        units = list(source_machine.injection_units.all())
        index = condition.injection_index or 0
        if index < len(units):
            source_unit = units[index]
        else:
            _logger.warning(
                '源 condition(id=%s) 的 injection_index=%s 超出机台(id=%s) 射台数(%s)',
                condition.id, index, source_machine.id, len(units),
            )

    return parameter, condition, source_machine, source_unit


def _load_target_context(target_machine_id: int, target_injection_index: int):
    """加载目标机台 + 目标射台规格。"""
    target_machine = (
        InjectionMoldingMachine.objects
        .filter(id=target_machine_id, is_deleted=False)
        .first()
    )
    if target_machine is None:
        raise BizException(
            ERROR_MACHINE_NOT_FOUND, f'目标注塑机不存在: id={target_machine_id}')

    units = list(target_machine.injection_units.all())
    if not units:
        raise BizException(
            ERROR_MACHINE_UNIT_MISSING,
            f'目标注塑机未配置射台: machine_id={target_machine_id}',
        )
    if target_injection_index < 0 or target_injection_index >= len(units):
        raise BizException(
            ERROR_MACHINE_INJECTION_INDEX_OUT_OF_RANGE,
            f'目标射台序号越界: index={target_injection_index}, '
            f'该机台共 {len(units)} 个射台',
        )

    return target_machine, units[target_injection_index]


def _build_target_limits_context(target_machine, target_unit) -> Dict[str, Any]:
    """目标机台能力上下文（限值守卫用，键名 = ORM 字段名）。"""
    context = _unit_context(target_unit)
    context['drive_system'] = getattr(target_machine, 'drive_system', None)
    return context


def _run_transplant(
    source_parameter_id: int,
    target_machine_id: int,
    target_injection_index: int,
    company_id: Optional[int] = None,
    source_parameter: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """换算主流程（纯计算）：取上下文 → 换算 → 守卫体检。

    Returns:
        ``(result, context)``

        - ``result``：可 JSON 序列化的对外载荷
          （``{parameter, setting_process, over_limits, check_report, source, target}``）
        - ``context``：过程中的 ORM 对象与越限原始记录（仅供 service 层内部用，
          **不进响应**）
    """
    parameter, condition, source_machine, source_unit = _load_source_context(
        source_parameter_id, company_id)
    target_machine, target_unit = _load_target_context(
        target_machine_id, target_injection_index)

    origin_unit = _unit_context(source_unit)
    target_ctx = _build_target_limits_context(target_machine, target_unit)

    origin_setting = _condition_to_frontend_payload(
        _apply_source_override(parameter, source_parameter), source_unit)
    origin_drive = _get_drive_type_category(
        getattr(source_machine, 'drive_system', None))
    target_drive = _get_drive_type_category(
        getattr(target_machine, 'drive_system', None))

    setting_process = transplant_process(
        origin_setting=origin_setting,
        origin_unit=origin_unit,
        origin_drive=origin_drive,
        target_unit=target_ctx,
        target_drive=target_drive,
    )

    # 参数集自洽 → 精度规整（与 initialize / optimize 两条链路同一套处理）
    consistent = build_consistent_params(_nested_to_flat(setting_process))
    flat = quantize_params(consistent.values)

    # 越限体检：只报不拒（移植是「试算 → 人工确认」场景）
    upper_limits = to_upper_limits(build_limits(target_ctx))
    over_limit_items = detect_over_limits(flat, upper_limits)
    over_limits = [item.to_trace() for item in over_limit_items]
    check_report = judge_param_validity(flat, machine_limits=upper_limits)

    if over_limits:
        _logger.warning(
            'transplant 越限告警（不阻断）: source_parameter_id=%s → machine_id=%s ｜ %s',
            source_parameter_id, target_machine_id, over_limits,
        )

    result = {
        'parameter': flat,
        'setting_process': setting_process,
        'over_limits': over_limits,
        'check_report': {
            'ok': check_report.ok,
            'summary': check_report.summary(),
        },
        'source': {
            'condition_id': condition.id,
            'parameter_id': parameter.id,
            'machine_id': getattr(source_machine, 'id', None),
            'injection_index': condition.injection_index or 0,
            'screw_diameter': origin_unit.get('screw_diameter'),
            'drive_system': getattr(source_machine, 'drive_system', None),
            'max_injection_stroke': origin_unit.get('max_injection_stroke'),
        },
        'target': {
            'machine_id': target_machine.id,
            'injection_index': target_injection_index,
            'screw_diameter': target_ctx.get('screw_diameter'),
            'drive_system': getattr(target_machine, 'drive_system', None),
            'max_injection_stroke': target_ctx.get('max_injection_stroke'),
            'model': getattr(target_machine, 'model', None),
            'device_no': getattr(target_machine, 'device_no', None),
        },
    }

    context = {
        'parameter': parameter,
        'condition': condition,
        'source_machine': source_machine,
        'source_unit': source_unit,
        'target_machine': target_machine,
        'target_unit': target_unit,
        'target_ctx': target_ctx,
        'over_limit_items': over_limit_items,
    }

    return result, context


# ============================================================
# 公开入口
# ============================================================

def transplant_process_parameter(
    source_parameter_id: int,
    target_machine_id: int,
    target_injection_index: int = 0,
    company_id: Optional[int] = None,
    source_parameter: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """工艺移植 —— 纯换算（不落库）。

    Args:
        source_parameter_id: 源工艺参数 ID（ProcessParameter.id）。
        target_machine_id: 目标注塑机 ID。
        target_injection_index: 目标射台序号（0-based）。
        company_id: 当前租户（跨租户访问校验）。
        source_parameter: 页面人工修正后的源参数（flat 字段名 → 值），**部分覆盖**
            库里的档案参数；换算按修正后的源参数进行。

    Returns:
        ``{parameter, setting_process, over_limits, check_report, source, target}``
        —— ``parameter`` 为 ORM 扁平字段（前端 ``parameterFromFlat`` 可直接还原）。
    """
    result, _ = _run_transplant(
        source_parameter_id=source_parameter_id,
        target_machine_id=target_machine_id,
        target_injection_index=target_injection_index,
        company_id=company_id,
        source_parameter=source_parameter,
    )
    return result


def transplant_and_save(
    source_parameter_id: int,
    target_machine_id: int,
    target_injection_index: int = 0,
    company_id: Optional[int] = None,
    organization_id: Optional[int] = None,
    strict: bool = False,
    source_parameter: Optional[Dict[str, Any]] = None,
    target_parameter: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """工艺移植 —— 换算 + 落库（新建工艺条件 + 首轮工艺参数）。

    落库语义：
    - 工艺条件：模具 / 材料 / 射次沿用源工艺；注塑机与射台换成目标机台；
      ``origin_type='process_transplant'``、``status='draft'``
    - 来源追溯：``process_context`` 记录源 condition / parameter 与目标机台
    - 工艺参数：``param_source='process_transplant'``，同步建一条 pending 试模记录

    Args:
        strict: True ⇒ 换算结果超出目标机台可设定上限即报错（不落库）；
            False（默认）⇒ 只在响应里列出越限项，允许人工改后保存。
        source_parameter: 页面人工修正后的源参数（flat 字段名 → 值），**部分覆盖**
            库里的档案参数；换算按修正后的源参数进行。
        target_parameter: 页面人工修正后的目标参数（flat 字段名 → 值），**部分覆盖**
            换算结果；未出现的字段沿用换算结果。落库值 = 人工修正后的值。

    Returns:
        ``{condition, parameter, over_limits, check_report, source, target}``
    """
    result, context = _run_transplant(
        source_parameter_id=source_parameter_id,
        target_machine_id=target_machine_id,
        target_injection_index=target_injection_index,
        company_id=company_id,
        source_parameter=source_parameter,
    )

    # 人工修正：合并进换算结果，并按修正后的值重跑精度规整 + 越限体检
    if target_parameter:
        merged = _merge_manual_parameter(result['parameter'], target_parameter)
        flat = quantize_params(merged)
        upper_limits = to_upper_limits(build_limits(context['target_ctx']))
        over_limit_items = detect_over_limits(flat, upper_limits)
        check_report = judge_param_validity(flat, machine_limits=upper_limits)
        result['parameter'] = flat
        result['over_limits'] = [item.to_trace() for item in over_limit_items]
        result['check_report'] = {
            'ok': check_report.ok,
            'summary': check_report.summary(),
        }
        context['over_limit_items'] = over_limit_items

    over_limit_items = context['over_limit_items']
    if strict and over_limit_items:
        raise BizException(
            ERROR_PROCESS_UNFIT_PARAM,
            format_unfit_param_message(over_limit_items),
        )

    condition = context['condition']
    target_machine = context['target_machine']

    mold = condition.mold
    polymer = condition.polymer
    if mold is None:
        raise BizException(ERROR_DATA_NOT_FOUND, '源工艺条件缺少模具信息，无法移植')
    if polymer is None:
        raise BizException(ERROR_DATA_NOT_FOUND, '源工艺条件缺少材料信息，无法移植')

    with transaction.atomic():
        # 快照按**目标机台**的最新 masterdata 重建（不沿用源机台的旧快照）
        mold_snapshot = _build_mold_snapshot(mold, shot_index=condition.shot_index or 0)
        machine_snapshot = _build_machine_snapshot(
            target_machine, injection_index=target_injection_index)
        polymer_snapshot = _build_polymer_snapshot(polymer)
        snapshot = _build_process_context_snapshot(
            mold_snapshot=mold_snapshot,
            machine_snapshot=machine_snapshot,
            polymer_snapshot=polymer_snapshot,
            process_set={},
            shot_index=condition.shot_index or 0,
            injection_index=target_injection_index,
        )

        call_context = {
            'interface': 'transplant',
            'source_condition_id': condition.id,
            'source_parameter_id': source_parameter_id,
            'source_machine_id': result['source'].get('machine_id'),
            'target_machine_id': target_machine_id,
            'target_injection_index': target_injection_index,
        }

        new_condition = ProcessCondition.objects.create(
            condition_no=_auto_condition_no(mold.id, condition.shot_index or 0),
            status='draft',
            origin_type=_TRANSPLANT_ORIGIN_TYPE,
            mold_id=mold.id,
            shot_index=condition.shot_index or 0,
            injection_machine_id=target_machine_id,
            injection_index=target_injection_index,
            polymer_id=polymer.id,
            process_context=call_context,
            process_context_snapshot=snapshot,
            company_id=company_id,
            organization_id=organization_id,
        )

        new_parameter = ProcessParameter.objects.create(
            process_condition=new_condition,
            param_source=_TRANSPLANT_PARAM_SOURCE,
            **result['parameter'],
            company_id=company_id,
            organization_id=organization_id,
        )

        # 工艺参数 ↔ 试模记录 1:1（与初始化 / 复制链路同一契约）
        TuningRecord.objects.create(
            process_parameter=new_parameter,
            defect_feedbacks=[],
            observations=[],
            result='pending',
            company_id=company_id,
            organization_id=organization_id,
        )

    result['condition'] = new_condition.to_dict()
    result['parameter'] = new_parameter.to_dict()
    _logger.info(
        'transplant 落库完成: source_parameter_id=%s → condition_id=%s, parameter_id=%s',
        source_parameter_id, new_condition.id, new_parameter.id,
    )
    return result
