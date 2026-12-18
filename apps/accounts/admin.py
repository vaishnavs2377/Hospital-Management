from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("email", "full_name", "role", "mobile", "is_active")
    list_filter = ("role", "is_active")
    search_fields = ("email", "full_name", "mobile")
    ordering = ("full_name",)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal", {"fields": ("full_name", "mobile", "date_of_birth", "gender", "address")}),
        ("Role & Status", {"fields": ("role", "is_active", "is_staff", "is_superuser")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "full_name", "mobile", "role", "password1", "password2"),
            },
        ),
    )
