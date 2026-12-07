"""Reglas del diario: quién puede ser entrenador y cómo se valida y guarda una sesión."""
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext as _

from core.html_seguro import limpiar
from organizacion.models import Personal

from .models import ParticipanteSesion, RolEntrenador, ValorComportamiento, numero


def entrenadores_posibles(individuo):
    """Personal activo del equipo del individuo (y de los equipos con los que se comparte)."""
    equipos = [individuo.equipo_id] + list(individuo.equipos_compartidos.values_list("pk", flat=True))
    return (Personal.objects.filter(activo=True, empresa_id=individuo.empresa_id, equipos__in=equipos)
            .distinct().order_by("nombre", "apellidos"))


def roles_posibles(empresa):
    return RolEntrenador.objects.para(empresa)


def leer_entrenadores(post):
    """[(personal_id, rol_id)] en el orden del formulario (entrenador_1, rol_1, ...)."""
    filas = []
    for clave in sorted((k for k in post if k.startswith("entrenador_")), key=lambda k: int(k.split("_")[1])
                        if k.split("_")[1].isdigit() else 0):
        valor = post.get(clave, "").strip()
        if not valor.isdigit():
            continue
        n = clave.split("_")[1]
        rol = post.get(f"rol_{n}", "").strip()
        filas.append((int(valor), int(rol) if rol.isdigit() else None))
    return filas


def leer_valores(post, comportamientos):
    """{comportamiento_id: Decimal|None} y errores {comportamiento_id: texto}."""
    valores, errores = {}, {}
    for c in comportamientos:
        bruto = (post.get(f"valor_{c.pk}") or "").strip().replace(",", ".")
        if bruto == "":
            valores[c.pk] = None
            continue
        try:
            v = Decimal(bruto)
        except InvalidOperation:
            errores[c.pk] = _("Número no válido.")
            continue
        if (c.minimo is not None and v < c.minimo) or (c.maximo is not None and v > c.maximo):
            errores[c.pk] = _("Debe estar entre %(min)s y %(max)s.") % {
                "min": "…" if c.minimo is None else numero(c.minimo),
                "max": "…" if c.maximo is None else numero(c.maximo)}
            continue
        valores[c.pk] = v
    return valores, errores


def validar_entrenadores(filas, config, posibles, roles):
    ids_posibles = {p.pk for p in posibles}
    ids_roles = {r.pk for r in roles}
    errores = []
    vistos = set()
    for personal_id, rol_id in filas:
        if personal_id not in ids_posibles:
            errores.append(_("Hay un entrenador que no pertenece al equipo del individuo."))
        if personal_id in vistos:
            errores.append(_("El mismo entrenador está repetido."))
        if rol_id is not None and rol_id not in ids_roles:
            errores.append(_("Rol de entrenador no válido."))
        vistos.add(personal_id)
    n = len(vistos)
    if n < config.entrenadores_min:
        errores.append(_("Indica al menos %(n)s entrenador(es).") % {"n": config.entrenadores_min})
    if n > config.entrenadores_max:
        errores.append(_("Como máximo puede haber %(n)s entrenador(es).") % {"n": config.entrenadores_max})
    return list(dict.fromkeys(errores))


@transaction.atomic
def guardar(sesion, version_leida, usuario, filas_entrenadores, valores):
    """Guarda la sesión (con control de versión) y sustituye entrenadores y valores."""
    sesion.comentario = limpiar(sesion.comentario)
    sesion.guardar_versionado(version_leida, usuario=usuario)
    sesion.participantes.all().delete()
    rol_defecto = RolEntrenador.objects.para(sesion.empresa_id).filter(por_defecto=True).first()
    ParticipanteSesion.objects.bulk_create([
        ParticipanteSesion(sesion=sesion, personal_id=p, rol_id=r or (rol_defecto.pk if rol_defecto else None),
                           orden=i)
        for i, (p, r) in enumerate(dict.fromkeys(filas_entrenadores), start=1)])
    sesion.valores.all().delete()
    ValorComportamiento.objects.bulk_create([ValorComportamiento(sesion=sesion, comportamiento_id=c, valor=v)
                                             for c, v in valores.items() if v is not None])
    return sesion


def personal_del_usuario(usuario):
    return getattr(usuario, "personal", None) if usuario.is_authenticated else None


def visibles_personal(usuario, empresa=None):
    """Personal que puede ver un usuario: el de los equipos de su ámbito."""
    from cuentas import ambito
    from organizacion.models import Equipo

    qs = Personal.objects.all()
    if usuario.es_admin_global:
        return qs.filter(empresa=empresa) if empresa is not None else qs
    qs = qs.filter(empresa_id=usuario.empresa_id)
    if ambito.ve_toda_la_empresa(usuario):
        return qs
    equipos = ambito.nodos_permitidos(usuario, Equipo, empresa).values("pk")
    return qs.filter(Q(equipos__in=equipos)).distinct()
