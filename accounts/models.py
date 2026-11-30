from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Administrator"
        BEEKEEPER = "beekeeper", "Beekeeper / Producer"
        PROCESSOR = "processor", "Processor / Packer"
        DISTRIBUTOR = "distributor", "Distributor / Retailer"

    email = models.EmailField(unique=True)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.BEEKEEPER, db_index=True)
    phone = models.CharField(max_length=30, blank=True)

    def save(self, *args, **kwargs):
        self.is_staff = self.role == self.Role.ADMIN or self.is_superuser
        if kwargs.get("update_fields"):
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"is_staff"}
        return super().save(*args, **kwargs)

    def has_perm(self, perm, obj=None):
        if self.is_active and self.role == self.Role.ADMIN:
            return True
        return super().has_perm(perm, obj=obj)

    def has_module_perms(self, app_label):
        if self.is_active and self.role == self.Role.ADMIN:
            return True
        return super().has_module_perms(app_label)

    def __str__(self):
        return self.get_full_name() or self.username


class BeekeeperProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="beekeeper_profile")
    location = models.CharField(max_length=200)
    address = models.TextField(blank=True)
    public_name_visible = models.BooleanField(default=False)
    registered_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Beekeeper profile: {self.user}"
