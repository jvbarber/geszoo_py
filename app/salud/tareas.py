"""Tareas de Celery de salud."""
from celery import shared_task


@shared_task(name="salud.finalizar_pautas")
def finalizar_pautas():
    """Marca como finalizadas las pautas activas cuya fecha de fin ya ha pasado."""
    import datetime as dt

    from .models import CambioPauta, Pauta

    ayer = dt.date.today() - dt.timedelta(days=1)
    vencidas = list(Pauta.objects.filter(estado="activa", fecha_fin__lte=ayer))
    for pauta in vencidas:
        Pauta.objects.filter(pk=pauta.pk).update(estado="finalizada")
        CambioPauta.objects.create(pauta=pauta, accion="finalizar", detalle={"fecha_fin": str(pauta.fecha_fin)})
    return len(vencidas)
