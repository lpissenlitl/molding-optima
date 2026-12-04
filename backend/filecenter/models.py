from extensions.models import TracedModel, BusinessBaseModel
from django.db import models
import uuid


class File(BusinessBaseModel):
    """文件模型。"""
    uuid = models.UUIDField(default=uuid.uuid4, editable=False, verbose_name="文件UUID")
    filename = models.CharField(max_length=255, verbose_name="原始文件名")
    mime_type = models.CharField(max_length=100, verbose_name="MIME类型")
    size = models.BigIntegerField(null=True, verbose_name="文件大小（字节）")
    md5 = models.CharField(max_length=32, db_index=True, verbose_name="文件MD5")
    storage_path = models.CharField(max_length=512, verbose_name="存储路径")
    uploaded_by = models.ForeignKey(
        "identity.User",
        on_delete=models.SET_NULL,
        null=True,
        related_name="uploaded_files",
        verbose_name="上传者"
    )

    # 归属：这份资料是为谁而创建的（唯一、不可变）。
    # 归属对象类型走受控枚举（BusinessKind），对象 id 指向该类型的实例。
    owner_business_type = models.CharField(
        max_length=50, verbose_name="归属对象类型"
    )
    owner_business_id = models.IntegerField(
        db_index=True, verbose_name="归属对象ID"
    )
    # 业务种类：这份资料的性质（决定目录模板与归属校验）。
    usage_type = models.CharField(max_length=50, verbose_name="业务种类")
    # 字节清理时间：软删后保留期到点才清字节（保留期与删除档位正交）
    purge_at = models.DateTimeField(
        null=True, blank=True, verbose_name="字节清理时间"
    )
    # 历史留存：归属对象退场后的文件（字节留存、可下载、默认列表不展示）
    is_historical = models.BooleanField(
        default=False, verbose_name="历史留存"
    )

    class Meta:
        indexes = [
            # 归属查询主路径：按租户 + 归属对象 + 业务种类取文件列表
            models.Index(
                fields=['company', 'owner_business_type', 'owner_business_id', 'usage_type'],
                name='file_owner_usage_idx'
            ),
        ]
        verbose_name = "文件"
        verbose_name_plural = "文件"


class BusinessKind(TracedModel):
    """归属对象类型（受控枚举）。

    business_type 决定「归属」指向哪一类业务对象 ——
    必须是受控取值，否则 owner_business_type 会退化成自由文本，校验形同虚设。
    """

    code = models.CharField(max_length=50, unique=True, verbose_name="类型代码")
    label = models.CharField(max_length=100, verbose_name="类型名称")
    enabled = models.BooleanField(default=True, verbose_name="启用")
    order = models.IntegerField(default=0, verbose_name="排序")

    class Meta:
        ordering = ['order', 'code']
        verbose_name = "归属对象类型"
        verbose_name_plural = "归属对象类型"


class UsageKind(TracedModel):
    """业务种类定义。

    承载三件事：
    - 业务种类的受控取值集合（业务种类会增长，不能硬编码在分支里）
    - 每种对应的归属目录模板（存放路径的目录层由此决定）
    - 每种在归属对象退场时是否豁免清理（豁免者保留为历史）
    """

    code = models.CharField(max_length=50, unique=True, verbose_name="种类代码")
    label = models.CharField(max_length=100, verbose_name="种类名称")
    # 归属目录模板：决定路径里「归属」那一层怎么命名
    # 支持占位符 {owner_id}（归属 id）/ {owner_no}（归属业务编号）
    dir_template = models.CharField(max_length=50, verbose_name="目录名")
    archive_exempt = models.BooleanField(
        default=False, verbose_name="退场时豁免清理"
    )
    # 允许的归属对象类型代码，逗号分隔
    allowed_owner_types = models.CharField(
        max_length=255, blank=True, default="", verbose_name="允许的归属对象类型"
    )
    enabled = models.BooleanField(default=True, verbose_name="启用")
    order = models.IntegerField(default=0, verbose_name="排序")

    class Meta:
        ordering = ['order', 'code']
        verbose_name = "业务种类"
        verbose_name_plural = "业务种类"


