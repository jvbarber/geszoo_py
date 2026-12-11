from django.apps import AppConfig


class SeguridadConfig(AppConfig):
    name = "seguridad"
    verbose_name = "Seguridad, sesiones y errores"

    def ready(self):
        from . import auditoria_modelos, senales  # noqa: F401

        auditoria_modelos.conectar()
