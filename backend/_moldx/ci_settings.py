"""隔离库配置 —— 只覆盖「连接参数」，其余全部继承 `_moldx.settings`。

**为什么单独一个模块（而不是直接改 settings.py）**：
- 生产配置外置（密钥 / 库凭据走环境变量、DEBUG 分环境）是安全基线改造，
  不在「闸门」这一批里 —— 两件事分开做，避免互相踩；
- 需要的是「一台干净机器 + 一个空库 + 可播种」，与本地开发库**结构一致、
  连接参数不同** ⇒ 单独一个覆盖层最省事；
- 本模块**默认不生效**，只有显式 `DJANGO_SETTINGS_MODULE=_moldx.ci_settings`
  时才被加载 ⇒ **不影响本地开发与生产**。

【注意】**当前无自动引用方**：原远端 CI 已按决策移除（见 `tests/run_gates.py`
  说明）。可手工用它连隔离库跑 `manage.py` 与护栏脚本；闸门的 pytest 步
  **刻意不设**该变量 ⇒ 用例仍连开发库。保留它的另一个理由：它是
  「独立配置模块 + 只覆盖差异项」的**可运行样例**，安全基线改造会复用这一套路。

**环境变量**（除 `CI_DB_PASSWORD` 外均有默认值，缺失时回落到本地开发库）：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `CI_DB_HOST` | `127.0.0.1` | MySQL 主机 |
| `CI_DB_PORT` | `3306` | MySQL 端口 |
| `CI_DB_NAME` | `molding_optima` | 库名（隔离库，播种后供护栏跑） |
| `CI_DB_USER` | `root` | 账号 |
| `CI_DB_PASSWORD` | **无默认，必填** | 密码 —— 缺失即报错，**代码里不留明文默认值** |
| `CI_STORE_PATH` | 系统临时目录下的 `molding_optima_ci` | 文件存储根目录 |

**为什么密码不给默认值**：明文密码一旦进版本库就是**已泄露**（git 历史不可撤回），
与「生产配置外置」是同一条纪律。密码必须经环境变量注入（`CI_DB_PASSWORD`）；
本地若要手动跑本模块，也必须显式设这个变量。

**为什么必须覆盖 `STORE_PATH`**：主 settings 里它是 `/data/molding_optima`（Linux 容器约定），
而 filecenter 的落盘路径会 `os.makedirs(...)` ⇒ 在无 `/data` 写权限的机器上会报错。
"""
import os
import tempfile

from .settings import *  # noqa: F401,F403


# 库密码必须经环境变量注入 —— 缺失即报错，不在代码里留明文默认值
_ci_db_password = os.environ.get("CI_DB_PASSWORD")
if not _ci_db_password:
    raise RuntimeError(
        "CI_DB_PASSWORD 未设置：隔离库密码必须经环境变量注入；"
        "本模块不接受明文默认值。"
    )

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "HOST": os.environ.get("CI_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("CI_DB_PORT", "3306"),
        "NAME": os.environ.get("CI_DB_NAME", "molding_optima"),
        "USER": os.environ.get("CI_DB_USER", "root"),
        "PASSWORD": _ci_db_password,
        "OPTIONS": {
            "charset": "utf8mb4",
        },
    }
}

# 文件存储根目录 —— 指向可写目录，避免落到只读的系统路径上
STORE_PATH = os.environ.get(
    "CI_STORE_PATH",
    os.path.join(tempfile.gettempdir(), "molding_optima_ci"),
)
