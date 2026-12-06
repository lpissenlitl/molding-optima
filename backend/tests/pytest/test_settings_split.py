"""配置分层（base / dev / prod）的回归测试。

【为什么锁这些行为】
配置层是**所有请求的入口**：一旦被改坏（密钥回落、DEBUG 意外打开、域名白名单丢失），
后果是全局性的，且往往要到部署之后才暴露 ⇒ 用测试把「fail fast」和「按环境取值」钉死。

【测什么】
1. prod 层缺任一必填变量 ⇒ ImproperlyConfigured（**绝不静默兜底**）
2. prod 层变量齐备 ⇒ DEBUG=False / 白名单生效 / 租户密钥独立于 SECRET_KEY
3. dev 层 ⇒ 宽松默认值（DEBUG=True、ALLOWED_HOSTS=['*']、CORS 放开但不带凭证）
4. _env 辅助 ⇒ 布尔 / 列表 / 整数解析；.env 读取不覆盖真实环境变量
"""
import importlib
import os
import sys

import pytest
from django.core.exceptions import ImproperlyConfigured

from _moldx.settings import _env

#: prod 层读取的**必填**变量（缺任意一个都应启动失败）
PROD_REQUIRED_KEYS = (
    'SECRET_KEY',
    'TENANT_TOKEN_SECRET',
    'ALLOWED_HOSTS',
    'DB_HOST',
    'DB_NAME',
    'DB_USER',
    'DB_PASSWORD',
)

#: prod 层读取的**可选**变量（测试里统一清掉，避免宿主机残留干扰）
PROD_OPTIONAL_KEYS = (
    'DB_PORT',
    'STORE_PATH',
    'LOG_DIR',
    'CORS_ALLOWED_ORIGINS',
    'CSRF_TRUSTED_ORIGINS',
    'SECURE_SSL_REDIRECT',
    'SECURE_HSTS_SECONDS',
    'SECURE_HSTS_INCLUDE_SUBDOMAINS',
    'SECURE_HSTS_PRELOAD',
)

#: 一组只用于测试的假值
FAKE_PROD_ENV = {
    'SECRET_KEY': 'sk-for-test-only-0123456789',
    'TENANT_TOKEN_SECRET': 'tt-for-test-only-9876543210',
    'ALLOWED_HOSTS': 'a.example.com,b.example.com',
    'DB_HOST': '127.0.0.1',
    'DB_NAME': 'molding_optima',
    'DB_USER': 'root',
    'DB_PASSWORD': 'test-only',
}


def _reload(module_name):
    """重新加载配置模块（环境变量由 monkeypatch 负责隔离与还原）。"""
    if module_name in sys.modules:
        return importlib.reload(sys.modules[module_name])
    return importlib.import_module(module_name)


@pytest.fixture
def clean_prod_env(monkeypatch):
    """清掉 prod 层会读到的全部环境变量，避免宿主机残留影响断言。"""
    for key in PROD_REQUIRED_KEYS + PROD_OPTIONAL_KEYS:
        monkeypatch.delenv(key, raising=False)


@pytest.mark.parametrize('missing_key', PROD_REQUIRED_KEYS)
def test_prod_fails_fast_when_required_var_missing(clean_prod_env, monkeypatch, tmp_path, missing_key):
    """prod 层：任一必填变量缺失 ⇒ 启动即崩，错误信息点名是哪个变量。"""
    for key, value in FAKE_PROD_ENV.items():
        if key != missing_key:
            monkeypatch.setenv(key, value)
    # LOG_DIR 指向临时目录，避免测试去写 /var/log
    monkeypatch.setenv('LOG_DIR', str(tmp_path))

    with pytest.raises(ImproperlyConfigured) as exc:
        _reload('_moldx.settings.prod')

    assert missing_key in str(exc.value)


def test_tenant_token_secret_never_falls_back(clean_prod_env, monkeypatch, tmp_path):
    """⚠ 回归锁：租户 token 密钥**不得**回落 SECRET_KEY。

    回落即等价于租户隔离失效 —— 该 token 是 filecenter 文件下载 / 预览的凭证。
    """
    for key, value in FAKE_PROD_ENV.items():
        if key != 'TENANT_TOKEN_SECRET':
            monkeypatch.setenv(key, value)
    monkeypatch.setenv('LOG_DIR', str(tmp_path))

    with pytest.raises(ImproperlyConfigured) as exc:
        _reload('_moldx.settings.prod')

    assert 'TENANT_TOKEN_SECRET' in str(exc.value)


def test_prod_values_when_all_vars_present(clean_prod_env, monkeypatch, tmp_path):
    """prod 层：变量齐备 ⇒ 拿到的是收紧后的生产值。"""
    for key, value in FAKE_PROD_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv('LOG_DIR', str(tmp_path))

    prod = _reload('_moldx.settings.prod')

    assert prod.DEBUG is False
    assert prod.ALLOWED_HOSTS == ['a.example.com', 'b.example.com']
    assert prod.TENANT_TOKEN_SECRET != prod.SECRET_KEY
    # 跨域默认不放行任何来源，且**不允许带凭证**（django-cors-headers 禁止二者同时为真）
    assert prod.CORS_ALLOWED_ORIGINS == []
    assert prod.CORS_ALLOW_ALL_ORIGINS is False
    assert prod.CORS_ALLOW_CREDENTIALS is False
    assert prod.DATABASES['default']['PASSWORD'] == 'test-only'


def test_dev_defaults_are_relaxed():
    """dev 层：宽松值只存在于开发层（生产层不会继承）。"""
    dev = _reload('_moldx.settings.dev')

    assert dev.DEBUG is True
    assert dev.ALLOWED_HOSTS == ['*']
    assert dev.CORS_ALLOW_ALL_ORIGINS is True
    assert dev.CORS_ALLOW_CREDENTIALS is False


def test_env_helpers():
    """_env 辅助函数的类型转换与边界。"""
    assert _env.as_bool('true') is True
    assert _env.as_bool('FALSE') is False
    assert _env.as_bool('1') is True
    assert _env.as_bool(None, default=True) is True
    with pytest.raises(ImproperlyConfigured):
        _env.as_bool('maybe')

    assert _env.as_list(' a , b ,, c ') == ['a', 'b', 'c']
    assert _env.as_list(None, default=['x']) == ['x']

    assert _env.as_int('42') == 42
    assert _env.as_int('') == 0
    with pytest.raises(ImproperlyConfigured):
        _env.as_int('abc')


def test_require_names_the_missing_variable(monkeypatch):
    """必填项缺失时，报错要能让人一眼看出「缺哪个、去哪儿配」。"""
    monkeypatch.delenv('SOME_MISSING_VAR', raising=False)

    with pytest.raises(ImproperlyConfigured) as exc:
        _env.require('SOME_MISSING_VAR', '测试用途')

    assert 'SOME_MISSING_VAR' in str(exc.value)


def test_load_dotenv_does_not_override_real_env(tmp_path, monkeypatch):
    """.env 只做兜底：真实环境变量优先级更高。"""
    env_file = tmp_path / '.env'
    env_file.write_text('# 注释行\nFOO="bar"\nexport BAZ=qux\n', encoding='utf-8')
    monkeypatch.setenv('FOO', 'from-real-env')

    assert _env.load_dotenv(env_file) is True
    assert os.environ['FOO'] == 'from-real-env'
    assert os.environ['BAZ'] == 'qux'
