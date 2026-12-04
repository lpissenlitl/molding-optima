r"""经验提示表的方向契约 —— 与**业内标准**逐项对齐。

背景：
- ``EMPIRICAL_HINTS`` 给的是**无条件方向**（increase = 建议调高该参数）；
  方向错了 ⇒ 兜底引擎（fuzzy / llm 都无产出时才启用）把参数往**反方向**推；
- 方向必须对照**业内标准**核过 —— 模糊规则库只是旁证（它也是人工整理的，
  可能有错），两者不一致时**以业内标准为准**；
- 【注意】业内结论**不能一刀切**：同一种「规则库单侧」的形态，
  不同缺陷的业内结论可能相反 —— 正是本用例集要钉住的东西。

业内依据（本测试只覆盖有争议的**熔温轴**）：
- **气纹 / 银纹**（splay marks）：熔体过热会降解产气 ⇒ 熔温要**降**
  （业内对策：干燥原料 + 降低注射速度 + 加大排气 + 降低熔体温度）；
  与规则库 ``GASVEINS_* AND BT_high ⇒ BT_reduce`` **同向**。
- **水波纹 / 流痕**（flow marks）：熔体温度过低、模温过低、注射速度过低
  ⇒ 熔温要**升**（业内对策：提高熔体/模具温度、提高注射速度与压力、
  增加背压、加大排气）；
  ⇒ 此时规则库那条 ``BT_high ⇒ BT_reduce`` 与业内**相反**，
  是**待确认项**（教材 03 已记「水波纹：书中无对应章，需另找资料」）。

覆盖：
1. 经验表的熔温方向 == 业内标准期望（逐缺陷）；
2. 经验表**内部不自相矛盾**（同一参数不能同时出现在 increase / decrease）；
3. 业内与规则库**同向**的项（GASVEINS 熔温）⇒ 经验表必须与规则库镜像一致；
4. 业内与规则库**反向**的项（WATERRIPPLE 熔温）⇒ 矛盾**钉在测试里**，
   规则库侧一旦改成与业内一致，本测试即红 ⇒ 提醒把「待确认」改成「已解决」。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_empirical_hints_direction.py -q
"""
import io
import json
import os
import re
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

from process.algorithms.empirical.hints import EMPIRICAL_HINTS  # noqa: E402

_BACKEND = str(Path(__file__).resolve().parents[2])

#: 规则库镜像（仓库内静态文件 ⇒ 离线可跑，不连 DB）
RULES_MIRROR = os.path.join(
    _BACKEND, "process", "algorithms", "fuzzy", "library", "files",
    "data", "rules", "base.json",
)

NUM_CON = re.compile(r"^(?P<param>[A-Z0-9]+)_(?P<act>add|reduce)_[0-9.]+$")

#: 业务字段名 → 规则库参数码（抄自 hints.py 的命名契约表）
FIELD_TO_CODE = {
    "inj_pres_1": "IP0",
    "inj_spd_1": "IV0",
    "inj_t": "IT",
    "hold_pres_1": "PP0",
    "hold_spd_1": "PV0",
    "hold_t_1": "PT0",
    "cool_t": "CT",
    "brl_temp_1": "BT",
    "brl_temp_2": "BT",
    "brl_temp_3": "BT",
    "vps_pos": "VPTL",
}

#: 业内标准期望的熔温方向（只覆盖有争议的熔温轴）
INDUSTRY_MELT_DIRECTION = {
    "GASVEINS": "decrease",
    "WATERRIPPLE": "increase",
}

#: 熔温字段名（brl_temp_* 都归到整体料筒温度 BT）
MELT_FIELDS = ("brl_temp_1", "brl_temp_2", "brl_temp_3")


