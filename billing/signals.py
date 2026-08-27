"""Поддержка хранимого поля ``Account.balance``.

Баланс не пересчитывается «на лету»: каждое изменение начисления или
платежа сдвигает хранимое значение на дельту через ``F``-выражение.
Сдвиг выполняется одним UPDATE в той же транзакции, что и сама запись,
поэтому он атомарен, не зависит от гонок между воркерами Celery
и откатывается вместе с транзакцией, если она не завершилась.

Соглашение о знаке: начисление уменьшает баланс, платёж — увеличивает.
Отрицательный баланс = задолженность нанимателя.
"""
from __future__ import annotations

from decimal import Decimal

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


def _remember_previous(instance, field: str, model) -> None:
    """Сохранить прежние значения полей в ``instance._previous_state``.

    Нужно, чтобы при обновлении снять с баланса старую сумму и наложить
    новую — в том числе когда запись переносят на другой лицевой счёт.
    """
    if not instance.pk:
        instance._previous_state = None
        return
    instance._previous_state = (
        model.objects.filter(pk=instance.pk).values(field, "account_id").first()
    )


def _apply_change(instance, field: str, sign: int, created: bool) -> None:
    """Общая логика для начислений и платежей.

    ``sign`` задаёт направление: −1 для начислений, +1 для платежей.
    """
    amount = getattr(instance, field)
    previous = getattr(instance, "_previous_state", None)

    if created or previous is None:
        _shift_balance(instance.account_id, sign * amount)
        return

    old_account_id = previous["account_id"]
    old_amount = previous[field]
    if old_account_id == instance.account_id:
        _shift_balance(instance.account_id, sign * (amount - old_amount))
    else:
        # Запись перенесена на другой счёт: снимаем со старого, кладём на новый.
        _shift_balance(old_account_id, -sign * old_amount)
        _shift_balance(instance.account_id, sign * amount)


# ── Начисления: уменьшают баланс ─────────────────────────────────────────
@receiver(pre_save, sender=Accruals, dispatch_uid="billing.accrual_remember_previous")
def accrual_remember_previous(sender, instance: Accruals, **kwargs):
    _remember_previous(instance, "accrued", Accruals)


@receiver(post_save, sender=Accruals, dispatch_uid="billing.accrual_apply_balance")
def accrual_apply_balance(sender, instance: Accruals, created: bool, **kwargs):
    _apply_change(instance, "accrued", sign=-1, created=created)


@receiver(post_delete, sender=Accruals, dispatch_uid="billing.accrual_revert_balance")
def accrual_revert_balance(sender, instance: Accruals, **kwargs):
    _shift_balance(instance.account_id, instance.accrued)


# ── Платежи: увеличивают баланс ──────────────────────────────────────────
@receiver(pre_save, sender=Payments, dispatch_uid="billing.payment_remember_previous")
def payment_remember_previous(sender, instance: Payments, **kwargs):
    _remember_previous(instance, "sum", Payments)


@receiver(post_save, sender=Payments, dispatch_uid="billing.payment_apply_balance")
def payment_apply_balance(sender, instance: Payments, created: bool, **kwargs):
    _apply_change(instance, "sum", sign=1, created=created)


@receiver(post_delete, sender=Payments, dispatch_uid="billing.payment_revert_balance")
def payment_revert_balance(sender, instance: Payments, **kwargs):
    _shift_balance(instance.account_id, -instance.sum)
