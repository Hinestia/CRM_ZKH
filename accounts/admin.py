from django.contrib import admin

from .models import Account, Contract, Resident


class ResidentInline(admin.TabularInline):
    model = Resident
    extra = 0
    fields = ("last_name", "first_name", "third_name", "relation", "is_main")


class ContractInline(admin.TabularInline):
    model = Contract
    extra = 0
    fields = ("contract_number", "date_from", "date_to", "closed")


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("account_number", "get_full_address", "resident_count", "balance", "status")
    list_filter = ("status", "street")
    search_fields = ("account_number", "street", "house_num", "flat_num")
    readonly_fields = ("balance", "created_at", "updated_at")
    inlines = [ResidentInline, ContractInline]

    @admin.display(description="Адрес")
    def get_full_address(self, obj):
        return obj.get_full_address()


@admin.register(Resident)
class ResidentAdmin(admin.ModelAdmin):
    list_display = ("full_name", "account", "relation", "is_main")
    list_filter = ("is_main", "relation")
    search_fields = ("last_name", "first_name", "third_name", "snils")


@admin.register(Contract)
class ContractAdmin(admin.ModelAdmin):
    list_display = ("contract_number", "account", "date_from", "date_to", "closed")
    list_filter = ("closed",)
    search_fields = ("contract_number",)
