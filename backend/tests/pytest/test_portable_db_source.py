# -*- coding: utf-8 -*-
r"""**可移植规则的数据库来源**（``library/repository.py`` 分流 + 规则串还原）的护栏。

背景：默认资源来源是**数据库**（``provider.DEFAULT_SOURCE='db'``）⇒
可移植规则必须有数据库通道，否则生产默认路径上它一条都不生效
（日志里出现「资源来源 = 数据库」就是信号）。

数据库侧的形态：可移植规则库里存的是**未绑段位的规则串**
（``IF SHORTSHOT_low AND IV_low THEN IV_add_2``）——
段位由运行时按本轮段配置铺开，段数变了不必重落库。

覆盖：
1. **规则串还原**与文件来源的产物还原**逐字段相等**（含规则标识）
   ⇒ 两条通道的铺开结果必然一致；
2. 数据库来源遇到可移植规则库 ⇒ 走**共用展开层**（不按普通段级规则取）；
3. 不传段配置 ⇒ 一条都不铺（可移植规则库等价于不存在）；
4. 库编码在两条来源**只有一处定义**（不会两边各写一个而分叉）；
5. 脏规则串（带段号 / 前件数不对）只废掉自己，不拖垮整批；
6. **导出工具跳过可移植库**（文件侧的库档案是读取时合成的 ⇒ 导出会变成
   同码两条档案）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_portable_db_source.py -q
"""
import os

import django
import pytest

os.environ.setdefault('DJANGO_SETTINGS_MODULE', '_moldx.settings')
django.setup()

from process.algorithms.fuzzy.library.contracts import (  # noqa: E402
    LibraryRecord,
    RuleQueryContext,
    RuleRecord,
)
from process.algorithms.fuzzy.library.files.loader import (  # noqa: E402
    FileLibraryLoader,
)
from process.algorithms.fuzzy.library.portable import (  # noqa: E402
    PORTABLE_LIBRARY_CODE,
    PORTABLE_LIBRARY_PRIORITY,
    PortableRule,
    expand,
    render_portable_rule,
)

#: 对拍字段 —— **不含 ``defect_label``**：那是展示字段，
#:   数据库侧的来源无关记录（``RuleRecord``）不携带它，且它不参与展开。
_FIELDS = (
    'rule_id', 'defect_code', 'defect_level', 'param_token', 'param_level',
    'action', 'magnitude', 'segment_group', 'selector',
)

#: 铺开用的本轮段配置（规则库侧段号）。
STAGES = {'IV': (0, 1, 2), 'PP': (0, 1, 2)}


def _artifact_rules():
    """产物 → 可移植规则（走真实入口）。"""
    return FileLibraryLoader().load_portable_rules()


def _db_repository():
    from process.algorithms.fuzzy.library import repository as db_repository
    return db_repository


def test_db_restore_matches_artifact_field_by_field():
    """数据库侧的规则串还原 ≡ 文件来源的产物还原 —— 逐字段相等。"""
    artifact_rules = _artifact_rules()
    assert artifact_rules, '可移植规则产物为空'

    mismatched = []
    for rule in artifact_rules:
        restored = PortableRule.from_rule_text(
            rule.defect_code, render_portable_rule(rule))
        if restored is None:
            mismatched.append((rule.rule_id, '还原失败'))
            continue
        for field in _FIELDS:
            if getattr(restored, field) != getattr(rule, field):
                mismatched.append((rule.rule_id, field))
    assert not mismatched, '还原不一致的规则：%s' % mismatched[:10]


def test_db_restore_expands_identically():
    """从规则串还原后铺开 ≡ 从产物还原后铺开 —— 两条通道逐条相同。"""
    for rule in _artifact_rules():
        restored = PortableRule.from_rule_text(
            rule.defect_code, render_portable_rule(rule))
        assert restored is not None, rule.rule_id
        from_file = expand(rule, STAGES)
        from_db = expand(restored, STAGES)
        assert [item.rule_description for item in from_db] == \
            [item.rule_description for item in from_file], rule.rule_id
        assert [item.segment for item in from_db] == \
            [item.segment for item in from_file], rule.rule_id


def test_db_source_routes_portable_library(monkeypatch):
    """数据库来源遇到可移植规则库 ⇒ 走可移植分支（按本轮段配置铺开）。"""
    db_repository = _db_repository()
    captured = {}

    def fake_get_methods(library_id, defect_code):
        captured['args'] = (library_id, defect_code)
        return [RuleRecord(
            defect_code='SHORTSHOT',
            rule_description='IF SHORTSHOT_low AND IV_low THEN IV_add_2',
        )]

    monkeypatch.setattr(
        db_repository.RuleQueryService, 'get_methods', fake_get_methods)

    lib = LibraryRecord(library_code=PORTABLE_LIBRARY_CODE, library_id=52)
    context = RuleQueryContext(
        defect_name='SHORTSHOT', segment_stages={'IV': (0, 1, 2)})
    records = db_repository.ResourceRepository._portable_rules(lib, context)

    assert captured['args'] == (52, 'SHORTSHOT')
    assert [item.rule_description for item in records] == [
        'IF SHORTSHOT_low AND IV0_low THEN IV0_add_2',
        'IF SHORTSHOT_low AND IV1_low THEN IV1_add_2',
        'IF SHORTSHOT_low AND IV2_low THEN IV2_add_2',
    ]
    assert records[0].source_ref.startswith('portable:')


