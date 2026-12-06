# -*- coding: utf-8 -*-
"""转换层的口径一致性护栏（**零 ORM**）。

守住的两条业务规则：

> 1. 同一个来源标记 + 同一份指标 ⇒ 数据库来源与文件来源转出的规则记录
>    **逐字段相等** ⇒ 编排层在两条路径下的行为必然相同。
> 2. 「这条经验有多可信」只认**实测**指标：挖掘规则带实测置信度；
>    人工规则没有实测指标 ⇒ 按中性处理（**不猜、不压低**）。

【注意】**为什么人工规则的 confidence 必须置 `None`**：ORM 的 `confidence`
  字段默认值是 1.0，与挖掘规则的实测值**不可区分** ⇒ 若照搬，人工规则会被
  当成「实测置信度 100%」；一旦来源标记丢失，两者再也分不开。
  ⇒ **来源标记才是「有没有实测指标」的唯一依据**。

【注意】**判据落在转换层**：口径若写在调用点，数据库侧与文件侧各写一遍 ⇒
  迟早漂移。这里把两条来源都钉住。

【注意】本模块**零 ORM**：转换器按属性名（`getattr`）读输入 ⇒ 用鸭子类型替身
  即可构造被测输入，不需要连数据库。
"""

from process.algorithms.fuzzy.library.adapters import (
    RuleAdapter,
    RuleRecordAdapter,
)
from process.algorithms.fuzzy.library.contracts import RuleRecord
from process.algorithms.fuzzy.library.semantics import RuleService


MINING = RuleService.MINING_RULE_SOURCE
EXPERT = 'expert'


class _FakeRuleMethod:
    """ORM `RuleMethod` 的鸭子类型替身（不 import ORM）。"""

    def __init__(self, **fields):
        for name, value in fields.items():
            setattr(self, name, value)


def _fields(**overrides):
    """一条规则的默认字段（数据库侧属性名与文件侧 dict 键**同名**）。"""
    data = dict(
        id=7,
        defect_code='SHORTSHOT',
        rule_description='IF IP0_high THEN IP0_add_5',
        priority=3,
        confidence=1.0,
        source=EXPERT,
        polymer_abbreviation='PP',
        product_category='AUTO',
    )
    data.update(overrides)
    return data


def _method(**overrides):
    """数据库来源的输入（ORM 实例形态）。"""
    return _FakeRuleMethod(**_fields(**overrides))


def _file_data(**overrides):
    """文件来源的输入（dict 形态）。"""
    return _fields(**overrides)


def test_two_sources_agree_field_by_field():
    """同一份数据 ⇒ 数据库来源与文件来源转出的记录**逐字段相等**。

    【注意】**`source_ref` 是有意不同**的：数据库侧记 `RuleMethod:<id>`、
      文件侧记 `file:<库码>#<id>` ⇒ 溯源时能一眼看出规则来自哪个通道。
      其余**业务字段必须逐条相等** —— 否则同一条规则在两条路径下
      会被算成不同的东西（优先级、有效性、特异级全都会跟着偏）。
    """
    from_db = RuleRecordAdapter.to_record(_method())
    from_file = RuleRecordAdapter.from_dict(_file_data(), library_code='lib1')

    for field in ('defect_code', 'rule_description', 'priority', 'confidence',
                  'rule_source', 'polymer_abbreviation', 'product_category'):
        assert getattr(from_db, field) == getattr(from_file, field), field

    assert from_db.source_ref == 'RuleMethod:7'
    assert from_file.source_ref == 'file:lib1#7'


def test_expert_rule_confidence_is_none_not_one():
    """人工规则的 `confidence=1.0` 是**字段默认值**，不是实测值 ⇒ 置 `None`。

    【注意】**业务后果**：若把 1.0 当实测置信度，人工规则会被标成
      「实测置信度 100%」⇒ 与挖掘规则的实测值混为一谈，且一旦来源标记
      丢失就再也分不开。
    """
    record = RuleRecordAdapter.to_record(_method(source=EXPERT, confidence=1.0))

    assert record.confidence is None
    assert record.rule_source == EXPERT
    # 有效性按中性处理（不因「看起来是 1.0」而被当成实测值）
    assert RuleService.resolve_effectiveness(record) == 1.0


