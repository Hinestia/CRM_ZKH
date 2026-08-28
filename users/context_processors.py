"""Контекст навигации: пункты меню зависят от роли сотрудника."""
from django.urls import reverse

# (ключ, подпись, иконка Phosphor, только для администратора)
NAV_ITEMS = [
    ("accounts", "Лицевые счета", "ph ph-list", "accounts:account_list", False),
    ("charges", "Начисления", "ph ph-calculator", "billing:accrual_list", True),
    ("payments", "Платежи", "ph ph-currency-rub", "billing:payment_list", False),
    ("tariffs", "Тарифы", "ph ph-percent", "billing:service_list", True),
    ("reports", "Отчёты", "ph ph-chart-bar", "documents:report_list", False),
    ("receipts", "Квитанции", "ph ph-receipt", "documents:receipt_batch", False),
    ("staff", "Сотрудники", "ph ph-users-three", "users:employee_list", True),
]


def navigation(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"nav_items": [], "is_admin_role": False}

    is_admin = user.is_admin_role
    items = []
    for key, label, icon, url_name, admin_only in NAV_ITEMS:
        if admin_only and not is_admin:
            continue
        items.append(
            {
                "key": key,
                "label": label,
                "icon": icon,
                "url": reverse(url_name),
            }
        )
    return {"nav_items": items, "is_admin_role": is_admin}
