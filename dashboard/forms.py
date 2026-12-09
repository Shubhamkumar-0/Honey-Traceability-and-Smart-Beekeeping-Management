from django import forms

from batches.models import HoneyBatch
from config.forms import apply_form_control_classes


class BatchFilterForm(forms.Form):
    batch = forms.ModelChoiceField(
        queryset=HoneyBatch.objects.none(),
        required=False,
        label="Product / batch",
        empty_label="All batches",
    )

    def __init__(self, *args, batches, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["batch"].queryset = batches.order_by("batch_id")
        self.fields["batch"].label_from_instance = (
            lambda batch: f"{batch.batch_id} — {batch.variety}"
        )
        apply_form_control_classes(self)
