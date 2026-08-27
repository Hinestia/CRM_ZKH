"""Пересчитывает балансы всех лицевых счетов из начислений и платежей."""
from django.core.management.base import BaseCommand

from billing.tasks import recalculate_balances


class Command(BaseCommand):
    help = "Сверяет и восстанавливает хранимое поле Account.balance."

    def handle(self, *args, **options):
        result = recalculate_balances()
        self.stdout.write(
            self.style.SUCCESS(
                f"Проверено счетов: {result['checked']}, исправлено: {result['fixed']}."
            )
        )
