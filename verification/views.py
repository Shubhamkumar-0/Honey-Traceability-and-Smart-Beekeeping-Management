from django.shortcuts import get_object_or_404, render

from batches.models import HoneyBatch
from blockchain_app.services import verify_batch_commitment


def verify_batch(request, batch_id):
    batch = get_object_or_404(
        HoneyBatch.objects.select_related("beekeeper").prefetch_related("events"),
        batch_id=batch_id,
    )
    return render(
        request,
        "verification/result.html",
        {
            "batch": batch,
            "blockchain_status": verify_batch_commitment(batch),
        },
    )
