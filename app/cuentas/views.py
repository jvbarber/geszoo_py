"""Acceso: login con límite de intentos, segundo factor TOTP, contraseña olvidada."""
import base64
import io
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.cache import caches
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST
from django_otp import login as otp_login
from django_otp.plugins.otp_totp.models import TOTPDevice

from .auditoria import ip_cliente, registrar
from .forms import CodigoMFAForm, LoginForm
from .middleware import tiene_dispositivo
from .models import Usuario


def _seguridad():
    return caches["seguridad"]


def _bloqueado(email, ip):
    c = _seguridad()
    maximo = settings.LOGIN_MAX_FALLOS
    return (c.get(f"fallos:email:{email}", 0) >= maximo) or (c.get(f"fallos:ip:{ip}", 0) >= maximo * 4)


def _fallo(email, ip):
    c = _seguridad()
    ttl = settings.LOGIN_BLOQUEO_MINUTOS * 60
    for clave in (f"fallos:email:{email}", f"fallos:ip:{ip}"):
        c.add(clave, 0, ttl)
        try:
            c.incr(clave)
        except ValueError:
            c.set(clave, 1, ttl)


def _destino(request, defecto="core:inicio"):
    siguiente = request.POST.get("next") or request.GET.get("next")
    if siguiente and url_has_allowed_host_and_scheme(siguiente, {request.get_host()}, require_https=request.is_secure()):
        return siguiente
    return reverse_lazy(defecto)


@sensitive_post_parameters("password")
@never_cache
def entrar(request):
    from seguridad import accesos, sesiones

    if request.user.is_authenticated:
        return redirect(_destino(request))
    form = LoginForm(request.POST or None)
    if request.GET.get("caducada"):
        messages.info(request, _("La sesión se ha cerrado por inactividad."))
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].strip().lower()
        ip = ip_cliente(request)
        existente = Usuario.objects.filter(email__iexact=email).first()
        if _bloqueado(email, ip) or accesos.bloqueo_activo(existente):
            accesos.anotar(request, "bloqueado", email=email, usuario=existente)
            form.add_error(None, _("Demasiados intentos. Espera unos minutos y vuelve a probar."))
        else:
            usuario = authenticate(request, email=email, password=form.cleaned_data["password"])
            if usuario is None or (usuario.empresa_id and not usuario.empresa.activa):
                _fallo(email, ip)
                accesos.anotar(request, "fallo", email=email, usuario=existente)
                if existente is not None and existente.is_active and accesos.fallo_cuenta(request, existente):
                    form.add_error(None, _("Demasiados intentos. Espera unos minutos y vuelve a probar."))
                else:
                    form.add_error(None, _("Correo o contraseña incorrectos."))
            else:
                _seguridad().delete(f"fallos:email:{email}")
                accesos.acierto_cuenta(usuario)
                login(request, usuario)
                sesiones.registrar_sesion(request, usuario)
                accesos.anotar(request, "login", usuario=usuario, exito=True)
                from django.utils import translation

                translation.activate(usuario.idioma)
                if tiene_dispositivo(usuario):
                    return redirect(f"{reverse_lazy('cuentas:mfa_verificar')}?next={quote(str(_destino(request)))}")
                if usuario.requiere_mfa:
                    return redirect("cuentas:mfa_configurar")
                return redirect(_destino(request))
    return render(request, "cuentas/login.html", {"form": form, "next": request.GET.get("next", "")})


@require_POST
def salir(request):
    logout(request)   # la señal user_logged_out anota la salida y quita la sesión del índice
    return redirect("cuentas:login")


@login_required
@never_cache
def mfa_verificar(request):
    if request.user.is_verified():
        return redirect(_destino(request))
    form = CodigoMFAForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        ip = ip_cliente(request)
        clave = f"fallos:mfa:{request.user.pk}"
        if _seguridad().get(clave, 0) >= settings.LOGIN_MAX_FALLOS:
            logout(request)
            messages.error(request, _("Demasiados códigos incorrectos. Vuelve a iniciar sesión más tarde."))
            return redirect("cuentas:login")
        codigo = form.cleaned_data["codigo"]
        from django_otp import match_token

        dispositivo = match_token(request.user, codigo)
        if dispositivo:
            otp_login(request, dispositivo)
            _seguridad().delete(clave)
            from seguridad import accesos, sesiones

            accesos.anotar(request, "mfa", usuario=request.user, exito=True)
            sesiones.marcar_mfa(request)
            return redirect(_destino(request))
        _fallo(f"mfa{request.user.pk}", ip)
        _seguridad().add(clave, 0, settings.LOGIN_BLOQUEO_MINUTOS * 60)
        _seguridad().incr(clave)
        from seguridad import accesos

        accesos.anotar(request, "mfa_fallo", usuario=request.user)
        form.add_error("codigo", _("Código incorrecto."))
    return render(request, "cuentas/mfa_verificar.html", {"form": form, "next": request.GET.get("next", "")})


