# -*- coding: utf-8 -*-
r"""操作审计（``OperationLog`` 落库）回归测试。

【为什么锁这些行为】
``OperationLog`` 模型自建项目起就存在，但**长期没有任何写入方** ——
表是空的，审计就是一句空话。本文件钉的是「审计这条链路真的通了」，
而且钉的是**业务最看重的那几件事**：

1. **写了** —— 关键操作真的落库（identity / masterdata / filecenter / process 四模块）
2. **写全** —— 操作人 / 公司 / 组织 / 客户端信息是**快照**（事后改名不影响历史）
3. **失败也写** —— 业务抛异常时落 ``status='failure'``，且异常**继续向上抛**
   （审计是旁路，不是业务的兜底；也不能把失败吞掉）
4. **鉴权失败也写** —— 未登录 / 无权限的越权尝试要留痕（这是审计最有价值的部分）
5. **审计不拖垮业务** —— 审计写库失败时业务照常成功（旁路纪律）
6. **开关有效** —— ``AUDIT_LOG_ENABLED=False`` 时一条都不写

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_operation_log_audit.py -q
"""
import json
import os
from datetime import datetime, timedelta
from unittest import mock

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from django.test import Client, RequestFactory  # noqa: E402

from extensions.encrypt.pwdutils import hash_pwd  # noqa: E402
from extensions.exceptions import BizException, ERROR_ILLEGAL_ARGUMENT  # noqa: E402
from filecenter.models import BusinessKind, UsageKind  # noqa: E402
from identity.audit import (  # noqa: E402
    NO_TARGET,
    audit_action,
    record_operation,
    result_description,
    result_field,
    result_fields,
)
from identity.models import Company, OperationLog, Organization, Token, User  # noqa: E402

# 本文件所有用例都要真库
pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# 测试数据
# ---------------------------------------------------------------------------


def _make_user(username="audit_user", is_superuser=False):
    """建一个带公司 / 组织的用户（审计快照要能取到这三层）。"""
    company = Company.objects.create(name=f"{username}_公司")
    organization = Organization.objects.create(name=f"{username}_部门", company=company)
    user = User.objects.create(
        username=username,
        password=hash_pwd("test-pass"),
        company=company,
        organization=organization,
        engineer_name="审计测试员",
        is_superuser=is_superuser,
    )
    return company, organization, user


def _token(user) -> str:
    """签一个可用 token（与 ``Token.create`` 同一口径：raw token + sha256 落库）。"""
    import hashlib
    import secrets

    raw = secrets.token_urlsafe(48)
    Token.objects.create(
        user=user,
        token=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        expires_at=datetime.now() + timedelta(hours=6),
    )
    return raw


def _client(user) -> Client:
    client = Client()
    client.defaults["HTTP_X_AUTH_TOKEN"] = _token(user)
    return client


def _request(path="/api/molds/", method="post", user=None, ua=None, body=None):
    """造一个带客户端信息的 request（``RequestFactory`` 默认不给 UA）。"""
    factory = RequestFactory()
    request = getattr(factory, method)(path, data=json.dumps(body or {}), content_type="application/json")
    request.META["HTTP_USER_AGENT"] = ua or "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
    request.META["REMOTE_ADDR"] = "10.0.0.8"
    if user is not None:
        request.user = user
    return request


# ---------------------------------------------------------------------------
# 1. 核心落库语义（装饰器层）
# ---------------------------------------------------------------------------


