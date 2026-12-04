"""keyword 列表接口 category 过滤护栏（连真实 DB）。

钉住 ``GET /api/processes/rules/keywords/`` 的 category 查询契约：

- 不传 category ⇒ 仍是全量（旧行为不变）
- 传 category ⇒ 只返回该类，类别纯净
- 精确匹配 ⇒ ``defect`` 与 ``defect_position`` 互不混入
- 三类条数之和 == 全量条数（没有落到三类之外的关键词）

**为什么是 ``verify_`` 而不是 ``test_``**：仓库未启用 pytest-django
⇒ pytest 用例访问 DB 会被拦 ⇒ 连库的检查一律走本脚本（自带收集器 + 退出码）。

运行：
  cd backend
  ..\.venv\Scripts\python.exe tests/guards/verify_keyword_category.py
"""
import os
import sys
from pathlib import Path

import django

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "_moldx.settings")
django.setup()

from process.services import rule as rule_service  # noqa: E402

CATEGORIES = ("parameter", "defect", "defect_position")
PAGE_SIZE = 1000


def _list(category=None):
    """按可选 category 拉取 keyword 列表，返回（条目，总数）。"""
    result = rule_service.get_list_of_rule_keyword(
        category=category, page_no=1, page_size=PAGE_SIZE,
    )
    return result["items"], result["total"]


def _case_no_filter_keeps_all():
    """A1 不传 category ⇒ 仍是全量（旧行为不变）。"""
    _, total = _list()
    if total == 0:
        raise AssertionError("DB 里没有 keyword（需先跑 init_demo）")
    print(f"[A1] 不传 category 返回全量 OK（{total} 条）")


def _case_category_is_exclusive():
    """A2 传 category ⇒ 只返回该类。"""
    for category in CATEGORIES:
        items, total = _list(category)
        if total != len(items):
            raise AssertionError(f"{category} 的 total({total}) 与条数({len(items)}) 不一致")
        wrong = [k for k in items if k.get("category") != category]
        if wrong:
            raise AssertionError(f"{category} 里混入了 {len(wrong)} 条其它类别")
        print(f"[A2] category={category} 过滤后 {total} 条，类别纯净 OK")


def _case_defect_excludes_position():
    """A3 defect 与 defect_position 精确区分（互不混入）。"""
    defects, _ = _list("defect")
    positions, _ = _list("defect_position")
    overlap = (
        {k["keyword_name"] for k in defects}
        & {k["keyword_name"] for k in positions}
    )
    if overlap:
        raise AssertionError(f"defect 与 defect_position 存在交集：{overlap}")
    print(
        f"[A3] defect({len(defects)}) 与 defect_position({len(positions)}) 无交集 OK"
    )


def _case_sum_equals_all():
    """A4 三类条数之和 == 全量条数（没有落到三类之外的关键词）。"""
    _, total = _list()
    summed = 0
    for category in CATEGORIES:
        _, count = _list(category)
        summed += count
    if summed != total:
        raise AssertionError(f"三类合计 {summed} != 全量 {total}（存在未归类的关键词）")
    print(f"[A4] 三类合计 {summed} == 全量 {total} OK")


def main():
    print("=" * 70)
    print("keyword 列表 category 过滤验证（连真实 DB）")
    print("=" * 70)

    _case_no_filter_keeps_all()
    _case_category_is_exclusive()
    _case_defect_excludes_position()
    _case_sum_equals_all()

    print("\n=== verify_keyword_category PASSED ===")
    return True


if __name__ == "__main__":
    ok = main()
    sys.exit(0 if ok else 1)
