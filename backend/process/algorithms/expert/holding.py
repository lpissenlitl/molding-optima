"""保压时间推导（独立可调用）。

**边界**：只推**保压时间**（单段基准值）—— 保压压力与保压速度各有各的路径
（保压压力走专家算法 / 规则库，保压速度走设备上限校验），不在本模块。

推导链：浇口凝固时间 × 浇口修正 × 流道修正 × 模温修正 × 结晶拉长 → 钳制。
物理依据：Fourier 热扩散 t ≈ h² / α_eff。

**入参全是产品 / 材料侧事实 + 系数配置，不含任何工艺参数**
⇒ 同一组输入恒得同一结果 ⇒ 「重新推理时该取哪份参数」的取值歧义不存在。

两处调用方：
    - 初始化：``AlgorithmEngine._derive_process``（推完注射后调用）
    - 优化：需要保压时间目标值时直接调用（如缩水场景的 ``hold_t_1``）
"""

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .helpers import get_thickness_bucket, parse_material_family

logger = logging.getLogger('engines.expert.initializer')


#: **多级保压系数** —— ``[压力系数, 速度系数, 时间系数]``，按保压段数索引。
#:
#: 段数不在表内时回落到「不超过该段数的最大档」（6 段 ⇒ 按 5 段切）。
MULTI_HOLD_COEF_MAP: Dict[int, List[List[float]]] = {
    2: [[1, 0.5], [1, 0.5], [0.5, 0.5]],
    3: [[1, 0.7, 0.4], [1, 0.7, 0.4], [0.3, 0.4, 0.3]],
    4: [[1, 0.75, 0.5, 0.25], [1, 0.75, 0.5, 0.25], [0.25, 0.25, 0.25, 0.25]],
    5: [[1, 0.8, 0.6, 0.4, 0.2], [1, 0.8, 0.6, 0.4, 0.2], [0.2, 0.2, 0.2, 0.2, 0.2]],
}


@dataclass(frozen=True)
class HoldingTimeInput:
    """保压时间推导的输入事实（产品 / 材料侧，与工艺参数无关）。

    Attributes:
        family: 材料大类（PP/PE/PET…）。
        max_thickness: 最大壁厚 [mm]（用于分壁厚档）。
        gate_type: 浇口类型（直浇口/点浇口/侧浇口/护耳式浇口）。
        runner_type: 流道类型（热流道/冷流道/热转冷）。
        runner_weight: 流道重量 [g]（流道类型缺失时反推流道类别）。
        mold_temp: 模温 [℃]（材料推荐模温）。
        thickness_bucket_override: 壁厚档精确值（材料级覆盖）。
        hold_time_override: 保压时间精确值（制品级覆盖，按壁厚档取值）。
        runner_pressure_factor: 流道修正精确值（制品级覆盖）。
    """

    family: str
    max_thickness: float
    gate_type: str
    runner_type: str
    runner_weight: float
    mold_temp: float
    thickness_bucket_override: Optional[str] = None
    hold_time_override: Optional[Mapping[str, Any]] = None
    runner_pressure_factor: Optional[float] = None


def get_runner_factor(
    runner_type: str,
    runner_weight: float,
    c_hold: Dict[str, Any],
    precise: Optional[float] = None,
) -> Tuple[float, str]:
    """获取流道修正因子（4 级兜底）。

    优先级：
    1. 第 1 级 - 制品级精确值（``precise``）
    2. 第 2 级 - runner_factor[runner_type]（枚举查表）
    3. 第 3 级 - runner_weight 推断（向后兼容老数据）
    4. 第 4 级 - 1.00（默认不修正）

    物理依据：
    - 热流道：流道始终熔融 → 无流道冷却收缩 → 保压可偏低
    - 冷流道：流道随制品冷却 → 流道收缩需保压补缩 → 保压需偏高
    - 热转冷：部分流道凝固（混合系统）→ 中位

    Args:
        runner_type: 流道类型（热流道/冷流道/热转冷）
        runner_weight: 流道重量 [g]（兜底推断）
        c_hold: holding 分组合并系数
        precise: 制品级精确值（无则 None）

    Returns:
        (runner_factor, level) 元组
        level ∈ {'precise', 'runner_type', 'inferred_hot', 'inferred_cold', 'default'}
    """
    from utils.constants import RUNNER_TYPE_HOT, RUNNER_TYPE_COLD, RUNNER_TYPE_HOT_TO_COLD  # noqa

    # ====== 第 1 级：制品级精确值 ======
    if precise is not None:
        return precise, 'precise'

    # ====== 第 2 级：枚举查表 ======
    runner_factor_map = c_hold.get('runner_factor', {
        RUNNER_TYPE_HOT: 0.95,
        RUNNER_TYPE_HOT_TO_COLD: 1.00,
        RUNNER_TYPE_COLD: 1.05,
    })
    if runner_type in runner_factor_map:
        return runner_factor_map[runner_type], 'runner_type'

    # ====== 第 3 级：runner_weight 推断（向后兼容老数据）======
    if runner_weight == 0:
        return 0.95, 'inferred_hot'      # runner_weight=0 → 热流道
    if runner_weight is not None and runner_weight > 0:
        return 1.05, 'inferred_cold'     # runner_weight>0 → 冷流道

    # ====== 第 4 级：默认不修正 ======
    return 1.00, 'default'


