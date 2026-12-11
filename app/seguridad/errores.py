"""Registro centralizado de errores (servidor, tareas, navegador y API).

`registrar_error()` es el punto único. Sin interrumpir nunca el flujo:
  1. guarda una fila en RegistroError con un UUID (el que ve el usuario en la página de
     error y llega en el aviso, para cruzarlos);
  2. deja una línea en el log «geszoo.errores»;
  3. si se pide, avisa por correo (regla «errores»), sin repetir el aviso de un mismo
     error (misma huella) más de una vez cada ERRORES_AVISO_MINUTOS.

Seguridad: nunca se guardan contraseñas, cookies ni tokens; la URL va sin la cadena de
consulta y los enlaces con token (restablecer contraseña) se enmascaran.
"""
import hashlib
import logging
import re
import traceback as _tb
import uuid as _uuid
from datetime import timedelta
from urllib.parse import urlsplit, urlunsplit

from django.conf import settings
from django.utils import timezone

log = logging.getLogger("geszoo.errores")

_RE_TOKEN = re.compile(r"(/cuenta/contrasena/nueva/)[^?#]+")
_RE_NUMEROS = re.compile(r"\d+")


def url_segura(url):
    try:
        partes = urlsplit(url or "")
    except ValueError:
        return ""
    return urlunsplit((partes.scheme, partes.netloc, _RE_TOKEN.sub(r"\1***/", partes.path), "", ""))


def huella(origen, codigo, excepcion, url):
    """Agrupa repeticiones: mismo tipo, mismo mensaje y misma ruta (sin números)."""
    ruta = _RE_NUMEROS.sub("#", urlsplit(url or "").path)
    texto = f"{origen}|{codigo}|{_RE_NUMEROS.sub('#', excepcion or '')}|{ruta}"
    return hashlib.sha1(texto.encode()).hexdigest()


def registrar_error(*, exc=None, nivel="ERROR", origen="servidor", excepcion="", codigo="", traceback_txt="",
                    request=None, url="", metodo="", usuario=None, user_agent="", notificar=False, notas=""):
    """Devuelve (uuid, registro|None). Nunca lanza."""
    from .contexto import peticion_actual

    uid = _uuid.uuid4().hex
    if request is None:
        request = peticion_actual.get()
    request_id = sesion_id = ""
    empresa = None
    if request is not None:
        try:
            url = url or request.build_absolute_uri(request.path)
        except Exception:
            url = url or getattr(request, "path", "")
        metodo = metodo or getattr(request, "method", "")
        request_id = getattr(request, "request_id", "")
        sesion_id = getattr(request, "sesion_id", "")
        user_agent = user_agent or request.headers.get("User-Agent", "")
        u = getattr(request, "user", None)
        if usuario is None and u is not None and getattr(u, "is_authenticated", False):
            usuario = u
        empresa = getattr(request, "empresa", None)
    if exc is not None:
        excepcion = excepcion or f"{type(exc).__name__}: {exc}"
        codigo = codigo or type(exc).__name__
        traceback_txt = traceback_txt or "".join(_tb.format_exception(type(exc), exc, exc.__traceback__))
    url = url_segura(url)[:500]
    excepcion = (excepcion or "")[:255]
    firma = huella(origen, codigo, excepcion, url)
    registro = None
    try:
        from django.db import transaction

        from .models import RegistroError

        with transaction.atomic():
            registro = RegistroError.objects.create(
                uuid=uid, nivel=nivel, origen=origen, usuario=usuario if getattr(usuario, "pk", None) else None,
                usuario_nombre=getattr(usuario, "email", "")[:150] if usuario else "",
                empresa=empresa if getattr(empresa, "pk", None) else (getattr(usuario, "empresa", None)
                                                                      if usuario else None),
                url=url, metodo=(metodo or "")[:10], codigo=(codigo or "")[:80], excepcion=excepcion, huella=firma,
                traceback=traceback_txt or "", request_id=(request_id or "")[:32], sesion_id=(sesion_id or "")[:32],
                user_agent=(user_agent or "")[:300], notas=notas or "")
    except Exception:
        log.exception("No se pudo guardar el error %s", uid)
    log.error("[%s] %s %s %s %s", uid, metodo, url, codigo, excepcion)
    if notificar and registro is not None:
        _avisar(registro)
    return uid, registro


def _avisar(registro):
    from django.utils.translation import gettext as _

    from .avisos import avisar
    from .models import RegistroError

    try:
        desde = timezone.now() - timedelta(minutes=settings.ERRORES_AVISO_MINUTOS)
        if RegistroError.objects.filter(huella=registro.huella, avisado=True, fecha__gte=desde).exists():
            return
        repeticiones = RegistroError.objects.filter(huella=registro.huella, fecha__gte=desde).count()
        cuerpo = _("Identificador: %(uuid)s\nOrigen: %(origen)s\nPetición: %(metodo)s %(url)s\nUsuario: %(usuario)s\n"
                   "Repeticiones en los últimos %(min)s minutos: %(n)s\n\nDetalle: %(enlace)s\n\n%(traza)s") % {
            "uuid": registro.uuid, "origen": registro.get_origen_display(), "metodo": registro.metodo,
            "url": registro.url, "usuario": registro.usuario_nombre or "—", "min": settings.ERRORES_AVISO_MINUTOS,
            "n": repeticiones, "enlace": f"{settings.SITE_URL}/seguridad/errores/{registro.pk}/",
            "traza": (registro.traceback or registro.excepcion)[-6000:]}
        if avisar("errores", _("Error %(codigo)s: %(texto)s") % {"codigo": registro.uuid[:8],
                                                                 "texto": registro.excepcion[:100]}, cuerpo,
                  empresa=registro.empresa):
            RegistroError.objects.filter(pk=registro.pk).update(avisado=True)
    except Exception:
        log.warning("No se pudo avisar del error %s", registro.uuid, exc_info=True)
