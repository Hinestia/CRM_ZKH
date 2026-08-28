from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("", views.AccountListView.as_view(), name="account_list"),
    path("new/", views.account_form, name="account_create"),
    path("<int:pk>/", views.AccountDetailView.as_view(), name="account_detail"),
    path("<int:pk>/edit/", views.account_form, name="account_edit"),
    path("<int:account_pk>/residents/new/", views.resident_form, name="resident_create"),
    path("<int:account_pk>/residents/<int:pk>/edit/", views.resident_form, name="resident_edit"),
    path("<int:account_pk>/residents/<int:pk>/delete/", views.resident_delete, name="resident_delete"),
    path("<int:account_pk>/contracts/new/", views.contract_form, name="contract_create"),
    path("<int:account_pk>/contracts/<int:pk>/edit/", views.contract_form, name="contract_edit"),
    path("modal/close/", views.modal_close, name="modal_close"),
]
