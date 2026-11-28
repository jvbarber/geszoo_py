from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class SaludConfig(AppConfig):
    name = "salud"
    verbose_name = _("Salud")
