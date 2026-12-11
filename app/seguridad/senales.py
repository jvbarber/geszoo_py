"""Salidas de sesión y fallos de las tareas en segundo plano."""
from celery.signals import task_failure
from django.contrib.auth.signals import user_logged_out
from django.dispatch import receiver


@receiver(user_logged_out, dispatch_uid="gz_salida")
def salida(sender, request, user, **kwargs):
    from . import sesiones
    from .accesos import anotar

    if request is None or user is None:
        return
    motivo = getattr(request, "motivo_salida", "logout")
    anotar(request, motivo, email=user.email, usuario=user, exito=True)
    sesiones.olvidar(request.session.session_key)


@receiver(task_failure, dispatch_uid="gz_tarea_fallida")
def tarea_fallida(sender=None, task_id=None, exception=None, einfo=None, **kwargs):
    from .errores import registrar_error

    registrar_error(exc=exception, origen="tarea", url=f"tarea:{getattr(sender, 'name', sender)}",
                    traceback_txt=str(einfo or ""), notificar=True)
