"""Registro de accesos y bloqueo de cuentas por intentos fallidos."""
import logging

from django.conf import settings
from django.core.cache import caches
from django.utils import timezone
from django.utils.translation import gettext as _

log = logging.getLogger("geszoo.seguridad")


def anotar(request, tipo, email="", usuario=None, exito=False):
    from cuentas.auditoria import ip_cliente

    from .models import RegistroAcceso

    try:
        RegistroAcceso.objects.create(
            email=(email or getattr(usuario, "email", "") or "")[:254], usuario=usuario,
            empresa_id=getattr(usuario, "empresa_id", None), tipo=tipo, exito=exito,
            ip=ip_cliente(request) if request is not None else None,
            user_agent=(request.headers.get("User-Agent", "") if request is not None else "")[:300],
            sesion_id=(getattr(request, "sesion_id", "") or "")[:32] if request is not None else "")
    except Exception:
        log.exception("No se pudo anotar el acceso %s", tipo)


def bloqueo_activo(usuario):
    from .models import BloqueoCuenta

    if usuario is None:
        return None
    return BloqueoCuenta.objects.activos().filter(usuario=usuario).first()


def _clave(usuario):
    return f"fallos:cuenta:{usuario.pk}"


def fallo_cuenta(request, usuario):
    """Cuenta los fallos seguidos de una cuenta existente y la bloquea al llegar al tope."""
    from .models import BloqueoCuenta

    c = caches["seguridad"]
    ventana = settings.LOGIN_BLOQUEO_MINUTOS * 60
    c.add(_clave(usuario), 0, ventana)
    try:
        n = c.incr(_clave(usuario))
    except ValueError:
        n = 1
        c.set(_clave(usuario), 1, ventana)
    if n < settings.LOGIN_MAX_FALLOS_CUENTA:
        return False
    from cuentas.auditoria import ip_cliente

    BloqueoCuenta.objects.update_or_create(usuario=usuario, defaults={
        "bloqueado_en": timezone.now(), "motivo": _("%(n)s intentos fallidos seguidos") % {"n": n},
        "ip": ip_cliente(request), "desbloqueado_en": None, "desbloqueado_por": None})
    c.delete(_clave(usuario))
    anotar(request, "bloqueo_cuenta", usuario=usuario)
    from .avisos import avisar

    hasta = BloqueoCuenta.duracion()
    avisar("accesos_denegados", _("Cuenta bloqueada: %(u)s") % {"u": usuario.email},
           _("La cuenta %(u)s se ha bloqueado tras %(n)s intentos fallidos desde la IP %(ip)s.\n%(d)s") % {
               "u": usuario.email, "n": n, "ip": ip_cliente(request) or "—",
               "d": (_("Se desbloqueará sola en %(m)s minutos o antes desde Seguridad → Accesos.")
                     % {"m": int(hasta.total_seconds() // 60)}) if hasta else
               _("Hay que desbloquearla desde Seguridad → Accesos.")},
           empresa=usuario.empresa)
    return True


def acierto_cuenta(usuario):
    caches["seguridad"].delete(_clave(usuario))


def desbloquear(request, bloqueo):
    from cuentas.auditoria import registrar

    bloqueo.desbloqueado_en = timezone.now()
    bloqueo.desbloqueado_por = request.user
    bloqueo.save(update_fields=["desbloqueado_en", "desbloqueado_por"])
    anotar(request, "desbloqueo", usuario=bloqueo.usuario, exito=True)
    registrar("cuenta_desbloqueada", request, detalle={"usuario": bloqueo.usuario.email},
              modelo="cuentas.Usuario", objeto_id=bloqueo.usuario_id)
