"""文件「历史留存」标记（is_historical）。

归属对象退场后（设计文档 §4.9）：
- 豁免种类（UsageKind.archive_exempt=True）⇒ 字节留存、可下载、**默认列表不展示**
- 非豁免种类按租户删除档位处置（归档 / 级联软删）

两种情形下文件都不该再出现在"查某个归属对象的附件"的默认列表里，
但又不能靠 is_deleted 表达（is_deleted 会让文件连下载都不可达）。
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('filecenter', '0007_file_purge_at'),
    ]

    operations = [
        migrations.AddField(
            model_name='file',
            name='is_historical',
            field=models.BooleanField(default=False, verbose_name='历史留存'),
        ),
    ]