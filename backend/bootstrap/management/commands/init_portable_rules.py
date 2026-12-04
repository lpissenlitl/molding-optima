# -*- coding: utf-8 -*-
"""Django management command: 把可移植规则产物导入数据库。

数据源：``process/algorithms/fuzzy/library/files/data/portable/portable.json``
（独立维护的兜底规则清单）。

【注意】**本库与基础库相互独立**：两者是**分别整理的并列规则集**，不是谁
  的附属物 —— 基础库改了，不要求本库跟着改；本库也不是从基础库同步过来的。

落库形态：

- **规则库**：``library_code='portable'``、``library_type='fuzzy'``、
  ``owner_type='system'``、归属 system_demo 公司、priority=110
  （高于 base 的 100 ⇒ 与基础库同内容去重时**可移植规则版胜出**
  ⇒ 建议可归因到可移植规则）；
- **规则行**：``rule_description`` 存**未绑段位**的规则串
  （``IF SHORTSHOT_low AND IV_low THEN IV_add_2``）。

【注意】**库里不存展开后的段级规则**：展开结果是「本轮段配置」的产物，
  落库就把它固化了 ⇒ 换机台（段数不同）就失效。段位由运行时铺开。

【注意】**规则串用与运行时同一个渲染器**（``render_portable_rule``）写出 ⇒
  库里那一串与文件来源读到的那一串**逐字相同**；再由
  ``PortableRule.from_rule_text`` 还原 ⇒ 两条通道的规则标识与铺开结果必然一致。

用法：

    python manage.py init_portable_rules                # 幂等导入
    python manage.py init_portable_rules --dry-run      # 只统计，不写库
    python manage.py init_portable_rules --force        # 覆盖已存在的规则
    python manage.py init_portable_rules --reset        # 软删掉产物里已没有的规则
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from identity.const import SYSTEM_DEMO_COMPANY_CODE
from identity.models.company import Company
from process.algorithms.fuzzy.library.files.loader import FileLibraryLoader
from process.algorithms.fuzzy.library.portable import (
    PORTABLE_LIBRARY_CODE,
    PORTABLE_LIBRARY_PRIORITY,
    PortableRule,
    build_portable_library_description,
    render_portable_rule,
)
from process.models.rules import RuleLibrary, RuleMethod
from utils.console import configure_console_encoding


#: 可移植规则行的默认优先级（与基础库规则同档 —— 基础库规则恒为 1）。
DEFAULT_RULE_PRIORITY = 1

#: 可移植规则行的来源标记（对应 ``RuleMethod.SOURCE_TYPES``）。
RULE_SOURCE = 'portable'

#: 规则库名称。
LIBRARY_NAME = '可移植规则库'


class Command(BaseCommand):
    help = '把可移植规则产物（portable.json）导入数据库规则库'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='只统计，不写库',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            help='覆盖已存在的规则（更新字段而非跳过）',
        )
        parser.add_argument(
            '--reset',
            action='store_true',
            help='软删掉产物里已不存在的规则（保持库与产物一致）',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        configure_console_encoding()

        dry_run = options['dry_run']
        force_update = options['force']
        reset = options['reset']

        self.stdout.write(self.style.NOTICE('=== 导入可移植规则库 ===\n'))

        # 1) 读产物（**走真实入口** ⇒ 导入的就是运行时读到的那份）
        loader = FileLibraryLoader()
        portable_rules = loader.load_portable_rules()
        if not portable_rules:
            self.stdout.write(self.style.ERROR(
                '未读到可移植规则（产物不存在或为空）：%s' % loader.portable_path))
            return
        self.stdout.write('产物文件：%s' % loader.portable_path)
        self.stdout.write('可移植规则：%d 条' % len(portable_rules))

        # 2) 反查 system_demo 公司
        system_company = Company.objects.filter(code=SYSTEM_DEMO_COMPANY_CODE).first()
        if not system_company:
            self.stdout.write(self.style.ERROR(
                '系统演示公司（code=%s）不存在，请先执行 init_platform'
                % SYSTEM_DEMO_COMPANY_CODE))
            return

        # 3) 建 / 复用规则库
        # 【注意】描述由共享函数生成 —— **不在这儿拼数据源路径**（描述是落库
        #   字段、跨租户可见）；路径只出现在本命令的 stdout 与模块 docstring。
        description = build_portable_library_description(len(portable_rules))
        library = RuleLibrary.objects.filter(
            library_code=PORTABLE_LIBRARY_CODE,
            company_id=system_company.id,
        ).first()
        created = library is None
        if library is None:
            if not dry_run:
                library = RuleLibrary.objects.create(
                    library_code=PORTABLE_LIBRARY_CODE,
                    library_name=LIBRARY_NAME,
                    description=description,
                    owner_type='system',
                    library_type='fuzzy',
                    priority=PORTABLE_LIBRARY_PRIORITY,
                    is_active=True,
                    company_id=system_company.id,
                )
            self.stdout.write(self.style.SUCCESS(
                '  -> 将创建规则库: %s' % PORTABLE_LIBRARY_CODE))
        else:
            if library.is_deleted:
                library.restore()
            library.library_name = LIBRARY_NAME
            library.description = description
            library.owner_type = 'system'
            library.library_type = 'fuzzy'
            library.priority = PORTABLE_LIBRARY_PRIORITY
            library.is_active = True
            if not dry_run:
                library.save()
            self.stdout.write(self.style.WARNING(
                '  -> 使用已有规则库: %s（id=%s）'
                % (PORTABLE_LIBRARY_CODE, library.id)))

        # 4) 规则行：按 (缺陷码, 规则串) 幂等 upsert
        # 【注意】用 ``all_objects``：软删过的旧行也要捞到 ⇒ 走恢复而不是新建
        #   （否则同编号两条并存，取数时只会看到其中一条）。
        existing_map = {
            (item.defect_code, item.rule_description): item
            for item in RuleMethod.all_objects.filter(rule_library=library)
        }
        imported = 0
        updated = 0
        skipped = 0
        restored = 0
        seen_keys = set()

        for rule in portable_rules:
            rule_text = render_portable_rule(rule)
            key = (rule.defect_code, rule_text)
            seen_keys.add(key)
            existing = existing_map.get(key)

            if existing is not None:
                if existing.is_deleted:
                    existing.restore()
                    restored += 1
                elif force_update:
                    existing.defect_label = rule.defect_label
                    existing.polymer_abbreviation = None
                    existing.product_category = None
                    existing.priority = DEFAULT_RULE_PRIORITY
                    existing.confidence = 1.0
                    existing.source = RULE_SOURCE
                    existing.is_active = True
                    existing.save()
                    updated += 1
                else:
                    skipped += 1
                continue

            if not dry_run:
                RuleMethod.objects.create(
                    rule_library=library,
                    rule_description=rule_text,
                    rule_explanation='',
                    defect_label=rule.defect_label,
                    defect_code=rule.defect_code,
                    polymer_abbreviation=None,
                    product_category=None,
                    priority=DEFAULT_RULE_PRIORITY,
                    confidence=1.0,
                    is_active=True,
                    source=RULE_SOURCE,
                    company_id=system_company.id,
                )
            imported += 1

        # 5) --reset：软删掉产物里已没有的规则
        removed = 0
        if reset:
            for key, item in existing_map.items():
                if key in seen_keys or item.is_deleted:
                    continue
                if not dry_run:
                    item.soft_delete()
                removed += 1

        # 6) 自检：数据库侧的读取路径（从规则串还原）必须还原出同一个规则标识
        mismatch = 0
        for rule in portable_rules:
            restored_rule = PortableRule.from_rule_text(
                rule.defect_code, render_portable_rule(rule))
            if restored_rule is None or restored_rule.rule_id != rule.rule_id:
                mismatch += 1

        # 7) 汇总
        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('=== 导入完成 ==='))
        if dry_run:
            self.stdout.write(self.style.WARNING('  [DRY-RUN 模式，未写库]'))
        self.stdout.write('  规则库：%s（priority=%s）'
                          % (PORTABLE_LIBRARY_CODE, PORTABLE_LIBRARY_PRIORITY))
        self.stdout.write('  规则：  新增 %d 条 / 更新 %d 条 / 跳过 %d 条 / 恢复 %d 条'
                          % (imported, updated, skipped, restored))
        if reset:
            self.stdout.write('  清理：  软删 %d 条（产物里已没有）' % removed)
        self.stdout.write('  自检：  从规则串还原的规则标识不一致 %d 条' % mismatch)
        if mismatch:
            self.stdout.write(self.style.ERROR(
                '  [错误] 数据库侧还原与产物不一致 ⇒ 两条通道会分叉，请检查规则串形态'))

        if not dry_run:
            total = RuleMethod.objects.filter(
                rule_library=library, is_deleted=False).count()
            self.stdout.write('  库内可移植规则总数：%d 条' % total)
