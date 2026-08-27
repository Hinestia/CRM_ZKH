"""Скачивание печатных форм: договоры (.docx), квитанции и отчёты (PDF)."""
from __future__ import annotations

import datetime as dt

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from accounts.models import Account, Contract
from billing.models import month_start

from .generators import (
    TemplateMissingError,
    build_contract_docx,
    build_receipt_pdf,
    build_receipts_batch_pdf,
)
from .reports import build_report, report_catalog
from .utils import period_ru

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _parse_period(request) -> dt.date:
    """Период из GET/POST (``YYYY-MM`` или ``YYYY-MM-DD``); по умолчанию — текущий."""
    raw = request.POST.get("period") or request.GET.get("period")
    if not raw:
        return month_start(timezone.localdate())
    for fmt in ("%Y-%m", "%Y-%m-%d"):
        try:
            return month_start(dt.datetime.strptime(raw, fmt).date())
        except ValueError:
            continue
    return month_start(timezone.localdate())


def _attachment(content: bytes, filename: str, content_type: str) -> HttpResponse:
    response = HttpResponse(content, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
def contract_docx(request, account_pk, contract_pk=None):
    """Сформировать договор найма в .docx по шаблону Word."""
    account = get_object_or_404(Account, pk=account_pk)
    contract = (
        get_object_or_404(Contract, pk=contract_pk, account=account)
        if contract_pk
        else account.active_contract
    )
    try:
        content, filename = build_contract_docx(account, contract)
    except TemplateMissingError as exc:
        messages.error(request, str(exc))
        return redirect(account.get_absolute_url())
    return _attachment(content, filename, DOCX_MIME)


@login_required
def receipt_pdf(request, account_pk):
    """Квитанция по одному лицевому счёту за период."""
    account = get_object_or_404(Account, pk=account_pk)
    period = _parse_period(request)
    try:
        content, filename = build_receipt_pdf(
            account, period, base_url=request.build_absolute_uri("/")
        )
    except OSError as exc:  # системные библиотеки WeasyPrint недоступны
        messages.error(request, f"Не удалось сформировать PDF: {exc}")
        return redirect(account.get_absolute_url())
    return _attachment(content, filename, "application/pdf")


@login_required
def receipt_batch(request):
    """Массовая генерация квитанций по всем счетам за период."""
    period = _parse_period(request)
    accounts_qs = Account.objects.active().order_by("account_number")

    if request.method == "POST":
        only_debt = request.POST.get("only_debt") == "1"
        selected = accounts_qs.with_debt() if only_debt else accounts_qs
        selected = list(selected.prefetch_related("residents"))
        if not selected:
            messages.warning(request, "Нет счетов, удовлетворяющих условию.")
            return redirect(reverse("documents:receipt_batch") + f"?period={period:%Y-%m}")
        content, filename = build_receipts_batch_pdf(
            selected, period, base_url=request.build_absolute_uri("/")
        )
        return _attachment(content, filename, "application/pdf")

    return render(
        request,
        "documents/receipt_batch.html",
        {
            "active_nav": "receipts",
            "period": period,
            "period_label": period_ru(period),
            "accounts_total": accounts_qs.count(),
            "debtors_total": accounts_qs.with_debt().count(),
        },
    )


@login_required
def report_list(request):
    """Раздел отчётов — карточки с кнопками формирования PDF."""
    period = _parse_period(request)
    return render(
        request,
        "documents/report_list.html",
        {
            "active_nav": "reports",
            "reports": report_catalog(),
            "period": period,
            "period_label": period_ru(period),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def report_pdf(request, key):
    """Сформировать конкретный отчёт в PDF."""
    period = _parse_period(request)
    try:
        content, filename = build_report(
            key, period, base_url=request.build_absolute_uri("/")
        )
    except ValueError:
        messages.error(request, "Неизвестный отчёт.")
        return redirect("documents:report_list")
    except OSError as exc:
        messages.error(request, f"Не удалось сформировать PDF: {exc}")
        return redirect("documents:report_list")
    return _attachment(content, filename, "application/pdf")
