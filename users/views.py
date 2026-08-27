"""Экраны авторизации и справочника сотрудников."""
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse_lazy
from django.views.generic import ListView

from .forms import EmployeeForm, LoginForm
from .models import Employee
from .permissions import AdminRoleRequiredMixin


class LoginView(auth_views.LoginView):
    template_name = "users/login.html"
    form_class = LoginForm
    redirect_authenticated_user = True


class LogoutView(auth_views.LogoutView):
    next_page = reverse_lazy("users:login")


class EmployeeListView(LoginRequiredMixin, AdminRoleRequiredMixin, ListView):
    model = Employee
    template_name = "users/employee_list.html"
    context_object_name = "employees"
    paginate_by = 50

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_nav"] = "staff"
        return context


class EmployeeFormMixin(LoginRequiredMixin, AdminRoleRequiredMixin):
    """Общая логика модальных окон создания/редактирования сотрудника."""


def employee_form(request, pk=None):
    """HTMX-модалка сотрудника: GET — форма, POST — сохранение."""
    from .permissions import user_is_admin

    if not user_is_admin(request.user):
        return HttpResponse("Недостаточно прав.", status=403)

    employee = get_object_or_404(Employee, pk=pk) if pk else None
    if request.method == "POST":
        form = EmployeeForm(request.POST, instance=employee)
        if form.is_valid():
            form.save()
            response = HttpResponse(status=204)
            response["HX-Redirect"] = reverse_lazy("users:employee_list")
            return response
    else:
        form = EmployeeForm(instance=employee)

    return render(
        request,
        "users/partials/employee_modal.html",
        {
            "form": form,
            "employee": employee,
            "modal_title": "Изменить сотрудника" if employee else "Добавить сотрудника",
        },
    )
