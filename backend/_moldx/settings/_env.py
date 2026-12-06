"""环境变量读取辅助：配置层唯一的「外部值入口」。

【为什么自己写，而不用 django-environ / python-dotenv】
1. 生产**不需要**读 .env 文件 —— .env 是开发便利，生产值由 systemd / docker / 平台 Secret 注入。
   本模块对 .env 的支持**只在 dev.py 里启用一次**，prod 路径永远不碰文件。
2. 少一个运行时依赖就少一个供应链面（本项目对依赖引入较敏感）。
3. 需要的行为很简单（必填校验 + 布尔/列表转换），自己实现可控且可测。

【三条纪律】
- **必填项用 require()**：缺失即 ImproperlyConfigured ⇒ 启动就崩，绝不静默兜底。
- **可选项用 optional()**：默认值必须无害（不能是 ``*``、不能是 ``True``）。
- **.env 只在开发期读**，且**不覆盖**已存在的真实环境变量（真实环境变量优先级更高）。
"""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def require(key, hint=''):
    """取必填环境变量；缺失或空串即抛错（fail fast）。

    【为什么不用 os.environ[key】直接抛 KeyError】
    KeyError 的报错是 ``'SECRET_KEY'``，运维看不懂哪个变量、该去哪儿配。
    这里给出「变量名 + 用途 + 注入方式」三要素。
    """
    value = os.environ.get(key)
    if value is None or value.strip() == '':
        raise ImproperlyConfigured(
            f"缺少必需的环境变量 {key}。"
            + (f'（{hint}）' if hint else '')
            + ' 请在启动进程前注入（systemd EnvironmentFile / docker --env-file / 平台 Secret）。'
        )
    return value.strip()


def optional(key, default=None):
    """取可选环境变量；未设置或为空串时返回默认值。"""
    value = os.environ.get(key)
    if value is None or value.strip() == '':
        return default
    return value.strip()


def as_bool(value, default=False):
    """布尔解析：接受 true/1/yes/on 与 false/0/no/off（大小写不敏感）。"""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ('true', '1', 'yes', 'on'):
        return True
    if text in ('false', '0', 'no', 'off'):
        return False
    raise ImproperlyConfigured(f"环境变量取值无法解析为布尔：{value!r}")


def as_int(value, default=0):
    """整数解析；非法值报出「哪个变量」而不是裸的 ValueError。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ImproperlyConfigured(f"环境变量取值无法解析为整数：{value!r}") from None


def as_list(value, default=None):
    """逗号分隔字符串 → 列表（去空白、去空项）。"""
    if value is None:
        return list(default or [])
    if isinstance(value, (list, tuple)):
        return [item for item in value]
    items = [part.strip() for part in str(value).split(',')]
    return [item for item in items if item]


def load_dotenv(path, override=False):
    """极简 .env 读取 —— **仅开发期使用**。

    支持 ``KEY=VALUE``、``export KEY=VALUE``、``#`` 注释行、单/双引号包裹值。
    ⚠ **默认不覆盖**已存在的真实环境变量：真实环境变量优先级更高。
    ⚠ 值里的 ``#`` 不当作注释（与 python-dotenv 的行为一致）。

    Returns:
        bool: 是否读到了文件
    """
    env_path = Path(path)
    if not env_path.is_file():
        return False
    for raw_line in env_path.read_text(encoding='utf-8').splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('export '):
            line = line[len('export '):].strip()
        if '=' not in line:
            continue
        key, _, value = line.partition('=')
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if not key:
            continue
        if override or key not in os.environ:
            os.environ[key] = value
    return True
