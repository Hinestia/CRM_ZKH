"""Поддержка хранимого поля ``Account.balance``.

Баланс не пересчитывается «на лету»: каждое изменение начисления или
платежа сдвигает хранимое значение на дельту через ``F``-выражение,
поэтому операция атомарна и не зависит от гонок между воркерами.

Соглашение о знаке: начисление уменьшает баланс, платёж — увеличивает.
Отрицательный баланс = задолженность нанимателя.
"""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from accounts.models import Account

from .models import Accruals, Payments

ZERO = Decimal("0.00")


def _shift_balance(account_id: int, delta: Decimal) -> None:
    """Атомарно сместить баланс счёта на ``delta``."""
    if not delta:
        return
    Account.objects.filter(pk=account_id).update(balance=F("balance") + delta)


def _remember_previous(instance, field: str, attr: str, model) -> None:
    """Сохранить прежнее значение поля в атрибуте экземпляра."""
    if not instance.pk:
        setattr(instance, attr, None)
        return
    previous = model.objects.filter(pk=instance.pk).values(field, "account_id").first()
    setattr(instance, attr, previous)


# ── Начисления ───────────────────────────────────────────────────────────
@receiver(pre_save, sender=Accruals, dispatch_uid="billing.accrual_remember_previous")
def accrual_remember_previous(sender, instance: Accruals, **kwargs):
    _remember_previous(instance, "accrued", "_previous_state", Accruals)


@receiver(post_save, sender=Accruals, dispatch_uid="billing.accrual_apply_balance")
def accrual_apply_balance(sender, instance: Accruals, created: bool, **kwargs):
    previous = getattr(instance, "_previous_state", None)
    if created or previous is None:
        delta = -instance.accrued
        transaction.on_commit(lambda: _shift_balance(instance.account_id, delta))
        return

    # Обновление: снимаем прежнее начисление и накладываем новое.
    old_account_id = previous["account_id"]
    old_amount = previous["accrued"]
    if old_account_id == instance.account_id:
        delta = old_amount - instance.accrued
        transaction.on_commit(lambda: _shift_balance(instance.account_id, delta))
    else:
        account_id, amount = instance.account_id, instance.accrued
        transaction.on_commit(lambda: _shift_balance(old_account_id, old_amount))
        transaction.on_commit(lambda: _shift_balance(account_id, -amount))


@receiver(post_delete, sender=Accruals, dispatch_uid="billing.accrual_revert_balance")
def accrual_revert_balance(sender, instance: Accruals, **kwargs):
    account_id, amount = instance.account_id, instance.accrued
    transaction.on_commit(lambda: _shift_balance(account_id, amount))


# ── Платежи ──────────────────────────────────────────────────────────────
@receiver(pre_save, sender=Payments, dispatch_uid="billing.payment_remember_previous")
def payment_remember_previous(sender, instance: Payments, **kwargs):
    _remember_previous(instance, "sum", "_previous_state", Payments)


@receiver(post_save, sender=Payments, dispatch_uid="billing.payment_apply_balance")
def payment_apply_balance(sender, instance: Payments, created: bool, **kwargs):
    previous = getattr(instance, "_previous_state", None)
    if created or previous is None:
        delta = instance.sum
        transaction.on_commit(lambda: _shift_balance(instance.account_id, delta))
        return

    old_account_id = previous["account_id"]
    old_amount = previous["sum"]
    if old_account_id == instance.account_id:
        delta = instance.sum - old_amount
        transaction.on_commit(lambda: _shift_balance(instance.account_id, delta))
    else:
        account_id, amount = instance.account_id, instance.sum
        transaction.on_commit(lambda: _shift_balance(old_account_id, -old_amount))
        transaction.on_commit(lambda: _shift_balance(account_id, amount))


@receiver(post_delete, sender=Payments, dispatch_uid="billing.payment_revert_balance")
def payment_revert_balance(sender, instance: Payments, **kwargs):
    account_id, amount = instance.account_id, instance.sum
    transaction.on_commit(lambda: _shift_balance(account_id, -amount))
