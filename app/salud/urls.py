from django.urls import path

from . import views

app_name = "salud"

urlpatterns = [
    path("pautas/", views.PautasActivas.as_view(), name="pautas"),
    path("pesos/", views.ListaPesos.as_view(), name="pesos"),
    path("individuo/<int:pk>/peso/", views.NuevoPeso.as_view(), name="nuevo_peso"),
    path("individuo/<int:pk>/umbral/", views.NuevoUmbral.as_view(), name="nuevo_umbral"),
    path("individuo/<int:pk>/registro/", views.NuevoRegistro.as_view(), name="nuevo_registro"),
    path("individuo/<int:pk>/lesion/", views.NuevaLesion.as_view(), name="nueva_lesion"),
    path("individuo/<int:pk>/ficha-medica/", views.EditarFichaMedica.as_view(), name="ficha_medica"),
    path("individuo/<int:pk>/pauta/<str:tipo>/", views.NuevaPauta.as_view(), name="nueva_pauta"),
    path("pauta/<int:pk>/editar/", views.EditarPauta.as_view(), name="editar_pauta"),
    path("pauta/<int:pk>/borrar/", views.borrar_pauta, name="borrar_pauta"),
    path("pauta/<int:pk>/<str:accion>/", views.accion_pauta, name="accion_pauta"),
    path("lesion/<int:pk>/", views.lesion, name="lesion"),
]
