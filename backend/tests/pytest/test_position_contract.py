# -*- coding: utf-8 -*-
r"""**位置契约**（``optimize_chain/position_contract.py``）的护栏。

位置值是**推理输入** —— 缺陷位置参与规则匹配 ⇒ 位置组与缺陷的对应关系错了
⇒ 规则永远匹配不到 ⇒ 调机零产出。

覆盖：
1. 缺陷映射与阶段表**码集合一致**（少一码 ⇒ 该缺陷没有位置候选）；
2. 段位上界取自**工艺参数记录表**（不另写一份）；
3. 取值解析与诊断（组不匹配 / 段号越界 / 自定义值）；
4. 前后端**两侧定义一致**（前端按自己的那份出候选，后端按自己的那份校验）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe -m pytest tests/pytest/test_position_contract.py -q
"""
import re
from pathlib import Path

import pytest

from process.algorithms.fuzzy.field_names import GROUP_MAX_STAGES
from process.services.optimize_chain.position_contract import (
    CONTRACT_VERSION,
    DEFECT_GROUPS,
    POSITION_GROUPS,
    build_position_contract,
    check_position_feedback,
    groups_of_defect,
    is_contract_position,
    parse_position_value,
    position_label,
    resolve_group_bound,
)
from process.services.optimize_chain.stage_table import DEFECT_STAGE_MAP

#: 仓库根目录（backend/tests/ → backend/ → 仓库根）。
REPO_ROOT = Path(__file__).resolve().parents[2]

#: 前端位置契约与工艺参数表的路径。
FRONTEND_CONTRACT = REPO_ROOT / 'frontend' / 'src' / 'constants' / 'defect-const.ts'
FRONTEND_PROCESS_CONST = REPO_ROOT / 'frontend' / 'src' / 'constants' / 'process-const.ts'


def _extract_const_block(text: str, name: str) -> str:
    """截出某个 export const 的定义块（到下一个 export 声明为止）。"""
    marker = 'export const %s' % name
    start = text.index(marker)
    rest = text[start:]
    end = rest.find('\nexport ', len(marker))
    return rest if end == -1 else rest[:end]


def _frontend_group_bodies(text: str) -> dict:
    """解析前端定义里各位置组的定义体。"""
    block = _extract_const_block(text, 'POSITION_GROUPS')
    return dict(
        re.findall(r"(\w+):\s*\{(.*?)\n\s*\},", block, re.S)
    )


def _frontend_defect_groups(text: str) -> dict:
    """解析前端定义里的缺陷到位置组映射。"""
    block = _extract_const_block(text, 'DEFECT_POSITION_GROUPS')
    return {
        key: tuple(re.findall(r"'([^']+)'", raw))
        for key, raw in re.findall(r"(\w+):\s*\[([^\]]*)\]", block)
    }


def _frontend_group_prefixes(text: str) -> dict:
    """解析前端定义里的位置组前缀。"""
    return {
        name: re.search(r"prefix:\s*'([^']+)'", body).group(1)
        for name, body in _frontend_group_bodies(text).items()
    }


def _frontend_group_bound_params(text: str) -> dict:
    """解析前端定义里各组的本轮段数字段。"""
    return {
        name: re.search(r"boundParam:\s*'([^']+)'", body).group(1)
        for name, body in _frontend_group_bodies(text).items()
    }


def _frontend_contract_version(text: str) -> str:
    """解析前端定义里的契约版本。"""
    match = re.search(r"POSITION_CONTRACT_VERSION\s*=\s*'([^']+)'", text)
    assert match, '前端契约缺版本号'
    return match.group(1)


def test_defect_groups_cover_stage_table_codes():
    """缺陷映射的码集合与阶段表一致，少一码该缺陷就没有位置候选。"""
    assert set(DEFECT_GROUPS) == set(DEFECT_STAGE_MAP)


def test_every_defect_has_known_group():
    """每个缺陷码至少归属一个位置组，且组名都在组表里。"""
    for code, groups in DEFECT_GROUPS.items():
        assert groups, '缺陷 %s 没有位置组' % code
        for group in groups:
            assert group in POSITION_GROUPS, '未知位置组 %s' % group


def test_group_prefixes_unique():
    """组前缀互不相同，否则位置值解析会张冠李戴。"""
    prefixes = [spec['prefix'] for spec in POSITION_GROUPS.values()]
    assert len(prefixes) == len(set(prefixes))


def test_max_slots_come_from_parameter_table():
    """段位上界取自工艺参数记录表的最大段号。"""
    assert POSITION_GROUPS['fill']['max_slots'] == GROUP_MAX_STAGES['inj_pos']
    assert POSITION_GROUPS['pack']['max_slots'] == GROUP_MAX_STAGES['hold_pres']


def test_bound_param_matches_stage_group():
    """各组的上界参数就是对应段位组的本轮段数字段。"""
    assert POSITION_GROUPS['fill']['bound']['param'] == 'inj_stg'
    assert POSITION_GROUPS['pack']['bound']['param'] == 'hold_stg'


def test_parse_position_value():
    """位置值解析：组前缀 + 段号，自定义描述解析不出来。"""
    parsed = parse_position_value('POS_FILL_3')
    assert parsed is not None
    assert parsed.group == 'fill'
    assert parsed.order == 3

    assert parse_position_value('POS_PACK_1').group == 'pack'
    assert parse_position_value('POS_FILL_0') is None
    assert parse_position_value('POS_FILL_x') is None
    assert parse_position_value('浇口侧') is None
    assert parse_position_value('') is None
    assert is_contract_position('POS_PACK_5')
    assert not is_contract_position('DLFLASH2')


