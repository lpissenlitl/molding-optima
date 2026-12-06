# -*- coding: utf-8 -*-
"""归档子域 · 接口层。

| 接口 | 作用 |
|---|---|
| ``GET  /api/space/batches/`` | 归档批次台账（哪些批次已归档、在哪、成功没）|
| ``POST /api/space/batches/<batch_key>/archive/`` | 手动触发归档（幂等）|
| ``POST /api/space/files/<uuid>/retrieve/`` | 从归档包取回单个文件 |
| ``GET  /api/space/usage/`` | 租户用量统计 |

不做自动归档 / 自动清理（无调度基础设施，见设计文档 §4.7）。
"""
from django.utils.decorators import method_decorator

from extensions.exceptions import BizException, ERROR_DATA_NOT_FOUND
from extensions.views import BaseView
from identity.audit import audit_action, kwarg
from identity.decorators import require_login
from filecenter.space import services as space_service


def _tenant_slug(request) -> str:
    """取当前用户的租户标识（未关联租户 ⇒ 无权操作存储）。"""
    company = getattr(request.user, "company", None)
    tenant_slug = getattr(company, "tenant_slug", None)
    if not tenant_slug:
        raise BizException(ERROR_DATA_NOT_FOUND, "当前用户未关联租户信息")
    return tenant_slug


class ArchiveBatchListView(BaseView):
    """归档批次台账。"""

    @method_decorator(require_login)
    def get(self, request):
        return space_service.list_batches(company_id=request.user.company_id)


class ArchiveBatchView(BaseView):
    """手动触发批次归档（幂等：重复触发不产生第二个包）。"""

    @method_decorator(
        audit_action(
            "update",
            "archive_batch",
            target_id=kwarg("batch_key"),
            description="手动触发批次归档",
        )
    )
    @method_decorator(require_login)
    def post(self, request, batch_key):
        return space_service.archive_batch(
            company_id=request.user.company_id,
            tenant_slug=_tenant_slug(request),
            batch_key=batch_key,
        )


class RetrieveFileView(BaseView):
    """从归档包取回单个文件（按成员提取，不全解）。"""

    @method_decorator(audit_action("update", "file", description="从归档包取回文件"))
    @method_decorator(require_login)
    def post(self, request, uuid):
        file = space_service.get_tenant_file(uuid, request.user.company_id)
        path = space_service.retrieve_file(file, _tenant_slug(request))
        return {
            "uuid": str(file.uuid),
            "filename": file.filename,
            "retrieved": True,
            "path": path,
        }


class SpaceUsageView(BaseView):
    """租户用量统计（文件数 / 总字节 / 按批次分布）。"""

    @method_decorator(require_login)
    def get(self, request):
        return space_service.get_usage(company_id=request.user.company_id)


class SpaceCalibrateView(BaseView):
    """磁盘校准（du 口径）：DB 累加 vs 磁盘实际，顺带暴露孤儿文件。"""

    @method_decorator(require_login)
    def post(self, request):
        return space_service.calibrate_usage(
            company_id=request.user.company_id,
            tenant_slug=_tenant_slug(request),
        )