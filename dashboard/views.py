import json

from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.db.models import Count
from django.shortcuts import render
from django.urls import reverse

from batches.models import QRCodeRecord, TraceabilityEvent
from batches.services import visible_batches
from blockchain_app.models import BlockchainRecord

User = get_user_model()


@login_required
def home(request):
    batches = visible_batches(request.user)
    if request.user.role == User.Role.ADMIN or request.user.is_superuser:
        workspace = {
            "title": "Administrator workspace",
            "description": "Review platform activity, manage accounts, and monitor batch records.",
            "action_label": "Open admin console",
            "action_url": reverse("admin:index"),
            "records_heading": "Platform batches",
            "records_description": "Recent records across the full supply chain.",
        }
    elif request.user.role == User.Role.BEEKEEPER:
        workspace = {
            "title": "Apiary workspace",
            "description": "Register harvests and track each batch through the supply chain.",
            "action_label": "Register a batch",
            "action_url": reverse("batches:create"),
            "records_heading": "Your harvests",
            "records_description": "Batches you registered and their latest status.",
        }
    elif request.user.role == User.Role.PROCESSOR:
        workspace = {
            "title": "Processing workspace",
            "description": "Review assigned batches and record processing, quality, or packaging updates.",
            "action_label": "View assigned batches",
            "action_url": reverse("batches:list"),
            "records_heading": "Assigned batches",
            "records_description": "Open a batch to record an update permitted for your role.",
        }
    else:
        workspace = {
            "title": "Distribution workspace",
            "description": "Track assigned batches through dispatch, receipt, and availability.",
            "action_label": "View assigned batches",
            "action_url": reverse("batches:list"),
            "records_heading": "Assigned batches",
            "records_description": "Open a batch to record an update permitted for your role.",
        }

    batch_ids = batches.values("pk")
    events = TraceabilityEvent.objects.filter(batch_id__in=batch_ids)
    status_counts = list(
        batches.values("status").annotate(total=Count("id")).order_by("status")
    )
    recent_events = events.select_related(
        "batch",
        "responsible_user",
    ).order_by("-occurred_at")[:8]
    blockchain_status_counts = {
        status: 0 for status, _ in BlockchainRecord.Status.choices
    }
    for item in BlockchainRecord.objects.filter(batch__in=batches).values("status").annotate(
        total=Count("id")
    ):
        blockchain_status_counts[item["status"]] = item["total"]
    context = {
        "workspace": workspace,
        "batch_count": batches.count(),
        "event_count": events.count(),
        "recent_events": recent_events,
        "status_labels": json.dumps([item["status"].replace("_", " ").title() for item in status_counts]),
        "status_values": json.dumps([item["total"] for item in status_counts]),
        "recent_batches": batches.order_by("-created_at")[:6],
        "blockchain_status_counts": blockchain_status_counts,
        "recent_blockchain_records": BlockchainRecord.objects.filter(
            batch__in=batches
        ).select_related("batch").order_by("-updated_at")[:6],
    }
    if request.user.role == User.Role.ADMIN or request.user.is_superuser:
        context["admin_metrics"] = {
            "users": User.objects.count(),
            "beekeepers": User.objects.filter(role=User.Role.BEEKEEPER).count(),
            "processors": User.objects.filter(role=User.Role.PROCESSOR).count(),
            "distributors": User.objects.filter(role=User.Role.DISTRIBUTOR).count(),
            "all_batches": batches.count(),
        }
    return render(request, "dashboard/home.html", context)


@login_required
def activity(request):
    events = (
        TraceabilityEvent.objects.filter(batch__in=visible_batches(request.user))
        .select_related("batch", "responsible_user")
        .order_by("-occurred_at")[:100]
    )
    return render(request, "dashboard/activity.html", {"events": events})


@login_required
def qr_codes(request):
    records = (
        QRCodeRecord.objects.filter(batch__in=visible_batches(request.user))
        .select_related("batch")
        .order_by("-created_at")
    )
    return render(request, "dashboard/qr_codes.html", {"qr_codes": records})


@login_required
def blockchain_records(request):
    records = (
        BlockchainRecord.objects.filter(batch__in=visible_batches(request.user))
        .select_related("batch", "batch__beekeeper")
        .order_by("-updated_at")
    )
    return render(
        request,
        "dashboard/blockchain_records.html",
        {"blockchain_records": records},
    )
