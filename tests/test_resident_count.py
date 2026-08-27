"""Количество проживающих как база начисления.

``Account.resident_count`` участвует в расчёте услуг с единицей
«₽ с проживающего», поэтому оно должно отражать карточки жильцов
с флагом ``counted_in_accrual``.
"""
import datetime as dt
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account, Resident
from billing.models import Accruals
from billing.tasks import monthly_accrual
from users.models import Role

from .factories import make_account, make_employee, make_resident, make_service, make_tariff

PERIOD = dt.date(2026, 8, 1)


class RecountSignalTests(TestCase):
    def setUp(self):
        self.account = make_account(resident_count=0)

    def stored(self) -> int:
        return Account.objects.get(pk=self.account.pk).resident_count

    def test_adding_resident_increments_count(self):
        make_resident(self.account, is_main=True)
        self.assertEqual(self.stored(), 1)
        make_resident(self.account, last_name="Соколов", first_name="Артём",
                      is_main=False, relation="child")
        self.assertEqual(self.stored(), 2)

    def test_deleting_resident_decrements_count(self):
        make_resident(self.account, is_main=True)
        child = make_resident(self.account, last_name="Соколов", is_main=False, relation="child")
        child.delete()
        self.assertEqual(self.stored(), 1)

    def test_uncounted_resident_excluded(self):
        """Временно отсутствующий жилец в начислении не участвует."""
        make_resident(self.account, is_main=True)
        make_resident(
            self.account,
            last_name="Соколов",
            first_name="Карим",
            is_main=False,
            relation="child",
            counted_in_accrual=False,
        )
        self.assertEqual(Resident.objects.filter(account=self.account).count(), 2)
        self.assertEqual(self.stored(), 1)

    def test_clearing_flag_recounts(self):
        make_resident(self.account, is_main=True)
        child = make_resident(self.account, last_name="Соколов", is_main=False, relation="child")
        self.assertEqual(self.stored(), 2)

        child.counted_in_accrual = False
        child.save()
        self.assertEqual(self.stored(), 1)

        child.counted_in_accrual = True
        child.save()
        self.assertEqual(self.stored(), 2)

    def test_moving_resident_recounts_both_accounts(self):
        other = make_account(resident_count=0)
        make_resident(self.account, is_main=True)
        child = make_resident(self.account, last_name="Соколов", is_main=False, relation="child")
        self.assertEqual(self.stored(), 2)

        child.account = other
        child.save()
        self.assertEqual(self.stored(), 1)
        self.assertEqual(Account.objects.get(pk=other.pk).resident_count, 1)

    def test_manual_value_kept_when_no_resident_cards(self):
        """Счёт перенесён из старой системы: обнулять введённое нельзя."""
        legacy = make_account(resident_count=4)
        self.assertEqual(legacy.recount_residents(), 4)
        self.assertEqual(Account.objects.get(pk=legacy.pk).resident_count, 4)

    def test_first_card_takes_over_manual_value(self):
        legacy = make_account(resident_count=4)
        make_resident(legacy, is_main=True)
        self.assertEqual(Account.objects.get(pk=legacy.pk).resident_count, 1)


