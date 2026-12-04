"""保压开关（``process_set.with_holding``）的 **API 边界** 契约护栏。

钉的是「请求体里的 ``with_holding`` 能不能活着走到算法层」——
中间隔着两道清洗：

1. **pydantic 清洗**（``validate_parameters`` ⇒ ``model_dump(exclude_none=True, by_alias=True)``）；
2. **算法层兜底**（``ProcessSetDefaults.fill_defaults`` ⇒ 缺键补业务默认值 ``False``）。

**为什么必须单独钉**：``BaseSchema`` 配的是 ``extra="ignore"`` ⇒
**未在 ``ProcessSetSchema`` 登记的键会被静默丢弃** —— 前端传了不报错、
也不生效（静默失效，最难查）。本文件把「登记 ⇒ 存活」这条链钉死。

不查 DB、不调真实算法（保压时间推导本身由 ``verify_hold_time_smoke.py`` 覆盖）。

运行：
  cd backend
  ..\\.venv\\Scripts\\python.exe -m pytest tests/pytest/test_holding_switch_api.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

from process.algorithms.expert.process_set import ProcessSetDefaults  # noqa: E402
from process.schemas.initialization import ProcessSetSchema  # noqa: E402


def _cleaned(**kwargs) -> dict:
    """复刻 ``validate_parameters`` 的请求体清洗口径。

    【注意】装饰器里是 ``validated.model_dump(exclude_none=True, by_alias=True)``
    —— 与 schema 的默认值 / 别名行为绑定，测试必须用同一口径。
    """
    return ProcessSetSchema(**kwargs).model_dump(exclude_none=True, by_alias=True)


def _to_algorithm_layer(cleaned: dict) -> dict:
    """复刻 service → 算法层：``fill_defaults`` 兜底后的 process_set。

    【注意】``fill_defaults`` 会**就地修改**传入的 dict ⇒ 这里先拷贝，避免污染入参。
    """
    layer = dict(cleaned)
    ProcessSetDefaults.fill_defaults(layer)
    return layer


# ---- 开关能被请求体带进来 ----

def test_with_holding_true_survives_request_cleaning():
    """显式传 True ⇒ 清洗后仍是 True ⇒ 算法层拿到 True。"""
    cleaned = _cleaned(with_holding=True)
    assert cleaned["with_holding"] is True
    assert _to_algorithm_layer(cleaned)["with_holding"] is True


def test_with_holding_false_survives_request_cleaning():
    """显式传 False ⇒ 清洗后仍是 False（**不被 exclude_none 剔除**）。

    【注意】``False`` 不是 ``None`` ⇒ 不会被 ``exclude_none`` 剔除。
    """
    cleaned = _cleaned(with_holding=False)
    assert cleaned["with_holding"] is False
    assert _to_algorithm_layer(cleaned)["with_holding"] is False


def test_with_holding_absent_defaults_to_false():
    """不传 ⇒ 缺省不带保压 ⇒ 算法层拿到 False。

    【注意】即便该键被 ``exclude_none`` 剔除，``fill_defaults`` 也会兜底成 False
    ⇒ 「不传 = 不带保压」这条业务口径在两层都有保障。
    """
    layer = _to_algorithm_layer(_cleaned())
    assert layer["with_holding"] is False


def test_with_holding_none_falls_back_to_false():
    """显式传 ``null`` ⇒ 被剔除 ⇒ 算法层兜底 False（不报错）。"""
    layer = _to_algorithm_layer(_cleaned(with_holding=None))
    assert layer["with_holding"] is False


# ---- 未登记的键会被静默丢弃（登记动作的必要性锚点）----

def test_unregistered_key_is_silently_dropped():
    """``extra="ignore"`` ⇒ 未登记的键被**静默丢弃**（不报错）。

    【注意】这条是「保压开关必须登记在 ``ProcessSetSchema`` 里」的**证据**：
    漏登记时前端传 ``with_holding`` 不会报错、也不会生效。
    """
    cleaned = _cleaned(with_holding_typo=1)
    assert "with_holding_typo" not in cleaned
