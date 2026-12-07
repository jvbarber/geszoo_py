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
    }
