from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import PhoneCode, User, LoginFailure


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ["-date_joined"]
    list_display = ["phone", "name", "email", "email_verified_at", "company", "terms_accepted_at", "is_staff", "date_joined"]
    search_fields = ["phone", "name", "email"]
    fieldsets = (
        (None, {"fields": ("phone", "password")}),
        ("Profil", {"fields": ("name", "email", "email_verified_at", "company", "terms_accepted_at")}),
        ("Droits", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("phone", "name", "password1", "password2")}),)


@admin.register(PhoneCode)
class PhoneCodeAdmin(admin.ModelAdmin):
    list_display = ["phone", "purpose", "created_at", "attempts", "verified", "ip"]
    list_filter = ["purpose"]
    readonly_fields = ["phone", "purpose", "code_hash", "created_at", "attempts", "used", "verified", "ip"]
    search_fields = ["phone", "ip"]


@admin.register(LoginFailure)
class LoginFailureAdmin(admin.ModelAdmin):
    list_display = ["created_at", "ip", "username"]
    search_fields = ["ip", "username"]
    readonly_fields = ["created_at", "ip", "username"]
