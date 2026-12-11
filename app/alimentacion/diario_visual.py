"""Diario de alimentación en formato visual: de un vistazo, cuánto ha comido cada
individuo cada día (mapa de calor) y, para el día elegido, cada toma con lo pautado y lo
consumido. La tabla de registros sigue disponible en ?vista=tabla."""
import datetime as dt
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q, Sum
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _

from core.exportar import Kpis, Tabla, csv_respuesta, formato_pedido, pdf_respuesta
from cuentas import ambito
from individuos.models import Individuo
from organizacion.models import Equipo

from .analisis import UMBRAL_BAJO, consumo_dias, pct, tono
from .models import RegistroAlimentacion

RANGOS = (7, 14, 30)
MAX_INDIVIDUOS = 60


def _estado_linea(r):
    """completa · parcial · rechazada · pendiente · extra (sin pautar) de una línea."""
    if r.consumido_g is None:
        return "pendiente" if r.pautado_g else "extra"
    if not r.pautado_g:
        return "extra"
    if r.consumido_g <= 0:
        return "rechazada"
    return "completa" if r.consumido_g >= r.pautado_g * Decimal("0.9") else "parcial"


@login_required
def diario(request):
    u = request.user
    if not u.puede("alimentacion", "ver"):
        raise PermissionDenied
    hoy = timezone.localdate()
    dias_rango = int(request.GET.get("dias")) if request.GET.get("dias") in {str(d) for d in RANGOS} else 7
    hasta = min(parse_date(request.GET.get("hasta") or "") or hoy, hoy + dt.timedelta(days=3))
    desde = hasta - dt.timedelta(days=dias_rango - 1)
    fechas = [desde + dt.timedelta(days=i) for i in range(dias_rango)]
    dia = parse_date(request.GET.get("dia") or "")
    if dia not in fechas:
        dia = min(hoy, hasta)

    todos = (ambito.filtrar(Individuo.objects.filter(estado="activo"), u, "", "equipos_compartidos", request.empresa)
             .select_related("especie", "equipo").order_by("equipo__nombre", "nombre"))
    equipos = ambito.nodos_permitidos(u, Equipo, request.empresa)
    equipo = request.GET.get("equipo") or ""
    individuo_id = request.GET.get("individuo") or ""
    seleccion = todos
    if individuo_id.isdigit():
        seleccion = todos.filter(pk=individuo_id)
    elif equipo.isdigit():
        seleccion = todos.filter(Q(equipo_id=equipo) | Q(equipos_compartidos=equipo)).distinct()
    elif todos.count() > MAX_INDIVIDUOS and equipos:
        equipo = str(equipos[0].pk)    # sin elegir y con muchos animales: el primer equipo
        seleccion = todos.filter(Q(equipo_id=equipo) | Q(equipos_compartidos=equipo)).distinct()
    seleccion = list(seleccion[:MAX_INDIVIDUOS])
    ids = [i.pk for i in seleccion]

    # --- mapa: % por individuo y día -------------------------------------------------
    por_dia = consumo_dias(ids, fechas)
    filas = []
    for ind in seleccion:
        datos = por_dia.get(ind.pk, {})
        celdas = []
        p_tot = c_tot = 0
        for f in fechas:
            d = datos.get(f)
            if d:
                p_tot += float(d["pautado"] or 0)
                c_tot += float(d["consumido"] or 0)
            estado = "vacio" if not d else ("pendiente" if d["consumido"] is None else d["tono"] or "ok")
            celdas.append({"fecha": f, "d": d, "estado": estado, "elegido": f == dia, "futuro": f > hoy})
        media = pct(c_tot, p_tot)
        filas.append({"individuo": ind, "celdas": celdas, "media": media, "tono": tono(media),
                      "serie": [c["d"]["pct"] for c in celdas if c["d"] and c["d"]["pct"] is not None],
                      "bajos": sum(1 for c in celdas if c["d"] and c["d"]["pct"] is not None
                                   and c["d"]["pct"] < UMBRAL_BAJO)})
    filas.sort(key=lambda x: (x["individuo"].equipo.nombre if x["individuo"].equipo_id else "", x["media"] is None,
                              x["media"] if x["media"] is not None else 0))

    # --- indicadores del periodo --------------------------------------------------------
    base = RegistroAlimentacion.objects.filter(individuo_id__in=ids, fecha__range=(desde, min(hasta, hoy)))
    tot = base.aggregate(p=Sum("pautado_g"), c=Sum("consumido_g"), lineas=Count("pk"),
                         rechazos=Count("pk", filter=Q(consumido_g=0, pautado_g__gt=0)),
                         pendientes=Count("pk", filter=Q(consumido_g__isnull=True, pautado_g__gt=0)))
    from diario.models import AlimentoSesion

    tot["entreno"] = AlimentoSesion.objects.filter(registro__in=base).aggregate(g=Sum("gramos"))["g"]
    kpis = {"pct": pct(tot["c"], tot["p"]), "consumido_kg": float(tot["c"] or 0) / 1000,
            "pautado_kg": float(tot["p"] or 0) / 1000, "rechazos": tot["rechazos"], "pendientes": tot["pendientes"],
            "entreno_kg": float(tot["entreno"] or 0) / 1000, "bajos": sum(f["bajos"] for f in filas)}
    kpis["tono"] = tono(kpis["pct"])
    media_dia = []
    for i, f in enumerate(fechas):
        p = sum(float((x["celdas"][i]["d"] or {}).get("pautado") or 0) for x in filas)
        c = sum(float((x["celdas"][i]["d"] or {}).get("consumido") or 0) for x in filas)
        v = pct(c, p) if p and f <= hoy else None
        media_dia.append({"fecha": f, "pct": v, "tono": tono(v), "elegido": f == dia})

    # --- detalle del día elegido ---------------------------------------------------------
    registros = (RegistroAlimentacion.objects.filter(individuo_id__in=ids, fecha=dia)
                 .select_related("alimento", "usuario").annotate(en_entreno=Sum("aportes_sesion__gramos"))
                 .order_by("orden_toma", "hora", "alimento__nombre"))
    por_ind = {}
    for r in registros:
        r.estado = _estado_linea(r)
        r.pct = pct(r.consumido_g, r.pautado_g)
        tarjeta = por_ind.setdefault(r.individuo_id, {"tomas": {}, "p": Decimal(0), "c": Decimal(0), "kcal": Decimal(0),
                                                       "pendientes": 0, "obs": 0})
        toma = tarjeta["tomas"].setdefault((r.orden_toma, r.toma), {"nombre": r.toma, "hora": r.hora, "lineas": [],
                                                                     "p": Decimal(0), "c": Decimal(0)})
        toma["lineas"].append(r)
        toma["p"] += r.pautado_g or 0
        toma["c"] += r.consumido_g or 0
        tarjeta["p"] += r.pautado_g or 0
        tarjeta["c"] += r.consumido_g or 0
        tarjeta["kcal"] += r.kcal or 0
        tarjeta["pendientes"] += r.estado == "pendiente"
        tarjeta["obs"] += bool(r.observaciones)
    tarjetas = []
    for ind in seleccion:
        t = por_ind.get(ind.pk)
        if not t:
            continue
        tomas = []
        for (_orden, _n), toma in sorted(t["tomas"].items(), key=lambda x: (x[0][0], x[1]["hora"] or dt.time())):
            estados = {x.estado for x in toma["lineas"]}
            toma["pct"] = pct(toma["c"], toma["p"])
            toma["estado"] = ("pendiente" if estados <= {"pendiente"} else "rechazada" if estados <= {"rechazada"}
                              else "completa" if estados <= {"completa", "extra"} else "parcial")
            toma["entreno"] = any(x.en_entreno for x in toma["lineas"])
            tomas.append(toma)
        v = pct(t["c"], t["p"])
        tarjetas.append({"individuo": ind, "tomas": tomas, "pct": v, "tono": tono(v), "pautado_kg": float(t["p"]) / 1000,
                         "consumido_kg": float(t["c"]) / 1000, "kcal": t["kcal"], "pendientes": t["pendientes"],
                         "obs": t["obs"]})
    tarjetas.sort(key=lambda x: (x["pct"] is None, x["pct"] if x["pct"] is not None else 0))
    # Con muchos individuos, primero lo que requiere atención: el resto, a un clic.
    ver_todos = request.GET.get("todos") == "1" or len(tarjetas) <= 12
    ocultas = 0
    if not ver_todos:
        visibles = [t for t in tarjetas if t["tono"] != "ok" or t["pendientes"] or t["obs"]]
        ocultas = len(tarjetas) - len(visibles)
        tarjetas = visibles

    filtros = [(_("Desde"), desde.strftime("%d/%m/%Y")), (_("Hasta"), hasta.strftime("%d/%m/%Y")),
               (_("Equipo"), next((e.nombre for e in equipos if str(e.pk) == equipo), "")),
               (_("Individuo"), seleccion[0].nombre if individuo_id.isdigit() and seleccion else "")]
    formato = formato_pedido(request)
    if formato == "csv":
        filas_csv = (base.values("fecha", "individuo__nombre", "toma", "hora", "alimento__nombre", "pautado_g",
                                 "consumido_g", "kcal", "observaciones").order_by("fecha", "individuo__nombre",
                                                                                  "orden_toma", "alimento__nombre"))
        return csv_respuesta(_("Diario de alimentación"),
                             [_("Fecha"), _("Individuo"), _("Toma"), _("Hora"), _("Alimento"), _("Pautado (g)"),
                              _("Consumido (g)"), _("kcal"), _("Observaciones")],
                             ([f["fecha"], f["individuo__nombre"], f["toma"], f["hora"], f["alimento__nombre"],
                               f["pautado_g"], f["consumido_g"], f["kcal"], f["observaciones"]]
                              for f in filas_csv.iterator()))
    if formato == "pdf":
        bloques = [Kpis([(_("Consumo medio"), f"{kpis['pct'] if kpis['pct'] is not None else '–'} %"),
                         (_("Consumido"), f"{kpis['consumido_kg']:.1f} kg"), (_("Pautado"), f"{kpis['pautado_kg']:.1f} kg"),
                         (_("Tomas rechazadas"), kpis["rechazos"]),
                         (_("Días bajo el %(u)s %%") % {"u": UMBRAL_BAJO}, kpis["bajos"])]),
                   Tabla([_("Individuo")] + [f.strftime("%d/%m") for f in fechas] + [_("Media")],
                         [[x["individuo"].nombre] + [(f"{c['d']['pct']} %" if c["d"] and c["d"]["pct"] is not None
                                                      else "·") for c in x["celdas"]]
                          + [f"{x['media']} %" if x["media"] is not None else "–"] for x in filas],
                         titulo=_("Consumo sobre lo pautado por día"), anchos=[3] + [1] * len(fechas) + [1.2])]
        detalle = [[t["individuo"].nombre, toma["nombre"], toma["hora"], r.alimento.nombre, r.pautado_g, r.consumido_g,
                    f"{r.pct} %" if r.pct is not None else "", r.observaciones]
                   for t in tarjetas for toma in t["tomas"] for r in toma["lineas"]]
        bloques.append(Tabla([_("Individuo"), _("Toma"), _("Hora"), _("Alimento"), _("Pautado (g)"), _("Consumido (g)"),
                              "%", _("Observaciones")], detalle,
                             titulo=_("Detalle del %(f)s") % {"f": dia.strftime("%d/%m/%Y")},
                             anchos=[1.6, 1.2, 0.7, 1.8, 0.9, 0.9, 0.6, 2.4]))
        return pdf_respuesta(_("Diario de alimentación"), _("Diario de alimentación"), bloques, request=request,
                             filtros=filtros, horizontal=True)

    return render(request, "alimentacion/diario.html", {
        "filas": filas, "fechas": fechas, "media_dia": media_dia, "dia": dia, "hoy": hoy, "desde": desde,
        "hasta": hasta, "dias_rango": dias_rango, "rangos": RANGOS, "kpis": kpis, "tarjetas": tarjetas,
        "equipos": equipos, "equipo": equipo, "todos": todos, "individuo_id": individuo_id,
        "anterior": desde - dt.timedelta(days=1), "siguiente": min(hasta + dt.timedelta(days=dias_rango), hoy),
        "hay_siguiente": hasta < hoy, "ocultas": ocultas, "ver_todos": ver_todos, "umbral": UMBRAL_BAJO, "limitado": len(seleccion) >= MAX_INDIVIDUOS})
