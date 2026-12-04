r"""表外字段登记表 —— 「登记什么 / 什么状态 / 让位理由带出什么」。

背景：
- 规则库有一批结论字段指向工艺参数记录表之外的物理量（注射位置 / 残留量 /
  锁模力 / 下料口温度 / 模具温度 / 计量后减压速度）
  ⇒ 第2层的「表外字段 ⇒ 本轮落不了地」判据把它们让位（建议出不来）；
- 它们**不是错**，是「有应用场景、暂时没接入」⇒ 单独登记一张表：
  字段是什么、应用场景、接入状态、接入前提各写清楚，**等需要使用时按表接入**；
- 整体料筒温度（``BT``）也是表外字段，但第3层有落地策略 ⇒ **已接入**、
  豁免「落不了地」判据。

覆盖：
1. 登记表里的每个字段**确实表外**（工艺参数表里没有这一列）；
2. 接入状态与「豁免名单」一致（``landed`` ⇔ 在豁免名单里）；
3. 让位理由带出「是什么 / 应用场景 / 接入状态」；
4. 未登记的表外字段给通用理由（不编造场景）；
5. 登记表每行**不许有空项**（字段名 / 中文名 / 单位 / 状态 / 条数 /
   缺陷 / 应用场景 / 接入前提）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_outside_fields.py -q
"""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

from process.services.optimize_chain.anchors import (  # noqa: E402
    LANDABLE_SUPPLEMENT_FIELDS,
)
from process.services.optimize_chain.guards import (  # noqa: E402
    OUTSIDE_FIELD_REASON,
    outside_field_veto,
)
from process.services.shared.outside_fields import (  # noqa: E402
    OUTSIDE_FIELDS,
    STATUS_LABELS,
    STATUS_LANDED,
    STATUS_PENDING,
    STATUS_UNADJUSTABLE,
    outside_field_reason,
    outside_field_spec,
)
from process.services.shared.param_naming import PROCESS_FIELDS  # noqa: E402


# --- 登记表本身 -----------------------------------------------------------


def test_registered_fields_are_really_outside_the_process_table():
    """登记的每个字段**确实表外** —— 工艺参数表里没有这一列。

    否则就不是「表外字段」，登记它就是误导（接入状态会按表外口径判让位）。
    """
    outside = [
        name for name in OUTSIDE_FIELDS if name in PROCESS_FIELDS
    ]
    assert outside == [], '登记为表外、实际却在工艺参数表里的字段：%s' % outside


def test_registry_rows_have_no_empty_slot():
    """登记表每行**不许有空项** —— 空项 = 登记了但没说清。"""
    for name, spec in OUTSIDE_FIELDS.items():
        assert spec.algo_name == name
        assert spec.label, '%s 缺中文名' % name
        assert spec.unit, '%s 缺单位' % name
        assert spec.status in STATUS_LABELS, '%s 状态未登记文案' % name
        assert spec.rule_count > 0, '%s 缺规则条数' % name
        assert spec.defects, '%s 缺涉及缺陷' % name
        assert spec.application, '%s 缺应用场景' % name
        assert spec.landing_note, '%s 缺接入前提' % name


# --- 接入状态与豁免名单 ---------------------------------------------------


def test_landed_field_is_the_one_with_landing_strategy():
    """``landed``（已接入）的字段 ⇔ 在**豁免名单**里。

    豁免名单是「表外但第3层能落地」的字段；两处口径不一致 ⇒
    一个字段要么白豁免（该让位却放行），要么被误判落不了地。
    """
    landed = {name for name, spec in OUTSIDE_FIELDS.items()
              if spec.status == STATUS_LANDED}
    assert landed == set(LANDABLE_SUPPLEMENT_FIELDS)


def test_unlanded_fields_are_not_exempted():
    """未接入 / 不可调的字段**不在豁免名单** ⇒ 照常判「本轮落不了地」。"""
    unlanded = {name for name, spec in OUTSIDE_FIELDS.items()
                if spec.status != STATUS_LANDED}
    assert unlanded, '登记表里应当有未接入的字段'
    assert not (unlanded & set(LANDABLE_SUPPLEMENT_FIELDS))


def test_supplement_field_is_not_vetoed_as_unlandable():
    """整体料筒温度（``BT``）有落地策略 ⇒ **不判**「本轮落不了地」。"""
    vetoed = outside_field_veto(['BT', 'IPOS'])

    assert 'BT' not in vetoed
    assert 'IPOS' in vetoed


# --- 让位理由 -------------------------------------------------------------


def test_veto_reason_carries_application_and_status():
    """已登记字段的让位理由带出「是什么 / 应用场景 / 接入状态」。

    现场看到「这条建议为什么没出」时，能直接看到**等需要时可接入**。
    """
    reason = outside_field_veto(['IPOS'])['IPOS']

    assert '注射位置' in reason
    assert 'IPOS' in reason
    assert '应用场景' in reason
    assert '接入状态' in reason
    assert OUTSIDE_FIELD_REASON in reason


def test_unregistered_field_uses_generic_reason():
    """未登记的表外字段 ⇒ **通用理由**（不编造应用场景）。"""
    reason = outside_field_veto(['NOT_REGISTERED'])['NOT_REGISTERED']

    assert reason == OUTSIDE_FIELD_REASON


def test_outside_field_spec_lookup():
    """按字段名查登记信息；未登记返回 ``None``。"""
    spec = outside_field_spec('MT')

    assert spec is not None
    assert spec.label == '模具温度'
    assert spec.status == STATUS_UNADJUSTABLE
    assert outside_field_spec('NOT_REGISTERED') is None


def test_pending_and_unadjustable_are_distinguished():
    """「未接入」与「不可调」是**两回事** ⇒ 状态不能混用。

    未接入 = 等需要时能接入；不可调 = 接入前要先回答「能不能调」。
    """
    statuses = {spec.status for spec in OUTSIDE_FIELDS.values()}

    assert STATUS_PENDING in statuses
    assert STATUS_UNADJUSTABLE in statuses
    assert statuses <= {STATUS_LANDED, STATUS_PENDING, STATUS_UNADJUSTABLE}
