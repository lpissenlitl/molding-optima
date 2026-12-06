import logging
from functools import wraps

from django.conf import settings
from django.http import HttpRequest

from extensions.exceptions import BizException
from identity.exceptions import ERROR_USER_TOKEN_NOT_EXISTS, ERROR_USER_PERMISSION_DENIED
from identity.services.user_service import get_user_by_token

logger = logging.getLogger(__name__)


def _authenticate_request(request: HttpRequest):
    """从 request 中解析 token 并设置 request.user，返回 User 对象。"""
    if not isinstance(request, HttpRequest):
        raise Exception(
            "the first parameter must be request, "
            "you must use @method_decorator(require_login/require_admin) if you use the class-based View."
        )
    
    token = request.META.get("HTTP_X_AUTH_TOKEN")
    if not token:
        token = request.GET.get("token")
    if not token:
        raise BizException(ERROR_USER_TOKEN_NOT_EXISTS, "Authorization token is missing.")
    
    user = get_user_by_token(request, token)
    if not user:
        raise BizException(ERROR_USER_TOKEN_NOT_EXISTS, "Authorization token is invalid.")
    
    request.user = user
    request.user_id = user.id
    request.token = token
    return user


def require_login(func):
    """登录校验装饰器。"""
    @wraps(func)
    def wrapper(*args, **kwargs):
        _authenticate_request(args[0])
        return func(*args, **kwargs)
    return wrapper


def require_admin(func):
    """管理员权限校验装饰器（包含登录校验）。

    允许以下用户通过：
    1. is_superuser=True（超级管理员，可接管任意公司）
    2. is_tenant_admin=True（租户管理员，由超级管理员接管后设置）
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        user = _authenticate_request(args[0])
        if not (user.is_superuser or user.is_tenant_admin):
            raise BizException(ERROR_USER_PERMISSION_DENIED, "需要管理员权限")
        return func(*args, **kwargs)
    return wrapper


def require_superuser(func):
    """超级管理员权限校验装饰器（包含登录校验）。

    只允许 is_superuser=True 通过：
    - 超级管理员未接管时（company_id=None）：可看平台级内部数据（如系统演示公司的专家规则）
    - 超级管理员接管某公司后（company_id=<被接管公司>）：仍可看（全局视角）
    - 租户管理员 / 普通用户：拒绝（专家规则属于平台级内部规则，不向租户展示）

    使用场景：
    - 专家规则（ExpertRule）：工艺参数初始化系数，是平台级内部规则
    - 系统演示数据管理：只允许平台超管操作
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        user = _authenticate_request(args[0])
        if not user.is_superuser:
            raise BizException(ERROR_USER_PERMISSION_DENIED, "需要超级管理员权限")
        return func(*args, **kwargs)
    return wrapper


def require_permission(*permission_codes: str):
    """权限码校验装饰器（包含登录校验）。

    **判定语义**：传入多个权限码时是 **OR** —— 任一命中即放行。
    例：`require_permission("view_mold", "create_mold")`

    **与超管 / 租户管理员的关系**：本装饰器不特判这两种身份。
    `User.get_permissions()` 已按 is_superuser / is_tenant_admin(tier_level)
    展开成完整权限集，本装饰器只做「用户权限集是否包含目标码」的判定。

    **全局开关**（settings.RBAC_ENFORCEMENT_ENABLED，默认 False）：
    - False = **影子模式**：只打 warning 日志（记录本应被拦截的访问），**不拦截**
      ⇒ 当前线上行为不变，但能提前看到「若开启会拦掉谁」的影响面；
    - True  = 真正拦截：无任一权限码 ⇒ 403（ERROR_USER_PERMISSION_DENIED）。

    **空参数**：退化为「仅登录校验」并打 warning。
    理由：漏写权限码时，失败方向应是「不限制」而非「全员 403」——
    前者可被发现，后者会直接打瘫业务。

    **当前状态**：RBAC 批次 1 —— 机制已就绪，**业务视图尚未接线**。
    接线方式与批次划分见 `docs/rbac-permission-draft.md`。

    Raises:
        BizException: 未登录（ERROR_USER_TOKEN_NOT_EXISTS）；
                     已登录但无权限且开关已开启（ERROR_USER_PERMISSION_DENIED）。
    """

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            user = _authenticate_request(args[0])

            if not permission_codes:
                logger.warning(
                    "require_permission 未指定权限码，退化为仅登录校验（function=%s）",
                    getattr(func, "__name__", "?"),
                )
                return func(*args, **kwargs)

            if any(user.has_permission(code) for code in permission_codes):
                return func(*args, **kwargs)

            if not getattr(settings, "RBAC_ENFORCEMENT_ENABLED", False):
                # 影子模式：记日志但放行（RBAC 批次 1：机制就绪，业务未启用）
                logger.warning(
                    "[RBAC 影子模式] 用户 %s 缺少权限 %s，本次访问被放行"
                    "（settings.RBAC_ENFORCEMENT_ENABLED=False）",
                    getattr(user, "username", "?"),
                    "/".join(permission_codes),
                )
                return func(*args, **kwargs)

            raise BizException(
                ERROR_USER_PERMISSION_DENIED,
                "缺少权限: " + "/".join(permission_codes),
            )
        return wrapper

    return decorator