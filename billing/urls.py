from django.urls import path

from . import views

app_name = "billing"

urlpatterns = [
    path("services/", views.ServiceListView.as_view(), name="service_list"),
    path("services/new/", views.service_form, name="service_create"),
    path("services/<int:pk>/edit/", views.service_form, name="service_edit"),
    path("accruals/", views.AccrualListView.as_view(), name="accrual_list"),
    path("accruals/<int:pk>/edit/", views.accrual_edit, name="accrual_edit"),
    path("accruals/close/", views.close_period_view, name="close_period"),
    path("accruals/run/", views.run_accrual_view, name="run_accrual"),
    path("payments/", views.PaymentListView.as_view(), name="payment_list"),
    path("accounts/<int:account_pk>/payment/", views.payment_form, name="payment_create"),
    path("accounts/<int:account_pk>/tariff/", views.tariff_change, name="tariff_change"),
    path("accounts/<int:account_pk>/tariff/history/", views.tariff_history, name="tariff_history"),
]
