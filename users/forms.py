from django import forms
from django.contrib.auth.forms import AuthenticationForm

from .models import Employee, Role


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        label="Логин",
        widget=forms.TextInput(attrs={"class": "input", "autofocus": True, "autocomplete": "username"}),
    )
    password = forms.CharField(
        label="Пароль",
        widget=forms.PasswordInput(attrs={"class": "input", "autocomplete": "current-password"}),
    )
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Неверный логин или пароль.",
        "inactive": "Учётная запись заблокирована. Обратитесь к администратору.",
    }


class EmployeeForm(forms.ModelForm):
    password1 = forms.CharField(
        label="Пароль",
        required=False,
        widget=forms.PasswordInput(attrs={"class": "input", "autocomplete": "new-password"}),
        help_text="Оставьте пустым, чтобы не менять пароль.",
    )

    class Meta:
        model = Employee
        fields = (
            "last_name",
            "first_name",
            "middle_name",
            "username",
            "email",
            "phone",
            "role",
            "is_active",
        )
        labels = {"username": "Логин", "is_active": "Учётная запись активна"}
        widgets = {
            "last_name": forms.TextInput(attrs={"class": "input"}),
            "first_name": forms.TextInput(attrs={"class": "input"}),
            "middle_name": forms.TextInput(attrs={"class": "input"}),
            "username": forms.TextInput(attrs={"class": "input"}),
            "email": forms.EmailInput(attrs={"class": "input"}),
            "phone": forms.TextInput(attrs={"class": "input"}),
            "role": forms.Select(attrs={"class": "input"}),
            "is_active": forms.CheckboxInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk is None:
            self.fields["password1"].required = True
            self.fields["password1"].help_text = "Пароль для первого входа."

    def clean_role(self):
        role = self.cleaned_data["role"]
        if role not in Role.values:
            raise forms.ValidationError("Неизвестная роль.")
        return role

    def save(self, commit=True):
        employee = super().save(commit=False)
        password = self.cleaned_data.get("password1")
        if password:
            employee.set_password(password)
        if commit:
            employee.save()
            employee.sync_group()
        return employee
