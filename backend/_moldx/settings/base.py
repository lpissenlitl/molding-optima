"""base 层：所有环境一致的配置。

【分层原则】
- **base** = 与环境无关、任何环境都一样的值（应用清单、中间件、时区、文件策略…）
- **dev**  = 开发便利项（DEBUG、宽松域名、.env 读取）
- **prod** = 生产安全项（密钥必填、缺失即崩、域名白名单）

【判据】换环境这个值会不会变？不变 ⇒ base；会 ⇒ dev / prod 各自持有。
【收益】同一份代码跑三种环境 ⇒ 切环境不再改仓库里的文件，只改注入的值。
"""
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

# 项目根（backend/）
# ⚠ 本文件在 _moldx/settings/ 下，比原 _moldx/settings.py 多退一层 ⇒ 必须 parent.parent.parent
BASE_DIR = Path(__file__).resolve().parent.parent.parent


# ==================== Application definition ====================

INSTALLED_APPS = [
    'identity',
    'masterdata',
    'filecenter',
    'reporting',
    'process',
    'analytic',
    'bootstrap',
]

MIDDLEWARE = [
    # SecurityMiddleware：HSTS / SECURE_* / 内容类型嗅探防护（默认策略已收紧）
    'django.middleware.security.SecurityMiddleware',
    # CorsMiddleware：跨域策略 —— dev 放开、prod 走白名单（配置见 dev.py / prod.py）
    'corsheaders.middleware.CorsMiddleware',
    # XFrameOptionsMiddleware：防点击劫扰（只加响应头，不改请求处理 ⇒ 无行为风险）
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # 业务中间件：统一响应信封 + 异常兜底
    'extensions.middlewares.ApiMiddleware',
]
# 【刻意不挂的两个中间件】
# - CommonMiddleware：APPEND_SLASH 默认 True ⇒ 会把无尾斜杠 URL 301 重定向，**改变现有 API 行为**
# - CsrfViewMiddleware：本项目认证走自研 Token（JWT / X-Tenant-Token）⇒ 挂上会要求 CSRF token，打断现有客户端
#   （会话与消息中间件同理：本项目无 session / messages 需求）

ROOT_URLCONF = '_moldx.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
            ],
        },
    },
]

WSGI_APPLICATION = '_moldx.wsgi.application'


# ==================== Database ====================

DATABASE_ROUTERS = [
    '_moldx.db_router.MySQLRouter',
]
# ⚠ DATABASES 本身按环境分（dev 走本地默认值、prod 走环境变量必填）⇒ 不在本层


# ==================== Internationalization ====================

LANGUAGE_CODE = 'zh-hans'

TIME_ZONE = 'Asia/Shanghai'

USE_I18N = False

USE_L10N = False

USE_TZ = False


# ==================== Static files ====================

STATIC_URL = 'static/'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


# ==================== 文件存储（系统级兜底） ====================

MAX_FILE_SIZE = 1024 * 1024 * 1024  # 1G
ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "zip", "rar"}
CHUNK_RETENTION_HOURS = 24  # 临时文件保留时间

# 批次粒度（系统级兜底）
# 批次键 = 上传期次，由 filecenter.utils.build_batch_key 统一生成。
# 租户可在归档策略（ArchivePolicy.batch_granularity）里覆盖，取不到时用这里。
BATCH_GRANULARITY = "month"  # month / quarter / year

# 删除档位（系统级兜底）
# 租户未分配 DeletionPolicy 行时生效（设计文档 §4.5）。
# archive_only = 保守（本系统「不会主动删除」）；改成 delete_soft 即允许软删。
FILE_DELETION_ALLOW_MODE = "archive_only"  # archive_only / delete_soft / delete_hard
# 最小保留天数（软删后字节至少留这么久）
FILE_MIN_RETENTION_DAYS = 0


# ==================== RBAC 权限强制开关 ====================
# RBAC 批次 1：装饰器（require_permission）已就绪，但**业务视图尚未接线**。
# 本开关是接线时的「影子模式」：
#   False（默认）= 权限码只做记录（warning 日志），不拦截 ⇒ 当前行为不变
#   True            = 真正拦截：无权限码 ⇒ 403
# 接线顺序建议：先挂装饰器（开关保持 False，跑一轮看日志里的影响面），
#              确认权限码配齐后再置 True。
RBAC_ENFORCEMENT_ENABLED = False


