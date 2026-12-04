"""初始化业务种类定义。

业务种类是受控枚举（业务种类会增长，不能硬编码在代码分支里），
首批只登记已跑通的两类，另建一条停用的兜底种类用于迁移期未定归属的文件。

目录模板（dir_template）决定**归属目录**的命名，支持两个占位符：
- {owner_id}  归属对象 id
- {owner_no}  归属对象业务编号（人类可读，如模具编号 MOLD-001）

注：0005 迁移把已入库的模板改成这里的形态（模板语义在 B3 收口）。
"""
from django.db import migrations


INITIAL_USAGE_KINDS = [
    {
        "code": "mold",
        "label": "模具资料",
        "dir_template": "{owner_no}",
        "allowed_owner_types": "mold",
        "archive_exempt": False,
        "enabled": True,
        "order": 10,
    },
    {
        "code": "process",
        "label": "工艺资料",
        "dir_template": "{owner_id}",
        "allowed_owner_types": "process",
        "archive_exempt": False,
        "enabled": True,
        "order": 20,
    },
    {
        "code": "unknown",
        "label": "未分类",
        "dir_template": "{owner_id}",
        "allowed_owner_types": "",
        "archive_exempt": True,
        "enabled": False,
        "order": 999,
    },
]


def seed_usage_kinds(apps, schema_editor):
    UsageKind = apps.get_model("filecenter", "UsageKind")
    for item in INITIAL_USAGE_KINDS:
        UsageKind.objects.update_or_create(code=item["code"], defaults=item)


def unseed_usage_kinds(apps, schema_editor):
    UsageKind = apps.get_model("filecenter", "UsageKind")
    UsageKind.objects.filter(code__in=[i["code"] for i in INITIAL_USAGE_KINDS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("filecenter", "0002_archivebatchledger_archivepackageindex_archivepolicy_and_more"),
    ]

    operations = [
        migrations.RunPython(seed_usage_kinds, unseed_usage_kinds),
    ]