from rest_framework import serializers

from accounts.models import Account

from .models import AccountTariff, Accruals, Payments, Service, month_start


class ServiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Service
        fields = ("id", "name", "base_price", "unit", "active")


class AccountTariffSerializer(serializers.ModelSerializer):
    service_name = serializers.CharField(source="service.name", read_only=True)
    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = AccountTariff
        fields = (
            "id",
            "account",
            "service",
            "service_name",
            "price",
            "date_from",
            "date_to",
            "is_active",
        )
        read_only_fields = ("date_to",)


class TariffChangeSerializer(serializers.Serializer):
    """Входные данные операции «сменить тариф»."""

    account = serializers.PrimaryKeyRelatedField(queryset=Account.objects.none())
    service = serializers.PrimaryKeyRelatedField(queryset=Service.objects.all())
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0)
    date_from = serializers.DateField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Queryset назначается в рантайме: accounts импортирует billing,
        # поэтому на уровне модуля ссылка была бы циклической.
        self.fields["account"].queryset = Account.objects.all()


class AccrualSerializer(serializers.ModelSerializer):
    service_name = serializers.CharField(source="service.name", read_only=True)
    period_label = serializers.CharField(read_only=True)

    class Meta:
        model = Accruals
        fields = (
            "id",
            "account",
            "service",
            "service_name",
            "period_month",
            "period_label",
            "accrued",
            "tariff_price",
            "is_closed",
            "closed_at",
        )
        read_only_fields = ("is_closed", "closed_at", "period_label")

    def validate_period_month(self, value):
        return month_start(value)


class PaymentSerializer(serializers.ModelSerializer):
    method_label = serializers.CharField(source="get_method_display", read_only=True)

    class Meta:
        model = Payments
        fields = (
            "id",
            "account",
            "pay_date",
            "sum",
            "method",
            "method_label",
            "comment",
            "registered_by",
        )
        read_only_fields = ("registered_by",)


class ClosePeriodSerializer(serializers.Serializer):
    """Закрытие расчётного периода."""

    period_month = serializers.DateField()
    account = serializers.IntegerField(required=False, allow_null=True)

    def validate_period_month(self, value):
        return month_start(value)
