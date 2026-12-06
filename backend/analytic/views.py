"""
molding-optima analytic 视图（聚合分析）

聚合分析接口（实时查询，按业务域拆分，便于后续扩展）：
- /api/analytic/process-statistics/        → 工艺统计聚合（trend + origin）
- /api/analytic/effect-metrics/           → 调机效果度量（采纳率 / 收敛轮次 /
                                             缺陷分布 / 规则来源 / 挖掘规则有效性）
- /api/analytic/machine-statistics/        → 机器利用率（待扩展）
- /api/analytic/alarm-statistics/          → 报警趋势（待扩展）
- /api/analytic/quality-statistics/        → 缺陷分布（待扩展）

命名说明：app 名用 analytic —— 跨模块聚合分析，不属于工艺 CRUD 范畴；
        避免与前端 UI 视图（views/dashboard）混淆；无 -s 后缀符合项目命名习惯。
"""
from typing import Optional

from django.utils.decorators import method_decorator

from identity.decorators import require_login
from extensions.views import BaseView

from analytic.services import effect_metrics, statistics


#: 效果度量的默认窗口天数
DEFAULT_METRIC_DAYS = 30
#: 效果度量的窗口天数上限（防止一次拉全表）
MAX_METRIC_DAYS = 365


def _parse_days(raw: Optional[str]) -> int:
    """天数参数 —— **越界/非法一律夹回合法区间**，不报错。

    【为什么不用 400】：这是看板的展示参数，输错一个值不该让整个页面挂掉
      ⇒ 回落到默认窗口比抛错更实用。
    """
    try:
        days = int(raw) if raw else DEFAULT_METRIC_DAYS
    except (TypeError, ValueError):
        return DEFAULT_METRIC_DAYS
    return max(1, min(days, MAX_METRIC_DAYS))


class ProcessStatisticsView(BaseView):
    """工艺统计聚合（近 30 天趋势 + 起源类型分布）。

    GET /api/analytic/process-statistics/

    业务说明：
    - 一次返回 dashboard 全部图表所需数据，避免前端 N+1 查询
    - 多租户隔离：按当前用户 company_id 过滤
    - 数据来源：ProcessCondition（trend / origin_type）
    """

    @method_decorator(require_login)
    def get(self, request):
        return statistics.get_process_statistics(
            company_id=request.user.company_id,
            days=30,
        )


class EffectMetricsView(BaseView):
    """调机效果度量聚合（采纳率 / 收敛轮次 / 缺陷分布 / 规则来源 / 挖掘规则有效性）。

    GET /api/analytic/effect-metrics/?days=30

    业务说明：
    - 回答「这个月系统帮我们省了几轮试模、建议采纳率多少」—— P1-6 的验收标准
    - **核心指标**是「挖掘规则参与轮次的变差率」：直接回答
      「挖出来的规则到底有多大用」
    - 多租户隔离：按当前用户 company_id 过滤
    - 口径全部在 `analytic/services/effect_metrics.py` 里（唯一真相源）

    【注意】比率字段在**无样本时为 null**（不是 0）—— 0% 会被读成「最差」
    """

    @method_decorator(require_login)
    def get(self, request):
        return effect_metrics.get_effect_metrics(
            company_id=request.user.company_id,
            days=_parse_days(request.GET.get('days')),
        )