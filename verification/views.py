from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from accounts.models import BeekeeperProfile
from batches.models import HoneyBatch
from blockchain_app.services import verify_batch_commitment


def verify_batch(request, batch_id):
    batch = get_object_or_404(
        HoneyBatch.objects.select_related(
            "beekeeper",
            "beekeeper__beekeeper_profile",
            "blockchain_record",
        ).prefetch_related("events__batch", "events__responsible_user"),
        batch_id=batch_id,
    )
    try:
        profile = batch.beekeeper.beekeeper_profile
    except BeekeeperProfile.DoesNotExist:
        producer_name = ""
    else:
        producer_name = (
            batch.beekeeper.get_full_name()
            if profile.public_name_visible
            else ""
        )
    blockchain_status = verify_batch_commitment(batch)
    return render(
        request,
        "verification/result.html",
        {
            "batch": batch,
            "blockchain_status": blockchain_status,
            "producer_name": producer_name,
            "verification_timestamp": timezone.now(),
        },
    )
