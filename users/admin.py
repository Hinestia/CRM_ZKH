from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Employee


@admin.register(Employee)
class EmployeeAdmin(UserAdmin):
    list_display = ("username", "full_name", "role", "is_active", "last_login")
    list_filter = ("role", "is_active", "is_superuser")
    search_fields = ("username", "last_name", "first_name", "email")
    fieldsets = UserAdmin.fieldsets + (
        ("Сотрудник предприятия", {"fields": ("middle_name", "role", "phone")}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("Сотрудник предприятия", {"fields": ("last_name", "first_name", "middle_name", "role")}),
    )
