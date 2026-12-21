from django.contrib import admin
from django.urls import path, include
from pos import views as v
from pos.reports import reports
from pos import staff
from pos.security import ChangePassword
urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/password_change/", ChangePassword.as_view(), name="password_change"),
    path("accounts/", include("django.contrib.auth.urls")),
    path("", v.dashboard, name="dashboard"),
    path("products/", v.products, name="products"),
    path("products/new/", v.product_form, name="product_add"),
    path("products/<int:pk>/", v.product_form, name="product_edit"),
    path("products/<int:pk>/stock/", v.stock, name="stock"),
    path("shifts/", v.shifts, name="shifts"),
    path("mpesa/<int:pk>/<str:sig>/", v.callback, name="mpesa_callback"),
    path("receipt/<int:pk>/check/", v.check, name="check"),
    path("reports/", reports, name="reports"),
    path("movements/", v.movements, name="movements"),
    path("payments/", v.payments, name="payments"),
    path("receipt/<int:pk>/release/", v.release, name="release"),
    path("sw.js", v.service_worker),
    path("employees/", staff.employees, name="employees"),
    path("employees/new/", staff.employee_form, name="employee_add"),
    path("employees/<int:pk>/", staff.employee_form, name="employee_edit"),
    path("roles/", staff.roles, name="roles"),
    path("roles/<int:pk>/", staff.roles, name="role_edit"),
    path("audit/", staff.audit_log, name="audit"),
    path("sell/", v.sell, name="sell"),
    path("receipt/<int:pk>/", v.receipt, name="receipt"),
]
