"""Фоновые задачи начисления.

Основная задача — ``monthly_accrual``: ежемесячное автоматическое
начисление по всем активным лицевым счетам. Запускается Celery Beat
в настраиваемое число месяца (``ACCRUAL_RUN_DAY``, по умолчанию 1-е)
в 00:05.

Идемпотентность: перед созданием записи проверяется, нет ли уже
начисления за ту же тройку ``account + service + period_month``.
Повторный запуск задачи (перезапуск воркера, сбой сервера, ручной
вызов) новых записей не создаёт. Дополнительно тройку защищает
уникальный constraint в БД.
"""
from __future__ import annotations

import datetime as dt
import logging
from decimal import Decimal

from celery import shared_task
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import Account

from .models import AccountTariff, Accruals, month_start

logger = logging.getLogger(__name__)


def _resolve_period(period_month: str | dt.date | None) -> dt.date:
    if period_month is None:
        return month_start(timezone.localdate())
    if isinstance(period_month, str):
        period_month = dt.date.fromisoformat(period_month)
    return month_start(period_month)


@shared_task(name="billing.monthly_accrual", bind=True, max_retries=3)
def monthly_accrual(self=None, period_month: str | None = None, account_id: int | None = None) -> dict:
    """Начислить услуги за расчётный период.

    Для каждого активного лицевого счёта и каждой действующей записи
    ``AccountTariff`` создаётся запись ``Accruals`` по текущей ставке.
    Записи создаются открытыми (``is_closed=False``) — период закрывает
    сотрудник вручную.

    Возвращает сводку: сколько создано, сколько пропущено как уже
    существующие, сколько счетов обработано.
    """
    period = _resolve_period(period_month)
    created = skipped = 0
    accounts_processed = 0
    total_accrued = Decimal("0.00")

    accounts = Account.objects.active().order_by("account_number")
    if account_id:
        accounts = accounts.filter(pk=account_id)

    # Тарифы, действовавшие на первое число расчётного периода.
    for account in accounts.iterator(chunk_size=200):
        tariffs = (
            AccountTariff.objects.filter(account=account)
            .on_date(period)
            .select_related("service")
        )
        if not tariffs:
            continue
        accounts_processed += 1

        # Уже начисленные услуги за период — единый запрос на счёт.
        already = set(
            Accruals.objects.filter(account=account, period_month=period).values_list(
                "service_id", flat=True
            )
        )

        for tariff in tariffs:
            if tariff.service_id in already:
                skipped += 1
                continue
            if not tariff.service.active:
                continue

            amount = tariff.service.calculate(account, tariff.price)
            try:
                with transaction.atomic():
                    Accruals.objects.create(
                        account=account,
                        service=tariff.service,
                        period_month=period,
                        accrued=amount,
                        tariff_price=tariff.price,
                        is_closed=False,
                    )
            except IntegrityError:
                # Гонка с параллельным запуском: запись уже создана.
                skipped += 1
                logger.info(
                    "Начисление уже существует: счёт %s, услуга %s, период %s",
                    account.account_number,
                    tariff.service_id,
                    period,
                )
                continue

            created += 1
            total_accrued += amount

    summary = {
        "period_month": period.isoformat(),
        "accounts": accounts_processed,
        "created": created,
        "skipped": skipped,
        "total_accrued": str(total_accrued),
    }
    logger.info("Автоначисление завершено: %s", summary)
    return summary


@shared_task(name="billing.close_period")
def close_period(period_month: str | None = None) -> dict:
    """Закрыть расчётный период по всем счетам.

    После закрытия записи ``Accruals`` доступны только для чтения.
    """
    period = _resolve_period(period_month)
    now = timezone.now()
    closed = Accruals.objects.filter(period_month=period, is_closed=False).update(
        is_closed=True, closed_at=now
    )
    logger.info("Период %s закрыт, записей: %s", period, closed)
    return {"period_month": period.isoformat(), "closed": closed}


@shared_task(name="billing.recalculate_balances")
def recalculate_balances() -> dict:
    """Служебная сверка балансов (штатно баланс ведут сигналы)."""
    fixed = 0
    for account in Account.objects.all().iterator(chunk_size=200):
        before = account.balance
        after = account.recalculate_balance()
        if before != after:
            fixed += 1
            logger.warning(
                "Баланс счёта %s исправлен: %s → %s", account.account_number, before, after
            )
    return {"checked": Account.objects.count(), "fixed": fixed}
