# -*- coding: utf-8 -*-
r"""**可移植规则**（``fuzzy/library/portable.py`` + ``data/portable/portable.json``）的护栏。

背景：基础库里的段级规则只覆盖组内的部分段位 ⇒ 第 2 段以后永远不可能被
判定为「偏」⇒ 缺陷反馈只落在第 1 段上。

可移植规则把「只覆盖某一段的规则」表达成「一组段位的规则」，
按本轮段配置铺开后，同一条经验能落到该组的每一个启用段位上。

【注意】**可移植规则是兜底规则集，与基础库并列、互相独立**：正常链路是
「素材（未绑段位）→ 铺开 → 基础库里的段级规则」，可移植规则站在素材侧；
两者分别整理 —— 基础库改了不要求它跟着改，它也不是从基础库派生出来的
（没有「从基础库同步过来」的管道；产物是人工维护的素材清单）。

覆盖：
1. ``portable.py`` **零 ORM**（不被 Django 拖住，才能被文件来源复用）；
2. 可移植规则**逐字重建自己**（规则自身的自洽性，不依赖外部基准）；
3. 铺开**服从本轮段配置**（不铺到本轮没有取值的段上）；
4. 规则**不写死段号**（段位选择器默认按本轮段配置）；
5. 产物**只含运行时认的字段**（不带说明文 / 溯源 id / 展开副本）；
6. 库描述**不暴露文件系统路径**（描述是落库字段、跨租户可见）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/test_portable_rules.py -q
"""
import json
import os
import re

from process.algorithms.fuzzy.library.portable import (
    PortableRule,
    build_portable_library_description,
    expand,
)

LIBRARY_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'process', 'algorithms', 'fuzzy', 'library', 'files', 'data')
PORTABLE_PATH = os.path.join(LIBRARY_DIR, 'portable', 'portable.json')

#: 本轮段配置（规则库侧段号）：注射 3 段 / 保压 3 段 / 计量 2 段。
CURRENT_STAGES = {
    'IV': (0, 1, 2),
    'IP': (0, 1, 2),
    'PP': (0, 1, 2),
    'PV': (0, 1, 2),
    'PT': (0, 1, 2),
    'MBP': (0, 1),
    'MSR': (0, 1),
}


def _load(path):
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def _rules():
    """产物 → 可移植规则（走真实入口 ``PortableRule.from_dict``）。"""
    return [PortableRule.from_dict(item)
            for item in _load(PORTABLE_PATH)['rules']]


def test_portable_module_is_zero_orm():
    """可移植规则模块零 ORM —— 文件来源要能脱离数据库复用它。"""
    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'process', 'algorithms', 'fuzzy', 'library', 'portable.py')
    with open(path, encoding='utf-8') as handle:
        source = handle.read()
    assert 'django' not in source.lower()
    assert 'process.models' not in source
    assert 'from process.services' not in source


def test_library_description_exposes_no_filesystem_path():
    """库描述不暴露文件系统路径 —— 描述是落库字段、跨租户可见。

    【注意】曾把产物文件的**本机绝对路径**拼进描述 ⇒ 开发机的目录结构
      直接暴露在界面上，且同一份代码在不同环境产生不同描述。
    """
    description = build_portable_library_description(357)
    assert not re.search(r'[A-Za-z]:[\\/]', description), description
    assert '\\' not in description, description
    assert '.json' not in description, description
    assert '357 条' in description


def test_import_command_builds_description_from_shared_function():
    """导入命令用共享函数生成描述 —— 不自己另拼一份（含路径）。"""
    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'bootstrap', 'management', 'commands', 'init_portable_rules.py')
    with open(path, encoding='utf-8') as handle:
        source = handle.read()
    assert 'build_portable_library_description(' in source
    assert "'数据源：" not in source


def test_rules_rebuild_themselves():
    """每条可移植规则能逐字重建**自己** —— 规则自身的自洽性。

    【注意】**不依赖任何外部基准**：可移植规则是独立规则集，它自己的
      「未绑段位形态」与「铺到某个段号后的形态」必须严格对应（只改参数
      token，不动其余）⇒ 这条护栏守的是**规则本身**，与素材的来历无关。
    """
    for rule in _rules():
        if not rule.is_segmented:
            continue
        # 【注意】**不用「替换 token」的方式算期望值**：缺陷码里可能
        #   本身含 token 字样（``WATERRIPPLE`` 含 ``IP``）⇒ 替换会误伤。
        #   这里直接按规则串文法拼出期望形态。
        expected = 'IF %s_%s AND %s0_%s THEN %s0_%s_%s' % (
            rule.defect_code,
            rule.defect_level,
            rule.segment_group,
            rule.param_level,
            rule.segment_group,
            rule.action,
            rule.magnitude,
        )
        expanded = expand(rule, {rule.segment_group: (0,)})
        assert len(expanded) == 1, rule.rule_id
        assert expanded[0].rule_description == expected, rule.rule_id


def test_artifact_carries_only_runtime_fields():
    """产物只放运行时认的字段 —— 不带说明文 / 溯源 id / 展开副本。"""
    allowed = {
        'rule_id', 'defect_code', 'defect_label', 'defect_level',
        'param_token', 'param_level', 'action', 'magnitude',
        'segment_group', 'rule',
    }
    for item in _load(PORTABLE_PATH)['rules']:
        assert set(item) == allowed, sorted(set(item) ^ allowed)


def test_expand_respects_current_stage_configuration():
    """铺开服从本轮段配置 —— 不铺到本轮没有取值的段上。"""
    for portable_rule in _rules():
        expanded = expand(portable_rule, CURRENT_STAGES)
        allowed = CURRENT_STAGES.get(portable_rule.segment_group, ())
        assert expanded, '本轮启用了该组却没铺开：%s' % portable_rule.rule_id
        for rule in expanded:
            assert rule.segment in allowed, (
                '铺到了本轮未启用的段：%s' % portable_rule.rule_id)


def test_rules_do_not_pin_segment():
    """规则不写死段号 —— 段位选择器默认按本轮段配置。

    这一条是「缺陷不再只反馈到第 1 段」的结构性保证：规则层没有段号，
    段号只在本轮段配置里出现。
    """
    for portable_rule in _rules():
        assert portable_rule.selector.mode == 'group_all', portable_rule.rule_id
        assert not portable_rule.selector.segments, portable_rule.rule_id
