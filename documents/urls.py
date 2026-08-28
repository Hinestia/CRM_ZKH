from django.urls import path

from . import views

app_name = "documents"

urlpatterns = [
    path("reports/", views.report_list, name="report_list"),
    path("reports/<str:key>.pdf", views.report_pdf, name="report_pdf"),
    path("receipts/", views.receipt_batch, name="receipt_batch"),
    path("accounts/<int:account_pk>/receipt.pdf", views.receipt_pdf, name="receipt_pdf"),
    path("accounts/<int:account_pk>/contract.docx", views.contract_docx, name="contract_docx"),
    path(
        "accounts/<int:account_pk>/contracts/<int:contract_pk>.docx",
        views.contract_docx,
        name="contract_docx_by_id",
    ),
]
