from django.urls import path

from . import views

app_name = "verification"

urlpatterns = [
    path("<str:batch_id>/", views.verify_batch, name="verify"),
]
