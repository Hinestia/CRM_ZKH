from django.contrib import admin

from .models import AccountTariff, Accruals, Payments, Service


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ("name", "base_price", "unit", "active")
    list_filter = ("active", "unit")
    search_fields = ("name",)


@admin.register(AccountTariff)
class AccountTariffAdmin(admin.ModelAdmin):
    list_display = ("account", "service", "price", "date_from", "date_to")
    list_filter = ("service",)
    search_fields = ("account__account_number",)
    autocomplete_fields = ("account",)


@admin.register(Accruals)
class AccrualsAdmin(admin.ModelAdmin):
    list_display = ("account", "service", "period_month", "accrued", "is_closed")
    list_filter = ("is_closed", "period_month", "service")
    search_fields = ("account__account_number",)
    readonly_fields = ("closed_at",)

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.is_closed:
            # Закрытый период недоступен для правки и в админке.
            return [f.name for f in self.model._meta.fields]
        return super().get_readonly_fields(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj and obj.is_closed:
            return False
        return super().has_delete_permission(request, obj)


@admin.register(Payments)
class PaymentsAdmin(admin.ModelAdmin):
    list_display = ("account", "pay_date", "sum", "method", "registered_by")
    list_filter = ("method", "pay_date")
    search_fields = ("account__account_number",)
