"""Фабрики объектов для тестов — без внешних зависимостей."""
import datetime as dt
from decimal import Decimal

from django.contrib.auth.models import Group

from accounts.models import Account, Contract, Resident
from billing.models import AccountTariff, Accruals, Payments, Service
from users.models import Employee, Role

_counter = {"account": 4200000}


def make_account(**kwargs) -> Account:
    _counter["account"] += 1
    defaults = {
        "account_number": _counter["account"],
        "street": "проспект Ленина",
        "house_num": "65",
        "house_lit": "а",
        "flat_num": "10",
        "flat_lit": "",
        "total_s": Decimal("54.20"),
        "living_s": Decimal("38.60"),
        "resident_count": 3,
    }
    defaults.update(kwargs)
    return Account.objects.create(**defaults)


def make_service(name="Аренда (найм)", price="22.90", unit="m2") -> Service:
    return Service.objects.create(name=name, base_price=Decimal(price), unit=unit)


def make_tariff(account, service, price="22.90", date_from=None) -> AccountTariff:
    return AccountTariff.objects.create(
        account=account,
        service=service,
        price=Decimal(price),
        date_from=date_from or dt.date(2026, 1, 1),
    )


def make_accrual(account, service, period, amount="1000.00", **kwargs) -> Accruals:
    return Accruals.objects.create(
        account=account,
        service=service,
        period_month=period,
        accrued=Decimal(amount),
        **kwargs,
    )


def make_payment(account, amount="500.00", pay_date=None) -> Payments:
    return Payments.objects.create(
        account=account,
        sum=Decimal(amount),
        pay_date=pay_date or dt.date(2026, 8, 15),
    )


def make_resident(account, **kwargs) -> Resident:
    defaults = {
        "last_name": "Соколова",
        "first_name": "Мария",
        "third_name": "Игоревна",
        "birth_date": dt.date(1988, 3, 14),
        "is_main": True,
    }
    defaults.update(kwargs)
    return Resident.objects.create(account=account, **defaults)


def make_contract(account, number="14-А/2026", date_from=None, **kwargs) -> Contract:
    return Contract.objects.create(
        account=account,
        contract_number=number,
        date_from=date_from or dt.date(2026, 2, 1),
        **kwargs,
    )


def make_employee(username="tester", role=Role.STAFF, password="testpass123") -> Employee:
    for name in Role.values:
        Group.objects.get_or_create(name=name)
    employee = Employee.objects.create(
        username=username,
        last_name="Тестов",
        first_name="Тест",
        role=role,
    )
    employee.set_password(password)
    employee.save()
    employee.sync_group()
    return employee