def _rule_library_directions():
    """(缺陷, 参数码) → {'add': n, 'reduce': n}（读规则库镜像）。"""
    with io.open(RULES_MIRROR, encoding="utf-8") as fp:
        payload = json.load(fp)
    index = {}
    for row in payload.get("rules") or []:
        text = row.get("rule_description") or ""
        if " THEN " not in text.upper():
            continue
        head, _, conclusion = text.partition(" THEN ")
        matched = NUM_CON.match(conclusion.strip())
        if not matched:
            continue
        key = (row.get("defect_code"), matched.group("param"))
        bucket = index.setdefault(key, {"add": 0, "reduce": 0})
        bucket[matched.group("act")] += 1
    return index


def _melt_sides(defect):
    """该缺陷在经验表里，熔温字段分别出现在哪个方向。"""
    hint = EMPIRICAL_HINTS.get(defect) or {}
    sides = set()
    for field in MELT_FIELDS:
        for side in ("increase", "decrease"):
            if field in (hint.get(side) or []):
                sides.add(side)
    return sides


# --- 业内标准契约 ---------------------------------------------------------


def test_melt_direction_matches_industry_standard():
    """熔温方向 == 业内标准期望（逐缺陷）。

    这是本文件的主契约：经验表的方向一旦被改回与业内相反，这里立刻红。
    """
    for defect, expected in INDUSTRY_MELT_DIRECTION.items():
        sides = _melt_sides(defect)
        assert sides == {expected}, (
            '%s 的熔温方向应为 %s（业内标准），实际 %s'
            % (defect, expected, sorted(sides) or '无')
        )


def test_hint_table_has_no_self_contradiction():
    """经验表内部不自相矛盾：同一参数不能同时出现在 increase 与 decrease。"""
    for defect, hint in EMPIRICAL_HINTS.items():
        both = set(hint.get('increase') or []) & set(hint.get('decrease') or [])
        assert not both, '%s 同时把 %s 列为升与降' % (defect, sorted(both))


# --- 与规则库镜像互证 -----------------------------------------------------


def test_gasveins_melt_direction_agrees_with_rule_library():
    """业内与规则库**同向**的项 ⇒ 经验表必须与规则库镜像一致。

    气纹（银纹）：业内标准与规则库 ``BT_high ⇒ BT_reduce`` 同指「降熔温」
    ⇒ 两处产物不许打架。
    """
    entry = _rule_library_directions().get(('GASVEINS', 'BT'), {})

    assert entry.get('reduce'), '规则库镜像里 GASVEINS 缺 BT 的 reduce 侧'
    assert not entry.get('add'), (
        '规则库 GASVEINS 已补上 BT 的 add 侧 ⇒ 双向纠正型，'
        '熔温方向的判据要重新确认'
    )
    assert _melt_sides('GASVEINS') == {'decrease'}


def test_water_ripple_rule_library_conflict_is_still_open():
    """水波纹的规则库方向与业内**相反** ⇒ 这是**已知待确认项**（尚未解决）。

    规则库 ``WATERRIPPLE_* AND BT_high ⇒ BT_reduce`` 说「水波纹且熔温高 ⇒ 降熔温」，
    而业内标准说水波纹/流痕的成因是**熔体温度过低** ⇒ 应升熔温。

    【本测试的意图】把这个矛盾**钉在测试里**：
    - 现在矛盾存在 ⇒ 通过（提醒它还没解决）；
    - 哪天规则库改成与业内一致 ⇒ 本测试红 ⇒ 把「待确认」改成「已解决」。
    """
    entry = _rule_library_directions().get(('WATERRIPPLE', 'BT'), {})

    assert entry.get('reduce'), (
        '规则库镜像里 WATERRIPPLE 缺 BT 的 reduce 侧 —— 规则库结构变了，请复核本测试'
    )
    assert not entry.get('add'), (
        '规则库 WATERRIPPLE 已补上 BT 的 add 侧 ⇒ 与业内标准一致了，'
        '请把本待确认项改成「已解决」并复核经验表方向'
    )
    assert _melt_sides('WATERRIPPLE') == {'increase'}
