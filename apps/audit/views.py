from django.db.models import Q
from django.shortcuts import render
from django.views import View

from apps.accounts.mixins import AdminRequiredMixin
from .models import AuditLog


class AdminAuditView(AdminRequiredMixin, View):
    def get(self, request):
        qs = AuditLog.objects.all()
        role_f = request.GET.get("role", "")
        q = (request.GET.get("q") or "").strip()
        if role_f:
            qs = qs.filter(actor_role=role_f)
        if q:
            qs = qs.filter(Q(entity_id__icontains=q) | Q(remarks__icontains=q) | Q(actor_name__icontains=q))
        return render(
            request,
            "audit/admin_audit.html",
            {"logs": qs[:150], "role_f": role_f, "q": q},
        )
