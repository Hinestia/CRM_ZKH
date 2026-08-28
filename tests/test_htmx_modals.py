"""Модальные окна HTMX: GET отдаёт partial, POST сохраняет и закрывает окно."""
import datetime as dt
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import Account, Contract, Resident
from billing.models import AccountTariff, Payments
from users.models import Role

from .factories import (
    make_account,
    make_contract,
    make_employee,
    make_resident,
    make_service,
    make_tariff,
)


class ResidentModalTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.client.force_login(make_employee("clerk", Role.STAFF))

    def payload(self, **overrides):
        data = {
            "last_name": "Соколова",
            "first_name": "Мария",
            "third_name": "Игоревна",
            "birth_date": "1988-03-14",
            "birth_place": "г. Новосибирск",
            "snils": "142-885-310 06",
            "passport_series": "40 12",
            "passport_number": "552310",
            "passport_issue_date": "2009-04-22",
            "passport_issued_by": "ОУФМС России по г. Новосибирску",
            "phone": "+7 913 220-14-08",
            "email": "sokolova@mail.ru",
            "relation": "main",
            "registered_from": "2026-02-01",
            "counted_in_accrual": "on",
            "is_main": "on",
        }
        data.update(overrides)
        return data

    def test_get_returns_dialog_partial_not_full_page(self):
        response = self.client.get(
            reverse("accounts:resident_create", args=[self.account.pk]) + "?main=1"
        )
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("dialog-backdrop", body)
        self.assertNotIn("<!DOCTYPE html>", body)
        self.assertIn("Новый наниматель", body)

    def test_post_creates_resident_and_closes_modal(self):
        response = self.client.post(
            reverse("accounts:resident_create", args=[self.account.pk]) + "?main=1",
            self.payload(),
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["HX-Redirect"], self.account.get_absolute_url())

        resident = Resident.objects.get(account=self.account)
        self.assertEqual(resident.full_name, "Соколова Мария Игоревна")
        self.assertTrue(resident.is_main)
        self.assertEqual(resident.passport_full, "40 12 № 552310")

    def test_second_main_resident_rejected_with_form_error(self):
        make_resident(self.account, is_main=True)
        response = self.client.post(
            reverse("accounts:resident_create", args=[self.account.pk]) + "?main=1",
            self.payload(last_name="Ветрова"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("уже есть наниматель", response.content.decode())
        self.assertEqual(Resident.objects.filter(account=self.account).count(), 1)

    def test_invalid_snils_shows_field_error(self):
        response = self.client.post(
            reverse("accounts:resident_create", args=[self.account.pk]),
            self.payload(snils="12345", is_main=""),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("СНИЛС", response.content.decode())
        self.assertFalse(Resident.objects.exists())

    def test_edit_resident(self):
        resident = make_resident(self.account)
        response = self.client.post(
            reverse("accounts:resident_edit", args=[self.account.pk, resident.pk]),
            self.payload(first_name="Марина"),
        )
        self.assertEqual(response.status_code, 204)
        resident.refresh_from_db()
        self.assertEqual(resident.first_name, "Марина")

    def test_delete_resident(self):
        resident = make_resident(self.account, is_main=False, relation="child")
        response = self.client.post(
            reverse("accounts:resident_delete", args=[self.account.pk, resident.pk])
        )
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Resident.objects.filter(pk=resident.pk).exists())


class ContractModalTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.client.force_login(make_employee("clerk", Role.STAFF))

    def test_new_contract_closes_previous(self):
        previous = make_contract(self.account, "14-А/2026", dt.date(2026, 2, 1))
        response = self.client.post(
            reverse("accounts:contract_create", args=[self.account.pk]),
            {
                "contract_number": "15-А/2026",
                "date_from": "2026-09-01",
                "date_to": "2031-08-31",
                "close_previous": "on",
            },
        )
        self.assertEqual(response.status_code, 204)

        previous.refresh_from_db()
        self.assertTrue(previous.closed)
        self.assertEqual(previous.date_to, dt.date(2026, 8, 31))

        current = self.account.active_contract
        self.assertEqual(current.contract_number, "15-А/2026")
        self.assertEqual(Contract.objects.filter(account=self.account, closed=False).count(), 1)

    def test_duplicate_number_rejected(self):
        make_contract(self.account, "14-А/2026", dt.date(2026, 2, 1))
        response = self.client.post(
            reverse("accounts:contract_create", args=[self.account.pk]),
            {"contract_number": "14-А/2026", "date_from": "2026-09-01", "date_to": ""},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("таким номером", response.content.decode())

    def test_end_before_start_rejected(self):
        response = self.client.post(
            reverse("accounts:contract_create", args=[self.account.pk]),
            {"contract_number": "16-А/2026", "date_from": "2026-09-01", "date_to": "2026-01-01"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("раньше даты начала", response.content.decode())


class TariffModalTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.service = make_service()
        make_tariff(self.account, self.service, "22.90", dt.date(2026, 1, 1))
        self.client.force_login(make_employee("chief", Role.ADMIN))

    def test_change_tariff_through_modal(self):
        response = self.client.post(
            reverse("billing:tariff_change", args=[self.account.pk]),
            {"service": self.service.pk, "price": "25.00", "date_from": "2026-09-01"},
        )
        self.assertEqual(response.status_code, 204)

        history = AccountTariff.objects.filter(account=self.account).order_by("date_from")
        self.assertEqual(history.count(), 2)
        self.assertEqual(history[0].date_to, dt.date(2026, 8, 31))
        self.assertEqual(history[1].price, Decimal("25.00"))

    def test_backdated_change_rejected(self):
        response = self.client.post(
            reverse("billing:tariff_change", args=[self.account.pk]),
            {"service": self.service.pk, "price": "25.00", "date_from": "2025-01-01"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("не может начинаться раньше", response.content.decode())
        self.assertEqual(AccountTariff.objects.filter(account=self.account).count(), 1)

    def test_history_modal_lists_all_records(self):
        AccountTariff.change(self.account, self.service, Decimal("25.00"), dt.date(2026, 9, 1))
        response = self.client.get(
            reverse("billing:tariff_history", args=[self.account.pk])
        )
        body = response.content.decode()
        self.assertIn("История тарифов", body)
        self.assertIn("22,90", body.replace(".", ","))
        self.assertIn("25,00", body.replace(".", ","))


class PaymentModalTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.employee = make_employee("clerk", Role.STAFF)
        self.client.force_login(self.employee)

    def test_payment_updates_balance_and_records_operator(self):
        response = self.client.post(
            reverse("billing:payment_create", args=[self.account.pk]),
            {"pay_date": "2026-08-15", "sum": "1202.10", "method": "card", "comment": ""},
        )
        self.assertEqual(response.status_code, 204)

        payment = Payments.objects.get(account=self.account)
        self.assertEqual(payment.sum, Decimal("1202.10"))
        self.assertEqual(payment.registered_by, self.employee)
        self.assertEqual(
            Account.objects.get(pk=self.account.pk).balance, Decimal("1202.10")
        )

    def test_zero_payment_rejected(self):
        response = self.client.post(
            reverse("billing:payment_create", args=[self.account.pk]),
            {"pay_date": "2026-08-15", "sum": "0", "method": "cash", "comment": ""},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Payments.objects.exists())


class AccountModalTests(TestCase):
    def setUp(self):
        self.client.force_login(make_employee("clerk", Role.STAFF))

    def test_create_account_through_modal(self):
        response = self.client.post(
            reverse("accounts:account_create"),
            {
                "account_number": "4200999",
                "street": "улица Кирова",
                "house_num": "12",
                "house_lit": "",
                "flat_num": "88",
                "flat_lit": "",
                "total_s": "44.90",
                "living_s": "30.20",
                "resident_count": "2",
                "status": "on",
            },
        )
        self.assertEqual(response.status_code, 204)
        account = Account.objects.get(account_number=4200999)
        self.assertEqual(account.get_full_address(), "улица Кирова, д.12, кв.88")

    def test_living_area_greater_than_total_rejected(self):
        response = self.client.post(
            reverse("accounts:account_create"),
            {
                "account_number": "4200998",
                "street": "улица Кирова",
                "house_num": "12",
                "flat_num": "1",
                "total_s": "30.00",
                "living_s": "40.00",
                "resident_count": "1",
                "status": "on",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("не может превышать общую", response.content.decode())
        self.assertFalse(Account.objects.filter(account_number=4200998).exists())


class AccountListSearchTests(TestCase):
    def setUp(self):
        self.debtor = make_account(street="проспект Ленина", flat_num="10")
        self.payer = make_account(street="улица Садовая", flat_num="7")
        make_resident(self.debtor, last_name="Соколова")
        Account.objects.filter(pk=self.debtor.pk).update(balance=Decimal("-3480.60"))
        Account.objects.filter(pk=self.payer.pk).update(balance=Decimal("320.50"))
        self.client.force_login(make_employee("clerk", Role.STAFF))

    def test_htmx_search_returns_table_only(self):
        response = self.client.get(
            reverse("accounts:account_list"), {"q": "Садовая"}, HTTP_HX_REQUEST="true"
        )
        body = response.content.decode()
        self.assertNotIn("<!DOCTYPE html>", body)
        self.assertIn("улица Садовая", body)
        self.assertNotIn("проспект Ленина", body)

    def test_search_by_resident_name(self):
        response = self.client.get(
            reverse("accounts:account_list"), {"q": "Соколова"}, HTTP_HX_REQUEST="true"
        )
        self.assertIn("проспект Ленина", response.content.decode())

    def test_debt_filter(self):
        response = self.client.get(
            reverse("accounts:account_list"), {"balance_state": "debt"}
        )
        body = response.content.decode()
        self.assertIn(str(self.debtor.account_number), body)
        self.assertNotIn(str(self.payer.account_number), body)

    def test_credit_filter(self):
        response = self.client.get(
            reverse("accounts:account_list"), {"balance_state": "credit"}
        )
        body = response.content.decode()
        self.assertIn(str(self.payer.account_number), body)
        self.assertNotIn(str(self.debtor.account_number), body)


class LocalAssetsTests(TestCase):
    """Интерфейс не должен зависеть от внешних CDN: система стоит
    в закрытом контуре, а без HTMX не работает ни одно модальное окно."""

    def setUp(self):
        self.client.force_login(make_employee("clerk", Role.STAFF))

    def test_no_external_asset_references(self):
        body = self.client.get(reverse("accounts:account_list")).content.decode()
        for host in ("unpkg.com", "fonts.googleapis.com", "fonts.gstatic.com", "cdn.jsdelivr.net"):
            self.assertNotIn(host, body)

    def test_htmx_font_and_icons_served_locally(self):
        body = self.client.get(reverse("accounts:account_list")).content.decode()
        for asset in ("vendor/htmx.min.js", "vendor/inter/inter.css", "vendor/phosphor/phosphor.css"):
            self.assertIn(asset, body)


class ProxyHostHeaderTests(TestCase):
    """Вход не должен ломаться из-за порта, срезанного обратным прокси.

    Браузер шлёт Origin вместе с портом (http://сервер:8080). Если nginx
    передаёт Host через $host, порт теряется, Django видит хост без него,
    и проверка CSRF отклоняет вход с 403. Проверяем обе стороны: что
    заголовок с портом работает и что конфиги nginx его сохраняют.
    """

    ORIGIN = "http://192.168.10.199:8080"

    def setUp(self):
        self.employee = make_employee("clerk", Role.STAFF, password="testpass123")

    def _login(self, host_header):
        client = Client(enforce_csrf_checks=True)
        client.get(reverse("users:login"), HTTP_HOST=host_header)
        return client.post(
            reverse("users:login"),
            {
                "username": self.employee.username,
                "password": "testpass123",
                "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
            },
            HTTP_HOST=host_header,
            HTTP_ORIGIN=self.ORIGIN,
            HTTP_REFERER=f"{self.ORIGIN}{reverse('users:login')}",
        )

    @override_settings(ALLOWED_HOSTS=["192.168.10.199"])
    def test_login_succeeds_when_port_preserved(self):
        self.assertEqual(self._login("192.168.10.199:8080").status_code, 302)

    @override_settings(ALLOWED_HOSTS=["192.168.10.199"])
    def test_login_rejected_when_port_stripped(self):
        """Ради этого и нужен $http_host — так выглядит поломка."""
        self.assertEqual(self._login("192.168.10.199").status_code, 403)

    def test_nginx_configs_forward_host_with_port(self):
        base = Path(settings.BASE_DIR) / "docker" / "nginx"
        for name in ("http.conf", "tls.conf"):
            with self.subTest(config=name):
                text = (base / name).read_text(encoding="utf-8")
                self.assertIn("proxy_set_header Host $http_host;", text)
                self.assertNotIn("proxy_set_header Host $host;", text)