class DeletionPolicy(BusinessBaseModel):
    """租户删除策略。

    未分配策略行时读取系统级兜底值（settings.py）。
    """

    ALLOW_MODE_CHOICES = [
        ("archive_only", "仅归档"),
        ("delete_soft", "可恢复删除"),
        ("delete_hard", "不可恢复删除"),
    ]

    allow_mode = models.CharField(
        max_length=20,
        choices=ALLOW_MODE_CHOICES,
        default="archive_only",
        verbose_name="删除档位"
    )
    min_retention_days = models.IntegerField(
        default=0, verbose_name="最小保留天数"
    )

    class Meta:
        unique_together = [("company",)]
        verbose_name = "删除策略"
        verbose_name_plural = "删除策略"


class ArchivePolicy(BusinessBaseModel):
    """租户归档策略。

    未分配策略行时读取系统级兜底值（settings.py）。
    """

    GRANULARITY_CHOICES = [
        ("month", "按月"),
        ("quarter", "按季"),
        ("year", "按年"),
    ]

    batch_granularity = models.CharField(
        max_length=20,
        choices=GRANULARITY_CHOICES,
        default="month",
        verbose_name="批次粒度"
    )
    # 保留批次数，空表示不限制
    keep_batches = models.IntegerField(
        null=True, blank=True, verbose_name="保留批次数"
    )
    compress = models.BooleanField(default=True, verbose_name="压缩")
    archive_format = models.CharField(
        max_length=20, default="tar", verbose_name="归档包格式"
    )
    # 归档包保留天数，空表示不限制
    package_retention_days = models.IntegerField(
        null=True, blank=True, verbose_name="归档包保留天数"
    )

    class Meta:
        unique_together = [("company",)]
        verbose_name = "归档策略"
        verbose_name_plural = "归档策略"


class ArchiveBatchLedger(BusinessBaseModel):
    """归档批次台账。

    记录「某个批次归档过没有、在哪、成功没」这一事实，
    是防重复归档（幂等）的依据。
    """

    STATUS_CHOICES = [
        ("pending", "待归档"),
        ("archiving", "归档中"),
        ("done", "已完成"),
        ("failed", "已失败"),
    ]

    batch_key = models.CharField(max_length=50, verbose_name="批次键")
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
        verbose_name="状态"
    )
    package_path = models.CharField(
        max_length=512, blank=True, default="", verbose_name="归档包路径"
    )
    file_count = models.IntegerField(default=0, verbose_name="文件数")
    total_size = models.BigIntegerField(default=0, verbose_name="总字节")
    started_at = models.DateTimeField(
        null=True, blank=True, verbose_name="开始时间"
    )
    finished_at = models.DateTimeField(
        null=True, blank=True, verbose_name="完成时间"
    )
    error_msg = models.TextField(blank=True, default="", verbose_name="错误信息")

    class Meta:
        unique_together = [("company", "batch_key")]
        indexes = [
            models.Index(fields=['company', 'status'], name='file_arch_ledger_idx'),
        ]
        verbose_name = "归档批次台账"
        verbose_name_plural = "归档批次台账"


class ArchivePackageIndex(TracedModel):
    """归档包索引。

    记录「文件在哪个归档包的哪个位置」，是归档后仍能单独取回单个文件的必要条件。
    """

    file = models.ForeignKey(
        File, on_delete=models.CASCADE, related_name="archive_entries"
    )
    package_path = models.CharField(max_length=512, verbose_name="归档包路径")
    member_path = models.CharField(max_length=512, verbose_name="包内位置")
    archived_at = models.DateTimeField(auto_now_add=True, verbose_name="归档时间")

    class Meta:
        indexes = [
            models.Index(fields=['file'], name='file_arch_idx_file'),
            models.Index(fields=['package_path'], name='file_arch_idx_pkg'),
        ]
        verbose_name = "归档包索引"
        verbose_name_plural = "归档包索引"