# ==================== 操作审计开关 ====================
# 操作日志（identity.OperationLog）的全局开关：
#   True（默认）= 关键操作写审计日志（身份 / 主数据 / 文件 / 工艺四个模块）
#   False         = 完全不写（应急止血用 —— 审计表被撑爆、或写日志拖慢主流程时）
#
# ⚠ 审计写入**永不打断业务**（写失败只记 logger.exception），
#   所以关掉它不会让业务"变快到能接受"，只解决"审计表膨胀"这类问题。
AUDIT_LOG_ENABLED = True


# ==================== File upload ====================

FILE_UPLOAD_MAX_MEMORY_SIZE = 50 * 1024 * 1024


# ==================== 密码策略 ====================
# ⚠ 本项目**自研认证**（identity 模块：自建 User 模型 + Token），未安装 django.contrib.auth。
# ⇒ Django 的 AUTH_PASSWORD_VALIDATORS 在这里**不会被读取**（装了 auth 也没有可用的 UserModel），
#    属于误导性死配置，已从配置中移除。
# 真正的密码策略在 `extensions/encrypt/pwdutils.py::check_pwd_strength`：
#    注册（identity/services/user_service.py）与改密路径都在调用，当前校验长度 6~15 位。


# ==================== Logging ====================

def build_logging(log_dir):
    """按日志目录拼装 LOGGING 配置。

    【为什么做成函数】日志目录随环境而变（dev 在 backend/logs、prod 通常在 /var/log），
    但格式化器 / 处理器 / 降级档的**结构完全一致** ⇒ 结构留在 base，目录由调用方注入。
    """
    log_dir = Path(log_dir)
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ImproperlyConfigured(
            f"日志目录不可创建：{log_dir}（{exc}）。"
            '生产环境请用环境变量 LOG_DIR 指定一个可写目录。'
        ) from exc

    return {
        'version': 1,
        'disable_existing_loggers': False,
        'formatters': {
            'verbose': {
                'format': '{levelname} {asctime} {module} {message}',
                'style': '{',
            },
        },
        'handlers': {
            'console': {
                'class': 'logging.StreamHandler',
                'formatter': 'verbose',
            },
            # 主日志（全量）—— 与 console 并存，console 的行为与格式不变
            'file': {
                'class': 'logging.handlers.RotatingFileHandler',
                'filename': str(log_dir / 'app.log'),
                'maxBytes': 10 * 1024 * 1024,
                'backupCount': 5,
                'encoding': 'utf-8',
                # 延迟开文件：runserver 的 autoreload 父进程也会加载 settings，
                # 延迟到真正写日志时才占句柄，避免 Windows 上父子进程抢同一文件
                'delay': True,
                'formatter': 'verbose',
            },
            # 异常信号档：只收 WARNING 以上 —— 三层静默降级（模糊推理失败 ⇒ 经验推理兜底）
            # 混在全量 INFO 里看不见，单独一档后「哪些请求发生过降级」一眼可见。
            # 档内也会收录非降级的告警（如规则缺门控条件），属同类需关注的信号
            # 【注意】level 必须设在 **handler** 上：logger 的 level 只管「记录能否进入
            #    handler 链」，handler 自己的 level 才管「这条记录写不写进文件」
            'degradation': {
                'class': 'logging.handlers.RotatingFileHandler',
                'filename': str(log_dir / 'degradation.log'),
                'maxBytes': 5 * 1024 * 1024,
                'backupCount': 5,
                'encoding': 'utf-8',
                'delay': True,
                'level': 'WARNING',
                'formatter': 'verbose',
            },
        },
        'root': {
            'handlers': ['console', 'file'],
            'level': 'INFO',
        },
        'loggers': {
            # 降级相关的两个 logger 额外挂降级专档。
            # propagate=True ⇒ 仍会冒泡到 root（console + app.log）；
            # 自身 handler 只收 WARNING 以上 ⇒ 不重复、也不改变控制台输出
            'process.algorithms.fuzzy': {
                'handlers': ['degradation'],
                'level': 'INFO',
                'propagate': True,
            },
            'process.services.parameter_optimize': {
                'handlers': ['degradation'],
                'level': 'INFO',
                'propagate': True,
            },
        },
    }
