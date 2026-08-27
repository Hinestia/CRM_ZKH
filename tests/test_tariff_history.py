"""История тарифов: смена закрывает активную запись и открывает новую."""
import datetime as dt
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from billing.models import AccountTariff

from .factories import make_account, make_service, make_tariff


class TariffChangeTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.service = make_service()

    def test_change_closes_previous_day_before_new_start(self):
        make_tariff(self.account, self.service, "22.90", dt.date(2026, 1, 1))
        AccountTariff.change(
            self.account, self.service, Decimal("25.00"), dt.date(2026, 9, 1)
        )

        history = list(
            AccountTariff.objects.filter(account=self.account, service=self.service)
            .order_by("date_from")
        )
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0].date_to, dt.date(2026, 8, 31))
        self.assertEqual(history[1].date_from, dt.date(2026, 9, 1))
        self.assertIsNone(history[1].date_to)

    def test_change_without_date_closes_previous_yesterday(self):
        """По умолчанию новая запись начинается сегодня, старая — вчера."""
        today = timezone.localdate()
        make_tariff(self.account, self.service, "22.90", today - dt.timedelta(days=90))
        AccountTariff.change(self.account, self.service, Decimal("25.00"))

        closed = AccountTariff.objects.filter(
            account=self.account, date_to__isnull=False
        ).get()
        active = AccountTariff.objects.filter(
            account=self.account, date_to__isnull=True
        ).get()
        self.assertEqual(closed.date_to, today - dt.timedelta(days=1))
        self.assertEqual(active.date_from, today)

    def test_exactly_one_active_tariff_per_service(self):
        make_tariff(self.account, self.service, "22.90", dt.date(2026, 1, 1))
        AccountTariff.change(self.account, self.service, Decimal("25.00"), dt.date(2026, 9, 1))
        AccountTariff.change(self.account, self.service, Decimal("27.00"), dt.date(2026, 10, 1))

        active = AccountTariff.objects.filter(
            account=self.account, service=self.service, date_to__isnull=True
        )
        self.assertEqual(active.count(), 1)
        self.assertEqual(active.get().price, Decimal("27.00"))

    def test_new_tariff_cannot_start_before_current(self):
        make_tariff(self.account, self.service, "22.90", dt.date(2026, 6, 1))
        with self.assertRaises(ValidationError):
            AccountTariff.change(
                self.account, self.service, Decimal("25.00"), dt.date(2026, 1, 1)
            )

    def test_second_active_record_rejected_by_constraint(self):
        """Уникальный constraint защищает от двух активных записей."""
        make_tariff(self.account, self.service, "22.90", dt.date(2026, 1, 1))
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_tariff(self.account, self.service, "25.00", dt.date(2026, 9, 1))

    def test_change_for_service_without_history_just_creates(self):
        tariff = AccountTariff.change(
            self.account, self.service, Decimal("22.90"), dt.date(2026, 1, 1)
        )
        self.assertIsNone(tariff.date_to)
        self.assertEqual(AccountTariff.objects.filter(account=self.account).count(), 1)

    def test_on_date_returns_tariff_effective_at_moment(self):
        make_tariff(self.account, self.service, "22.90", dt.date(2026, 1, 1))
        AccountTariff.change(self.account, self.service, Decimal("25.00"), dt.date(2026, 9, 1))

        august = AccountTariff.objects.filter(account=self.account).on_date(dt.date(2026, 8, 1))
        september = AccountTariff.objects.filter(account=self.account).on_date(dt.date(2026, 9, 1))
        self.assertEqual(august.get().price, Decimal("22.90"))
        self.assertEqual(september.get().price, Decimal("25.00"))

    def test_services_have_independent_histories(self):
        heating = make_service("Отопление", "26.11")
        make_tariff(self.account, self.service, "22.90", dt.date(2026, 1, 1))
        make_tariff(self.account, heating, "26.11", dt.date(2026, 1, 1))

        AccountTariff.change(self.account, self.service, Decimal("25.00"), dt.date(2026, 9, 1))

        self.assertIsNone(
            AccountTariff.objects.get(account=self.account, service=heating).date_to
        )
        self.assertEqual(
            AccountTariff.objects.filter(account=self.account, service=self.service).count(), 2
        )
