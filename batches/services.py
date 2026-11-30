import io
import logging

import qrcode
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.db import transaction
from django.urls import reverse

from blockchain_app.services import register_batch_commitment

from .models import (
    BatchAssignment,
    HoneyBatch,
    QRCodeRecord,
    TraceabilityEvent,
)

logger = logging.getLogger(__name__)
User = get_user_model()

EVENT_STATUS = {
    TraceabilityEvent.EventType.HARVESTED: HoneyBatch.Status.HARVESTED,
    TraceabilityEvent.EventType.PROCESSING: HoneyBatch.Status.PROCESSING,
    TraceabilityEvent.EventType.PACKAGING: HoneyBatch.Status.PACKAGED,
    TraceabilityEvent.EventType.DISPATCHED: HoneyBatch.Status.DISPATCHED,
    TraceabilityEvent.EventType.RECEIVED: HoneyBatch.Status.RECEIVED,
    TraceabilityEvent.EventType.AVAILABLE: HoneyBatch.Status.AVAILABLE,
}
STATUS_ORDER = {
    status: index
    for index, status in enumerate(
        (
            HoneyBatch.Status.HARVESTED,
            HoneyBatch.Status.PROCESSING,
            HoneyBatch.Status.PACKAGED,
            HoneyBatch.Status.DISPATCHED,
            HoneyBatch.Status.RECEIVED,
            HoneyBatch.Status.AVAILABLE,
        )
    )
}


def build_verification_url(batch, request=None):
    path = reverse("verification:verify", kwargs={"batch_id": batch.batch_id})
    if request is not None:
        return request.build_absolute_uri(path)
    return f"{getattr(settings, 'PUBLIC_BASE_URL', 'http://localhost:8000').rstrip('/')}{path}"


def generate_qr_code(batch, request=None):
    url = build_verification_url(batch, request=request)
    image = qrcode.make(url)
    image_data = io.BytesIO()
    image.save(image_data, format="PNG")
    filename = f"{batch.batch_id}.png"
    qr_record, _ = QRCodeRecord.objects.get_or_create(
        batch=batch,
        defaults={"verification_url": url},
    )
    qr_record.verification_url = url
    qr_record.image.save(filename, ContentFile(image_data.getvalue()), save=True)
    return qr_record


@transaction.atomic
def create_honey_batch(*, beekeeper, cleaned_data, request=None):
    batch = HoneyBatch.objects.create(beekeeper=beekeeper, **cleaned_data)
    TraceabilityEvent.objects.create(
        batch=batch,
        event_type=TraceabilityEvent.EventType.HARVESTED,
        location=batch.origin,
        responsible_user=beekeeper,
        description="Honey batch registered by the beekeeper.",
    )
    transaction.on_commit(lambda: generate_qr_code(batch, request=request))
    transaction.on_commit(lambda: register_batch_commitment(batch))
    return batch


@transaction.atomic
def add_traceability_event(*, batch, user, cleaned_data):
    event = TraceabilityEvent.objects.create(
        batch=batch,
        responsible_user=user,
        **cleaned_data,
    )
    new_status = EVENT_STATUS.get(event.event_type)
    if new_status and STATUS_ORDER[new_status] > STATUS_ORDER[batch.status]:
        batch.status = new_status
        batch.save(update_fields=("status", "updated_at"))
    return event


def visible_batches(user):
    batches = HoneyBatch.objects.select_related("beekeeper").prefetch_related(
        "events__batch",
        "assignments__user",
    )
    if user.is_superuser or user.role == User.Role.ADMIN:
        return batches
    if user.role == User.Role.BEEKEEPER:
        return batches.filter(beekeeper=user)
    return batches.filter(assignments__user=user).distinct()


def can_manage_batch(user, batch):
    if user.is_superuser or user.role == User.Role.ADMIN:
        return True
    if user.role == User.Role.BEEKEEPER:
        return batch.beekeeper_id == user.pk
    return BatchAssignment.objects.filter(batch=batch, user=user).exists()


def assign_batch(*, batch, user, assigned_by):
    if user.role not in (User.Role.PROCESSOR, User.Role.DISTRIBUTOR):
        raise ValueError("Only processors and distributors can be assigned to batches.")
    assignment, _ = BatchAssignment.objects.get_or_create(
        batch=batch,
        user=user,
        defaults={"assigned_by": assigned_by},
    )
    return assignment
