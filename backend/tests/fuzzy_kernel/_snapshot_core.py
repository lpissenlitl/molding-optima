"""快照生成器：把「数值面 + 推理链路面 + 反模糊化面」固化成 JSON。

**跨轮次通用工具**（E24 起固化）：用于「改前副本 / 改后」同脚本对跑的
等价性证明 —— 同一个脚本在两个 backend 副本里各跑一次，输出 JSON 必须逐条相等。

用法（必须在某个 backend 副本根目录下运行）：
    ..\\.venv\\Scripts\\python.exe tests\\fuzzy_kernel\\_snapshot_core.py <输出json路径>

设计要点：
  - 覆盖 gauss_mf 的**全部**数值路径：所有档位数 × 所有论域 × 所有桶 × 21 个采样点
  - 覆盖完整推理链路：FakeRepository 注入 → FuzzyEngine.recommend() 的最终推荐
  - 覆盖 centroid / defuzz
  - 全部用 repr(float) 序列化，浮点尾数可逐位比对
"""
import inspect  # noqa: E402
import json
import os
import sys

# 本脚本位于 backend/tests/fuzzy_kernel/ ⇒ 向上三级 = backend 根目录
BACKEND = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(BACKEND)
sys.path.insert(0, BACKEND)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")

import django  # noqa: E402

django.setup()

import numpy as np  # noqa: E402

from process.algorithms.fuzzy.fuzzy_core.models.features import FuzzyFeature  # noqa: E402
from process.algorithms.fuzzy.fuzzy_core.defuzz import (  # noqa: E402
    centroid,
    defuzz,
)
from process.algorithms.fuzzy.fuzzy_core.memberships import (  # noqa: E402
    gaussian_mf as gauss_mf,     # 新签名 (x, center, width)：width = 2σ
    triangular_mf as tri_mf,     # 新签名 (x, center, width)
)
from process.algorithms.fuzzy.fuzzy_core.models.rules import NumTskRule  # noqa: E402
from process.algorithms.fuzzy.fuzzy_core.parsing import parse_rule  # noqa: E402
from process.algorithms.fuzzy.fuzzy_core.profiles import RuleProfile  # noqa: E402
from process.algorithms.fuzzy.engine import FuzzyEngine  # noqa: E402
from process.services.optimize_chain.defect_selection import select_defect  # noqa: E402
from process.algorithms.fuzzy.library.rules import RuleService  # noqa: E402


def _num_repr(value):
    """数值的稳定 repr —— numpy 标量先转成 Python float。

    【注意】``repr(np.float64(5.0))`` 在 numpy 2.x 是 ``'np.float64(5.0)'``，
      1.x 则是 ``'5.0'`` ⇒ 黄金快照会随 numpy 版本漂移（表现为“代码没改
      但快照变了”）。本脚本的口径是「repr(float) 逐位比对」⇒ 统一转 float。
    """
    if isinstance(value, (np.floating, np.integer)):
        value = float(value)
    return repr(value)


def _num_dict_repr(value):
    """参数字典的稳定 repr（值里的 numpy 标量逐个转 float）。"""
    if not isinstance(value, dict):
        return _num_repr(value)
    return repr({
        k: (float(v) if isinstance(v, (np.floating, np.integer)) else v)
        for k, v in value.items()
    })


OUT = sys.argv[1]
snap = {}

# 【注意】口径适配：E24-4 删掉了 `f_name` 位置参数（只写不读的假契约），
#    而基线副本跑的是**改前**版本（签名多一个 f_name）。
#    这里按实际签名选择调用形式 —— 被测对象的数值产出必须两版完全一致，
#    该一致性由「三方对拍」单独断言。
_FF_PARAMS = inspect.signature(FuzzyFeature.__init__).parameters
_HAS_F_NAME = 'f_name' in _FF_PARAMS


def _make_feature(interval, lvl):
    if _HAS_F_NAME:
        return FuzzyFeature('X', list(interval), f_level=lvl)
    return FuzzyFeature(list(interval), f_level=lvl)


def put(key, value):
    snap[key] = value


