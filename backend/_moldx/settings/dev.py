"""dev 层：开发环境配置（本地能跑起来优先）。

【这一层的定位】唯一允许「宽松」和「兜底」的地方：
- DEBUG=True、ALLOWED_HOSTS=['*']、库密码有默认值
- 唯一会读 ``.env`` 文件的地方（生产路径永远不碰文件）

【开发便利不牺牲生产安全】宽松值全部**只存在于这一层**，
prod.py 走的是同一批配置项的另一套取值，两边互不影响。
"""
import platform
from pathlib import Path

from .base import *  # noqa: F401,F403
from .base import build_logging
from ._env import load_dotenv, optional

# 开发期读取 .env（若存在）
# ⚠ **真实环境变量优先级更高**，不会被 .env 覆盖 ⇒ 临时 `set` 一个变量就能临时改配置
load_dotenv(BASE_DIR / '.env')

DEBUG = True

# 开发期允许任意 Host（生产走 prod.py 的域名白名单）
ALLOWED_HOSTS = ['*']

# 数据库：本地默认值，可被 .env / 环境变量覆盖
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'HOST': optional('DB_HOST', '127.0.0.1'),
        'PORT': optional('DB_PORT', '3306'),
        'NAME': optional('DB_NAME', 'molding_optima'),
        'USER': optional('DB_USER', 'root'),
        'PASSWORD': optional('DB_PASSWORD', '123456'),
        'OPTIONS': {
            'charset': 'utf8mb4',
        },
    }
}

# 存储路径：沿用原有按操作系统判断的逻辑
system = platform.system()
if system == "Darwin":
    STORE_PATH = Path.home() / "molding_optima"
else:
    STORE_PATH = "/data/molding_optima"

# CORS：开发期放开跨域（前端 dev server 9527 → 后端 8200）
CORS_ALLOW_ALL_ORIGINS = True
# ⚠ django-cors-headers **明确禁止**「全开 + 允许凭证」同时为真（会抛 ImproperlyConfigured）
CORS_ALLOW_CREDENTIALS = False

# 日志目录：沿用 backend/logs
LOG_DIR = BASE_DIR / 'logs'
LOGGING = build_logging(LOG_DIR)
