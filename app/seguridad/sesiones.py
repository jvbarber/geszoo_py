"""Índice de sesiones abiertas (SesionActiva) sobre el almacén real de sesiones (Redis).

El almacén es la fuente de verdad: si la sesión ya no está en Redis, la fila del índice
sobra y se poda. Cerrar una sesión a distancia = borrarla del almacén (la siguiente
petición de ese navegador llega sin usuario y vuelve al acceso).
"""
import secrets
from importlib import import_module

from django.conf import settings
from django.utils import timezone

CLAVE_SESION_ID = "gz_sesion_id"
TOCAR_CADA_SEGUNDOS = 60


def _almacen():
    return import_module(settings.SESSION_ENGINE).SessionStore


def nuevo_sesion_id():
    return secrets.token_hex(8)


def sesion_id(request):
    s = getattr(request, "session", None)
    try:
        return (s.get(CLAVE_SESION_ID) or "") if s is not None else ""
    except Exception:
        return ""


def registrar_sesion(request, usuario):
    """Tras el login: identificador propio de la sesión e índice. Idempotente."""
    from cuentas.auditoria import ip_cliente

    from .models import SesionActiva

    s = request.session
    if not s.get(CLAVE_SESION_ID):
        s[CLAVE_SESION_ID] = nuevo_sesion_id()
    if not s.session_key:
        s.save()
    request.sesion_id = s[CLAVE_SESION_ID]
    ahora = timezone.now()
    SesionActiva.objects.update_or_create(session_key=s.session_key, defaults={
        "usuario": usuario, "sesion_id": s[CLAVE_SESION_ID], "vista": ahora, "ip": ip_cliente(request),
        "user_agent": request.headers.get("User-Agent", "")[:300]})
    s["gz_tocada"] = ahora.timestamp()


def marcar_mfa(request):
    from .models import SesionActiva

    if request.session.session_key:
        SesionActiva.objects.filter(session_key=request.session.session_key).update(mfa=True)


def tocar(request):
    """Actualiza la última actividad, como mucho una vez por minuto (barato)."""
    from .models import SesionActiva

    s = request.session
    ahora = timezone.now().timestamp()
    if ahora - (s.get("gz_tocada") or 0) < TOCAR_CADA_SEGUNDOS or not s.session_key:
        return
    s["gz_tocada"] = ahora
    actualizadas = SesionActiva.objects.filter(session_key=s.session_key).update(vista=timezone.now())
    if not actualizadas and getattr(request, "user", None) is not None and request.user.is_authenticated:
        registrar_sesion(request, request.user)   # sesión anterior al índice: se incorpora


def olvidar(session_key):
    from .models import SesionActiva

    if session_key:
        SesionActiva.objects.filter(session_key=session_key).delete()


def cerrar(sesion):
    """Cierra una sesión concreta (borra del almacén y del índice)."""
    try:
        _almacen()(sesion.session_key).delete()
    except Exception:
        pass
    type(sesion).objects.filter(pk=sesion.pk).delete()


def cerrar_sesiones_usuario(usuario, excepto=None):
    from .models import SesionActiva

    n = 0
    for s in SesionActiva.objects.filter(usuario=usuario).exclude(session_key=excepto or ""):
        cerrar(s)
        n += 1
    return n


def podar():
    """Quita del índice las sesiones que el almacén ya no tiene y cierra las abandonadas
    (sin actividad más allá de la vida de la sesión). Tarea periódica."""
    from datetime import timedelta

    from .models import SesionActiva

    almacen = _almacen()
    limite = timezone.now() - timedelta(seconds=settings.SESSION_COOKIE_AGE)
    quitadas = 0
    for s in SesionActiva.objects.only("pk", "session_key", "vista").iterator():
        try:
            viva = almacen().exists(s.session_key)
        except Exception:
            viva = True   # sin Redis no se borra nada a ciegas
        if viva and s.vista > limite:
            continue
        if viva:
            try:
                almacen()(s.session_key).delete()
            except Exception:
                pass
        SesionActiva.objects.filter(pk=s.pk).delete()
        quitadas += 1
    return quitadas


def vivas(qs):
    """Filtra un queryset de SesionActiva dejando las que siguen en el almacén (y poda)."""
    almacen = _almacen()
    salida, muertas = [], []
    for s in qs:
        try:
            viva = almacen().exists(s.session_key)
        except Exception:
            viva = True
        (salida if viva else muertas).append(s)
    if muertas:
        type(muertas[0]).objects.filter(pk__in=[m.pk for m in muertas]).delete()
    return salida