def get_family_gate_freeze_time(
    family: str,
    bucket: str,
    c_hold: Dict[str, Any],
    hold_time_override: Optional[Mapping[str, Any]] = None,
) -> Tuple[float, str]:
    """获取材料 × 壁厚浇口凝固时间（4 级兜底）。

    优先级：
    1. 第 1 级 - 制品级精确值（``hold_time_override[bucket]``）
    2. 第 2 级 - family_gate_freeze_time[family][bucket]（大类 × 桶查表）
    3. 第 3 级 - family_gate_freeze_time[family][medium]（同 family 中桶兜底）
    4. 第 4 级 - default_freeze_time[bucket]（材料未知兜底）

    物理依据：
    - 基于 Fourier 热扩散 t ≈ h²/α_eff
    - α_eff 来自材料手册 + 模具接触热阻综合
    - h 取典型浇口厚度：thin 0.8mm / medium 1.5mm / thick 3.0mm

    Args:
        family: 材料大类
        bucket: 壁厚档（'thin' / 'medium' / 'thick'）
        c_hold: holding 分组合并系数
        hold_time_override: 制品级精确值表（按壁厚档取值，无则 None）

    Returns:
        (freeze_time, level) 元组
        level ∈ {'precise', 'family_bucket', 'family_default_bucket', 'default'}
    """
    # ====== 第 1 级：制品级精确值 ======
    if isinstance(hold_time_override, dict):
        precise = hold_time_override.get(bucket)
        if precise is not None:
            return precise, 'precise'

    # ====== 第 2 级：按 family × bucket 查表 ======
    family_map = c_hold.get('family_gate_freeze_time', {})
    if family and family in family_map:
        fam_bucket = family_map[family].get(bucket)
        if fam_bucket is not None:
            return fam_bucket, 'family_bucket'
        # ====== 第 3 级：同 family 中桶兜底 ======
        fam_medium = family_map[family].get('medium')
        if fam_medium is not None:
            return fam_medium, 'family_default_bucket'

    # ====== 第 4 级：未知材料兜底 ======
    default_map = c_hold.get(
        'default_freeze_time', {'thin': 5.3, 'medium': 18.8, 'thick': 75.0}
    )
    return default_map.get(bucket, 18.8), 'default'


def get_gate_factor_for_hold(gate_type: str, c_hold: Dict[str, Any]) -> float:
    """获取保压时间场景的浇口修正因子（4 档 + 默认）。

    与保压压力的 gate_factor **取值方向相反**：
    - 保压压力：直浇口 ×0.95（流阻小、压力可偏低）
    - 保压时间：直浇口 ×1.20（大浇口凝固慢、时间需偏长）

    物理依据：
    - 大浇口冷却时间长 → 凝固时窗大 → 保压时间长
    - 小浇口冷却时间短 → 凝固时窗小 → 保压时间短

    Args:
        gate_type: 浇口类型字符串
        c_hold: holding 分组合并系数

    Returns:
        gate_factor_hold ∈ {1.20, 1.05, 0.85, 0.70, 1.00}
    """
    gate_factor_map = c_hold.get('gate_factor_hold_time', {
        '直浇口': 1.20,
        '护耳式浇口': 1.05,
        '侧浇口': 0.85,
        '点浇口': 0.70,
    })
    return gate_factor_map.get(gate_type, 1.00)