def test_db_source_without_stages_yields_nothing(monkeypatch):
    """不传段配置 ⇒ 一条都不铺（可移植规则库等价于不存在）。"""
    db_repository = _db_repository()
    monkeypatch.setattr(
        db_repository.RuleQueryService, 'get_methods',
        lambda *args, **kwargs: [])

    lib = LibraryRecord(library_code=PORTABLE_LIBRARY_CODE, library_id=52)
    context = RuleQueryContext(defect_name='SHORTSHOT')
    assert db_repository.ResourceRepository._portable_rules(lib, context) == []


def test_db_source_skips_dirty_rule_only(monkeypatch):
    """脏规则串只废掉自己 —— 一条不合规不影响同批的其它规则。"""
    db_repository = _db_repository()
    monkeypatch.setattr(
        db_repository.RuleQueryService, 'get_methods',
        lambda *args, **kwargs: [
            RuleRecord(defect_code='SHORTSHOT',
                       rule_description='IF SHORTSHOT_low AND IV0_low THEN IV0_add_2'),
            RuleRecord(defect_code='SHORTSHOT',
                       rule_description='IF SHORTSHOT_low AND IV_low THEN IV_add_2'),
        ])

    lib = LibraryRecord(library_code=PORTABLE_LIBRARY_CODE, library_id=52)
    context = RuleQueryContext(
        defect_name='SHORTSHOT', segment_stages={'IV': (0,)})
    records = db_repository.ResourceRepository._portable_rules(lib, context)
    assert [item.rule_description for item in records] == [
        'IF SHORTSHOT_low AND IV0_low THEN IV0_add_2',
    ]


def test_bound_rule_is_not_treated_as_portable():
    """带段号的规则串不是可移植规则 —— 库里存的是未绑段位形态。"""
    assert PortableRule.from_rule_text(
        'SHORTSHOT', 'IF SHORTSHOT_low AND IV0_low THEN IV0_add_2') is None


def test_malformed_rule_is_not_treated_as_portable():
    """规则串不合规 ⇒ 还原失败（返回 None，不抛异常）。"""
    assert PortableRule.from_rule_text(
        'SHORTSHOT', 'IF SHORTSHOT_low THEN IV_add_2') is None
    assert PortableRule.from_rule_text(
        'SHORTSHOT', 'IF SHORTSHOT_low AND IV_low AND PP_low THEN IV_add_2') is None
    assert PortableRule.from_rule_text('SHORTSHOT', '') is None


def test_library_code_has_single_source():
    """库编码只有一处定义 —— 两条来源不会各写一个而分叉。"""
    from process.algorithms.fuzzy.library.files import loader as file_loader
    assert file_loader.PORTABLE_LIBRARY_CODE == PORTABLE_LIBRARY_CODE
    assert file_loader.PORTABLE_LIBRARY_PRIORITY == PORTABLE_LIBRARY_PRIORITY
    assert PORTABLE_LIBRARY_CODE == 'portable'


@pytest.mark.django_db
def test_export_skips_portable_library():
    """导出工具**跳过**可移植库 —— 文件侧的库档案是读取时合成的。

    【注意】**不是可有可无的洁癖**：数据库侧现在真的有一个 ``portable`` 库
      ⇒ 导出时若不跳过，``libraries.json`` 会多一条 ``portable`` 档案，
      而文件来源读取时**还会合成一条** ⇒ 同码两条档案 ⇒ 同一批规则被拆进
      两个库档（去重前条数变多，溯源指向也乱）。

    【为什么显式造库行】：本用例要验的是「导出时**跳过**的那一条」，
      若库里压根没有 ``portable`` 行，断言会因「恰好没有」而成立 ⇒ 护栏变弱
      ⇒ 必须先把可移植库**造出来**，再验它没进导出清单。
      同时造一条普通库做正向对照 —— 否则「跳过逻辑把整批都跳掉」也会通过。
    """
    from process.algorithms.fuzzy.library.files import export as export_module
    from process.models.rules import RuleLibrary

    RuleLibrary.objects.create(
        library_code=PORTABLE_LIBRARY_CODE,
        library_name='可移植规则库（护栏造）',
        library_type='fuzzy',
        owner_type='system',
        priority=110,
    )
    RuleLibrary.objects.create(
        library_code='normal_library_for_guard',
        library_name='普通规则库（护栏造）',
        library_type='fuzzy',
        owner_type='system',
        priority=100,
    )

    rows = export_module.export_libraries()
    codes = [row['library_code'] for row in rows]
    assert PORTABLE_LIBRARY_CODE not in codes, (
        '导出清单里出现了可移植规则库（会与读取时合成的档案撞车）')
    assert 'normal_library_for_guard' in codes, (
        '普通规则库没进导出清单 —— 跳过逻辑可能把整批库都跳掉了')
    # 导出源码里也必须真的跳过（不只是当前库里恰好没有）
    source = open(export_module.__file__, encoding='utf-8').read()
    assert 'PORTABLE_LIBRARY_CODE' in source, '导出侧未引用可移植库编码'
