from django.forms import Select


def apply_form_control_classes(form):
    for field in form.fields.values():
        if getattr(field.widget, "input_type", None) == "checkbox":
            css_class = "form-check-input"
        else:
            css_class = "form-select" if isinstance(field.widget, Select) else "form-control"
        current = field.widget.attrs.get("class", "")
        field.widget.attrs["class"] = f"{current} {css_class}".strip()