def test_success_writes_one_log_with_full_snapshot():
    """成功路径：落**一条**日志，操作人 / 公司 / 组织 / 客户端信息齐全。"""
    company, organization, user = _make_user()

    @audit_action("create", "mold", description="新建模具")
    def view(request, mold_id=None):
        return {"id": 42, "mold_no": "M-001"}

    result = view(_request(user=user), mold_id=None)
    assert result == {"id": 42, "mold_no": "M-001"}

    logs = OperationLog.objects.all()
    assert logs.count() == 1
    log = logs.first()
    assert log.action == "create"
    assert log.target_type == "mold"
    assert log.target_id == "42"          # 返回体 id 优先
    assert log.target_name == "M-001"     # 自动解析名称
    assert log.status == "success"
    assert log.error_summary is None
    assert log.description == "新建模具"
    # 快照：事后改名 / 删人都不影响历史日志
    assert log.user_id == str(user.id)
    assert log.user_name == user.username
    assert log.com_id == str(company.id)
    assert log.com_name == company.name
    assert log.org_id == str(organization.id)
    assert log.org_name == organization.name
    # 客户端信息
    assert log.ip_address == "10.0.0.8"
    assert "Mozilla" in log.user_agent
    assert log.client_type == "web"


def test_failure_writes_log_and_reraises():
    """失败路径：落 ``status='failure'`` + 错误摘要，且**异常继续向上抛**（不吞）。"""
    _make_user()

    @audit_action("update", "mold")
    def view(request):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "模具编号已存在")

    with pytest.raises(BizException):
        view(_request())

    log = OperationLog.objects.first()
    assert log is not None
    assert log.status == "failure"
    assert log.action == "update"
    assert "模具编号已存在" in log.error_summary


def test_audit_write_failure_never_breaks_business():
    """审计写库失败 ⇒ 业务照常返回（旁路纪律：审计不能拖垮主流程）。"""
    _make_user()

    @audit_action("create", "mold")
    def view(request):
        return {"ok": True}

    with mock.patch.object(
        OperationLog.objects, "create", side_effect=RuntimeError("审计库炸了")
    ):
        assert view(_request()) == {"ok": True}

    # 审计没写进去（这是**可观测**的缺口），但业务没受影响
    assert OperationLog.objects.count() == 0


def test_switch_disables_audit(settings):
    """``AUDIT_LOG_ENABLED=False`` ⇒ 一条都不写。"""
    _make_user()
    settings.AUDIT_LOG_ENABLED = False

    @audit_action("create", "mold")
    def view(request):
        return {"ok": True}

    assert view(_request()) == {"ok": True}
    assert OperationLog.objects.count() == 0


def test_long_fields_are_truncated():
    """超长字段截断到模型上限（截断后带省略号），而不是写库失败。"""
    _make_user()
    long_text = "超" * 400

    @audit_action("create", "mold", description=long_text)
    def view(request):
        return {"id": 1}

    view(_request())

    log = OperationLog.objects.first()
    assert len(log.description) == 255
    assert log.description.endswith("…")


def test_anonymous_fallback_when_no_user():
    """无用户身份（未登录 / 租户令牌请求）⇒ ``user_name`` 兜底为「未认证」。"""
    @audit_action("view", "file")
    def view(request):
        return {"id": 1}

    view(_request())

    log = OperationLog.objects.first()
    assert log.user_name == "未认证"
    assert log.user_id is None
    assert log.status == "success"


def test_target_id_falls_back_to_url_kwargs():
    """返回体没有 id 时（如删除类操作）⇒ 从 URL 路径参数解析。"""
    _make_user()

    @audit_action("delete", "mold")
    def view(request, mold_id=None):
        return None

    view(_request(method="delete"), mold_id=123)

    log = OperationLog.objects.first()
    assert log.target_id == "123"


def test_no_target_sentinel_skips_target_id():
    """``NO_TARGET``：批量操作明确「没有单一目标」⇒ 不落 target_id。"""
    _make_user()

    @audit_action("delete", "mold", target_id=NO_TARGET)
    def view(request, cleaned_data=None):
        return 3

    view(_request())

    log = OperationLog.objects.first()
    assert log.target_id is None
    assert log.target_type == "mold"


# ---------------------------------------------------------------------------
# 2. 解析器（target_id / target_name / description）
# ---------------------------------------------------------------------------


