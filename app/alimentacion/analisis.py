"""Consumo de alimento: lo consumido frente a lo pautado, de un vistazo (panel «Hoy»)
y con análisis por rangos, gráficos y exportación."""
import datetime as dt

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncMonth, TruncWeek
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _

from core.exportar import Grafico, Kpis, Serie, Tabla, csv_respuesta, formato_pedido, pdf_respuesta
from cuentas import ambito
from individuos.models import Individuo
from organizacion.models import Equipo

from .models import RegistroAlimentacion

RANGOS = {"7": 7, "30": 30, "90": 90, "365": 365}
UMBRAL_BAJO = 80


def pct(consumido, pautado):
    if not pautado:
        return None
    return round(float(consumido or 0) / float(pautado) * 100)


def tono(valor):
    """Clase de color de un porcentaje de consumo."""
    if valor is None:
        return ""
    return "ok" if valor >= 90 else ("aviso" if valor >= 60 else "alerta")


def consumo_dias(individuos_ids, fechas):
    """{individuo: {fecha: {"pautado", "consumido", "pct", "pendientes", "lineas"}}}."""
    salida = {}
    filas = (RegistroAlimentacion.objects.filter(individuo_id__in=individuos_ids, fecha__in=fechas)
             .values("individuo_id", "fecha")
             .annotate(pautado=Sum("pautado_g"), consumido=Sum("consumido_g"), lineas=Count("pk"),
                       pendientes=Count("pk", filter=Q(consumido_g__isnull=True, pautado_g__gt=0))))
    for f in filas:
        f["pct"] = pct(f["consumido"], f["pautado"])
        f["tono"] = tono(f["pct"])
        salida.setdefault(f["individuo_id"], {})[f["fecha"]] = f
    return salida


def resumen_panel(request, individuos):
    """Datos de la tarjeta del panel: consumo de hoy y de ayer por individuo, por equipo."""
    hoy = timezone.localdate()
    ayer = hoy - dt.timedelta(days=1)
    individuos = list(individuos)
    datos = consumo_dias([i.pk for i in individuos], [hoy, ayer])
    equipos = {}
    for ind in individuos:
        d = datos.get(ind.pk, {})
        fila = {"individuo": ind, "hoy": d.get(hoy), "ayer": d.get(ayer)}
        equipos.setdefault(ind.equipo, []).append(fila)
    resumen = []
    for equipo, filas in sorted(equipos.items(), key=lambda x: x[0].nombre):
        def media(clave):
            p = sum((f[clave] or {}).get("pautado") or 0 for f in filas)
            c = sum((f[clave] or {}).get("consumido") or 0 for f in filas)
            return pct(c, p)
        resumen.append({"equipo": equipo, "filas": filas, "hoy": media("hoy"), "ayer": media("ayer"),
                        "tono_hoy": tono(media("hoy")), "tono_ayer": tono(media("ayer"))})
    return resumen


# ------------------------------------------------------------------------------- análisis
def _parametros(request):
    hoy = timezone.localdate()
    rango = request.GET.get("rango", "30")
    desde = parse_date(request.GET.get("desde") or "") or hoy - dt.timedelta(days=RANGOS.get(rango, 30) - 1)
    hasta = parse_date(request.GET.get("hasta") or "") or hoy
    if desde > hasta:
        desde, hasta = hasta, desde
    agrupar = request.GET.get("agrupar") or ("dia" if (hasta - desde).days <= 45 else
                                             "semana" if (hasta - desde).days <= 200 else "mes")
    return desde, hasta, rango, agrupar