# ---------------- 1. gauss 隶属度数值面（推理链路真正依赖的函数） ----------------
gauss_face = {}
for lvl in (3, 5, 7, 9):
    for interval in ([0.0, 100.0], [-50.0, 50.0], [0.0, 1.0], [10.0, 30.0]):
        feat = _make_feature(interval, lvl)
        for x in np.linspace(interval[0], interval[1], 21):
            for d in range(lvl):
                k = 'lvl%d|%.4f|%.4f|%d|%.6f' % (lvl, interval[0], interval[1], d, x)
                gauss_face[k] = repr(float(feat.get_value_by_level(float(x), d)))
        # 论域参数本身（桶中心 / sigma）也要进快照
        for d in range(lvl):
            put('params|lvl%d|%.4f|%.4f|%d' % (lvl, interval[0], interval[1], d),
                [repr(v) for v in feat.membership_dict['degree_%d' % d]])
put('gauss_face_count', len(gauss_face))
put('gauss_face', gauss_face)

# ---------------- 2. tri_mf 数值面（三角隶属度本体，非 features 的 tri 分支） ----------
tri_face = {}
for a, b, c in ((0.0, 5.0, 10.0), (-10.0, 0.0, 10.0), (0.0, 0.0, 1.0)):
    for x in np.linspace(a - 1, c + 1, 21):
        # 旧 tri_mf(x, a, b, c) = 顶点 b / 底边 [a, c]
        # ⇒ 新签名 (x, center, width)：center = b，width = c - a
        tri_face['%.4f|%.4f|%.4f|%.6f' % (a, b, c, x)] = repr(
            float(tri_mf(float(x), b, c - a)))
put('tri_face_count', len(tri_face))
put('tri_face', tri_face)

# ---------------- 3. 反模糊化面 ----------------
defz = {}
for mode in ('centroid',):
    for a, b, c in ((0.0, 5.0, 10.0), (0.0, 1.0, 2.0)):
        xs = np.linspace(a, c, 41)
        for peak in (0.0, 0.5, 1.0):
            # 旧 gauss_mf(xs, mean, σ) ⇒ 新签名 (x, center, width)：width = 2σ
            mfx = gauss_mf(xs, b, (c - a) / 2.0) * peak
            tag = '%s|%.4f|%.4f|%.4f|%.2f' % (mode, a, b, c, peak)
            ctag = 'direct_centroid|%.4f|%.4f|%.4f|%.2f' % (a, b, c, peak)
            try:
                defz[tag] = repr(float(defuzz(xs, mfx, mode=mode)))
            except Exception as e:
                defz[tag] = 'RAISE %s: %s' % (type(e).__name__, e)
            try:
                defz[ctag] = repr(float(centroid(xs, mfx)))
            except Exception as e:
                defz[ctag] = 'RAISE %s: %s' % (type(e).__name__, e)
put('defuzz_face_count', len(defz))
put('defuzz_face', defz)

# ---------------- 4. 完整推理链路 ----------------
class Kw(dict):
    """既能当 dict 用（`kw['keyword']`），也能当契约对象用（`kw.keyword`）。

    本快照要跨内核版本跑**同一份脚本** ⇒ 仓库返回值必须同时
    满足两侧的读法。
    """

    def __init__(self, keyword, lvl, min_val, max_val, step):
        super().__init__(keyword=keyword, lvl=lvl, min_val=min_val,
                         max_val=max_val, step=step)

    @property
    def keyword(self):
        return self['keyword']

    @property
    def lvl(self):
        return self['lvl']

    @property
    def min_val(self):
        return self['min_val']

    @property
    def max_val(self):
        return self['max_val']

    @property
    def step(self):
        return self['step']


KEYWORDS = [
    Kw('IV0', 3, 0.0, 100.0, 1.0),
    Kw('IP0', 5, 0.0, 200.0, 5.0),
    Kw('SHORTSHOT', 3, 0.0, 10.0, 1.0),
]


