"""Услуги, история тарифов, начисления и платежи."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone


def month_start(value: dt.date | None = None) -> dt.date:
    """Первое число месяца — канонический вид ``period_month``."""
    value = value or timezone.localdate()
    return value.replace(day=1)


class ClosedPeriodError(ValidationError):
    """Попытка изменить начисление за закрытый период."""

    default_message = (
        "Период закрыт: начисление больше нельзя изменять или удалять. "
        "Для исправления оформите перерасчёт в текущем периоде."
    )

    def __init__(self, message: str | None = None):
        super().__init__(message or self.default_message, code="period_closed")


class Service(models.Model):
    """Справочник услуг ЖКУ."""

    class Unit(models.TextChoices):
        SQUARE_METER = "m2", "₽ за м²"
        RESIDENT = "person", "₽ с проживающего"
        FLAT = "flat", "₽ с лицевого счёта"

    name = models.CharField("Наименование", max_length=255, unique=True)
    base_price = models.DecimalField(
        "Базовый тариф",
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    unit = models.CharField(
        "Единица начисления",
        max_length=16,
        choices=Unit.choices,
        default=Unit.SQUARE_METER,
    )
    active = models.BooleanField("Действует", default=True)

    class Meta:
        verbose_name = "услуга"
        verbose_name_plural = "услуги"
        ordering = ("name",)

    def __str__(self) -> str:
        return self.name

    def calculate(self, account, price: Decimal) -> Decimal:
        """Сумма начисления услуги для лицевого счёта по ставке ``price``.

        База зависит от единицы начисления: общая площадь, количество
        проживающих или сам лицевой счёт. ``resident_count`` ведут
        сигналы приложения ``accounts``: в нём учтены только жильцы
        с флагом «Учитывать в начислении».
        """
        if self.unit == self.Unit.SQUARE_METER:
            base = account.total_s or Decimal("0.00")
        elif self.unit == self.Unit.RESIDENT:
            base = Decimal(account.resident_count or 0)
        else:
            base = Decimal("1")
        return (Decimal(price) * base).quantize(Decimal("0.01"))


class AccountTariffQuerySet(models.QuerySet):
    def active(self):
        return self.filter(date_to__isnull=True)

    def on_date(self, day: dt.date):
        return self.filter(date_from__lte=day).filter(
            Q(date_to__isnull=True) | Q(date_to__gte=day)
        )


class AccountTariff(models.Model):
    """История тарифов по лицевому счёту.

    Активная запись — та, у которой ``date_to IS NULL``. При смене тарифа
    текущая запись закрывается (``date_to`` = день, предшествующий началу
    новой), и создаётся новая. Прошлые начисления не пересчитываются.
    """

    account = models.ForeignKey(
        "accounts.Account",
        verbose_name="Лицевой счёт",
        on_delete=models.CASCADE,
        related_name="tariffs",
    )
    service = models.ForeignKey(
        Service,
        verbose_name="Услуга",
        on_delete=models.PROTECT,
        related_name="tariffs",
    )
    price = models.DecimalField(
        "Ставка",
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    date_from = models.DateField("Действует с")
    date_to = models.DateField(
        "Действует по",
        null=True,
        blank=True,
        help_text="Пусто — тариф действует сейчас.",
    )

    created_at = models.DateTimeField("Создан", auto_now_add=True)

    objects = AccountTariffQuerySet.as_manager()

    class Meta:
        verbose_name = "тариф лицевого счёта"
        verbose_name_plural = "история тарифов"
        ordering = ("-date_from", "service__name")
        constraints = [
            # По одной услуге у счёта может быть только один активный тариф.
            models.UniqueConstraint(
                fields=["account", "service"],
                condition=Q(date_to__isnull=True),
                name="tariff_single_active_per_service",
            ),
            models.CheckConstraint(
                condition=Q(date_to__isnull=True) | Q(date_to__gte=models.F("date_from")),
                name="tariff_dates_ordered",
            ),
        ]
        indexes = [
            models.Index(fields=["account", "service", "date_from"], name="tariff_lookup_idx"),
        ]

    def __str__(self) -> str:
        end = self.date_to.strftime("%d.%m.%Y") if self.date_to else "н. в."
        return f"{self.service.name}: {self.price} ({self.date_from:%d.%m.%Y} — {end})"

    @property
    def is_active(self) -> bool:
        return self.date_to is None

    @classmethod
    @transaction.atomic
    def change(
        cls,
        account,
        service: Service,
        price: Decimal,
        date_from: dt.date | None = None,
    ) -> "AccountTariff":
        """Сменить тариф: закрыть активную запись и открыть новую.

        Активная запись закрывается днём, предшествующим ``date_from``
        (по умолчанию ``date_from`` — сегодня, значит ``date_to`` — вчера).
        Прошлые начисления не пересчитываются.
        """
        date_from = date_from or timezone.localdate()
        current = (
            cls.objects.select_for_update()
            .filter(account=account, service=service, date_to__isnull=True)
            .first()
        )
        if current is not None:
            if current.date_from > date_from:
                raise ValidationError(
                    "Новый тариф не может начинаться раньше действующего "
                    f"(действует с {current.date_from:%d.%m.%Y})."
                )
            current.date_to = date_from - dt.timedelta(days=1)
            current.save(update_fields=["date_to"])
        return cls.objects.create(
            account=account,
            service=service,
            price=price,
            date_from=date_from,
        )


class AccrualsQuerySet(models.QuerySet):
    def open_periods(self):
        return self.filter(is_closed=False)

    def for_period(self, period: dt.date):
        return self.filter(period_month=month_start(period))


class Accruals(models.Model):
    """Начисление по услуге за расчётный период (месяц).

    ``period_month`` всегда хранит первое число месяца. Запись за
    закрытый период (``is_closed=True``) редактированию не подлежит —
    защита реализована в ``save()``/``delete()`` и продублирована
    в сериализаторах DRF и формах.
    """

    account = models.ForeignKey(
        "accounts.Account",
        verbose_name="Лицевой счёт",
        on_delete=models.CASCADE,
        related_name="accruals",
    )
    service = models.ForeignKey(
        Service,
        verbose_name="Услуга",
        on_delete=models.PROTECT,
        related_name="accruals",
    )
    period_month = models.DateField("Расчётный период", db_index=True)
    accrued = models.DecimalField("Начислено, ₽", max_digits=12, decimal_places=2)
    tariff_price = models.DecimalField(
        "Ставка на момент начисления",
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    is_closed = models.BooleanField("Период закрыт", default=False)
    closed_at = models.DateTimeField("Дата закрытия", null=True, blank=True)

    created_at = models.DateTimeField("Создано", auto_now_add=True)
    updated_at = models.DateTimeField("Изменено", auto_now=True)

    objects = AccrualsQuerySet.as_manager()

    class Meta:
        verbose_name = "начисление"
        verbose_name_plural = "начисления"
        ordering = ("-period_month", "service__name")
        constraints = [
            # Идемпотентность автоначисления: одна запись на
            # счёт + услугу + период.
            models.UniqueConstraint(
                fields=["account", "service", "period_month"],
                name="accrual_unique_per_period",
            ),
            models.CheckConstraint(
                condition=Q(is_closed=False, closed_at__isnull=True)
                | Q(is_closed=True, closed_at__isnull=False),
                name="accrual_closed_at_matches_flag",
            ),
        ]
        indexes = [
            models.Index(fields=["account", "period_month"], name="accrual_account_period_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.period_month:%m.%Y} · {self.service.name} · {self.accrued} ₽"

    @property
    def period_label(self) -> str:
        months = (
            "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
            "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
        )
        return f"{months[self.period_month.month - 1]} {self.period_month.year}"

    def close(self, *, commit: bool = True) -> None:
        """Закрыть период по этой записи."""
        if self.is_closed:
            return
        self.is_closed = True
        self.closed_at = timezone.now()
        if commit:
            # Обходим защиту save(): закрытие — легальная операция.
            Accruals.objects.filter(pk=self.pk).update(
                is_closed=True, closed_at=self.closed_at
            )

    def clean(self):
        super().clean()
        if self.period_month:
            self.period_month = month_start(self.period_month)

    def save(self, *args, **kwargs):
        if self.period_month:
            self.period_month = month_start(self.period_month)
        if self.pk:
            stored = (
                Accruals.objects.filter(pk=self.pk)
                .values("is_closed", "closed_at")
                .first()
            )
            # Изменять можно только запись открытого периода. Единственное
            # разрешённое изменение закрытой записи — само закрытие
            # (переход False → True в этом же вызове save()).
            if stored and stored["is_closed"] and self.is_closed:
                raise ClosedPeriodError()
            if stored and stored["is_closed"] and not self.is_closed:
                raise ClosedPeriodError(
                    "Закрытый период нельзя открыть обратно: "
                    "оформите перерасчёт в текущем периоде."
                )
        if self.is_closed and self.closed_at is None:
            self.closed_at = timezone.now()
        if not self.is_closed:
            self.closed_at = None
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.is_closed:
            raise ClosedPeriodError(
                "Начисление за закрытый период удалить нельзя."
            )
        return super().delete(*args, **kwargs)


class Payments(models.Model):
    """Поступивший платёж по лицевому счёту."""

    class Method(models.TextChoices):
        CASH = "cash", "Наличные"
        CARD = "card", "Банковская карта"
        BANK = "bank", "Банковский перевод"
        OTHER = "other", "Иное"

    account = models.ForeignKey(
        "accounts.Account",
        verbose_name="Лицевой счёт",
        on_delete=models.CASCADE,
        related_name="payments",
    )
    pay_date = models.DateField("Дата платежа", default=timezone.localdate, db_index=True)
    sum = models.DecimalField(
        "Сумма, ₽",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    method = models.CharField(
        "Способ оплаты",
        max_length=16,
        choices=Method.choices,
        default=Method.BANK,
    )
    comment = models.CharField("Комментарий", max_length=255, blank=True)
    registered_by = models.ForeignKey(
        "users.Employee",
        verbose_name="Принял",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="registered_payments",
    )

    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        verbose_name = "платёж"
        verbose_name_plural = "платежи"
        ordering = ("-pay_date", "-id")
        constraints = [
            models.CheckConstraint(
                condition=Q(sum__gt=Decimal("0")),
                name="payment_sum_positive",
            ),
        ]
        indexes = [
            models.Index(fields=["account", "pay_date"], name="payment_account_date_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.pay_date:%d.%m.%Y} · {self.sum} ₽"
