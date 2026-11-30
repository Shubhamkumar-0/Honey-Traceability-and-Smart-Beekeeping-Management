from datetime import datetime, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase
from django.utils import timezone as django_timezone

from batches.models import HoneyBatch

from .models import BlockchainRecord
from .services import (
    PendingTransactionError,
    RegistrationReceipt,
    SepoliaBlockchainAdapter,
    calculate_batch_hash,
    register_batch_commitment,
)

User = get_user_model()


class SepoliaReceiptPersistenceTests(TestCase):
    def create_batch(self):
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
        return batch

    def test_registration_persists_transaction_timestamp_and_receipt(self):
        batch = self.create_batch()
        timestamp = datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc)

        class SepoliaAdapterStub:
            def register_batch(self, reference, digest, on_submitted=None):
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

    def test_existing_registration_is_not_overwritten_or_resubmitted(self):
        batch = self.create_batch()
        original_digest = calculate_batch_hash(batch)
        timestamp = datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc)
        record = BlockchainRecord.objects.create(
            batch=batch,
            batch_hash=original_digest,
            status=BlockchainRecord.Status.SUBMITTED,
            transaction_hash="0x" + "b" * 64,
            block_number=321,
            chain_id=11155111,
            transaction_timestamp=timestamp,
        )
        batch.variety = "Changed variety"
        batch.save()

        with patch("blockchain_app.services.get_blockchain_adapter") as adapter_factory:
            result = register_batch_commitment(batch)

        adapter_factory.assert_not_called()
        result.refresh_from_db()
        self.assertEqual(result.pk, record.pk)
        self.assertEqual(result.batch_hash, original_digest)
        self.assertEqual(result.transaction_hash, "0x" + "b" * 64)
        self.assertEqual(result.block_number, 321)
        self.assertEqual(result.status, BlockchainRecord.Status.SUBMITTED)

    def test_failed_receipt_retains_its_transaction_reference(self):
        batch = self.create_batch()
        transaction_hash = "0x" + "c" * 64

        class FailedReceiptAdapter:
            def register_batch(self, reference, digest, on_submitted=None):
                if on_submitted is not None:
                    on_submitted(transaction_hash)
                return RegistrationReceipt(
                    transaction_hash=transaction_hash,
                    block_number=456,
                    chain_id=11155111,
                    transaction_timestamp=None,
                    succeeded=False,
                    error_message="The Sepolia transaction was reverted.",
                )

        with patch(
            "blockchain_app.services.get_blockchain_adapter",
            return_value=FailedReceiptAdapter(),
        ):
            record = register_batch_commitment(batch)

        record.refresh_from_db()
        self.assertEqual(record.status, BlockchainRecord.Status.FAILED)
        self.assertEqual(record.transaction_hash, transaction_hash)
        self.assertEqual(record.block_number, 456)
        self.assertEqual(record.error_message, "The Sepolia transaction was reverted.")

    def test_timeout_keeps_submitted_transaction_pending(self):
        batch = self.create_batch()
        transaction_hash = "0x" + "d" * 64

        class PendingAdapter:
            def register_batch(self, reference, digest, on_submitted=None):
                on_submitted(transaction_hash)
                raise PendingTransactionError(transaction_hash)

        with patch(
            "blockchain_app.services.get_blockchain_adapter",
            return_value=PendingAdapter(),
        ):
            record = register_batch_commitment(batch)

        record.refresh_from_db()
        self.assertEqual(record.status, BlockchainRecord.Status.PENDING)
        self.assertEqual(record.transaction_hash, transaction_hash)
        self.assertEqual(record.chain_id, 11155111)
        self.assertIn("not confirmed yet", record.error_message)

    def test_sepolia_adapter_rejects_an_undeployed_contract(self):
        class FakeEth:
            chain_id = 11155111

            def get_code(self, address):
                return b""

        class FakeWeb3:
            HTTPProvider = staticmethod(lambda *args, **kwargs: object())

            def __init__(self, provider):
                self.eth = FakeEth()

            def is_connected(self):
                return True

            @staticmethod
            def to_checksum_address(address):
                return address

        environment = {
            "SEPOLIA_RPC_URL": "https://rpc.example.test",
            "SEPOLIA_CONTRACT_ADDRESS": "0x" + "1" * 40,
            "SEPOLIA_PRIVATE_KEY": "test-key",
        }
        with patch.dict("os.environ", environment):
            with patch("web3.Web3", FakeWeb3):
                with self.assertRaisesMessage(
                    ImproperlyConfigured,
                    "No contract is deployed at SEPOLIA_CONTRACT_ADDRESS.",
                ):
                    SepoliaBlockchainAdapter()