@login_required
def analisis(request):
    u = request.user
    if not u.puede("alimentacion", "ver"):
        raise PermissionDenied
    desde, hasta, rango, agrupar = _parametros(request)
    todos = (ambito.filtrar(Individuo.objects.filter(estado="activo"), u, "", "equipos_compartidos", request.empresa)
             .select_related("especie", "equipo").order_by("nombre"))
    equipos = ambito.nodos_permitidos(u, Equipo, request.empresa)
    equipo = request.GET.get("equipo") or ""
    elegidos = [int(x) for x in request.GET.getlist("individuo") if x.isdigit()]
    if elegidos:
        seleccion = todos.filter(pk__in=elegidos)
    elif equipo.isdigit():
        seleccion = todos.filter(Q(equipo_id=equipo) | Q(equipos_compartidos=equipo)).distinct()
    else:
        seleccion = todos
    seleccion = list(seleccion)
    ids = [i.pk for i in seleccion]
    base = RegistroAlimentacion.objects.filter(individuo_id__in=ids, fecha__range=(desde, hasta))

    # Por periodo (todos los elegidos juntos) y por individuo y periodo
    trunc = {"semana": TruncWeek("fecha"), "mes": TruncMonth("fecha")}.get(agrupar)
    periodo = trunc if trunc is not None else F("fecha")
    por_periodo = list(base.annotate(p=periodo).values("p").annotate(
        pautado=Sum("pautado_g"), consumido=Sum("consumido_g")).order_by("p"))
    kcal_periodo = {}
    for r in base.annotate(p=periodo).values("p", "alimento__kcal_kg").annotate(
            pautado=Sum("pautado_g"), consumido=Sum("consumido_g")):
        k = kcal_periodo.setdefault(r["p"], [0.0, 0.0])
        kcal_kg = float(r["alimento__kcal_kg"] or 0)
        k[0] += float(r["pautado"] or 0) / 1000 * kcal_kg
        k[1] += float(r["consumido"] or 0) / 1000 * kcal_kg
    periodos = [x["p"] for x in por_periodo]
    por_ind_periodo = {}
    for r in base.annotate(p=periodo).values("individuo_id", "p").annotate(
            pautado=Sum("pautado_g"), consumido=Sum("consumido_g")):
        por_ind_periodo.setdefault(r["individuo_id"], {})[r["p"]] = pct(r["consumido"], r["pautado"])
    # Por individuo (tabla) y días por debajo del umbral
    dias = {}
    for r in base.values("individuo_id", "fecha").annotate(pautado=Sum("pautado_g"), consumido=Sum("consumido_g")):
        v = pct(r["consumido"], r["pautado"])
        d = dias.setdefault(r["individuo_id"], [0, 0])
        if v is not None:
            d[0] += 1
            d[1] += v < UMBRAL_BAJO
    tabla = []
    for r in base.values("individuo_id").annotate(pautado=Sum("pautado_g"), consumido=Sum("consumido_g")):
        ind = next(i for i in seleccion if i.pk == r["individuo_id"])
        n_dias, bajos = dias.get(ind.pk, [0, 0])
        tabla.append({"individuo": ind, "pautado_kg": float(r["pautado"] or 0) / 1000,
                      "consumido_kg": float(r["consumido"] or 0) / 1000, "pct": pct(r["consumido"], r["pautado"]),
                      "dias": n_dias, "bajos": bajos})
    tabla.sort(key=lambda x: (x["pct"] is None, x["pct"] or 0))
    for fila in tabla:
        fila["tono"] = tono(fila["pct"])
    # Por alimento
    por_alimento = list(base.values("alimento__nombre").annotate(
        pautado=Sum("pautado_g"), consumido=Sum("consumido_g")).order_by("-consumido")[:12])

    tot_p = sum(float(x["pautado"] or 0) for x in por_periodo)
    tot_c = sum(float(x["consumido"] or 0) for x in por_periodo)
    n_dias = (hasta - desde).days + 1
    kpis = {"pct": pct(tot_c, tot_p), "consumido_kg": tot_c / 1000, "pautado_kg": tot_p / 1000,
            "kcal_dia": sum(v[1] for v in kcal_periodo.values()) / n_dias if n_dias else 0,
            "bajos": sum(f["bajos"] for f in tabla), "individuos": len(tabla)}
    kpis["tono"] = tono(kpis["pct"])

    def etiqueta(p):
        if agrupar == "mes":
            return p.strftime("%m/%Y")
        return p.strftime("%d/%m/%y") if agrupar == "semana" else p.strftime("%d/%m")

    etiquetas = [etiqueta(p) for p in periodos]
    linea_total = [pct(x["consumido"], x["pautado"]) for x in por_periodo]
    series_ind = []
    if len(tabla) <= 8:
        for fila in tabla:
            mapa = por_ind_periodo.get(fila["individuo"].pk, {})
            series_ind.append({"nombre": fila["individuo"].nombre, "valores": [mapa.get(p) for p in periodos]})
    kcal_p = [round(kcal_periodo.get(p, [0, 0])[0]) for p in periodos]
    kcal_c = [round(kcal_periodo.get(p, [0, 0])[1]) for p in periodos]

    filtros = [(_("Desde"), desde.strftime("%d/%m/%Y")), (_("Hasta"), hasta.strftime("%d/%m/%Y")),
               (_("Equipo"), next((e.nombre for e in equipos if str(e.pk) == equipo), "")),
               (_("Individuos"), ", ".join(i.nombre for i in seleccion) if elegidos else "")]
    formato = formato_pedido(request)
    if formato == "csv":
        filas = (base.values("fecha", "individuo__nombre", "toma", "alimento__nombre", "pautado_g", "consumido_g",
                             "kcal", "observaciones").order_by("fecha", "individuo__nombre", "orden_toma"))
        return csv_respuesta(_("Consumo de alimento"),
                             [_("Fecha"), _("Individuo"), _("Toma"), _("Alimento"), _("Pautado (g)"),
                              _("Consumido (g)"), _("kcal"), _("Observaciones")],
                             ([f["fecha"], f["individuo__nombre"], f["toma"], f["alimento__nombre"], f["pautado_g"],
                               f["consumido_g"], f["kcal"], f["observaciones"]] for f in filas.iterator()))
    if formato == "pdf":
        bloques = [
            Kpis([(_("Consumo medio"), f"{kpis['pct'] if kpis['pct'] is not None else '–'} %"),
                  (_("Consumido"), f"{kpis['consumido_kg']:.1f} kg"), (_("Pautado"), f"{kpis['pautado_kg']:.1f} kg"),
                  (_("kcal/día"), f"{kpis['kcal_dia']:.0f}"), (_("Días bajo el 80 %"), kpis["bajos"])]),
            Grafico(_("Consumo sobre lo pautado (%)"), etiquetas,
                    [Serie(_("Total"), linea_total)] + [Serie(s["nombre"], s["valores"]) for s in series_ind],
                    clave="pct"),
            Grafico(_("kcal pautadas y consumidas"), etiquetas,
                    [Serie(_("kcal pautadas"), kcal_p, "#9fbdb8"), Serie(_("kcal consumidas"), kcal_c, "#f76707")],
                    tipo="barras", clave="kcal"),
            Grafico(_("Consumo por alimento (kg)"), [a["alimento__nombre"][:14] for a in por_alimento],
                    [Serie(_("Pautado"), [float(a["pautado"] or 0) / 1000 for a in por_alimento], "#9fbdb8"),
                     Serie(_("Consumido"), [float(a["consumido"] or 0) / 1000 for a in por_alimento], "#0d8078")],
                    tipo="barras", clave="alimentos"),
            Tabla([_("Individuo"), _("Especie"), _("Pautado (kg)"), _("Consumido (kg)"), _("%"),
                   _("Días con datos"), _("Días bajo el 80 %")],
                  [[f["individuo"].nombre, f["individuo"].especie, round(f["pautado_kg"], 2),
                    round(f["consumido_kg"], 2), f["pct"], f["dias"], f["bajos"]] for f in tabla],
                  anchos=[2, 2, 1.2, 1.2, 0.8, 1, 1]),
        ]
        return pdf_respuesta(_("Consumo de alimento"), _("Consumo de alimento"), bloques, request=request,
                             filtros=filtros)
    graficos = {"etiquetas": etiquetas, "total": linea_total, "individuos": series_ind,
                "kcal_pautadas": kcal_p, "kcal_consumidas": kcal_c,
                "alimentos": [a["alimento__nombre"] for a in por_alimento],
                "alimentos_pautado": [round(float(a["pautado"] or 0) / 1000, 2) for a in por_alimento],
                "alimentos_consumido": [round(float(a["consumido"] or 0) / 1000, 2) for a in por_alimento],
                "txt": {"total": _("Total"), "kcal_p": _("kcal pautadas"), "kcal_c": _("kcal consumidas"),
                        "kg_p": _("Pautado"), "kg_c": _("Consumido")}}
    if request.GET.get("json"):
        return JsonResponse(graficos)
    return render(request, "alimentacion/analisis.html", {
        "desde": desde, "hasta": hasta, "rango": rango, "rangos": RANGOS, "agrupar": agrupar,
        "equipos": equipos, "equipo": equipo, "todos": todos, "elegidos": elegidos, "kpis": kpis,
        "tabla": tabla, "graficos": graficos, "umbral": UMBRAL_BAJO})


