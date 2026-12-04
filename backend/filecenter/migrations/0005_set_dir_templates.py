"""把业务种类的目录模板改成「归属目录模板」形态。

背景：B3 把路径层改成数据驱动 —— 归属层由 UsageKind.dir_template 决定：
- mold    → {owner_no}  渲染出模具编号（如 MOLD-001）
- process → {owner_id}  渲染出归属业务 id

0003 种子里的模板是「种类目录名」（mold / process），本迁移把已入库的行改正。
新库：0003 直接写入新值，0005 再写一遍同样的值（幂等）。
"""
from django.db import migrations


DIR_TEMPLATES = {
    "mold": "{owner_no}",
    "process": "{owner_id}",
    "unknown": "{owner_id}",
}


def set_dir_templates(apps, schema_editor):
    UsageKind = apps.get_model("filecenter", "UsageKind")
    for code, template in DIR_TEMPLATES.items():
        UsageKind.objects.filter(code=code).update(dir_template=template)


def restore_dir_templates(apps, schema_editor):
    """反向迁移：还原成「种类目录名」形态。"""
    UsageKind = apps.get_model("filecenter", "UsageKind")
    for code in DIR_TEMPLATES:
        UsageKind.objects.filter(code=code).update(dir_template=code)


class Migration(migrations.Migration):

    dependencies = [
        ("filecenter", "0004_backfill_file_owner"),
    ]

    operations = [
        migrations.RunPython(set_dir_templates, restore_dir_templates),
    ]
