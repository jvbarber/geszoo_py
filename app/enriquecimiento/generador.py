"""
Generador automático del calendario de enriquecimiento.

1. Cupo por tipo para todo el periodo (días × actividades por día), según el modo:
   - proporcional: cada tipo en proporción al número de actividades que tiene;
   - equitativo: todos los tipos el mismo número de veces;
   - personalizado: porcentajes indicados en el plan.
   Los cupos se redondean con el método del mayor resto, así suman exactamente el total.
2. Reparto uniforme en el tiempo con «round-robin ponderado suave» (el de nginx): en cada
   hueco gana el tipo con más crédito acumulado, lo que intercala los tipos y espacia
   cada uno de forma regular. Se evita repetir el mismo tipo dos huecos seguidos si hay
   alternativa con cupo pendiente.
3. Dentro de cada tipo las actividades rotan en orden (barajado con semilla fija): cada
   actividad se repite el mismo número de veces ±1.
"""
import datetime as dt
import random
from collections import defaultdict
from fractions import Fraction


def cupos(actividades_por_tipo, total, modo, pesos=None):
    """{tipo: nº de veces} que suma exactamente `total`."""
    tipos = [t for t, acts in actividades_por_tipo.items() if acts]
    if not tipos or total <= 0:
        return {}
    if modo == "proporcional":
        bruto = {t: Fraction(len(actividades_por_tipo[t])) for t in tipos}
    elif modo == "personalizado" and pesos:
        bruto = {t: Fraction(str(pesos.get(t, 0))) for t in tipos}
        if sum(bruto.values()) == 0:
            bruto = {t: Fraction(1) for t in tipos}
    else:
        bruto = {t: Fraction(1) for t in tipos}
    suma = sum(bruto.values())
    exacto = {t: bruto[t] * total / suma for t in tipos}
    resultado = {t: int(exacto[t]) for t in tipos}
    sobrante = total - sum(resultado.values())
    for t in sorted(tipos, key=lambda t: (exacto[t] - resultado[t], -tipos.index(t)), reverse=True)[:sobrante]:
        resultado[t] += 1
    return {t: n for t, n in resultado.items() if n > 0}


def secuencia_tipos(cupo):
    """Orden de los tipos en los huecos, repartidos de forma uniforme."""
    total = sum(cupo.values())
    credito = defaultdict(int)
    pendiente = dict(cupo)
    orden, anterior = [], None
    for _ in range(total):
        for t in pendiente:
            credito[t] += cupo[t]
        candidatos = sorted((t for t in pendiente if pendiente[t] > 0), key=lambda t: (-credito[t], t))
        elegido = candidatos[0]
        if elegido == anterior and len(candidatos) > 1:
            elegido = candidatos[1]
        credito[elegido] -= total
        pendiente[elegido] -= 1
        orden.append(elegido)
        anterior = elegido
    return orden


def generar(fecha_inicio, fecha_fin, actividades, modo="equitativo", por_dia=1, pesos=None, semilla=0):
    """Lista de (fecha, orden, actividad). `actividades`: objetos con atributo `tipo`."""
    por_tipo = defaultdict(list)
    for a in actividades:
        por_tipo[a.tipo].append(a)
    rng = random.Random(semilla)
    for lista in por_tipo.values():
        lista.sort(key=lambda a: getattr(a, "pk", 0) or 0)
        rng.shuffle(lista)
    dias = (fecha_fin - fecha_inicio).days + 1
    if dias <= 0 or not por_tipo:
        return []
    total = dias * max(por_dia, 1)
    tipos = secuencia_tipos(cupos(por_tipo, total, modo, pesos))
    siguiente = defaultdict(int)
    calendario = []
    for i, tipo in enumerate(tipos):
        lista = por_tipo[tipo]
        actividad = lista[siguiente[tipo] % len(lista)]
        siguiente[tipo] += 1
        fecha = fecha_inicio + dt.timedelta(days=i // max(por_dia, 1))
        calendario.append((fecha, i % max(por_dia, 1) + 1, actividad))
    return calendario


def generar_para_plan(plan, desde=None, usuario=None):
    """Regenera el calendario del plan a partir de `desde` (por defecto, su inicio),
    conservando las sesiones anteriores y las ya realizadas o anotadas."""
    from django.db import transaction

    from .models import SesionEnriquecimiento

    desde = max(desde or plan.fecha_inicio, plan.fecha_inicio)
    actividades = list(plan.actividades.filter(activa=True))
    with transaction.atomic():
        (SesionEnriquecimiento.objects.filter(plan=plan, fecha__gte=desde, realizada__isnull=True)
         .delete())
        ocupados = set(SesionEnriquecimiento.objects.filter(plan=plan, fecha__gte=desde)
                       .values_list("fecha", "orden"))
        nuevas = [
            SesionEnriquecimiento(plan=plan, empresa_id=plan.empresa_id, fecha=f, orden=o, actividad=a,
                                  usuario=usuario)
            for f, o, a in generar(desde, plan.fecha_fin, actividades, plan.modo, plan.por_dia, plan.pesos,
                                   semilla=plan.pk or 0)
            if (f, o) not in ocupados
        ]
        SesionEnriquecimiento.objects.bulk_create(nuevas, batch_size=2000)
    return len(nuevas)
