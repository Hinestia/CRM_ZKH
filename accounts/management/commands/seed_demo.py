"""Наполняет базу демонстрационными данными для локального запуска.

Создаёт сотрудников обеих ролей, справочник услуг, лицевые счета
с жильцами, договорами, тарифами, начислениями за несколько месяцев
и платежами. Команда идемпотентна по номерам счетов и логинам.
"""
import datetime as dt
import random
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Account, Contract, Resident
from billing.models import AccountTariff, Accruals, Payments, Service, month_start
from users.models import Employee, Role

SERVICES = [
    ("Аренда (найм)", Decimal("22.90"), "m2"),
    ("Содержание и ремонт", Decimal("18.10"), "m2"),
    ("Отопление", Decimal("26.11"), "m2"),
    ("ХВС и водоотведение", Decimal("128.70"), "person"),
    ("ГВС", Decimal("170.90"), "person"),
    ("Вывоз ТКО", Decimal("49.43"), "person"),
]

EMPLOYEES = [
    ("i.petrova", "Петрова", "Ирина", "Валерьевна", Role.ADMIN),
    ("d.kovalev", "Ковалёв", "Денис", "Юрьевич", Role.STAFF),
    ("o.lantsova", "Ланцова", "Ольга", "Петровна", Role.STAFF),
]

ACCOUNTS = [
    (4200310, "проспект Ленина", "65", "а", "10", "", "54.20", "38.60", 3),
    (4200311, "проспект Ленина", "65", "а", "11", "", "32.10", "21.40", 1),
    (4200312, "проспект Ленина", "65", "б", "4", "", "61.70", "44.80", 4),
    (4200418, "улица Кирова", "12", "", "88", "", "44.90", "30.20", 2),
    (4200419, "улица Кирова", "12", "", "89", "", "72.30", "51.60", 5),  # один вне начисления → 4
    (4200507, "улица Садовая", "3", "в", "2", "", "38.40", "26.10", 2),
    (4200508, "улица Садовая", "3", "в", "7", "", "52.00", "37.30", 3),
    (4200604, "бульвар Мира", "7", "", "41", "", "29.80", "19.90", 1),
]

# Карточки проживающих. Последнее поле — участие в начислении услуг
# с оплатой «с проживающего»: у студента в отъезде оно снято, поэтому
# по счёту 4200419 в начислении участвуют 4 человека из 5.
# (фамилия, имя, отчество, дата рождения, наниматель, родство, в начислении)
RESIDENTS = {
    4200310: [
        ("Соколова", "Мария", "Игоревна", dt.date(1988, 3, 14), True, "main", True),
        ("Соколов", "Артём", "Дмитриевич", dt.date(2012, 9, 2), False, "child", True),
        ("Соколова", "Нина", "Фёдоровна", dt.date(1954, 11, 30), False, "parent", True),
    ],
    4200311: [("Ветров", "Павел", "Андреевич", dt.date(1979, 6, 21), True, "main", True)],
    4200312: [
        ("Гринько", "Людмила", "Сергеевна", dt.date(1983, 1, 9), True, "main", True),
        ("Гринько", "Олег", "Валентинович", dt.date(1980, 4, 17), False, "spouse", True),
        ("Гринько", "Мирон", "Олегович", dt.date(2010, 5, 6), False, "child", True),
        ("Гринько", "Ева", "Олеговна", dt.date(2015, 8, 28), False, "child", True),
    ],
    4200418: [
        ("Абрамов", "Игорь", "Ильич", dt.date(1966, 12, 3), True, "main", True),
        ("Абрамова", "Вера", "Петровна", dt.date(1969, 3, 22), False, "spouse", True),
    ],
    4200419: [
        ("Юсупова", "Регина", "Камилевна", dt.date(1991, 8, 25), True, "main", True),
        ("Юсупов", "Тимур", "Русланович", dt.date(1988, 1, 14), False, "spouse", True),
        ("Юсупов", "Амир", "Тимурович", dt.date(2014, 6, 30), False, "child", True),
        ("Юсупова", "Алия", "Тимуровна", dt.date(2017, 10, 12), False, "child", True),
        # Учится в другом городе — в начислении не участвует.
        ("Юсупов", "Карим", "Тимурович", dt.date(2005, 2, 9), False, "child", False),
    ],
    4200507: [
        ("Мельник", "Ольга", "Дмитриевна", dt.date(1975, 2, 11), True, "main", True),
        ("Мельник", "Дарья", "Андреевна", dt.date(2003, 7, 4), False, "child", True),
    ],
    4200508: [
        ("Тихонов", "Алексей", "Николаевич", dt.date(1986, 10, 5), True, "main", True),
        ("Тихонова", "Марина", "Сергеевна", dt.date(1989, 12, 1), False, "spouse", True),
        ("Тихонов", "Глеб", "Алексеевич", dt.date(2018, 4, 19), False, "child", True),
    ],
    4200604: [("Дёмина", "Светлана", "Викторовна", dt.date(1994, 7, 19), True, "main", True)],
}


