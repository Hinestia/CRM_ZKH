"""Генерация печатных форм.

* Договоры — ``docxtpl`` по шаблону Word из ``documents/templates_docx``.
* Квитанции и отчёты — ``WeasyPrint`` по HTML-шаблонам Django.

Импорты тяжёлых библиотек — ленивые: приложение поднимается и работает,
даже если системные зависимости WeasyPrint не установлены; ошибка
возникнет только при фактической генерации PDF.
"""
from __future__ import annotations

import datetime as dt
import io
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum
from django.template.loader import render_to_string
from django.utils import timezone

from billing.models import Accruals, Payments, month_start

from .utils import amount_in_words, date_long_ru, date_ru, money, period_ru

CONTRACT_TEMPLATE = "contract.docx"


class TemplateMissingError(FileNotFoundError):
    """Шаблон Word не найден в ``documents/templates_docx``."""


# ── Общий контекст ───────────────────────────────────────────────────────
def organization_context() -> dict:
    return {
        "org_name": settings.ORGANIZATION_NAME,
        "org_inn": settings.ORGANIZATION_INN,
        "org_address": settings.ORGANIZATION_ADDRESS,
    }


def account_context(account) -> dict:
    """Данные лицевого счёта для любой печатной формы.

    Адрес берётся из ``Account.get_full_address()`` — единой точки
    формирования адреса в системе.

    Баланс и количество проживающих перечитываются из базы: оба поля
    ведут сигналы, обновляя строку счёта напрямую, поэтому переданный
    экземпляр может держать устаревшие значения — а печатать
    устаревшее сальдо в квитанции нельзя.
    """
    account.refresh_from_db(fields=["balance", "resident_count"])
    resident = account.main_resident
    contract = account.active_contract
    return {
        "account": account,
        "account_number": account.account_number,
        "address": account.get_full_address(),
        "total_s": account.total_s,
        "living_s": account.living_s,
        # Текстовые варианты для .docx: docxtpl подставляет значения как
        # есть, локализация Django на него не распространяется.
        "total_s_text": money(account.total_s),
        "living_s_text": money(account.living_s),
        # resident_count — база начисления (жильцы с флагом
        # «Учитывать в начислении»); residents_total — все карточки.
        # В договоре уместно первое, в квитанции — второе.
        "resident_count": account.resident_count,
        "residents_total": account.residents.count(),
        "balance": account.balance,
        "balance_text": money(account.balance),
        "debt_text": money(account.debt_amount),
        "resident": resident,
        "resident_name": resident.full_name if resident else "—",
        "resident_short": resident.short_name if resident else "—",
        "resident_birth_date": date_ru(resident.birth_date) if resident else "—",
        "resident_birth_place": resident.birth_place if resident else "",
        "resident_passport": resident.passport_full if resident else "",
        "resident_passport_series": resident.passport_series if resident else "",
        "resident_passport_number": resident.passport_number if resident else "",
        "resident_passport_issued_by": resident.passport_issued_by if resident else "",
        "resident_passport_issue_date": (
            date_ru(resident.passport_issue_date) if resident else "—"
        ),
        "resident_snils": resident.snils if resident else "",
        "resident_phone": resident.phone if resident else "",
        "resident_email": resident.email if resident else "",
        "contract": contract,
        "contract_number": contract.contract_number if contract else "—",
        "contract_date_from": date_ru(contract.date_from) if contract else "—",
        "contract_date_to": date_ru(contract.date_to) if contract else "—",
        "residents": list(account.residents.all()),
        **organization_context(),
    }


