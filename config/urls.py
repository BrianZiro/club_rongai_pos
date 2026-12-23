from django.http import HttpResponse
from django.urls import path, include
from pos import views as v
from pos.reports import reports
from pos import staff
from pos.security import ChangePassword, LoginView, LogoutView, forgot
urlpatterns = [
    path("accounts/password_change/", ChangePassword.as_view(), name="password_change"),
    path("accounts/login/", LoginView.as_view(), name="login"),
    path("accounts/logout/", LogoutView.as_view(), name="logout"),
    path("accounts/password_reset/", forgot, name="password_reset"),
    path("accounts/ping/", lambda request: HttpResponse(status=204), name="ping"),
    path("settings/", v.settings_page, name="settings"),
    path("", v.dashboard, name="dashboard"),
    path("products/", v.products, name="products"),
    path("products/new/", v.product_form, name="product_add"),
    path("products/<int:pk>/", v.product_form, name="product_edit"),
    path("products/<int:pk>/delete/", v.product_delete, name="product_delete"),
    path("products/<int:pk>/stock/", v.stock, name="stock"),
    path("channels/", v.channels, name="channels"),
    path("channels/<int:pk>/", v.channels, name="channel_edit"),
    path("shifts/", v.shifts, name="shifts"),
    path("mpesa/<int:pk>/<str:sig>/", v.callback, name="mpesa_callback"),
    path("receipt/<int:pk>/check/", v.check, name="check"),
    path("reports/", reports, name="reports"),
    path("movements/", v.movements, name="movements"),
    path("payments/", v.payments, name="payments"),
    path("receipt/<int:pk>/status/", v.pay_status, name="pay_status"),
    path("receipt/<int:pk>/bank-confirm/", v.bank_confirm, name="bank_confirm"),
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
    path("sales/", v.sales, name="sales"),
]
