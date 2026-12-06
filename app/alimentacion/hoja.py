"""
Hoja diaria: para cada individuo activo y cada día, las líneas de su dieta vigente
(pautado) y las administraciones de medicación y suplementación que tocan ese día.
La genera Celery cada noche con DIAS_ANTELACION días (como el cron del PHP) y se puede
regenerar a mano; nunca toca lo que ya se ha anotado como consumido o administrado.
"""
import datetime as dt

from django.db import transaction
from django.db.models import Q

DIAS_ANTELACION = 4


def generar_dia(fecha, empresa=None, individuos=None):
    """Crea (si faltan) los registros de alimentación y administración de `fecha`."""
    from individuos.models import Individuo
    from salud.models import AdministracionPauta, Pauta

    from .models import Dieta, LineaDieta, RegistroAlimentacion

    qs = Individuo.objects.filter(estado="activo")
    if empresa is not None:
        qs = qs.filter(empresa=empresa)
    if individuos is not None:
        qs = qs.filter(pk__in=[getattr(i, "pk", i) for i in individuos])
    ids = list(qs.values_list("pk", "empresa_id"))
    if not ids:
        return 0, 0
    empresas = dict(ids)
    dietas = {}
    for d in (Dieta.objects.filter(individuo_id__in=empresas, fecha_inicio__lte=fecha)
              .filter(Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=fecha)).order_by("individuo_id", "fecha_inicio")):
        dietas[d.individuo_id] = d.pk  # la última que empieza antes gana
    existentes = set(RegistroAlimentacion.objects.filter(fecha=fecha, individuo_id__in=empresas)
                     .values_list("individuo_id", "toma", "alimento_id"))
    por_dieta = {v: k for k, v in dietas.items()}
    nuevos = []
    for linea in LineaDieta.objects.filter(toma__dieta_id__in=dietas.values()).select_related("toma"):
        ind = por_dieta[linea.toma.dieta_id]
        clave = (ind, linea.toma.nombre, linea.alimento_id)
        if clave in existentes:
            continue
        existentes.add(clave)
        nuevos.append(RegistroAlimentacion(
            individuo_id=ind, empresa_id=empresas[ind], fecha=fecha, toma=linea.toma.nombre,
            orden_toma=linea.toma.orden, hora=linea.toma.hora, alimento_id=linea.alimento_id,
            pautado_g=linea.gramos,
        ))
    administraciones = []
    hechas = set(AdministracionPauta.objects.filter(fecha=fecha, pauta__individuo_id__in=empresas)
                 .values_list("pauta_id", "numero"))
    for pauta in Pauta.objects.filter(individuo_id__in=empresas, estado="activa", fecha_inicio__lte=fecha).filter(
            Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=fecha)):
        if not pauta.toca(fecha):
            continue
        for n in range(1, pauta.veces_dia + 1):
            if (pauta.pk, n) not in hechas:
                administraciones.append(AdministracionPauta(
                    pauta=pauta, empresa_id=pauta.empresa_id, fecha=fecha, numero=n, toma=pauta.toma))
    with transaction.atomic():
        RegistroAlimentacion.objects.bulk_create(nuevos, batch_size=2000, ignore_conflicts=True)
        AdministracionPauta.objects.bulk_create(administraciones, batch_size=2000, ignore_conflicts=True)
    return len(nuevos), len(administraciones)


def generar_proximos(desde=None, dias=DIAS_ANTELACION, empresa=None):
    desde = desde or dt.date.today()
    total = [0, 0]
    for i in range(dias + 1):
        a, b = generar_dia(desde + dt.timedelta(days=i), empresa)
        total[0] += a
        total[1] += b
    return tuple(total)
