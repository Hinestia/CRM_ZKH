"""Корневой роутер DRF."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from accounts.api import AccountViewSet, ContractViewSet, ResidentViewSet
from billing.api import AccountTariffViewSet, AccrualViewSet, PaymentViewSet, ServiceViewSet
from users.api import EmployeeViewSet

router = DefaultRouter()
router.register("accounts", AccountViewSet, basename="account")
router.register("residents", ResidentViewSet, basename="resident")
router.register("contracts", ContractViewSet, basename="contract")
router.register("services", ServiceViewSet, basename="service")
router.register("tariffs", AccountTariffViewSet, basename="tariff")
router.register("accruals", AccrualViewSet, basename="accrual")
router.register("payments", PaymentViewSet, basename="payment")
router.register("employees", EmployeeViewSet, basename="employee")

urlpatterns = [
    path("", include(router.urls)),
    path("auth/", include("rest_framework.urls", namespace="rest_framework")),
]
