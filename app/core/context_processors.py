from django.conf import settings


def app(request):
    usuario = getattr(request, "user", None)
    permisos = set()
    if usuario is not None and usuario.is_authenticated:
        permisos = usuario.permisos_efectivos()
    coincidencia = getattr(request, "resolver_match", None)
    return {
        "seccion": getattr(coincidencia, "namespace", "") or "",
        "vista": getattr(coincidencia, "url_name", "") or "",
        "APP_NOMBRE": "GesZoo",
        "DEBUG": settings.DEBUG,
        "empresa_activa": getattr(request, "empresa", None),
        "permisos": permisos,
        "errores_nuevos_menu": _errores_nuevos(usuario),
    }


def _errores_nuevos(usuario):
    """Errores sin revisar (solo los ve el superadministrador): número del menú."""
    if usuario is None or not usuario.is_authenticated or not usuario.es_admin_global:
        return 0
    from seguridad.models import RegistroError

    try:
        return RegistroError.objects.filter(estado="nuevo").count()
    except Exception:
        return 0
