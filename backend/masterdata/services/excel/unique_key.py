# -*- coding: utf-8 -*-
"""唯一键校验（宽表导入通用）。

「唯一键」= 实体在公司内的业务标识：材料的「缩写 + 牌号」、模具的「模具编号」、
填充物的「名称」、注塑机的「设备编号」。

MySQL 不支持 partial index，且 ``restore()`` 机制与数据库唯一约束冲突
（软删记录恢复后会撞约束），所以唯一性一律在 **service 层**校验 ——
与 ``Mold.mold_no`` 口径一致。

校验分两层：

1. **文件内**：同一个文件里不能出现两组相同的唯一键；
2. **库内**：库中已存在时按导入模式处理 ——
   ``create`` ⇒ 报错；``update`` ⇒ 记为待覆盖更新（支撑「导出→改→导回」）。

各域的差异只有「用哪几个字段当唯一键」和「命中已有记录时 id 写到哪」，
其余流程完全一致，因此抽到这里共用。
"""


def check_unique_keys(
    records: list,
    company_id: int,
    mode: str,
    errors: list,
    *,
    model,
    key_fields: tuple,
    key_label: str,
    key_column,
    location_title: str,
    id_field: str,
    error_builder,
) -> None:
    """唯一键校验：文件内不重复 + 库内按导入模式处理。

    Args:
        records: 待导入记录列表，每条含 ``fields``（该行的字段值 dict）
        company_id: 当前租户（唯一键按公司内判定）
        mode: ``"create"`` = 已存在即报错；``"update"`` = 已存在记为待覆盖更新
        errors: 错误条目列表（就地追加）
        model: 唯一键所在模型
        key_fields: 唯一键字段名序列（模型字段名）
        key_label: 唯一键的中文名（错误提示用，如「缩写 + 牌号」）
        key_column: 唯一键对应的列定义（错误定位用）
        location_title: 错误定位标签（宽表口径 = 列组名）
        id_field: 命中已有记录时把记录 id 写到 ``record[id_field]``
        error_builder: 错误条目构造函数，签名 ``(location, row, col, value, message, key)``
    """
    seen = {}

    for record in records:
        values = record.get("fields") or {}
        parts = [str(values.get(key) or "").strip() for key in key_fields]
        # 标识不完整时不参与判定（缺项已由引擎的必填校验报错）
        if not all(parts):
            continue

        key = tuple(parts)
        label = " / ".join(parts)

        if key in seen:
            errors.append(error_builder(
                location_title,
                record["row"],
                key_column,
                label,
                f"{key_label} {label} 在文件里重复出现（第 {seen[key]} 行已用过）",
                label,
            ))
            record["valid"] = False
            continue
        seen[key] = record["row"]

        existing = model.objects.filter(
            company_id=company_id,
            **dict(zip(key_fields, parts)),
        ).values_list("id", flat=True).first()
        if existing is None:
            continue

        if mode == "update":
            record["exists"] = True
            record[id_field] = existing
        else:
            errors.append(error_builder(
                location_title,
                record["row"],
                key_column,
                label,
                f"{key_label} {label} 已存在，请勿重复导入",
                label,
            ))
            record["valid"] = False