def get_mold_temp_factor(mold_temp: float, c_hold: Dict[str, Any]) -> Tuple[float, str]:
    """获取模温修正因子（4 桶 + 默认）。

    物理依据：高模温拉长浇口凝固时窗（每 +20℃ 拉长 10~15%）

    Args:
        mold_temp: 模具温度 [℃]
        c_hold: holding 分组合并系数

    Returns:
        (mold_temp_factor, level) 元组
        level ∈ {'low', 'medium', 'high', 'ultra_high', 'default'}
    """
    temp_factor_map = c_hold.get('mold_temp_factor_hold_time', {
        'low': 0.95, 'medium': 1.00, 'high': 1.10, 'ultra_high': 1.20,
    })
    if mold_temp <= 0:
        return temp_factor_map.get('medium', 1.00), 'default'
    if mold_temp <= 40:
        return temp_factor_map.get('low', 0.95), 'low'
    if mold_temp <= 80:
        return temp_factor_map.get('medium', 1.00), 'medium'
    if mold_temp <= 120:
        return temp_factor_map.get('high', 1.10), 'high'
    return temp_factor_map.get('ultra_high', 1.20), 'ultra_high'


def get_crystallinity_kick(family: str, c_hold: Dict[str, Any]) -> float:
    """获取结晶动力学拉长因子（仅半结晶 family 显著）。

    物理依据：半结晶在 Tg~Tm 中段结晶速率最高，拉长保压可促结晶
    - PET 1.80 长结晶窗口（酒瓶瓶盖长保压典型）
    - PA 1.40 含水扩散
    - POM 1.30 高结晶速率
    - PP/PE 1.10/1.05 结晶快
    - PC/PS/ABS/AS/PMMA 1.00 非结晶

    Args:
        family: 材料大类

    Returns:
        crystallinity_kick ∈ [1.00, 1.80]
    """
    kick_map = c_hold.get('crystallinity_kick', {
        'PET': 1.80, 'PBT': 1.50, 'PA': 1.40, 'POM': 1.30,
        'PP': 1.10, 'PE': 1.05,
        'PC': 1.00, 'PS': 1.00, 'ABS': 1.00, 'AS': 1.00, 'PMMA': 1.00,
    })
    return kick_map.get(family, 1.00)


def get_family_hold_time_max(family: str, c_hold: Dict[str, Any]) -> float:
    """获取 family 自适应保压时间上限（**关键**：移除 10s 硬上限）。

    物理依据：
    - 标准材料（PP/PE/PS/ABS/...）：30~60s（工艺上限）
    - 半结晶材料（PBT/PA）：120s（中长保压）
    - **PET：600s**（酒瓶瓶盖长保压典型 100~300s，支持上限合理设置 600s）
    - 未识别 family：300s（默认兜底，保守上限）

    Args:
        family: 材料大类
        c_hold: holding 分组合并系数

    Returns:
        family_hold_time_max [s]
    """
    max_map = c_hold.get('family_hold_time_max', {
        'PP': 30.0, 'PE': 30.0, 'PS': 60.0, 'ABS': 60.0, 'AS': 60.0, 'PMMA': 60.0,
        'PC': 60.0, 'POM': 60.0, 'PBT': 120.0, 'PA': 120.0,
        'PET': 600.0,
    })
    return max_map.get(family, c_hold.get('default_hold_time_max', 300.0))


