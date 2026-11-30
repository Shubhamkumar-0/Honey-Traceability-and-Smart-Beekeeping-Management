from django.test import TestCase
from django.urls import reverse

from .models import BeekeeperProfile, User


class RegistrationTests(TestCase):
    def test_registration_creates_beekeeper_and_profile(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "keeper",
                "first_name": "Asha",
                "last_name": "Rao",
                "email": "asha@example.test",
                "phone": "555-0101",
                "location": "Coorg",
                "password1": "A-strong-test-password-2026",
                "password2": "A-strong-test-password-2026",
            },
        )
        self.assertRedirects(response, reverse("dashboard:home"))
        user = User.objects.get(username="keeper")
        self.assertEqual(user.role, User.Role.BEEKEEPER)
        self.assertTrue(user.check_password("A-strong-test-password-2026"))
        self.assertTrue(BeekeeperProfile.objects.filter(user=user, location="Coorg").exists())

    def test_login_authenticates_registered_user(self):
        user = User.objects.create_user(
            username="login-user",
            email="login@example.test",
            password="A-strong-test-password-2026",
        )
        self.assertTrue(
            self.client.login(username=user.username, password="A-strong-test-password-2026")
        )
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 200)
