"""回填 File 的归属与业务种类。

数据来源：FileReference（老引用表记录了「这份资料挂在哪个业务对象、属哪类用途」）。
回填口径：
- 一个文件有多条引用 ⇒ 取 created_at 最早的一条
  （「第一次挂上去的归属」最贴近「谁产生了它」）
- 引用缺 usage_type ⇒ 回填 unknown（停用的兜底种类，不猜）
- 无引用的孤儿文件 ⇒ 归属留空（不猜），待人工确认后在收口迁移里处理

本迁移只填新加的三列，不动老引用表 ⇒ 回退只需反向清空新列。
"""
from django.db import migrations


BACKFILL_BATCH = 500


def _pick_earliest_refs(refs):
    """每个文件只取最早的一条引用。

    refs 已按 (file_id, created_at, id) 排序 ⇒ 首次遇到的文件即为最早那条。
    """
    picked = {}
    for ref in refs:
        picked.setdefault(ref["file_id"], ref)
    return picked


def backfill_file_owner(apps, schema_editor):
    File = apps.get_model("filecenter", "File")
    FileReference = apps.get_model("filecenter", "FileReference")

    # _base_manager：不受软删除过滤器影响，软删文件也要回填
    manager = File._base_manager

    # 已回填过的文件不再覆盖 ⇒ 迁移可重入
    done = set(
        manager.exclude(owner_business_id=None)
        .values_list("id", flat=True)
    )

    refs = (
        FileReference.objects.order_by("file_id", "created_at", "id")
        .values("file_id", "business_id", "business_type", "usage_type")
    )
    picked = _pick_earliest_refs(refs)

    pending = []
    for file_id, ref in picked.items():
        if file_id in done:
            continue
        business_type = (ref["business_type"] or "").strip()
        usage_type = (ref["usage_type"] or "").strip() or "unknown"
        pending.append(
            File(
                id=file_id,
                owner_business_type=business_type or None,
                owner_business_id=ref["business_id"],
                usage_type=usage_type,
            )
        )
        if len(pending) >= BACKFILL_BATCH:
            manager.bulk_update(
                pending,
                ["owner_business_type", "owner_business_id", "usage_type"],
            )
            pending = []

    if pending:
        manager.bulk_update(
            pending,
            ["owner_business_type", "owner_business_id", "usage_type"],
        )


def clear_file_owner(apps, schema_editor):
    """反向迁移：清空回填出来的三列。

    注意：新列在 B1 迁移里就是新增的可空列 ⇒ 清空即回到加法之前的状态。
    """
    File = apps.get_model("filecenter", "File")
    File._base_manager.filter(usage_type__isnull=False).update(
        owner_business_type=None,
        owner_business_id=None,
        usage_type=None,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("filecenter", "0003_seed_usage_kinds"),
    ]

    operations = [
        migrations.RunPython(backfill_file_owner, clear_file_owner),
    ]
