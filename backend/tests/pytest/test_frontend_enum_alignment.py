# -*- coding: utf-8 -*-
r"""前端下拉词表 ↔ 后端模型 choices 的一致性护栏。

【护的是什么】
前端下拉（``frontend/src/constants/polymer-const.ts`` 的 ``shapeOptions``）必须与后端
模型 ``Filler.shape`` 的 choices 逐项一致：code 集合相同、每个 code 的标签相同。

【为什么】
真相源是 ORM（模型 choices），前端只是它的投影。两边漂移的后果不对称：

- **少一项** ⇒ 前端下拉选不到该值（``allowCreate: false`` 也无法手填），但 Excel 的
  枚举字典取自模型 choices ⇒ 界面上做不到的事 Excel 能做；
- **标签漂移** ⇒ 用户照着界面上看到的词去填 Excel，会报「取值不在可选范围内」。

已发生过的真实漂移：``spherical`` 的标签前端写「颗粒状」、模型写「球形」；
``irregular``（不规则）前端整个缺失。本护栏就是为了不让它再漂回去。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_frontend_enum_alignment.py -q
"""
import os
import re
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

import pytest  # noqa: E402

from masterdata.models import Filler  # noqa: E402
from masterdata.services.excel import excel_base as base  # noqa: E402


# 项目根 = backend/tests/pytest/<本文件> → parents[3]
FRONTEND_CONST = (
    Path(__file__).resolve().parents[3]
    / "frontend" / "src" / "constants" / "polymer-const.ts"
)

# { value: "spherical", label: "球形" }
_OPTION_RE = re.compile(r'\{\s*value:\s*"([^"]+)"\s*,\s*label:\s*"([^"]+)"\s*\}')

pytestmark = pytest.mark.skipif(
    not FRONTEND_CONST.exists(),
    reason="前端源码不在本次部署范围内，跳过跨端词表一致性校验",
)


def _frontend_shape_options() -> list:
    """前端 ``shapeOptions`` → ``[(code, label), ...]``（按源码顺序）。"""
    text = FRONTEND_CONST.read_text(encoding="utf-8")
    block = re.search(r"export const shapeOptions\s*=\s*\[(.*?)\]", text, re.S)
    assert block, "polymer-const.ts 里找不到 shapeOptions 定义"
    return _OPTION_RE.findall(block.group(1))


def test_前端填充物形状下拉的选项集合与模型一致():
    """不多不少 —— 前端不能缺项（否则界面上选不到，Excel 却能选）。"""
    model_codes = {code for code, _ in base.model_choices(Filler, "shape")}
    frontend_codes = {code for code, _ in _frontend_shape_options()}
    assert frontend_codes == model_codes


def test_前端填充物形状下拉的标签与模型一致():
    """同一 code 的标签必须相同 —— 否则用户照界面填 Excel 会报「取值不在可选范围内」。"""
    model = dict(base.model_choices(Filler, "shape"))
    frontend = dict(_frontend_shape_options())
    assert frontend == model
