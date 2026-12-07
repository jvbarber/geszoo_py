from django.urls import path

from . import views

app_name = "individuos"

urlpatterns = [
    path("", views.Lista.as_view(), name="lista"),
    path("nuevo/", views.Nuevo.as_view(), name="nuevo"),
    path("<int:pk>/", views.ficha, name="ficha"),
    path("<int:pk>/editar/", views.Editar.as_view(), name="editar"),
    path("<int:pk>/foto/", views.foto, name="foto"),
    path("<int:pk>/observacion/", views.NuevaObservacion.as_view(), name="nueva_observacion"),
    path("fotos/<int:pk>/", views.foto_registro, name="foto_registro"),
    path("<int:pk>/graficos.json", views.graficos, name="graficos"),
    path("<int:pk>/identificaciones/", views.nueva_identificacion, name="nueva_identificacion"),
    path("<int:pk>/identificaciones/<int:id_pk>/borrar/", views.borrar_identificacion, name="borrar_identificacion"),
]
