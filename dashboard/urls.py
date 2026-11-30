from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.home, name="home"),
    path("activity/", views.activity, name="activity"),
    path("qr-codes/", views.qr_codes, name="qr_codes"),
    path("blockchain/", views.blockchain_records, name="blockchain_records"),
]
