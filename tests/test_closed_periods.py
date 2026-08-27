"""Закрытые периоды: запись недоступна для изменения и удаления."""
import datetime as dt
import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from billing.models import Accruals, ClosedPeriodError
from users.models import Role

from .factories import make_account, make_accrual, make_employee, make_service

PERIOD = dt.date(2026, 8, 1)


class ClosedPeriodModelTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.service = make_service()

    def test_close_sets_flag_and_timestamp(self):
        accrual = make_accrual(self.account, self.service, PERIOD)
        self.assertFalse(accrual.is_closed)
        self.assertIsNone(accrual.closed_at)

        accrual.close()
        accrual.refresh_from_db()
        self.assertTrue(accrual.is_closed)
        self.assertIsNotNone(accrual.closed_at)

    def test_closed_accrual_cannot_be_saved(self):
        accrual = make_accrual(self.account, self.service, PERIOD)
        accrual.close()
        accrual.refresh_from_db()

        accrual.accrued = Decimal("9999.00")
        with self.assertRaises(ClosedPeriodError):
            accrual.save()

    def test_closed_accrual_cannot_be_deleted(self):
        accrual = make_accrual(self.account, self.service, PERIOD)
        accrual.close()
        accrual.refresh_from_db()

        with self.assertRaises(ClosedPeriodError):
            accrual.delete()
        self.assertTrue(Accruals.objects.filter(pk=accrual.pk).exists())

    def test_closed_period_cannot_be_reopened(self):
        accrual = make_accrual(self.account, self.service, PERIOD)
        accrual.close()
        accrual.refresh_from_db()

        accrual.is_closed = False
        with self.assertRaises(ClosedPeriodError):
            accrual.save()

    def test_open_accrual_stays_editable(self):
        accrual = make_accrual(self.account, self.service, PERIOD, "1000.00")
        accrual.accrued = Decimal("1200.00")
        accrual.save()
        accrual.refresh_from_db()
        self.assertEqual(accrual.accrued, Decimal("1200.00"))

    def test_balance_unchanged_after_rejected_edit(self):
        """Отклонённая правка не должна сдвинуть баланс."""
        accrual = make_accrual(self.account, self.service, PERIOD, "1000.00")
        accrual.close()
        accrual.refresh_from_db()
        self.account.refresh_from_db()
        before = self.account.balance

        accrual.accrued = Decimal("5000.00")
        with self.assertRaises(ClosedPeriodError):
            accrual.save()

        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, before)

    def test_period_month_is_normalised_to_first_day(self):
        accrual = make_accrual(self.account, self.service, dt.date(2026, 8, 27))
        self.assertEqual(accrual.period_month, dt.date(2026, 8, 1))


class ClosedPeriodApiTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.service = make_service()
        self.staff = make_employee("clerk", Role.STAFF)
        self.admin = make_employee("chief", Role.ADMIN)
        self.accrual = make_accrual(self.account, self.service, PERIOD, "1000.00")
        self.url = reverse("accrual-detail", args=[self.accrual.pk])

    def close(self):
        self.accrual.close()
        self.accrual.refresh_from_db()

    def test_patch_open_accrual_succeeds(self):
        self.client.force_login(self.staff)
        response = self.client.patch(
            self.url, json.dumps({"accrued": "1500.00"}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

    def test_patch_closed_accrual_returns_403(self):
        self.close()
        self.client.force_login(self.staff)
        response = self.client.patch(
            self.url, json.dumps({"accrued": "1500.00"}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Период закрыт", response.json()["detail"])

    def test_put_closed_accrual_returns_403(self):
        self.close()
        self.client.force_login(self.admin)
        payload = {
            "account": self.account.pk,
            "service": self.service.pk,
            "period_month": "2026-08-01",
            "accrued": "1500.00",
        }
        response = self.client.put(
            self.url, json.dumps(payload), content_type="application/json"
        )
        self.assertEqual(response.status_code, 403)

    def test_delete_closed_accrual_returns_403(self):
        self.close()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.delete(self.url).status_code, 403)

    def test_closed_period_message_names_the_period(self):
        self.close()
        self.client.force_login(self.staff)
        response = self.client.patch(
            self.url, json.dumps({"accrued": "1.00"}), content_type="application/json"
        )
        self.assertIn("Август 2026", response.json()["detail"])

    def test_close_period_action_requires_admin(self):
        url = reverse("accrual-close-period")
        self.client.force_login(self.staff)
        response = self.client.post(
            url, json.dumps({"period_month": "2026-08-01"}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_closes_whole_period(self):
        second = make_accrual(self.account, make_service("Отопление"), PERIOD, "500.00")
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("accrual-close-period"),
            json.dumps({"period_month": "2026-08-15"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["closed"], 2)
        for accrual in (self.accrual, second):
            accrual.refresh_from_db()
            self.assertTrue(accrual.is_closed)
            self.assertIsNotNone(accrual.closed_at)


class ClosedPeriodFormTests(TestCase):
    """Интерфейс дублирует ту же защиту, что модель и API."""

    def setUp(self):
        self.account = make_account()
        self.service = make_service()
        self.admin = make_employee("chief2", Role.ADMIN)
        self.accrual = make_accrual(self.account, self.service, PERIOD, "1000.00")

    def test_edit_form_refuses_closed_accrual(self):
        self.accrual.close()
        self.client.force_login(self.admin)
        response = self.client.get(reverse("billing:accrual_edit", args=[self.accrual.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "закрыт", status_code=403)

    def test_edit_form_accepts_open_accrual(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("billing:accrual_edit", args=[self.accrual.pk]))
        self.assertEqual(response.status_code, 200)
