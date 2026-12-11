from django.urls import path

from core.vistas import visual_o_tabla

from . import historial_visual, views

app_name = "diario"

urlpatterns = [
    path("", views.dia, name="dia"),
    path("historial/", visual_o_tabla(historial_visual.historial, views.Historial), name="historial"),
    path("individuo/<int:individuo>/nueva/", views.sesion_nueva, name="nueva"),
    path("individuo/<int:individuo>/graficos.json", views.graficos, name="graficos"),
    path("sesion/<int:pk>/", views.sesion, name="sesion"),
    path("sesion/<int:pk>/editar/", views.sesion_editar, name="editar"),
    path("sesion/<int:pk>/borrar/", views.sesion_borrar, name="borrar"),
    path("configuracion/", views.configuracion, name="configuracion"),
    path("configuracion/<str:nivel>/<int:pk>/", views.configuracion_editar, name="configuracion_editar"),
    path("comportamientos/", views.Comportamientos.as_view(), name="comportamientos"),
    path("comportamientos/nuevo/", views.NuevoComportamiento.as_view(), name="nuevo_comportamiento"),
    path("comportamientos/<int:pk>/", views.comportamiento, name="comportamiento"),
    path("roles/", views.roles, name="roles"),
]
