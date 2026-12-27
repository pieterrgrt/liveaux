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
    path("me/log/bulk/", views.bulk, name="bulk"),
    path("me/log/all/", views.my_all, name="my_all"),
    path("me/log/<int:year>/", views.my_year, name="my_year"),
    path("me/log/entries/<int:pk>/", views.edit, name="edit"),
    path("me/log/entries/<int:pk>/delete/", views.delete, name="delete"),
    path("people/<int:pk>/", views.public, name="public"),
    path("people/<int:pk>/all/", views.public_all, name="public_all"),
    path("people/<int:pk>/<int:year>/", views.public_year, name="public_year"),
    path("people/<int:pk>/<int:year>/link.png", views.year_image, {"size": "link"}, name="year_image_link"),
    path("people/<int:pk>/<int:year>/story.png", views.year_image, {"size": "story"}, name="year_image_story"),
    path("people/<int:pk>/log-link.png", views.log_image, {"size": "link"}, name="log_image_link"),
    path("people/<int:pk>/log-story.png", views.log_image, {"size": "story"}, name="log_image_story"),
]
