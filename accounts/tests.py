from django.test import TestCase
from django.urls import reverse

from .models import BeekeeperProfile, User


class RegistrationTests(TestCase):
    def test_empty_registration_post_shows_required_field_errors(self):
        response = self.client.post(reverse("accounts:register"), {})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].is_bound)
        self.assertTrue(response.context["form"].errors)

    def test_registration_creates_beekeeper_and_profile(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "keeper",
                "first_name": "Asha",
                "last_name": "Rao",
                "email": "asha@example.test",
                "phone": "555-0101",
                "role": User.Role.BEEKEEPER,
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

    def test_registration_allows_processor_and_distributor_without_beekeeper_profiles(self):
        for role, username in (
            (User.Role.PROCESSOR, "processor"),
            (User.Role.DISTRIBUTOR, "distributor"),
        ):
            with self.subTest(role=role):
                response = self.client.post(
                    reverse("accounts:register"),
                    {
                        "username": username,
                        "email": f"{username}@example.test",
                        "role": role,
                        "password1": "A-strong-test-password-2026",
                        "password2": "A-strong-test-password-2026",
                    },
                )
                self.assertRedirects(response, reverse("dashboard:home"))
                user = User.objects.get(username=username)
                self.assertEqual(user.role, role)
                self.assertFalse(
                    BeekeeperProfile.objects.filter(user=user).exists()
                )
                self.client.logout()

    def test_registration_does_not_allow_public_administrator_signup(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "public-admin",
                "email": "public-admin@example.test",
                "role": User.Role.ADMIN,
                "location": "Coorg",
                "password1": "A-strong-test-password-2026",
                "password2": "A-strong-test-password-2026",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("role", response.context["form"].errors)
        self.assertFalse(User.objects.filter(username="public-admin").exists())

    def test_beekeeper_registration_requires_location(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "keeper-without-location",
                "email": "keeper-without-location@example.test",
                "role": User.Role.BEEKEEPER,
                "password1": "A-strong-test-password-2026",
                "password2": "A-strong-test-password-2026",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("location", response.context["form"].errors)
        self.assertFalse(
            User.objects.filter(username="keeper-without-location").exists()
        )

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


class ProfileTests(TestCase):
    def test_empty_profile_post_shows_required_field_errors(self):
        user = User.objects.create_user(
            username="profile-user",
            email="profile@example.test",
            password="A-strong-test-password-2026",
        )
        self.client.force_login(user)

        response = self.client.post(reverse("accounts:profile"), {})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].is_bound)
        self.assertTrue(response.context["form"].errors)

    def test_beekeeper_can_opt_in_to_public_name_display(self):
        user = User.objects.create_user(
            username="public-keeper",
            first_name="Asha",
            last_name="Rao",
            email="public-keeper@example.test",
            password="A-strong-test-password-2026",
        )
        profile = BeekeeperProfile.objects.create(user=user, location="Coorg")
        self.client.force_login(user)

        response = self.client.post(
            reverse("accounts:profile"),
            {
                "first_name": user.first_name,
                "last_name": user.last_name,
                "email": user.email,
                "phone": "",
                "public_name_visible": "on",
            },
        )

        self.assertRedirects(response, reverse("accounts:profile"))
        profile.refresh_from_db()
        self.assertTrue(profile.public_name_visible)


class AdminRolePermissionTests(TestCase):
    def test_administrator_role_can_access_django_user_management(self):
        administrator = User.objects.create_user(
            username="role-admin",
            email="role-admin@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.ADMIN,
        )
        self.assertTrue(administrator.is_staff)
        self.client.force_login(administrator)

        response = self.client.get(reverse("admin:accounts_user_changelist"))

        self.assertEqual(response.status_code, 200)

    def test_changing_administrator_role_revokes_staff_access(self):
        administrator = User.objects.create_user(
            username="demoted-admin",
            email="demoted-admin@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.ADMIN,
        )
        administrator.role = User.Role.BEEKEEPER
        administrator.save(update_fields=["role"])
        administrator.refresh_from_db()

        self.assertFalse(administrator.is_staff)
        self.client.force_login(administrator)
        response = self.client.get(reverse("admin:accounts_user_changelist"))

        self.assertEqual(response.status_code, 302)
