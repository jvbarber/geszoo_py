from django.apps import AppConfig


class OrganizacionConfig(AppConfig):
    name = "organizacion"
    verbose_name = "Organigrama"

    def ready(self):
        from edicion.recursos import registrar

        from .models import Departamento, Division, Empresa, Equipo, Sede

        registrar("empresa", Empresa, modulo="organizacion", campo_empresa="pk")
        registrar("sede", Sede, modulo="organizacion", campo_empresa="empresa_id")
        registrar("division", Division, modulo="organizacion", campo_empresa="empresa_id")
        registrar("departamento", Departamento, modulo="organizacion", campo_empresa="empresa_id")
        registrar("equipo", Equipo, modulo="organizacion", campo_empresa="empresa_id")
