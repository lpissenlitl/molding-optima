"""工艺参数数值精度 —— 各设定工艺参数保留几位小数（service 层公共底座）。

职责边界：只回答「一个工艺参数该保留几位小数」，不取数、不落库、不改值。

调优 / 初始化 / 手工编辑 / 克隆复制四条落库路径共用这一份口径
（与 :mod:`param_limits` 的限值表、:mod:`param_naming` 的字段清单并列：
限值管范围、命名管叫什么、精度管几位小数）。

**档位从哪来**：**统一 2 位小数** —— 机台的设定**支持小数**
⇒ 不按字段分档（压力 / 速度 / 转速 / 温度也保留小数位），
所有落库工艺参数值的小数位 **≤ 2 位**（数值上一律 ``round(v, 2)``）。

【注意】**本模块零 ORM 依赖** —— 档位表按**字段族前缀**登记，
不 import 工艺字段清单 ⇒ 导入期不拉 django
（与 :mod:`param_naming` 同款约束：算法层的导入链上不许拉 ORM）。
"""
from typing import Any, Dict, Mapping, Optional


#: **默认档位**（小数位数）—— 机台设定支持小数 ⇒ 全字段统一 2 位。
DEFAULT_PRECISION = 2


#: **默认档位表**：字段族前缀 → 小数位数。
#:
#: 【注意】**当前为空表** —— 口径是「统一 2 位」，**不做字段分档**
#: （机台的设定支持小数 ⇒ 取整会凭空改变物理量）。
#:
#: 【注意】**结构留着是为「按机台取档位」留口子** —— 不同机台支持的
#: 设定小数位可能不同；将来机台档案给出「设定精度」字段后，
#: 按机台填 ``overrides`` 即可，**不改这里的默认口径**。
#:
#: 【注意】**按族前缀登记，不逐字段列** —— 段号后缀（``_1`` / ``_2`` …）由前缀覆盖
#: （``inj_pres_1..6`` 归 ``inj_pres``）。
PRECISION_BY_FAMILY: Mapping[str, int] = {}


def _match_family(
    field_name: str,
    table: Mapping[str, int],
) -> Optional[int]:
    """按**最长前缀**在表里找命中族；未命中 ⇒ ``None``。

    最长优先的理由：前缀之间可能互为前缀（如 ``met_pos`` 与 ``met_pres``
    同族不同支），命中更长的那条才是更具体的口径。
    """
    hit: Optional[int] = None
    hit_len = -1
    for prefix, digits in table.items():
        if field_name.startswith(prefix) and len(prefix) > hit_len:
            hit = digits
            hit_len = len(prefix)
    return hit


def precision_for(
    field_name: str,
    overrides: Optional[Mapping[str, int]] = None,
) -> int:
    """查某字段保留几位小数。

    优先级（自上而下，命中即止）：

    1. ``overrides`` 里的**精确字段名**；
    2. ``overrides`` 里的**族前缀**（最长优先）；
    3. 默认档位表 :data:`PRECISION_BY_FAMILY` 的族前缀（最长优先）；
    4. 兜底 :data:`DEFAULT_PRECISION`（2 位）。

    【注意】**默认表当前为空** ⇒ 不给 ``overrides`` 时一律落第 4 步（全 2 位）。

    Args:
        field_name: 工艺字段名（ORM 业务字段名，如 ``'inj_pres_1'``）。
        overrides: 档位覆盖表（键可以是**字段名**或**族前缀**）；
            ``None`` ⇒ 只用默认表。

    Returns:
        int: 小数位数。
    """
    if not field_name or not isinstance(field_name, str):
        return DEFAULT_PRECISION

    overrides = overrides or {}
    if field_name in overrides:
        return int(overrides[field_name])

    hit = _match_family(field_name, overrides)
    if hit is not None:
        return hit

    hit = _match_family(field_name, PRECISION_BY_FAMILY)
    if hit is not None:
        return hit

    return DEFAULT_PRECISION


def quantize_params(
    values: Mapping[str, Any],
    overrides: Optional[Mapping[str, int]] = None,
) -> Dict[str, Any]:
    """按档位把数值字段规整成对应的小数位，其余字段原样保留。

    **只规小数位，不改量级** —— 规整后仍是同一个物理量，只是小数位统一到
    2 位（如压力 ``63.756 → 63.76``）；**不取整**（``63.7`` 保持 ``63.7``）。

    【注意】**整数不动型** —— ``int`` 值原样返回（``round`` 对 int 是恒等），
    段数 / 模式这类整数字段（``inj_stg`` / ``vps_mode``）不会被改成浮点。

    【注意】**非数值字段原样保留** —— 字符串 / 日期 / ``None`` / ``bool``
    不是「量」，不参与规整（``bool`` 是 ``int`` 的子类，先排除）。

    Args:
        values: 参数字典（字段名 → 值）。
        overrides: 档位覆盖表（见 :func:`precision_for`）；``None`` ⇒ 用默认表。

    Returns:
        Dict[str, Any]: 新字典（入参不被修改）。
    """
    out: Dict[str, Any] = {}
    for key, value in values.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            out[key] = value
            continue
        quantized = round(value, precision_for(key, overrides))
        # 归一 -0.0 为 0.0，否则会渲染成 "-0"
        out[key] = 0.0 if quantized == 0 else quantized
    return out


__all__ = [
    "DEFAULT_PRECISION",
    "PRECISION_BY_FAMILY",
    "precision_for",
    "quantize_params",
]
