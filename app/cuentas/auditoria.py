"""Registro de eventos de seguridad (EventoAuditoria) y log «geszoo.auditoria»."""
import logging

log = logging.getLogger("geszoo.auditoria")


def ip_cliente(request):
    # Caddy (edge y el de la app) añade X-Forwarded-For; el primer valor es el cliente.
    reenviada = request.META.get("HTTP_X_FORWARDED_FOR", "")
    ip = reenviada.split(",")[0].strip() if reenviada else request.META.get("REMOTE_ADDR")
    return ip or None


def registrar(tipo, request=None, usuario=None, detalle=None):
    from .models import EventoAuditoria

    if usuario is None and request is not None and getattr(request, "user", None) is not None:
        usuario = request.user if request.user.is_authenticated else None
    ip = ip_cliente(request) if request is not None else None
    try:
        EventoAuditoria.objects.create(
            usuario=usuario, empresa_id=getattr(usuario, "empresa_id", None),
            tipo=tipo, detalle=detalle or {}, ip=ip,
        )
    except Exception:  # la auditoría nunca debe tumbar el login
        log.exception("No se pudo guardar el evento %s", tipo)
    log.info("%s usuario=%s ip=%s %s", tipo, getattr(usuario, "pk", None), ip, detalle or "")


def enviar_enlace_contrasena(request, usuario):
    """Envía el enlace para crear/restablecer la contraseña. Sirve también para usuarios
    nuevos sin contraseña (el formulario estándar de Django los ignora)."""
    from django.conf import settings
    from django.contrib.auth.tokens import default_token_generator
    from django.core.mail import EmailMultiAlternatives
    from django.template import loader
    from django.utils import translation
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    with translation.override(usuario.idioma or settings.LANGUAGE_CODE):
        contexto = {
            "user": usuario, "domain": request.get_host(), "site_name": "GesZoo", "protocol": "https",
            "uid": urlsafe_base64_encode(force_bytes(usuario.pk)), "token": default_token_generator.make_token(usuario),
        }
        asunto = "".join(loader.render_to_string("cuentas/correo_restablecer_asunto.txt", contexto).splitlines())
        correo = EmailMultiAlternatives(asunto, loader.render_to_string("cuentas/correo_restablecer.txt", contexto),
                                        settings.DEFAULT_FROM_EMAIL, [usuario.email])
        correo.attach_alternative(loader.render_to_string("cuentas/correo_restablecer.html", contexto), "text/html")
        correo.send()
    registrar("enlace_contrasena_enviado", request, detalle={"usuario": usuario.pk})
