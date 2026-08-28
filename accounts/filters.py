import django_filters as filters
from django.db.models import Q

from .models import Account


class AccountFilter(filters.FilterSet):
    """Поиск по адресу/ФИО/номеру и фильтр по состоянию баланса."""

    q = filters.CharFilter(method="filter_query", label="Поиск")
    balance_state = filters.ChoiceFilter(
        method="filter_balance",
        label="Баланс",
        choices=(("debt", "С задолженностью"), ("credit", "Переплата"), ("zero", "Ноль")),
    )
    street = filters.CharFilter(field_name="street", lookup_expr="icontains")

    class Meta:
        model = Account
        fields = ("status", "street")

    def filter_query(self, queryset, name, value):
        value = (value or "").strip()
        if not value:
            return queryset
        return queryset.filter(
            Q(street__icontains=value)
            | Q(house_num__icontains=value)
            | Q(flat_num__icontains=value)
            | Q(account_number__icontains=value)
            | Q(residents__last_name__icontains=value)
            | Q(residents__first_name__icontains=value)
            | Q(residents__third_name__icontains=value)
        ).distinct()

    def filter_balance(self, queryset, name, value):
        if value == "debt":
            return queryset.filter(balance__lt=0)
        if value == "credit":
            return queryset.filter(balance__gt=0)
        if value == "zero":
            return queryset.filter(balance=0)
        return queryset