class FakeRepo:
    """完全离线的规则仓库（不 import ORM，不连 DB）。"""

    def __init__(self, rules, boom=False):
        self._rules = rules
        self._boom = boom
        self.calls = []

    def get_rules(self, context):
        self.calls.append(('get_rules', context.defect_name))
        if self._boom:
            raise RuntimeError('模拟 DB 不可用')
        return self._rules

    def split_by_conclusion_kind(self, rules):
        return {'numeric': list(rules), 'advisory': []}

    def to_rule_array(self, rules):
        return [{'rule_description': r.rule_description} for r in rules]

    def get_priority_array(self, rules):
        return [r.priority for r in rules]

    def get_keywords_by_names(self, names):
        self.calls.append(('get_keywords_by_names', tuple(sorted(names))))
        return [k for k in KEYWORDS if k['keyword'] in set(names)]


def mk(spec_rule, priority=1.0, kind=None):
    """构造规则档案。

    `spec_rule` 可以是规则串，也可以是 `(规则串, specificity)` 二元组 ——
    【注意】批 B 之前本函数把 `specificity=4` **写死** ⇒ 31 个场景全是「通用规则」，
       特异级权重一次都没被测到。故现在允许逐条指定。

    `kind=None` 时按**结论形态自动判定**（与来源层 `RuleService` 同一口径）——
    之前硬编码 'numeric' 是失真：`IF IV0_low THEN IV0_add_low` 明明是 advisory，
    硬编码会让它进数值层，与真实链路不符。
    """
    if isinstance(spec_rule, (tuple, list)):
        rule_str, specificity = spec_rule[0], int(spec_rule[1])
    else:
        rule_str, specificity = spec_rule, 4
    if kind is None:
        kind = RuleService.classify_conclusion_kind(rule_str)
    return RuleProfile(rule_description=rule_str, specificity=specificity,
                       conclusion_kind=kind, priority=priority)


SCENARIOS = [
    ('basic', ['IF SHORTSHOT_low AND IV0_low THEN IV0_add_2']),
    ('multi', [
        'IF IP0_high THEN IP0_add_5',
        'IF IP0_low AND IV0_medium THEN IV0_add_10',
        'IF SHORTSHOT_high THEN IV0_add_3',
        'IF IV0_low THEN IV0_add_low',
    ]),
    ('five_level', [
        'IF IP0_very_low THEN IP0_add_5',
        'IF IP0_low THEN IP0_add_5',
        'IF IP0_medium THEN IP0_add_5',
        'IF IP0_high THEN IP0_add_5',
        'IF IP0_very_high THEN IP0_add_5',
    ]),
    ('level_number', [
        'IF IP0_level1 THEN IP0_add_5',
        'IF IP0_level3 THEN IP0_add_5',
        'IF IP0_level5 THEN IP0_add_5',
    ]),
    ('mixed', [
        'IF SHORTSHOT_low AND IV0_low THEN IV0_add_2',
        'IF SHORTSHOT_high THEN IP0_add_5',
    ]),
    # ---- 提示层（advisory）场景：之前完全没覆盖 ----
    ('advisory_adjust', [
        'IF SHORTSHOT_low THEN IV0_adjust_请检查锁模力是否不合理',
    ]),
    ('advisory_popup', [
        'IF SHORTSHOT_low THEN IV0_popup_建议检查模具温度',
    ]),
    ('advisory_level', [
        'IF IV0_low THEN IV0_add_low',
    ]),
    # ---- 特异级场景（批 B 补的覆盖）：不同 specificity 的规则同组竞争 ----
    # 手算参照：s = ρ^(D-d) = [1.0, 0.5, 0.5, 0.25]（ρ=0.5）
    #   ⇒ 组内占比 = [0.444444, 0.222222, 0.222222, 0.111111]
    #   ⇒ 加权平均结论 = (2*1 + 4*0.5 + 6*0.5 + 8*0.25) / 2.25 = 9 / 2.25 = 4.0
    ('spec_mix_same_group', [
        ('IF IV0_low THEN IV0_add_2', 1),
        ('IF IV0_low THEN IV0_add_4', 2),
        ('IF IV0_low THEN IV0_add_6', 3),
        ('IF IV0_low THEN IV0_add_8', 4),
    ]),
    # 跨参数组：不同组的占比**各自**归一化到 1，互不稀释
    ('spec_mix_cross_group', [
        ('IF IP0_high THEN IP0_add_5', 1),
        ('IF IP0_high THEN IP0_add_15', 4),
        ('IF IV0_low THEN IV0_add_3', 3),
    ]),
]

