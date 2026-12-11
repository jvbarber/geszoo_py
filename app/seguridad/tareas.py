from celery import shared_task
from django.conf import settings


@shared_task(name="seguridad.podar_sesiones")
def podar_sesiones():
    from .sesiones import podar

    return podar()


@shared_task(name="seguridad.purgar_errores")
def purgar_errores():
    from .models import RegistroError

    return RegistroError.purgar(settings.ERRORES_DIAS_CONSERVAR)
