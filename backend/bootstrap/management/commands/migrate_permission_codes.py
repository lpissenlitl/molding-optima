"""RBAC 批次 2b · 权限码重命名迁移（幂等可重放）。

**背景**
批次 2b 把权限码按 D1-B（``view_``/``create_``/``update_``/``delete_``）
与 D2-B（菜单码 + 操作码两层）重写了全表（147 → 99 条）。
码名变了 ⇒ 角色上已有的 ``RolePermission.permission_code``（存的是**字符串**）
必须跟着改，否则角色会"静默失权"（绑的旧码已失活，``Role.get_permissions()``
的 ``Exists`` 过滤会把它排除掉）。

**用法**
::

    python manage.py migrate_permission_codes              # 迁移 + 同步权限表
    python manage.py migrate_permission_codes --dry-run    # 只报告，不落库
    python manage.py migrate_permission_codes --skip-permission-sync

**幂等性**
重跑时旧码已不存在（或已改写成新码）⇒ 无任何变更 ⇒ 可安全重放。
唯一需要小心的是「目标码在该角色上已存在」的情形 —— 此时**删旧行**而不是改写，
否则会撞 ``(role, permission_code)`` 唯一约束。

**不做的事**
- 不物理删除 ``Permission`` 表里的旧码（由 ``sync_permissions()`` 置 ``is_active=False``，
  保留可追溯）—— 这正是 D3-B 的口径。
- 不新增任何权限码（新增码由 ``sync_permissions()`` 从常量落库）。
- 不改 ``tier_level``。
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from identity.const import PERMISSIONS


# ── 旧码 → 新码（仅列需要改名的；未列出的旧码保持不变）────────────────────
RENAME_MAP = {
    # 模具 / 项目
    "review_mold": "view_mold",
    "add_mold": "create_mold",
    "review_project": "view_project",
    "add_project": "create_project",
    # 设备域：machine_* → equipment_* + 注塑机/辅机对称
    "machine_manage": "equipment_manage",
    "machine_list": "injection_list",
    "review_machine": "view_injection",
    "add_machine": "create_injection",
    "update_machine": "update_injection",
    "delete_machine": "delete_injection",
    # 材料域：polymer_manage → material_manage（filler 子树为新增）
    "polymer_manage": "material_manage",
    "review_polymer": "view_polymer",
    "add_polymer": "create_polymer",
    # 工艺域：拆出智能调机 / 调机记录 / 工艺移植 / 规则中心 / 规则挖掘
    "process_list": "process_library",
    "process_entry": "create_process",
    "process_transplant": "transplant_manage",
    # 管理域
    "review_company": "view_company",
    "add_company": "create_company",
    "review_department": "view_department",
    "add_department": "create_department",
    "review_role": "view_role",
    "add_role": "create_role",
    "review_user": "view_user",
    "add_user": "create_user",
}

# ── 无对应新码的旧码（后端无端点、前端无入口 ⇒ 直接解绑）──────────────────
DROP_CODES = {
    "review_moldflow",        # 查看模流数据
    "review_trial_resume",    # 查看试模履历
    "review_problem_resume",  # 查看问题点履历
}


class Command(BaseCommand):
    help = "把角色权限绑定从批次 2b 之前的旧权限码迁移到新权限码（幂等可重放）"

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="只报告将要发生的变更，不落库",
        )
        parser.add_argument(
            "--skip-permission-sync",
            action="store_true",
            help="不执行 Permission.sync_permissions()（只迁移角色绑定）",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        from identity.models.user import Permission, RolePermission

        dry_run = options["dry_run"]

        new_codes = {perm["code"] for perm in PERMISSIONS}
        self.stdout.write("=== 权限码重命名迁移（RBAC 批次 2b）===\n")
        self.stdout.write(
            f"常量清单: {len(new_codes)} 条；改名映射 {len(RENAME_MAP)} 条；"
            f"解绑 {len(DROP_CODES)} 条"
        )
        if dry_run:
            self.stdout.write(self.style.WARNING("[dry-run] 不会落库\n"))

        # ── 1. 同步权限表（把新码落库、旧码置失活）──────────────────────
        if not options["skip_permission_sync"]:
            before = Permission.objects.count()
            Permission.sync_permissions()
            after = Permission.objects.count()
            self.stdout.write(
                f"[1/3] 权限表同步: 总 {after} 条（新增 {after - before}）"
            )
        else:
            self.stdout.write("[1/3] 跳过权限表同步（--skip-permission-sync）")

        # ── 2. 改写角色绑定 ─────────────────────────────────────────────
        renamed_total = 0
        dedup_total = 0
        for old_code, new_code in sorted(RENAME_MAP.items()):
            rows = list(RolePermission.objects.filter(permission_code=old_code))
            if not rows:
                continue
            renamed_here = 0
            dedup_here = 0
            for row in rows:
                exists = RolePermission.objects.filter(
                    role_id=row.role_id, permission_code=new_code
                ).exists()
                if exists:
                    # 目标码该角色已经有了 ⇒ 删旧行（保留新行），避免唯一约束冲突
                    if not dry_run:
                        row.delete()
                    dedup_here += 1
                else:
                    if not dry_run:
                        row.permission_code = new_code
                        row.save(update_fields=["permission_code"])
                    renamed_here += 1
            renamed_total += renamed_here
            dedup_total += dedup_here
            note = ""
            if dedup_here:
                note = f"（其中 {dedup_here} 行目标已存在，改为解绑）"
            self.stdout.write(
                f"  {old_code} → {new_code}: {len(rows)} 行{note}"
            )

        # ── 3. 解绑已废弃的码 ───────────────────────────────────────────
        dropped_total = 0
        for code in sorted(DROP_CODES):
            count = RolePermission.objects.filter(permission_code=code).count()
            if not count:
                continue
            if not dry_run:
                RolePermission.objects.filter(permission_code=code).delete()
            dropped_total += count
            self.stdout.write(f"  [解绑] {code}: {count} 行")

        total = renamed_total + dedup_total + dropped_total
        self.stdout.write("")
        self.stdout.write(
            f"[3/3] 绑定变更: 改名 {renamed_total} 行 / 去重解绑 {dedup_total} 行 / "
            f"废弃解绑 {dropped_total} 行，合计 {total} 行"
        )
        if dry_run:
            self.stdout.write(self.style.WARNING("\n[dry-run] 未落库"))
        else:
            self.stdout.write(self.style.SUCCESS("\n[完成] 权限码迁移完成"))
