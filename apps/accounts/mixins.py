from functools import wraps
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect, render


def render_access_denied(request, required_role_label="authorized staff"):
    return render(
        request,
        "core/403.html",
        {
            "required_role_label": required_role_label,
        },
        status=403,
    )


class RoleRequiredMixin(LoginRequiredMixin):
    allowed_roles = ()
    required_role_label = "authorized users"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if self.allowed_roles and request.user.role not in self.allowed_roles:
            return render_access_denied(request, self.required_role_label)
        return super().dispatch(request, *args, **kwargs)


class PatientRequiredMixin(RoleRequiredMixin):
    allowed_roles = ("patient",)
    required_role_label = "patients"


class DoctorRequiredMixin(RoleRequiredMixin):
    allowed_roles = ("doctor",)
    required_role_label = "doctors"


class AdminRequiredMixin(RoleRequiredMixin):
    allowed_roles = ("admin",)
    required_role_label = "administrators"


def role_required(*roles, label="authorized users"):
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect(f"/sign-in/?next={request.path}")
            if roles and request.user.role not in roles:
                return render_access_denied(request, label)
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator


def get_user_clinic(user):
    """Return the Clinic owned by a clinic administrator, or None for platform superusers."""
    if not user or not user.is_authenticated or user.is_superuser:
        return None
    return user.owned_clinics.first()


def staff_only(view_func):
    return role_required("doctor", "admin", label="staff")(view_func)
