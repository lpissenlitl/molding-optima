"""规则中心 v2 视图层。

URL 段 (4 类资源对称, 全部为 list + detail):
- rules/keywords/        规则关键词 (基础字典)
- rule-libraries/        规则库
- rule-methods/          规则方法 (缺陷→参数调整, query 过滤 library)
- expert-rules/          专家规则 (初始化系数, superuser, query 过滤 library)
- rules/by-defect/       按缺陷查规则 (业务功能)
- rule-promotions/       规则晋升到公共库 (superuser, POST)

权限:
- keyword / library / method: require_login
- expert_rule: require_superuser
- rule_promotion: require_superuser（公共库是全平台资产，租户不得自助塞入）

【鉴权与审计的摆放】
鉴权一律挂在**方法级**（不再用类级 ``name="dispatch"``）——
原因：审计装饰器要放在**最外层**才能捕获「鉴权失败」这类痕迹，
而类级 dispatch 鉴权在方法之前执行 ⇒ 鉴权失败根本进不到审计里。
方法级鉴权 + 方法级审计的顺序固定为::

    @method_decorator(audit_action(...))        # 最外层：成功 / 失败都落审计
    @method_decorator(require_login)            # 其次：鉴权
    @method_decorator(validate_parameters(...)) # 最内层：参数校验
"""
from django.utils.decorators import method_decorator

from extensions.decorators import validate_parameters
from extensions.views import BaseView, PaginationResponse
from identity.audit import audit_action, result_description, result_field
from identity.decorators import require_login, require_superuser

from process.schemas import (
    ExpertRuleListSchema,
    RuleKeywordListSchema,
    RuleLibraryListSchema,
    RuleMethodListSchema,
)
from process.services import rule, rule_promotion


def _operator_name(request) -> str:
    """操作者标识（优先工程师姓名，其次用户名）—— 仅用于日志留痕。"""
    user = getattr(request, 'user', None)
    if user is None:
        return ''
    return (
        getattr(user, 'engineer_name', None)
        or getattr(user, 'username', '')
        or ''
    )


# ----- 规则关键词 (rules/keywords) -----

class RuleKeywordListView(BaseView):
    """规则关键字列表 / 创建。"""

    @method_decorator(require_login)
    @method_decorator(validate_parameters(RuleKeywordListSchema))
    def get(self, request, cleaned_data):
        result = rule.get_list_of_rule_keyword(
            company_id=getattr(request.user, "company_id", None),
            is_superuser=getattr(request.user, "is_superuser", False),
            **cleaned_data,
        )
        return PaginationResponse(total=result["total"], items=result["items"])

    @method_decorator(audit_action("create", "rule_keyword", description="新增规则关键字"))
    @method_decorator(require_login)
    def post(self, request):
        return rule.add_rule_keyword(
            company_id=request.user.company_id,
            organization_id=request.user.organization_id,
            **request.DATA,
        )


class RuleKeywordDetailView(BaseView):
    """规则关键字详情 / 更新 / 删除。"""

    @method_decorator(require_login)
    def get(self, request, rule_keyword_id):
        return rule.get_rule_keyword(rule_keyword_id)

    @method_decorator(audit_action("update", "rule_keyword", description="更新规则关键字"))
    @method_decorator(require_login)
    def put(self, request, rule_keyword_id):
        return rule.update_rule_keyword(rule_keyword_id, **request.DATA)

    @method_decorator(audit_action("delete", "rule_keyword", description="删除规则关键字"))
    @method_decorator(require_login)
    def delete(self, request, rule_keyword_id):
        rule.delete_rule_keyword(rule_keyword_id)


# ----- 规则库 (rule-libraries) -----

class RuleLibraryListView(BaseView):
    """规则库列表 / 创建。"""

    @method_decorator(require_login)
    @method_decorator(validate_parameters(RuleLibraryListSchema))
    def get(self, request, cleaned_data):
        # 默认按当前用户公司过滤；平台超管未接管时可看全部（已接管则跟租户走）
        result = rule.get_list_of_rule_library(
            company_id=getattr(request.user, "company_id", None),
            is_superuser=getattr(request.user, "is_superuser", False),
            **cleaned_data,
        )
        return PaginationResponse(total=result["total"], items=result["items"])

    @method_decorator(audit_action("create", "rule_library", description="新增规则库"))
    @method_decorator(require_login)
    def post(self, request):
        return rule.add_rule_library(
            company_id=request.user.company_id,
            organization_id=request.user.organization_id,
            is_superuser=getattr(request.user, "is_superuser", False),
            **request.DATA,
        )


class RuleLibraryDetailView(BaseView):
    """规则库详情（含归属校验：租户只能读自己的库 + 系统级库）。"""

    @method_decorator(require_login)
    def get(self, request, rule_library_id):
        return rule.get_rule_library(
            rule_library_id,
            company_id=getattr(request.user, "company_id", None),
            is_superuser=getattr(request.user, "is_superuser", False),
        )

    @method_decorator(audit_action("update", "rule_library", description="更新规则库"))
    @method_decorator(require_login)
    def patch(self, request, rule_library_id):
        return rule.update_rule_library(
            rule_library_id,
            company_id=request.user.company_id,
            is_superuser=getattr(request.user, "is_superuser", False),
            **request.DATA,
        )

    @method_decorator(audit_action("delete", "rule_library", description="删除规则库"))
    @method_decorator(require_login)
    def delete(self, request, rule_library_id):
        rule.delete_rule_library(
            rule_library_id,
            company_id=request.user.company_id,
            is_superuser=getattr(request.user, "is_superuser", False),
        )


