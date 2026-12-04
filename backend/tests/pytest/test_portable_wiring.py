# -*- coding: utf-8 -*-
r"""**可移植规则接线**（装配层展开）的护栏。

可移植规则解决的是「缺陷只反馈到第 1 段」：规则库里第 2 段以后几乎
没有经验（有的段甚至一条都没有）⇒ 判定必然落到第 1 段。

可移植规则把「只覆盖某一段的经验」表达成「一组段位的经验」，按本轮
段配置铺开后落到该组的每一个启用段位上。

覆盖：
1. 装配层展开**零 ORM**（可移植规则要能被文件来源复用）；
2. 铺开**服从本轮段配置**（不传段配置 ⇒ 一条都不铺）；
3. 铺开的段位**不越界**（只铺本轮启用且有取值的段）；
4. 展开产物与库规则**同构** ⇒ 同名规则不重复计票；
5. **段号翻译**在算法层（业务组名 → 规则库侧段号，偏移只一处口径）；
6. **回退开关**有效（指定库编码 ⇒ 不选可移植规则库）；
7. 可移植规则库**不写进库清单**（清单是导出产物，会被下次导出覆盖）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_portable_wiring.py -q
"""
import json
import os
from pathlib import Path

from process.algorithms.fuzzy.engine import _resolve_segment_stages
from process.algorithms.fuzzy.library.assembly import RuleAssembler
from process.algorithms.fuzzy.library.contracts import RuleQueryContext
from process.algorithms.fuzzy.library.portable import expand
from process.algorithms.fuzzy.library.files.repository import FileResourceRepository

_BACKEND = str(Path(__file__).resolve().parents[2])
_DATA = os.path.join(
    _BACKEND, 'process', 'algorithms', 'fuzzy', 'library', 'files', 'data')
_LIBRARIES = os.path.join(_DATA, 'libraries.json')

#: 本轮段配置（规则库侧段号）：注射 3 段 / 保压 3 段 / 计量 2 段。
CURRENT_STAGES = {
    'IV': (0, 1, 2), 'IP': (0, 1, 2),
    'PP': (0, 1, 2), 'PV': (0, 1, 2), 'PT': (0, 1, 2),
    'MBP': (0, 1), 'MSR': (0, 1),
}

#: 「只覆盖段 0」型缺陷（可移植规则铺开会**新增**段位规则）。
SEGMENT_DEFECT = 'FLASH'


def _repo():
    return FileResourceRepository()


def _is_portable(rule):
    return (rule.source_ref or '').startswith('portable:')


def test_assembly_expansion_is_zero_orm():
    """装配层展开零 ORM —— 文件来源要能脱离数据库复用它。"""
    path = os.path.join(
        _BACKEND, 'process', 'algorithms', 'fuzzy', 'library', 'assembly.py')
    with open(path, encoding='utf-8') as handle:
        source = handle.read()
    assert 'django' not in source.lower()
    assert 'from process.models' not in source
    assert 'from process.services' not in source


def test_no_segment_stages_means_no_expansion():
    """不传段配置 ⇒ 可移植规则一条都不铺（回退到基线）。"""
    rules = _repo().get_rules(RuleQueryContext(defect_name=SEGMENT_DEFECT))
    assert rules
    assert not [r for r in rules if _is_portable(r)]


def test_portable_expansion_adds_segment_rules_without_losing_any():
    """铺开**新增**段位规则，且原有规则一条不少。"""
    repo = _repo()
    baseline = repo.get_rules(RuleQueryContext(defect_name=SEGMENT_DEFECT))
    wired = repo.get_rules(RuleQueryContext(
        defect_name=SEGMENT_DEFECT, segment_stages=CURRENT_STAGES))
    base_desc = {r.rule_description for r in baseline}
    wired_desc = {r.rule_description for r in wired}
    assert wired_desc > base_desc, '铺开后没有新增任何段位规则'
    assert base_desc <= wired_desc, '铺开后原有规则丢失'


def test_portable_expansion_fills_second_segment():
    """第 2 段从「一条经验都没有」变成有经验 —— 这就是本轮的核心目标。"""
    repo = _repo()
    baseline = repo.get_rules(RuleQueryContext(defect_name=SEGMENT_DEFECT))
    wired = repo.get_rules(RuleQueryContext(
        defect_name=SEGMENT_DEFECT, segment_stages=CURRENT_STAGES))

    def count(rules, token):
        return sum(1 for r in rules if 'AND %s' % token in r.rule_description)

    assert count(baseline, 'IV1') < count(wired, 'IV1')


