from django.urls import path

from . import views

app_name = "alimentacion"

urlpatterns = [
    path("hoja/", views.hoja, name="hoja"),
    path("hoja/anotar/", views.anotar, name="anotar"),
    path("hoja/completar/", views.completar_toma, name="completar"),
    path("diario/", views.Diario.as_view(), name="diario"),
    path("individuo/<int:pk>/dieta/", views.nueva_dieta, name="nueva_dieta"),
    path("alimentos/", views.Alimentos.as_view(), name="alimentos"),
    path("alimentos/nuevo/", views.NuevoAlimento.as_view(), name="nuevo_alimento"),
]
