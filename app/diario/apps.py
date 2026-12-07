from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class DiarioConfig(AppConfig):
    name = "diario"
    verbose_name = _("Diario de entrenos y actividades")

    def ready(self):
        from edicion.recursos import registrar

        from .models import SesionDiario

        registrar("sesiondiario", SesionDiario, modulo="diario", compartidos="individuo__equipos_compartidos")
