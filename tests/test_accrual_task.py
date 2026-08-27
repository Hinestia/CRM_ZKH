"""Автоматическое начисление: идемпотентность и расчёт сумм."""
import datetime as dt
from decimal import Decimal

from django.test import TestCase

from accounts.models import Account
from billing.models import AccountTariff, Accruals
from billing.tasks import close_period, monthly_accrual, recalculate_balances

from .factories import make_account, make_service, make_tariff

PERIOD = dt.date(2026, 8, 1)


class MonthlyAccrualTests(TestCase):
    def setUp(self):
        self.account = make_account(total_s=Decimal("54.20"), resident_count=3)
        self.rent = make_service("Аренда (найм)", "22.90", "m2")
        self.waste = make_service("Вывоз ТКО", "49.43", "person")
        make_tariff(self.account, self.rent, "22.90", dt.date(2026, 1, 1))
        make_tariff(self.account, self.waste, "49.43", dt.date(2026, 1, 1))

    def test_creates_one_accrual_per_service(self):
        result = monthly_accrual(period_month=PERIOD.isoformat())
        self.assertEqual(result["created"], 2)
        self.assertEqual(result["skipped"], 0)
        self.assertEqual(Accruals.objects.filter(period_month=PERIOD).count(), 2)

    def test_amount_by_area_and_by_resident(self):
        monthly_accrual(period_month=PERIOD.isoformat())
        rent = Accruals.objects.get(service=self.rent, period_month=PERIOD)
        waste = Accruals.objects.get(service=self.waste, period_month=PERIOD)
        # 22.90 × 54.20 м² и 49.43 × 3 проживающих
        self.assertEqual(rent.accrued, Decimal("1241.18"))
        self.assertEqual(waste.accrued, Decimal("148.29"))

    def test_repeat_run_creates_nothing(self):
        """Идемпотентность: защита от повторного запуска и сбоя сервера."""
        first = monthly_accrual(period_month=PERIOD.isoformat())
        second = monthly_accrual(period_month=PERIOD.isoformat())

        self.assertEqual(second["created"], 0)
        self.assertEqual(second["skipped"], first["created"])
        self.assertEqual(Accruals.objects.filter(period_month=PERIOD).count(), 2)

    def test_repeat_run_does_not_double_balance(self):
        monthly_accrual(period_month=PERIOD.isoformat())
        after_first = Account.objects.get(pk=self.account.pk).balance
        monthly_accrual(period_month=PERIOD.isoformat())
        self.assertEqual(Account.objects.get(pk=self.account.pk).balance, after_first)

    def test_repeat_run_after_partial_failure_fills_the_gap(self):
        """Сбой на середине: повторный запуск дозаполняет недостающее."""
        monthly_accrual(period_month=PERIOD.isoformat())
        Accruals.objects.filter(service=self.waste, period_month=PERIOD).delete()

        result = monthly_accrual(period_month=PERIOD.isoformat())
        self.assertEqual(result["created"], 1)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(Accruals.objects.filter(period_month=PERIOD).count(), 2)

    def test_inactive_account_is_skipped(self):
        self.account.status = False
        self.account.save(update_fields=["status"])
        result = monthly_accrual(period_month=PERIOD.isoformat())
        self.assertEqual(result["created"], 0)
        self.assertEqual(result["accounts"], 0)

    def test_account_without_tariffs_is_skipped(self):
        bare = make_account()
        result = monthly_accrual(period_month=PERIOD.isoformat())
        self.assertFalse(Accruals.objects.filter(account=bare).exists())
        self.assertEqual(result["accounts"], 1)

    def test_uses_tariff_effective_at_period_start(self):
        """Тариф, введённый позже начала периода, к нему не применяется."""
        AccountTariff.change(self.account, self.rent, Decimal("25.00"), dt.date(2026, 9, 1))

        monthly_accrual(period_month=PERIOD.isoformat())
        august = Accruals.objects.get(service=self.rent, period_month=PERIOD)
        self.assertEqual(august.tariff_price, Decimal("22.90"))

        monthly_accrual(period_month="2026-09-01")
        september = Accruals.objects.get(service=self.rent, period_month=dt.date(2026, 9, 1))
        self.assertEqual(september.tariff_price, Decimal("25.00"))

    def test_past_accruals_not_recalculated_after_tariff_change(self):
        monthly_accrual(period_month=PERIOD.isoformat())
        before = Accruals.objects.get(service=self.rent, period_month=PERIOD).accrued

        AccountTariff.change(self.account, self.rent, Decimal("99.00"), dt.date(2026, 9, 1))

        after = Accruals.objects.get(service=self.rent, period_month=PERIOD).accrued
        self.assertEqual(before, after)

    def test_accruals_start_open(self):
        monthly_accrual(period_month=PERIOD.isoformat())
        self.assertFalse(Accruals.objects.filter(period_month=PERIOD, is_closed=True).exists())

    def test_single_account_run(self):
        other = make_account()
        make_tariff(other, self.rent, "22.90", dt.date(2026, 1, 1))
        result = monthly_accrual(period_month=PERIOD.isoformat(), account_id=self.account.pk)
        self.assertEqual(result["accounts"], 1)
        self.assertFalse(Accruals.objects.filter(account=other).exists())

    def test_inactive_service_is_not_accrued(self):
        self.waste.active = False
        self.waste.save(update_fields=["active"])
        result = monthly_accrual(period_month=PERIOD.isoformat())
        self.assertEqual(result["created"], 1)


class PeriodTaskTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.service = make_service()
        make_tariff(self.account, self.service, "22.90", dt.date(2026, 1, 1))
        monthly_accrual(period_month=PERIOD.isoformat())

    def test_close_period_task_locks_records(self):
        result = close_period(period_month=PERIOD.isoformat())
        self.assertEqual(result["closed"], 1)
        self.assertTrue(Accruals.objects.get(period_month=PERIOD).is_closed)

    def test_close_period_is_idempotent(self):
        close_period(period_month=PERIOD.isoformat())
        self.assertEqual(close_period(period_month=PERIOD.isoformat())["closed"], 0)

    def test_recalculate_balances_reports_no_drift(self):
        """Штатно сигналы держат баланс точным — исправлять нечего."""
        self.assertEqual(recalculate_balances()["fixed"], 0)
