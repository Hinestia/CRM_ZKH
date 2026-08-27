"""Прикладные операции над лицевым счётом."""
from __future__ import annotations

import datetime as dt

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Account, Contract


@transaction.atomic
def open_contract(
    account: Account,
    contract_number: str,
    date_from: dt.date,
    date_to: dt.date | None = None,
    close_previous: bool = True,
) -> Contract:
    """Открыть новый договор, закрыв предыдущий действующий.

    Предыдущий договор закрывается датой, предшествующей ``date_from``,
    чтобы периоды действия не пересекались.
    """
    current = (
        Contract.objects.select_for_update()
        .filter(account=account, closed=False)
        .order_by("-date_from")
        .first()
    )
    if current is not None:
        if not close_previous:
            raise ValidationError(
                f"По счёту уже открыт договор № {current.contract_number}. "
                "Закройте его перед созданием нового."
            )
        if current.date_from >= date_from:
            raise ValidationError(
                "Новый договор не может начинаться раньше действующего "
                f"(№ {current.contract_number} от {current.date_from:%d.%m.%Y})."
            )
        current.closed = True
        current.date_to = min(
            filter(None, [current.date_to, date_from - dt.timedelta(days=1)])
        )
        current.save(update_fields=["closed", "date_to"])

    return Contract.objects.create(
        account=account,
        contract_number=contract_number,
        date_from=date_from,
        date_to=date_to,
        closed=False,
    )
