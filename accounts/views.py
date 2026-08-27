"""Список лицевых счетов и карточка счёта с модальными окнами HTMX."""
from __future__ import annotations

from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.db.models import Prefetch, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.generic import DetailView, ListView

from billing.models import Accruals, AccountTariff, Payments, Service, month_start

from .filters import AccountFilter
from .forms import AccountForm, ContractForm, ResidentForm
from .models import Account, Contract, Resident
from .services import open_contract


def _closed_modal(redirect_to: str, request=None, message: str | None = None) -> HttpResponse:
    """Ответ HTMX: закрыть модалку и обновить страницу."""
    if message and request is not None:
        messages.success(request, message)
    response = HttpResponse(status=204)
    response["HX-Redirect"] = redirect_to
    return response


class AccountListView(LoginRequiredMixin, ListView):
    """Таблица лицевых счетов с поиском и фильтрами по балансу."""

    model = Account
    template_name = "accounts/account_list.html"
    context_object_name = "accounts"
    paginate_by = 50

    def get_queryset(self):
        queryset = (
            Account.objects.all()
            .prefetch_related(
                Prefetch(
                    "residents",
                    queryset=Resident.objects.filter(is_main=True),
                    to_attr="main_residents",
                )
            )
            .order_by("account_number")
        )
        self.filterset = AccountFilter(self.request.GET, queryset=queryset)
        return self.filterset.qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_nav"] = "accounts"
        context["query"] = self.request.GET.get("q", "")
        context["balance_state"] = self.request.GET.get("balance_state", "")
        context["total_count"] = self.filterset.qs.count()
        return context

    def get_template_names(self):
        # HTMX-запрос из строки поиска обновляет только таблицу.
        if self.request.htmx:
            return ["accounts/partials/account_table.html"]
        return [self.template_name]


class AccountDetailView(LoginRequiredMixin, DetailView):
    """Карточка лицевого счёта — единый экран.

    Все связанные сущности (наниматель, проживающие, договор, тариф)
    создаются и редактируются через модальные окна HTMX, без перехода
    на отдельные страницы.
    """

    model = Account
    template_name = "accounts/account_detail.html"
    context_object_name = "account"

    def get_queryset(self):
        return Account.objects.prefetch_related("residents", "contracts")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        account = self.object
        context["active_nav"] = "accounts"
        context["form"] = AccountForm(instance=account)
        context["residents"] = account.residents.all()
        context["main_resident"] = account.main_resident
        context["active_contract"] = account.active_contract
        context["active_tariffs"] = list(account.active_tariffs())
        context["tariff_total"] = sum(
            (t.price for t in context["active_tariffs"]), Decimal("0.00")
        )
        context["periods"] = _period_rows(account)
        current_period = month_start()
        context["accrued_this_month"] = Accruals.objects.filter(
            account=account, period_month=current_period
        ).aggregate(total=Sum("accrued"))["total"] or Decimal("0.00")
        context["paid_this_month"] = Payments.objects.filter(
            account=account, pay_date__gte=current_period
        ).aggregate(total=Sum("sum"))["total"] or Decimal("0.00")
        context["last_payment"] = account.payments.order_by("-pay_date").first()
        return context


def _period_rows(account: Account, limit: int = 12) -> list[dict]:
    """История начислений по месяцам с раскрытием по услугам."""
    accruals = (
        Accruals.objects.filter(account=account)
        .select_related("service")
        .order_by("-period_month", "service__name")
    )
    payments = Payments.objects.filter(account=account)

    grouped: dict = {}
    for accrual in accruals:
        row = grouped.setdefault(
            accrual.period_month,
            {
                "period": accrual.period_month,
                "label": accrual.period_label,
                "charged": Decimal("0.00"),
                "paid": Decimal("0.00"),
                "is_closed": True,
                "services": [],
            },
        )
        row["charged"] += accrual.accrued
        row["services"].append(accrual)
        # Период считается закрытым, только если закрыты все его записи.
        row["is_closed"] = row["is_closed"] and accrual.is_closed

    for payment in payments:
        key = month_start(payment.pay_date)
        if key in grouped:
            grouped[key]["paid"] += payment.sum

    rows = []
    for period in sorted(grouped, reverse=True)[:limit]:
        row = grouped[period]
        row["debt"] = row["charged"] - row["paid"]
        rows.append(row)
    return rows


