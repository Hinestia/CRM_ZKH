"""Экраны начислений, платежей и справочника услуг/тарифов."""
from __future__ import annotations

from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Q, Sum
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.generic import ListView

from accounts.models import Account
from users.permissions import AdminRoleRequiredMixin, user_is_admin

from .forms import (
    AccrualForm,
    ClosePeriodForm,
    PaymentForm,
    ServiceForm,
    TariffChangeForm,
)
from .models import AccountTariff, Accruals, Payments, Service, month_start
from .tasks import monthly_accrual


def _close_modal(redirect_to: str, request=None, message: str | None = None) -> HttpResponse:
    if message and request is not None:
        messages.success(request, message)
    response = HttpResponse(status=204)
    response["HX-Redirect"] = redirect_to
    return response


class ServiceListView(LoginRequiredMixin, AdminRoleRequiredMixin, ListView):
    """Справочник услуг и базовых тарифов — только для администратора."""

    model = Service
    template_name = "billing/service_list.html"
    context_object_name = "services"

    def get_queryset(self):
        return Service.objects.annotate(accounts_count=Count("tariffs__account", distinct=True))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_nav"] = "tariffs"
        return context


class AccrualListView(LoginRequiredMixin, AdminRoleRequiredMixin, ListView):
    """Свод начислений по периодам с возможностью закрытия периода."""

    template_name = "billing/accrual_list.html"
    context_object_name = "periods"

    def get_queryset(self):
        return (
            Accruals.objects.values("period_month")
            .annotate(
                total=Sum("accrued"),
                records=Count("id"),
                accounts=Count("account", distinct=True),
                open_records=Count("id", filter=Q(is_closed=False)),
            )
            .order_by("-period_month")[:24]
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_nav"] = "charges"
        context["current_period"] = month_start()
        context["close_form"] = ClosePeriodForm()
        return context


class PaymentListView(LoginRequiredMixin, ListView):
    template_name = "billing/payment_list.html"
    context_object_name = "payments"
    paginate_by = 50

    def get_queryset(self):
        queryset = Payments.objects.select_related("account", "registered_by")
        account_id = self.request.GET.get("account")
        if account_id:
            queryset = queryset.filter(account_id=account_id)
        return queryset.order_by("-pay_date", "-id")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_nav"] = "payments"
        context["total"] = self.get_queryset().aggregate(total=Sum("sum"))["total"] or Decimal("0.00")
        return context


# ── Модальные окна ───────────────────────────────────────────────────────
@login_required
def tariff_change(request, account_pk):
    """Смена тарифа по лицевому счёту (только администратор)."""
    if not user_is_admin(request.user):
        return HttpResponseForbidden("Смена тарифа доступна только администратору.")

    account = get_object_or_404(Account, pk=account_pk)
    if request.method == "POST":
        form = TariffChangeForm(request.POST, account=account)
        if form.is_valid():
            form.save()
            return _close_modal(
                account.get_absolute_url(),
                request,
                "Тариф изменён. Прошлые начисления не пересчитываются.",
            )
    else:
        form = TariffChangeForm(account=account)

    return render(
        request,
        "billing/partials/tariff_modal.html",
        {
            "form": form,
            "account": account,
            "active_tariffs": list(account.active_tariffs()),
            "modal_title": "Смена тарифа",
        },
    )


@login_required
def tariff_history(request, account_pk):
    """Полная история тарифов лицевого счёта."""
    account = get_object_or_404(Account, pk=account_pk)
    history = (
        AccountTariff.objects.filter(account=account)
        .select_related("service")
        .order_by("-date_from", "service__name")
    )
    return render(
        request,
        "billing/partials/tariff_history_modal.html",
        {"account": account, "history": history, "modal_title": "История тарифов"},
    )


@login_required
def payment_form(request, account_pk):
    """Внесение оплаты по лицевому счёту."""
    account = get_object_or_404(Account, pk=account_pk)
    if request.method == "POST":
        form = PaymentForm(request.POST, account=account)
        if form.is_valid():
            payment = form.save(commit=False)
            payment.registered_by = request.user
            payment.save()
            return _close_modal(
                account.get_absolute_url(), request, "Платёж проведён, баланс обновлён."
            )
    else:
        form = PaymentForm(account=account, initial={"pay_date": timezone.localdate()})

    return render(
        request,
        "billing/partials/payment_modal.html",
        {"form": form, "account": account, "modal_title": "Внести оплату"},
    )


@login_required
def accrual_edit(request, pk):
    """Правка начисления. Закрытый период недоступен для изменения."""
    accrual = get_object_or_404(Accruals.objects.select_related("account", "service"), pk=pk)
    if accrual.is_closed:
        return render(
            request,
            "billing/partials/closed_period_modal.html",
            {"accrual": accrual, "modal_title": "Период закрыт"},
            status=403,
        )

    if request.method == "POST":
        form = AccrualForm(request.POST, instance=accrual, account=accrual.account)
        if form.is_valid():
            form.save()
            return _close_modal(
                accrual.account.get_absolute_url(), request, "Начисление изменено."
            )
    else:
        form = AccrualForm(instance=accrual, account=accrual.account)

    return render(
        request,
        "billing/partials/accrual_modal.html",
        {"form": form, "accrual": accrual, "modal_title": "Изменить начисление"},
    )


@login_required
def close_period_view(request):
    """Закрытие расчётного периода — только администратор."""
    if not user_is_admin(request.user):
        return HttpResponseForbidden("Закрытие периода доступно только администратору.")

    if request.method == "POST":
        form = ClosePeriodForm(request.POST)
        if form.is_valid():
            period = form.cleaned_data["period_month"]
            closed = Accruals.objects.filter(period_month=period, is_closed=False).update(
                is_closed=True, closed_at=timezone.now()
            )
            return _close_modal(
                reverse("billing:accrual_list"),
                request,
                f"Период закрыт, записей заблокировано: {closed}.",
            )
    else:
        form = ClosePeriodForm(initial={"period_month": month_start()})

    return render(
        request,
        "billing/partials/close_period_modal.html",
        {"form": form, "modal_title": "Закрыть расчётный период"},
    )


@login_required
def run_accrual_view(request):
    """Ручной запуск начисления за текущий период (идемпотентно)."""
    if not user_is_admin(request.user):
        return HttpResponseForbidden("Запуск начисления доступен только администратору.")

    if request.method == "POST":
        result = monthly_accrual(period_month=request.POST.get("period_month") or None)
        return _close_modal(
            reverse("billing:accrual_list"),
            request,
            f"Начислено записей: {result['created']}, пропущено как дубли: {result['skipped']}.",
        )

    return render(
        request,
        "billing/partials/run_accrual_modal.html",
        {"period": month_start(), "modal_title": "Запустить начисление"},
    )


@login_required
def service_form(request, pk=None):
    """Модалка услуги справочника — только администратор."""
    if not user_is_admin(request.user):
        return HttpResponseForbidden("Справочник услуг доступен только администратору.")

    service = get_object_or_404(Service, pk=pk) if pk else None
    if request.method == "POST":
        form = ServiceForm(request.POST, instance=service)
        if form.is_valid():
            form.save()
            return _close_modal(reverse("billing:service_list"), request, "Услуга сохранена.")
    else:
        form = ServiceForm(instance=service)

    return render(
        request,
        "billing/partials/service_modal.html",
        {
            "form": form,
            "service": service,
            "modal_title": "Изменить услугу" if service else "Новая услуга",
        },
    )
