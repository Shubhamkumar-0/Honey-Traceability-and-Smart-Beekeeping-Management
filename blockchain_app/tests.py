from datetime import datetime, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone as django_timezone

from batches.models import HoneyBatch

from .models import BlockchainRecord
from .services import RegistrationReceipt, register_batch_commitment

User = get_user_model()


class SepoliaReceiptPersistenceTests(TestCase):
    def test_registration_persists_transaction_timestamp_and_receipt(self):
        beekeeper = User.objects.create_user(
            username="chain-keeper",
            email="chain-keeper@example.test",
            password="A-strong-test-password-2026",
            role=User.Role.BEEKEEPER,
        )
        batch = HoneyBatch.objects.create(
            beekeeper=beekeeper,
            variety="Wildflower",
            origin="Coorg, Karnataka",
            harvest_date=django_timezone.localdate(),
            quantity_kg="12.50",
            quality_details="Inspection notes.",
        )
        timestamp = datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc)

        class SepoliaAdapterStub:
            def register_batch(self, reference, digest):
                return RegistrationReceipt(
                    transaction_hash="0x" + "a" * 64,
                    block_number=123,
                    chain_id=11155111,
                    transaction_timestamp=timestamp,
                )

        with patch(
            "blockchain_app.services.get_blockchain_adapter",
            return_value=SepoliaAdapterStub(),
        ):
            record = register_batch_commitment(batch)

        record.refresh_from_db()
        self.assertEqual(record.status, BlockchainRecord.Status.SUBMITTED)
        self.assertEqual(record.transaction_hash, "0x" + "a" * 64)
        self.assertEqual(record.block_number, 123)
        self.assertEqual(record.chain_id, 11155111)
        self.assertEqual(record.transaction_timestamp, timestamp)
