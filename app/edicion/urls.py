from django.urls import path

from . import views

app_name = "edicion"

urlpatterns = [
    path("bloqueos/", views.activos, name="activos"),
    path("bloqueos/<str:recurso>/<int:pk>/liberar/", views.forzar_liberacion, name="forzar"),
]
