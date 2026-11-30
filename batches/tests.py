import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from blockchain_app.models import BlockchainRecord
from blockchain_app.services import calculate_batch_hash, register_batch_commitment

from .models import BatchAssignment, HoneyBatch, TraceabilityEvent

User = get_user_model()


class BatchWorkflowTests(TestCase):
    def setUp(self):
        self.temp_media = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_media.cleanup)
        media_override = override_settings(MEDIA_ROOT=self.temp_media.name)
        media_override.enable()
        self.addCleanup(media_override.disable)
        self.beekeeper = User.objects.create_user(
            username="keeper",
            email="keeper@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.BEEKEEPER,
        )

    def batch_payload(self):
        return {
            "variety": "Wildflower",
            "origin": "Coorg, Karnataka",
            "harvest_date": (timezone.localdate() - timedelta(days=1)).isoformat(),
            "quantity_kg": "24.50",
            "quality_details": "User-entered inspection notes.",
            "moisture_percentage": "17.20",
        }

    def test_authenticated_beekeeper_creates_batch_qr_and_local_commitment(self):
        self.client.force_login(self.beekeeper)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("batches:create"), self.batch_payload())
        batch = HoneyBatch.objects.get(beekeeper=self.beekeeper)
        self.assertRedirects(response, reverse("batches:detail", args=(batch.batch_id,)))
        self.assertTrue(batch.qr_code.image.name.endswith(".png"))
        self.assertTrue(batch.qr_code.image.storage.exists(batch.qr_code.image.name))
        record = BlockchainRecord.objects.get(batch=batch)
        self.assertEqual(record.status, BlockchainRecord.Status.MOCK)
        self.assertEqual(record.transaction_hash, "")
        detail_response = self.client.get(reverse("batches:detail", args=(batch.batch_id,)))
        self.assertContains(detail_response, "Mock Verified (local only)")
        self.assertTrue(batch.events.filter(event_type=TraceabilityEvent.EventType.HARVESTED).exists())

    def test_future_harvest_date_is_rejected(self):
        self.client.force_login(self.beekeeper)
        payload = self.batch_payload()
        payload["harvest_date"] = (timezone.localdate() + timedelta(days=1)).isoformat()
        response = self.client.post(reverse("batches:create"), payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Harvest date cannot be in the future.")
        self.assertFalse(HoneyBatch.objects.exists())

    def test_duplicate_batch_identifier_is_rejected_by_database(self):
        batch = HoneyBatch.objects.create(beekeeper=self.beekeeper, **self.batch_payload())
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                HoneyBatch.objects.create(
                    batch_id=batch.batch_id,
                    beekeeper=self.beekeeper,
                    **self.batch_payload(),
                )

    def test_processor_cannot_view_batch_without_assignment(self):
        batch = HoneyBatch.objects.create(beekeeper=self.beekeeper, **self.batch_payload())
        processor = User.objects.create_user(
            username="processor",
            email="processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        self.client.force_login(processor)
        self.assertEqual(
            self.client.get(reverse("batches:detail", args=(batch.batch_id,))).status_code,
            404,
        )

    def test_assigned_processor_can_record_processing_event(self):
        batch = HoneyBatch.objects.create(beekeeper=self.beekeeper, **self.batch_payload())
        processor = User.objects.create_user(
            username="processor",
            email="processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        BatchAssignment.objects.create(batch=batch, user=processor, assigned_by=self.beekeeper)
        self.client.force_login(processor)
        response = self.client.post(
            reverse("batches:detail", args=(batch.batch_id,)),
            {
                "event_type": TraceabilityEvent.EventType.PROCESSING,
                "location": "Processing facility",
                "description": "Filtered and settled.",
            },
        )
        self.assertRedirects(response, reverse("batches:detail", args=(batch.batch_id,)))
        batch.refresh_from_db()
        self.assertEqual(batch.status, HoneyBatch.Status.PROCESSING)
        self.assertTrue(
            batch.events.filter(
                event_type=TraceabilityEvent.EventType.PROCESSING,
                responsible_user=processor,
            ).exists()
        )

    def test_public_verification_works_and_unknown_batch_returns_404(self):
        batch = HoneyBatch.objects.create(beekeeper=self.beekeeper, **self.batch_payload())
        register_batch_commitment(batch)
        response = self.client.get(reverse("verification:verify", args=(batch.batch_id,)))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mock Verified (local only)")
        self.assertEqual(
            self.client.get(reverse("verification:verify", args=("unknown-batch",))).status_code,
            404,
        )

    def test_hash_is_deterministic_and_changed_selected_data_is_detected(self):
        batch = HoneyBatch.objects.create(beekeeper=self.beekeeper, **self.batch_payload())
        digest = calculate_batch_hash(batch)
        self.assertEqual(digest, calculate_batch_hash(batch))
        register_batch_commitment(batch)
        batch.variety = "Different variety"
        batch.save()
        response = self.client.get(reverse("verification:verify", args=(batch.batch_id,)))
        self.assertContains(response, "Mock Hash Mismatch (local only)")

    def test_dashboard_requires_login(self):
        response = self.client.get(reverse("dashboard:home"))
        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('dashboard:home')}",
        )

    def test_non_beekeeper_cannot_create_batch(self):
        processor = User.objects.create_user(
            username="processor",
            email="processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        self.client.force_login(processor)
        self.assertEqual(self.client.get(reverse("batches:create")).status_code, 403)
