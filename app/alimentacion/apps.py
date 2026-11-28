from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class AlimentacionConfig(AppConfig):
    name = "alimentacion"
    verbose_name = _("Alimentación")
