"""文件字节清理时间（purge_at）。

软删后按保留期算出来的"字节可以清掉"的时间点：

    purge_at = max(删除时刻, 创建时刻 + min_retention_days)

保留期与删除档位**正交**（设计文档 §4.5）：
- archive_only  ⇒ 根本不删 ⇒ 不写 purge_at
- delete_soft   ⇒ 软删 + 到期清
- delete_hard   ⇒ 软删 + 到期清（保留期为 0 时立即清）
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('filecenter', '0006_drop_legacy_file_columns'),
    ]

    operations = [
        migrations.AddField(
            model_name='file',
            name='purge_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='字节清理时间'),
        ),
    ]