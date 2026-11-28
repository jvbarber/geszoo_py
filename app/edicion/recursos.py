"""
Registro de recursos bloqueables. Cada módulo registra sus modelos editables:

    registrar("individuo", Individuo, modulo="individuos", compartidos="equipos_compartidos")

- Ver el estado del bloqueo exige poder ver el registro (empresa + ámbito + «modulo.ver»).
- Tomar el bloqueo exige además «modulo.editar»: quien solo consulta no bloquea a nadie.
"""
from dataclasses import dataclass

from cuentas import ambito

_RECURSOS = {}


@dataclass(frozen=True)
class Recurso:
    nombre: str
    modelo: type
    modulo: str
    prefijo: str = ""            # ruta hasta los campos de organigrama
    compartidos: str | None = None
    # Modelos sin organigrama completo (sedes, roles, la propia empresa...): se filtran
    # solo por empresa con este campo («empresa_id», o «pk» para Empresa).
    campo_empresa: str | None = None
    ascendente: bool = False

    def queryset(self, usuario, empresa=None):
        qs = self.modelo.objects.all()
        if self.campo_empresa:
            if usuario.es_admin_global:
                return qs.filter(**{self.campo_empresa: empresa.pk}) if empresa is not None else qs
            return qs.filter(**{self.campo_empresa: usuario.empresa_id})
        return ambito.filtrar(qs, usuario, self.prefijo, self.compartidos, empresa, ascendente=self.ascendente)


def registrar(nombre, modelo, modulo, **opciones):
    _RECURSOS[nombre] = Recurso(nombre=nombre, modelo=modelo, modulo=modulo, **opciones)


def obtener(nombre):
    return _RECURSOS.get(nombre)


def nombres():
    return sorted(_RECURSOS)


def puede_ver(nombre, usuario, pk):
    recurso = _RECURSOS.get(nombre)
    if recurso is None or not usuario.is_authenticated or not usuario.puede(recurso.modulo, "ver"):
        return False
    try:
        return recurso.queryset(usuario).filter(pk=int(pk)).exists()
    except (TypeError, ValueError):
        return False


def puede_editar(nombre, usuario, pk):
    recurso = _RECURSOS.get(nombre)
    return bool(recurso and usuario.puede(recurso.modulo, "editar") and puede_ver(nombre, usuario, pk))