# 【注意】**context 的工艺参数用算法命名空间**（与真实规则库、规则串同构）：
#    引擎内部自己把**业务字段名**译成算法名 ⇒ 快照脚本喂的必须是**引擎内部**那一侧
#    的形态，否则 ``infer`` 块与 ``activations`` 块会变成两套口径。
CONTEXTS = [
    ('ctx_low', {'feedback': {'defects': [{'keyword_name': 'SHORTSHOT', 'level': 'low'}]},
                 'process_parameter': {'IV0': 10.0, 'IP0': 20.0},
                 'iteration_trend': {'trend': 'stable'}}),
    ('ctx_high', {'feedback': {'defects': [{'keyword_name': 'SHORTSHOT', 'level': 'high'}]},
                  'process_parameter': {'IV0': 90.0, 'IP0': 180.0},
                  'iteration_trend': {'trend': 'stable'}}),
    ('ctx_mid', {'feedback': {'defects': [{'keyword_name': 'SHORTSHOT', 'level': 'medium'}]},
                 'process_parameter': {'IV0': 50.0, 'IP0': 100.0},
                 'iteration_trend': {'trend': 'stable'}}),
]

infer = {}
for sname, rules in SCENARIOS:
    for cname, ctx in CONTEXTS:
        repo = FakeRepo([mk(r) for r in rules])
        engine = FuzzyEngine(repository=repo)
        # 缺陷选取在调用方收敛一次（引擎只读结果，不再各自挑缺陷）
        ctx['feedback'] = select_defect(ctx.get('feedback') or {})
        recs = engine.recommend(ctx)
        key = '%s|%s' % (sname, cname)
        infer[key] = {
            'recs': [
                {
                    'param_name': r.param_name,
                    'direction': r.direction,
                    # 【注意】数值必须进快照：之前只记了 param_name / direction / reason，
                    #    ⇒ 快照对**推荐值量级**与**置信度**的任何变化都是瞎的，
                    #    批 B 的量级修正在这里完全看不见。
                    'current_value': _num_repr(
                        getattr(r, 'current_value', None)),
                    'recommended_value': _num_repr(
                        getattr(r, 'recommended_value', None)),
                    'confidence': _num_repr(getattr(r, 'confidence', None)),
                    'value': _num_repr(getattr(r, 'value', None)),
                    'level': getattr(r, 'level', None),
                    'reason': getattr(r, 'reason', None),
                    'rule': getattr(r, 'rule', None),
                }
                for r in recs
            ],
            'diagnostics': repr(getattr(engine, '_diagnostics', None)),
            'calls': repr(repo.calls),
        }
put('infer', infer)

# 逐规则激活度（tsk_inference 返回 (results, extra_dict)，
# results 元素 = (rule_str, group_weight, {param: value}, raw_activation)）
# 【注意】第 4 项（原始激活度）并非所有内核副本都有 —— 快照脚本要能在**旧副本**上跑，
#    故按元素长度自适应。
from process.algorithms.fuzzy.fuzzy_core.models.nets import NumTskRuleNet  # noqa: E402

# net 签名自适应：两种形态都支持 ——
#   (rule_array, keyword_array, priority_array)
#   (rules: List[NumTskRule], keywords: List[KeywordProfile])
# 快照必须在**同一份脚本**里跨内核版本跑 ⇒ 按签名探测分支。
_NET_HAS_PRIORITY_ARG = (
    len(inspect.signature(NumTskRuleNet.__init__).parameters) >= 4)

# 内核契约探测：`RuleProfile` 有没有 `effectiveness` 字段（Q11 新增）。
# 【注意】旧内核副本没有该字段 ⇒ 有效性探针必须跳过（否则构造时报 TypeError）。
_HAS_EFFECTIVENESS = (
    'effectiveness' in inspect.signature(RuleProfile.__init__).parameters)


def _eff_kw(effectiveness):
    """旧内核的 `RuleProfile` 没有 `effectiveness` 字段 ⇒ 不传该参数。"""
    if not _HAS_EFFECTIVENESS:
        return {}
    return {'effectiveness': effectiveness}


