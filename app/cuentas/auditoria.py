"""Auditoría: EventoAuditoria (BD, consultable) y una línea en el log «geszoo.auditoria».

`registrar()` es el punto único. Toma de la petición en curso el usuario, la IP, el
identificador de la petición (request_id) y el de la sesión (sesion_id), que pone
seguridad.middleware.PeticionMiddleware. Sin petición (tareas, señales de modelos) usa la
que haya en curso en este hilo/contexto, si la hay. Nunca interrumpe la operación.
"""
import logging

log = logging.getLogger("geszoo.auditoria")


def ip_cliente(request):
    # El edge pone X-Real-IP con la IP del cliente; el Caddy de la app la conserva y añade
    # X-Forwarded-For. Daphne solo es accesible desde ese Caddy, así que son de fiar.
    real = (request.META.get("HTTP_X_REAL_IP") or "").strip()
    reenviada = request.META.get("HTTP_X_FORWARDED_FOR", "")
    ip = real or (reenviada.split(",")[0].strip() if reenviada else request.META.get("REMOTE_ADDR"))
    try:
        import ipaddress

        return str(ipaddress.ip_address(ip)) if ip else None
    except ValueError:
        return None


def registrar(tipo, request=None, usuario=None, detalle=None, *, modelo="", objeto_id="", resultado="ok",
              empresa=None):
    from seguridad.contexto import peticion_actual

    from .models import EventoAuditoria

    if request is None:
        request = peticion_actual.get()
    if usuario is None and request is not None and getattr(request, "user", None) is not None:
        usuario = request.user if request.user.is_authenticated else None
    ip = ip_cliente(request) if request is not None else None
    if empresa is None:
        empresa = getattr(usuario, "empresa", None) or getattr(request, "empresa", None)
    request_id = getattr(request, "request_id", "") if request is not None else ""
    sesion_id = getattr(request, "sesion_id", "") if request is not None else ""
    nombre = getattr(usuario, "email", "") if usuario is not None else ""
    try:
        EventoAuditoria.objects.create(
            usuario=usuario, usuario_nombre=nombre[:150], empresa_id=getattr(empresa, "pk", None),
            tipo=tipo[:40], modelo=str(modelo)[:60], objeto_id=str(objeto_id)[:40], resultado=str(resultado)[:20],
            detalle=detalle or {}, ip=ip, request_id=request_id[:32], sesion_id=(sesion_id or "")[:32],
        )
    except Exception:  # la auditoría nunca debe tumbar la operación
        log.exception("No se pudo guardar el evento %s", tipo)
    log.info("sid=%s req=%s user=%s ip=%s %s %s%s %s", sesion_id or "-", request_id or "-",
             getattr(usuario, "pk", None) or "-", ip or "-", tipo, resultado,
             f" {modelo}#{objeto_id}" if modelo else "", detalle or "")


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
