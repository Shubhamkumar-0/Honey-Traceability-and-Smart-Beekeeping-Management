from django.contrib import admin

from .models import BlockchainRecord


@admin.register(BlockchainRecord)
class BlockchainRecordAdmin(admin.ModelAdmin):
    list_display = ("batch", "status", "chain_id", "transaction_hash", "updated_at")
    list_filter = ("status", "chain_id")
    search_fields = ("batch__batch_id", "transaction_hash", "batch_hash")
    readonly_fields = (
        "batch",
        "batch_hash",
        "status",
        "transaction_hash",
        "block_number",
        "chain_id",
        "transaction_timestamp",
        "error_message",
        "created_at",
        "updated_at",
    )
