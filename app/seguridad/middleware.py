"""Trazabilidad de peticiones y sesiones, captura de errores y auditoría de respuestas."""
import re
import uuid

from django.http import JsonResponse

from .contexto import peticion_actual

RE_FICHERO_EXPORTADO = re.compile(r'filename="[^"]+\.(pdf|csv)"', re.I)


class PeticionMiddleware:
    """request.request_id (único por petición, también en la cabecera X-Request-ID) y
    request.sesion_id (el de la sesión de trabajo, igual en todas sus peticiones).
    Mantiene viva la última actividad del índice de sesiones. Va tras la autenticación."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from . import sesiones

        request.request_id = uuid.uuid4().hex
        request.sesion_id = sesiones.sesion_id(request)
        usuario = getattr(request, "user", None)
        if usuario is not None and usuario.is_authenticated:
            if not request.sesion_id:
                sesiones.registrar_sesion(request, usuario)
            else:
                sesiones.tocar(request)
        marca = peticion_actual.set(request)
        try:
            respuesta = self.get_response(request)
        finally:
            peticion_actual.reset(marca)
        respuesta["X-Request-ID"] = request.request_id
        return respuesta


def _quiere_json(request):
    return (request.path.startswith("/api/") or request.headers.get("x-requested-with") == "XMLHttpRequest"
            or "application/json" in request.headers.get("Accept", "")
            or request.content_type == "application/json")


class ErroresMiddleware:
    """Excepciones no controladas: se registran (con aviso) y el usuario ve el código del
    error. Las de control (404, 403, 400) las sigue gestionando Django."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        from django.core.exceptions import PermissionDenied, SuspiciousOperation
        from django.http import Http404

        from core.models import ConflictoVersion

        if isinstance(exception, (Http404, PermissionDenied, SuspiciousOperation, ConflictoVersion)):
            return None
        from .errores import registrar_error

        uid, _r = registrar_error(exc=exception, origen="api" if request.path.startswith("/api/") else "servidor",
                                  request=request, notificar=True)
        request.error_uuid = uid
        if _quiere_json(request):
            from django.utils.translation import gettext as _

            return JsonResponse({"error": _("Se ha producido un error inesperado. Si se repite, comunica este "
                                            "código a la administración."), "codigo": uid}, status=500)
        return None   # handler500 muestra la página con el código


class AuditoriaRespuestasMiddleware:
    """Deja traza de las exportaciones (PDF/CSV) y de los accesos denegados (403), y
    avisa si alguien exporta o choca con permisos de forma masiva."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        respuesta = self.get_response(request)
        usuario = getattr(request, "user", None)
        if usuario is None or not usuario.is_authenticated or request.path.startswith("/api/"):
            return respuesta
        try:
            if respuesta.status_code == 403:
                from cuentas.auditoria import registrar

                from .avisos import contar_masivo

                registrar("permiso_denegado", request, detalle={"ruta": request.path[:300],
                                                                "metodo": request.method}, resultado="denegado")
                contar_masivo("permiso_denegado", usuario, request.path[:300], umbral=10)
            elif respuesta.status_code == 200:
                m = RE_FICHERO_EXPORTADO.search(respuesta.get("Content-Disposition", ""))
                if m:
                    from cuentas.auditoria import registrar

                    from .avisos import contar_masivo

                    registrar("exportacion", request, detalle={"ruta": request.path[:300], "formato": m.group(1).lower(),
                                                               "filtros": request.GET.urlencode()[:500]})
                    contar_masivo("exportacion_masiva", usuario, request.path[:300])
        except Exception:  # noqa: BLE001 - la auditoría nunca rompe la respuesta
            import logging

            logging.getLogger("geszoo.seguridad").exception("Fallo al auditar la respuesta")
        return respuesta