# ── Договор (.docx) ──────────────────────────────────────────────────────
def build_contract_docx(account, contract=None) -> tuple[bytes, str]:
    """Собрать договор найма в формате .docx.

    Возвращает пару ``(содержимое файла, имя файла)``.
    """
    from docxtpl import DocxTemplate

    template_path = settings.DOCX_TEMPLATE_DIR / CONTRACT_TEMPLATE
    if not template_path.exists():
        raise TemplateMissingError(
            f"Шаблон договора не найден: {template_path}. "
            "Положите файл contract.docx в documents/templates_docx/ "
            "или создайте его командой `python manage.py make_contract_template`."
        )

    contract = contract or account.active_contract
    today = timezone.localdate()
    context = account_context(account)
    context.update(
        {
            "contract_number": contract.contract_number if contract else "б/н",
            "contract_date_from": date_ru(contract.date_from) if contract else date_ru(today),
            "contract_date_from_long": (
                date_long_ru(contract.date_from) if contract else date_long_ru(today)
            ),
            "contract_date_to": date_ru(contract.date_to) if contract else "—",
            "contract_date_to_long": date_long_ru(contract.date_to) if contract else "—",
            "today": date_ru(today),
            "today_long": date_long_ru(today),
            "residents_table": [
                {
                    "number": index,
                    "name": person.full_name,
                    "relation": person.relation_label,
                    "birth_date": date_ru(person.birth_date),
                    "passport": person.passport_full,
                }
                for index, person in enumerate(account.residents.all(), start=1)
            ],
            "tariffs_table": [
                {
                    "name": tariff.service.name,
                    "price": money(tariff.price),
                    "unit": tariff.service.get_unit_display(),
                    "date_from": date_ru(tariff.date_from),
                }
                for tariff in account.active_tariffs()
            ],
        }
    )

    document = DocxTemplate(str(template_path))
    document.render(context)
    buffer = io.BytesIO()
    document.save(buffer)

    number = (contract.contract_number if contract else "bn").replace("/", "-")
    filename = f"dogovor_{number}_ls{account.account_number}.docx"
    return buffer.getvalue(), filename


# ── Квитанция (PDF) ──────────────────────────────────────────────────────
def receipt_context(account, period: dt.date) -> dict:
    """Данные квитанции за расчётный период."""
    period = month_start(period)
    # account_context ниже перечитает баланс; здесь он нужен раньше,
    # поэтому обновляем его до расчёта сальдо.
    account.refresh_from_db(fields=["balance"])
    accruals = (
        Accruals.objects.filter(account=account, period_month=period)
        .select_related("service")
        .order_by("service__name")
    )
    charged = accruals.aggregate(total=Sum("accrued"))["total"] or Decimal("0.00")
    paid = Payments.objects.filter(
        account=account, pay_date__gte=period, pay_date__lt=_next_month(period)
    ).aggregate(total=Sum("sum"))["total"] or Decimal("0.00")

    # Сальдо на начало периода: текущий баланс минус движения периода.
    opening = account.balance + charged - paid

    lines = [
        {
            "name": accrual.service.name,
            "unit": accrual.service.get_unit_display(),
            "price": money(accrual.tariff_price),
            "amount": money(accrual.accrued),
        }
        for accrual in accruals
    ]
    to_pay = -(opening - charged + paid)

    context = account_context(account)
    context.update(
        {
            "period": period,
            "period_label": period_ru(period),
            "lines": lines,
            "charged": money(charged),
            "paid": money(paid),
            "opening": money(opening),
            "closing": money(account.balance),
            "to_pay": money(to_pay if to_pay > 0 else Decimal("0.00")),
            "to_pay_words": amount_in_words(to_pay if to_pay > 0 else Decimal("0.00")),
            "generated_at": date_ru(timezone.localdate()),
        }
    )
    return context


def _next_month(period: dt.date) -> dt.date:
    return (period.replace(day=28) + dt.timedelta(days=7)).replace(day=1)


def render_pdf(template_name: str, context: dict, base_url: str | None = None) -> bytes:
    """Отрисовать HTML-шаблон в PDF через WeasyPrint."""
    from weasyprint import HTML

    html = render_to_string(template_name, context)
    return HTML(string=html, base_url=base_url or str(settings.BASE_DIR)).write_pdf()


def build_receipt_pdf(account, period: dt.date, base_url: str | None = None) -> tuple[bytes, str]:
    context = receipt_context(account, period)
    pdf = render_pdf("documents/pdf/receipt.html", context, base_url)
    filename = f"kvitanciya_{account.account_number}_{month_start(period):%Y-%m}.pdf"
    return pdf, filename


def build_receipts_batch_pdf(accounts, period: dt.date, base_url: str | None = None):
    """Массовая генерация квитанций: один PDF со всеми счетами."""
    period = month_start(period)
    receipts = [receipt_context(account, period) for account in accounts]
    context = {
        "receipts": receipts,
        "period_label": period_ru(period),
        "generated_at": date_ru(timezone.localdate()),
        **organization_context(),
    }
    pdf = render_pdf("documents/pdf/receipt_batch.html", context, base_url)
    filename = f"kvitancii_{period:%Y-%m}.pdf"
    return pdf, filename
