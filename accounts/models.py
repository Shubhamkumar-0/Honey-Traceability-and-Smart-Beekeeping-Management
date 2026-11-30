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

    def __str__(self):
        return self.get_full_name() or self.username


class BeekeeperProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="beekeeper_profile")
    location = models.CharField(max_length=200)
    address = models.TextField(blank=True)
    registered_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Beekeeper profile: {self.user}"
