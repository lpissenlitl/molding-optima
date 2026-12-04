"""工艺条件模型。
"""

from django.db import models

from extensions.models import BusinessBaseModel


class ProcessCondition(BusinessBaseModel):
    """工艺条件 - 工艺条件主表。

    一条记录对应一组"工艺事件"（参数录入、变更、优化等），
    必须包含模具/机器/材料等上下文。

    设计原则：
    - 每个 ProcessCondition 对应某一射的工艺
    - 多射场景通过 shot_index + injection_index 区分
    """

    # --- 状态信息 ---
    # draft: 草稿 | active: 使用中 | archived: 已归档
    # 注：draft 是业务代码创建工艺条件时的默认状态
    # （service 层 condition.create_condition / parameter_initialize 均写入 "draft"），
    # 不可省略，否则 get_status_display() 与 admin 筛选会直接显示裸英文 draft。
    STATUS_CHOICES = [
        ('draft', '草稿'),
        ('active', '使用中'),
        ('archived', '已归档'),
    ]
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        null=True, blank=True,
        verbose_name="状态",
    )

    # --- 基本信息 ---
    # 格式: PC-{YYYYMM}-{NNNN}，由 service 层自动生成
    condition_no = models.CharField(null=True, blank=True, max_length=50, verbose_name="工艺条件编号")

    PROCESS_CONDITION_ORIGIN_CHOICES = [
        ('manual_creation', '手工新建'),
        ('template_based', '基于模板'),
        ('ai_recommendation', 'AI 推荐启动'),
        ('doe_experiment', '实验设计（DOE）'),
        ('legacy_import', '历史工艺导入'),
        ('equipment_capture', '设备参数捕获'),
        ('process_transplant', '工艺移植'),
        ('tuning_archive', '调机归档'),
        ('archive_derivation', '基于现有档案派生'),
    ]
    origin_type = models.CharField(
        max_length=30,
        choices=PROCESS_CONDITION_ORIGIN_CHOICES,
        null=True, blank=True,
        verbose_name="工艺起源类型",
    )

    # --- 前端上下文输入 JSON ---
    # 前端可控的覆盖/调整输入，与 process_context_snapshot 配合使用
    process_context = models.JSONField(
        null=True,
        blank=True,
        verbose_name="工艺上下文（前端输入）",
        help_text="""
        前端传给后端的业务覆盖与调整值。与 process_context_snapshot
        并存：snapshot 是后端不可变快照（创建时锁定），context 是
        前端可变的覆盖输入（用于指导后端处理）。
        {
            "product_weight": 85,
            "runner_weight": 0,
            "gate_type": "侧浇口",
            "ave_thickness": 2.8,
            "max_thickness": 3.5,
            "max_length": 150,
            "gate_radius": 1.5,
            "gate_length": 2.0,
            "gate_width": 3.0
        }
        """
    )

    # --- 上下文快照 JSON ---
    # 后端自动生成的不可变快照（创建时锁定）
    process_context_snapshot = models.JSONField(
        null=True,
        verbose_name="工艺条件快照",
        help_text="""
        {
            "version": "1.0",
            "captured_at": "2025-12-05T14:30:00Z",

            "machine": {
                "id": "ENGEL-800T-01",
                "model": "ENGEL e-motion 800",
                "screw_diameter": 55,
                "max_injection_volume": 1250,
            },
            "material": {
                "id": "PC-LEXAN-9034",
                "category": "Polycarbonate",
                "manufacturer": "SABIC",
            },
            "mold": {
                "id": "M-2025A",
                "cavities": 8,
                "hot_runner": true,
                "steel_type": "H13"
            },
            "hmi_to_std_mapping": {
                "IP": {
                "HMI_unit": "%",
                "HMI_max": 99,
                "std_unit": "MPa",
                "std_max": 120
                },
                "TEMP": {
                "HMI_unit": "°C",
                "HMI_max": 400,
                "std_unit": "°C",
                "std_max": 400
                }
            }
        }
        """
    )

    # --- 模具信息 ---
    mold = models.ForeignKey(
        "masterdata.Mold",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
        verbose_name="模具信息",
    )
    shot_index = models.IntegerField(null=True, blank=True, verbose_name="注射次数")

    # --- 注塑机信息 ---
    injection_machine = models.ForeignKey(
        "masterdata.InjectionMoldingMachine",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
        verbose_name="注塑机信息",
    )
    injection_index = models.IntegerField(null=True, blank=True, verbose_name="注射单元")

    # --- 材料信息 ---
    polymer = models.ForeignKey(
        "masterdata.Polymer",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
        verbose_name="材料信息",
    )

    # --- 当前使用版本 ---
    # 指向本条件下"当前使用"的那条工艺参数版本。
    # 工艺档案的一条 condition 可以挂多版合格工艺，本字段标出对外生效的那一版；
    # 取参入口一律读本指针，不再按创建时间推断"最新即生效"。
    # 指针为空或指向的行已软删时，取参回落「seq_idx 最大」的那版。
    active_parameter = models.ForeignKey(
        "ProcessParameter",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="active_conditions",
        verbose_name="当前使用工艺参数",
    )

    class Meta:
        verbose_name = "工艺条件"
        verbose_name_plural = verbose_name