# ── Модальные окна (HTMX) ────────────────────────────────────────────────
@login_required
def account_form(request, pk=None):
    """Создание/редактирование реквизитов лицевого счёта."""
    account = get_object_or_404(Account, pk=pk) if pk else None
    if request.method == "POST":
        form = AccountForm(request.POST, instance=account)
        if form.is_valid():
            account = form.save()
            return _closed_modal(
                account.get_absolute_url(), request, "Лицевой счёт сохранён."
            )
    else:
        form = AccountForm(instance=account)
    return render(
        request,
        "accounts/partials/account_modal.html",
        {
            "form": form,
            "account": account,
            "modal_title": "Реквизиты счёта" if account else "Новый лицевой счёт",
        },
    )


@login_required
def resident_form(request, account_pk, pk=None):
    """Модалка нанимателя/проживающего с паспортными данными."""
    account = get_object_or_404(Account, pk=account_pk)
    resident = get_object_or_404(Resident, pk=pk, account=account) if pk else None
    is_main_default = request.GET.get("main") == "1"

    if request.method == "POST":
        form = ResidentForm(request.POST, instance=resident, account=account)
        if form.is_valid():
            form.save()
            return _closed_modal(
                account.get_absolute_url(),
                request,
                "Наниматель сохранён." if form.cleaned_data.get("is_main") else "Проживающий сохранён.",
            )
    else:
        initial = {"is_main": is_main_default}
        if is_main_default:
            initial["relation"] = Resident.Relation.MAIN
        form = ResidentForm(instance=resident, account=account, initial=initial)

    if resident is not None:
        title = "Изменить данные проживающего"
    elif is_main_default:
        title = "Новый наниматель"
    else:
        title = "Добавить проживающего"

    return render(
        request,
        "accounts/partials/resident_modal.html",
        {
            "form": form,
            "account": account,
            "resident": resident,
            "modal_title": title,
        },
    )


@login_required
def resident_delete(request, account_pk, pk):
    account = get_object_or_404(Account, pk=account_pk)
    resident = get_object_or_404(Resident, pk=pk, account=account)
    if request.method == "POST":
        resident.delete()
        return _closed_modal(account.get_absolute_url(), request, "Запись удалена.")
    return render(
        request,
        "accounts/partials/confirm_modal.html",
        {
            "modal_title": "Удалить запись?",
            "modal_body": f"Проживающий {resident.full_name} будет удалён из лицевого счёта.",
            "action_url": reverse(
                "accounts:resident_delete", args=[account.pk, resident.pk]
            ),
            "submit_label": "Удалить",
        },
    )


@login_required
def contract_form(request, account_pk, pk=None):
    """Модалка нового договора найма."""
    account = get_object_or_404(Account, pk=account_pk)
    contract = get_object_or_404(Contract, pk=pk, account=account) if pk else None
    current = account.active_contract

    if request.method == "POST":
        form = ContractForm(request.POST, instance=contract, account=account)
        if form.is_valid():
            try:
                if contract is None:
                    open_contract(
                        account=account,
                        contract_number=form.cleaned_data["contract_number"],
                        date_from=form.cleaned_data["date_from"],
                        date_to=form.cleaned_data["date_to"],
                        close_previous=form.cleaned_data.get("close_previous", True),
                    )
                else:
                    form.save()
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                return _closed_modal(
                    account.get_absolute_url(), request, "Договор сохранён."
                )
    else:
        form = ContractForm(instance=contract, account=account)

    return render(
        request,
        "accounts/partials/contract_modal.html",
        {
            "form": form,
            "account": account,
            "contract": contract,
            "current_contract": current,
            "modal_title": "Изменить договор" if contract else "Новый договор",
        },
    )


@login_required
def modal_close(request):
    """Пустой ответ — HTMX очищает контейнер модального окна."""
    return HttpResponse("")
