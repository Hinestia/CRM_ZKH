from django.urls import path

from . import views

app_name = "users"

urlpatterns = [
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("staff/", views.EmployeeListView.as_view(), name="employee_list"),
    path("staff/new/", views.employee_form, name="employee_create"),
    path("staff/<int:pk>/edit/", views.employee_form, name="employee_edit"),
]
