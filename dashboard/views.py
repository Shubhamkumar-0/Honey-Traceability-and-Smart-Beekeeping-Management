import json

from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.db.models import Count
from django.shortcuts import render
from django.urls import reverse

from batches.models import HoneyBatch, QRCodeRecord, TraceabilityEvent
from batches.services import visible_batches
from blockchain_app.models import BlockchainRecord

from .forms import BatchFilterForm

User = get_user_model()


def _filtered_batch_events(request, batches):
    batch_filter_form = BatchFilterForm(
        request.GET if "batch" in request.GET else None,
        batches=batches,
    )
    events = TraceabilityEvent.objects.filter(batch__in=batches).select_related(
        "batch",
        "responsible_user",
    )
    selected_batch = None
    if batch_filter_form.is_bound:
        if batch_filter_form.is_valid():
            selected_batch = batch_filter_form.cleaned_data["batch"]
            if selected_batch:
                events = events.filter(batch=selected_batch)
        else:
            events = events.none()
    return events, batch_filter_form, selected_batch


def _workflow_stages(role, batches):
    if role == User.Role.PROCESSOR:
        title = "Processing work queue"
        description = "Move assigned honey batches through processing, quality checks, and packaging."
        stage_definitions = (
            (
                "Awaiting processing",
                (HoneyBatch.Status.HARVESTED,),
                "Start processing and record the update.",
                "Record processing",
                True,
            ),
            (
                "In processing",
                (HoneyBatch.Status.PROCESSING,),
                "Record a quality inspection or packaging update.",
                "Update processing",
                True,
            ),
            (
                "Ready for handoff",
                (HoneyBatch.Status.PACKAGED,),
                "Processing is complete; the batch is ready for distribution.",
                "View packaged batch",
                False,
            ),
        )
    elif role == User.Role.DISTRIBUTOR:
        title = "Distribution work queue"
        description = "Track assigned batches from processor handoff through sale availability."
        stage_definitions = (
            (
                "Waiting for processor",
                (HoneyBatch.Status.HARVESTED, HoneyBatch.Status.PROCESSING),
                "Wait for processing and packaging before dispatch.",
                "View batch",
                False,
            ),
            (
                "Ready to dispatch",
                (HoneyBatch.Status.PACKAGED,),
                "Record dispatch when the shipment leaves the facility.",
                "Record dispatch",
                True,
            ),
            (
                "In transit",
                (HoneyBatch.Status.DISPATCHED,),
                "Record receipt when the shipment arrives.",
                "Record receipt",
                True,
            ),
            (
                "Received",
                (HoneyBatch.Status.RECEIVED,),
                "Confirm when the batch is available for sale.",
                "Mark available for sale",
                True,
            ),
            (
                "Available for sale",
                (HoneyBatch.Status.AVAILABLE,),
                "This batch has completed the distribution workflow.",
                "Review batch",
                False,
            ),
        )
    else:
        return "", "", []

    stages = []
    for label, statuses, description, action_label, can_update in stage_definitions:
        stage_batches = batches.filter(status__in=statuses).order_by("created_at")
        stages.append(
            {
                "label": label,
                "description": description,
                "action_label": action_label,
                "can_update": can_update,
                "count": stage_batches.count(),
                "batches": stage_batches[:5],
            }
        )
    return title, description, stages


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

    events, batch_filter_form, selected_batch = _filtered_batch_events(
        request,
        batches,
    )
    status_counts = list(
        batches.values("status").annotate(total=Count("id")).order_by("status")
    )
    status_total = sum(item["total"] for item in status_counts)
    status_breakdown = [
        {
            "label": item["status"].replace("_", " ").title(),
            "count": item["total"],
            "percentage": round(item["total"] * 100 / status_total)
            if status_total
            else 0,
        }
        for item in status_counts
    ]
    recent_events = events.order_by("-occurred_at")[:8]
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
        "batch_filter_form": batch_filter_form,
        "selected_batch": selected_batch,
        "status_labels": json.dumps([item["status"].replace("_", " ").title() for item in status_counts]),
        "status_values": json.dumps([item["total"] for item in status_counts]),
        "status_breakdown": status_breakdown,
        "recent_batches": batches.order_by("-created_at")[:6],
        "blockchain_status_counts": blockchain_status_counts,
        "recent_blockchain_records": BlockchainRecord.objects.filter(
            batch__in=batches
        ).select_related("batch").order_by("-updated_at")[:6],
    }
    (
        context["workflow_title"],
        context["workflow_description"],
        context["workflow_stages"],
    ) = _workflow_stages(request.user.role, batches)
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
    events, batch_filter_form, selected_batch = _filtered_batch_events(
        request,
        visible_batches(request.user),
    )
    return render(
        request,
        "dashboard/activity.html",
        {
            "events": events.order_by("-occurred_at")[:100],
            "batch_filter_form": batch_filter_form,
            "selected_batch": selected_batch,
        },
    )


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
