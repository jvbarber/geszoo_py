from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "GesZoo · administración técnica"

urlpatterns = [
    path("", include("core.urls")),
    path("cuenta/", include("cuentas.urls")),
    path("organizacion/", include("organizacion.urls")),
    path("edicion/", include("edicion.urls")),
    path("admin-tecnico/", admin.site.urls),
]

handler403 = "core.views.error_403"
handler404 = "core.views.error_404"