def _has_check_conclusion(rule_str: str) -> bool:
    """规则结论里有没有检查/弹窗类（`X_adjust_提示语` / `X_popup_xxx`）。

    【注意】这道闸在**生产路径**上由分类层负责：
      - 第 4 层 filter 判为提示类，根本不进数值层
      - 旧副本内核：由数值层网络自己挡（`NumTskRuleNet._is_check_rule`）

    本探针是**直接构造 net**（绕过了分类层）⇒ 必须自己复刻这道闸，
    否则测的是「net 收到了非法输入」—— 那是分类层的职责，不是 net 的。

    【注意】该闸在**改造前**是 net 内部行为，对 net 的可见效果与「提前挡掉」完全
    一致（不占下标、不进矩阵、不进 extra_dict）⇒ 两侧探针同口径。
    """
    for sol in parse_rule(rule_str)['solutions']:
        if sol.get('action') in ('adjust', 'popup'):
            return True
    return False


def make_numtsk_net(rule_strs, keywords, priorities=None, effectivenesses=None):
    """按当前 net 的签名构造数值层网络（两侧通用，语义一致）。

    【注意】只喂「数值层该收」的规则（见 `_has_check_conclusion`）。
    【注意】`rule_strs` 元素可以是：
       - 规则串
       - `(规则串, specificity)` 二元组（批 B 补的特异级覆盖用）
       - `(规则串, specificity, priority)` 三元组（逐条 priority 覆盖用）
       - `(规则串, specificity, priority, effectiveness)` 四元组（Q11 探针用）
    """
    kept = []
    for idx, item in enumerate(rule_strs):
        p = 1.0 if priorities is None else priorities[idx]
        e = 1.0 if effectivenesses is None else effectivenesses[idx]
        if isinstance(item, (tuple, list)):
            rule_str, specificity = item[0], int(item[1])
            if len(item) > 2:
                p = float(item[2])
            if len(item) > 3:
                e = float(item[3])
        else:
            rule_str, specificity = item, 4
        if _has_check_conclusion(rule_str):
            continue
        kept.append((rule_str, specificity, p, e))
    kept_strs = [k[0] for k in kept]
    kept_prios = [k[2] for k in kept]
    if _NET_HAS_PRIORITY_ARG:
        # 旧签名：优先级走外部数组
        return NumTskRuleNet(
            [{'rule_description': s} for s in kept_strs],
            [dict(k) for k in keywords],
            list(kept_prios),
        )
    # 新签名：优先级/有效性走规则档案（rule.profile.*）
    rules = [
        NumTskRule(
            RuleProfile(rule_description=s, priority=p, specificity=spec,
                        **_eff_kw(e)),
            parse_rule(s))
        for s, spec, p, e in kept
    ]
    return NumTskRuleNet(rules, list(keywords))


act = {}
for sname, rules in SCENARIOS:
    for pri in (1.0, 3.0, 10.0):
        for cname, ctx in CONTEXTS:
            key = '%s|%.1f|%s' % (sname, pri, cname)
            try:
                net = make_numtsk_net(rules, KEYWORDS, [pri] * len(rules))
                results, extra = net.tsk_inference(ctx['process_parameter'])
                act[key] = {
                    'results': [
                        (str(r[0]), _num_repr(r[1]), _num_dict_repr(r[2]))
                        + ((_num_repr(r[3]),) if len(r) > 3 else ())
                        for r in results
                    ],
                    'extra': repr(extra),
                }
            except Exception as e:
                act[key] = '%s: %s' % (type(e).__name__, e)
put('activations', act)

# ---------------- 5. Q11 口径探针 ----------------
# 【注意】上面的 activations 场景里**所有规则同 priority** ⇒ 归一化时 priority
#   在分子分母中约掉 ⇒ 那块快照**看不见** priority 口径的变化。
#   这里专门构造「组内 priority / effectiveness 不同」的场景，把权重钉住。
#
# 两条规则输出同一参数（IP0_add_5）⇒ 同组竞争 ⇒ 归一化后组内权重之和为 1。
PRIORITY_PROBE = [
    ('IF IP0_high THEN IP0_add_5', 4, 5.0),
    ('IF IP0_low THEN IP0_add_5', 4, 1.0),
]
# 有效性探针：priority 相同、effectiveness 取 0.2 / 0.9
EFFECTIVENESS_PROBE = [
    ('IF IP0_high THEN IP0_add_5', 4, 1.0, 0.2),
    ('IF IP0_low THEN IP0_add_5', 4, 1.0, 0.9),
]