def test_mining_rule_keeps_measured_confidence():
    """挖掘规则的**实测置信度**必须一路带到底（两个来源同口径）。"""
    from_db = RuleRecordAdapter.to_record(
        _method(id=9, source=MINING, confidence=0.72))
    from_file = RuleRecordAdapter.from_dict(
        _file_data(id=9, source=MINING, confidence=0.72), library_code='lib1')

    assert from_db.confidence == 0.72
    assert from_file.confidence == 0.72
    assert from_db.rule_source == MINING
    assert from_file.rule_source == MINING
    assert RuleService.resolve_effectiveness(from_db) == 0.72
    assert RuleService.resolve_effectiveness(from_file) == 0.72


def test_mining_rule_without_confidence_is_neutral():
    """挖掘规则没带置信度（脏数据）⇒ 按**中性**处理，不压低。

    【注意】**缺指标 ≠ 无效**：没有实测值就当「没有证据」，
      而不是「有证据表明它无效」⇒ 两者对推理结果的影响完全不同。
    """
    record = RuleRecordAdapter.from_dict(
        _file_data(source=MINING, confidence=None), library_code='lib1')

    assert record.confidence is None
    assert RuleService.resolve_effectiveness(record) == 1.0


def test_effectiveness_is_clamped_into_unit_range():
    """有效性恒在 0~1（脏数据不得把权重乘成负数或爆炸）。"""
    high = RuleRecordAdapter.from_dict(
        _file_data(source=MINING, confidence=1.5), library_code='lib1')
    low = RuleRecordAdapter.from_dict(
        _file_data(source=MINING, confidence=-0.2), library_code='lib1')

    assert RuleService.resolve_effectiveness(high) == 1.0
    assert RuleService.resolve_effectiveness(low) == 0.0


def test_to_rule_profile_carries_effectiveness():
    """有效性要进到内核档案（否则推理侧根本看不到它）。"""
    mined = RuleRecordAdapter.to_record(
        _method(source=MINING, confidence=0.3))
    expert = RuleRecordAdapter.to_record(_method(source=EXPERT))

    mined_profile = RuleAdapter.to_rule_profile(mined, specificity=4)
    expert_profile = RuleAdapter.to_rule_profile(expert, specificity=4)

    assert mined_profile is not None and expert_profile is not None
    assert mined_profile.effectiveness == 0.3
    assert expert_profile.effectiveness == 1.0


def test_to_rule_profile_carries_source_meta():
    """来源类型与实测置信度要进到内核档案（否则推理侧分不出人工/挖掘规则）。

    【注意】**业务后果**：``effectiveness`` 是折算后的**混合值**（人工规则也是
      1.0）⇒ 光看它**无法反推来源** ⇒ 事后按来源度量必须靠这两个字段。
    """
    mined = RuleRecordAdapter.to_record(
        _method(source=MINING, confidence=0.72))
    expert = RuleRecordAdapter.to_record(_method(source=EXPERT, confidence=1.0))

    mined_profile = RuleAdapter.to_rule_profile(mined, specificity=4)
    expert_profile = RuleAdapter.to_rule_profile(expert, specificity=4)

    assert mined_profile is not None and expert_profile is not None
    assert mined_profile.rule_source == MINING
    assert mined_profile.confidence == 0.72
    # 人工规则：来源类型保留，但**实测置信度仍为 None**（1.0 是默认值不是实测值）
    assert expert_profile.rule_source == EXPERT
    assert expert_profile.confidence is None


def test_mining_rules_sort_before_expert_rules_at_same_priority():
    """同 priority 内：有实测依据的挖掘规则排前面，挖掘规则之间按置信度降序。

    【注意】**两层语义**：① 挖掘规则整体在人工规则之前；② 挖掘规则**之间**
      按实测置信度降序 ⇒ 排序键是**二元组**，不是单个负数
      （单负数会把「人工规则」与「低置信度挖掘规则」混在一档）。
    """
    strong = RuleRecord(rule_description='r', priority=1, confidence=0.8,
                        rule_source=MINING)
    weak = RuleRecord(rule_description='r', priority=1, confidence=0.3,
                      rule_source=MINING)
    expert = RuleRecord(rule_description='r', priority=1, rule_source=EXPERT)

    key = RuleService.mining_confidence_sort_key
    assert key(strong) < key(weak) < key(expert)

    # 【注意】人工规则之间同键 ⇒ 靠 `list.sort` 的稳定性保持原顺序
    assert key(expert) == key(
        RuleRecord(rule_description='r', priority=1, rule_source=EXPERT))
