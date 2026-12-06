from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class InstalacionesConfig(AppConfig):
    name = "instalaciones"
    verbose_name = _("Instalaciones")

    def ready(self):
        from edicion.recursos import registrar

        from .models import Instalacion

        registrar("instalacion", Instalacion, modulo="ubicaciones", ascendente=True)