def _probe_block(items):
    """跑一组探针规则，返回各 context 的激活度快照。"""
    out = {}
    for cname, ctx in CONTEXTS:
        try:
            net = make_numtsk_net(items, KEYWORDS)
            results, extra = net.tsk_inference(ctx['process_parameter'])
            out[cname] = {
                'results': [
                    (str(r[0]), _num_repr(r[1]), _num_dict_repr(r[2]))
                    + ((_num_repr(r[3]),) if len(r) > 3 else ())
                    for r in results
                ],
                'extra': repr(extra),
            }
        except Exception as e:
            out[cname] = '%s: %s' % (type(e).__name__, e)
    return out


put('priority_gradient', _probe_block(PRIORITY_PROBE))
if _HAS_EFFECTIVENESS:
    put('effectiveness_gradient', _probe_block(EFFECTIVENESS_PROBE))
else:
    put('effectiveness_gradient', 'SKIP: 内核无 effectiveness 字段')

# ---------------- 6. Q12 口径探针（来源可追溯）----------------
# 【注意】**来源信息只标注、不参与计算** ⇒ 本探针只查「来源有没有带出来」，
#   **不查数值**（数值由上面的 activations / *_gradient 探针负责）。
#
# 契约探测：`RuleProfile` 有没有 `rule_source` / `confidence` 字段（Q12 新增）。
# 【注意】旧内核副本没有这两个字段 ⇒ 来源探针必须跳过（否则构造时报 TypeError）。
_HAS_SOURCE_META = (
    'rule_source' in inspect.signature(RuleProfile.__init__).parameters
    and 'confidence' in inspect.signature(RuleProfile.__init__).parameters)


def _source_kw(rule_source, confidence):
    """旧内核的 `RuleProfile` 没有来源字段 ⇒ 不传该参数。"""
    if not _HAS_SOURCE_META:
        return {}
    return {'rule_source': rule_source, 'confidence': confidence}


# 两条同组规则：一条挖掘来源（带实测置信度），一条人工来源（**无实测指标**）
SOURCE_PROBE = [
    ('IF IP0_high THEN IP0_add_5', 4, 1.0, 1.0, ('rule_miner', 0.87)),
    ('IF IP0_low THEN IP0_add_5', 4, 1.0, 1.0, ('expert', None)),
]


def _source_probe_block(items):
    """跑一组带来源标注的探针规则，返回各 context 的来源元信息快照。"""
    out = {}
    for cname, ctx in CONTEXTS:
        try:
            rules = [
                NumTskRule(
                    RuleProfile(rule_description=s, priority=p, specificity=spec,
                                **_eff_kw(e), **_source_kw(src, conf)),
                    parse_rule(s))
                for s, spec, p, e, (src, conf) in items
            ]
            net = NumTskRuleNet(rules, list(KEYWORDS))
            results, extra = net.tsk_inference(ctx['process_parameter'])
            out[cname] = {
                'sources': [
                    (str(r[0]), repr(r[4]) if len(r) > 4 else 'NO_SOURCE')
                    for r in results
                ],
                'extra': repr(extra),
            }
        except Exception as e:
            out[cname] = '%s: %s' % (type(e).__name__, e)
    return out


if _HAS_SOURCE_META:
    put('source_meta', _source_probe_block(SOURCE_PROBE))
else:
    put('source_meta', 'SKIP: 内核无 rule_source / confidence 字段')

with open(OUT, 'w', encoding='utf-8') as f:
    json.dump(snap, f, ensure_ascii=False, sort_keys=True, indent=1)

print('快照已生成: %s' % OUT)
print('  gauss_face  = %d 项' % snap['gauss_face_count'])
print('  tri_face    = %d 项' % snap['tri_face_count'])
print('  defuzz_face = %d 项' % snap['defuzz_face_count'])
print('  infer       = %d 个场景' % len(snap['infer']))
print('  activations = %d 组' % len(snap['activations']))
print('  priority_gradient = %d 组' % len(snap['priority_gradient']))
print('  source_meta       = %d 组' % len(snap['source_meta']))
