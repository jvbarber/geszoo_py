"""Gestión de la API (superadministrador). Se monta en /seguridad/api/."""
from django.urls import path

from . import gestion

app_name = "api"

urlpatterns = [
    path("", gestion.panel, name="panel"),
    path("interruptor/", gestion.interruptor, name="interruptor"),
    path("tokens/nuevo/", gestion.token_nuevo, name="token_nuevo"),
    path("tokens/<int:pk>/revocar/", gestion.token_revocar, name="token_revocar"),
    path("llamadas/", gestion.Llamadas.as_view(), name="llamadas"),
    path("documentacion/", gestion.documentacion, name="documentacion"),
    path("openapi.json", gestion.contrato_json, name="contrato"),
]
