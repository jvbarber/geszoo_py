"""Tareas de Celery de alimentación."""
from celery import shared_task


@shared_task(name="alimentacion.generar_hoja_diaria")
def generar_hoja_diaria():
    from .hoja import generar_proximos

    alimentos, administraciones = generar_proximos()
    return {"alimentacion": alimentos, "administraciones": administraciones}
