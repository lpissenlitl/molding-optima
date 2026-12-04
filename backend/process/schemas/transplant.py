"""工艺参数移植 Schema。

对应接口：
- POST /api/processes/algorithms/transplant/          纯换算（不落库）
- POST /api/processes/algorithms/transplant/save/     换算 + 落库

业务语义（与前端 processTransplant 对齐）：
- 把某个 ProcessParameter 移植到目标注塑机
- 目标机台规格**由后端查库取**（前端只给机台 id 与射台序号）⇒ 字段名错一个
  就静默算错的问题从源头消除
- 与"算法初始化"不同：transplant 必须有源 parameter；initialize 从 masterdata 启动

入参字段来源：
- source_parameter_id：源工艺参数 ID（必填）
- target_machine_id：目标注塑机 ID（必填）
- target_injection_index：目标射台序号（0-based，默认第 1 个射台）
"""
from typing import Any, Dict, Optional

from pydantic import Field

from extensions.schemas import BaseSchema


class TransplantRequestSchema(BaseSchema):
    """工艺参数移植请求 Schema（纯换算，不落库）。

    与前端 api/index.ts 里的 processTransplant 参数对齐。
    """

    source_parameter_id: int = Field(
        ...,
        ge=1,
        description="源工艺参数 ID（必填，须为 is_deleted=False 的 ProcessParameter）",
    )

    target_machine_id: int = Field(
        ...,
        ge=1,
        description="目标注塑机 ID（必填，射台规格由后端查库取）",
    )

    target_injection_index: int = Field(
        0,
        ge=0,
        description="目标射台序号（0-based，默认第 1 个射台）",
    )

    source_parameter: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "源工艺参数的人工修正（flat 字段名，如 inj_pres_1）。"
            "**部分覆盖**语义：只传页面改过的字段，未出现的字段沿用库里的档案参数；"
            "换算按修正后的源参数进行"
        ),
    )


class TransplantSaveRequestSchema(BaseSchema):
    """工艺参数移植保存请求 Schema（换算 + 落库）。

    落库语义：新建一条工艺条件（origin_type='process_transplant'）+ 首轮工艺参数。
    """

    source_parameter_id: int = Field(
        ...,
        ge=1,
        description="源工艺参数 ID（必填）",
    )

    target_machine_id: int = Field(
        ...,
        ge=1,
        description="目标注塑机 ID（必填）",
    )

    target_injection_index: int = Field(
        0,
        ge=0,
        description="目标射台序号（0-based，默认第 1 个射台）",
    )

    strict: bool = Field(
        False,
        description=(
            "越限是否直接拒绝：True ⇒ 换算结果超出目标机台可设定上限即报错；"
            "False（默认）⇒ 只在响应里列出越限项，允许人工改后保存"
        ),
    )

    source_parameter: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "源工艺参数的人工修正（flat 字段名，如 inj_pres_1）。"
            "**部分覆盖**语义：只传页面改过的字段，未出现的字段沿用库里的档案参数；"
            "换算按修正后的源参数进行"
        ),
    )

    target_parameter: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "目标工艺参数的人工修正（flat 字段名，如 inj_pres_1）。"
            "**部分覆盖**语义：只传页面改过的字段，未出现的字段沿用后端换算结果；"
            "非工艺字段（parameter_no / param_source / seq_idx 等）会被忽略"
        ),
    )


__all__ = ["TransplantRequestSchema", "TransplantSaveRequestSchema"]
