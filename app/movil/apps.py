from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class MovilConfig(AppConfig):
    name = "movil"
    verbose_name = _("Tabletas sin conexión")
