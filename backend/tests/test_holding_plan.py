"""保压时间计划（优化链路的**保压目标值来源**）的护栏。

钉的是一条业务口径：**「优化补出来的保压时间」==「初始化开着保压算出来的保压时间」**。

两边同源，所以数值必须**逐位相同**：

- **原料同源** —— 优化侧取 optimize 自己的三维上下文（键 = ORM 属性名），
  初始化侧取 expert 口径（键 = 业务命名）；**键名不同、值同源**，
  只在 ``build_holding_plan`` 里对齐一次；
- **算式同一份** —— 都是 ``algorithms/expert/holding.py``。
"""
import pytest

from process.algorithms.expert.initializer import ProcessInitializer
from process.services.shared.holding_plan import build_holding_plan


# ---------------------------------------------------------------------------
# 初始化侧的原料（expert 口径的扁平 dict —— 与初始化链路的入参同形）
# ---------------------------------------------------------------------------

def _machine():
    """标准 100MPa/100mm/s 注塑机（初始化侧的机台上下文）。"""
    return {
        'screw_diameter': 40,
        'max_set_injection_pressure': 150.0,
        'max_set_injection_speed': 100.0,
        'max_set_holding_pressure': 100.0,
        'max_set_holding_speed': 100.0,
        'max_set_screw_rotation_speed': 150.0,
        'max_set_metering_pressure': 20.0,
        'max_set_metering_back_pressure': 20.0,
        'max_set_decompression_pressure': 100.0,
        'nozzle_type': '直通型',
        'power_method': '液压机',
        'drive_system': '液压机',
        'max_injection_stroke': 200.0,
    }


def _mold_info(**overrides):
    """初始化侧的模具上下文（expert 口径的扁平 dict）。"""
    mold = {
        'product_weight': 50.0,
        'runner_weight': 0.0,          # 热流道（runner_weight = 0）
        'runner_type': '热流道',
        'ave_thickness': 2.0,
        'max_thickness': 2.0,
        'max_length': 100.0,
        'gate_type': '侧浇口',
        'gate_shape': '圆形',
        'gate_radius': 1.5,
        'gate_length': 1.5,
        'gate_width': 5.0,
    }
    mold.update(overrides)
    return mold


def _polymer_info(**overrides):
    """初始化侧的材料上下文（expert 口径的扁平 dict）。"""
    material = {
        'abbreviation': 'ABS',
        'recommend_melt_temperature': 240.0,
        'recommend_shear_linear_speed': 160.0,
        'recommend_back_pressure': 15.0,
        'recommend_mold_temperature': 60.0,
        'melt_density': 0.95,
    }
    material.update(overrides)
    return material


# ---------------------------------------------------------------------------
# 优化侧的原料（optimize 口径 —— 键 = ORM 属性名，与初始化侧**值同源**）
# ---------------------------------------------------------------------------

def _optimize_mold_info(**overrides):
    """优化侧的模具上下文（optimize 口径）。

    与 ``_mold_info()`` 的对应关系（键名不同、值同源）：

    ==========================  ==========================
    optimize 侧（ORM 属性名）    初始化侧（业务命名）
    ==========================  ==========================
    ``max_wall_thickness``      ``max_thickness``
    ``total_product_weight``    ``product_weight``
    ``runner_weight``           ``runner_weight``
    ``runner_type``             ``runner_type``
    ``gate_type``               ``gate_type``
    ==========================  ==========================
    """
    mold = {
        'max_wall_thickness': 2.0,
        'ave_wall_thickness': 2.0,
        'total_product_weight': 50.0,
        'runner_weight': 0.0,
        'runner_type': '热流道',
        'gate_type': '侧浇口',
    }
    mold.update(overrides)
    return mold


def _optimize_polymer_info(**overrides):
    """优化侧的材料上下文（optimize 口径）。

    与 ``_polymer_info()`` 的对应关系：
    ``recommended_melt_temp`` ← ``recommend_melt_temperature``、
    ``recommended_mold_temp`` ← ``recommend_mold_temperature``。
    """
    polymer = {
        'abbreviation': 'ABS',
        'recommended_melt_temp': 240.0,
        'recommended_mold_temp': 60.0,
    }
    polymer.update(overrides)
    return polymer


def _init_steps(hold_stg=2):
    """初始化侧算出的各段保压时间（``with_holding=True``）。

    参照系：``ProcessInitializer.derive`` → ``params.process.hold_time_steps``。
    """
    init = ProcessInitializer(
        mold_info=_mold_info(),
        machine_info=_machine(),
        polymer_info=_polymer_info(),
        process_set={'with_holding': True, 'hold_stg': hold_stg},
    )
    return list(init.derive().process.hold_time_steps)


# ---------------------------------------------------------------------------
# 口径：计划各段 == 初始化各段
# ---------------------------------------------------------------------------

def test_plan_matches_initialization_hold_time():
    """**计划各段 == 初始化开着保压算出的各段** —— 两边同源同值。

    参照系：``holding_plan.build_holding_plan`` 的「算式与初始化同一份」。
    """
    plan = build_holding_plan(
        mold_info=_optimize_mold_info(),
        polymer_info=_optimize_polymer_info(),
        hold_stg=2,
    )

    assert plan is not None
    assert plan['hold_stg'] == 2
    assert plan['steps'] == _init_steps(hold_stg=2)
    # 各段之和 = 保压基线（段位切分不改变总量）
    assert plan['base_time'] == pytest.approx(sum(plan['steps']))


def test_plan_matches_initialization_single_stage():
    """**单段保压同样同值** —— 段数不同不影响「同源」这条口径。

    参照系：同上（段数只改切分，不改基线）。
    """
    plan = build_holding_plan(
        mold_info=_optimize_mold_info(),
        polymer_info=_optimize_polymer_info(),
        hold_stg=1,
    )

    assert plan is not None
    assert plan['hold_stg'] == 1
    assert plan['steps'] == _init_steps(hold_stg=1)


def test_plan_falls_back_to_available_stage_count():
    """**段数超出可用档 ⇒ 按最大可用档切** —— 段数不臆造。

    参照系：``holding.split_holding_time_steps`` 的「段数不在表内 ⇒ 回落可用档」。
    """
    plan = build_holding_plan(
        mold_info=_optimize_mold_info(),
        polymer_info=_optimize_polymer_info(),
        hold_stg=6,
    )

    assert plan is not None
    assert plan['hold_stg'] == 5
    assert plan['steps'] == _init_steps(hold_stg=6)


# ---------------------------------------------------------------------------
# 口径：原料不足就不算（缺数据不臆造）
# ---------------------------------------------------------------------------

def test_plan_is_none_without_wall_thickness():
    """**缺最大壁厚 ⇒ 不算** —— 壁厚是保压时间的基准输入，缺不得。"""
    assert build_holding_plan(
        mold_info=_optimize_mold_info(max_wall_thickness=None),
        polymer_info=_optimize_polymer_info(),
        hold_stg=2,
    ) is None


def test_plan_is_none_without_mold_temperature():
    """**缺材料推荐模温 ⇒ 不算** —— 模温是保压时间的修正因子之一，缺不得。"""
    assert build_holding_plan(
        mold_info=_optimize_mold_info(),
        polymer_info=_optimize_polymer_info(recommended_mold_temp=None),
        hold_stg=2,
    ) is None


def test_plan_is_none_on_empty_context():
    """**空原料 ⇒ 不算，也不抛异常** —— 缺数据不臆造保压时间。"""
    assert build_holding_plan(mold_info={}, polymer_info={}, hold_stg=2) is None