# Доля начисленного, которую вносит наниматель каждый месяц.
# 1.00 — платит ровно (баланс ноль), меньше — копится долг,
# больше — образуется переплата.
PAYMENT_PROFILE = {
    4200310: Decimal("0.60"),   # хронический должник
    4200311: Decimal("1.00"),   # платит ровно
    4200312: Decimal("1.08"),   # переплата
    4200418: Decimal("0.90"),   # небольшая недоплата
    4200419: Decimal("1.00"),
    4200507: Decimal("0.00"),   # не платит вовсе
    4200508: Decimal("1.05"),   # переплата
    4200604: Decimal("1.00"),
}


class Command(BaseCommand):
    help = "Создаёт демонстрационные данные (сотрудники, счета, начисления, платежи)."

    def add_arguments(self, parser):
        parser.add_argument("--months", type=int, default=6, help="Глубина истории начислений.")
        parser.add_argument("--password", default="demo12345", help="Пароль демо-сотрудников.")

    @transaction.atomic
    def handle(self, *args, **options):
        random.seed(20260827)
        call_command("bootstrap_roles")

        self._create_employees(options["password"])
        services = self._create_services()
        accounts = self._create_accounts(services)
        self._create_history(accounts, services, options["months"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Демо-данные готовы: {Account.objects.count()} счетов, "
                f"{Accruals.objects.count()} начислений, "
                f"{Payments.objects.count()} платежей.\n"
                f"Вход: i.petrova (администратор) / d.kovalev (сотрудник), "
                f"пароль «{options['password']}»."
            )
        )

    def _create_employees(self, password):
        for username, last, first, middle, role in EMPLOYEES:
            employee, created = Employee.objects.get_or_create(
                username=username,
                defaults={
                    "last_name": last,
                    "first_name": first,
                    "middle_name": middle,
                    "role": role,
                    "is_staff": role == Role.ADMIN,
                },
            )
            if created:
                employee.set_password(password)
                employee.save()
            employee.sync_group()

    def _create_services(self):
        services = {}
        for name, price, unit in SERVICES:
            service, _ = Service.objects.get_or_create(
                name=name, defaults={"base_price": price, "unit": unit}
            )
            services[name] = service
        return services

    def _create_accounts(self, services):
        today = timezone.localdate()
        tariff_start = (today.replace(day=1) - dt.timedelta(days=370)).replace(day=1)
        accounts = []

        for number, street, house, house_lit, flat, flat_lit, total, living, people in ACCOUNTS:
            account, created = Account.objects.get_or_create(
                account_number=number,
                defaults={
                    "street": street,
                    "house_num": house,
                    "house_lit": house_lit,
                    "flat_num": flat,
                    "flat_lit": flat_lit,
                    "total_s": Decimal(total),
                    "living_s": Decimal(living),
                    "resident_count": people,
                },
            )
            accounts.append(account)
            if not created:
                continue

            for last, first, middle, birth, is_main, relation, counted in RESIDENTS[number]:
                Resident.objects.create(
                    account=account,
                    last_name=last,
                    first_name=first,
                    third_name=middle,
                    birth_date=birth,
                    birth_place="г. Новосибирск",
                    snils=f"{random.randint(100, 999)}-{random.randint(100, 999)}-"
                          f"{random.randint(100, 999)} {random.randint(10, 99)}",
                    passport_series=f"40 {random.randint(10, 19)}",
                    passport_number=str(random.randint(100000, 999999)),
                    passport_issue_date=dt.date(2009, 4, 22),
                    passport_issued_by="ОУФМС России по г. Новосибирску",
                    phone=f"+7 913 {random.randint(200, 299)}-{random.randint(10, 99)}-"
                          f"{random.randint(10, 99)}",
                    relation=relation,
                    registered_from=tariff_start,
                    counted_in_accrual=counted,
                    is_main=is_main,
                )

            Contract.objects.create(
                account=account,
                contract_number=f"{number % 1000}-А/{tariff_start.year}",
                date_from=tariff_start,
                date_to=tariff_start.replace(year=tariff_start.year + 5),
            )

            for service in services.values():
                AccountTariff.objects.create(
                    account=account,
                    service=service,
                    price=service.base_price,
                    date_from=tariff_start,
                )
        return accounts

    def _create_history(self, accounts, services, months):
        """История начислений: прошлые периоды закрыты, текущий открыт."""
        from billing.tasks import monthly_accrual

        current = month_start(timezone.localdate())
        periods = []
        cursor = current
        for _ in range(months):
            periods.append(cursor)
            cursor = month_start(cursor - dt.timedelta(days=1))
        periods.reverse()

        for period in periods:
            monthly_accrual(period_month=period.isoformat())

            is_past = period != current
            for account in accounts:
                charged = sum(
                    a.accrued
                    for a in Accruals.objects.filter(account=account, period_month=period)
                )
                if not charged:
                    continue
                # У каждого счёта свой платёжный профиль, чтобы в демо
                # встречались все три состояния баланса: долг, ноль, переплата.
                ratio = PAYMENT_PROFILE[account.account_number]
                amount = (charged * ratio).quantize(Decimal("0.01"))
                if amount > 0:
                    Payments.objects.create(
                        account=account,
                        pay_date=period + dt.timedelta(days=random.randint(8, 20)),
                        sum=amount,
                        method=random.choice(["bank", "card", "cash"]),
                    )

            if is_past:
                Accruals.objects.filter(period_month=period, is_closed=False).update(
                    is_closed=True, closed_at=timezone.now()
                )
