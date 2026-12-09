from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import User
from blockchain_app.services import verify_batch_commitment

from .forms import (
    BatchAssignmentForm,
    BatchDeleteConfirmationForm,
    HoneyBatchForm,
    TraceabilityEventForm,
)
from .models import BatchAssignment, HoneyBatch, TraceabilityEvent
from .services import (
    assign_batch,
    add_traceability_event,
    can_manage_batch,
    create_honey_batch,
    visible_batches,
)


@login_required
def batch_list(request):
    batches = visible_batches(request.user)
    return render(request, "batches/list.html", {"batches": batches})


@login_required
def batch_create(request):
    if request.user.role != User.Role.BEEKEEPER and not request.user.is_superuser:
        return HttpResponseForbidden("Only beekeepers can register honey batches.")
    form = HoneyBatchForm(
        request.POST if request.method == "POST" else None
    )
    if request.method == "POST" and form.is_valid():
        batch = create_honey_batch(
            beekeeper=request.user,
            cleaned_data=form.cleaned_data,
            request=request,
        )
        messages.success(
            request,
            f"Batch {batch.batch_id} was saved. Blockchain status: "
            f"{verify_batch_commitment(batch)}.",
        )
        return redirect("batches:detail", batch_id=batch.batch_id)
    return render(request, "batches/form.html", {"form": form, "title": "Register honey batch"})


@login_required
def batch_detail(request, batch_id):
    batch = get_object_or_404(visible_batches(request.user), batch_id=batch_id)
    event_form = TraceabilityEventForm(user=request.user, batch=batch)
    can_assign = (
        request.user.role == User.Role.BEEKEEPER
        and batch.beekeeper_id == request.user.pk
    )
    assignment_form = BatchAssignmentForm(batch=batch) if can_assign else None
    if request.method == "POST":
        if request.POST.get("action") == "assign_participant":
            if not can_assign:
                return HttpResponseForbidden(
                    "Only the beekeeper who owns this batch can assign participants."
                )
            assignment_form = BatchAssignmentForm(request.POST, batch=batch)
            if assignment_form.is_valid():
                participant = assignment_form.cleaned_data["user"]
                assign_batch(
                    batch=batch,
                    user=participant,
                    assigned_by=request.user,
                )
                messages.success(
                    request,
                    f"{participant} can now access this batch.",
                )
                return redirect("batches:detail", batch_id=batch.batch_id)
        else:
            if not can_manage_batch(request.user, batch):
                return HttpResponseForbidden("You are not assigned to this batch.")
            event_form = TraceabilityEventForm(
                request.POST,
                user=request.user,
                batch=batch,
            )
            if event_form.is_valid():
                add_traceability_event(
                    batch=batch,
                    user=request.user,
                    cleaned_data=event_form.cleaned_data,
                )
                messages.success(request, "Traceability event recorded.")
                detail_url = reverse("batches:detail", args=(batch.batch_id,))
                return redirect(f"{detail_url}#traceability-event")
    return render(
        request,
        "batches/detail.html",
        {
            "batch": batch,
            "event_form": event_form,
            "can_assign": can_assign,
            "assignment_form": assignment_form,
            "assignable_participants_exist": (
                assignment_form.fields["user"].queryset.exists()
                if assignment_form
                else False
            ),
            "assignments": (
                batch.assignments.select_related("user").order_by(
                    "user__role",
                    "user__username",
                )
                if can_assign
                else ()
            ),
            "can_manage": can_manage_batch(request.user, batch),
            "blockchain_status": verify_batch_commitment(batch),
        },
    )


@login_required
@require_POST
def batch_unassign(request, batch_id, assignment_id):
    if request.user.role != User.Role.BEEKEEPER:
        return HttpResponseForbidden("Only the beekeeper who owns this batch can remove participants.")
    batch = get_object_or_404(
        HoneyBatch,
        batch_id=batch_id,
        beekeeper=request.user,
    )
    assignment = get_object_or_404(
        BatchAssignment,
        pk=assignment_id,
        batch=batch,
    )
    participant = assignment.user
    assignment.delete()
    messages.success(request, f"{participant} no longer has access to this batch.")
    return redirect("batches:detail", batch_id=batch.batch_id)


@login_required
@require_http_methods(["GET", "POST"])
def batch_delete(request, batch_id):
    if request.user.role != User.Role.BEEKEEPER:
        return HttpResponseForbidden("Only beekeepers can delete their own batches.")
    batch = get_object_or_404(
        HoneyBatch,
        batch_id=batch_id,
        beekeeper=request.user,
    )
    form = BatchDeleteConfirmationForm(
        request.POST if request.method == "POST" else None,
        expected_batch_id=batch.batch_id,
    )
    if request.method == "POST" and form.is_valid():
        qr_code = getattr(batch, "qr_code", None)
        image_name = qr_code.image.name if qr_code else ""
        image_storage = qr_code.image.storage if qr_code else None
        with transaction.atomic():
            TraceabilityEvent.objects.filter(batch=batch).update(corrects=None)
            TraceabilityEvent.objects.filter(batch=batch).delete()
            batch.delete()
            if image_name and image_storage is not None:
                transaction.on_commit(
                    lambda: image_storage.delete(image_name)
                )
        messages.success(
            request,
            f"Batch {batch.batch_id} and its local history were deleted. "
            "Any blockchain transaction remains permanent.",
        )
        return redirect("batches:list")
    return render(
        request,
        "batches/delete_confirm.html",
        {"batch": batch, "form": form},
    )


@login_required
def qr_download(request, batch_id):
    batch = get_object_or_404(visible_batches(request.user), batch_id=batch_id)
    if not hasattr(batch, "qr_code"):
        messages.error(request, "The QR code is not available yet.")
        return redirect("batches:detail", batch_id=batch.batch_id)
    return FileResponse(
        batch.qr_code.image.open("rb"),
        as_attachment=True,
        filename=f"{batch.batch_id}-qr.png",
        content_type="image/png",
    )
