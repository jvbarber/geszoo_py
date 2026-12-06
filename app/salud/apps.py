from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class SaludConfig(AppConfig):
    name = "salud"
    verbose_name = _("Salud")

    def ready(self):
        from edicion.recursos import registrar

        from .models import FichaMedica, Pauta

        registrar("pauta", Pauta, modulo="medicacion", prefijo="individuo__", compartidos="equipos_compartidos")
        registrar("fichamedica", FichaMedica, modulo="fichas_medicas", prefijo="individuo__",
                  compartidos="equipos_compartidos")
