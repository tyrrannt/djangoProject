# -*- coding: utf-8 -*-
"""Идемпотентная команда наполнения базовых видов внутренних документов и маршрутов СЭД."""

from django.core.management.base import BaseCommand

from logistics_app.models import (
    DocFlowDocumentType,
    DocFlowRouteStepTemplate,
    DocFlowRouteTemplate,
)

INTERNAL_TYPES = [
    ("Служебная записка", "СЗ", 24, True),
    ("Приказ", "ПР", 48, True),
    ("Распоряжение", "РС", 48, True),
    ("Заявка на закупку / ТМЦ", "ЗЗ", 48, True),
    ("Регламент / Инструкция", "РГ", 72, True),
    ("Внутренний акт", "АКТ", 48, True),
]


class Command(BaseCommand):
    help = "Создает базовые виды внутренних документов и типовые маршруты СЭД (идемпотентно)."

    def handle(self, *args, **options):
        created_types = 0
        type_map = {}

        for name, code, sla, _requires_reg in INTERNAL_TYPES:
            dt, created = DocFlowDocumentType.objects.get_or_create(
                code=code,
                defaults={
                    "name": name,
                    "category": DocFlowDocumentType.Category.INTERNAL,
                    "default_sla_hours": sla,
                    "is_active": True,
                },
            )
            type_map[code] = dt
            if created:
                created_types += 1

        created_tpls = 0

        # 1. Стандартное согласование для СЗ, Заявки, Распоряжения, Акта
        for code in ("СЗ", "ЗЗ", "РС", "АКТ"):
            dt = type_map.get(code)
            if not dt:
                continue
            tpl, created = DocFlowRouteTemplate.objects.get_or_create(
                doc_type=dt,
                name=f"Стандартное согласование ({dt.name})",
                defaults={"is_default": True},
            )
            if created:
                created_tpls += 1
            if not tpl.steps.exists():
                DocFlowRouteStepTemplate.objects.create(
                    route_template=tpl,
                    step_order=1,
                    step_name="Согласование руководителем подразделения",
                    step_type=DocFlowRouteStepTemplate.StepType.HEAD_OF_DEPARTMENT,
                    sla_hours=24,
                    can_rollback_to=True,
                    allow_reviewer_file_edit=True,
                )

        # 2. Приказ: согласование руководителем -> ознакомление под роспись
        pr_dt = type_map.get("ПР")
        if pr_dt:
            tpl, created = DocFlowRouteTemplate.objects.get_or_create(
                doc_type=pr_dt,
                name="Приказ: согласование и ознакомление",
                defaults={"is_default": True},
            )
            if created:
                created_tpls += 1
            if not tpl.steps.exists():
                DocFlowRouteStepTemplate.objects.create(
                    route_template=tpl,
                    step_order=1,
                    step_name="Согласование руководителем подразделения",
                    step_type=DocFlowRouteStepTemplate.StepType.HEAD_OF_DEPARTMENT,
                    sla_hours=24,
                    can_rollback_to=True,
                    allow_reviewer_file_edit=True,
                )
                DocFlowRouteStepTemplate.objects.create(
                    route_template=tpl,
                    step_order=2,
                    step_name="Ознакомление с приказом",
                    step_type=DocFlowRouteStepTemplate.StepType.ACQUAINTANCE,
                    sla_hours=72,
                    can_rollback_to=False,
                    allow_reviewer_file_edit=False,
                )

        # 3. Регламент / Инструкция: согласование -> ознакомление
        rg_dt = type_map.get("РГ")
        if rg_dt:
            tpl, created = DocFlowRouteTemplate.objects.get_or_create(
                doc_type=rg_dt,
                name="Регламент: согласование и ознакомление",
                defaults={"is_default": True},
            )
            if created:
                created_tpls += 1
            if not tpl.steps.exists():
                DocFlowRouteStepTemplate.objects.create(
                    route_template=tpl,
                    step_order=1,
                    step_name="Согласование руководителем подразделения",
                    step_type=DocFlowRouteStepTemplate.StepType.HEAD_OF_DEPARTMENT,
                    sla_hours=48,
                    can_rollback_to=True,
                    allow_reviewer_file_edit=True,
                )
                DocFlowRouteStepTemplate.objects.create(
                    route_template=tpl,
                    step_order=2,
                    step_name="Ознакомление с регламентом",
                    step_type=DocFlowRouteStepTemplate.StepType.ACQUAINTANCE,
                    sla_hours=72,
                    can_rollback_to=False,
                    allow_reviewer_file_edit=False,
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Справочник СЭД обновлен: создано видов документов={created_types}, шаблонов маршрутов={created_tpls}."
            )
        )
