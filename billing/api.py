"""API начислений, платежей, услуг и тарифов.

Ключевое ограничение: начисление за закрытый период (``is_closed=True``)
недоступно для изменения и удаления — PATCH/PUT/DELETE отклоняются
с кодом 403.
"""
from django.db import transaction
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError as DRFValidationError
from rest_framework.response import Response

from users.permissions import IsAdminOrReadOnly, IsAdminRole

from .models import AccountTariff, Accruals, Payments, Service, month_start
from .serializers import (
    AccountTariffSerializer,
    AccrualSerializer,
    ClosePeriodSerializer,
    PaymentSerializer,
    ServiceSerializer,
    TariffChangeSerializer,
)

CLOSED_PERIOD_MESSAGE = (
    "Период закрыт: начисление за {period} изменять нельзя. "
    "Для исправления оформите перерасчёт в текущем открытом периоде."
)


class ServiceViewSet(viewsets.ModelViewSet):
    """Справочник услуг: читают все сотрудники, правит администратор."""

    queryset = Service.objects.all()
    serializer_class = ServiceSerializer
    permission_classes = [IsAdminOrReadOnly]
    filterset_fields = ("active", "unit")
    search_fields = ("name",)


class AccountTariffViewSet(viewsets.ModelViewSet):
    """История тарифов. Изменять тарифы вправе только администратор."""

    queryset = AccountTariff.objects.select_related("account", "service")
    serializer_class = AccountTariffSerializer
    permission_classes = [IsAdminOrReadOnly]
    filterset_fields = ("account", "service")

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.request.query_params.get("active") == "1":
            queryset = queryset.active()
        return queryset

    @action(detail=False, methods=["post"], permission_classes=[IsAdminRole])
    def change(self, request):
        """Сменить тариф: закрыть действующую запись и открыть новую."""
        serializer = TariffChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            tariff = AccountTariff.change(
                account=data["account"],
                service=data["service"],
                price=data["price"],
                date_from=data.get("date_from"),
            )
        except Exception as exc:  # ValidationError модели
            raise DRFValidationError({"detail": str(exc)}) from exc
        return Response(
            AccountTariffSerializer(tariff).data, status=status.HTTP_201_CREATED
        )


class AccrualViewSet(viewsets.ModelViewSet):
    """Начисления.

    Записи закрытого периода защищены от изменения и удаления
    на уровне API (403), формы и модель дублируют ту же проверку.
    """

    queryset = Accruals.objects.select_related("account", "service")
    serializer_class = AccrualSerializer
    filterset_fields = ("account", "service", "period_month", "is_closed")
    ordering_fields = ("period_month", "accrued")

    def _guard_closed(self, instance: Accruals) -> None:
        if instance.is_closed:
            raise PermissionDenied(
                CLOSED_PERIOD_MESSAGE.format(period=instance.period_label)
            )

    def update(self, request, *args, **kwargs):
        self._guard_closed(self.get_object())
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        self._guard_closed(self.get_object())
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        self._guard_closed(self.get_object())
        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=["post"], permission_classes=[IsAdminRole])
    def close_period(self, request):
        """Закрыть расчётный период (по всем счетам или по одному)."""
        serializer = ClosePeriodSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        period = serializer.validated_data["period_month"]
        account_id = serializer.validated_data.get("account")

        queryset = Accruals.objects.filter(period_month=period, is_closed=False)
        if account_id:
            queryset = queryset.filter(account_id=account_id)

        with transaction.atomic():
            closed = queryset.update(is_closed=True, closed_at=timezone.now())

        return Response({"period_month": period, "closed": closed})

    @action(detail=False, methods=["post"], permission_classes=[IsAdminRole])
    def run_accrual(self, request):
        """Запустить начисление за период вручную (идемпотентно)."""
        from .tasks import monthly_accrual

        raw_period = request.data.get("period_month")
        period = month_start(serializers_parse_date(raw_period)) if raw_period else None
        result = monthly_accrual(period_month=period.isoformat() if period else None)
        return Response(result)


def serializers_parse_date(value):
    from rest_framework.fields import DateField

    return DateField().to_internal_value(value)


class PaymentViewSet(viewsets.ModelViewSet):
    queryset = Payments.objects.select_related("account")
    serializer_class = PaymentSerializer
    filterset_fields = ("account", "method", "pay_date")
    ordering_fields = ("pay_date", "sum")

    def perform_create(self, serializer):
        serializer.save(registered_by=self.request.user)
