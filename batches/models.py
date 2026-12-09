import hashlib
import json
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class HoneyBatch(models.Model):
    class Status(models.TextChoices):
        HARVESTED = "harvested", "Harvested"
        PROCESSING = "processing", "Processing"
        PACKAGED = "packaged", "Packaged"
        DISPATCHED = "dispatched", "Dispatched"
        RECEIVED = "received", "Received"
        AVAILABLE = "available", "Available for sale"

    batch_id = models.CharField(max_length=32, unique=True, editable=False)
    variety = models.CharField(max_length=100)
    beekeeper = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="honey_batches",
    )
    origin = models.CharField(max_length=200)
    harvest_date = models.DateField()
    quantity_kg = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0.01)])
    quality_details = models.TextField()
    moisture_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    public_origin = models.BooleanField(default=False)
    public_quantity = models.BooleanField(default=False)
    public_moisture = models.BooleanField(default=False)
    public_quality_details = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.HARVESTED)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=("status", "created_at"))]

    def save(self, *args, **kwargs):
        if not self.batch_id:
            self.batch_id = f"HC-{timezone.now():%Y%m%d}-{uuid.uuid4().hex[:12].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return self.batch_id


class BatchAssignment(models.Model):
    batch = models.ForeignKey(HoneyBatch, on_delete=models.CASCADE, related_name="assignments")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="batch_assignments",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="batch_assignments_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("batch", "user"), name="unique_batch_user_assignment")
        ]

    def __str__(self):
        return f"{self.batch.batch_id} assigned to {self.user}"


class TraceabilityEvent(models.Model):
    class EventType(models.TextChoices):
        HARVESTED = "harvested", "Harvested"
        PROCESSING = "processing", "Processing"
        QUALITY = "quality_inspection", "Quality inspection"
        PACKAGING = "packaging", "Packaging"
        DISPATCHED = "dispatched", "Dispatched"
        RECEIVED = "received", "Received"
        AVAILABLE = "available_for_sale", "Available for sale"
        CORRECTION = "correction", "Correction"

    batch = models.ForeignKey(HoneyBatch, on_delete=models.PROTECT, related_name="events")
    event_type = models.CharField(max_length=30, choices=EventType.choices)
    occurred_at = models.DateTimeField(default=timezone.now)
    location = models.CharField(max_length=200)
    responsible_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="traceability_events",
    )
    description = models.TextField()
    corrects = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        related_name="corrections",
        null=True,
        blank=True,
    )
    public_location = models.BooleanField(default=False)
    public_description = models.BooleanField(default=False)
    event_hash = models.CharField(max_length=64, default="", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("occurred_at", "created_at")
        indexes = [models.Index(fields=("batch", "occurred_at"))]

    def __str__(self):
        return f"{self.get_event_type_display()} — {self.batch.batch_id}"

    def calculate_hash(self):
        data = {
            "batch_id": self.batch.batch_id,
            "corrects_id": self.corrects_id,
            "created_at": self.created_at.isoformat(),
            "description": self.description,
            "event_id": self.pk,
            "event_type": self.event_type,
            "location": self.location,
            "occurred_at": self.occurred_at.isoformat(),
            "public_description": self.public_description,
            "public_location": self.public_location,
            "responsible_user_id": self.responsible_user_id,
        }
        canonical_data = json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical_data.encode("utf-8")).hexdigest()

    def verify_integrity(self):
        return bool(self.event_hash) and self.event_hash == self.calculate_hash()

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Traceability events are immutable; create a correction event instead."
            )
        if self.event_type == self.EventType.CORRECTION:
            if not self.corrects_id:
                raise ValidationError({"corrects": "Choose the event being corrected."})
            corrects_batch_id = (
                type(self).objects.filter(pk=self.corrects_id)
                .values_list("batch_id", flat=True)
                .first()
            )
            if corrects_batch_id != self.batch_id:
                raise ValidationError({"corrects": "The corrected event must belong to this batch."})
        elif self.corrects_id:
            raise ValidationError(
                {"corrects": "Only correction events can reference another event."}
            )
        creating = self._state.adding
        result = super().save(*args, **kwargs)
        if creating:
            self.event_hash = self.calculate_hash()
            super().save(update_fields=("event_hash",))
        return result

    def delete(self, *args, **kwargs):
        raise ValidationError("Traceability events cannot be deleted.")


class QRCodeRecord(models.Model):
    batch = models.OneToOneField(HoneyBatch, on_delete=models.CASCADE, related_name="qr_code")
    image = models.ImageField(upload_to="qr_codes/")
    verification_url = models.URLField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"QR code for {self.batch.batch_id}"




