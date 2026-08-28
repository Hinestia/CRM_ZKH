"""Сверяет ``Account.resident_count`` с карточками проживающих.

Штатно поле ведут сигналы приложения ``accounts``; команда нужна после
массовой загрузки данных в обход ORM или для проверки целостности.
"""
from django.core.management.base import BaseCommand

from accounts.models import Account


class Command(BaseCommand):
    help = "Пересчитывает количество проживающих по всем лицевым счетам."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Только показать расхождения, ничего не менять.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        checked = fixed = 0

        for account in Account.objects.prefetch_related("residents").iterator(chunk_size=200):
            checked += 1
            before = account.resident_count
            after = account.recount_residents(save=not dry_run)
            if before == after:
                continue
            fixed += 1
            self.stdout.write(
                f"  счёт {account.account_number}: {before} → {after}"
            )

        verb = "расхождений найдено" if dry_run else "счетов исправлено"
        self.stdout.write(
            self.style.SUCCESS(f"Проверено счетов: {checked}, {verb}: {fixed}.")
        )
