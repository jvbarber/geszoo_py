from django.urls import path

from . import views

app_name = "almacenes"

urlpatterns = [
    path("", views.resumen, name="resumen"),
    path("movimientos/", views.Movimientos.as_view(), name="movimientos"),
    path("movimientos/nuevo/", views.Nuevo.as_view(), name="nuevo"),
]
