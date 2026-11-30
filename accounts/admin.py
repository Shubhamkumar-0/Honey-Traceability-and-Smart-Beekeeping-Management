from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import BeekeeperProfile, User


@admin.register(User)
class HoneyChainUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Honey Chain", {"fields": ("role", "phone")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("Honey Chain", {"fields": ("email", "role", "phone")}),
    )
    list_display = ("username", "email", "first_name", "last_name", "role", "is_active")
    list_filter = ("role", "is_active", "is_staff")
    search_fields = ("username", "email", "first_name", "last_name")


@admin.register(BeekeeperProfile)
class BeekeeperProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "location", "public_name_visible", "registered_at")
    search_fields = ("user__username", "user__email", "location")
