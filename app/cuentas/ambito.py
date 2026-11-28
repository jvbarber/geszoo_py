"""
Filtrado por empresa y por ámbito.

Regla: un usuario ve un registro si es de su empresa y el registro cuelga de alguno de
sus nodos de ámbito (su columna del nivel del ámbito coincide). Los administradores
(global o de empresa) y los usuarios con ámbito «empresa» ven toda su empresa.

Uso típico en una vista:
    qs = filtrar(Individuo.objects.all(), request.user, compartidos="equipos_compartidos")
"""
from django.core.exceptions import PermissionDenied
from django.db.models import Q

NIVELES = ("empresa", "sede", "division", "departamento", "equipo")


def ambitos(usuario):
    """[(nivel, id)] del usuario, cacheado en el objeto."""
    cache = getattr(usuario, "_ambitos_cache", None)
    if cache is None:
        cache = [(a.nivel, a.nodo_id) for a in usuario.ambitos.all()]
        usuario._ambitos_cache = cache
    return cache


def ve_toda_la_empresa(usuario):
    return usuario.es_admin_empresa or any(n == "empresa" for n, _ in ambitos(usuario))


def condicion(usuario, prefijo="", compartidos=None, empresa=None):
    """Q que limita al ámbito del usuario.

    prefijo: ruta hasta los campos de organigrama (p. ej. «individuo__» para registros
             que cuelgan de un individuo). Los campos deben llamarse empresa, sede,
             division, departamento y equipo (core.models.AsignadoOrganizacion).
    compartidos: nombre del M2M a Equipo con acceso adicional (p. ej. equipos compartidos
             de un individuo), relativo a prefijo.
    empresa: empresa activa (obligatoria para el administrador global).
    """
    if usuario.es_admin_global:
        return Q(**{f"{prefijo}empresa": empresa}) if empresa is not None else Q()
    q_empresa = Q(**{f"{prefijo}empresa_id": usuario.empresa_id})
    if ve_toda_la_empresa(usuario):
        return q_empresa
    q = Q(pk__in=[])
    for nivel, nodo_id in ambitos(usuario):
        q |= Q(**{f"{prefijo}{nivel}_id": nodo_id})
    if compartidos:
        # Un equipo que comparte un individuo da acceso a él aunque no sea el principal.
        q |= Q(**{f"{prefijo}{compartidos}__in": _equipos_en_ambito(usuario)})
    return q_empresa & q


def _equipos_en_ambito(usuario):
    from organizacion.models import Equipo

    q = Q(pk__in=[])
    for nivel, nodo_id in ambitos(usuario):
        q |= Q(pk=nodo_id) if nivel == "equipo" else Q(**{f"{nivel}_id": nodo_id})
    return Equipo.objects.filter(q, empresa_id=usuario.empresa_id).values("pk")


def filtrar(queryset, usuario, prefijo="", compartidos=None, empresa=None):
    qs = queryset.filter(condicion(usuario, prefijo, compartidos, empresa))
    return qs.distinct() if compartidos else qs


def nodos_permitidos(usuario, modelo, empresa=None):
    """Nodos de un nivel (Sede, Division, Departamento o Equipo) en los que el usuario
    puede colocar registros nuevos: los de su ámbito y los que cuelgan de ellos."""
    nivel_modelo = modelo.NIVEL
    qs = modelo.objects.filter(activo=True)
    if usuario.es_admin_global:
        return qs.filter(empresa=empresa) if empresa is not None else qs
    qs = qs.filter(empresa_id=usuario.empresa_id)
    if ve_toda_la_empresa(usuario):
        return qs
    profundidad = NIVELES.index(nivel_modelo)
    q = Q(pk__in=[])
    for nivel, nodo_id in ambitos(usuario):
        if NIVELES.index(nivel) <= profundidad:
            q |= Q(pk=nodo_id) if nivel == nivel_modelo else Q(**{f"{nivel}_id": nodo_id})
    return qs.filter(q)


def exigir(usuario, codigo):
    if not usuario.tiene(codigo):
        raise PermissionDenied(codigo)
