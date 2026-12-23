from django.urls import path

from . import views

app_name = "logbook"

urlpatterns = [
    path("events/<int:pk>/attended/", views.attended, name="attended"),
    path("me/log/", views.mine, name="mine"),
    path("me/log/export.csv", views.export_csv, name="export_csv"),
    path("me/log/add/", views.add, name="add"),
    path("me/log/import/", views.import_view, name="import"),
    path("me/log/delete-all/", views.delete_all, name="delete_all"),
    path("me/log/<int:year>/", views.my_year, name="my_year"),
    path("me/log/entries/<int:pk>/", views.edit, name="edit"),
    path("me/log/entries/<int:pk>/delete/", views.delete, name="delete"),
    path("people/<int:pk>/", views.public, name="public"),
    path("people/<int:pk>/<int:year>/", views.public_year, name="public_year"),
]
