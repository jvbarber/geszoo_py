from django.urls import path

from . import views

app_name = "movil"

urlpatterns = [
    path("", views.app, name="app"),
    path("sw.js", views.service_worker, name="sw"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("api/vincular/", views.api_vincular, name="api_vincular"),
    path("api/estado/", views.api_estado, name="api_estado"),
    path("api/datos/", views.api_datos, name="api_datos"),
    path("api/enviar/", views.api_enviar, name="api_enviar"),
    path("api/foto/", views.api_foto, name="api_foto"),
    path("tabletas/", views.tabletas, name="tabletas"),
    path("tabletas/nueva/", views.nueva_tableta, name="nueva_tableta"),
    path("tabletas/<int:pk>/", views.tableta, name="tableta"),
    path("tabletas/<int:pk>/codigo/", views.tableta_codigo, name="tableta_codigo"),
    path("tabletas/<int:pk>/revocar/", views.tableta_revocar, name="tableta_revocar"),
    path("pin/", views.pin, name="pin"),
]
