"""Хранимый баланс: поддерживается сигналами на Accruals и Payments."""
import datetime as dt
from decimal import Decimal

from django.test import TestCase

from accounts.models import Account

from .factories import make_account, make_accrual, make_payment, make_service

PERIOD = dt.date(2026, 8, 1)


class BalanceSignalTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.service = make_service()

    def refreshed(self) -> Decimal:
        return Account.objects.get(pk=self.account.pk).balance

    def test_new_account_starts_at_zero(self):
        self.assertEqual(self.refreshed(), Decimal("0.00"))

    def test_accrual_decreases_balance(self):
        make_accrual(self.account, self.service, PERIOD, "4682.70")
        self.assertEqual(self.refreshed(), Decimal("-4682.70"))

    def test_payment_increases_balance(self):
        make_payment(self.account, "1202.10")
        self.assertEqual(self.refreshed(), Decimal("1202.10"))

    def test_accrual_and_payment_combine(self):
        make_accrual(self.account, self.service, PERIOD, "4682.70")
        make_payment(self.account, "1202.10")
        self.assertEqual(self.refreshed(), Decimal("-3480.60"))

    def test_editing_open_accrual_shifts_balance_by_delta(self):
        accrual = make_accrual(self.account, self.service, PERIOD, "1000.00")
        self.assertEqual(self.refreshed(), Decimal("-1000.00"))
        accrual.accrued = Decimal("1500.00")
        accrual.save()
        self.assertEqual(self.refreshed(), Decimal("-1500.00"))

    def test_editing_payment_shifts_balance_by_delta(self):
        payment = make_payment(self.account, "500.00")
        payment.sum = Decimal("800.00")
        payment.save()
        self.assertEqual(self.refreshed(), Decimal("800.00"))

    def test_deleting_open_accrual_reverts_balance(self):
        accrual = make_accrual(self.account, self.service, PERIOD, "1000.00")
        accrual.delete()
        self.assertEqual(self.refreshed(), Decimal("0.00"))

    def test_deleting_payment_reverts_balance(self):
        payment = make_payment(self.account, "500.00")
        payment.delete()
        self.assertEqual(self.refreshed(), Decimal("0.00"))

    def test_moving_payment_between_accounts(self):
        """Смена лицевого счёта у платежа переносит сумму целиком."""
        other = make_account()
        payment = make_payment(self.account, "700.00")
        payment.account = other
        payment.save()
        self.assertEqual(self.refreshed(), Decimal("0.00"))
        self.assertEqual(Account.objects.get(pk=other.pk).balance, Decimal("700.00"))

    def test_balance_state_labels(self):
        self.assertEqual(self.account.balance_state, "zero")
        make_accrual(self.account, self.service, PERIOD, "100.00")
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance_state, "debt")
        self.assertEqual(self.account.debt_amount, Decimal("100.00"))
        make_payment(self.account, "250.00")
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance_state, "credit")
        self.assertEqual(self.account.debt_amount, Decimal("0.00"))

    def test_recalculate_matches_signal_maintained_value(self):
        """Сверка: полный пересчёт совпадает с накопленным сигналами."""
        make_accrual(self.account, self.service, PERIOD, "4682.70")
        make_accrual(self.account, make_service("Отопление"), PERIOD, "1415.20")
        make_payment(self.account, "2000.00")
        signal_value = self.refreshed()
        self.account.refresh_from_db()
        self.assertEqual(self.account.recalculate_balance(), signal_value)

    def test_recalculate_repairs_corrupted_balance(self):
        make_accrual(self.account, self.service, PERIOD, "1000.00")
        Account.objects.filter(pk=self.account.pk).update(balance=Decimal("999.99"))
        self.account.refresh_from_db()
        self.assertEqual(self.account.recalculate_balance(), Decimal("-1000.00"))
