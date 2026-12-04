r"""工艺移植换算口径护栏。

钉住 ``process.services.parameter_transplant`` 的换算口径与响应契约：

- 压力 / 速度 / 背压：按「HMI 可设定上限」归一化（源值 × 目标上限 ÷ 源上限，
  再补设备能力差）
- 位置类：螺杆面积比（源位置 × 源螺杆直径² ÷ 目标螺杆直径²）
- 螺杆转速：周长比 + 转速上下限归一
- 计量压力：电驱 → 液压取目标设备极限的 75%；液压 → 液压按归一化
- 保压速度：取目标机台「可设定保压速度」的 30%
- 料筒温度：目标温控区不足时线性内插收敛（喷嘴档不计料筒段数）
- 人工修正：源侧修正作为换算输入（部分覆盖）；非工艺字段被忽略
- 响应契约：``parameter`` 为 ORM 扁平字段；越限只报不拒，随响应返回

不查 DB：用 fake ORM 对象替换两个上下文加载函数。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_transplant_convert.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

from types import SimpleNamespace  # noqa: E402
from unittest.mock import patch  # noqa: E402

from process.services import parameter_transplant as pt  # noqa: E402

#: 工艺参数 ORM 字段全集（fake 参数对象用）
_PARAM_FIELDS = (
    "inj_stg", "inj_t", "inj_dly_t", "cool_t",
    "vps_mode", "vps_pos", "vps_t", "vps_pres", "vps_spd",
    "hold_stg", "met_stg", "brl_temp_stg",
    "pre_met_decomp_mode", "pre_met_decomp_pres", "pre_met_decomp_spd",
    "pre_met_decomp_t", "pre_met_decomp_dist",
    "pst_met_decomp_mode", "pst_met_decomp_pres", "pst_met_decomp_spd",
    "pst_met_decomp_t", "pst_met_decomp_dist",
    "met_lim_t", "met_end_pos", "noz_temp",
)
_PARAM_FIELDS += tuple("inj_spd_%d" % i for i in range(1, 7))
_PARAM_FIELDS += tuple("inj_pres_%d" % i for i in range(1, 7))
_PARAM_FIELDS += tuple("inj_pos_%d" % i for i in range(1, 7))
_PARAM_FIELDS += tuple("hold_pres_%d" % i for i in range(1, 6))
_PARAM_FIELDS += tuple("hold_spd_%d" % i for i in range(1, 6))
_PARAM_FIELDS += tuple("hold_t_%d" % i for i in range(1, 6))
_PARAM_FIELDS += tuple("met_pres_%d" % i for i in range(1, 5))
_PARAM_FIELDS += tuple("met_rot_spd_%d" % i for i in range(1, 5))
_PARAM_FIELDS += tuple("met_back_pres_%d" % i for i in range(1, 5))
_PARAM_FIELDS += tuple("met_pos_%d" % i for i in range(1, 5))
_PARAM_FIELDS += tuple("brl_temp_%d" % i for i in range(1, 10))


def _parameter(**overrides):
    """fake 工艺参数对象（未设字段一律 None）。"""
    values = {"id": 5}
    values.update({name: None for name in _PARAM_FIELDS})
    values.update(overrides)
    return SimpleNamespace(**values)


#: 射台上的 HMI 显示单位字段（``_condition_to_frontend_payload`` 要读）
_UNIT_DISPLAY_FIELDS = (
    "pressure_unit", "speed_unit", "position_unit", "time_unit",
    "back_pressure_unit", "screw_rotation_unit", "temperature_unit",
)


def _unit(**overrides):
    """fake 射台对象（能力字段名 = ORM 字段名）。"""
    values = {name: None for name in pt._UNIT_LIMIT_FIELDS}
    values.update({name: None for name in _UNIT_DISPLAY_FIELDS})
    values.update(overrides)
    return SimpleNamespace(**values)


#: 源机台：螺杆 20mm、可设定注射压力 100 / 设备极限 140
_SOURCE_UNIT = _unit(
    screw_diameter=20.0,
    max_set_injection_pressure=100.0,
    max_injection_pressure=140.0,
    max_set_injection_speed=200.0,
    max_injection_speed=250.0,
    max_set_holding_pressure=90.0,
    max_holding_pressure=120.0,
    max_set_holding_speed=40.0,
    max_holding_speed=60.0,
    max_set_metering_pressure=80.0,
    max_metering_pressure=110.0,
    max_set_screw_rotation_speed=200.0,
    max_screw_rotation_speed=300.0,
    max_set_metering_back_pressure=10.0,
    max_metering_back_pressure=20.0,
    max_set_decompression_pressure=15.0,
    max_decompression_pressure=25.0,
    max_set_decompression_speed=30.0,
    max_decompression_speed=50.0,
    max_injection_stroke=150.0,
    max_injection_stages=6,
    max_holding_stages=5,
    max_metering_stages=4,
    max_temperature_control_zones=10,
)

#: 目标机台：螺杆 25mm、可设定注射压力 80 / 设备极限 120
_TARGET_UNIT = _unit(
    screw_diameter=25.0,
    max_set_injection_pressure=80.0,
    max_injection_pressure=120.0,
    max_set_injection_speed=160.0,
    max_injection_speed=200.0,
    max_set_holding_pressure=70.0,
    max_holding_pressure=100.0,
    max_set_holding_speed=40.0,
    max_holding_speed=50.0,
    max_set_metering_pressure=60.0,
    max_metering_pressure=100.0,
    max_set_screw_rotation_speed=150.0,
    max_screw_rotation_speed=250.0,
    max_set_metering_back_pressure=8.0,
    max_metering_back_pressure=16.0,
    max_set_decompression_pressure=12.0,
    max_decompression_pressure=20.0,
    max_set_decompression_speed=25.0,
    max_decompression_speed=40.0,
    max_injection_stroke=120.0,
    max_injection_stages=6,
    max_holding_stages=5,
    max_metering_stages=4,
    max_temperature_control_zones=10,
)


def _source_parameter(**overrides):
    """源工艺参数默认值（1 段注射 / 1 段保压 / 1 段计量 / 5 档料温）。"""
    values = dict(
        inj_stg=1,
        inj_pres_1=50.0,
        inj_spd_1=100.0,
        inj_pos_1=10.0,
        hold_stg=1,
        hold_pres_1=40.0,
        hold_t_1=2.0,
        met_stg=1,
        met_pres_1=70.0,
        met_rot_spd_1=60.0,
        met_back_pres_1=5.0,
        met_pos_1=20.0,
        brl_temp_stg=5,
        noz_temp=230.0,
        brl_temp_1=200.0,
        brl_temp_2=205.0,
        brl_temp_3=210.0,
        brl_temp_4=215.0,
        brl_temp_5=220.0,
    )
    values.update(overrides)
    return _parameter(**values)


def _contexts(source_parameter=None, source_unit=None, target_unit=None,
              source_drive="全电伺服", target_drive="全电伺服"):
    """fake 上下文（源条件 / 源机台 / 目标机台 / 目标射台）。"""
    parameter = source_parameter if source_parameter is not None else _source_parameter()
    condition = SimpleNamespace(
        id=7, injection_index=0, shot_index=0,
        mold=SimpleNamespace(id=3), polymer=SimpleNamespace(id=4),
    )
    source_machine = SimpleNamespace(id=11, drive_system=source_drive)
    target_machine = SimpleNamespace(
        id=22, drive_system=target_drive, model="T-250", device_no="SN22",
    )
    return (
        (parameter, condition, source_machine,
         source_unit if source_unit is not None else _SOURCE_UNIT),
        (target_machine, target_unit if target_unit is not None else _TARGET_UNIT),
    )


def _run(source_parameter=None, source_unit=None, target_unit=None,
         source_drive="全电伺服", target_drive="全电伺服", source_override=None):
    """跑一遍换算主流程（两个上下文加载函数被替换成 fake）。"""
    (source_ctx, target_ctx) = _contexts(
        source_parameter=source_parameter,
        source_unit=source_unit,
        target_unit=target_unit,
        source_drive=source_drive,
        target_drive=target_drive,
    )
    with patch.object(pt, "_load_source_context", return_value=source_ctx), \
            patch.object(pt, "_load_target_context", return_value=target_ctx):
        return pt.transplant_process_parameter(
            source_parameter_id=1,
            target_machine_id=22,
            target_injection_index=0,
            source_parameter=source_override,
        )


# =============================================================================
# 一、换算口径
# =============================================================================

def test_pressure_scales_by_set_limit_and_device_limit():
    """参照系（业务口径）：压力按「可设定上限归一化 + 设备极限补差」。

    50 × (80 ÷ 100) × (140 ÷ 120) = 46.67
    """
    result = _run()
    assert result["parameter"]["inj_pres_1"] == 46.67, (
        f"inj_pres_1 应为 46.67, got {result['parameter']['inj_pres_1']}"
    )


def test_speed_scales_by_set_limit_and_device_limit():
    """参照系（业务口径）：速度与压力同构。

    100 × (160 ÷ 200) × (250 ÷ 200) = 100.0
    """
    result = _run()
    assert result["parameter"]["inj_spd_1"] == 100.0, (
        f"inj_spd_1 应为 100.0, got {result['parameter']['inj_spd_1']}"
    )


def test_back_pressure_scales_by_set_limit_and_device_limit():
    """参照系（业务口径）：背压同口径。

    5 × (8 ÷ 10) × (20 ÷ 16) = 5.0
    """
    result = _run()
    assert result["parameter"]["met_back_pres_1"] == 5.0, (
        f"met_back_pres_1 应为 5.0, got {result['parameter']['met_back_pres_1']}"
    )


def test_position_scales_by_screw_area():
    """参照系（业务口径）：位置按螺杆面积比。

    10 × (20 ÷ 25)² = 6.4
    """
    result = _run()
    assert result["parameter"]["inj_pos_1"] == 6.4, (
        f"inj_pos_1 应为 6.4, got {result['parameter']['inj_pos_1']}"
    )


def test_screw_rotation_scales_by_circumference_and_limits():
    """参照系（业务口径）：螺杆转速按周长比 + 转速上下限归一。

    60 × (20 ÷ 25) × (150 ÷ 200) × (300 ÷ 250) = 43.2
    """
    result = _run()
    assert result["parameter"]["met_rot_spd_1"] == 43.2, (
        f"met_rot_spd_1 应为 43.2, got {result['parameter']['met_rot_spd_1']}"
    )


def test_metering_pressure_takes_75_percent_when_electric_to_hydraulic():
    """参照系（业务口径）：电驱 → 液压时计量压力取目标设备极限的 75%。"""
    result = _run(source_drive="全电伺服", target_drive="液压机")
    assert result["parameter"]["met_pres_1"] == 75.0, (
        f"met_pres_1 应为 75.0（100 × 0.75）, got {result['parameter']['met_pres_1']}"
    )


def test_metering_pressure_scales_when_hydraulic_to_hydraulic():
    """参照系（业务口径）：液压 → 液压时计量压力按归一化换算。

    70 × (60 ÷ 80) × (110 ÷ 100) = 57.75
    """
    result = _run(source_drive="液压机", target_drive="液压机")
    assert result["parameter"]["met_pres_1"] == 57.75, (
        f"met_pres_1 应为 57.75, got {result['parameter']['met_pres_1']}"
    )


def test_holding_speed_takes_30_percent_of_target_set_limit():
    """参照系（业务口径）：保压速度取目标机台可设定上限的 30%。"""
    result = _run()
    assert result["parameter"]["hold_spd_1"] == 12.0, (
        f"hold_spd_1 应为 12.0（40 × 0.3）, got {result['parameter']['hold_spd_1']}"
    )


def test_barrel_temperature_interpolates_when_target_zones_insufficient():
    """参照系（业务口径）：目标温控区不足时料筒段线性内插收敛。

    源 5 档（喷嘴 + 4 段料筒 200/205/210/215）⇒ 目标 4 档（喷嘴 + 3 段料筒）
    ⇒ 内插为 200 / 207.5 / 215。
    """
    target_unit = _unit(**{**_as_dict(_TARGET_UNIT), "max_temperature_control_zones": 4})
    result = _run(target_unit=target_unit)

    assert result["parameter"]["noz_temp"] == 230.0, (
        f"喷嘴温度应原样搬过来, got {result['parameter']['noz_temp']}"
    )
    assert result["parameter"]["brl_temp_1"] == 200.0, (
        f"brl_temp_1 应为 200.0, got {result['parameter']['brl_temp_1']}"
    )
    assert result["parameter"]["brl_temp_2"] == 207.5, (
        f"brl_temp_2 应为 207.5, got {result['parameter']['brl_temp_2']}"
    )
    assert result["parameter"]["brl_temp_3"] == 215.0, (
        f"brl_temp_3 应为 215.0, got {result['parameter']['brl_temp_3']}"
    )
    assert result["parameter"]["brl_temp_4"] is None, (
        "目标只有 3 段料筒 ⇒ 第 4 段应为空"
    )


def _as_dict(namespace):
    """SimpleNamespace → dict（便于整体覆盖）。"""
    return dict(vars(namespace))


# =============================================================================
# 二、段数口径
# =============================================================================

def test_stage_count_is_capped_by_target_machine():
    """参照系（业务口径）：目标机台段数不足 ⇒ 生效段数取小的那一个。"""
    target_unit = _unit(**{**_as_dict(_TARGET_UNIT), "max_injection_stages": 2})
    result = _run(source_parameter=_source_parameter(inj_stg=4), target_unit=target_unit)

    assert result["parameter"]["inj_stg"] == 2, (
        f"inj_stg 应为 2（目标机台只支持 2 段）, got {result['parameter']['inj_stg']}"
    )
    assert result["parameter"]["inj_pres_3"] is None, (
        "超出目标段数的槽位应为空"
    )


def test_slots_beyond_source_stage_are_blank():
    """参照系（业务口径）：超出源生效段数的槽位不参与换算（留空）。"""
    result = _run(source_parameter=_source_parameter(inj_stg=2, inj_pres_2=40.0))

    assert result["parameter"]["inj_pres_1"] is not None, "第 1 段应有值"
    assert result["parameter"]["inj_pres_2"] is not None, "第 2 段应有值"
    assert result["parameter"]["inj_pres_3"] is None, "第 3 段超出源段数 ⇒ 应为空"


# =============================================================================
# 三、人工修正口径
# =============================================================================

def test_source_override_is_conversion_input():
    """参照系（业务口径）：源参数人工修正 ⇒ 换算按修正后的源值进行。

    100 × (80 ÷ 100) × (140 ÷ 120) = 93.33
    """
    result = _run(source_override={"inj_pres_1": 100.0})
    assert result["parameter"]["inj_pres_1"] == 93.33, (
        f"inj_pres_1 应为 93.33, got {result['parameter']['inj_pres_1']}"
    )


def test_source_override_cleared_field_stays_unset():
    """参照系（业务口径）：源参数置空 ⇒ 该段不换算（留空）。"""
    result = _run(source_override={"inj_pres_1": None})
    assert result["parameter"]["inj_pres_1"] is None, (
        f"inj_pres_1 应为空, got {result['parameter']['inj_pres_1']}"
    )


def test_source_override_ignores_non_parameter_fields():
    """参照系（业务口径）：源参数修正里的非工艺字段被忽略（换算结果不变）。"""
    result = _run(source_override={"param_source": "manual"})
    assert result["parameter"]["inj_pres_1"] == 46.67, (
        f"inj_pres_1 应仍为 46.67, got {result['parameter']['inj_pres_1']}"
    )


# =============================================================================
# 四、响应契约
# =============================================================================

def test_response_parameter_is_flat():
    """参照系（业务口径）：响应 ``parameter`` 是 ORM 扁平字段（前端 parameterFromFlat 可还原）。"""
    result = _run()
    parameter = result["parameter"]

    for key in ("inj_pres_1", "inj_spd_1", "inj_pos_1", "hold_pres_1",
                "met_pos_1", "met_end_pos", "noz_temp", "brl_temp_1"):
        assert key in parameter, f"扁平字段 {key} 缺失"

    for nested_key in ("inj_pres_steps", "brl_temp_steps", "hold_time_steps"):
        assert nested_key not in parameter, f"响应不应含 nested 数组字段 {nested_key}"


def test_response_carries_stage_fields():
    """参照系（业务口径）：段数字段随响应一起给出（前端据此渲染段位）。"""
    result = _run()
    parameter = result["parameter"]

    assert parameter.get("inj_stg") == 1, f"inj_stg 应为 1, got {parameter.get('inj_stg')}"
    assert parameter.get("hold_stg") == 1, f"hold_stg 应为 1, got {parameter.get('hold_stg')}"
    assert parameter.get("met_stg") == 1, f"met_stg 应为 1, got {parameter.get('met_stg')}"
    assert parameter.get("brl_temp_stg") == 5, (
        f"brl_temp_stg 应为 5, got {parameter.get('brl_temp_stg')}"
    )


def test_response_carries_source_and_target_context():
    """参照系（业务口径）：响应带源 / 目标上下文（页面摘要与溯源用）。"""
    result = _run()

    assert result["source"]["machine_id"] == 11, "源机台 id 应为 11"
    assert result["source"]["screw_diameter"] == 20.0, "源螺杆直径应为 20.0"
    assert result["target"]["machine_id"] == 22, "目标机台 id 应为 22"
    assert result["target"]["screw_diameter"] == 25.0, "目标螺杆直径应为 25.0"


def test_over_limits_are_reported_not_blocked():
    """参照系（业务口径）：超出目标机台可设定上限 ⇒ 列入 over_limits，不阻断。"""
    target_unit = _unit(**{**_as_dict(_TARGET_UNIT), "max_set_injection_pressure": 30.0})
    result = _run(
        source_parameter=_source_parameter(inj_pres_1=90.0),
        target_unit=target_unit,
    )

    over = result["over_limits"]
    assert over, "越限项应被列出"

    item = next(i for i in over if i["param"] == "inj_pres_1")
    assert item["current_value"] == 31.5, (
        f"越限当前值应为 31.5, got {item['current_value']}"
    )
    assert item["limit"] == 30.0, f"越限上限应为 30.0, got {item['limit']}"
    assert item["limit_field"] == "max_set_injection_pressure", (
        f"越限溯源字段应为 max_set_injection_pressure, got {item['limit_field']}"
    )
    assert result["parameter"]["inj_pres_1"] == 31.5, "越限不影响换算结果本身"


def main():
    """独立跑法（不依赖 pytest）：``python -m tests.test_transplant_convert``。"""
    cases = [
        test_pressure_scales_by_set_limit_and_device_limit,
        test_speed_scales_by_set_limit_and_device_limit,
        test_back_pressure_scales_by_set_limit_and_device_limit,
        test_position_scales_by_screw_area,
        test_screw_rotation_scales_by_circumference_and_limits,
        test_metering_pressure_takes_75_percent_when_electric_to_hydraulic,
        test_metering_pressure_scales_when_hydraulic_to_hydraulic,
        test_holding_speed_takes_30_percent_of_target_set_limit,
        test_barrel_temperature_interpolates_when_target_zones_insufficient,
        test_stage_count_is_capped_by_target_machine,
        test_slots_beyond_source_stage_are_blank,
        test_source_override_is_conversion_input,
        test_source_override_cleared_field_stays_unset,
        test_source_override_ignores_non_parameter_fields,
        test_response_parameter_is_flat,
        test_response_carries_stage_fields,
        test_response_carries_source_and_target_context,
        test_over_limits_are_reported_not_blocked,
    ]
    failed = []
    for fn in cases:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - 独立跑法需要汇总全部失败
            print(f'[FAIL] {fn.__name__}: {exc}')
            failed.append(fn.__name__)
    print('\n' + '=' * 60)
    if failed:
        print(f'[FAIL] {len(failed)}/{len(cases)} 个用例失败：{failed}')
        return 1
    print(f'[PASS] {len(cases)}/{len(cases)} 个用例通过')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