def derive_holding_time(inp: HoldingTimeInput, coeffs: Mapping[str, Any]) -> float:
    """推保压时间（单段基准值）[s]。

    推导链：Fourier 热扩散 t ≈ h²/α_eff → family × thickness 基准
            × 浇口修正 × 流道修正 × 模温修正 × 结晶拉长
            → family 自适应上限钳制。

    Args:
        inp: 产品 / 材料侧输入事实
        coeffs: 分组合并系数（``holding`` / ``injection`` 两组会被读取）

    Returns:
        保压时间 [s]（已钳制到 [下限, family 上限]）
    """
    c_hold = coeffs.get('holding', {}) or {}
    c_inj = coeffs.get('injection', {}) or {}

    bucket, _ = get_thickness_bucket(
        inp.max_thickness, c_inj, inp.thickness_bucket_override,
    )
    freeze_t, freeze_level = get_family_gate_freeze_time(
        inp.family, bucket, c_hold, inp.hold_time_override,
    )
    gate_factor = get_gate_factor_for_hold(inp.gate_type, c_hold)
    runner_factor, runner_level = get_runner_factor(
        inp.runner_type, inp.runner_weight, c_hold, inp.runner_pressure_factor,
    )
    mold_temp_factor, mold_temp_level = get_mold_temp_factor(inp.mold_temp, c_hold)
    cryst_kick = get_crystallinity_kick(inp.family, c_hold)

    hold_time_raw = freeze_t * gate_factor * runner_factor * mold_temp_factor * cryst_kick
    hold_time_min_t = c_hold.get('hold_time_min', 2.0)
    hold_time_max_t = get_family_hold_time_max(inp.family, c_hold)
    hold_time = max(hold_time_min_t, min(hold_time_raw, hold_time_max_t))

    logger.debug(
        f"保压时间: family={inp.family or 'unknown'}, bucket={bucket}, "
        f"t_gf={freeze_t:.2f}s (level={freeze_level}), "
        f"gate_factor={gate_factor:.3f}, "
        f"runner_factor={runner_factor:.3f} (level={runner_level}), "
        f"mold_temp_factor={mold_temp_factor:.3f} (level={mold_temp_level}), "
        f"cryst_kick={cryst_kick:.3f}, "
        f"hold_time_raw={hold_time_raw:.2f}s → clamp to [{hold_time_min_t}, {hold_time_max_t}]s = {hold_time:.2f}s"
    )

    return hold_time


def build_holding_time_input(
    mold_info: Mapping[str, Any],
    polymer_info: Mapping[str, Any],
) -> HoldingTimeInput:
    """按产品 / 材料事实装配保压时间推导的输入。

    装配口径与初始化引擎一致 ⇒ 初始化与优化两条链路算出同一个值。

    Args:
        mold_info: 模具上下文（``max_thickness`` / ``gate_type`` /
            ``runner_type`` / ``runner_weight`` 等）。
        polymer_info: 材料上下文（``abbreviation`` /
            ``recommend_mold_temperature`` 等）。

    Returns:
        :class:`HoldingTimeInput`
    """
    return HoldingTimeInput(
        family=parse_material_family(polymer_info.get('abbreviation', '')),
        max_thickness=mold_info.get('max_thickness') or 0,
        gate_type=mold_info.get('gate_type', '其他'),
        runner_type=mold_info.get('runner_type', ''),
        runner_weight=mold_info.get('runner_weight') or 0,
        mold_temp=polymer_info['recommend_mold_temperature'],
        thickness_bucket_override=polymer_info.get('thickness_bucket_override'),
        hold_time_override=mold_info.get('hold_time_override'),
        runner_pressure_factor=mold_info.get('runner_pressure_factor'),
    )


def split_holding_time_steps(base_time: float, hold_stg: int) -> List[float]:
    """把单段保压基准时间按段数切分。

    段数不在系数表内时回落到「不超过该段数的最大档」⇒ 产出段数随之回落。

    **切分后取整到 2 位小数** —— 初始化侧输出统一 2 位小数，
    这里取整才能与初始化算出的各段值逐位相同。

    Args:
        base_time: 单段保压时间基准 [s]。
        hold_stg: 保压段数（1~5）。

    Returns:
        各段的保压时间 [s]（长度 = 实际段数）。
    """
    if hold_stg <= 1:
        return [round(base_time, 2)]
    stage = hold_stg
    if stage not in MULTI_HOLD_COEF_MAP:
        stage = max(k for k in MULTI_HOLD_COEF_MAP if k <= stage)
    time_coefs = MULTI_HOLD_COEF_MAP[stage][2]
    return [round(time_coefs[i] * base_time, 2) for i in range(stage)]


def derive_holding_time_steps(
    mold_info: Mapping[str, Any],
    polymer_info: Mapping[str, Any],
    hold_stg: int,
    coeffs: Mapping[str, Any],
) -> List[float]:
    """推保压时间并按段数切分（初始化与优化共用的入口）。

    Args:
        mold_info: 模具上下文。
        polymer_info: 材料上下文。
        hold_stg: 保压段数（1~5）。
        coeffs: 分组合并系数（``holding`` / ``injection`` 两组会被读取）。

    Returns:
        各段的保压时间 [s]（长度 = 实际段数）。
    """
    base_time = derive_holding_time(
        build_holding_time_input(mold_info, polymer_info), coeffs,
    )
    return split_holding_time_steps(base_time, hold_stg)

