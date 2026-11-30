from django.conf import settings
from django.core.mail import send_mail
from django.shortcuts import redirect, render

from .forms import ContactForm


def home(request):
    return render(request, "publicsite/home.html")


def about(request):
    return render(request, "publicsite/about.html")


def how_it_works(request):
    return render(request, "publicsite/how_it_works.html")


def contact(request):
    form = ContactForm(
        request.POST if request.method == "POST" else None
    )
    if request.method == "POST" and form.is_valid():
        send_mail(
            subject=f"Honey Chain contact: {form.cleaned_data['subject']}",
            message=(
                f"From: {form.cleaned_data['name']} "
                f"<{form.cleaned_data['email']}>\n\n{form.cleaned_data['message']}"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[settings.CONTACT_EMAIL],
            fail_silently=False,
        )
        return redirect("publicsite:contact_sent")
    return render(request, "publicsite/contact.html", {"form": form})


def contact_sent(request):
    return render(request, "publicsite/contact_sent.html")
