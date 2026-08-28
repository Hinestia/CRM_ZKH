from rest_framework import serializers

from .models import Employee


class EmployeeSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    short_name = serializers.CharField(read_only=True)
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = Employee
        fields = (
            "id",
            "username",
            "last_name",
            "first_name",
            "middle_name",
            "full_name",
            "short_name",
            "email",
            "phone",
            "role",
            "is_active",
            "last_login",
            "password",
        )
        read_only_fields = ("last_login",)

    def _apply_password(self, employee, password):
        if password:
            employee.set_password(password)
            employee.save(update_fields=["password"])

    def create(self, validated_data):
        password = validated_data.pop("password", "")
        employee = Employee.objects.create(**validated_data)
        self._apply_password(employee, password)
        employee.sync_group()
        return employee

    def update(self, instance, validated_data):
        password = validated_data.pop("password", "")
        employee = super().update(instance, validated_data)
        self._apply_password(employee, password)
        employee.sync_group()
        return employee
