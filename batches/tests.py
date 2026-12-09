import tempfile
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import BeekeeperProfile
from blockchain_app.models import BlockchainRecord
from blockchain_app.services import calculate_batch_hash, register_batch_commitment

from .models import BatchAssignment, HoneyBatch, QRCodeRecord, TraceabilityEvent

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

    def create_batch(self, batch_id, beekeeper):
        return HoneyBatch.objects.create(
            batch_id=batch_id,
            beekeeper=beekeeper,
            **self.batch_payload(),
        )

    def test_empty_batch_post_shows_required_field_errors(self):
        self.client.force_login(self.beekeeper)

        response = self.client.post(reverse("batches:create"), {})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].is_bound)
        self.assertTrue(response.context["form"].errors)
        self.assertFalse(HoneyBatch.objects.exists())

    def test_authenticated_beekeeper_creates_batch_qr_and_local_commitment(self):
        self.client.force_login(self.beekeeper)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("batches:create"), self.batch_payload())
        batch = HoneyBatch.objects.get(beekeeper=self.beekeeper)
        self.assertRedirects(response, reverse("batches:detail", args=(batch.batch_id,)))
        self.assertTrue(batch.qr_code.image.name.endswith(".png"))
        self.assertTrue(batch.qr_code.image.storage.exists(batch.qr_code.image.name))
        self.assertEqual(
            batch.qr_code.verification_url,
            response.wsgi_request.build_absolute_uri(
                reverse("verification:verify", args=(batch.batch_id,))
            ),
        )
        record = BlockchainRecord.objects.get(batch=batch)
        self.assertEqual(record.status, BlockchainRecord.Status.MOCK)
        self.assertEqual(record.transaction_hash, "")
        detail_response = self.client.get(reverse("batches:detail", args=(batch.batch_id,)))
        self.assertContains(detail_response, "Mock Verified (local only)")
        self.assertTrue(batch.events.filter(event_type=TraceabilityEvent.EventType.HARVESTED).exists())
        download_response = self.client.get(
            reverse("batches:qr_download", args=(batch.batch_id,))
        )
        self.assertEqual(download_response.status_code, 200)
        self.assertEqual(download_response["Content-Type"], "image/png")
        self.assertIn("attachment", download_response["Content-Disposition"])
        download_response.close()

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
        detail_url = reverse("batches:detail", args=(batch.batch_id,))
        self.assertEqual(self.client.get(detail_url).status_code, 404)
        self.assertEqual(
            self.client.post(
                detail_url,
                {
                    "event_type": TraceabilityEvent.EventType.PROCESSING,
                    "location": "Unauthorized facility",
                    "description": "Unauthorized event.",
                },
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse("batches:qr_download", args=(batch.batch_id,))
            ).status_code,
            404,
        )
        self.assertFalse(batch.events.exists())

    def test_beekeeper_can_assign_owned_batch_to_processor_and_distributor(self):
        for index, role in enumerate(
            (User.Role.PROCESSOR, User.Role.DISTRIBUTOR),
            start=1,
        ):
            with self.subTest(role=role):
                batch = self.create_batch(
                    f"HC-ASSIGN-{index:03d}",
                    self.beekeeper,
                )
                participant = User.objects.create_user(
                    username=f"participant-{index}",
                    email=f"participant-{index}@example.test",
                    password="A-strong-test-password-2026",
                    role=role,
                )
                self.client.force_login(self.beekeeper)

                response = self.client.post(
                    reverse("batches:detail", args=(batch.batch_id,)),
                    {
                        "action": "assign_participant",
                        "user": participant.pk,
                    },
                )

                self.assertRedirects(
                    response,
                    reverse("batches:detail", args=(batch.batch_id,)),
                )
                self.assertTrue(
                    BatchAssignment.objects.filter(
                        batch=batch,
                        user=participant,
                        assigned_by=self.beekeeper,
                    ).exists()
                )
                self.client.force_login(participant)
                dashboard_response = self.client.get(reverse("dashboard:home"))
                self.assertEqual(dashboard_response.context["batch_count"], 1)
                self.assertContains(dashboard_response, batch.batch_id)

    def test_processor_cannot_assign_a_batch_from_the_website(self):
        batch = HoneyBatch.objects.create(beekeeper=self.beekeeper, **self.batch_payload())
        processor = User.objects.create_user(
            username="assigned-processor",
            email="assigned-processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        another_processor = User.objects.create_user(
            username="another-processor",
            email="another-processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        BatchAssignment.objects.create(
            batch=batch,
            user=processor,
            assigned_by=self.beekeeper,
        )
        self.client.force_login(processor)

        response = self.client.post(
            reverse("batches:detail", args=(batch.batch_id,)),
            {
                "action": "assign_participant",
                "user": another_processor.pk,
            },
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            BatchAssignment.objects.filter(
                batch=batch,
                user=another_processor,
            ).exists()
        )

    def test_beekeeper_can_remove_participant_access_without_deleting_history(self):
        batch = self.create_batch("HC-UNASSIGN-001", self.beekeeper)
        processor = User.objects.create_user(
            username="unassigned-processor",
            email="unassigned-processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        assignment = BatchAssignment.objects.create(
            batch=batch,
            user=processor,
            assigned_by=self.beekeeper,
        )
        event = TraceabilityEvent.objects.create(
            batch=batch,
            event_type=TraceabilityEvent.EventType.HARVESTED,
            location="Apiary",
            responsible_user=self.beekeeper,
            description="Harvest recorded.",
        )
        self.client.force_login(self.beekeeper)

        response = self.client.post(
            reverse(
                "batches:unassign",
                args=(batch.batch_id, assignment.pk),
            )
        )

        self.assertRedirects(
            response,
            reverse("batches:detail", args=(batch.batch_id,)),
        )
        self.assertFalse(BatchAssignment.objects.filter(pk=assignment.pk).exists())
        self.assertTrue(HoneyBatch.objects.filter(pk=batch.pk).exists())
        self.assertTrue(TraceabilityEvent.objects.filter(pk=event.pk).exists())

    def test_beekeeper_can_delete_owned_batch_after_typed_confirmation(self):
        batch = self.create_batch("HC-DELETE-001", self.beekeeper)
        participant = User.objects.create_user(
            username="delete-participant",
            email="delete-participant@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        BatchAssignment.objects.create(
            batch=batch,
            user=participant,
            assigned_by=self.beekeeper,
        )
        original_event = TraceabilityEvent.objects.create(
            batch=batch,
            event_type=TraceabilityEvent.EventType.HARVESTED,
            location="Apiary",
            responsible_user=self.beekeeper,
            description="Harvest recorded.",
        )
        correction = TraceabilityEvent.objects.create(
            batch=batch,
            event_type=TraceabilityEvent.EventType.CORRECTION,
            location="Apiary",
            responsible_user=self.beekeeper,
            description="Corrected harvest record.",
            corrects=original_event,
        )
        QRCodeRecord.objects.create(
            batch=batch,
            image="qr_codes/delete-test.png",
            verification_url="https://example.test/verify/HC-DELETE-001/",
        )
        blockchain_record = BlockchainRecord.objects.create(
            batch=batch,
            batch_hash="a" * 64,
            status=BlockchainRecord.Status.MOCK,
        )
        self.client.force_login(self.beekeeper)
        delete_url = reverse("batches:delete", args=(batch.batch_id,))

        confirmation_response = self.client.get(delete_url)
        self.assertEqual(confirmation_response.status_code, 200)
        self.assertContains(confirmation_response, "cannot be deleted there")

        invalid_response = self.client.post(
            delete_url,
            {"confirmation": "not-the-batch-id"},
        )
        self.assertEqual(invalid_response.status_code, 200)
        self.assertTrue(HoneyBatch.objects.filter(pk=batch.pk).exists())

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                delete_url,
                {"confirmation": batch.batch_id},
            )

        self.assertRedirects(response, reverse("batches:list"))
        self.assertFalse(HoneyBatch.objects.filter(pk=batch.pk).exists())
        self.assertFalse(TraceabilityEvent.objects.filter(pk__in=(original_event.pk, correction.pk)).exists())
        self.assertFalse(BatchAssignment.objects.filter(batch=batch).exists())
        self.assertFalse(QRCodeRecord.objects.filter(batch=batch).exists())
        self.assertFalse(BlockchainRecord.objects.filter(pk=blockchain_record.pk).exists())

    def test_user_cannot_remove_or_delete_another_beekeepers_batch(self):
        batch = self.create_batch("HC-OTHER-OWNER-001", self.beekeeper)
        processor = User.objects.create_user(
            username="unauthorized-processor",
            email="unauthorized-processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        assignment = BatchAssignment.objects.create(
            batch=batch,
            user=processor,
            assigned_by=self.beekeeper,
        )
        other_beekeeper = User.objects.create_user(
            username="other-owner",
            email="other-owner@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.BEEKEEPER,
        )
        self.client.force_login(other_beekeeper)

        delete_response = self.client.post(
            reverse("batches:delete", args=(batch.batch_id,)),
            {"confirmation": batch.batch_id},
        )
        unassign_response = self.client.post(
            reverse("batches:unassign", args=(batch.batch_id, assignment.pk))
        )

        self.assertEqual(delete_response.status_code, 404)
        self.assertEqual(unassign_response.status_code, 404)
        self.assertTrue(HoneyBatch.objects.filter(pk=batch.pk).exists())
        self.assertTrue(BatchAssignment.objects.filter(pk=assignment.pk).exists())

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
        self.assertRedirects(
            response,
            f"{reverse('batches:detail', args=(batch.batch_id,))}#traceability-event",
        )
        batch.refresh_from_db()
        self.assertEqual(batch.status, HoneyBatch.Status.PROCESSING)
        self.assertTrue(
            batch.events.filter(
                event_type=TraceabilityEvent.EventType.PROCESSING,
                responsible_user=processor,
            ).exists()
        )
        event = batch.events.get(event_type=TraceabilityEvent.EventType.PROCESSING)
        self.assertEqual(len(event.event_hash), 64)
        self.assertTrue(event.verify_integrity())

        packaging_response = self.client.post(
            reverse("batches:detail", args=(batch.batch_id,)),
            {
                "event_type": TraceabilityEvent.EventType.PACKAGING,
                "location": "Packaging facility",
                "description": "Honey packed and ready for distribution.",
            },
        )
        self.assertRedirects(
            packaging_response,
            f"{reverse('batches:detail', args=(batch.batch_id,))}#traceability-event",
        )
        batch.refresh_from_db()
        self.assertEqual(batch.status, HoneyBatch.Status.PACKAGED)

    def test_assigned_processor_sees_event_fields_and_validation_errors(self):
        batch = HoneyBatch.objects.create(beekeeper=self.beekeeper, **self.batch_payload())
        processor = User.objects.create_user(
            username="form-processor",
            email="form-processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        BatchAssignment.objects.create(
            batch=batch,
            user=processor,
            assigned_by=self.beekeeper,
        )
        self.client.force_login(processor)
        detail_url = reverse("batches:detail", args=(batch.batch_id,))

        get_response = self.client.get(detail_url)
        self.assertContains(get_response, 'name="event_type"')
        self.assertContains(get_response, 'name="location"')
        self.assertContains(get_response, 'name="description"')

        post_response = self.client.post(detail_url, {})
        self.assertEqual(post_response.status_code, 200)
        self.assertContains(post_response, "This field is required.")
        self.assertFalse(batch.events.exclude(event_type=TraceabilityEvent.EventType.HARVESTED).exists())

    def test_assigned_distributor_can_record_dispatch_after_packaging(self):
        batch = HoneyBatch.objects.create(
            beekeeper=self.beekeeper,
            status=HoneyBatch.Status.PACKAGED,
            **self.batch_payload(),
        )
        distributor = User.objects.create_user(
            username="dispatch-distributor",
            email="dispatch-distributor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.DISTRIBUTOR,
        )
        BatchAssignment.objects.create(
            batch=batch,
            user=distributor,
            assigned_by=self.beekeeper,
        )
        self.client.force_login(distributor)
        detail_url = reverse("batches:detail", args=(batch.batch_id,))

        get_response = self.client.get(detail_url)
        self.assertContains(get_response, 'name="event_type"')
        self.assertContains(get_response, "Dispatched")

        post_response = self.client.post(
            detail_url,
            {
                "event_type": TraceabilityEvent.EventType.DISPATCHED,
                "location": "Distribution center",
                "description": "Shipment left the facility.",
            },
        )

        self.assertRedirects(
            post_response,
            f"{detail_url}#traceability-event",
        )
        batch.refresh_from_db()
        self.assertEqual(batch.status, HoneyBatch.Status.DISPATCHED)

        received_response = self.client.post(
            detail_url,
            {
                "event_type": TraceabilityEvent.EventType.RECEIVED,
                "location": "Warehouse",
                "description": "Shipment received.",
            },
        )
        self.assertRedirects(
            received_response,
            f"{detail_url}#traceability-event",
        )
        batch.refresh_from_db()
        self.assertEqual(batch.status, HoneyBatch.Status.RECEIVED)

        available_response = self.client.post(
            detail_url,
            {
                "event_type": TraceabilityEvent.EventType.AVAILABLE,
                "location": "Retail outlet",
                "description": "Batch is available for sale.",
            },
        )
        self.assertRedirects(
            available_response,
            f"{detail_url}#traceability-event",
        )
        batch.refresh_from_db()
        self.assertEqual(batch.status, HoneyBatch.Status.AVAILABLE)

    def test_distributor_cannot_dispatch_before_processor_packages_batch(self):
        batch = HoneyBatch.objects.create(
            beekeeper=self.beekeeper,
            **self.batch_payload(),
        )
        distributor = User.objects.create_user(
            username="waiting-distributor",
            email="waiting-distributor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.DISTRIBUTOR,
        )
        BatchAssignment.objects.create(
            batch=batch,
            user=distributor,
            assigned_by=self.beekeeper,
        )
        self.client.force_login(distributor)
        detail_url = reverse("batches:detail", args=(batch.batch_id,))

        get_response = self.client.get(detail_url)
        self.assertContains(get_response, "Waiting for processor handoff")
        self.assertNotContains(get_response, 'name="event_type"')

        post_response = self.client.post(
            detail_url,
            {
                "event_type": TraceabilityEvent.EventType.DISPATCHED,
                "location": "Distribution center",
                "description": "Too early.",
            },
        )
        self.assertEqual(post_response.status_code, 200)
        self.assertTrue(post_response.context["event_form"].errors)
        self.assertFalse(
            batch.events.exclude(
                event_type=TraceabilityEvent.EventType.HARVESTED,
            ).exists()
        )

    def test_assigned_processor_cannot_post_distributor_only_event_type(self):
        batch = HoneyBatch.objects.create(beekeeper=self.beekeeper, **self.batch_payload())
        processor = User.objects.create_user(
            username="restricted-processor",
            email="restricted-processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        BatchAssignment.objects.create(batch=batch, user=processor, assigned_by=self.beekeeper)
        self.client.force_login(processor)

        response = self.client.post(
            reverse("batches:detail", args=(batch.batch_id,)),
            {
                "event_type": TraceabilityEvent.EventType.DISPATCHED,
                "location": "Distribution center",
                "description": "Unpermitted dispatch.",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["event_form"].errors)
        self.assertFalse(batch.events.exists())

    def test_event_hash_detects_direct_database_modification(self):
        event = TraceabilityEvent.objects.create(
            batch=self.create_batch("HC-HASH-001", self.beekeeper),
            event_type=TraceabilityEvent.EventType.QUALITY,
            location="Inspection facility",
            responsible_user=self.beekeeper,
            description="Initial quality notes.",
        )
        self.assertTrue(event.verify_integrity())

        TraceabilityEvent.objects.filter(pk=event.pk).update(
            description="Tampered quality notes."
        )
        event.refresh_from_db()

        self.assertFalse(event.verify_integrity())

    def test_events_are_immutable_and_batch_deletion_is_protected(self):
        batch = self.create_batch("HC-IMMUTABLE-001", self.beekeeper)
        event = TraceabilityEvent.objects.create(
            batch=batch,
            event_type=TraceabilityEvent.EventType.QUALITY,
            location="Inspection facility",
            responsible_user=self.beekeeper,
            description="Quality notes.",
        )
        event.description = "Changed quality notes."

        with self.assertRaises(ValidationError):
            event.save()
        with self.assertRaises(ValidationError):
            event.delete()
        with self.assertRaises(ProtectedError):
            batch.delete()

    def test_assigned_processor_can_record_a_correction_event(self):
        batch = self.create_batch("HC-CORRECTION-001", self.beekeeper)
        original_event = TraceabilityEvent.objects.create(
            batch=batch,
            event_type=TraceabilityEvent.EventType.PROCESSING,
            location="Processing facility",
            responsible_user=self.beekeeper,
            description="Original processing record.",
        )
        processor = User.objects.create_user(
            username="correction-processor",
            email="correction-processor@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.PROCESSOR,
        )
        BatchAssignment.objects.create(batch=batch, user=processor, assigned_by=self.beekeeper)
        self.client.force_login(processor)

        response = self.client.post(
            reverse("batches:detail", args=(batch.batch_id,)),
            {
                "event_type": TraceabilityEvent.EventType.CORRECTION,
                "corrects": original_event.pk,
                "location": "Processing facility",
                "description": "Correction: processing was completed one day later.",
            },
        )

        self.assertRedirects(
            response,
            f"{reverse('batches:detail', args=(batch.batch_id,))}#traceability-event",
        )
        correction = batch.events.get(event_type=TraceabilityEvent.EventType.CORRECTION)
        self.assertEqual(correction.corrects_id, original_event.pk)
        self.assertTrue(correction.verify_integrity())

    def test_public_verification_works_and_unknown_batch_returns_404(self):
        batch = HoneyBatch.objects.create(beekeeper=self.beekeeper, **self.batch_payload())
        register_batch_commitment(batch)
        response = self.client.get(reverse("verification:verify", args=(batch.batch_id,)))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "LOCAL MOCK VERIFIED — NOT ON-CHAIN")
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
        self.assertContains(response, "LOCAL MOCK HASH MISMATCH — NOT ON-CHAIN")

    def test_public_verification_hides_optional_batch_and_event_details_by_default(self):
        batch = self.create_batch("HC-PRIVATE-PUBLIC-001", self.beekeeper)
        TraceabilityEvent.objects.create(
            batch=batch,
            event_type=TraceabilityEvent.EventType.PROCESSING,
            location="Private processing location",
            responsible_user=self.beekeeper,
            description="Private processing notes.",
        )

        response = self.client.get(
            reverse("verification:verify", args=(batch.batch_id,))
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Wildflower")
        self.assertContains(response, "Harvested")
        self.assertContains(response, "NOT REGISTERED")
        self.assertContains(response, "Database integrity: intact")
        self.assertNotContains(response, "Coorg, Karnataka")
        self.assertNotContains(response, "24.50 kg")
        self.assertNotContains(response, "User-entered inspection notes.")
        self.assertNotContains(response, "Private processing location")
        self.assertNotContains(response, "Private processing notes.")

    def test_public_verification_shows_only_opted_in_details_with_source_labels(self):
        self.beekeeper.first_name = "Asha"
        self.beekeeper.last_name = "Rao"
        self.beekeeper.save()
        BeekeeperProfile.objects.create(
            user=self.beekeeper,
            location="Coorg",
            public_name_visible=True,
        )
        payload = self.batch_payload()
        payload.update(
            {
                "public_origin": True,
                "public_quantity": True,
                "public_moisture": True,
                "public_quality_details": True,
            }
        )
        batch = HoneyBatch.objects.create(beekeeper=self.beekeeper, **payload)
        TraceabilityEvent.objects.create(
            batch=batch,
            event_type=TraceabilityEvent.EventType.PROCESSING,
            location="Public processing location",
            public_location=True,
            responsible_user=self.beekeeper,
            description="Public processing notes.",
            public_description=True,
        )

        response = self.client.get(
            reverse("verification:verify", args=(batch.batch_id,))
        )

        self.assertContains(response, "Asha Rao")
        self.assertContains(response, "Coorg, Karnataka")
        self.assertContains(response, "24.50 kg")
        self.assertContains(response, "17.20%")
        self.assertContains(response, "User-entered inspection notes.")
        self.assertContains(response, "Public processing location")
        self.assertContains(response, "Public processing notes.")
        self.assertContains(response, "Database integrity: intact")
        self.assertContains(response, "Beekeeper-entered; not independently certified.")

    def test_sepolia_verification_displays_explorer_link_and_block(self):
        batch = self.create_batch("HC-EXPLORER-001", self.beekeeper)
        record = BlockchainRecord.objects.create(
            batch=batch,
            batch_hash=calculate_batch_hash(batch),
            status=BlockchainRecord.Status.SUBMITTED,
            transaction_hash="0x" + "e" * 64,
            block_number=789,
            chain_id=11155111,
        )
        with patch(
            "verification.views.verify_batch_commitment",
            return_value="Verified",
        ):
            response = self.client.get(
                reverse("verification:verify", args=(batch.batch_id,))
            )

        self.assertContains(response, "VERIFIED")
        self.assertContains(response, "Block 789")
        self.assertContains(
            response,
            f"https://sepolia.etherscan.io/tx/{record.transaction_hash}",
        )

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
