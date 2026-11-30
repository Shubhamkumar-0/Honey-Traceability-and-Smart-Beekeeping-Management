from django.test import TestCase
from django.urls import reverse


class ContactFormTests(TestCase):
    def test_empty_contact_post_shows_required_field_errors(self):
        response = self.client.post(reverse("publicsite:contact"), {})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].is_bound)
        self.assertTrue(response.context["form"].errors)
