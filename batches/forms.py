from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from accounts.models import User
from config.forms import apply_form_control_classes

from .models import BatchAssignment, HoneyBatch, TraceabilityEvent


class HoneyBatchForm(forms.ModelForm):
    class Meta:
        model = HoneyBatch
        fields = (
            "variety",
            "origin",
            "harvest_date",
            "quantity_kg",
            "quality_details",
            "moisture_percentage",
            "public_origin",
            "public_quantity",
            "public_moisture",
            "public_quality_details",
        )
        labels = {
            "public_origin": "Show origin on the public page",
            "public_quantity": "Show quantity on the public page",
            "public_moisture": "Show moisture on the public page",
            "public_quality_details": "Show quality notes on the public page",
        }
        help_texts = {
            "public_origin": "Only enable this if the entered location is suitable for public release.",
            "public_quantity": "Quantity may be commercially sensitive.",
            "public_moisture": "Displayed as beekeeper-entered, not independently certified.",
            "public_quality_details": "These free-text notes will be public and should not contain private information.",
        }
        widgets = {
            "harvest_date": forms.DateInput(attrs={"type": "date"}),
            "quality_details": forms.Textarea(attrs={"rows": 3}),
            "moisture_percentage": forms.NumberInput(attrs={"min": 0, "max": 100, "step": "0.01"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_form_control_classes(self)

    def clean_harvest_date(self):
        harvest_date = self.cleaned_data["harvest_date"]
        if harvest_date > timezone.localdate():
            raise ValidationError("Harvest date cannot be in the future.")
        return harvest_date


class BatchAssignmentForm(forms.ModelForm):
    class Meta:
        model = BatchAssignment
        fields = ("user",)
        labels = {"user": "Processor or distributor"}

    def __init__(self, *args, batch, **kwargs):
        super().__init__(*args, **kwargs)
        assigned_user_ids = batch.assignments.values_list("user_id", flat=True)
        self.fields["user"].queryset = (
            User.objects.filter(
                role__in=(User.Role.PROCESSOR, User.Role.DISTRIBUTOR),
                is_active=True,
            )
            .exclude(pk__in=assigned_user_ids)
            .order_by("role", "username")
        )
        self.fields["user"].empty_label = "Select a participant"
        self.fields["user"].label_from_instance = (
            lambda user: f"{user.get_full_name() or user.username} — {user.get_role_display()}"
        )
        apply_form_control_classes(self)


class BatchDeleteConfirmationForm(forms.Form):
    confirmation = forms.CharField(
        max_length=32,
        label="Type the batch ID to confirm",
    )

    def __init__(self, *args, expected_batch_id, **kwargs):
        super().__init__(*args, **kwargs)
        self.expected_batch_id = expected_batch_id
        apply_form_control_classes(self)

    def clean_confirmation(self):
        confirmation = self.cleaned_data["confirmation"]
        if confirmation != self.expected_batch_id:
            raise ValidationError("Enter the batch ID exactly as shown to confirm deletion.")
        return confirmation


class TraceabilityEventForm(forms.ModelForm):
    class Meta:
        model = TraceabilityEvent
        fields = (
            "event_type",
            "occurred_at",
            "location",
            "description",
            "corrects",
            "public_location",
            "public_description",
        )
        labels = {
            "public_location": "Show event location publicly",
            "public_description": "Show event description publicly",
        }
        help_texts = {
            "public_location": "Only enable this if the location is suitable for public release.",
            "public_description": "Public descriptions should not contain personal or confidential details.",
        }
        widgets = {
            "occurred_at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M",
                attrs={"type": "datetime-local"},
            ),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, user, batch, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["occurred_at"].input_formats = ["%Y-%m-%dT%H:%M"]
        self.fields["occurred_at"].required = False
        self.fields["corrects"].queryset = batch.events.all()
        self.fields["corrects"].label = "Event being corrected"
        self.fields["corrects"].help_text = "Select only when recording a correction."
        apply_form_control_classes(self)
        correction_type = {TraceabilityEvent.EventType.CORRECTION}
        if user.role == User.Role.BEEKEEPER:
            allowed_types = {TraceabilityEvent.EventType.QUALITY} | correction_type
        elif user.role == User.Role.PROCESSOR:
            if batch.status == HoneyBatch.Status.HARVESTED:
                allowed_types = {TraceabilityEvent.EventType.PROCESSING} | correction_type
                self.fields["event_type"].help_text = (
                    "Record Processing first. After processing, record Packaging to hand "
                    "the batch to distribution."
                )
            elif batch.status == HoneyBatch.Status.PROCESSING:
                allowed_types = {
                    TraceabilityEvent.EventType.QUALITY,
                    TraceabilityEvent.EventType.PACKAGING,
                } | correction_type
                self.fields["event_type"].help_text = (
                    "Record a quality inspection if needed, then record Packaging."
                )
            else:
                allowed_types = correction_type
        elif user.role == User.Role.DISTRIBUTOR:
            distributor_next_event = {
                HoneyBatch.Status.PACKAGED: TraceabilityEvent.EventType.DISPATCHED,
                HoneyBatch.Status.DISPATCHED: TraceabilityEvent.EventType.RECEIVED,
                HoneyBatch.Status.RECEIVED: TraceabilityEvent.EventType.AVAILABLE,
            }.get(batch.status)
            allowed_types = (
                {distributor_next_event} | correction_type
                if distributor_next_event
                else set()
            )
            self.fields["event_type"].help_text = {
                HoneyBatch.Status.PACKAGED: "Record dispatch when the shipment leaves.",
                HoneyBatch.Status.DISPATCHED: "Record receipt when the shipment arrives.",
                HoneyBatch.Status.RECEIVED: "Record when the batch is available for sale.",
            }.get(batch.status, "")
        elif user.role == User.Role.ADMIN or user.is_superuser:
            allowed_types = set(TraceabilityEvent.EventType.values)
        else:
            allowed_types = set()
        self.fields["event_type"].choices = [
            (value, label)
            for value, label in TraceabilityEvent.EventType.choices
            if value in allowed_types
        ]

    def clean(self):
        cleaned_data = super().clean()
        event_type = cleaned_data.get("event_type")
        corrects = cleaned_data.get("corrects")
        if event_type == TraceabilityEvent.EventType.CORRECTION and not corrects:
            self.add_error("corrects", "Choose the event being corrected.")
        elif event_type != TraceabilityEvent.EventType.CORRECTION and corrects:
            self.add_error("corrects", "Only correction events can reference another event.")
        return cleaned_data

    def clean_occurred_at(self):
        return self.cleaned_data.get("occurred_at") or timezone.now()
