from django.urls import path

from . import views

app_name = "batches"

urlpatterns = [
    path("", views.batch_list, name="list"),
    path("new/", views.batch_create, name="create"),
    path("<str:batch_id>/delete/", views.batch_delete, name="delete"),
    path(
        "<str:batch_id>/assignments/<int:assignment_id>/remove/",
        views.batch_unassign,
        name="unassign",
    ),
    path("<str:batch_id>/", views.batch_detail, name="detail"),
    path("<str:batch_id>/qr/", views.qr_download, name="qr_download"),
]
