"""Ролевая модель: что видит и что может admin, и что — staff."""
from django.test import TestCase
from django.urls import reverse

from users.models import Role

from .factories import make_account, make_employee, make_service


class MenuVisibilityTests(TestCase):
    """Пункты меню скрываются на уровне шаблона."""

    def setUp(self):
        self.account = make_account()

    def test_admin_sees_admin_only_sections(self):
        self.client.force_login(make_employee("chief", Role.ADMIN))
        response = self.client.get(reverse("accounts:account_list"))
        body = response.content.decode()
        for label in ("Лицевые счета", "Начисления", "Тарифы", "Сотрудники", "Отчёты"):
            self.assertIn(label, body)

    def test_staff_menu_hides_admin_sections(self):
        self.client.force_login(make_employee("clerk", Role.STAFF))
        body = self.client.get(reverse("accounts:account_list")).content.decode()
        self.assertIn("Лицевые счета", body)
        self.assertIn("Отчёты", body)
        self.assertNotIn(reverse("users:employee_list"), body)
        self.assertNotIn(reverse("billing:service_list"), body)
        self.assertNotIn(reverse("billing:accrual_list"), body)

    def test_staff_card_hides_tariff_change_button(self):
        self.client.force_login(make_employee("clerk2", Role.STAFF))
        body = self.client.get(self.account.get_absolute_url()).content.decode()
        self.assertNotIn("Сменить тариф", body)
        # История тарифов доступна на чтение всем сотрудникам.
        self.assertIn(reverse("billing:tariff_history", args=[self.account.pk]), body)
        self.assertIn("история тарифов", body)

    def test_admin_card_shows_tariff_change_button(self):
        self.client.force_login(make_employee("chief2", Role.ADMIN))
        body = self.client.get(self.account.get_absolute_url()).content.decode()
        self.assertIn("Сменить тариф", body)


class PageAccessTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.staff = make_employee("clerk", Role.STAFF)
        self.admin = make_employee("chief", Role.ADMIN)

    def assert_status(self, user, url_name, expected, args=None):
        self.client.force_login(user)
        response = self.client.get(reverse(url_name, args=args or []))
        self.assertEqual(response.status_code, expected, f"{url_name} для {user.role}")

    def test_staff_allowed_sections(self):
        for name in ("accounts:account_list", "documents:report_list",
                     "documents:receipt_batch", "billing:payment_list"):
            self.assert_status(self.staff, name, 200)

    def test_staff_denied_admin_sections(self):
        for name in ("users:employee_list", "billing:service_list", "billing:accrual_list"):
            self.assert_status(self.staff, name, 403)

    def test_admin_allowed_everywhere(self):
        for name in ("users:employee_list", "billing:service_list", "billing:accrual_list",
                     "accounts:account_list", "documents:report_list"):
            self.assert_status(self.admin, name, 200)

    def test_staff_cannot_change_tariff(self):
        self.assert_status(self.staff, "billing:tariff_change", 403, [self.account.pk])

    def test_admin_can_change_tariff(self):
        self.assert_status(self.admin, "billing:tariff_change", 200, [self.account.pk])

    def test_staff_cannot_close_period(self):
        self.assert_status(self.staff, "billing:close_period", 403)

    def test_staff_cannot_open_employee_modal(self):
        self.assert_status(self.staff, "users:employee_create", 403)

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(reverse("accounts:account_list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("users:login"), response.url)


class ApiPermissionTests(TestCase):
    def setUp(self):
        self.staff = make_employee("clerk", Role.STAFF)
        self.admin = make_employee("chief", Role.ADMIN)
        self.service = make_service()

    def test_staff_reads_service_catalog(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("service-list")).status_code, 200)

    def test_staff_cannot_create_service(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse("service-list"), {"name": "Новая", "base_price": "10.00"}
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_creates_service(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("service-list"),
            {"name": "Домофон", "base_price": "80.00", "unit": "flat", "active": True},
        )
        self.assertEqual(response.status_code, 201)

    def test_employees_endpoint_is_admin_only(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("employee-list")).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("employee-list")).status_code, 200)

    def test_anonymous_denied(self):
        self.assertIn(self.client.get(reverse("account-list")).status_code, (401, 403))


class GroupSyncTests(TestCase):
    def test_role_maps_to_django_group(self):
        admin = make_employee("chief", Role.ADMIN)
        staff = make_employee("clerk", Role.STAFF)
        self.assertEqual(list(admin.groups.values_list("name", flat=True)), ["admin"])
        self.assertEqual(list(staff.groups.values_list("name", flat=True)), ["staff"])

    def test_role_change_moves_between_groups(self):
        employee = make_employee("clerk", Role.STAFF)
        employee.role = Role.ADMIN
        employee.save()
        employee.sync_group()
        self.assertEqual(list(employee.groups.values_list("name", flat=True)), ["admin"])

    def test_superuser_is_always_admin_role(self):
        employee = make_employee("root", Role.STAFF)
        employee.is_superuser = True
        employee.save()
        self.assertTrue(employee.is_admin_role)
