from rest_framework import viewsets

from .models import Employee
from .permissions import IsAdminRole
from .serializers import EmployeeSerializer


class EmployeeViewSet(viewsets.ModelViewSet):
    """Управление сотрудниками — только для роли ``admin``."""

    queryset = Employee.objects.all()
    serializer_class = EmployeeSerializer
    permission_classes = [IsAdminRole]
    search_fields = ("username", "last_name", "first_name", "email")
    filterset_fields = ("role", "is_active")
