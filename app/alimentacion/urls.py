from django.urls import path

from core.vistas import visual_o_tabla

from . import analisis, diario_visual, views

app_name = "alimentacion"

urlpatterns = [
    path("analisis/", analisis.analisis, name="analisis"),
    path("hoja/", views.hoja, name="hoja"),
    path("hoja/anotar/", views.anotar, name="anotar"),
    path("hoja/completar/", views.completar_toma, name="completar"),
    path("diario/", visual_o_tabla(diario_visual.diario, views.Diario), name="diario"),
    path("individuo/<int:pk>/dieta/", views.nueva_dieta, name="nueva_dieta"),
    path("alimentos/", visual_o_tabla(analisis.alimentos, views.Alimentos), name="alimentos"),
    path("alimentos/nuevo/", views.NuevoAlimento.as_view(), name="nuevo_alimento"),
]
