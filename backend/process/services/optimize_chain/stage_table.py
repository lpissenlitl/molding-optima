"""**阶段表** —— 缺陷码 → 调机阶段的映射、阶段推进顺序、按阶段排序。

**阶段表是业务概念模型** —— 表达各段在定什么，不作旋钮归属或调机动作的判据；
旋钮与方向由规则库和第 2 层场景层按缺陷码独立识别。

本模块只提供**两类操作** —— 「查某个缺陷属哪一段」与「按段序重排缺陷」。
调用方**按需导入**用到的符号即可，本模块不转发、不 re-export。

零 ORM、零 Django（本模块只认裸 dict）。
"""

from typing import Any, List, Mapping, Optional, Sequence, Tuple


# ===========================================================================
# 阶段模型 —— 阶段 = 调机工序（注射段 / 保压段 / 外观段）
# ===========================================================================
#
# 三个阶段按调机推进次序排列 ⇒ 阶段码见 :data:`STAGE_ORDER`：
#
# - **S1 注射段** —— 定充填量，两侧都在这里：``SHORTSHOT`` 没打满，
#   ``FLASH`` 充填过量，型腔压力超出模具强度 ⇒ 薄弱处溢料。
# - **S2 保压段** —— 定尺寸：``SHRINKAGE`` / ``UNDERSIZE`` 收缩没被补偿，
#   ``OVERSIZE`` 补料超过冷却收缩需要，``WARPING`` 收缩 / 冷却不均。
# - **S3 外观段** —— 表面、模具与熔体侧的现象。
#
# 各段现象互不重叠 ⇒ 一个缺陷码只属一段。
#
# - **未知缺陷码不臆造归属** —— 归 ``UNKNOWN_STAGE``（排末位），既不塞进已知阶段，
#   也不丢。


#: 阶段优先级（**升序 = 推进顺序**）：``injection`` 注射段 → ``packing``
#: 保压段 → ``appearance`` 外观段。
#:
#: ``packing`` 取注塑行业标准术语 packing phase，指保压 / 压实段；不用 ``holding``，
#: 避与**参数分组名** ``holding`` 及参数名前缀 ``hold_pres_1`` / ``hold_t_1`` 混。
STAGE_ORDER: Tuple[str, ...] = ('injection', 'packing', 'appearance')

#: 未知缺陷码的兜底阶段（排在所有已知阶段之后）。
UNKNOWN_STAGE: str = 'unknown'

#: 缺陷码 → 阶段，各段现象互不重叠，一个码只属一段。
#:
#: **S1 注射段** —— 定充填量，两侧都在这里：``SHORTSHOT`` 没打满；
#: ``FLASH`` 充填过量，型腔压力超出模具强度 ⇒ 薄弱处溢料。
#:
#: **S2 保压段** —— 定尺寸：``SHRINKAGE`` / ``UNDERSIZE`` 收缩没被补偿；
#: ``OVERSIZE`` 补料超过冷却收缩需要；``WARPING`` 收缩 / 冷却不均。
#:
#: **S3 外观段** —— 表面、模具与熔体侧的现象。
#:
#: **S1 的终点 = 充填到需要保压补缩的状态** —— 剩下的收缩靠保压在浇口
#: 冻结前补进去，体积收缩必然，可见缩痕不一定。
DEFECT_STAGE_MAP: Mapping[str, str] = {
    # —— S1 注射段：定充填量 ——
    'SHORTSHOT': 'injection',    # 没打满，充填量不足
    'FLASH': 'injection',        # 充填过量，型腔压力超出模具强度
    # —— S2 保压段：定尺寸 ——
    'SHRINKAGE': 'packing',      # 收缩没被补偿，尺寸不足
    'UNDERSIZE': 'packing',      # 尺寸偏小
    'WARPING': 'packing',        # 收缩 / 冷却不均
    'OVERSIZE': 'packing',       # 补料超过冷却收缩需要，尺寸过头
    # —— S3 外观段：表面质量 ——
    'WATERRIPPLE': 'appearance',
    'GASVEINS': 'appearance',
    'TOPWHITE': 'appearance',
    'HARDDEMOLDING': 'appearance',
    'ABERRATION': 'appearance',
    'WELDLINE': 'appearance',
    'AIRTRAP': 'appearance',
    'MATERIALFLOWER': 'appearance',
    'BURN': 'appearance',
    'GATEMARK': 'appearance',
    'SHADING': 'appearance',
}


def stage_of_defect(defect_code: Optional[str]) -> str:
    """返回缺陷码对应的阶段码；未知或空 ⇒ :data:`UNKNOWN_STAGE`。"""
    return DEFECT_STAGE_MAP.get(str(defect_code or ''), UNKNOWN_STAGE)


def _stage_rank(stage: str) -> int:
    """返回阶段码的推进次序；未知阶段排**末位**。"""
    try:
        return STAGE_ORDER.index(stage)
    except ValueError:
        return len(STAGE_ORDER)


def sort_defects_by_stage(
    defects: Sequence[Any],
) -> List[Tuple[int, Any]]:
    """返回按阶段优先级排序的 ``[(原始下标, 缺陷项), ...]``。

    - 阶段顺序见 :data:`STAGE_ORDER`；
    - **同阶段内保持原始顺序**（稳定排序 —— 同阶段缺陷的先后是用户的判断，不改）；
    - 无 ``keyword_name`` 的项与未知缺陷码归末位（**不丢**，交给选取环节跳过）。

    段序只表达**调机推进顺序**，不是缺陷紧急度。

    返回**原始下标**，留痕里的 ``index`` 要能指回用户提交的那一项。
    """
    decorated: List[Tuple[int, int, Any]] = []
    for index, item in enumerate(defects or ()):
        code = item.get('keyword_name') if isinstance(item, Mapping) else None
        decorated.append((_stage_rank(stage_of_defect(code)), index, item))
    decorated.sort(key=lambda row: (row[0], row[1]))
    return [(index, item) for _, index, item in decorated]