class AccrualBaseTests(TestCase):
    """Начисление «с проживающего» считается по учитываемым жильцам."""

    def setUp(self):
        self.account = make_account(resident_count=0, total_s=Decimal("54.20"))
        self.waste = make_service("Вывоз ТКО", "50.00", "person")
        make_tariff(self.account, self.waste, "50.00", dt.date(2026, 1, 1))

    def test_accrual_uses_counted_residents_only(self):
        make_resident(self.account, is_main=True)
        make_resident(self.account, last_name="Соколов", is_main=False, relation="child")
        make_resident(
            self.account,
            last_name="Соколова",
            first_name="Нина",
            is_main=False,
            relation="parent",
            counted_in_accrual=False,
        )

        monthly_accrual(period_month=PERIOD.isoformat())
        accrual = Accruals.objects.get(account=self.account, service=self.waste)
        # 50,00 × 2 учитываемых жильца, третий в начислении не участвует.
        self.assertEqual(accrual.accrued, Decimal("100.00"))

    def test_flag_change_affects_next_period_only(self):
        """Прошлое начисление не пересчитывается задним числом."""
        make_resident(self.account, is_main=True)
        child = make_resident(self.account, last_name="Соколов", is_main=False, relation="child")

        monthly_accrual(period_month=PERIOD.isoformat())
        august = Accruals.objects.get(account=self.account, period_month=PERIOD)
        self.assertEqual(august.accrued, Decimal("100.00"))

        child.counted_in_accrual = False
        child.save()

        monthly_accrual(period_month="2026-09-01")
        september = Accruals.objects.get(
            account=self.account, period_month=dt.date(2026, 9, 1)
        )
        self.assertEqual(september.accrued, Decimal("50.00"))

        august.refresh_from_db()
        self.assertEqual(august.accrued, Decimal("100.00"))

    def test_area_service_unaffected_by_resident_flags(self):
        rent = make_service("Аренда (найм)", "10.00", "m2")
        make_tariff(self.account, rent, "10.00", dt.date(2026, 1, 1))
        make_resident(self.account, is_main=True, counted_in_accrual=False)

        monthly_accrual(period_month=PERIOD.isoformat())
        accrual = Accruals.objects.get(account=self.account, service=rent)
        self.assertEqual(accrual.accrued, Decimal("542.00"))


class ResidentCountUiTests(TestCase):
    def setUp(self):
        self.account = make_account(resident_count=0)
        self.client.force_login(make_employee("clerk", Role.STAFF))

    def test_form_locks_field_when_cards_exist(self):
        make_resident(self.account, is_main=True)
        response = self.client.get(reverse("accounts:account_edit", args=[self.account.pk]))
        body = response.content.decode()
        self.assertIn("Считается по карточкам проживающих", body)
        self.assertIn('name="resident_count"', body)
        self.assertIn("disabled", body)

    def test_form_editable_while_no_cards(self):
        response = self.client.get(reverse("accounts:account_edit", args=[self.account.pk]))
        self.assertNotIn("Считается по карточкам проживающих", response.content.decode())

    def test_locked_field_cannot_be_overridden_through_post(self):
        """Даже подделанный POST не меняет ведомое поле."""
        make_resident(self.account, is_main=True)
        self.client.post(
            reverse("accounts:account_edit", args=[self.account.pk]),
            {
                "account_number": self.account.account_number,
                "street": self.account.street,
                "house_num": self.account.house_num,
                "house_lit": self.account.house_lit,
                "flat_num": self.account.flat_num,
                "flat_lit": "",
                "total_s": "54.20",
                "living_s": "38.60",
                "resident_count": "99",
                "status": "on",
            },
        )
        self.assertEqual(Account.objects.get(pk=self.account.pk).resident_count, 1)

    def test_card_marks_uncounted_resident(self):
        make_resident(self.account, is_main=True)
        make_resident(
            self.account,
            last_name="Соколов",
            is_main=False,
            relation="child",
            counted_in_accrual=False,
        )
        body = self.client.get(self.account.get_absolute_url()).content.decode()
        self.assertIn("вне начисления", body)
        self.assertIn("в начислении 1", body)


class RecountCommandTests(TestCase):
    def test_command_repairs_drift(self):
        account = make_account(resident_count=0)
        make_resident(account, is_main=True)
        # Расхождение, как после массовой загрузки в обход ORM.
        Account.objects.filter(pk=account.pk).update(resident_count=7)

        call_command("recount_residents", stdout=StringIO())
        self.assertEqual(Account.objects.get(pk=account.pk).resident_count, 1)

    def test_dry_run_changes_nothing(self):
        account = make_account(resident_count=0)
        make_resident(account, is_main=True)
        Account.objects.filter(pk=account.pk).update(resident_count=7)

        call_command("recount_residents", "--dry-run", stdout=StringIO())
        self.assertEqual(Account.objects.get(pk=account.pk).resident_count, 7)
