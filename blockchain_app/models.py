from django.db import models


class BlockchainRecord(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUBMITTED = "submitted", "Submitted to Sepolia"
        MOCK = "mock", "Mock verification (local only)"
        FAILED = "failed", "Submission failed"

    batch = models.OneToOneField(
        "batches.HoneyBatch",
        on_delete=models.CASCADE,
        related_name="blockchain_record",
    )
    batch_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    transaction_hash = models.CharField(max_length=66, blank=True)
    block_number = models.PositiveBigIntegerField(null=True, blank=True)
    chain_id = models.PositiveIntegerField(null=True, blank=True)
    transaction_timestamp = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.batch.batch_id}: {self.get_status_display()}"
