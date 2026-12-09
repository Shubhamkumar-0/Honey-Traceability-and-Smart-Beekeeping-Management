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
        blockchain_response = self.client.get(reverse("dashboard:blockchain_records"))
        self.assertContains(blockchain_response, "Not applicable (local mock)")
        self.assertContains(blockchain_response, "No block (local mock)")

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

    def test_dashboard_status_fallback_shows_batch_counts_without_chart_javascript(self):
        self.client.force_login(self.beekeeper)

        response = self.client.get(reverse("dashboard:home"))

        self.assertEqual(
            response.context["status_breakdown"],
            [{"label": "Harvested", "count": 1, "percentage": 100}],
        )
        self.assertContains(response, "Harvested")
        self.assertContains(response, "width: 100%")

    def test_dashboard_and_history_filter_events_to_one_batch(self):
        second_batch = self.create_batch("HC-ACCESSIBLE-003", self.beekeeper)
        TraceabilityEvent.objects.create(
            batch=self.batch,
            event_type=TraceabilityEvent.EventType.QUALITY,
            location="Selected batch location",
            responsible_user=self.beekeeper,
            description="Selected batch event.",
        )
        TraceabilityEvent.objects.create(
            batch=second_batch,
            event_type=TraceabilityEvent.EventType.QUALITY,
            location="Other batch location",
            responsible_user=self.beekeeper,
            description="Other batch event.",
        )
        self.client.force_login(self.beekeeper)
        query = {"batch": self.batch.pk}

        dashboard_response = self.client.get(
            reverse("dashboard:home"),
            query,
        )
        self.assertEqual(dashboard_response.context["event_count"], 1)
        self.assertContains(dashboard_response, "Selected batch location")
        self.assertNotContains(dashboard_response, "Other batch location")

        history_response = self.client.get(
            reverse("dashboard:activity"),
            query,
        )
        self.assertContains(history_response, "Selected batch location")
        self.assertNotContains(history_response, "Other batch location")

    def test_batch_filter_cannot_show_another_users_events(self):
        TraceabilityEvent.objects.create(
            batch=self.other_batch,
            event_type=TraceabilityEvent.EventType.QUALITY,
            location="Private batch location",
            responsible_user=self.other_beekeeper,
            description="Private batch event.",
        )
        self.client.force_login(self.beekeeper)

        response = self.client.get(
            reverse("dashboard:activity"),
            {"batch": self.other_batch.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Select a valid choice")
        self.assertNotContains(response, "Private batch location")

    def test_processor_and_distributor_dashboards_show_distinct_work_queues(self):
        processor = User.objects.create_user(
            username="queue-processor",
            email="queue-processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        distributor = User.objects.create_user(
            username="queue-distributor",
            email="queue-distributor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.DISTRIBUTOR,
        )
        self.batch.status = HoneyBatch.Status.PACKAGED
        self.batch.save(update_fields=("status",))
        for participant in (processor, distributor):
            BatchAssignment.objects.create(
                batch=self.batch,
                user=participant,
                assigned_by=self.beekeeper,
            )

        self.client.force_login(processor)
        processor_response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(
            processor_response.context["workflow_title"],
            "Processing work queue",
        )
        processor_stages = processor_response.context["workflow_stages"]
        self.assertEqual(
            [stage["label"] for stage in processor_stages],
            ["Awaiting processing", "In processing", "Ready for handoff"],
        )
        self.assertEqual(processor_stages[2]["count"], 1)
        self.assertContains(processor_response, "Ready for handoff")

        self.client.force_login(distributor)
        distributor_response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(
            distributor_response.context["workflow_title"],
            "Distribution work queue",
        )
        distributor_stages = distributor_response.context["workflow_stages"]
        self.assertEqual(
            [stage["label"] for stage in distributor_stages],
            [
                "Waiting for processor",
                "Ready to dispatch",
                "In transit",
                "Received",
                "Available for sale",
            ],
        )
        self.assertEqual(distributor_stages[1]["count"], 1)
        self.assertContains(distributor_response, "Record dispatch")
        self.assertNotContains(distributor_response, "Processing work queue")
