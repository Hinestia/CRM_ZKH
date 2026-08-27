"""Создаёт группы Django ``admin`` и ``staff`` с нужными правами."""
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction

# Права роли ``staff``: работа с лицевыми счетами, жильцами, договорами,
# платежами и начислениями. Справочник услуг, тарифы и сотрудники —
# только для ``admin``.
STAFF_PERMISSIONS = {
    "accounts": {
        "account": ["add", "change", "view"],
        "resident": ["add", "change", "delete", "view"],
        "contract": ["add", "change", "view"],
    },
    "billing": {
        "accruals": ["view", "change"],
        "payments": ["add", "change", "view"],
        "service": ["view"],
        "accounttariff": ["view"],
    },
}


class Command(BaseCommand):
    help = "Создаёт группы прав admin/staff и назначает им разрешения."

    @transaction.atomic
    def handle(self, *args, **options):
        admin_group, _ = Group.objects.get_or_create(name="admin")
        staff_group, _ = Group.objects.get_or_create(name="staff")

        # Администратор получает все права на прикладные приложения.
        admin_perms = Permission.objects.filter(
            content_type__app_label__in=["accounts", "billing", "users", "documents"]
        )
        admin_group.permissions.set(admin_perms)

        staff_perms = []
        for app_label, models in STAFF_PERMISSIONS.items():
            for model, actions in models.items():
                codenames = [f"{action}_{model}" for action in actions]
                staff_perms.extend(
                    Permission.objects.filter(
                        content_type__app_label=app_label,
                        codename__in=codenames,
                    )
                )
        staff_group.permissions.set(staff_perms)

        self.stdout.write(
            self.style.SUCCESS(
                f"Группы готовы: admin ({admin_group.permissions.count()} прав), "
                f"staff ({staff_group.permissions.count()} прав)."
            )
        )
