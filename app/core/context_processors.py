from django.conf import settings


def app(request):
    usuario = getattr(request, "user", None)
    permisos = set()
    if usuario is not None and usuario.is_authenticated:
        permisos = usuario.permisos_efectivos()
    return {
        "APP_NOMBRE": "GesZoo",
        "DEBUG": settings.DEBUG,
        "empresa_activa": getattr(request, "empresa", None),
        "permisos": permisos,
    }
