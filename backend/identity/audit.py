# -*- coding: utf-8 -*-
"""操作审计（``OperationLog`` 落库）核心。

【为什么放在 identity】
``OperationLog`` 模型在 ``identity/models/operation.py``，审计是它的**唯一写入方**
⇒ 写入逻辑与模型同处一个 app，避免各业务模块各写一套、各写各的字段口径。

【三条核心纪律】

1. **审计写入永不打断业务**
   写日志失败只记 ``logger.exception``，绝不向上抛。
   理由：审计是旁路，主流程的成功率不能被审计拖低；反过来说，
   「业务成功但审计没写进去」是**可观测**的缺口，「业务被审计写崩」是**不可接受**的事故。

2. **审计写在业务事务之外**
   装饰器在视图方法**返回 / 抛错之后**才落库，而业务侧的事务
   （``transaction.atomic``）在方法返回前就已提交或回滚
   ⇒ 业务回滚**不会把失败痕迹一起抹掉**（否则审计就白记了）。

3. **记快照，不记外键**
   模型层是 ``CharField`` 快照（``user_name`` / ``com_name`` / ``org_name``），
   用户改名、公司改名、用户被删之后，历史日志仍显示**当时**的名称与归属。

【用法】

在视图方法上加装饰器（**放在最外层**，这样鉴权失败 / 参数非法也会被记录）::

    @method_decorator(audit_action("update", "mold"))
    @method_decorator(require_login)
    def put(self, request, mold_id, cleaned_data):
        ...

装饰器需要 ``request`` 在 ``args``/``kwargs`` 里 —— Django 的 ``method_decorator``
保证了这一点（``self, request, ...``）。

【没有用户身份的请求（租户令牌下载）】
视图里解密出 ``tenant_slug`` 后挂到 ``request.tenant_slug``，
本模块据此回填公司快照（``com_id`` / ``com_name``），
使这类"数据出站"事件也能按租户检索。
"""
import logging
from dataclasses import dataclass
from functools import wraps

from django.conf import settings
from django.http import HttpRequest

from extensions.exceptions import BizException
from utils.http import get_client_ip

logger = logging.getLogger(__name__)


# ============================================================================
# 字段长度上限 —— 与 OperationLog 模型字段一一对应（超长直接截断，不报错）
# ============================================================================
MAX_LENGTHS = {
    "user_id": 50,
    "user_name": 50,
    "user_role": 255,
    "com_id": 50,
    "com_name": 50,
    "org_id": 50,
    "org_name": 50,
    "action": 20,
    "target_type": 50,
    "target_id": 50,
    "target_name": 50,
    "description": 255,
    "status": 20,
    "error_summary": 255,
    "ip_address": 50,
    "user_agent": 255,
    "client_type": 50,
}

#: 无用户身份时 ``user_name`` 的占位值（模型该字段非空）
ANONYMOUS_USER_NAME = "未认证"

#: 自动解析"被操作对象 id"时**忽略**的路径参数 —— 它们不是对象标识
NON_TARGET_KWARG_KEYS = {
    "request",
    "cleaned_data",
    "import_id",   # Excel 导入的暂存批次号，不是业务对象 id
    "batch_key",   # 归档批次键，同上
}

#: 自动解析"被操作对象名称"时依次尝试的返回体字段
#: （按业务对象排布：通用 → 主数据 → 工艺 → 规则；同一个返回体里
#:   只有本对象的字段会命中，不会串味）
TARGET_NAME_KEYS = (
    # 通用
    "name",
    "code",
    "title",
    "username",
    "filename",
    # 主数据
    "mold_no",
    "project_name",
    "device_no",
    "equipment_name",
    # 工艺
    "condition_no",
    "parameter_no",
    # 规则
    "keyword_name",
    "library_name",
    "rule_name",
    "rule_no",
)

#: 移动端 UA 特征 —— 用于 ``client_type`` 粗分类
_MOBILE_UA_MARKERS = ("mobile", "android", "iphone", "ipad", "ipod", "harmony")


class _NoTarget:
    """显式表示"本次操作没有单一目标对象"。

    与 ``None`` 的区别：``None`` = **自动解析**（装饰器默认值），
    ``NO_TARGET`` = **明确不要目标**（如批量删除，影响的是一批对象）。
    """

    def __repr__(self):  # pragma: no cover - 仅调试用
        return "<no target>"


NO_TARGET = _NoTarget()


@dataclass
class AuditContext:
    """一次审计的上下文（传给自定义解析器）。"""

    request: HttpRequest | None = None
    #: URL 路径参数 + 视图方法的关键字参数（已剔除 request）
    kwargs: dict = None
    #: 视图方法的原始返回值（成功时）
    result: object = None
    #: 视图方法抛出的异常（失败时）
    exc: BaseException | None = None

    def __post_init__(self):
        if self.kwargs is None:
            self.kwargs = {}


