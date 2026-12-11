"""API externa v1 (solo lectura). Se monta en /api/. APAGADA mientras no se activen las
dos llaves (ver api.models)."""
from django.urls import path

from . import vistas

app_name = "api_v1"

urlpatterns = [
    path("", vistas.raiz, name="raiz"),
    path("v1/", vistas.indice, name="indice"),
    path("v1/individuos/", vistas.individuos, name="individuos"),
    path("v1/individuos/<int:pk>/", vistas.individuo, name="individuo"),
    path("v1/individuos/<int:pk>/pesos/", vistas.pesos, name="pesos"),
    path("v1/alimentacion/consumo/", vistas.consumo, name="consumo"),
    path("v1/diario/sesiones/", vistas.sesiones, name="sesiones"),
    path("v1/controles/", vistas.controles, name="controles"),
]
