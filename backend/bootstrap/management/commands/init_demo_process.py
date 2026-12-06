"""demo 工艺档案初始化命令 —— 给「需要工艺档案」的护栏准备数据。

**为什么需要它**：
- `init_demo` 只播种**主数据**（模具 / 机台 / 材料 / 辅机），**不建工艺档案**
  （condition + parameter）；
- 而 `tests/guards/verify_transplant_save.py`（移植落库链路）与
  `tests/guards/verify_fuzzy_algo_db.py`（optimize 端到端）两个护栏
  要拿**真实存在**的源工艺条件 / 工艺参数 ⇒ 空库（CI 的初始状态）下
  这两个护栏会直接 `SystemExit` ⇒ 闸门形同虚设；
- 本命令用**真实推理链路**（`ParameterInitializeService.initialize_from_masterdata`）
  建工艺档案 ⇒ 护栏验的是真实产物，而不是手搓的假数据行。

**为什么不直接插 DB 行**：手搓的行缺快照字段（`process_context_snapshot`），
移植链路会从快照重建上下文 ⇒ 假行会让护栏验的不是真实链路。

用法：
    python manage.py init_demo_process              # 建 1 份
    python manage.py init_demo_process --count 3    # 建 3 份（不同射台 / 射次）

前置：`init_platform`（建 system_demo 公司）+ `init_demo`（建该公司的主数据）。
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from extensions.exceptions import BizException
from identity.const import SYSTEM_DEMO_COMPANY_CODE
from identity.models.company import Company
from masterdata.models import InjectionMoldingMachine, Mold, Polymer
from process.models import ProcessCondition
from process.services.parameter_initialize import ParameterInitializeService


class Command(BaseCommand):
    help = "molding-optima demo 工艺档案初始化（走真实推理链路建档，给护栏/CI 备料）"

    def add_arguments(self, parser):
        parser.add_argument(
            "--count",
            type=int,
            default=1,
            help="要建几份工艺档案（默认 1）",
        )

    def handle(self, *args, **options):
        count = max(1, int(options.get("count") or 1))

        company = Company.objects.filter(code=SYSTEM_DEMO_COMPANY_CODE).first()
        if company is None:
            raise SystemExit(
                f"找不到演示公司 code={SYSTEM_DEMO_COMPANY_CODE} —— 先跑 init_platform"
            )

        # 幂等：已有带参数的工艺档案 ⇒ 不重复造
        existing = (
            ProcessCondition.objects
            .filter(company_id=company.id, is_deleted=False)
            .filter(process_parameters__isnull=False)
            .count()
        )
        if existing >= count:
            self.stdout.write(
                self.style.SUCCESS(
                    f"已有 {existing} 份带参数的工艺档案（>= 目标 {count}）⇒ 跳过"
                )
            )
            return

        molds = list(
            Mold.objects.filter(company_id=company.id, is_deleted=False).order_by("id")
        )
        machines = list(
            InjectionMoldingMachine.objects
            .filter(company_id=company.id, is_deleted=False)
            .order_by("id")
        )
        polymers = list(
            Polymer.objects.filter(company_id=company.id, is_deleted=False).order_by("id")
        )
        if not (molds and machines and polymers):
            raise SystemExit(
                "演示主数据不全（模具 / 机台 / 材料任一为空）—— 先跑 init_demo"
            )

        created = 0
        errors = []
        for mold in molds:
            if created >= count:
                break
            for machine in machines:
                if created >= count:
                    break
                for polymer in polymers:
                    if created >= count:
                        break
                    try:
                        with transaction.atomic():
                            result = ParameterInitializeService.initialize_from_masterdata(
                                mold_id=mold.id,
                                injection_machine_id=machine.id,
                                polymer_id=polymer.id,
                                company_id=company.id,
                            )
                    except BizException as exc:
                        # 主数据不全 / 初值越限 ⇒ 换下一组组合
                        errors.append(
                            f"mold={mold.id} machine={machine.id} polymer={polymer.id}: {exc}"
                        )
                        continue
                    except Exception as exc:  # noqa: BLE001 —— 播种期兜底，换下一组
                        errors.append(
                            f"mold={mold.id} machine={machine.id} polymer={polymer.id}: "
                            f"{exc.__class__.__name__}: {exc}"
                        )
                        continue
                    created += 1
                    condition = result.get("condition") or {}
                    parameter = result.get("parameter") or {}
                    self.stdout.write(
                        self.style.SUCCESS(
                            "  [OK] 建档: condition_id=%s parameter_id=%s "
                            "(mold=%s machine=%s polymer=%s)"
                            % (
                                condition.get("id"),
                                parameter.get("id"),
                                mold.id,
                                machine.id,
                                polymer.id,
                            )
                        )
                    )

        if created < count:
            self.stdout.write(
                self.style.WARNING(
                    f"只建了 {created}/{count} 份 —— 主数据组合不足以支撑建档。"
                    f"前 3 条失败原因：{errors[:3]}"
                )
            )
        self.stdout.write(self.style.SUCCESS(f"\n[完成] 工艺档案初始化：新建 {created} 份"))