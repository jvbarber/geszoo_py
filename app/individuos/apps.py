from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class IndividuosConfig(AppConfig):
    name = "individuos"
    verbose_name = _("Individuos")

    def ready(self):
        from edicion.recursos import registrar

        from .models import Individuo

        registrar("individuo", Individuo, modulo="individuos", compartidos="equipos_compartidos")
