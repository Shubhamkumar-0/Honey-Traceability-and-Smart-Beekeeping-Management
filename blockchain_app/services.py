import hashlib
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from web3.exceptions import TimeExhausted, Web3Exception

from .models import BlockchainRecord

logger = logging.getLogger(__name__)
SEPOLIA_CHAIN_ID = 11155111
CONTRACT_ABI = [
    {
        "inputs": [
            {"internalType": "bytes32", "name": "batchReference", "type": "bytes32"},
            {"internalType": "bytes32", "name": "batchHash", "type": "bytes32"},
        ],
        "name": "registerBatch",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function",
    },
    {
        "inputs": [{"internalType": "bytes32", "name": "batchReference", "type": "bytes32"}],
        "name": "getBatchHash",
        "outputs": [{"internalType": "bytes32", "name": "", "type": "bytes32"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [{"internalType": "bytes32", "name": "batchReference", "type": "bytes32"}],
        "name": "getBatchTimestamp",
        "outputs": [{"internalType": "uint256", "name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
]


def canonical_batch_data(batch):
    data = {
        "batch_id": batch.batch_id,
        "harvest_date": batch.harvest_date.isoformat()
        if hasattr(batch.harvest_date, "isoformat")
        else str(batch.harvest_date),
        "moisture_percentage": (
            format(Decimal(str(batch.moisture_percentage)), ".2f")
            if batch.moisture_percentage is not None
            else None
        ),
        "origin": batch.origin,
        "quantity_kg": format(Decimal(str(batch.quantity_kg)), ".2f"),
        "quality_details": batch.quality_details,
        "variety": batch.variety,
    }
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def calculate_batch_hash(batch):
    return hashlib.sha256(canonical_batch_data(batch).encode("utf-8")).hexdigest()


def batch_reference(batch):
    return hashlib.sha256(batch.batch_id.encode("utf-8")).digest()


@dataclass(frozen=True)
class RegistrationReceipt:
    transaction_hash: str
    block_number: int
    chain_id: int
    transaction_timestamp: Optional[datetime]
    succeeded: bool = True
    error_message: str = ""


class PendingTransactionError(TimeoutError):
    def __init__(self, transaction_hash):
        self.transaction_hash = transaction_hash
        super().__init__("The Sepolia transaction was submitted but is not confirmed yet.")


class MockBlockchainAdapter:
    """Local-only database-backed verification. It does not create transactions."""

    def register_batch(self, reference, digest, on_submitted=None):
        return None

    def verify_batch(self, reference, digest, record):
        return record.status == BlockchainRecord.Status.MOCK and record.batch_hash == digest


class SepoliaBlockchainAdapter:
    def __init__(self):
        from web3 import Web3

        rpc_url = os.getenv("SEPOLIA_RPC_URL", "")
        contract_address = os.getenv("SEPOLIA_CONTRACT_ADDRESS", "")
        private_key = os.getenv("SEPOLIA_PRIVATE_KEY", "")
        if not rpc_url or not contract_address or not private_key:
            raise ImproperlyConfigured(
                "SEPOLIA_RPC_URL, SEPOLIA_CONTRACT_ADDRESS, and SEPOLIA_PRIVATE_KEY are required."
            )
        self.web3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 20}))
        if not self.web3.is_connected():
            raise ConnectionError("Could not connect to the configured Sepolia RPC endpoint.")
        if self.web3.eth.chain_id != SEPOLIA_CHAIN_ID:
            raise ImproperlyConfigured("The configured RPC endpoint is not connected to Sepolia.")
        contract_address = self.web3.to_checksum_address(contract_address)
        if not self.web3.eth.get_code(contract_address):
            raise ImproperlyConfigured(
                "No contract is deployed at SEPOLIA_CONTRACT_ADDRESS."
            )
        self.account = self.web3.eth.account.from_key(private_key)
        self.contract = self.web3.eth.contract(address=contract_address, abi=CONTRACT_ABI)

    def register_batch(self, reference, digest, on_submitted=None):
        nonce = self.web3.eth.get_transaction_count(self.account.address)
        function = self.contract.functions.registerBatch(reference, bytes.fromhex(digest))
        transaction = function.build_transaction(
            {
                "from": self.account.address,
                "nonce": nonce,
                "chainId": SEPOLIA_CHAIN_ID,
                "gas": function.estimate_gas({"from": self.account.address}) + 10000,
                "gasPrice": self.web3.eth.gas_price,
            }
        )
        signed = self.account.sign_transaction(transaction)
        tx_hash = self.web3.eth.send_raw_transaction(signed.raw_transaction)
        transaction_hash = self.web3.to_hex(tx_hash)
        if on_submitted is not None:
            on_submitted(transaction_hash)
        try:
            receipt = self.web3.eth.wait_for_transaction_receipt(tx_hash, timeout=180)
        except TimeExhausted as exc:
            raise PendingTransactionError(transaction_hash) from exc
        timestamp_error = ""
        try:
            block = self.web3.eth.get_block(receipt.blockNumber)
            transaction_timestamp = datetime.fromtimestamp(
                block.timestamp,
                tz=timezone.utc,
            )
        except (OSError, TimeoutError, Web3Exception):
            transaction_timestamp = None
            timestamp_error = (
                "The transaction was mined, but its block timestamp could not be retrieved."
            )
        return RegistrationReceipt(
            transaction_hash=transaction_hash,
            block_number=receipt.blockNumber,
            chain_id=SEPOLIA_CHAIN_ID,
            transaction_timestamp=transaction_timestamp,
            succeeded=receipt.status == 1,
            error_message=(
                "The Sepolia transaction was reverted."
                if receipt.status != 1
                else timestamp_error
            ),
        )

    def verify_batch(self, reference, digest, record):
        stored_hash = self.contract.functions.getBatchHash(reference).call()
        if stored_hash == bytes(32):
            return None
        return stored_hash.hex() == digest


def get_blockchain_adapter():
    adapter_name = getattr(
        settings,
        "BLOCKCHAIN_ADAPTER",
        "mock" if settings.DEBUG else "sepolia",
    )
    if adapter_name == "mock":
        return MockBlockchainAdapter()
    if adapter_name == "sepolia":
        return SepoliaBlockchainAdapter()
    raise ImproperlyConfigured("BLOCKCHAIN_ADAPTER must be 'mock' or 'sepolia'.")


def _safe_blockchain_error(error):
    message = str(error)
    for secret in (os.getenv("SEPOLIA_RPC_URL"), os.getenv("SEPOLIA_PRIVATE_KEY")):
        if secret:
            message = message.replace(secret, "[redacted]")
    return f"{type(error).__name__}: {message}"[:2000]


def register_batch_commitment(batch):
    digest = calculate_batch_hash(batch)
    record, created = BlockchainRecord.objects.get_or_create(
        batch=batch,
        defaults={"batch_hash": digest, "status": BlockchainRecord.Status.PENDING},
    )
    if not created and (
        record.status
        in (
            BlockchainRecord.Status.SUBMITTED,
            BlockchainRecord.Status.MOCK,
            BlockchainRecord.Status.PENDING,
        )
        or record.transaction_hash
    ):
        if record.batch_hash != digest:
            logger.warning(
                "Batch %s changed after its blockchain registration; preserving the original record.",
                batch.batch_id,
            )
        return record

    record.batch_hash = digest
    record.status = BlockchainRecord.Status.PENDING
    record.transaction_hash = ""
    record.block_number = None
    record.chain_id = None
    record.transaction_timestamp = None
    record.error_message = ""
    record.save()

    def mark_transaction_submitted(transaction_hash):
        record.transaction_hash = transaction_hash
        record.chain_id = SEPOLIA_CHAIN_ID
        record.save(update_fields=("transaction_hash", "chain_id", "updated_at"))

    try:
        adapter = get_blockchain_adapter()
        receipt = adapter.register_batch(
            batch_reference(batch),
            digest,
            on_submitted=mark_transaction_submitted,
        )
        if isinstance(adapter, MockBlockchainAdapter):
            record.status = BlockchainRecord.Status.MOCK
        else:
            record.transaction_hash = receipt.transaction_hash
            record.block_number = receipt.block_number
            record.chain_id = receipt.chain_id
            record.transaction_timestamp = receipt.transaction_timestamp
            record.status = (
                BlockchainRecord.Status.SUBMITTED
                if receipt.succeeded
                else BlockchainRecord.Status.FAILED
            )
            record.error_message = receipt.error_message
        record.save()
    except PendingTransactionError as exc:
        logger.warning(
            "Blockchain registration remains pending for batch %s.",
            batch.batch_id,
        )
        record.status = BlockchainRecord.Status.PENDING
        record.error_message = _safe_blockchain_error(exc)
        record.save(update_fields=("status", "error_message", "updated_at"))
    except (
        ConnectionError,
        TimeoutError,
        OSError,
        RuntimeError,
        ImproperlyConfigured,
        ValueError,
        Web3Exception,
    ) as exc:
        error_message = _safe_blockchain_error(exc)
        logger.error(
            "Blockchain registration failed for batch %s (%s).",
            batch.batch_id,
            type(exc).__name__,
        )
        record.status = BlockchainRecord.Status.FAILED
        record.error_message = error_message
        record.save(update_fields=("status", "error_message", "updated_at"))
    return record


def verify_batch_commitment(batch):
    try:
        record = batch.blockchain_record
    except BlockchainRecord.DoesNotExist:
        return "Not Registered"
    if record.status == BlockchainRecord.Status.PENDING:
        return "Pending"
    if record.status == BlockchainRecord.Status.FAILED:
        return "Blockchain Unavailable"
    digest = calculate_batch_hash(batch)
    try:
        adapter = get_blockchain_adapter()
        result = adapter.verify_batch(batch_reference(batch), digest, record)
    except (
        ConnectionError,
        TimeoutError,
        OSError,
        RuntimeError,
        ImproperlyConfigured,
        ValueError,
        Web3Exception,
    ) as exc:
        logger.error(
            "Blockchain verification failed for batch %s (%s).",
            batch.batch_id,
            type(exc).__name__,
        )
        return "Blockchain Unavailable"
    if result is None:
        return "Not Registered"
    if record.status == BlockchainRecord.Status.MOCK:
        return "Mock Verified (local only)" if result else "Mock Hash Mismatch (local only)"
    return "Verified" if result else "Hash Mismatch"
