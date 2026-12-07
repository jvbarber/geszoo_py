"""Segundo factor obligatorio, caducidad por inactividad y empresa activa."""
import time
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse

RUTAS_LIBRES = ("/cuenta/", "/salud/", "/static/", "/admin-tecnico/login/")
# Aplicación de las tabletas: no usa la sesión web (se autentica con el token del dispositivo).
RUTAS_TABLETA = ("/movil/api/", "/movil/sw.js", "/movil/manifest.webmanifest")


def es_ruta_tableta(ruta):
    return ruta == "/movil/" or ruta.startswith(RUTAS_TABLETA)


def tiene_dispositivo(usuario):
    from django_otp import devices_for_user

    return any(True for _ in devices_for_user(usuario, confirmed=True))


class MFARequeridoMiddleware:
    """Si el usuario debe usar segundo factor (o ya tiene uno), no pasa de /cuenta/
    hasta verificarlo. Debe ir después de OTPMiddleware."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        usuario = request.user
        if usuario.is_authenticated and not es_ruta_tableta(request.path):
            ahora = time.time()
            ultima = request.session.get("ultima_actividad")
            if ultima and ahora - ultima > settings.SESSION_INACTIVIDAD_MINUTOS * 60:
                logout(request)
                return redirect(f"{reverse('cuentas:login')}?caducada=1")
            request.session["ultima_actividad"] = ahora
            if not request.path.startswith(RUTAS_LIBRES) and not usuario.is_verified():
                if tiene_dispositivo(usuario):
                    return redirect(f"{reverse('cuentas:mfa_verificar')}?next={quote(request.get_full_path())}")
                if usuario.requiere_mfa:
                    return redirect("cuentas:mfa_configurar")
        return self.get_response(request)


class EmpresaActivaMiddleware:
    """request.empresa: la del usuario o, para el administrador global, la que haya
    elegido en el selector (None = vista de toda la plataforma)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.empresa = None
        usuario = request.user
        if usuario.is_authenticated:
            if usuario.es_admin_global:
                empresa_id = request.session.get("empresa_activa")
                if empresa_id:
                    from organizacion.models import Empresa

                    request.empresa = Empresa.objects.filter(pk=empresa_id).first()
            else:
                request.empresa = usuario.empresa
        return self.get_response(request)


class IdiomaUsuarioMiddleware:
    """Aplica el idioma guardado en el usuario (prevalece sobre el del navegador)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.utils import translation

        usuario = getattr(request, "user", None)
        if usuario is not None and usuario.is_authenticated and usuario.idioma:
            translation.activate(usuario.idioma)
            request.LANGUAGE_CODE = usuario.idioma
        return self.get_response(request)
