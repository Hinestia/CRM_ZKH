from django.db.models import Prefetch
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .filters import AccountFilter
from .models import Account, Contract, Resident
from .serializers import (
    AccountDetailSerializer,
    AccountSerializer,
    ContractSerializer,
    ResidentSerializer,
)


class AccountViewSet(viewsets.ModelViewSet):
    queryset = Account.objects.all().prefetch_related(
        Prefetch("residents", queryset=Resident.objects.order_by("-is_main", "last_name"))
    )
    serializer_class = AccountSerializer
    filterset_class = AccountFilter
    search_fields = ("account_number", "street", "residents__last_name")
    ordering_fields = ("account_number", "balance", "street")

    def get_serializer_class(self):
        if self.action == "retrieve":
            return AccountDetailSerializer
        return AccountSerializer

    @action(detail=True, methods=["get"])
    def tariffs(self, request, pk=None):
        """Активные тарифы лицевого счёта."""
        from billing.serializers import AccountTariffSerializer

        account = self.get_object()
        serializer = AccountTariffSerializer(account.active_tariffs(), many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["post"])
    def recalculate_balance(self, request, pk=None):
        """Служебный пересчёт баланса из начислений и платежей."""
        account = self.get_object()
        balance = account.recalculate_balance()
        return Response({"balance": balance})


class ResidentViewSet(viewsets.ModelViewSet):
    queryset = Resident.objects.select_related("account")
    serializer_class = ResidentSerializer
    filterset_fields = ("account", "is_main", "counted_in_accrual")
    search_fields = ("last_name", "first_name", "third_name", "snils")


class ContractViewSet(viewsets.ModelViewSet):
    queryset = Contract.objects.select_related("account")
    serializer_class = ContractSerializer
    filterset_fields = ("account", "closed")
    search_fields = ("contract_number",)
    # Договоры ведут все сотрудники — применяются права по умолчанию
    # (IsAuthenticated из настроек DRF).
