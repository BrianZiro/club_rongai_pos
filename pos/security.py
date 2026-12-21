from datetime import timedelta
from django.contrib.admin.models import LogEntry
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.views import PasswordChangeView
from django.core.exceptions import PermissionDenied
from django.db.models.signals import post_save
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils import timezone
from .models import AuditLog, User
from .services import audit

def client_ip(request):
    if not request:
        return None
    ip = request.META.get("REMOTE_ADDR")
    # X-Real-IP is trusted only when the request comes from the local proxy.
    return request.META.get("HTTP_X_REAL_IP", ip) if ip == "127.0.0.1" else ip

class ThrottledBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        ip = client_ip(request)
        recent = AuditLog.objects.filter(action="login_failed", ip=ip, created__gte=timezone.now() - timedelta(minutes=15))
        if recent.filter(detail__iexact=username or "").count() >= 5 or (ip and recent.count() >= 30):
            raise PermissionDenied
        return super().authenticate(request, username, password, **kwargs)

class ForcePasswordChange:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and user.must_change and not request.path.startswith(("/accounts/password_change/", "/accounts/logout/", "/static/")):
            return redirect("password_change")
        return self.get_response(request)

class ChangePassword(PasswordChangeView):
    success_url = reverse_lazy("dashboard")

    def form_valid(self, form):
        response = super().form_valid(form)
        User.objects.filter(pk=self.request.user.pk).update(must_change=False)
        audit(self.request.user, "password_change", self.request.user.username)
        return response

def mirror_admin(sender, instance, created, **kwargs):
    if created:
        audit(instance.user, "admin_change", f"{instance.content_type}: {instance.object_repr} {instance.get_change_message()}")

post_save.connect(mirror_admin, sender=LogEntry)
