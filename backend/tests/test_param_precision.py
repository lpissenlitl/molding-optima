"""工艺参数精度公共件的护栏。

参照系 = 精度口径（见 ``services/shared/param_precision.py``）：
「**机台的设定支持小数 ⇒ 所有工艺参数统一保留 2 位小数**」——
即「量还是那个量，只是小数位统一到 2 位，**不取整**」。

每条用例挂一个**独立于被测实现**的参照系（业务口径 / 落库一致性 / 可调档），
不抄实现细节。
"""

from process.services.shared.param_precision import (
    DEFAULT_PRECISION,
    PRECISION_BY_FAMILY,
    precision_for,
    quantize_params,
)


def test_all_families_keep_two_decimals():
    """参照系（统一口径）：机台设定支持小数 ⇒ 压力 / 速度 / 转速 / 温度
    与位置 / 时间**同档** —— 都保留 2 位，不因家族不同而另立标准。"""
    assert quantize_params({'inj_pres_1': 63.7}) == {'inj_pres_1': 63.7}
    assert quantize_params({'inj_spd_2': 60.4}) == {'inj_spd_2': 60.4}
    assert quantize_params({'met_rot_spd_1': 120.8}) == {'met_rot_spd_1': 120.8}
    assert quantize_params({'noz_temp': 220.6}) == {'noz_temp': 220.6}
    assert quantize_params({'brl_temp_3': 215.4}) == {'brl_temp_3': 215.4}
    assert quantize_params({'inj_pos_1': 357.29}) == {'inj_pos_1': 357.29}
    assert quantize_params({'vps_pres': 50.7}) == {'vps_pres': 50.7}
    assert quantize_params({'pre_met_decomp_dist': 3.456}) == {'pre_met_decomp_dist': 3.46}


def test_no_rounding_up_to_integer():
    """参照系（不改物理量）：规范化**不得取整** —— 压力 63.7 不能变成 64.0
    （取整会让第3层的方案目标与最终落库值差一档）。"""
    result = quantize_params({'inj_pres_1': 63.7, 'hold_spd_1': 30.2})

    assert result == {'inj_pres_1': 63.7, 'hold_spd_1': 30.2}
    assert result['inj_pres_1'] != 64.0


def test_third_decimal_is_rounded_away():
    """参照系（只规小数位）：第 3 位及以后按四舍五入规掉，量级不变。"""
    assert quantize_params({'inj_t': 1.234}) == {'inj_t': 1.23}
    # 取不贴二进制边界的值（12.005 的 double 实际略大于 12.005 ⇒ 会进位到 12.01）
    assert quantize_params({'hold_t_2': 12.004}) == {'hold_t_2': 12.0}


def test_single_decimal_value_is_not_promoted():
    """参照系（不越权）：算法层内部精度（如温度 1 位）**不被提升** ——
    量化只管「小数位不超过 2 位」，值是多少就是多少。"""
    assert quantize_params({'noz_temp': 225.5}) == {'noz_temp': 225.5}


def test_default_tier_applies_to_every_field():
    """参照系（统一口径）：没被任何规则覆盖的字段也走默认 2 位 ⇒
    新增字段不需要登记就能落库。"""
    assert DEFAULT_PRECISION == 2
    assert precision_for('some_new_float_field') == 2
    assert quantize_params({'some_new_float_field': 1.239}) == {'some_new_float_field': 1.24}


def test_no_family_tier_is_registered():
    """参照系（口径不倒退）：当前口径是「统一 2 位」⇒ **不得登记整数档**
    —— 防止有人把「压力 0 位」这类分档悄悄加回来。
    （将来按机台取档位时，登记 1 位 / 2 位都不违反本口径。）"""
    assert all(digits >= 2 for digits in PRECISION_BY_FAMILY.values())


def test_override_by_exact_field_name_wins_over_family_rule():
    """参照系（可调档）：个别字段可以单独改档 ⇒ 精确字段名压过族规则。"""
    result = quantize_params(
        {'inj_pres_1': 63.7, 'inj_pres_2': 63.7},
        overrides={'inj_pres_1': 0},
    )

    assert result == {'inj_pres_1': 64.0, 'inj_pres_2': 63.7}


def test_override_by_family_prefix_applies_to_every_segment():
    """参照系（可调档）：按族改档 ⇒ 该族所有段一起改（不必逐段列）。"""
    result = quantize_params(
        {'inj_pres_1': 63.7, 'inj_pres_2': 63.7},
        overrides={'inj_pres': 0},
    )

    assert result == {'inj_pres_1': 64.0, 'inj_pres_2': 64.0}


def test_override_takes_priority_over_the_default_tier():
    """参照系（可调档）：覆盖表整体压过默认档位。"""
    assert precision_for('inj_pos_1') == 2
    assert precision_for('inj_pos_1', overrides={'inj_pos': 1}) == 1
    assert quantize_params({'inj_pos_1': 357.294}, overrides={'inj_pos': 1}) == {'inj_pos_1': 357.3}


def test_non_numeric_values_are_kept_untouched():
    """参照系（非量不规整）：字符串 / None / 布尔不是「量」⇒ 原样保留。"""
    values = {'param_source': 'algorithm_init', 'inj_t': None, 'flag': True}
    result = quantize_params(values)

    assert result == values
    assert result is not values


def test_integer_values_keep_their_type():
    """参照系（档数不改型）：段数 / 模式是整数口径 ⇒ 不被规成浮点。"""
    result = quantize_params({'inj_stg': 3, 'vps_mode': 1})

    assert result == {'inj_stg': 3, 'vps_mode': 1}
    assert isinstance(result['inj_stg'], int)


def test_negative_zero_is_normalized():
    """参照系（落库一致性）：负零不能落库 —— 会渲染成 "-0" 干扰工艺员阅读。"""
    result = quantize_params({'inj_pos_1': -0.001})

    assert result['inj_pos_1'] == 0.0
    assert str(result['inj_pos_1']) == '0.0'


def test_quantization_does_not_mutate_the_input():
    """参照系（纯函数）：入参是上游刚算出的参数集 ⇒ 规整不反过来改它。"""
    values = {'inj_pres_1': 63.7}
    quantize_params(values)

    assert values == {'inj_pres_1': 63.7}
