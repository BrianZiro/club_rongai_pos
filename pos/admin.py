from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import AuditLog, User

@admin.register(User)
class EmployeeAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Employee", {"fields": ("phone", "employee_number")}),)

@admin.register(AuditLog)
class AuditAdmin(admin.ModelAdmin):
    list_display = ("created", "user", "action", "detail", "ip")
    list_filter = ("action",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