# ============================================================================
# 常用解析器（给 ``audit_action`` 的 target_id / target_name 用）
# ============================================================================


def current_user_id(ctx: AuditContext):
    """当前登录用户 id —— 自助操作（改自己的资料 / 改密 / 登出）的目标就是本人。"""
    user = getattr(ctx.request, "user", None)
    return getattr(user, "id", None)


def current_username(ctx: AuditContext):
    """当前登录用户名。"""
    user = getattr(ctx.request, "user", None)
    return getattr(user, "username", None)


def request_username(ctx: AuditContext):
    """请求体里的 username —— 登录 / 注册**失败**时用来定位"是谁在试"。

    失败路径下没有登录用户，成功路径下返回体里也有 username ⇒ 两边口径一致。
    """
    data = getattr(ctx.request, "DATA", None)
    if not isinstance(data, dict):
        return None
    return data.get("username")


def _dig(data, path: str):
    """按点号路径取值（``"condition.id"`` → ``data["condition"]["id"]``）。"""
    current = data
    for part in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
        if current is None:
            return None
    return current


def result_field(*names):
    """解析器工厂：从视图返回体里取指定字段（取第一个有值的）。

    例：``target_id=result_field("tuning_record_id")``
    嵌套结构用点号路径：``target_id=result_field("condition.id")``
    """

    def resolver(ctx: AuditContext):
        result = ctx.result
        if not isinstance(result, dict):
            return None
        for name in names:
            value = _dig(result, name)
            if value is not None:
                return str(value)
        return None

    return resolver


def result_fields(*names, sep: str = " "):
    """解析器工厂：把返回体里多个字段拼成目标名称（按给定顺序，跳过空值）。

    用于“一个对象的显示名由多个字段组成”的场景 —— 如材料的
    ``缩写 + 牌号``（``abbreviation`` + ``grade``）。

    例：``target_name=result_fields("abbreviation", "grade", sep=" ")``
    """

    def resolver(ctx: AuditContext):
        result = ctx.result
        if not isinstance(result, dict):
            return None
        parts = []
        for name in names:
            value = _dig(result, name)
            if value not in (None, ""):
                parts.append(str(value))
        return sep.join(parts) if parts else None

    return resolver


def kwarg(*names):
    """解析器工厂：从 URL 路径参数里取指定键（取第一个存在的）。

    自动解析只认 ``*_id`` / ``uuid`` 这类通用命名；当业务对象用别的键名
    （如归档批次的 ``batch_key``）时，用它显式指定。

    例：``target_id=kwarg("batch_key")``
    """

    def resolver(ctx: AuditContext):
        for name in names:
            value = (ctx.kwargs or {}).get(name)
            if value is not None:
                return str(value)
        return None

    return resolver


def result_description(prefix: str, field: str = "", unit: str = ""):
    """描述解析器：固定前缀 + 返回体里的计数。

    批量操作的影响条数用得上（如批量删除影响了多少条、晋升了多少条）。
    字段缺失时（失败路径没有返回体）**只保留前缀，不编造数字**。

    例：``description=result_description("批量删除工艺记录", unit="条")``
    例：``description=result_description("规则晋升到公共库", "promoted_count", "条")``
    """

    def resolver(ctx: AuditContext):
        value = None
        if field and isinstance(ctx.result, dict):
            value = _dig(ctx.result, field)
        elif not field and isinstance(ctx.result, int) and not isinstance(ctx.result, bool):
            value = ctx.result
        if value is None:
            return prefix
        suffix = f" {unit}" if unit else ""
        return f"{prefix}（{value}{suffix}）"

    return resolver


# ============================================================================
# 基础工具
# ============================================================================


def _truncate(value, field_name: str):
    """按模型字段长度截断（避免超长导致写库失败）。"""
    if value is None:
        return None
    text = str(value)
    limit = MAX_LENGTHS.get(field_name)
    if limit is None or len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)] + "…"


def _extract_request(args: tuple, kwargs: dict):
    """从调用参数里找出 request。

    ``method_decorator`` 包装后的调用形态是 ``(self, request, ...)``，
    但直接当普通装饰器用时可能是 ``(request, ...)`` ⇒ 按类型扫描更稳。
    """
    request = kwargs.get("request")
    if isinstance(request, HttpRequest):
        return request
    for arg in args:
        if isinstance(arg, HttpRequest):
            return arg
    return None


