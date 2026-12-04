"""molding-optima process URL 路由。

URL 段架构:
- records/                   业务级入口 (condition + parameter 整体)
- conditions/                数据级访问 (纯 condition 字段级, 含 list + 独立创建)
- parameters/                数据级访问 (独立对象, 单段 URL)
- algorithms/                算法触发器 + 调机输入契约 (initialize / optimize / transplant / position-contract)
- rules/{keywords,methods,rule-libraries,expert-rules}/   规则主数据
- rule-promotions/             规则晋升到公共库 (require_superuser)
- mining-rules/                 候选规则审核流 (require_admin)

路由约定:
- 业务级 CRUD 走 records 段, 纯数据级 CRUD 走 conditions / parameters 段
- parameter 是独立业务对象, URL 单段化, condition_id 退化为可选 query 过滤
- records 段子视图: parameter-list (平铺) / parameter-tree (树形) / history (调机时间线)
- records 段档案动作: POST records/<id>/parameters/ 追加新版本（基于某一版调整）
- records 段调机动作: POST records/actions/archive/ 归档某一轮合格调机结果为独立档案
"""
from django.urls import path

from .views.processes import (
    ProcessRecordListView,
    ProcessRecordDetailView,
    ProcessRecordParameterListView,
    ProcessRecordParameterAppendView,
    ProcessArchiveFromTuningView,
    ProcessRecordParameterTreeView,
    ProcessRecordHistoryView,
    ConditionListView,
    ConditionDetailView,
    ParameterListView,
    ParameterDetailView,
    ProcessParameterCloneRoundView,
    ParameterTreeView,
    TuningFeedbackView,
    AlgorithmsInitializeView,
    AlgorithmsInitializeFromConditionView,
    AlgorithmsInitializeFromProvidedView,
    AlgorithmsOptimizeView,
    AlgorithmsTransplantView,
    AlgorithmsTransplantSaveView,
    PositionContractView,
)
from .views.rules import (
    RuleKeywordListView,
    RuleKeywordDetailView,
    RuleMethodListView,
    RuleMethodDetailView,
    RuleLibraryListView,
    RuleLibraryDetailView,
    ExpertRuleListView,
    ExpertRuleDetailView,
    RulePromotionView,
)
from .views.mining import (
    MiningRuleListView,
    MiningRuleDetailView,
    MiningRuleApproveView,
    MiningRuleRejectView,
)


urlpatterns = [
    # records 业务段
    path("processes/records/", ProcessRecordListView.as_view()),
    path("processes/records/actions/batch-delete/", ProcessRecordListView.as_view()),
    # 调机归档 (把某一轮合格调机结果另建为独立工艺档案)
    path("processes/records/actions/archive/", ProcessArchiveFromTuningView.as_view()),
    path("processes/records/<int:condition_id>/", ProcessRecordDetailView.as_view()),
    path("processes/records/<int:condition_id>/parameter-list/", ProcessRecordParameterListView.as_view()),
    # 档案追加新版本（基于某一版调整；新版本自动成为当前使用版）
    path("processes/records/<int:condition_id>/parameters/", ProcessRecordParameterAppendView.as_view()),
    path("processes/records/<int:condition_id>/parameter-tree/", ProcessRecordParameterTreeView.as_view()),
    # 调机历史 (时间线视图: 全部调机轮次按 created_at 倒序)
    path("processes/records/<int:condition_id>/history/", ProcessRecordHistoryView.as_view()),

    # conditions 数据级 (独立创建/查询)
    path("processes/conditions/", ConditionListView.as_view()),
    path("processes/conditions/<int:condition_id>/", ConditionDetailView.as_view()),

    # parameters 数据级 (condition_id 走 query 可选)
    path("processes/parameters/", ParameterListView.as_view()),
    path("processes/parameters/<int:parameter_id>/", ParameterDetailView.as_view()),
    # 人工调机反馈: tuning 业务上属于 parameter, 挂 parameter 段下
    path("processes/parameters/<int:parameter_id>/tuning-feedback/", TuningFeedbackView.as_view()),
    # 以某一轮为基线新建一轮 (源轮不改写, 新轮未评价可编辑)
    path("processes/parameters/<int:parameter_id>/clone-round/", ProcessParameterCloneRoundView.as_view()),
    # 参数版本树：view + service 保留，路由未挂出

    # algorithms 段
    path("processes/algorithms/initialize/", AlgorithmsInitializeView.as_view()),
    path("processes/algorithms/initialize-from-condition/", AlgorithmsInitializeFromConditionView.as_view()),
    path("processes/algorithms/initialize-from-provided/", AlgorithmsInitializeFromProvidedView.as_view()),

    path("processes/algorithms/optimize/", AlgorithmsOptimizeView.as_view()),
    
    path("processes/algorithms/transplant/", AlgorithmsTransplantView.as_view()),
    # 工艺移植保存（算 + 存一体，后端事务内完成）
    path("processes/algorithms/transplant/save/", AlgorithmsTransplantSaveView.as_view()),

    # 缺陷位置契约 (只读: 调机输入的取值契约, 属 algorithms 段)
    path("processes/algorithms/position-contract/", PositionContractView.as_view()),

    # rules 段
    path("processes/rules/keywords/", RuleKeywordListView.as_view()),
    path("processes/rules/keywords/<int:rule_keyword_id>/", RuleKeywordDetailView.as_view()),
    path("processes/rules/methods/", RuleMethodListView.as_view()),
    path("processes/rules/methods/<int:rule_method_id>/", RuleMethodDetailView.as_view()),
    path("processes/expert-rules/", ExpertRuleListView.as_view()),
    path("processes/expert-rules/<int:expert_rule_id>/", ExpertRuleDetailView.as_view()),
    path("processes/rule-libraries/", RuleLibraryListView.as_view()),
    path("processes/rule-libraries/<int:rule_library_id>/", RuleLibraryDetailView.as_view()),
    # 规则晋升到公共库（平台超管专用：公共库是全平台资产）
    path("processes/rule-promotions/", RulePromotionView.as_view()),

    # mining 段（候选规则审核流, 全部 require_admin）
    path("processes/mining-rules/", MiningRuleListView.as_view()),
    path("processes/mining-rules/<int:mining_rule_id>/", MiningRuleDetailView.as_view()),
    path("processes/mining-rules/<int:mining_rule_id>/approve/", MiningRuleApproveView.as_view()),
    path("processes/mining-rules/<int:mining_rule_id>/reject/", MiningRuleRejectView.as_view()),
]