def test_result_field_reads_nested_path():
    """``result_field("condition.id")`` 能取到嵌套结构里的 id（算法类端点用）。"""
    _make_user()

    @audit_action(
        "create",
        "process_condition",
        target_id=result_field("condition.id"),
        target_name=result_field("condition.condition_no"),
    )
    def view(request):
        return {"condition": {"id": 77, "condition_no": "C-1"}}

    view(_request())

    log = OperationLog.objects.first()
    assert log.target_id == "77"
    assert log.target_name == "C-1"


def test_result_fields_joins_multiple_names():
    """``result_fields`` 把多字段拼成显示名（材料的缩写 + 牌号）。"""
    _make_user()

    @audit_action("create", "polymer", target_name=result_fields("abbreviation", "grade", sep=" "))
    def view(request):
        return {"id": 5, "abbreviation": "PP", "grade": "K2023"}

    view(_request())

    log = OperationLog.objects.first()
    assert log.target_name == "PP K2023"


def test_result_description_appends_count():
    """批量操作的条数进描述；字段缺失时**不编造数字**。"""
    _make_user()

    @audit_action("update", "rule_promotion", description=result_description("规则晋升", "promoted_count", "条"))
    def view(request):
        return {"promoted_count": 4}

    view(_request())
    assert OperationLog.objects.first().description == "规则晋升（4 条）"

    @audit_action("update", "rule_promotion", description=result_description("规则晋升", "promoted_count", "条"))
    def failing(request):
        raise BizException(ERROR_ILLEGAL_ARGUMENT, "没权限")

    with pytest.raises(BizException):
        failing(_request())

    log = OperationLog.objects.order_by("-id").first()
    assert log.description == "规则晋升"      # 失败路径不编造条数
    assert log.status == "failure"


# ---------------------------------------------------------------------------
# 3. 端点级（HTTP 边界）—— 确认四个模块真的接上了
# ---------------------------------------------------------------------------


def test_identity_login_failure_is_audited():
    """登录失败也要留痕（记录「谁在试」）。"""
    company, _organization, user = _make_user()

    response = Client().post(
        "/api/login/",
        data=json.dumps({"username": user.username, "password": "wrong-pass", "ua": "pytest"}),
        content_type="application/json",
    )
    assert response.status_code == 400

    log = OperationLog.objects.first()
    assert log is not None
    assert log.action == "login"
    assert log.target_type == "user"
    assert log.status == "failure"
    assert log.target_name == user.username
    assert log.user_name == "未认证"   # 登录失败时还没有登录用户


def test_masterdata_create_is_audited():
    """主数据写入落审计（创建辅助装置）。"""
    _company, _organization, user = _make_user()

    response = _client(user).post(
        "/api/auxiliary-equipments/",
        data=json.dumps({"equipment_name": "模温机", "equipment_type": "温控"}),
        content_type="application/json",
    )
    assert response.status_code == 200

    log = OperationLog.objects.first()
    assert log is not None
    assert log.action == "create"
    assert log.target_type == "auxiliary_equipment"
    assert log.status == "success"
    assert log.target_name == "模温机"
    assert log.user_id == str(user.id)


def test_filecenter_upload_is_audited(settings, tmp_path):
    """文件上传落审计（数据出站 / 入站的痕迹）。"""
    settings.STORE_PATH = str(tmp_path)
    BusinessKind.objects.get_or_create(
        code="mold", defaults={"label": "模具", "enabled": True}
    )
    UsageKind.objects.get_or_create(
        code="process",
        defaults={
            "label": "工艺",
            "dir_template": "{owner_id}",
            "allowed_owner_types": "mold",
            "enabled": True,
        },
    )
    _company, _organization, user = _make_user()

    from django.core.files.uploadedfile import SimpleUploadedFile

    upload = SimpleUploadedFile("audit.txt", b"audit bytes", content_type="text/plain")
    response = _client(user).post(
        "/api/files/",
        data={
            "file": upload,
            "business_id": "1",
            "business_type": "mold",
            "usage_type": "process",
        },
    )
    assert response.status_code == 200

    log = OperationLog.objects.first()
    assert log is not None
    assert log.action == "create"
    assert log.target_type == "file"
    assert log.status == "success"
    assert log.user_id == str(user.id)


