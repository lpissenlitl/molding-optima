"""molding-optima 工艺记录 Schema 定义。

对应 URL 段: /api/processes/records/  业务对象 ID: condition_id
(具体路由见 process/urls.py 的 records 段)

records 段业务: 工艺条件 CRUD + 工艺参数只读子视图 (parameter-list / parameter-tree)
              + 调机历史 + 前端嵌套写入

schema 契约:
- ProcessRecordListSchema            列表 (继承 ProcessConditionListSchema, 视图维度 view_type="parameter")
- ProcessConditionAndParameterSchema 创建 (POST /api/processes/records/, condition + 可选 parameter)
- ProcessConditionWriteSchema        更新 condition (PUT /api/processes/records/<int:condition_id>/, 仅 condition)
- ProcessRecordParameterAppendSchema 追加新版本 (POST /api/processes/records/<int:condition_id>/parameters/)
- ProcessRecordBatchDeleteSchema     批量删除 (DELETE /api/processes/records/actions/batch-delete/)

注: parameter 的读写走 parameters 段 (单段 URL /api/processes/parameters/<int:parameter_id>/),
    其写入契约见 parameter.py::ProcessParameterUpdateSchema。
"""
from typing import Optional

from pydantic import Field

from extensions.schemas import BaseSchema

from .condition import ProcessConditionListSchema, ProcessConditionSchema
from .parameter import ProcessParameterNestSchema


class ProcessConditionAndParameterSchema(BaseSchema):
    """工艺条件 + 第一条 parameter (POST /api/processes/records/ 写入契约)。

    condition:  必填 (强验证, 与 ProcessCondition model 对齐)
    parameter:  可选 (parameter 业务容器, 当前含 setting_process, 未来可扩展)
    parent_parameter_id: 可选 (建档来源版本 ID)

    parent_parameter_id 的语义 = **另建工艺档案**：
    传了它就以该版本为源另起一条独立档案 (新档链首版本的 parent 指向源版本)，
    且 parameter 可以不传 (不传即沿用源版本的参数值)。
    origin_type 未指定时自动置为 'archive_derivation' (基于现有档案派生)。
    """

    condition: ProcessConditionSchema = Field(..., description="工艺条件 (强验证)")
    parameter: ProcessParameterNestSchema = Field(
        None,
        description=(
            "parameter 业务容器 (当前含 setting_process, 未来可扩展)。"
            "不传或为 null 时不创建空 parameter。"
            "算法 / 移植请用 ProcessParameterSchema (FLAT)。"
        ),
    )
    parent_parameter_id: Optional[int] = Field(
        None,
        description=(
            "建档来源版本 ID (可选)。"
            "传了即「基于此版本另建工艺档案」: 新档链首版本的 parent 指向该源版本; "
            "parameter 不传则沿用源版本的参数值。"
        ),
    )


class ProcessArchiveFromTuningSchema(BaseSchema):
    """调机轮次归档为工艺档案 (POST /api/processes/records/actions/archive/ 写入契约)。

    业务语义 = 智能调机页的「归档为工艺档案」：
    - source_parameter_id: 源调机轮次的 parameter ID（该轮必须已评价为「合格」）
    - condition: 新档案条目的业务身份字段 (模具 / 机台 / 材料 / 射次 / 射台)

    后端行为（口径由后端强制，前端禁用按钮只是提示层）：
    - 源轮次必须已保存评价且评价为「合格」⇒ 工艺档案只收合格工艺
    - 新档案 origin_type 强制 'tuning_archive'（调机归档），condition_no 由后端生成
    - 首版参数沿用源轮次的**落库值**（不传 parameter），parent 指向源版本 ⇒ 血缘可追
    """

    source_parameter_id: int = Field(
        ..., description="源调机轮次的 parameter ID (必须是已评价为合格的轮次)"
    )
    condition: ProcessConditionSchema = Field(
        ..., description="新档案的工艺条件字段 (强验证)"
    )


class ProcessConditionWriteSchema(BaseSchema):
    """工艺条件写入 (PUT /api/processes/records/<int:condition_id>/ 写入契约, 仅 condition)

    注: parameter 更新走独立端点 PUT /api/processes/parameters/<int:parameter_id>/

    允许修改: status (状态流转) / process_context (前端可控覆盖输入)。

    禁止修改 (业务身份锁): 传入时被**静默忽略**, 原值保持不变;
    字段清单见 services/condition.py::CONDITION_LOCKED_FIELDS。
    """

    condition: ProcessConditionSchema = Field(..., description="工艺条件 (强验证)")


class ProcessRecordListSchema(ProcessConditionListSchema):
    """工艺记录列表查询条件。

    继承 ProcessConditionListSchema (按 condition 字段过滤)。
    增加 view_type 字段区分业务视图:

    - 'parameter'    工艺参数视图：condition + 最新 parameter (默认)
    - 'optimization' 工艺优化视图：condition + parameters_count (无 parameter 详情)

    参考 condition.get_condition_list (view_type 业务区分)
    """

    view_type: Optional[str] = Field(
        "parameter",
        description="视图类型: parameter (工艺参数, 默认) | optimization (工艺优化)",
    )


class ProcessRecordParameterAppendSchema(BaseSchema):
    """工艺档案追加新版本 (POST /api/processes/records/<int:condition_id>/parameters/)。

    业务语义 = 档案的「基于此版本调整」：
    - base_parameter_id: 基准版本 (必须是该档案下的某一版, 不允许跨档案追加)
    - parameter: 新版本参数 (NEST 格式，与 PUT records 同构)
    - change_note: 人工写的调整说明 (选填, 落库到 parameter.change_note)
    - param_source: 新版本来源标记 (默认 'manual_adjusted')

    落库结果：新版本自动成为该档案的「当前使用版」，基准版降为历史版本 (只读)。
    """

    base_parameter_id: int = Field(
        ..., description="基准版本 ID (必须是该档案下的某一版)"
    )
    parameter: ProcessParameterNestSchema = Field(
        ...,
        description="新版本参数 (NEST 格式, 含 setting_process 5 段设置)",
    )
    change_note: Optional[str] = Field(
        None, description="调整说明 (选填, 说明这版改了什么、为什么改)"
    )
    param_source: str = Field(
        "manual_adjusted", description="新版本来源标记 (默认人工调整)"
    )


class ProcessRecordBatchDeleteSchema(BaseSchema):
    """批量删除工艺记录（按 condition_id, 级联软删其下 parameter）。"""

    ids: list[int] = Field(..., min_length=1, description="工艺条件 ID 列表")