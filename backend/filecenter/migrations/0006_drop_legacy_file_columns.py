"""删旧：FileReference 表 / File.type 列 / 归属字段收口为非空。

同时新增 BusinessKind（归属对象类型受控枚举，见 D3）。

**归属字段非空**：收口前先检查有没有「无归属文件」——
有就直接报错停住，而不是静默填默认值把数据搞脏。
"""
from django.db import migrations, models


INITIAL_BUSINESS_KINDS = [
    {"code": "mold", "label": "模具", "enabled": True, "order": 10},
    {"code": "process", "label": "工艺", "enabled": True, "order": 20},
]


def seed_business_kinds(apps, schema_editor):
    BusinessKind = apps.get_model("filecenter", "BusinessKind")
    for item in INITIAL_BUSINESS_KINDS:
        BusinessKind.objects.update_or_create(code=item["code"], defaults=item)


def unseed_business_kinds(apps, schema_editor):
    BusinessKind = apps.get_model("filecenter", "BusinessKind")
    BusinessKind.objects.filter(code__in=[i["code"] for i in INITIAL_BUSINESS_KINDS]).delete()


def prepare_owner_not_null(apps, schema_editor):
    """收口非空前的前置检查：有孤儿文件就停住。

    孤儿 = 缺归属类型 / 缺归属 id / 缺业务种类。
    这类文件没法自动补（不猜）⇒ 必须人工确认后再迁移。
    """
    File = apps.get_model("filecenter", "File")
    orphans = File._base_manager.filter(
        models.Q(owner_business_type__isnull=True)
        | models.Q(owner_business_id__isnull=True)
        | models.Q(usage_type__isnull=True)
    ).count()
    if orphans:
        raise RuntimeError(
            f"存在 {orphans} 条无归属文件，无法把归属字段收口为非空；"
            "请先补齐归属或清理这些记录后重跑迁移"
        )


class Migration(migrations.Migration):

    dependencies = [
        ('filecenter', '0005_set_dir_templates'),
    ]

    operations = [
        migrations.CreateModel(
            name='BusinessKind',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False, unique=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('code', models.CharField(max_length=50, unique=True, verbose_name='类型代码')),
                ('label', models.CharField(max_length=100, verbose_name='类型名称')),
                ('enabled', models.BooleanField(default=True, verbose_name='启用')),
                ('order', models.IntegerField(default=0, verbose_name='排序')),
            ],
            options={
                'verbose_name': '归属对象类型',
                'verbose_name_plural': '归属对象类型',
                'ordering': ['order', 'code'],
            },
        ),
        migrations.RunPython(seed_business_kinds, unseed_business_kinds),
        migrations.RunPython(prepare_owner_not_null, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='file',
            name='type',
        ),
        migrations.AlterField(
            model_name='file',
            name='owner_business_id',
            field=models.IntegerField(db_index=True, verbose_name='归属对象ID'),
        ),
        migrations.AlterField(
            model_name='file',
            name='owner_business_type',
            field=models.CharField(max_length=50, verbose_name='归属对象类型'),
        ),
        migrations.AlterField(
            model_name='file',
            name='usage_type',
            field=models.CharField(max_length=50, verbose_name='业务种类'),
        ),
        migrations.DeleteModel(
            name='FileReference',
        ),
    ]
