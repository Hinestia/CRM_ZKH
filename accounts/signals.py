"""Поддержка хранимого поля ``Account.resident_count``.

Количество проживающих участвует в начислении услуг с единицей
«₽ с проживающего», поэтому оно должно отражать карточки жильцов,
а не расходиться с ними. Поле пересчитывается при каждом изменении
состава: добавлении, правке (в том числе снятии флага «Учитывать
в начислении») и удалении записи.

Счета без единой карточки жильца сохраняют введённое вручную
значение — см. ``Account.recount_residents``.
"""
from __future__ import annotations

from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .models import Account, Resident


def _recount(account_id: int) -> None:
    account = Account.objects.filter(pk=account_id).first()
    if account is not None:
        account.recount_residents()


@receiver(pre_save, sender=Resident, dispatch_uid="accounts.resident_remember_account")
def resident_remember_account(sender, instance: Resident, **kwargs):
    """Запомнить прежний счёт: жильца могли перенести на другой."""
    if not instance.pk:
        instance._previous_account_id = None
        return
    instance._previous_account_id = (
        Resident.objects.filter(pk=instance.pk)
        .values_list("account_id", flat=True)
        .first()
    )


@receiver(post_save, sender=Resident, dispatch_uid="accounts.resident_recount")
def resident_recount(sender, instance: Resident, **kwargs):
    previous_id = getattr(instance, "_previous_account_id", None)
    if previous_id is not None and previous_id != instance.account_id:
        _recount(previous_id)
    _recount(instance.account_id)


@receiver(post_delete, sender=Resident, dispatch_uid="accounts.resident_recount_on_delete")
def resident_recount_on_delete(sender, instance: Resident, **kwargs):
    _recount(instance.account_id)
