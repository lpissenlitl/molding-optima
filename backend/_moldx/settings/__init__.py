"""Django 配置包：按运行环境载入 base / dev / prod 三层。

【为什么要分层】
原来只有一份 `_moldx/settings.py`，**同时**充当开发配置与生产配置 ⇒
DEBUG=True、硬编码 SECRET_KEY、库密码这些「开发方便但生产危险」的值被一起带上了生产。
拆成三层后：**同一份代码，三套值** —— 切环境不再改仓库里的文件，只改注入的值。

【怎么选环境】
环境变量 ``DJANGO_ENV``：
  - 缺省 / development / dev / local → dev
  - production / prod                   → prod
  - 其他值 → **直接报错**（拼错环境名不该默默跑成开发模式）

【模块路径不变】
仍然是 ``_moldx.settings``（现在是包）⇒ 现有的 20+ 个 pytest 脚本与
manage.py / wsgi.py / asgi.py 里的 ``DJANGO_SETTINGS_MODULE`` **一行都不用改**。
"""
import os

from django.core.exceptions import ImproperlyConfigured

#: 运行环境标识（未设置 ⇒ 开发环境）
ENV = os.environ.get('DJANGO_ENV', 'development').strip().lower()

if ENV in ('development', 'dev', 'local'):
    from .dev import *  # noqa: F401,F403
elif ENV in ('production', 'prod'):
    from .prod import *  # noqa: F401,F403
else:
    raise ImproperlyConfigured(
        f"DJANGO_ENV 取值非法：{ENV!r}。可选值：development / production。"
    )
