from django import forms
from django.contrib.auth.forms import UserCreationForm

from config.forms import apply_form_control_classes

from .models import BeekeeperProfile, User


class RegistrationForm(UserCreationForm):
    email = forms.EmailField()
    phone = forms.CharField(max_length=30, required=False)
    role = forms.ChoiceField(
        choices=tuple(
            (value, label)
            for value, label in User.Role.choices
            if value != User.Role.ADMIN
        ),
        initial=User.Role.BEEKEEPER,
    )
    location = forms.CharField(
        max_length=200,
        required=False,
        help_text="Required for beekeeper / producer accounts.",
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = (
            "username",
            "first_name",
            "last_name",
            "email",
            "phone",
            "role",
            "location",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        selected_role = (
            self.data.get(self.add_prefix("role"))
            if self.is_bound
            else self.fields["role"].initial
        )
        self.fields["location"].required = selected_role == User.Role.BEEKEEPER
        apply_form_control_classes(self)

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        user.phone = self.cleaned_data["phone"]
        user.role = self.cleaned_data["role"]
        if commit:
            user.save()
            if user.role == User.Role.BEEKEEPER:
                BeekeeperProfile.objects.create(
                    user=user,
                    location=self.cleaned_data["location"],
                )
        return user


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "phone")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if (
            self.instance.role == User.Role.BEEKEEPER
            and hasattr(self.instance, "beekeeper_profile")
        ):
            profile = self.instance.beekeeper_profile
            self.fields["public_name_visible"] = forms.BooleanField(
                required=False,
                label="Show my name on public batch pages",
                help_text="When enabled, your name is shown to anyone viewing your batches.",
                initial=profile.public_name_visible,
            )
        apply_form_control_classes(self)

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit and "public_name_visible" in self.cleaned_data:
            profile = user.beekeeper_profile
            profile.public_name_visible = self.cleaned_data["public_name_visible"]
            profile.save(update_fields=("public_name_visible",))
        return user
