"""Лицевые счета, жильцы и договоры найма."""
from __future__ import annotations

from decimal import Decimal

from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.urls import reverse


class AccountQuerySet(models.QuerySet):
    def active(self):
        return self.filter(status=True)

    def with_debt(self):
        return self.filter(balance__lt=0)

    def with_credit(self):
        return self.filter(balance__gt=0)

    def settled(self):
        return self.filter(balance=0)


class Account(models.Model):
    """Лицевой счёт — центральная сущность системы.

    ``balance`` — хранимое поле: отрицательное значение означает
    задолженность нанимателя, положительное — переплату. Поле
    поддерживается сигналами ``post_save``/``post_delete`` на
    ``Accruals`` и ``Payments`` (см. ``billing.signals``), пересчёт
    «на лету» в обычном режиме не выполняется.
    """

    account_number = models.BigIntegerField("Номер лицевого счёта", unique=True, db_index=True)

    street = models.CharField("Улица", max_length=255)
    house_num = models.CharField("Номер дома", max_length=16)
    house_lit = models.CharField("Литера дома", max_length=16, blank=True)
    flat_num = models.CharField("Номер квартиры", max_length=16, blank=True)
    flat_lit = models.CharField("Литера квартиры", max_length=16, blank=True)

    total_s = models.DecimalField(
        "Площадь общая, м²",
        max_digits=8,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    living_s = models.DecimalField(
        "Площадь жилая, м²",
        max_digits=8,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    resident_count = models.PositiveSmallIntegerField(
        "Количество проживающих",
        default=0,
        help_text=(
            "Пока по счёту не заведены карточки жильцов, значение вводится "
            "вручную. Как только появляется хотя бы одна карточка, поле "
            "пересчитывается автоматически по проживающим с флагом "
            "«Учитывать в начислении»."
        ),
    )

    balance = models.DecimalField(
        "Баланс, ₽",
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Отрицательный — задолженность, положительный — переплата.",
    )
    status = models.BooleanField("Счёт активен", default=True)

    manager = models.ForeignKey(
        "users.Employee",
        verbose_name="Ответственный сотрудник",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_accounts",
    )

    created_at = models.DateTimeField("Создан", auto_now_add=True)
    updated_at = models.DateTimeField("Изменён", auto_now=True)

    objects = AccountQuerySet.as_manager()

    class Meta:
        verbose_name = "лицевой счёт"
        verbose_name_plural = "лицевые счета"
        ordering = ("account_number",)
        constraints = [
            models.CheckConstraint(
                condition=Q(living_s__lte=models.F("total_s")),
                name="account_living_area_lte_total",
            ),
            models.CheckConstraint(
                condition=Q(total_s__gte=Decimal("0")) & Q(living_s__gte=Decimal("0")),
                name="account_areas_non_negative",
            ),
        ]
        indexes = [
            models.Index(fields=["street", "house_num", "flat_num"], name="account_address_idx"),
            models.Index(fields=["balance"], name="account_balance_idx"),
        ]

    def __str__(self) -> str:
        return f"№ {self.account_number} — {self.get_full_address()}"

    def get_absolute_url(self) -> str:
        return reverse("accounts:account_detail", args=[self.pk])

    # ── Адрес ───────────────────────────────────────────────────────────
    def get_full_address(self) -> str:
        """Единая точка формирования адреса для всей системы.

        Формат: ``{street}, д.{house_num} к.{house_lit}, кв.{flat_num}{flat_lit}``
        Например: «проспект Ленина, д.65 к.а, кв.10».

        Пустые компоненты пропускаются, поэтому метод корректно работает
        и для частного дома без квартиры. Менять формат адреса в квитанциях,
        договорах и отчётах следует только здесь.
        """
        parts: list[str] = [self.street.strip()] if self.street else []
        if self.house_num:
            house = f"д.{self.house_num}".strip()
            if self.house_lit:
                house = f"{house} к.{self.house_lit}"
            parts.append(house)
        if self.flat_num:
            flat = f"кв.{self.flat_num}"
            if self.flat_lit:
                flat = f"{flat}{self.flat_lit}"
            parts.append(flat)
        return ", ".join(parts) if parts else "—"

    # Удобный псевдоним для шаблонов: {{ account.full_address }}
    full_address = property(get_full_address)

    # ── Связанные сущности ──────────────────────────────────────────────
    @property
    def main_resident(self):
        """Наниматель — единственный житель с ``is_main=True``."""
        return self.residents.filter(is_main=True).first()

    @property
    def active_contract(self):
        return self.contracts.filter(closed=False).order_by("-date_from").first()

    def active_tariffs(self):
        """Действующие записи истории тарифов (``date_to IS NULL``)."""
        return self.tariffs.filter(date_to__isnull=True).select_related("service")

    # ── Баланс ──────────────────────────────────────────────────────────
    @property
    def has_debt(self) -> bool:
        return self.balance < 0

    @property
    def has_credit(self) -> bool:
        return self.balance > 0

    @property
    def debt_amount(self) -> Decimal:
        """Сумма задолженности положительным числом (0, если долга нет)."""
        return -self.balance if self.balance < 0 else Decimal("0.00")

    @property
    def balance_state(self) -> str:
        """``debt`` / ``credit`` / ``zero`` — используется в шаблонах."""
        if self.balance < 0:
            return "debt"
        if self.balance > 0:
            return "credit"
        return "zero"

    def recount_residents(self, save: bool = True) -> int:
        """Пересчитать ``resident_count`` по карточкам проживающих.

        Учитываются жильцы с ``counted_in_accrual=True``: временно
        отсутствующие в начислении не участвуют.

        Если карточек жильцов нет вовсе — счёт перенесён из старой
        системы и подробности ещё не заведены, — введённое вручную
        значение сохраняется: обнулять его и недоначислять нельзя.
        """
        if not self.residents.exists():
            return self.resident_count

        count = self.residents.filter(counted_in_accrual=True).count()
        self.resident_count = count
        if save:
            Account.objects.filter(pk=self.pk).update(resident_count=count)
        return count

    def recalculate_balance(self, save: bool = True) -> Decimal:
        """Полный пересчёт баланса из начислений и платежей.

        Штатно баланс поддерживается сигналами; этот метод — инструмент
        восстановления целостности (management-команда ``recalc_balances``).
        """
        from billing.models import Accruals, Payments

        accrued = Accruals.objects.filter(account=self).aggregate(
            total=models.Sum("accrued")
        )["total"] or Decimal("0.00")
        paid = Payments.objects.filter(account=self).aggregate(
            total=models.Sum("sum")
        )["total"] or Decimal("0.00")
        self.balance = (paid - accrued).quantize(Decimal("0.01"))
        if save:
            Account.objects.filter(pk=self.pk).update(balance=self.balance)
        return self.balance


class Resident(models.Model):
    """Наниматель (``is_main=True``) или проживающий по лицевому счёту."""

    SNILS_VALIDATOR = RegexValidator(
        r"^\d{3}-\d{3}-\d{3} \d{2}$",
        "СНИЛС указывается в формате 123-456-789 01.",
    )

    class Relation(models.TextChoices):
        MAIN = "main", "Наниматель"
        SPOUSE = "spouse", "Супруг(а)"
        CHILD = "child", "Сын / дочь"
        PARENT = "parent", "Родитель"
        OTHER = "other", "Иное"

    account = models.ForeignKey(
        Account,
        verbose_name="Лицевой счёт",
        on_delete=models.CASCADE,
        related_name="residents",
    )
    last_name = models.CharField("Фамилия", max_length=100)
    first_name = models.CharField("Имя", max_length=100)
    third_name = models.CharField("Отчество", max_length=100, blank=True)
    birth_date = models.DateField("Дата рождения", null=True, blank=True)
    birth_place = models.CharField("Место рождения", max_length=255, blank=True)

    phone = models.CharField("Телефон", max_length=32, blank=True)
    email = models.EmailField("Email", blank=True)
    snils = models.CharField(
        "СНИЛС",
        max_length=14,
        blank=True,
        validators=[SNILS_VALIDATOR],
    )

    passport_series = models.CharField("Серия паспорта", max_length=10, blank=True)
    passport_number = models.CharField("Номер паспорта", max_length=10, blank=True)
    passport_issue_date = models.DateField("Дата выдачи паспорта", null=True, blank=True)
    passport_issued_by = models.CharField("Кем выдан", max_length=255, blank=True)

    relation = models.CharField(
        "Родство",
        max_length=16,
        choices=Relation.choices,
        default=Relation.OTHER,
    )
    registered_from = models.DateField("Зарегистрирован с", null=True, blank=True)
    counted_in_accrual = models.BooleanField("Учитывать в начислении", default=True)
    is_main = models.BooleanField("Наниматель", default=False)

    created_at = models.DateTimeField("Создан", auto_now_add=True)
    updated_at = models.DateTimeField("Изменён", auto_now=True)

    class Meta:
        verbose_name = "проживающий"
        verbose_name_plural = "проживающие"
        ordering = ("-is_main", "last_name", "first_name")
        constraints = [
            # На один лицевой счёт — не более одного нанимателя.
            models.UniqueConstraint(
                fields=["account"],
                condition=Q(is_main=True),
                name="resident_single_main_per_account",
            ),
        ]

    def __str__(self) -> str:
        return self.full_name

    @property
    def full_name(self) -> str:
        return " ".join(p for p in (self.last_name, self.first_name, self.third_name) if p)

    @property
    def short_name(self) -> str:
        """«Соколова М. И.» — для таблиц и реестров."""
        initials = "".join(f"{p[0]}." for p in (self.first_name, self.third_name) if p)
        return f"{self.last_name} {initials}".strip()

    @property
    def initials(self) -> str:
        return "".join(p[0] for p in (self.last_name, self.first_name) if p).upper()

    @property
    def passport_full(self) -> str:
        if not (self.passport_series or self.passport_number):
            return ""
        return f"{self.passport_series} № {self.passport_number}".strip()

    @property
    def relation_label(self) -> str:
        return "наниматель" if self.is_main else self.get_relation_display().lower()

    def save(self, *args, **kwargs):
        if self.is_main:
            self.relation = self.Relation.MAIN
        super().save(*args, **kwargs)


class Contract(models.Model):
    """Договор найма по лицевому счёту."""

    account = models.ForeignKey(
        Account,
        verbose_name="Лицевой счёт",
        on_delete=models.CASCADE,
        related_name="contracts",
    )
    contract_number = models.CharField("Номер договора", max_length=64)
    date_from = models.DateField("Дата начала")
    date_to = models.DateField("Дата окончания", null=True, blank=True)
    closed = models.BooleanField("Закрыт", default=False)

    created_at = models.DateTimeField("Создан", auto_now_add=True)
    updated_at = models.DateTimeField("Изменён", auto_now=True)

    class Meta:
        verbose_name = "договор"
        verbose_name_plural = "договоры"
        ordering = ("-date_from",)
        constraints = [
            models.UniqueConstraint(
                fields=["account", "contract_number"],
                name="contract_unique_number_per_account",
            ),
            models.CheckConstraint(
                condition=Q(date_to__isnull=True) | Q(date_to__gte=models.F("date_from")),
                name="contract_dates_ordered",
            ),
            # Действующий договор по счёту может быть только один.
            models.UniqueConstraint(
                fields=["account"],
                condition=Q(closed=False),
                name="contract_single_open_per_account",
            ),
        ]

    def __str__(self) -> str:
        return f"№ {self.contract_number}"

    @property
    def state_label(self) -> str:
        return "закрыт" if self.closed else "открыт"
