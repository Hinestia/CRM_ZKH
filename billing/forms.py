from decimal import Decimal

from django import forms
from django.utils import timezone

from .models import AccountTariff, Accruals, Payments, Service, month_start

TEXT = {"class": "input"}
DATE = {"class": "input", "type": "date"}


class ServiceForm(forms.ModelForm):
    class Meta:
        model = Service
        fields = ("name", "base_price", "unit", "active")
        widgets = {
            "name": forms.TextInput(attrs=TEXT),
            "base_price": forms.NumberInput(attrs={**TEXT, "step": "0.01"}),
            "unit": forms.Select(attrs=TEXT),
        }


class TariffChangeForm(forms.Form):
    """Смена тарифа по услуге: закрывает текущую запись, открывает новую."""

    service = forms.ModelChoiceField(
        label="Услуга",
        queryset=Service.objects.filter(active=True),
        widget=forms.Select(attrs=TEXT),
    )
    price = forms.DecimalField(
        label="Новая ставка, ₽",
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.00"),
        widget=forms.NumberInput(attrs={**TEXT, "step": "0.01"}),
    )
    date_from = forms.DateField(
        label="Действует с",
        initial=timezone.localdate,
        widget=forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
        input_formats=["%Y-%m-%d", "%d.%m.%Y"],
    )

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account

    def clean(self):
        cleaned = super().clean()
        service, date_from = cleaned.get("service"), cleaned.get("date_from")
        if not (service and date_from and self.account):
            return cleaned
        current = AccountTariff.objects.filter(
            account=self.account, service=service, date_to__isnull=True
        ).first()
        if current and current.date_from > date_from:
            self.add_error(
                "date_from",
                f"Действующий тариф начинается {current.date_from:%d.%m.%Y} — "
                "новая запись не может начинаться раньше.",
            )
        return cleaned

    def save(self) -> AccountTariff:
        return AccountTariff.change(
            account=self.account,
            service=self.cleaned_data["service"],
            price=self.cleaned_data["price"],
            date_from=self.cleaned_data["date_from"],
        )


class PaymentForm(forms.ModelForm):
    class Meta:
        model = Payments
        fields = ("pay_date", "sum", "method", "comment")
        widgets = {
            "pay_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "sum": forms.NumberInput(attrs={**TEXT, "step": "0.01", "min": "0.01"}),
            "method": forms.Select(attrs=TEXT),
            "comment": forms.TextInput(attrs=TEXT),
        }

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account
        self.fields["pay_date"].input_formats = ["%Y-%m-%d", "%d.%m.%Y"]
        self.fields["pay_date"].widget.format = "%Y-%m-%d"

    def save(self, commit=True):
        payment = super().save(commit=False)
        if self.account is not None:
            payment.account = self.account
        if commit:
            payment.save()
        return payment


class AccrualForm(forms.ModelForm):
    """Ручная правка начисления. Закрытый период редактировать нельзя."""

    class Meta:
        model = Accruals
        fields = ("service", "period_month", "accrued")
        widgets = {
            "service": forms.Select(attrs=TEXT),
            "period_month": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "accrued": forms.NumberInput(attrs={**TEXT, "step": "0.01"}),
        }

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account or getattr(self.instance, "account", None)
        self.fields["period_month"].input_formats = ["%Y-%m-%d", "%d.%m.%Y"]
        self.fields["period_month"].widget.format = "%Y-%m-%d"

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk and self.instance.is_closed:
            raise forms.ValidationError(
                f"Период «{self.instance.period_label}» закрыт — "
                "начисление изменить нельзя."
            )
        if cleaned.get("period_month"):
            cleaned["period_month"] = month_start(cleaned["period_month"])
        return cleaned

    def save(self, commit=True):
        accrual = super().save(commit=False)
        if self.account is not None:
            accrual.account = self.account
        if commit:
            accrual.save()
        return accrual


class ClosePeriodForm(forms.Form):
    period_month = forms.DateField(
        label="Расчётный период",
        widget=forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
        input_formats=["%Y-%m-%d", "%d.%m.%Y"],
        help_text="Достаточно указать любую дату внутри месяца.",
    )

    def clean_period_month(self):
        return month_start(self.cleaned_data["period_month"])
