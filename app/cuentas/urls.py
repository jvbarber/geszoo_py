from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

app_name = "cuentas"

urlpatterns = [
    path("login/", views.entrar, name="login"),
    path("salir/", views.salir, name="logout"),
    path("idioma/", views.cambiar_idioma, name="idioma"),
    path("mfa/", views.mfa_verificar, name="mfa_verificar"),
    path("mfa/configurar/", views.mfa_configurar, name="mfa_configurar"),
    path("contrasena/olvidada/", views.RestablecerSolicitud.as_view(), name="restablecer"),
    path("contrasena/enviada/",
         auth_views.PasswordResetDoneView.as_view(template_name="cuentas/restablecer_enviado.html"),
         name="restablecer_enviado"),
    path("contrasena/nueva/<uidb64>/<token>/", views.RestablecerConfirmar.as_view(), name="restablecer_confirmar"),
    path("contrasena/hecho/",
         auth_views.PasswordResetCompleteView.as_view(template_name="cuentas/restablecer_hecho.html"),
         name="restablecer_hecho"),
]
