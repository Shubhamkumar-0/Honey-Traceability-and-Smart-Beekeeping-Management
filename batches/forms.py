from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from accounts.models import User
from config.forms import apply_form_control_classes

from .models import HoneyBatch, TraceabilityEvent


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
        )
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


class TraceabilityEventForm(forms.ModelForm):
    class Meta:
        model = TraceabilityEvent
        fields = ("event_type", "occurred_at", "location", "description")
        widgets = {
            "occurred_at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M",
                attrs={"type": "datetime-local"},
            ),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["occurred_at"].input_formats = ["%Y-%m-%dT%H:%M"]
        self.fields["occurred_at"].required = False
        apply_form_control_classes(self)
        allowed_types = {
            User.Role.BEEKEEPER: {TraceabilityEvent.EventType.QUALITY},
            User.Role.PROCESSOR: {
                TraceabilityEvent.EventType.PROCESSING,
                TraceabilityEvent.EventType.QUALITY,
                TraceabilityEvent.EventType.PACKAGING,
            },
            User.Role.DISTRIBUTOR: {
                TraceabilityEvent.EventType.DISPATCHED,
                TraceabilityEvent.EventType.RECEIVED,
                TraceabilityEvent.EventType.AVAILABLE,
            },
            User.Role.ADMIN: set(TraceabilityEvent.EventType.values),
        }.get(user.role, set())
        self.fields["event_type"].choices = [
            (value, label)
            for value, label in TraceabilityEvent.EventType.choices
            if value in allowed_types
        ]

    def clean_occurred_at(self):
        return self.cleaned_data.get("occurred_at") or timezone.now()