def test_process_rule_keyword_create_is_audited():
    """规则中心写入落审计（service 层打桩，只验证接线）。"""
    _company, _organization, user = _make_user()

    with mock.patch(
        "process.services.rule.add_rule_keyword",
        return_value={"id": 9, "keyword_name": "保压时间"},
    ):
        response = _client(user).post(
            "/api/processes/rules/keywords/",
            data=json.dumps({"keyword_name": "保压时间"}),
            content_type="application/json",
        )
    assert response.status_code == 200

    log = OperationLog.objects.first()
    assert log is not None
    assert log.action == "create"
    assert log.target_type == "rule_keyword"
    assert log.target_id == "9"
    assert log.target_name == "保压时间"
    assert log.status == "success"


def test_process_unauthorized_attempt_is_audited():
    """⚠ 关键：**鉴权失败**也要留痕（越权尝试是审计最该抓的东西）。

    这条依赖「鉴权挂在方法级、审计挂在最外层」的摆放 ——
    类级 dispatch 鉴权会在方法之前执行，失败痕迹就丢了。
    """
    response = Client().post(
        "/api/processes/rules/keywords/",
        data=json.dumps({"keyword_name": "保压时间"}),
        content_type="application/json",
    )
    assert response.status_code == 400

    log = OperationLog.objects.first()
    assert log is not None
    assert log.action == "create"
    assert log.target_type == "rule_keyword"
    assert log.status == "failure"
    assert log.user_name == "未认证"
    assert log.error_summary


# ---------------------------------------------------------------------------
# 4. 接入点护栏 —— 防止后来者把某个模块的审计接入删掉 / 漏接
# ---------------------------------------------------------------------------

#: (视图文件相对路径, 必须出现的 target_type)
EXPECTED_WIRINGS = (
    ("identity/views/auth.py", '"user"'),
    ("identity/views/admin_users.py", '"user"'),
    ("identity/views/admin_roles.py", '"role"'),
    ("identity/views/admin_companies.py", '"company"'),
    ("masterdata/views/projects.py", '"project"'),
    ("masterdata/views/molds.py", '"mold"'),
    ("masterdata/views/polymers.py", '"polymer"'),
    ("masterdata/views/filllers.py", '"filler"'),
    ("masterdata/views/injections.py", '"injection_machine"'),
    ("masterdata/views/auxiliaries.py", '"auxiliary_equipment"'),
    ("filecenter/views.py", '"file"'),
    ("filecenter/space/views.py", '"archive_batch"'),
    ("process/views/processes.py", '"process_condition"'),
    ("process/views/rules.py", '"rule_keyword"'),
    ("process/views/mining.py", '"mining_rule"'),
)


@pytest.mark.parametrize("rel_path,target_type", EXPECTED_WIRINGS)
def test_every_module_is_wired(rel_path, target_type):
    """每个模块的视图里都要有对应 target_type 的审计接入。"""
    backend_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    source = open(os.path.join(backend_root, rel_path), encoding="utf-8").read()

    assert "audit_action(" in source, f"{rel_path} 没有接入审计"
    assert target_type in source, f"{rel_path} 缺少 {target_type} 的审计接入"


def test_audit_module_is_importable_and_exported():
    """审计核心模块对外接口齐全（其它模块靠它接入）。"""
    from identity import audit

    for name in (
        "audit_action",
        "record_operation",
        "current_user_id",
        "current_username",
        "request_username",
        "result_field",
        "result_fields",
        "result_description",
        "kwarg",
        "NO_TARGET",
    ):
        assert hasattr(audit, name), f"identity/audit.py 缺少 {name}"


def test_record_operation_returns_none_when_disabled(settings):
    """直接调 ``record_operation`` 时，开关关闭 ⇒ 返回 None 且不落库。"""
    _make_user()
    settings.AUDIT_LOG_ENABLED = False

    assert record_operation(action="create", target_type="mold", request=_request()) is None
    assert OperationLog.objects.count() == 0
