"""Сотрудники предприятия — пользователи системы.

Наниматели доступа к системе не имеют, поэтому единственный тип
пользователя — сотрудник (``Employee``), расширяющий стандартный
``AbstractUser`` Django.
"""
from django.contrib.auth.models import AbstractUser, Group
from django.db import models


class Role(models.TextChoices):
    ADMIN = "admin", "Администратор"
    STAFF = "staff", "Сотрудник"


class Employee(AbstractUser):
    """Сотрудник предприятия.

    ``username`` из ``AbstractUser`` играет роль логина, ``is_active`` —
    роль флага ``active`` из схемы БД. Поле ``role`` дублирует членство
    в группе Django: группа управляет правами, поле — отображением и
    отчётностью.
    """

    middle_name = models.CharField("Отчество", max_length=150, blank=True)
    role = models.CharField(
        "Роль",
        max_length=16,
        choices=Role.choices,
        default=Role.STAFF,
    )
    phone = models.CharField("Телефон", max_length=32, blank=True)

    class Meta:
        verbose_name = "сотрудник"
        verbose_name_plural = "сотрудники"
        ordering = ("last_name", "first_name", "username")

    def __str__(self) -> str:
        return self.full_name or self.username

    @property
    def full_name(self) -> str:
        parts = [self.last_name, self.first_name, self.middle_name]
        return " ".join(p for p in parts if p).strip()

    @property
    def short_name(self) -> str:
        """«Петрова И. В.» — для таблиц и подписей документов."""
        if not self.last_name:
            return self.username
        initials = "".join(f"{p[0]}." for p in (self.first_name, self.middle_name) if p)
        return f"{self.last_name} {initials}".strip()

    @property
    def initials(self) -> str:
        """Две буквы для аватара в интерфейсе."""
        letters = [p[0] for p in (self.last_name, self.first_name) if p]
        return "".join(letters).upper() or self.username[:2].upper()

    @property
    def is_admin_role(self) -> bool:
        return self.is_superuser or self.role == Role.ADMIN

    def sync_group(self) -> None:
        """Приводит членство в группах Django в соответствие с ``role``."""
        target = Group.objects.filter(name=self.role).first()
        if target is None:
            return
        self.groups.remove(*Group.objects.filter(name__in=Role.values).exclude(pk=target.pk))
        self.groups.add(target)

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = Role.ADMIN
        super().save(*args, **kwargs)
