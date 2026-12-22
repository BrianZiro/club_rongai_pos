from datetime import timedelta
import secrets
import string
from django.conf import settings
from django.contrib import messages
from django.core.mail import send_mail
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.views import PasswordChangeView
from django.contrib.auth.views import LoginView as DjangoLoginView, LogoutView as DjangoLogoutView
from django.contrib.auth import logout
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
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

class LoginView(DjangoLoginView):
    template_name = "registration/login.html"

    def form_valid(self, form):
        audit(form.get_user(), "login", form.get_user().username, client_ip(self.request))
        return super().form_valid(form)

    def form_invalid(self, form):
        audit(None, "login_failed", self.request.POST.get("username", "")[:150], client_ip(self.request))
        return super().form_invalid(form)

class LogoutView(DjangoLogoutView):
    def post(self, request, *args, **kwargs):
        audit(request.user if request.user.is_authenticated else None, "logout", "Session ended", client_ip(request))
        return super().post(request, *args, **kwargs)

class ForcePasswordChange:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and user.must_change and not request.path.startswith(("/accounts/password_change/", "/accounts/logout/", "/static/")):
            return redirect("password_change")
        return self.get_response(request)

class InactiveLogout:
    """Expire sessions after 30 minutes without an authenticated request."""
    timeout = 30 * 60

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated:
            now = timezone.now().timestamp()
            previous = request.session.get("pos_last_activity")
            if previous and now - previous > self.timeout:
                audit(user, "logout_timeout", "Logged out after 30 minutes of inactivity", client_ip(request))
                logout(request)
                return redirect("login")
            request.session["pos_last_activity"] = now
        return self.get_response(request)

class ChangePassword(PasswordChangeView):
    success_url = reverse_lazy("dashboard")
    template_name = "password_change_form.html"

    def form_valid(self, form):
        response = super().form_valid(form)
        User.objects.filter(pk=self.request.user.pk).update(must_change=False)
        audit(self.request.user, "password_change", self.request.user.username)
        return response

def forgot(request):
    if request.method == "POST":
        email = request.POST.get("email", "").strip()
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            alphabet = string.ascii_letters + string.digits + "!@#%"
            temporary = "".join(secrets.choice(alphabet) for _ in range(16))
            user.set_password(temporary)
            user.must_change = True
            user.save(update_fields=["password", "must_change"])
            send_mail("Club Rongai POS temporary password", f"Your temporary password is: {temporary}\nSign in, then set a new password in Settings.", settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False)
            audit(user, "password_reset", "Temporary password emailed")
        messages.success(request, "If the address belongs to an active account, a temporary password has been sent.")
        return redirect("password_reset")
    return render(request, "forgot.html")
