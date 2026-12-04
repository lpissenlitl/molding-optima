"""租户存储配额（三个维度，设计文档 §4.8）。

- storage_quota_bytes     单租户总容量
- file_count_quota        单租户文件数
- owner_file_count_quota  单归属文件数

**未分配 = 无限制**（空值即不限）⇒ admin 侧逐步分配。
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('identity', '0002_alter_company_code_alter_organization_code_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='company',
            name='storage_quota_bytes',
            field=models.BigIntegerField(blank=True, null=True, verbose_name='存储容量配额（字节）'),
        ),
        migrations.AddField(
            model_name='company',
            name='file_count_quota',
            field=models.IntegerField(blank=True, null=True, verbose_name='文件数配额'),
        ),
        migrations.AddField(
            model_name='company',
            name='owner_file_count_quota',
            field=models.IntegerField(blank=True, null=True, verbose_name='单归属文件数配额'),
        ),
    ]