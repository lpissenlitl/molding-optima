"""prod 层：生产环境配置（安全优先，**缺失即崩**）。

【这一层的纪律】
1. **敏感项一律必填**（SECRET_KEY / TENANT_TOKEN_SECRET / 库账号密码 / 域名白名单）——
   缺失就启动失败，**绝不**用默认值兜底。兜底意味着「服务起来了但没加密」，
   这比起不来危险得多。
2. **不读任何文件**：值全部来自进程环境（systemd EnvironmentFile / docker --env-file / 平台 Secret）。
3. **默认值必须无害**：DEBUG=False、CORS 不全开、HSTS 默认关闭（等确认走 HTTPS 再开）。

【与 dev 的关系】同一批配置项、两套取值 —— 代码不分叉，只有值分叉。
"""
from pathlib import Path

from .base import *  # noqa: F401,F403
from .base import build_logging
from ._env import require, optional, as_bool, as_int, as_list

# ==================== 硬性开关 ====================

DEBUG = False

# ==================== 密钥 ====================

# Django 签名密钥（session / CSRF / 密码重置令牌）
SECRET_KEY = require('SECRET_KEY', 'Django 签名密钥')

# 租户 Token 签名密钥 —— **必须独立于 SECRET_KEY**
# ⚠ utils/tenant_token_crypto.py 会回落 SECRET_KEY；回落即等价于租户隔离失效
#   （该 token 是 filecenter 文件下载 / 预览的凭证，签得出就等于能读别家租户的文件）
#   ⇒ 这里刻意不给任何默认值，缺了就崩。
TENANT_TOKEN_SECRET = require(
    'TENANT_TOKEN_SECRET',
    '租户文件下载 / 预览 token 的签名密钥（不得与 SECRET_KEY 相同）',
)

# ==================== 域名与跨域 ====================

# 生产域名白名单（多个用逗号分隔）—— 必填：漏配导致 Host 头注入 / 密码重置链接被劫持
ALLOWED_HOSTS = as_list(require('ALLOWED_HOSTS', '生产域名白名单，多个用逗号分隔'))

# 跨域：**默认不放行任何来源**（同源部署不需要跨域）
# ⚠ django-cors-headers 禁止「全开 + 允许凭证」同时为真 ⇒ 这里两个都是 False
CORS_ALLOWED_ORIGINS = as_list(optional('CORS_ALLOWED_ORIGINS', ''))
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOW_CREDENTIALS = False

CSRF_TRUSTED_ORIGINS = as_list(optional('CSRF_TRUSTED_ORIGINS', ''))

# ==================== 数据库 ====================

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'HOST': require('DB_HOST', '数据库地址'),
        'PORT': optional('DB_PORT', '3306'),
        'NAME': require('DB_NAME', '数据库名'),
        'USER': require('DB_USER', '数据库账号'),
        'PASSWORD': require('DB_PASSWORD', '数据库密码'),
        'OPTIONS': {
            'charset': 'utf8mb4',
        },
    }
}

# ==================== 存储 ====================

STORE_PATH = optional('STORE_PATH', '/data/molding_optima')

# ==================== 传输安全 ====================
# 下面几项默认「关闭」而不是「打开」—— 是否走 HTTPS 由部署形态决定，
# 贸然打开 SSL 重定向会让未配好证书的环境直接不可用。
SECURE_SSL_REDIRECT = as_bool(optional('SECURE_SSL_REDIRECT', 'false'))
SECURE_HSTS_SECONDS = as_int(optional('SECURE_HSTS_SECONDS', '0'))
SECURE_HSTS_INCLUDE_SUBDOMAINS = as_bool(optional('SECURE_HSTS_INCLUDE_SUBDOMAINS', 'false'))
SECURE_HSTS_PRELOAD = as_bool(optional('SECURE_HSTS_PRELOAD', 'false'))
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# ==================== 日志 ====================
# 生产默认写 /var/log（代码目录常常只读）⇒ 用环境变量 LOG_DIR 覆盖
LOG_DIR = Path(optional('LOG_DIR', '/var/log/molding-optima'))
LOGGING = build_logging(LOG_DIR)
