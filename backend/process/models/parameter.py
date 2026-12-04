"""工艺参数模型。
"""

from django.conf import settings
from django.db import models
from django.db.models import Max
from django.utils import timezone

from extensions.models import BusinessBaseModel


class ProcessParameter(BusinessBaseModel):
    """工艺参数 - 隶属 ProcessCondition 的具体参数。

    字段命名参考 molding-expert（inj_spd_1, inj_pres_1, hold_pres_1 等）。

    版本管理：
    - parent_param: 自关联，父子关系构成调机树；父指向哪个模次由业务指定，
      **不由 seq_idx 推导**（树有分支，父未必是上一模）
    - seq_idx: 模次序号，同一 condition 内全局递增（存储形态是 list）。
      用于指认「第几模」，也可按模次定位 parameter
    - param_source: 标记参数来源（手动/AI/设备同步等）
    - change_note: 人工写的调整说明，选填

    工艺档案侧的版本关系：
    - 同一 condition 下的多条 parameter 构成该档案的版本时间轴，每条都是合格工艺
    - 链首（该 condition 下 seq_idx 最小的一条）的 parent_param 可跨 condition，
      指向建档来源（调机结果 / 移植源 / 派生源档案）；非链首的 parent_param
      指向同一 condition 的上一版
    - 判据：parent_param 所属 condition 与自身相同即版本链，不同即建档血缘
    """

    process_condition = models.ForeignKey(
        "ProcessCondition",
        on_delete=models.CASCADE,
        verbose_name="所属条件",
        related_name="process_parameters",
    )

    # --- 基本信息 ---
    # 格式: PP-{YYYYMMDD}-{HHMMSS}-{NNN}，由 save() 自动生成（系统生成字段）
    #   - YYYYMMDD-HHMMSS：创建时刻（用户可读，也天然具备时间排序性）
    #   - NNN：同一租户同一秒内的递增序号（并发兜底 ⇒ 租户内唯一）
    # 语义：这是面向用户的业务编号；数据库主键 id 不面向用户展示。
    parameter_no = models.CharField(
        null=True, blank=True,
        max_length=50,
        verbose_name="工艺参数编号",
    )

    PARAMETER_SOURCE_CHOICES = [
        ('unknown', '未知'),
        ('manual', '手工录入'),
        ('import', '外部导入'),
        ('algorithm_init', '算法初始化'),
        ('system_inferred', '系统推理'),
        ('manual_adjusted', '人工调整'),
        ('equipment_sync', '设备同步'),
        ('template_copy', '模板复制'),
        ('ai_recommended', 'AI 推荐'),
        ('process_transplant', '工艺移植'),
    ]
    param_source = models.CharField(
        max_length=20,
        choices=PARAMETER_SOURCE_CHOICES,
        default="unknown",
        verbose_name="参数来源",
    )

    # --- 版本关系 ---
    parent_param = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="children",
        verbose_name="父版本",
        help_text="""
        上一版来源。
        - 同一 condition 内：指向本档案的上一版（版本时间轴的上一节点）
        - 链首（该 condition 下 seq_idx 最小的一条）：可跨 condition 指向建档来源
          （调机结果 / 移植源 / 派生源档案），为空表示无外部源头
        """,
    )

    seq_idx = models.IntegerField(
        null=True, blank=True,
        verbose_name="序列序号",
        default=0,
    )

    # --- 调整说明 ---
    # 人工填写的版本变更说明，选填；变更摘要（哪些字段变了）由服务层与上一版实时比对，不落库。
    change_note = models.TextField(
        null=True, blank=True,
        verbose_name="调整说明",
    )

    # --- 注射参数 (6段) ---
    inj_stg = models.IntegerField(null=True, blank=True, verbose_name="注射段数 1-6")

    inj_spd_1 = models.FloatField(null=True, blank=True, verbose_name="一段注射速度")
    inj_spd_2 = models.FloatField(null=True, blank=True, verbose_name="二段注射速度")
    inj_spd_3 = models.FloatField(null=True, blank=True, verbose_name="三段注射速度")
    inj_spd_4 = models.FloatField(null=True, blank=True, verbose_name="四段注射速度")
    inj_spd_5 = models.FloatField(null=True, blank=True, verbose_name="五段注射速度")
    inj_spd_6 = models.FloatField(null=True, blank=True, verbose_name="六段注射速度")

    inj_pres_1 = models.FloatField(null=True, blank=True, verbose_name="一段注射压力")
    inj_pres_2 = models.FloatField(null=True, blank=True, verbose_name="二段注射压力")
    inj_pres_3 = models.FloatField(null=True, blank=True, verbose_name="三段注射压力")
    inj_pres_4 = models.FloatField(null=True, blank=True, verbose_name="四段注射压力")
    inj_pres_5 = models.FloatField(null=True, blank=True, verbose_name="五段注射压力")
    inj_pres_6 = models.FloatField(null=True, blank=True, verbose_name="六段注射压力")

    inj_pos_1 = models.FloatField(null=True, blank=True, verbose_name="一段注射位置")
    inj_pos_2 = models.FloatField(null=True, blank=True, verbose_name="二段注射位置")
    inj_pos_3 = models.FloatField(null=True, blank=True, verbose_name="三段注射位置")
    inj_pos_4 = models.FloatField(null=True, blank=True, verbose_name="四段注射位置")
    inj_pos_5 = models.FloatField(null=True, blank=True, verbose_name="五段注射位置")
    inj_pos_6 = models.FloatField(null=True, blank=True, verbose_name="六段注射位置")

    inj_t = models.FloatField(null=True, blank=True, verbose_name="注射时间")
    inj_dly_t = models.FloatField(null=True, blank=True, verbose_name="注射延时")

    # --- VP 切换参数 ---
    vps_mode = models.IntegerField(null=True, blank=True, verbose_name="VP切换模式")
    vps_pos = models.FloatField(null=True, blank=True, verbose_name="VP切换位置")
    vps_t = models.FloatField(null=True, blank=True, verbose_name="VP切换时间")
    vps_pres = models.FloatField(null=True, blank=True, verbose_name="VP切换压力")
    vps_spd = models.FloatField(null=True, blank=True, verbose_name="VP切换速度")

    # --- 保压参数 (5段) ---
    hold_stg = models.IntegerField(null=True, blank=True, verbose_name="保压段数 1-5")

    hold_pres_1 = models.FloatField(null=True, blank=True, verbose_name="一段保压压力")
    hold_pres_2 = models.FloatField(null=True, blank=True, verbose_name="二段保压压力")
    hold_pres_3 = models.FloatField(null=True, blank=True, verbose_name="三段保压压力")
    hold_pres_4 = models.FloatField(null=True, blank=True, verbose_name="四段保压压力")
    hold_pres_5 = models.FloatField(null=True, blank=True, verbose_name="五段保压压力")

    hold_spd_1 = models.FloatField(null=True, blank=True, verbose_name="一段保压速度")
    hold_spd_2 = models.FloatField(null=True, blank=True, verbose_name="二段保压速度")
    hold_spd_3 = models.FloatField(null=True, blank=True, verbose_name="三段保压速度")
    hold_spd_4 = models.FloatField(null=True, blank=True, verbose_name="四段保压速度")
    hold_spd_5 = models.FloatField(null=True, blank=True, verbose_name="五段保压速度")

    hold_t_1 = models.FloatField(null=True, blank=True, verbose_name="一段保压时间")
    hold_t_2 = models.FloatField(null=True, blank=True, verbose_name="二段保压时间")
    hold_t_3 = models.FloatField(null=True, blank=True, verbose_name="三段保压时间")
    hold_t_4 = models.FloatField(null=True, blank=True, verbose_name="四段保压时间")
    hold_t_5 = models.FloatField(null=True, blank=True, verbose_name="五段保压时间")

    # --- 冷却参数 ---
    cool_t = models.FloatField(null=True, blank=True, verbose_name="冷却时间")

    # --- 熔胶参数 (4段) ---
    met_stg = models.IntegerField(null=True, blank=True, verbose_name="熔胶段数 1-4")

    met_pres_1 = models.FloatField(null=True, blank=True, verbose_name="一段熔胶压力")
    met_pres_2 = models.FloatField(null=True, blank=True, verbose_name="二段熔胶压力")
    met_pres_3 = models.FloatField(null=True, blank=True, verbose_name="三段熔胶压力")
    met_pres_4 = models.FloatField(null=True, blank=True, verbose_name="四段熔胶压力")

    met_rot_spd_1 = models.FloatField(null=True, blank=True, verbose_name="一段螺杆转速")
    met_rot_spd_2 = models.FloatField(null=True, blank=True, verbose_name="二段螺杆转速")
    met_rot_spd_3 = models.FloatField(null=True, blank=True, verbose_name="三段螺杆转速")
    met_rot_spd_4 = models.FloatField(null=True, blank=True, verbose_name="四段螺杆转速")

    met_back_pres_1 = models.FloatField(null=True, blank=True, verbose_name="一段背压")
    met_back_pres_2 = models.FloatField(null=True, blank=True, verbose_name="二段背压")
    met_back_pres_3 = models.FloatField(null=True, blank=True, verbose_name="三段背压")
    met_back_pres_4 = models.FloatField(null=True, blank=True, verbose_name="四段背压")

    met_pos_1 = models.FloatField(null=True, blank=True, verbose_name="一段熔胶位置")
    met_pos_2 = models.FloatField(null=True, blank=True, verbose_name="二段熔胶位置")
    met_pos_3 = models.FloatField(null=True, blank=True, verbose_name="三段熔胶位置")
    met_pos_4 = models.FloatField(null=True, blank=True, verbose_name="四段熔胶位置")

    # --- 松退参数 ---
    pre_met_decomp_mode = models.IntegerField(null=True, blank=True, verbose_name="熔胶前松退模式")
    pre_met_decomp_pres = models.FloatField(null=True, blank=True, verbose_name="熔胶前松退压力")
    pre_met_decomp_spd = models.FloatField(null=True, blank=True, verbose_name="熔胶前松退速度")
    pre_met_decomp_t = models.FloatField(null=True, blank=True, verbose_name="熔胶前松退时间")
    pre_met_decomp_dist = models.FloatField(null=True, blank=True, verbose_name="熔胶前松退距离")

    pst_met_decomp_mode = models.IntegerField(null=True, blank=True, verbose_name="熔胶后松退模式")
    pst_met_decomp_pres = models.FloatField(null=True, blank=True, verbose_name="熔胶后松退压力")
    pst_met_decomp_spd = models.FloatField(null=True, blank=True, verbose_name="熔胶后松退速度")
    pst_met_decomp_t = models.FloatField(null=True, blank=True, verbose_name="熔胶后松退时间")
    pst_met_decomp_dist = models.FloatField(null=True, blank=True, verbose_name="熔胶后松退距离")

    met_lim_t = models.FloatField(null=True, blank=True, verbose_name="熔胶延时")
    met_end_pos = models.FloatField(null=True, blank=True, verbose_name="熔胶终止位置")

    # --- 料筒温度参数（10 档：第 1 档喷嘴 + 料筒 1~9 段）---
    brl_temp_stg = models.IntegerField(null=True, blank=True, verbose_name="料筒温度档数 1-10")
    noz_temp = models.FloatField(null=True, blank=True, verbose_name="喷嘴温度")
    brl_temp_1 = models.FloatField(null=True, blank=True, verbose_name="一段料筒温度")
    brl_temp_2 = models.FloatField(null=True, blank=True, verbose_name="二段料筒温度")
    brl_temp_3 = models.FloatField(null=True, blank=True, verbose_name="三段料筒温度")
    brl_temp_4 = models.FloatField(null=True, blank=True, verbose_name="四段料筒温度")
    brl_temp_5 = models.FloatField(null=True, blank=True, verbose_name="五段料筒温度")
    brl_temp_6 = models.FloatField(null=True, blank=True, verbose_name="六段料筒温度")
    brl_temp_7 = models.FloatField(null=True, blank=True, verbose_name="七段料筒温度")
    brl_temp_8 = models.FloatField(null=True, blank=True, verbose_name="八段料筒温度")
    brl_temp_9 = models.FloatField(null=True, blank=True, verbose_name="九段料筒温度")

    def save(self, *args, **kwargs):
        if self.pk is None:
            # 自动分配 seq_idx
            last_idx = ProcessParameter.all_objects.filter(
                process_condition=self.process_condition
            ).aggregate(Max('seq_idx'))['seq_idx__max'] or 0
            self.seq_idx = last_idx + 1
            # 自动分配 parameter_no（系统生成字段，与 seq_idx 同机制）
            # 已显式指定编号的（如 demo 种子数据）不覆盖
            if not self.parameter_no:
                self.parameter_no = self._generate_parameter_no(self.company_id)
        super().save(*args, **kwargs)

    @classmethod
    def _to_local(cls, at):
        """转本地时间：naive 直接返回；aware 按 TIME_ZONE 转换。"""
        if settings.USE_TZ and timezone.is_aware(at):
            return timezone.localtime(at)
        return at

    @classmethod
    def parameter_no_prefix(cls, at) -> str:
        """编号前缀：PP-{YYYYMMDD}-{HHMMSS}-

        `at` 可以是当前时刻，也可以是历史时刻（回填时用记录的 created_at）
        """
        local = cls._to_local(at)
        return f"PP-{local:%Y%m%d}-{local:%H%M%S}-"

    @classmethod
    def build_parameter_no(cls, at, seq: int) -> str:
        """按时刻 + 序号拼出编号：PP-{YYYYMMDD}-{HHMMSS}-{NNN}。"""
        return f"{cls.parameter_no_prefix(at)}{seq:03d}"

    @classmethod
    def used_parameter_seqs(cls, company_id, prefix: str) -> set:
        """查该租户下已占用该编号前缀的序号集合。

        含软删记录（all_objects）：编号一经分配不回收，避免同号指向两条历史数据。
        """
        used = cls.all_objects.filter(
            company_id=company_id,
            parameter_no__startswith=prefix,
        ).values_list('parameter_no', flat=True)
        seqs = set()
        for no in used:
            tail = no.rsplit('-', 1)[-1]
            if tail.isdigit():
                seqs.add(int(tail))
        return seqs

    @classmethod
    def _generate_parameter_no(cls, company_id=None) -> str:
        """生成下一个可用编号（新建轮次时调用）。

        - YYYYMMDD-HHMMSS = 创建时刻（用户可读，且天然按时间排序）
        - NNN = 同一租户同一秒内的递增序号（并发兜底 ⇒ 租户内唯一）

        为什么是租户内唯一而非全局唯一：跨租户数据互相不可见，允许重号不影响唯一性语义，
        而全局序列在多租户 / 分库下更难保证。
        """
        now = cls._to_local(timezone.now())
        prefix = cls.parameter_no_prefix(now)
        used = cls.used_parameter_seqs(company_id, prefix)
        seq = (max(used) + 1) if used else 1
        return cls.build_parameter_no(now, seq)

    class Meta:
        verbose_name = "工艺参数"
        verbose_name_plural = "工艺参数"
        indexes = [
            # 编号生成按「租户 + 编号前缀」查已用序号，需索引避免全表扫描
            models.Index(fields=['company_id', 'parameter_no'], name='proc_param_company_no_idx'),
        ]