def _detect_client_type(user_agent: str):
    """由 User-Agent 粗分类客户端类型。"""
    if not user_agent:
        return None
    lowered = user_agent.lower()
    if any(marker in lowered for marker in _MOBILE_UA_MARKERS):
        return "mobile"
    if "mozilla" in lowered:
        return "web"
    return "other"


def _client_snapshot(request):
    """客户端信息快照（IP / UA / 客户端类型）。"""
    if request is None:
        return {"ip_address": None, "user_agent": None, "client_type": None}
    try:
        ip_address = get_client_ip(request)
    except Exception:  # pragma: no cover - request 不规范时兜底
        ip_address = None
    user_agent = request.META.get("HTTP_USER_AGENT", "")
    return {
        "ip_address": ip_address,
        "user_agent": user_agent,
        "client_type": _detect_client_type(user_agent),
    }


def _role_names(user) -> str | None:
    """角色名（逗号分隔）。

    超管 / 租户管理员不靠角色表，直接给身份标签 —— 审计里要能一眼看出
    "这是超管干的"还是"这是某个业务角色干的"。
    """
    try:
        if getattr(user, "is_superuser", False):
            return "超级管理员"
        if getattr(user, "is_tenant_admin", False):
            return "租户管理员"
        names = [role.name for role in user.roles.all() if role.name]
        return ",".join(names) if names else None
    except Exception:
        logger.debug("取角色名失败（忽略）", exc_info=True)
        return None


def _company_by_tenant_slug(tenant_slug: str):
    """按租户标识取公司（用于无用户身份的请求回填公司快照）。"""
    if not tenant_slug:
        return None
    try:
        from identity.models import Company

        return Company.objects.filter(tenant_slug=tenant_slug).first()
    except Exception:
        logger.debug("按 tenant_slug 取公司失败（忽略）", exc_info=True)
        return None


def _user_snapshot(user, request=None):
    """操作人 / 公司 / 组织快照。"""
    if user is None:
        snapshot = {
            "user_id": None,
            "user_name": ANONYMOUS_USER_NAME,
            "user_role": None,
            "com_id": None,
            "com_name": None,
            "org_id": None,
            "org_name": None,
        }
        # 无用户身份但带租户标识（租户令牌下载）⇒ 回填公司归属
        tenant_slug = getattr(request, "tenant_slug", None) if request is not None else None
        company = _company_by_tenant_slug(tenant_slug)
        if company is not None:
            snapshot["com_id"] = company.id
            snapshot["com_name"] = company.name
        return snapshot

    company = getattr(user, "company", None)
    organization = getattr(user, "organization", None)
    return {
        "user_id": getattr(user, "id", None),
        "user_name": getattr(user, "username", None) or ANONYMOUS_USER_NAME,
        "user_role": _role_names(user),
        "com_id": getattr(user, "company_id", None),
        "com_name": getattr(company, "name", None),
        "org_id": getattr(user, "organization_id", None),
        "org_name": getattr(organization, "name", None),
    }


# ============================================================================
# 目标解析
# ============================================================================


def _auto_target_id(ctx: AuditContext):
    """自动解析"被操作对象 id"。

    顺序：
    1. **返回体里的 id** —— 新建场景最精确（刚建出来的那个对象）
    2. **URL 路径参数** —— 更新 / 删除场景（返回体可能为空）
    """
    result = ctx.result
    if isinstance(result, dict):
        value = result.get("id")
        if value is not None:
            return str(value)

    for key, value in (ctx.kwargs or {}).items():
        if key in NON_TARGET_KWARG_KEYS:
            continue
        if key.endswith("_id") or key == "uuid":
            return str(value)
    return None


def _auto_target_name(ctx: AuditContext):
    """自动解析"被操作对象名称"。"""
    result = ctx.result
    if isinstance(result, dict):
        for key in TARGET_NAME_KEYS:
            value = result.get(key)
            if value:
                return str(value)
    return None


def _resolve_value(spec, ctx: AuditContext):
    """按声明解析字段值。

    - ``None``        → 走自动解析（由调用方决定）
    - 可调用对象       → 以 ``AuditContext`` 为入参调用
    - 其它            → 常量
    """
    if callable(spec):
        try:
            return spec(ctx)
        except Exception:
            logger.exception("审计字段解析器异常（已忽略该字段）")
            return None
    return spec


def _resolve_target_id(ctx: AuditContext, spec):
    if spec is NO_TARGET:
        return None
    if spec is not None:
        return _resolve_value(spec, ctx)
    return _auto_target_id(ctx)


def _resolve_target_name(ctx: AuditContext, spec):
    if spec is NO_TARGET:
        return None
    if spec is not None:
        return _resolve_value(spec, ctx)
    return _auto_target_name(ctx)


