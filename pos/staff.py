from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password
from django.conf import settings
from django.core.mail import send_mail
import secrets, string
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from .models import AuditLog, PaymentChannel, User
from .services import audit

def grantable(actor):
    """Nobody can hand out a permission they do not hold."""
    qs = Permission.objects.filter(content_type__app_label="pos").select_related("content_type").order_by("name")
    return qs if actor.is_superuser else qs.filter(codename__in=[p[4:] for p in actor.get_all_permissions() if p.startswith("pos.")])

def within(actor, perms):
    return actor.is_superuser or set(perms) <= actor.get_all_permissions()

def codes(perms):
    return {f"pos.{p.codename}" if p.content_type.app_label == "pos" else str(p.pk) for p in perms}

class EmployeeForm(forms.ModelForm):
    groups = forms.ModelChoiceField(queryset=Group.objects.none(), required=False, label="Available role", empty_label="No role selected")

    class Meta:
        model = User
        fields = ["first_name", "last_name", "username", "email", "phone", "employee_number", "job_title",
                  "is_active", "channel", "groups", "user_permissions"]
        widgets = {"user_permissions": forms.CheckboxSelectMultiple}
        labels = {"groups": "Roles", "user_permissions": "Extra permissions"}

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxSelectMultiple):
                field.widget.attrs["class"] = "form-check-input"
            elif isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs["class"] = "form-check-input"
            elif isinstance(field.widget, forms.Select):
                field.widget.attrs["class"] = "form-select"
            elif isinstance(field.widget, forms.SelectMultiple):
                field.widget.attrs["class"] = "form-select"
            else:
                field.widget.attrs["class"] = "form-control"
        self.fields["user_permissions"].queryset = grantable(actor)
        self.fields["channel"].queryset = PaymentChannel.objects.filter(active=True)
        self.fields["channel"].required = False
        allowed = [g.pk for g in Group.objects.all() if within(actor, codes(g.permissions.all()))]
        self.fields["groups"].queryset = Group.objects.filter(pk__in=allowed)
        self.fields["user_permissions"].help_text = "Select individual system actions. Role permissions are managed in Roles."
        self.fields["is_active"].help_text = "Inactive accounts cannot sign in. Deactivate an account instead of deleting it."

    def _save_m2m(self):
        # The employee UI selects one role; Django's M2M save expects a collection.
        self.cleaned_data["groups"] = [self.cleaned_data["groups"]] if self.cleaned_data.get("groups") else []
        super()._save_m2m()

    def clean(self):
        data = super().clean()
        roles = data.get("groups")
        channel = data.get("channel")
        permissions = data.get("user_permissions")
        if roles and permissions:
            self.add_error("user_permissions", "Choose one available role or individual permissions, not both.")
        cashier_role = roles and roles.name.lower() == "cashier"
        cashier_title = (data.get("job_title") or "").strip().lower() == "cashier"
        if (cashier_role or cashier_title) and not channel:
            self.add_error("channel", "Assign an active payment channel to each cashier.")
        return data

class RoleForm(forms.ModelForm):
    class Meta:
        model = Group
        fields = ["name", "permissions"]
        widgets = {"permissions": forms.CheckboxSelectMultiple}

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["permissions"].queryset = grantable(actor)
        self.fields["permissions"].widget.attrs["class"] = "role-permission-input"
        self.fields["permissions"].help_text = "Choose the POS actions members of this role can perform. You can grant only permissions you currently hold."

@login_required
@permission_required("pos.manage_employees", raise_exception=True)
def employees(request):
    return render(request, "employees.html", {"people": User.objects.filter(is_superuser=False).order_by("username")})

@login_required
@permission_required("pos.manage_employees", raise_exception=True)
def employee_form(request, pk=None):
    person = get_object_or_404(User, pk=pk, is_superuser=False) if pk else None
    if person and (person == request.user or not within(request.user, person.get_all_permissions())):
        raise PermissionDenied
    form = EmployeeForm(request.POST or None, instance=person, actor=request.user)
    if not pk:
        form.fields["email"].required = True
    if form.is_valid():
        with transaction.atomic():
            user = form.save(commit=False)
            temporary = "".join(secrets.choice(string.ascii_letters + string.digits + "!@#%") for _ in range(18)) if not pk else None
            if temporary:
                user.set_password(temporary)
                user.must_change = True
            user.save()
            form.save_m2m()
            if temporary:
                send_mail("Your Club Rongai POS account", f"Hello {user.get_full_name() or user.username},\n\nYour account is ready.\nUsername: {user.username}\nTemporary password: {temporary}\n\nSign in with these details. You will be asked to change the temporary password after login.", settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False)
            if user.channel_id:
                audit(request.user, "channel_assignment", f"{user.username}: {user.channel}")
            roles = ", ".join(g.name for g in user.groups.all())
            extra = ", ".join(p.codename for p in user.user_permissions.all())
            audit(request.user, "employee", f"{user.username} {'updated' if pk else 'created'}: {', '.join(form.changed_data)}. Roles: {roles}. Extra: {extra}")
        messages.success(request, f"Employee updated successfully: {user.username}." if pk else f"Employee added. Username and temporary password were sent to {user.email}.")
        return redirect("employees")
    return render(request, "employee_form.html", {"form": form, "person": person})

@login_required
@permission_required("pos.manage_roles", raise_exception=True)
def roles(request, pk=None):
    role = get_object_or_404(Group, pk=pk) if pk else None
    if role and not within(request.user, codes(role.permissions.all())):
        raise PermissionDenied
    form = RoleForm(request.POST or None, instance=role, actor=request.user)
    if form.is_valid():
        role = form.save()
        audit(request.user, "role", f"{role.name}: {', '.join(p.codename for p in role.permissions.all())}")
        messages.success(request, "Role saved.")
        return redirect("roles")
    return render(request, "roles.html", {"form": form, "roles": Group.objects.all(), "role": role})

@login_required
@permission_required("pos.view_audit_logs", raise_exception=True)
def audit_log(request):
    rows = AuditLog.objects.select_related("user").order_by("-pk")
    if request.GET.get("q"):
        q = request.GET["q"].strip()
        rows = rows.filter(Q(detail__icontains=q) | Q(action__icontains=q) | Q(user__username__icontains=q))
    return render(request, "audit.html", {"rows": rows[:300]})