def test_position_label():
    """标签按组的显示名模板渲染。"""
    assert position_label('POS_FILL_2') == '充填2段'
    assert position_label('POS_PACK_1') == '保压1段'
    assert position_label('浇口侧') is None


def test_resolve_group_bound():
    """本轮段数缺失时不构成约束，缺失与零都不当数。"""
    assert resolve_group_bound('fill', {'inj_stg': 4}) == 4
    assert resolve_group_bound('fill', {'inj_stg': 0}) is None
    assert resolve_group_bound('fill', {}) is None
    assert resolve_group_bound('pack', {'hold_stg': 2}) == 2


def test_check_position_feedback_accepts_matching_value():
    """组与段号都对得上时不报诊断。"""
    issues = check_position_feedback(
        [{'keyword_name': 'SHRINKAGE', 'position': 'POS_PACK_2'}],
        {'hold_stg': 3},
    )
    assert issues == []


def test_check_position_feedback_reports_group_mismatch():
    """缩水选了充填序 ⇒ 位置组与缺陷不匹配。"""
    issues = check_position_feedback(
        [{'keyword_name': 'SHRINKAGE', 'position': 'POS_FILL_2'}],
        {'inj_stg': 4, 'hold_stg': 3},
    )
    assert len(issues) == 1
    assert issues[0]['kind'] == 'group_mismatch'
    assert issues[0]['keyword_name'] == 'SHRINKAGE'


def test_check_position_feedback_reports_over_stage():
    """段号超出本轮段数 ⇒ 位置落在这轮根本不存在的段上。"""
    issues = check_position_feedback(
        [{'keyword_name': 'SHRINKAGE', 'position': 'POS_PACK_4'}],
        {'hold_stg': 3},
    )
    assert len(issues) == 1
    assert issues[0]['kind'] == 'over_stage'


def test_check_position_feedback_reports_custom_position():
    """用户自定义描述不拦，只留诊断。"""
    issues = check_position_feedback(
        [{'keyword_name': 'FLASH', 'position': '浇口附近'}],
        {'inj_stg': 4},
    )
    assert len(issues) == 1
    assert issues[0]['kind'] == 'custom_position'


def test_check_position_feedback_skips_empty_position():
    """没填位置不报诊断，空位置由必填校验管。"""
    issues = check_position_feedback(
        [{'keyword_name': 'FLASH', 'position': ''}],
        {'inj_stg': 4},
    )
    assert issues == []


def test_check_position_feedback_covers_every_defect():
    """诊断覆盖用户提交的每一条缺陷，不只被选中的那一条。"""
    issues = check_position_feedback(
        [
            {'keyword_name': 'SHRINKAGE', 'position': 'POS_FILL_1'},
            {'keyword_name': 'FLASH', 'position': 'POS_PACK_1'},
        ],
        {'inj_stg': 4, 'hold_stg': 2},
    )
    assert len(issues) == 2


def test_build_position_contract_snapshot():
    """契约快照带版本、组规格与缺陷映射。"""
    contract = build_position_contract()
    assert contract['contract_version'] == CONTRACT_VERSION
    assert set(contract['groups']) == set(POSITION_GROUPS)
    assert contract['defect_groups']['SHRINKAGE'] == ['pack']


def test_groups_of_defect_unknown_code():
    """未登记的缺陷码没有位置组。"""
    assert groups_of_defect('SHRINKAGE') == ('pack',)
    assert groups_of_defect('NOT_A_DEFECT') == ()
    assert groups_of_defect(None) == ()


@pytest.mark.skipif(
    not FRONTEND_CONTRACT.exists(),
    reason='前端目录不在本次运行范围',
)
def test_frontend_contract_matches_backend():
    """前后端两侧定义必须一致，否则前端出的候选后端认不出。"""
    text = FRONTEND_CONTRACT.read_text(encoding='utf-8')
    assert _frontend_contract_version(text) == CONTRACT_VERSION
    assert _frontend_defect_groups(text) == {
        code: tuple(groups) for code, groups in DEFECT_GROUPS.items()
    }
    assert _frontend_group_prefixes(text) == {
        name: spec['prefix'] for name, spec in POSITION_GROUPS.items()
    }
    assert _frontend_group_bound_params(text) == {
        name: spec['bound']['param'] for name, spec in POSITION_GROUPS.items()
    }


@pytest.mark.skipif(
    not FRONTEND_PROCESS_CONST.exists(),
    reason='前端目录不在本次运行范围',
)
def test_frontend_max_stage_matches_parameter_table():
    """前端候选段数上界与后端参数表的最大段号一致。"""
    text = FRONTEND_PROCESS_CONST.read_text(encoding='utf-8')
    injection = re.search(r"injection:\s*\{\s*max_stage:\s*(\d+)", text)
    holding = re.search(r"holding:\s*\{\s*max_stage:\s*(\d+)", text)
    assert injection and holding
    assert int(injection.group(1)) == GROUP_MAX_STAGES['inj_pos']
    assert int(holding.group(1)) == GROUP_MAX_STAGES['hold_pres']
