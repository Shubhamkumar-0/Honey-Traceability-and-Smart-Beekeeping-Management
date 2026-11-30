import hashlib
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from web3.exceptions import Web3Exception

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
    transaction_timestamp: datetime


class MockBlockchainAdapter:
    """Local-only database-backed verification. It does not create transactions."""

    def register_batch(self, reference, digest):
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
        self.account = self.web3.eth.account.from_key(private_key)
        contract_address = self.web3.to_checksum_address(contract_address)
        self.contract = self.web3.eth.contract(address=contract_address, abi=CONTRACT_ABI)

    def register_batch(self, reference, digest):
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
        receipt = self.web3.eth.wait_for_transaction_receipt(tx_hash, timeout=180)
        if receipt.status != 1:
            raise RuntimeError("The Sepolia transaction was reverted.")
        block = self.web3.eth.get_block(receipt.blockNumber)
        return RegistrationReceipt(
            transaction_hash=tx_hash.hex(),
            block_number=receipt.blockNumber,
            chain_id=SEPOLIA_CHAIN_ID,
            transaction_timestamp=datetime.fromtimestamp(block.timestamp, tz=timezone.utc),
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


def register_batch_commitment(batch):
    digest = calculate_batch_hash(batch)
    record, _ = BlockchainRecord.objects.update_or_create(
        batch=batch,
        defaults={
            "batch_hash": digest,
            "status": BlockchainRecord.Status.PENDING,
            "transaction_hash": "",
            "block_number": None,
            "chain_id": None,
            "transaction_timestamp": None,
            "error_message": "",
        },
    )
    try:
        adapter = get_blockchain_adapter()
        receipt = adapter.register_batch(batch_reference(batch), digest)
        if isinstance(adapter, MockBlockchainAdapter):
            record.status = BlockchainRecord.Status.MOCK
        else:
            record.status = BlockchainRecord.Status.SUBMITTED
            record.transaction_hash = receipt.transaction_hash
            record.block_number = receipt.block_number
            record.chain_id = receipt.chain_id
            record.transaction_timestamp = receipt.transaction_timestamp
        record.save()
    except (
        ConnectionError,
        TimeoutError,
        OSError,
        RuntimeError,
        ImproperlyConfigured,
        ValueError,
        Web3Exception,
    ) as exc:
        logger.exception("Blockchain registration failed for batch %s", batch.batch_id)
        record.status = BlockchainRecord.Status.FAILED
        record.error_message = str(exc)[:2000]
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
    ):
        logger.exception("Blockchain verification failed for batch %s", batch.batch_id)
        return "Blockchain Unavailable"
    if result is None:
        return "Not Registered"
    if record.status == BlockchainRecord.Status.MOCK:
        return "Mock Verified (local only)" if result else "Mock Hash Mismatch (local only)"
    return "Verified" if result else "Hash Mismatch"