# ----- 规则方法 (rule-methods, 独立资源, 不嵌套) -----
# GET 可选 query: rule_library_id  按库过滤
# POST 必填 body: rule_library_id    (service 层校验)

class RuleMethodListView(BaseView):
    """规则方法列表 / 创建。

    GET 可选 query:
    - defect_code  按缺陷查询所有启用的规则 (业务功能, 不分页)
    - rule_library_id  按库过滤
    - 其余分页参数 page_no / page_size / sort
    """

    @method_decorator(require_login)
    @method_decorator(validate_parameters(RuleMethodListSchema))
    def get(self, request, cleaned_data):
        # 业务功能: 按缺陷查所有启用的规则, 不分页（覆盖 schema 解析出的 is_active / page_size）
        if cleaned_data.get("defect_code"):
            cleaned_data["is_active"] = True
            cleaned_data["page_size"] = 9999
        result = rule.get_list_of_rule_method(**cleaned_data)
        return PaginationResponse(total=result["total"], items=result["items"])

    @method_decorator(audit_action("create", "rule_method", description="新增规则方法"))
    @method_decorator(require_login)
    def post(self, request):
        return rule.add_rule_method(
            company_id=request.user.company_id,
            organization_id=request.user.organization_id,
            **request.DATA,
        )


class RuleMethodDetailView(BaseView):
    """规则方法详情。"""

    @method_decorator(require_login)
    def get(self, request, rule_method_id):
        return rule.get_rule_method(rule_method_id)

    @method_decorator(audit_action("update", "rule_method", description="更新规则方法"))
    @method_decorator(require_login)
    def patch(self, request, rule_method_id):
        return rule.update_rule_method(rule_method_id, **request.DATA)

    @method_decorator(audit_action("delete", "rule_method", description="删除规则方法"))
    @method_decorator(require_login)
    def delete(self, request, rule_method_id):
        rule.delete_rule_method(rule_method_id)


# ----- 专家规则 (expert-rules, 独立资源, superuser) -----
# GET 可选 query: rule_library_id  按库过滤
# POST 必填 body: rule_library_id    (service 层校验)

class ExpertRuleListView(BaseView):
    """专家规则列表 / 创建。"""

    @method_decorator(require_superuser)
    @method_decorator(validate_parameters(ExpertRuleListSchema))
    def get(self, request, cleaned_data):
        result = rule.get_list_of_expert_rule(**cleaned_data)
        return PaginationResponse(total=result["total"], items=result["items"])

    @method_decorator(audit_action("create", "expert_rule", description="新增专家规则"))
    @method_decorator(require_superuser)
    def post(self, request):
        return rule.add_expert_rule(
            company_id=request.user.company_id,
            organization_id=request.user.organization_id,
            is_superuser=getattr(request.user, "is_superuser", False),
            **request.DATA,
        )


class ExpertRuleDetailView(BaseView):
    """专家规则详情。"""

    @method_decorator(require_superuser)
    def get(self, request, expert_rule_id):
        return rule.get_expert_rule(expert_rule_id)

    @method_decorator(audit_action("update", "expert_rule", description="更新专家规则"))
    @method_decorator(require_superuser)
    def patch(self, request, expert_rule_id):
        return rule.update_expert_rule(
            expert_rule_id,
            company_id=request.user.company_id,
            is_superuser=getattr(request.user, "is_superuser", False),
            **request.DATA,
        )

    @method_decorator(audit_action("delete", "expert_rule", description="删除专家规则"))
    @method_decorator(require_superuser)
    def delete(self, request, expert_rule_id):
        rule.delete_expert_rule(
            expert_rule_id,
            company_id=request.user.company_id,
            is_superuser=getattr(request.user, "is_superuser", False),
        )


# ----- 规则晋升 (rule-promotions, 平台超管) -----
# POST body: rule_method_ids  规则方法 id 列表（必填）

class RulePromotionView(BaseView):
    """规则晋升到公共库（平台超管专用）。

    【注意】**为什么只有平台超管能做**：公共库是**全平台资产** ——
       规则一旦晋升进去，**所有租户**的试模推荐都会用上它。
       若允许租户自助晋升，等于任何租户都能把任意规则扩散给所有租户。
       ⇒ view 层 `require_superuser`，service 层再校验一次（双保险）。

    【注意】**语义是「移动」不是「复制」**：规则的所属库改指向公共库，
       原租户私库不再保留该规则；规则的 `company_id` 保留原租户值作溯源。
    """

    @method_decorator(
        audit_action(
            "update",
            "rule_promotion",
            target_id=result_field("public_library.id"),
            target_name=result_field("public_library.name"),
            description=result_description(
                "规则晋升到公共库（全平台资产）", "promoted_count", "条"
            ),
        )
    )
    @method_decorator(require_superuser)
    def post(self, request):
        data = request.DATA or {}
        return rule_promotion.promote_rules_to_public(
            rule_method_ids=data.get('rule_method_ids') or [],
            is_superuser=getattr(request.user, 'is_superuser', False),
            operator=_operator_name(request),
        )
