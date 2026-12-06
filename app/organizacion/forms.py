from django import forms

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
