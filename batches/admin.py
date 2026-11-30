from django.contrib import admin

from .models import BatchAssignment, HoneyBatch, QRCodeRecord, TraceabilityEvent


class TraceabilityEventInline(admin.TabularInline):
    model = TraceabilityEvent
    extra = 0
    readonly_fields = (
        "event_type",
        "occurred_at",
        "location",
        "responsible_user",
        "description",
        "corrects",
        "event_hash",
        "created_at",
    )
    can_delete = False


@admin.register(HoneyBatch)
class HoneyBatchAdmin(admin.ModelAdmin):
    list_display = ("batch_id", "variety", "beekeeper", "origin", "status", "created_at")
    list_filter = ("status", "variety", "created_at")
    search_fields = ("batch_id", "variety", "beekeeper__username", "origin")
    readonly_fields = ("batch_id", "created_at", "updated_at")
    inlines = (TraceabilityEventInline,)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BatchAssignment)
class BatchAssignmentAdmin(admin.ModelAdmin):
    list_display = ("batch", "user", "assigned_by", "created_at")
    list_filter = ("user__role",)
    search_fields = ("batch__batch_id", "user__username", "user__email")


@admin.register(QRCodeRecord)
class QRCodeRecordAdmin(admin.ModelAdmin):
    list_display = ("batch", "verification_url", "created_at")
    readonly_fields = ("batch", "image", "verification_url", "created_at")


@admin.register(TraceabilityEvent)
class TraceabilityEventAdmin(admin.ModelAdmin):
    list_display = ("batch", "event_type", "occurred_at", "location", "responsible_user")
    list_filter = ("event_type", "occurred_at")
    search_fields = ("batch__batch_id", "location", "responsible_user__username")
    readonly_fields = (
        "batch",
        "event_type",
        "occurred_at",
        "location",
        "responsible_user",
        "description",
        "corrects",
        "event_hash",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
