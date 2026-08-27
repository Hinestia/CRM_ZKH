"""Ролевая модель доступа.

Права выдаются через группы Django ``admin`` и ``staff``; группы
создаются командой ``python manage.py bootstrap_roles``. В API
проверка выполняется через ``permission_classes``, в шаблонах —
через флаг ``is_admin_role`` из контекст-процессора.
"""
from django.contrib.auth.mixins import AccessMixin
from rest_framework.permissions import SAFE_METHODS, BasePermission


def user_is_admin(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and (user.is_superuser or getattr(user, "role", None) == "admin")
    )


class IsAdminRole(BasePermission):
    """Доступ только для группы ``admin``."""

    message = "Раздел доступен только администратору системы."

    def has_permission(self, request, view):
        return user_is_admin(request.user)


class IsAdminOrReadOnly(BasePermission):
    """Чтение — всем сотрудникам, изменение — только администратору."""

    message = "Изменение справочника доступно только администратору системы."

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated)
        return user_is_admin(request.user)


class AdminRoleRequiredMixin(AccessMixin):
    """Аналог ``IsAdminRole`` для обычных Django-представлений."""

    permission_denied_message = "Раздел доступен только администратору системы."

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not user_is_admin(request.user):
            self.raise_exception = True
            return self.handle_no_permission()
        return super().dispatch(request, *args, **kwargs)
