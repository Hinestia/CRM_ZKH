"""Отчёты и ведомости (PDF через WeasyPrint)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from accounts.models import Account, Contract
from billing.models import Accruals, Payments, month_start

from .generators import organization_context, render_pdf
from .utils import date_ru, money, period_ru

# Ключ отчёта → (название, пояснение, иконка Phosphor)
REPORTS = {
    "accruals": (
        "Ведомость начислений за период",
        "по всем лицевым счетам, с разбивкой по услугам",
        "ph ph-table",
    ),
    "payments": (
        "Ведомость оплат",
        "поступления по дням и способам оплаты",
        "ph ph-currency-rub",
    ),
    "debtors": (
        "Реестр задолженности",
        "счета с долгом, суммы и контакты нанимателей",
        "ph ph-warning-circle",
    ),
    "turnover": (
        "Оборотная ведомость по счетам",
        "сальдо на начало, начислено, оплачено, сальдо на конец",
        "ph ph-arrows-left-right",
    ),
    "contracts": (
        "Список договоров найма",
        "действующие и закрытые договоры с датами",
        "ph ph-files",
    ),
}


def report_catalog() -> list[dict]:
    return [
        {"key": key, "name": name, "note": note, "icon": icon}
        for key, (name, note, icon) in REPORTS.items()
    ]


def _next_month(period: dt.date) -> dt.date:
    return (period.replace(day=28) + dt.timedelta(days=7)).replace(day=1)


def build_report(key: str, period: dt.date, base_url: str | None = None) -> tuple[bytes, str]:
    """Сформировать отчёт ``key`` за период и вернуть ``(pdf, filename)``."""
    if key not in REPORTS:
        raise ValueError(f"Неизвестный отчёт: {key}")

    period = month_start(period)
    builder = {
        "accruals": _accruals_report,
        "payments": _payments_report,
        "debtors": _debtors_report,
        "turnover": _turnover_report,
        "contracts": _contracts_report,
    }[key]

    context = builder(period)
    context.update(
        {
            "title": REPORTS[key][0],
            "period_label": period_ru(period),
            "generated_at": date_ru(timezone.localdate()),
            **organization_context(),
        }
    )
    pdf = render_pdf("documents/pdf/report.html", context, base_url)
    return pdf, f"otchet_{key}_{period:%Y-%m}.pdf"


def _accruals_report(period: dt.date) -> dict:
    rows = (
        Accruals.objects.filter(period_month=period)
        .select_related("account", "service")
        .order_by("account__account_number", "service__name")
    )
    by_service = (
        Accruals.objects.filter(period_month=period)
        .values("service__name")
        .annotate(total=Sum("accrued"))
        .order_by("service__name")
    )
    total = rows.aggregate(total=Sum("accrued"))["total"] or Decimal("0.00")
    return {
        "columns": ["Лицевой счёт", "Адрес", "Услуга", "Начислено, ₽"],
        "rows": [
            [
                str(row.account.account_number),
                row.account.get_full_address(),
                row.service.name,
                money(row.accrued),
            ]
            for row in rows
        ],
        "summary": [(item["service__name"], money(item["total"])) for item in by_service],
        "total_label": "Итого начислено",
        "total_value": money(total),
        "numeric_columns": [3],
    }


def _payments_report(period: dt.date) -> dict:
    end = _next_month(period)
    rows = (
        Payments.objects.filter(pay_date__gte=period, pay_date__lt=end)
        .select_related("account")
        .order_by("pay_date", "account__account_number")
    )
    by_method = (
        rows.values("method").annotate(total=Sum("sum")).order_by("method")
    )
    method_labels = dict(Payments.Method.choices)
    total = rows.aggregate(total=Sum("sum"))["total"] or Decimal("0.00")
    return {
        "columns": ["Дата", "Лицевой счёт", "Адрес", "Способ", "Сумма, ₽"],
        "rows": [
            [
                date_ru(row.pay_date),
                str(row.account.account_number),
                row.account.get_full_address(),
                row.get_method_display(),
                money(row.sum),
            ]
            for row in rows
        ],
        "summary": [
            (method_labels.get(item["method"], item["method"]), money(item["total"]))
            for item in by_method
        ],
        "total_label": "Итого поступило",
        "total_value": money(total),
        "numeric_columns": [4],
    }


def _debtors_report(period: dt.date) -> dict:
    accounts = (
        Account.objects.with_debt()
        .prefetch_related("residents")
        .order_by("balance")
    )
    total = accounts.aggregate(total=Sum("balance"))["total"] or Decimal("0.00")
    rows = []
    for account in accounts:
        resident = account.main_resident
        rows.append(
            [
                str(account.account_number),
                account.get_full_address(),
                resident.short_name if resident else "—",
                resident.phone if resident else "",
                money(account.debt_amount),
            ]
        )
    return {
        "columns": ["Лицевой счёт", "Адрес", "Наниматель", "Телефон", "Долг, ₽"],
        "rows": rows,
        "summary": [("Счетов с задолженностью", str(len(rows)))],
        "total_label": "Итого задолженность",
        "total_value": money(-total),
        "numeric_columns": [4],
    }


def _turnover_report(period: dt.date) -> dict:
    end = _next_month(period)
    rows = []
    total_charged = total_paid = Decimal("0.00")
    accounts = Account.objects.active().order_by("account_number")
    for account in accounts:
        charged = Accruals.objects.filter(
            account=account, period_month=period
        ).aggregate(total=Sum("accrued"))["total"] or Decimal("0.00")
        paid = Payments.objects.filter(
            account=account, pay_date__gte=period, pay_date__lt=end
        ).aggregate(total=Sum("sum"))["total"] or Decimal("0.00")
        if not charged and not paid:
            continue
        closing = account.balance
        opening = closing + charged - paid
        total_charged += charged
        total_paid += paid
        rows.append(
            [
                str(account.account_number),
                account.get_full_address(),
                money(opening),
                money(charged),
                money(paid),
                money(closing),
            ]
        )
    return {
        "columns": [
            "Лицевой счёт",
            "Адрес",
            "Сальдо на начало",
            "Начислено",
            "Оплачено",
            "Сальдо на конец",
        ],
        "rows": rows,
        "summary": [
            ("Начислено за период", money(total_charged)),
            ("Оплачено за период", money(total_paid)),
        ],
        "total_label": "Разница (начислено − оплачено)",
        "total_value": money(total_charged - total_paid),
        "numeric_columns": [2, 3, 4, 5],
    }


def _contracts_report(period: dt.date) -> dict:
    contracts = (
        Contract.objects.select_related("account")
        .order_by("closed", "-date_from")
    )
    rows = [
        [
            contract.contract_number,
            str(contract.account.account_number),
            contract.account.get_full_address(),
            date_ru(contract.date_from),
            date_ru(contract.date_to),
            contract.state_label,
        ]
        for contract in contracts
    ]
    open_count = sum(1 for contract in contracts if not contract.closed)
    return {
        "columns": ["Договор", "Лицевой счёт", "Адрес", "Начало", "Окончание", "Статус"],
        "rows": rows,
        "summary": [
            ("Действующих договоров", str(open_count)),
            ("Всего договоров", str(len(rows))),
        ],
        "total_label": "Всего записей",
        "total_value": str(len(rows)),
        "numeric_columns": [],
    }
