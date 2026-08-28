"""Создаёт расписание Celery Beat для автоматического начисления.

День месяца берётся из настройки ``ACCRUAL_RUN_DAY`` (1 или 2),
время — из ``ACCRUAL_RUN_HOUR``/``ACCRUAL_RUN_MINUTE`` (по умолчанию 00:05).
Команда идемпотентна: повторный запуск обновляет существующую запись.
"""
from django.conf import settings
from django.core.management.base import BaseCommand
from django_celery_beat.models import CrontabSchedule, PeriodicTask

TASK_NAME = "Автоматическое начисление ЖКУ"


class Command(BaseCommand):
    help = "Настраивает periodic task ежемесячного начисления."

    def add_arguments(self, parser):
        parser.add_argument(
            "--day",
            type=int,
            default=settings.ACCRUAL_RUN_DAY,
            help="Число месяца запуска (1 или 2).",
        )

    def handle(self, *args, **options):
        day = options["day"]
        if day not in (1, 2):
            self.stderr.write(self.style.WARNING(
                f"Число {day} вне рекомендованного диапазона 1–2, расписание всё равно создано."
            ))

        schedule, _ = CrontabSchedule.objects.get_or_create(
            minute=str(settings.ACCRUAL_RUN_MINUTE),
            hour=str(settings.ACCRUAL_RUN_HOUR),
            day_of_month=str(day),
            month_of_year="*",
            day_of_week="*",
            timezone=settings.TIME_ZONE,
        )
        task, created = PeriodicTask.objects.update_or_create(
            name=TASK_NAME,
            defaults={
                "task": "billing.monthly_accrual",
                "crontab": schedule,
                "interval": None,
                "enabled": True,
                "description": (
                    "Создаёт начисления по действующим тарифам для всех активных "
                    "лицевых счетов. Идемпотентна: повторный запуск не дублирует записи."
                ),
            },
        )
        verb = "создано" if created else "обновлено"
        self.stdout.write(
            self.style.SUCCESS(
                f"Расписание {verb}: {day}-е число, "
                f"{settings.ACCRUAL_RUN_HOUR:02d}:{settings.ACCRUAL_RUN_MINUTE:02d} "
                f"({settings.TIME_ZONE})."
            )
        )
