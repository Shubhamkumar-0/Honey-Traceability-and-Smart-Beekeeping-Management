from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from batches.models import (
    BatchAssignment,
    HoneyBatch,
    QRCodeRecord,
    TraceabilityEvent,
)
from blockchain_app.models import BlockchainRecord

User = get_user_model()


class DashboardTests(TestCase):
    def setUp(self):
        self.beekeeper = User.objects.create_user(
            username="dashboard-keeper",
            email="dashboard-keeper@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.BEEKEEPER,
        )
        self.batch = self.create_batch("HC-ACCESSIBLE-001", self.beekeeper)
        self.other_beekeeper = User.objects.create_user(
            username="other-keeper",
            email="other-keeper@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.BEEKEEPER,
        )
        self.other_batch = self.create_batch("HC-PRIVATE-002", self.other_beekeeper)

    def create_batch(self, batch_id, beekeeper):
        return HoneyBatch.objects.create(
            batch_id=batch_id,
            beekeeper=beekeeper,
            variety="Wildflower",
            origin="Coorg, Karnataka",
            harvest_date=timezone.localdate() - timedelta(days=1),
            quantity_kg="12.50",
            quality_details="Inspection notes.",
        )

    def test_assigned_user_sees_only_accessible_batches_in_workspace_pages(self):
        processor = User.objects.create_user(
            username="dashboard-processor",
            email="dashboard-processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        BatchAssignment.objects.create(
            batch=self.batch,
            user=processor,
            assigned_by=self.beekeeper,
        )
        TraceabilityEvent.objects.create(
            batch=self.batch,
            event_type=TraceabilityEvent.EventType.PROCESSING,
            location="Processing facility",
            responsible_user=processor,
            description="Batch processed.",
        )
        QRCodeRecord.objects.create(
            batch=self.batch,
            image="qr_codes/accessible.png",
            verification_url="https://example.test/verify/HC-ACCESSIBLE-001/",
        )
        QRCodeRecord.objects.create(
            batch=self.other_batch,
            image="qr_codes/private.png",
            verification_url="https://example.test/verify/HC-PRIVATE-002/",
        )
        BlockchainRecord.objects.create(
            batch=self.batch,
            batch_hash="a" * 64,
            status=BlockchainRecord.Status.MOCK,
        )
        BlockchainRecord.objects.create(
            batch=self.other_batch,
            batch_hash="b" * 64,
            status=BlockchainRecord.Status.MOCK,
        )
        self.client.force_login(processor)

        pages = (
            ("dashboard:home", "HC-ACCESSIBLE-001"),
            ("dashboard:activity", "HC-ACCESSIBLE-001"),
            ("dashboard:qr_codes", "HC-ACCESSIBLE-001"),
            ("dashboard:blockchain_records", "HC-ACCESSIBLE-001"),
        )
        for route_name, visible_batch_id in pages:
            with self.subTest(page=route_name):
                response = self.client.get(reverse(route_name))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, visible_batch_id)
                self.assertNotContains(response, "HC-PRIVATE-002")

    def test_administrator_dashboard_includes_platform_totals(self):
        administrator = User.objects.create_user(
            username="dashboard-admin",
            email="dashboard-admin@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.ADMIN,
        )
        self.client.force_login(administrator)

        response = self.client.get(reverse("dashboard:home"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["workspace"]["title"], "Administrator workspace")
        self.assertContains(response, "Platform overview")
        self.assertContains(response, "Beekeepers")
        self.assertEqual(response.context["admin_metrics"]["all_batches"], 2)

    def test_dashboard_workspace_actions_match_operational_roles(self):
        processor = User.objects.create_user(
            username="workspace-processor",
            email="workspace-processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        distributor = User.objects.create_user(
            username="workspace-distributor",
            email="workspace-distributor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.DISTRIBUTOR,
        )
        for user in (processor, distributor):
            BatchAssignment.objects.create(
                batch=self.batch,
                user=user,
                assigned_by=self.beekeeper,
            )

        expectations = (
            (self.beekeeper, "Apiary workspace", "Register a batch"),
            (processor, "Processing workspace", "View assigned batches"),
            (distributor, "Distribution workspace", "View assigned batches"),
        )
        for user, title, action_label in expectations:
            with self.subTest(role=user.role):
                self.client.force_login(user)
                response = self.client.get(reverse("dashboard:home"))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["workspace"]["title"], title)
                self.assertEqual(
                    response.context["workspace"]["action_label"],
                    action_label,
                )
                self.assertContains(response, "HC-ACCESSIBLE-001")
                self.assertNotContains(response, "HC-PRIVATE-002")
