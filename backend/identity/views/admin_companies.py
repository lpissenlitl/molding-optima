from extensions.views import BaseView, PaginationResponse
from django.utils.decorators import method_decorator
from extensions.decorators import validate_parameters
from identity.audit import audit_action
from identity.schemas import (
    CompanySchema,
    CompanyListSchema,
    CompanyQuotaSchema,
    OrganizationSchema,
    OrganizationListSchema,
    OrganizationBatchUpdateSchema
)
from identity.decorators import require_admin
from identity.services import company_service
from extensions.schemas import BatchDeleteSchema


class AdminCompanyDetailView(BaseView):
    """管理员获取公司详情。"""
    
    @method_decorator(require_admin)
    def get(self, request, company_id):
        return company_service.get_company_info(company_id=company_id)
    
    @method_decorator(audit_action("update", "company"))
    @method_decorator(require_admin)
    @method_decorator(validate_parameters(CompanySchema))
    def put(self, request, company_id, cleaned_data):
        return company_service.update_company_info(company_id=company_id, **cleaned_data)

    @method_decorator(audit_action("delete", "company"))
    @method_decorator(require_admin)
    def delete(self, request, company_id):
        return company_service.delete_company(company_id=company_id)


class AdminCompanyListView(BaseView):
    """管理员公司列表。"""
    
    @method_decorator(require_admin)
    @method_decorator(validate_parameters(CompanyListSchema))
    def get(self, request, cleaned_data):
        """管理员获取公司列表。"""
        total, items = company_service.get_list_of_company(**cleaned_data)
        return PaginationResponse(total, items)
    
    @method_decorator(audit_action("create", "company"))
    @method_decorator(require_admin)
    @method_decorator(validate_parameters(CompanySchema))
    def post(self, request, cleaned_data):
        """管理员创建公司。"""
        return company_service.create_company(operator=request.user, **cleaned_data)
        
    @method_decorator(audit_action("delete", "company"))
    @method_decorator(require_admin)
    @method_decorator(validate_parameters(BatchDeleteSchema))
    def delete(self, request, cleaned_data):
        """批量删除公司。"""
        return company_service.batch_delete_company(**cleaned_data)


class AdminCompanyQuotaView(BaseView):
    """管理员分配租户存储配额（设计文档 §4.8：未分配 = 无限制）。"""

    @method_decorator(require_admin)
    def get(self, request, company_id):
        """获取租户配额。"""
        return company_service.get_company_quota(company_id=company_id)

    @method_decorator(audit_action("update", "company", description="分配租户存储配额"))
    @method_decorator(require_admin)
    @method_decorator(validate_parameters(CompanyQuotaSchema))
    def put(self, request, company_id, cleaned_data):
        """分配租户配额（三个维度，留空 = 不限制）。"""
        return company_service.update_company_quota(
            company_id=company_id, **cleaned_data
        )


class AdminCompanyEnableView(BaseView):
    @method_decorator(audit_action("update", "company", description="启用公司"))
    @method_decorator(require_admin)
    def put(self, request, company_id):
        """管理员启用公司。"""
        return company_service.enable_company(company_id=company_id)


class AdminCompanyDisableView(BaseView):
    
    @method_decorator(audit_action("update", "company", description="禁用公司"))
    @method_decorator(require_admin)
    def put(self, request, company_id):
        """管理员禁用公司。"""
        return company_service.disable_company(company_id=company_id)


class AdminAssumeCompanyView(BaseView):
    
    @method_decorator(audit_action("update", "company", description="接管公司"))
    @method_decorator(require_admin)
    def put(self, request, company_id):
        """管理员开始接管公司。"""
        return company_service.assume_company(user=request.user, company_id=company_id)


class AdminReleaseCompanyView(BaseView):
    
    @method_decorator(audit_action("update", "company", description="放弃公司接管"))
    @method_decorator(require_admin)
    def put(self, request, company_id):
        """管理员放弃公司。"""
        return company_service.release_company(user=request.user, company_id=company_id)

        
class AdminOrganizationListView(BaseView):
    
    @method_decorator(require_admin)
    @method_decorator(validate_parameters(OrganizationListSchema))
    def get(self, request, cleaned_data):
        """管理员获取组织列表。"""
        # tree=true 返回完整组织树（用于前端 el-tree-select 等场景）
        if cleaned_data.pop("tree", False):
            return company_service.get_organization_tree(
                company_id=request.user.company_id
            )
        total, groups = company_service.get_list_of_organization(
            company_id=request.user.company_id,
            **cleaned_data
        )
        return PaginationResponse(total, groups)
    
    @method_decorator(audit_action("create", "organization"))
    @method_decorator(require_admin)
    @method_decorator(validate_parameters(OrganizationSchema))
    def post(self, request, cleaned_data):
        """管理员创建组织。"""
        return company_service.create_organization(
            operator=request.user,
            company_id=request.user.company_id,
            **cleaned_data
        )
    
    @method_decorator(audit_action("update", "organization", description="批量更新组织结构"))
    @method_decorator(require_admin)
    @method_decorator(validate_parameters(OrganizationBatchUpdateSchema))
    def put(self, request, cleaned_data):
        """管理员批量更新组织。"""
        return company_service.batch_update_organization_structure(
            company_id=request.user.company_id, **cleaned_data
        )
    
    @method_decorator(audit_action("delete", "organization"))
    @method_decorator(require_admin)
    @method_decorator(validate_parameters(BatchDeleteSchema))
    def delete(self, request, cleaned_data):
        """管理员批量删除组织。"""
        return company_service.batch_delete_organization(
            company_id=request.user.company_id, **cleaned_data
        )


class AdminOrganizationDetailView(BaseView):
    
    @method_decorator(require_admin)
    def get(self, request, organization_id):
        """管理员获取组织详情。"""
        return company_service.get_organization_info(
            organization_id=organization_id, company_id=request.user.company_id
        )
    
    @method_decorator(audit_action("update", "organization"))
    @method_decorator(require_admin)
    @method_decorator(validate_parameters(OrganizationSchema))
    def put(self, request, organization_id, cleaned_data):
        """管理员更新组织信息。"""
        return company_service.update_organization_info(
            organization_id=organization_id,
            company_id=request.user.company_id,
            **cleaned_data
        )
    
    @method_decorator(audit_action("delete", "organization"))
    @method_decorator(require_admin)
    def delete(self, request, organization_id):
        """管理员删除组织信息。"""
        return company_service.delete_organization(
            organization_id=organization_id, company_id=request.user.company_id
        )