def test_portable_expansion_respects_current_stages():
    """铺开的段位**不越界** —— 只铺本轮启用的段。"""
    allowed = set()
    for segments in CURRENT_STAGES.values():
        allowed.update(segments)
    wired = _repo().get_rules(RuleQueryContext(
        defect_name=SEGMENT_DEFECT, segment_stages=CURRENT_STAGES))
    for rule in wired:
        if not _is_portable(rule):
            continue
        for token in ('IV', 'IP', 'PP', 'PV', 'PT', 'MBP', 'MSR'):
            marker = 'AND %s' % token
            if marker not in rule.rule_description:
                continue
            suffix = rule.rule_description.split(marker)[1][:1]
            if not suffix.isdigit():
                continue
            assert int(suffix) in allowed, (
                '铺到了本轮未启用的段：%s' % rule.rule_description)


def test_expanded_rules_are_deduplicated():
    """展开规则与库规则**同构** ⇒ 同名规则不重复计票。"""
    wired = _repo().get_rules(RuleQueryContext(
        defect_name=SEGMENT_DEFECT, segment_stages=CURRENT_STAGES))
    descs = [r.rule_description for r in wired]
    assert len(descs) == len(set(descs)), '同一规则串被算了两遍'


def test_segment_stages_translate_to_rule_side():
    """段号翻译在算法层：业务组名 → 规则库侧段号（0-based）。"""
    stages = _resolve_segment_stages(
        {'inj_spd': 3, 'inj_pres': 2},
        {'IV0': 50, 'IV1': 55, 'IV2': 60, 'IP0': 90, 'IP1': 95},
    )
    assert stages == {'IV': (0, 1, 2), 'IP': (0, 1)}


def test_segment_stages_skip_segments_without_values():
    """本轮没有取值的段**不铺** —— 铺过去则前件无门控 ⇒ 恒触发。"""
    stages = _resolve_segment_stages(
        {'inj_spd': 3},
        {'IV0': 50, 'IV1': 55},
    )
    assert stages == {'IV': (0, 1)}


def test_portable_library_excluded_when_library_specified():
    """回退开关：显式指定库编码 ⇒ 不选可移植规则库。"""
    libs = _repo().select_libraries(RuleQueryContext(
        defect_name=SEGMENT_DEFECT, rule_library_code='base'))
    assert 'portable' not in [lib.library_code for lib in libs]


def test_portable_library_not_in_library_manifest():
    """可移植规则库**不写进库清单**（清单是导出产物，下次导出就覆盖掉）。"""
    with open(_LIBRARIES, encoding='utf-8') as handle:
        data = json.load(handle)
    codes = [item['library_code'] for item in data['libraries']]
    assert 'portable' not in codes


def test_expand_portable_rules_without_stages_yields_nothing():
    """段配置缺 ⇒ 展开产出为空（可移植规则库等价于不存在）。"""
    portable_rules = _repo().loader.load_portable_rules()
    assert portable_rules
    assert RuleAssembler.expand_portable_rules(portable_rules, None) == []


def test_expanded_rule_is_parseable():
    """展开出的规则串**可被内核解析** —— 与库规则同一套文法。"""
    from process.algorithms.fuzzy.fuzzy_core.parsing import parse_rule

    portable_rules = _repo().loader.load_portable_rules()
    records = RuleAssembler.expand_portable_rules(
        portable_rules, CURRENT_STAGES, defect_code=SEGMENT_DEFECT)
    assert records
    for record in records:
        parsed = parse_rule(record.rule_description)
        assert len(parsed['preconditions']) == 2
        assert len(parsed['solutions']) == 1
        assert record.source_ref.startswith('portable:')


def test_expand_respects_explicit_selector():
    """显式段位选择器：只铺到指定段，不按本轮段配置。"""
    from process.algorithms.fuzzy.library.portable import (
        PortableRule,
        SegmentSelector,
    )

    portable_rule = PortableRule(
        rule_id='R-test',
        defect_code='FLASH',
        defect_label='飞边',
        defect_level='low',
        param_token='IV',
        param_level='low',
        action='add',
        magnitude='2',
        segment_group='IV',
        selector=SegmentSelector(mode='explicit', segments=(1,)),
    )
    expanded = expand(portable_rule, CURRENT_STAGES)
    assert [r.segment for r in expanded] == [1]