def _resolve_description(ctx: AuditContext, spec):
    """操作详情。默认取「方法 + 路径」，批量操作补上影响条数。"""
    if spec is not None:
        return _resolve_value(spec, ctx)

    request = ctx.request
    if request is None:
        return None

    description = f"{request.method} {request.path}"
    result = ctx.result
    if isinstance(result, int) and not isinstance(result, bool):
        description = f"{description}（影响 {result} 条）"
    return description


def _error_summary(exc: BaseException | None):
    """错误摘要（截断前由 ``_truncate`` 统一处理）。"""
    if exc is None:
        return None
    if isinstance(exc, BizException):
        return exc.detail_message
    return f"{exc.__class__.__name__}: {exc}"


# ============================================================================
# 落库
# ============================================================================


def record_operation(
    *,
    action: str,
    target_type: str,
    request=None,
    user=None,
    target_id=None,
    target_name=None,
    description=None,
    status: str = "success",
    error_summary=None,
) -> "object | None":
    """写一条操作日志。

    **永不抛异常** —— 审计是旁路，写不进去只记日志。

    Args:
        action: 动作类型（对应 ``OperationLog.ACTION_CHOICES``）
        target_type: 被操作对象类型（如 ``mold`` / ``user`` / ``file``）
        request: 请求对象（用于取用户与客户端信息）
        user: 操作人（不给则从 ``request.user`` 取）
        target_id / target_name / description: 目标与详情
        status: ``success`` / ``failure``
        error_summary: 失败原因

    Returns:
        落库成功的 ``OperationLog`` 实例；失败 / 被开关关闭时返回 ``None``
    """
    if not getattr(settings, "AUDIT_LOG_ENABLED", True):
        return None

    try:
        from identity.models import OperationLog  # 延迟导入：避免 app 装载期循环依赖

        if user is None and request is not None:
            user = getattr(request, "user", None)

        fields = {
            **_user_snapshot(user, request),
            **_client_snapshot(request),
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "target_name": target_name,
            "description": description,
            "status": status,
            "error_summary": error_summary,
        }
        fields = {
            key: _truncate(value, key)
            for key, value in fields.items()
            if value is not None
        }
        # user_name 是非空字段 —— 即便前面被过滤掉也要保证有值
        fields.setdefault("user_name", ANONYMOUS_USER_NAME)

        return OperationLog.objects.create(**fields)
    except Exception:
        logger.exception(
            "操作审计写入失败（action=%s, target_type=%s）—— 业务不受影响",
            action,
            target_type,
        )
        return None


# ============================================================================
# 视图装饰器
# ============================================================================


def audit_action(
    action: str,
    target_type: str,
    *,
    target_id=None,
    target_name=None,
    description=None,
):
    """给视图方法挂上操作审计。

    Args:
        action: 动作类型（``create`` / ``update`` / ``delete`` / ``import`` /
            ``export`` / ``login`` / ``logout`` / ``reset_password`` /
            ``change_password``）
        target_type: 被操作对象类型
        target_id: 目标 id。``None`` = 自动解析；``NO_TARGET`` = 明确无单一目标；
            字符串 = 常量；可调用对象 = 自定义解析器（入参 ``AuditContext``）
        target_name: 目标名称（同样支持自动解析 / 常量 / 解析器）
        description: 操作详情（``None`` = 自动取「方法 + 路径」）

    **摆放位置**：应放在装饰器链的**最外层**，这样鉴权失败、参数非法
    也会被记录（失败痕迹往往比成功痕迹更值钱）。
    """

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            request = _extract_request(args, kwargs)
            ctx = AuditContext(request=request, kwargs=kwargs)

            try:
                result = func(*args, **kwargs)
            except Exception as exc:
                ctx.exc = exc
                _write(
                    ctx,
                    action=action,
                    target_type=target_type,
                    target_id=target_id,
                    target_name=target_name,
                    description=description,
                    status="failure",
                    error_summary=_error_summary(exc),
                )
                raise

            ctx.result = result
            _write(
                ctx,
                action=action,
                target_type=target_type,
                target_id=target_id,
                target_name=target_name,
                description=description,
                status="success",
                error_summary=None,
            )
            return result

        return wrapper

    return decorator


def _write(ctx, *, action, target_type, target_id, target_name, description, status, error_summary):
    """组装并落库（内部异常一律吞掉 —— 审计不打断业务）。"""
    try:
        record_operation(
            action=action,
            target_type=target_type,
            request=ctx.request,
            target_id=_resolve_target_id(ctx, target_id),
            target_name=_resolve_target_name(ctx, target_name),
            description=_resolve_description(ctx, description),
            status=status,
            error_summary=error_summary,
        )
    except Exception:
        logger.exception("审计记录组装失败（已忽略）")
