from django.urls import path

from . import views

app_name = "seguridad"

urlpatterns = [
    path("", views.resumen, name="resumen"),
    path("sesiones/", views.sesiones, name="sesiones"),
    path("sesiones/<int:pk>/cerrar/", views.cerrar_sesion, name="cerrar_sesion"),
    path("sesiones/usuario/<int:pk>/cerrar/", views.cerrar_sesiones_usuario, name="cerrar_sesiones_usuario"),
    path("sesiones/traza/<str:sesion_id>/", views.traza_sesion, name="traza"),
    path("mis-sesiones/", views.mis_sesiones, name="mis_sesiones"),
    path("accesos/", views.Accesos.as_view(), name="accesos"),
    path("accesos/<int:pk>/desbloquear/", views.desbloquear_cuenta, name="desbloquear"),
    path("auditoria/", views.Auditoria.as_view(), name="auditoria"),
    path("errores/", views.Errores.as_view(), name="errores"),
    path("errores/<int:pk>/", views.error, name="error"),
    path("errores/js/", views.error_js, name="error_js"),
    path("avisos/", views.avisos, name="avisos"),
    path("avisos/nueva/", views.regla, name="regla_nueva"),
    path("avisos/<int:pk>/", views.regla, name="regla"),
]