def _qr_svg(uri):
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage, box_size=8)
    salida = io.BytesIO()
    img.save(salida)
    return "data:image/svg+xml;base64," + base64.b64encode(salida.getvalue()).decode()


@login_required
@never_cache
def mfa_configurar(request):
    """Alta del TOTP. Solo para quien lo tiene obligatorio (superadministrador o usuario
    al que él se lo ha activado). Si ya tiene uno confirmado debe verificar antes."""
    if not request.user.requiere_mfa:
        messages.info(request, _("El segundo factor no está activado para tu usuario."))
        return redirect("core:inicio")
    if tiene_dispositivo(request.user) and not request.user.is_verified():
        return redirect("cuentas:mfa_verificar")
    dispositivo = TOTPDevice.objects.filter(user=request.user, confirmed=False).first()
    if dispositivo is None:
        dispositivo = TOTPDevice.objects.create(user=request.user, name="GesZoo", confirmed=False)
    form = CodigoMFAForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if dispositivo.verify_token(form.cleaned_data["codigo"]):
            dispositivo.confirmed = True
            dispositivo.save()
            TOTPDevice.objects.filter(user=request.user).exclude(pk=dispositivo.pk).delete()
            otp_login(request, dispositivo)
            from seguridad import sesiones

            sesiones.marcar_mfa(request)
            registrar("mfa_configurado", request, usuario=request.user)
            messages.success(request, _("Segundo factor activado."))
            return redirect("core:inicio")
        form.add_error("codigo", _("Código incorrecto. Comprueba la hora del móvil."))
    secreto = base64.b32encode(dispositivo.bin_key).decode().rstrip("=")
    return render(request, "cuentas/mfa_configurar.html", {
        "form": form, "qr": _qr_svg(dispositivo.config_url), "secreto": secreto,
    })


class RestablecerSolicitud(auth_views.PasswordResetView):
    template_name = "cuentas/restablecer_solicitud.html"
    email_template_name = "cuentas/correo_restablecer.txt"
    html_email_template_name = "cuentas/correo_restablecer.html"
    subject_template_name = "cuentas/correo_restablecer_asunto.txt"
    success_url = reverse_lazy("cuentas:restablecer_enviado")
    extra_email_context = {"site_name": "GesZoo"}
    use_https = True

    def form_valid(self, form):
        # Limita las solicitudes por IP para que no se use para enviar correo masivo.
        c = _seguridad()
        clave = f"reset:ip:{ip_cliente(self.request)}"
        c.add(clave, 0, 3600)
        if c.incr(clave) > 10:
            return redirect(self.success_url)
        registrar("restablecer_solicitado", self.request, detalle={"email": form.cleaned_data["email"]})
        return super().form_valid(form)


class RestablecerConfirmar(auth_views.PasswordResetConfirmView):
    template_name = "cuentas/restablecer_confirmar.html"
    success_url = reverse_lazy("cuentas:restablecer_hecho")
    post_reset_login = False

    def form_valid(self, form):
        registrar("restablecer_hecho", self.request, usuario=form.user)
        return super().form_valid(form)


@require_POST
def cambiar_idioma(request):
    """Selector de idioma: lo guarda en el usuario (si ha entrado) y en la cookie."""
    from django.utils import translation

    idioma = request.POST.get("idioma", "")
    if idioma not in dict(settings.LANGUAGES):
        idioma = settings.LANGUAGE_CODE
    if request.user.is_authenticated and request.user.idioma != idioma:
        type(request.user).objects.filter(pk=request.user.pk).update(idioma=idioma)
    translation.activate(idioma)
    respuesta = redirect(_destino(request))
    respuesta.set_cookie(
        settings.LANGUAGE_COOKIE_NAME, idioma, max_age=settings.LANGUAGE_COOKIE_AGE,
        secure=settings.LANGUAGE_COOKIE_SECURE, samesite=settings.LANGUAGE_COOKIE_SAMESITE, httponly=True,
    )
    return respuesta
