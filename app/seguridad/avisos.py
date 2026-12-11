"""Avisos por correo configurables (NotificacionRegla).

    avisar("accesos_denegados", asunto, cuerpo, empresa=usuario.empresa)

Destinatarios: las reglas activas del evento sin empresa (toda la plataforma) más las de
la empresa afectada. Para los errores, si no hay ninguna regla, se avisa a ERRORES_EMAIL
(variable de entorno) para que un error nunca pase desapercibido.

`contar_masivo()` cuenta acciones por usuario en una ventana (Redis «seguridad») y avisa
una sola vez por ventana al superar el umbral (exportaciones, borrados, 403 repetidos).
"""
import logging

from django.conf import settings
from django.core.cache import caches
from django.core.mail import send_mail
from django.db.models import Q
from django.utils.translation import gettext as _

log = logging.getLogger("geszoo.seguridad")


def destinatarios(evento, empresa=None):
    from .models import NotificacionRegla

    filtro = Q(empresa__isnull=True)
    if empresa is not None:
        filtro |= Q(empresa=empresa)
    salida = []
    for regla in NotificacionRegla.objects.filter(filtro, evento=evento, activo=True):
        for c in regla.lista_destinatarios():
            if c not in salida:
                salida.append(c)
    if not salida and evento == "errores" and settings.ERRORES_EMAIL:
        salida = list(settings.ERRORES_EMAIL)
    return salida


def avisar(evento, asunto, cuerpo, empresa=None):
    """Envía el aviso si hay destinatarios. Devuelve True si se envió. Nunca lanza."""
    dest = destinatarios(evento, empresa)
    if not dest:
        return False
    try:
        pie = "\n\n—\n" + _("Aviso automático de GesZoo (%(url)s). Las reglas de aviso se cambian en "
                             "Seguridad → Avisos.") % {"url": settings.SITE_URL}
        send_mail(f"[GesZoo] {asunto}"[:200], cuerpo + pie, settings.DEFAULT_FROM_EMAIL, dest, fail_silently=False)
        return True
    except Exception:
        log.exception("No se pudo enviar el aviso de %s", evento)
        return False


def contar_masivo(evento, usuario, descripcion="", incremento=1, umbral=None, ventana_min=None):
    """Suma `incremento` acciones del usuario y avisa al pasar el umbral (una vez por ventana)."""
    umbral = umbral or settings.AVISO_MASIVO_UMBRAL
    ventana = (ventana_min or settings.AVISO_MASIVO_VENTANA_MIN) * 60
    c = caches["seguridad"]
    clave = f"masivo:{evento}:{getattr(usuario, 'pk', 'anon')}"
    try:
        c.add(clave, 0, ventana)
        total = c.incr(clave, incremento)
    except Exception:
        return
    if total >= umbral and c.add(f"{clave}:avisado", 1, ventana):
        nombre = getattr(usuario, "email", "") or _("anónimo")
        avisar(evento, _("Actividad masiva de %(u)s") % {"u": nombre},
               _("%(u)s ha hecho %(n)s acciones de tipo «%(e)s» en %(m)s minutos.\n%(d)s") % {
                   "u": nombre, "n": total, "e": evento, "m": ventana // 60, "d": descripcion},
               empresa=getattr(usuario, "empresa", None))
