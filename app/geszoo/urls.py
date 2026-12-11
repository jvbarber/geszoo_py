from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "GesZoo · administración técnica"

urlpatterns = [
    path("", include("core.urls")),
    path("cuenta/", include("cuentas.urls")),
    path("organizacion/", include("organizacion.urls")),
    path("edicion/", include("edicion.urls")),
    path("individuos/", include("individuos.urls")),
    path("alimentacion/", include("alimentacion.urls")),
    path("salud/", include("salud.urls")),
    path("diario/", include("diario.urls")),
    path("enriquecimiento/", include("enriquecimiento.urls")),
    path("instalaciones/", include("instalaciones.urls")),
    path("almacenes/", include("almacenes.urls")),
    path("seguridad/api/", include("api.urls_gestion")),
    path("seguridad/", include("seguridad.urls")),
    path("api/", include("api.urls")),
    path("admin-tecnico/", admin.site.urls),
]

handler403 = "core.views.error_403"
handler404 = "core.views.error_404"
handler500 = "core.views.error_500"
