from django import forms
from django.db import models
from django.utils.translation import gettext_lazy as _

from core.forms import EstiloTabler
from edicion.vistas import FormularioVersionado

from .models import Departamento, Division, Empresa, Equipo, Sede

CAMPOS_NODO = ["nombre", "codigo", "activo", "notas"]


class EmpresaForm(EstiloTabler, FormularioVersionado):
    class Meta:
        model = Empresa
        fields = ["nombre", "nombre_fiscal", "nif", "email", "telefono", "activa", "notas"]


class SedeForm(EstiloTabler, FormularioVersionado):
    class Meta:
        model = Sede
        fields = ["nombre", "codigo", "direccion", "localidad", "pais", "activo", "notas"]


class DivisionForm(EstiloTabler, FormularioVersionado):
    class Meta:
        model = Division
        fields = CAMPOS_NODO


class DepartamentoForm(EstiloTabler, FormularioVersionado):
    class Meta:
        model = Departamento
        fields = CAMPOS_NODO


class EquipoForm(EstiloTabler, FormularioVersionado):
    class Meta:
        model = Equipo
        fields = CAMPOS_NODO


# nivel -> (modelo, formulario, campo del padre, modelo del padre)
NIVELES = {
    "sede": (Sede, SedeForm, "empresa", Empresa),
    "division": (Division, DivisionForm, "sede", Sede),
    "departamento": (Departamento, DepartamentoForm, "division", Division),
    "equipo": (Equipo, EquipoForm, "departamento", Departamento),
}


class PersonalForm(EstiloTabler, FormularioVersionado):
    class Meta:
        from .models import Personal

        model = Personal
        fields = ["nombre", "apellidos", "puesto", "email", "telefono", "equipos", "usuario", "activo", "notas"]
        widgets = {"equipos": forms.SelectMultiple(attrs={"size": 6})}

    def __init__(self, *args, usuario=None, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        from cuentas import ambito
        from cuentas.models import Usuario

        from .models import Equipo

        self.empresa = empresa or getattr(self.instance, "empresa", None)
        self.fields["equipos"].queryset = ambito.nodos_permitidos(usuario, Equipo, self.empresa).select_related(
            "sede", "division", "departamento")
        self.fields["equipos"].label_from_instance = lambda e: e.ruta
        libres = Usuario.objects.filter(empresa=self.empresa, is_active=True).filter(
            models.Q(personal__isnull=True) | models.Q(personal=self.instance.pk or 0))
        self.fields["usuario"].queryset = libres
        self.fields["usuario"].required = False
        self.fields["usuario"].help_text = _("Opcional: si tiene acceso a la aplicación, se propone como "
                                             "entrenador al crear sesiones.")
