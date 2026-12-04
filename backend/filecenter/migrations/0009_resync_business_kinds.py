"""归属对象类型枚举对齐本项目实际主数据。

背景（2026-12-04 拍板）：

受控枚举最初只登记 ``mold`` / ``process`` 两行，其中：

- ``process`` **不是归属对象** —— masterdata 里没有「工艺」这个主数据，
  旧代码 process 分支的 ``business_id`` 是自由值（不查库）
  ⇒ 归属校验对它是空的，与「归属 = 指向真实业务对象」相悖；
- 本项目真实的主数据有六个（masterdata 六个 BusinessBaseModel），
  但只有 ``mold`` 在册 ⇒ 另外五类**传不上文件**
  ⇒ 对象退场回调（设计文档 §4.9）对这五类空转。

本迁移做三件事：

1. ``BusinessKind`` 登记 masterdata 六个主数据 + 删掉 ``process`` 行；
2. ``UsageKind`` 放开交叉授权（**业务种类仍只有 mold / process 两类，不新增**）；
3. 存量归属修正前先检查（见 ``check_legacy_owner_type``）。

交叉授权口径：

- 模具资料（``mold``）→ 只挂模具 —— 归属单层，模具自己挂项目，资料不沿链向上；
- 工艺资料（``process``）→ 挂模具 / 注塑机 / 常用材料
  —— 依据 ``ProcessCondition`` 的三个外键（mold / injection_machine / polymer）。
"""
from django.db import migrations


BUSINESS_KINDS = [
    {"code": "mold", "label": "模具", "enabled": True, "order": 10},
    {"code": "project", "label": "项目", "enabled": True, "order": 20},
    {"code": "polymer", "label": "常用材料", "enabled": True, "order": 30},
    {"code": "filler", "label": "填充物", "enabled": True, "order": 40},
    {"code": "injection_machine", "label": "注塑机", "enabled": True, "order": 50},
    {"code": "auxiliary_equipment", "label": "辅助装置", "enabled": True, "order": 60},
]

# 业务种类 → 允许的归属对象类型（逗号分隔）
USAGE_ALLOWED_OWNERS = {
    "mold": "mold",
    "process": "mold,injection_machine,polymer",
}

# 不对应任何主数据的旧行（业务种类被误当成归属类型）
LEGACY_PROCESS_OWNER = "process"


def resync_business_kinds(apps, schema_editor):
    BusinessKind = apps.get_model("filecenter", "BusinessKind")
    for item in BUSINESS_KINDS:
        BusinessKind.objects.update_or_create(code=item["code"], defaults=item)
    BusinessKind.objects.filter(code=LEGACY_PROCESS_OWNER).delete()


def unresync_business_kinds(apps, schema_editor):
    BusinessKind = apps.get_model("filecenter", "BusinessKind")
    BusinessKind.objects.exclude(code__in=["mold", LEGACY_PROCESS_OWNER]).delete()
    BusinessKind.objects.update_or_create(
        code=LEGACY_PROCESS_OWNER,
        defaults={"label": "工艺", "enabled": True, "order": 20},
    )


def sync_usage_allowed_owners(apps, schema_editor):
    UsageKind = apps.get_model("filecenter", "UsageKind")
    for code, allowed in USAGE_ALLOWED_OWNERS.items():
        UsageKind.objects.filter(code=code).update(allowed_owner_types=allowed)


def unsync_usage_allowed_owners(apps, schema_editor):
    UsageKind = apps.get_model("filecenter", "UsageKind")
    UsageKind.objects.filter(code="mold").update(allowed_owner_types="mold")
    UsageKind.objects.filter(code="process").update(allowed_owner_types="process")


def check_legacy_owner_type(apps, schema_editor):
    """存量归属修正的前置检查。

    旧 ``process`` 归属的 ``business_id`` 是自由值（不查库）
    ⇒ 无从映射到某个真实模具 ⇒ **不猜**，停住报错让人先确认归属。
    """
    File = apps.get_model("filecenter", "File")
    legacy = File._base_manager.filter(owner_business_type=LEGACY_PROCESS_OWNER).count()
    if legacy:
        raise RuntimeError(
            f"存在 {legacy} 条 owner_business_type='process' 的存量归属，"
            "其 business_id 是旧代码的自由值（不查库），无法自动映射到真实归属对象；"
            "请先人工确认归属后重跑迁移"
        )


class Migration(migrations.Migration):

    dependencies = [
        ("filecenter", "0008_file_is_historical"),
    ]

    operations = [
        migrations.RunPython(resync_business_kinds, unresync_business_kinds),
        migrations.RunPython(sync_usage_allowed_owners, unsync_usage_allowed_owners),
        migrations.RunPython(check_legacy_owner_type, migrations.RunPython.noop),
    ]