# ------------------------------------------------------------------------------ alimentos
ICONO_CONSERVACION = {"congelado": "ti-snowflake", "refrigerado": "ti-fridge", "ambiente": "ti-sun"}


@login_required
def alimentos(request):
    """Catálogo de alimentos en tarjetas: kcal, conservación, stock, quién lo come y cuánto
    se ha consumido en 30 días. La tabla sigue en ?vista=tabla."""
    from almacenes.models import MovimientoAlimento

    from .models import Alimento, Dieta, LineaDieta

    u = request.user
    if not u.puede("catalogos", "ver"):
        raise PermissionDenied
    qs = Alimento.objects.para(request.empresa).select_related("grupo", "empresa").order_by("grupo__nombre", "nombre")
    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(grupo__nombre__icontains=q))
    conservacion = request.GET.get("conservacion") or ""
    if conservacion in dict(Alimento.CONSERVACION):
        qs = qs.filter(conservacion=conservacion)
    lista = list(qs)
    ids = [a.pk for a in lista]
    hoy = timezone.localdate()
    vigentes = Dieta.objects.filter(empresa=request.empresa, fecha_inicio__lte=hoy).filter(
        Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=hoy)) if request.empresa else Dieta.objects.none()
    en_dietas = dict(LineaDieta.objects.filter(alimento_id__in=ids, toma__dieta__in=vigentes)
                     .values_list("alimento_id").annotate(n=Count("toma__dieta__individuo", distinct=True)))
    consumo = dict(RegistroAlimentacion.objects.filter(alimento_id__in=ids, empresa=request.empresa,
                                                       fecha__gte=hoy - dt.timedelta(days=30))
                   .values_list("alimento_id").annotate(t=Sum("consumido_g")))
    stock = {}
    if u.puede("almacenes", "ver") and request.empresa:
        movs = MovimientoAlimento.objects.filter(alimento_id__in=ids, empresa=request.empresa)
        entradas = dict(movs.filter(destino__isnull=False).values_list("alimento_id").annotate(t=Sum("cantidad_kg")))
        salidas = dict(movs.filter(origen__isnull=False).values_list("alimento_id").annotate(t=Sum("cantidad_kg")))
        stock = {a: (entradas.get(a) or 0) - (salidas.get(a) or 0) for a in ids}
    grupos = {}
    for a in lista:
        dias_stock = None
        diario = (consumo.get(a.pk) or 0) / 1000 / 30
        if a.pk in stock and diario:
            dias_stock = int(float(stock[a.pk]) / float(diario)) if stock[a.pk] > 0 else 0
        grupos.setdefault(a.grupo, []).append({
            "a": a, "icono": ICONO_CONSERVACION.get(a.conservacion, "ti-apple"), "individuos": en_dietas.get(a.pk, 0),
            "consumo_kg": float(consumo.get(a.pk) or 0) / 1000, "stock": stock.get(a.pk), "dias_stock": dias_stock})
    formato = formato_pedido(request)
    if formato:
        cab = [_("Alimento"), _("Grupo"), _("kcal/kg"), _("Conservación"), _("Individuos con él en la dieta"),
               _("Consumido en 30 días (kg)"), _("Stock (kg)"), _("Días de stock")]
        filas = [[x["a"].nombre, g.nombre, x["a"].kcal_kg, x["a"].get_conservacion_display(), x["individuos"],
                  round(x["consumo_kg"], 1), x["stock"], x["dias_stock"]] for g, xs in grupos.items() for x in xs]
        if formato == "csv":
            return csv_respuesta(_("Alimentos"), cab, filas)
        return pdf_respuesta(_("Alimentos"), _("Alimentos"), [Tabla(cab, filas)], request=request, horizontal=True)
    from .views import Alimentos

    return render(request, "alimentacion/alimentos.html", {
        "grupos": grupos.items(), "q": q, "conservacion": conservacion, "conservaciones": Alimento.CONSERVACION,
        "url_nuevo": Alimentos().resolver_nuevo(request)})
