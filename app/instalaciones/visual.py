"""Instalaciones y controles de un vistazo: tarjetas con el estado de cada instalación,
últimos valores con minigráfica, alta rápida de controles e informes exportables."""
import datetime as dt

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Max, Q
from django.shortcuts import render
from django.utils import formats, timezone
from django.utils.translation import gettext as _

from core.exportar import Grafico, Kpis, Serie, Tabla, csv_respuesta, formato_pedido, pdf_respuesta

from .models import Control, Instalacion, Parametro, ValorControl

ICONOS = {"recinto": "ti-trees", "piscina": "ti-ripple", "terrario": "ti-sun", "aviario": "ti-feather",
          "cocina": "ti-tools-kitchen-2", "camara_frio": "ti-snowflake", "congelador": "ti-snowflake",
          "nevera": "ti-fridge", "almacen_seco": "ti-building-warehouse", "otro": "ti-building-cottage"}
TONOS = {"animales": "gz-tono-verde", "preparacion": "gz-tono-naranja", "almacenamiento": "gz-tono-azul"}
HORAS_SIN_CONTROL = 26


def _visibles(request):
    from cuentas import ambito

    return ambito.filtrar(Instalacion.objects.filter(activo=True), request.user, empresa=request.empresa,
                          ascendente=True)


def ultimos_valores(instalaciones, n=10):
    """Por instalación: parámetros configurados con su último valor, si está en rango y la
    serie de los últimos n valores numéricos (minigráfica)."""
    ids = [i.pk for i in instalaciones]
    desde = timezone.now() - dt.timedelta(days=60)
    valores = {}
    for v in (ValorControl.objects.filter(control__instalacion_id__in=ids, control__fecha_hora__gte=desde)
              .order_by("-control__fecha_hora").values("control__instalacion_id", "parametro_id", "valor_numero",
                                                        "valor_texto", "valor_si_no", "fuera_de_rango",
                                                        "control__fecha_hora")):
        lista = valores.setdefault((v["control__instalacion_id"], v["parametro_id"]), [])
        if len(lista) < n:
            lista.append(v)
    salida = {}
    from .models import ParametroInstalacion

    for conf in (ParametroInstalacion.objects.filter(instalacion_id__in=ids).select_related("parametro")
                 .order_by("parametro__orden", "parametro__nombre")):
        lista = valores.get((conf.instalacion_id, conf.parametro_id), [])
        ultimo = lista[0] if lista else None
        if ultimo is None:
            texto = None
        elif conf.parametro.tipo == Parametro.NUMERO:
            texto = formats.localize(ultimo["valor_numero"].normalize()) if ultimo["valor_numero"] is not None else None
        elif conf.parametro.tipo == Parametro.SI_NO:
            texto = _("Sí") if ultimo["valor_si_no"] else (_("No") if ultimo["valor_si_no"] is False else None)
        else:
            texto = ultimo["valor_texto"]
        salida.setdefault(conf.instalacion_id, []).append({
            "conf": conf, "texto": texto, "fuera": bool(ultimo and ultimo["fuera_de_rango"]),
            "serie": [float(x["valor_numero"]) for x in reversed(lista) if x["valor_numero"] is not None]
            if conf.parametro.tipo == Parametro.NUMERO else []})
    return salida


def _estado(inst, ultimo_control, ahora):
    if ultimo_control is None:
        return "sin", _("Sin controles")
    horas = (ahora - ultimo_control.fecha_hora).total_seconds() / 3600
    if ultimo_control.incidencias:
        return "alerta", _("%(n)s fuera de rango") % {"n": ultimo_control.incidencias}
    if horas > HORAS_SIN_CONTROL:
        return "aviso", _("Control atrasado")
    return "ok", _("En rango")


@login_required
def controles(request):
    if not request.user.puede("controles", "ver"):
        raise PermissionDenied
    ahora = timezone.now()
    qs = _visibles(request).annotate(n_param=Count("parametros")).filter(n_param__gt=0)
    tipo = request.GET.get("tipo") or ""
    if tipo in dict(Instalacion.TIPOS):
        qs = qs.filter(tipo=tipo)
    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(codigo__icontains=q))
    instalaciones = list(qs.order_by("tipo", "nombre"))
    ultimos = {}
    for c in Control.objects.filter(instalacion__in=instalaciones).order_by("instalacion_id", "-fecha_hora") \
            .distinct("instalacion_id").select_related("usuario"):
        ultimos[c.instalacion_id] = c
    valores = ultimos_valores(instalaciones)
    tarjetas = []
    for inst in instalaciones:
        estado, texto = _estado(inst, ultimos.get(inst.pk), ahora)
        tarjetas.append({"inst": inst, "ultimo": ultimos.get(inst.pk), "estado": estado, "estado_texto": texto,
                         "valores": valores.get(inst.pk, []), "icono": ICONOS.get(inst.subtipo, "ti-building"),
                         "tono": TONOS.get(inst.tipo, "")})
    solo = request.GET.get("solo") or ""
    if solo:
        tarjetas = [t for t in tarjetas if t["estado"] in ({"alerta"} if solo == "alertas" else {"aviso", "sin"})]
    formato = formato_pedido(request)
    if formato:
        return _exportar_controles(request, formato, [t["inst"] for t in tarjetas])
    return render(request, "instalaciones/controles.html", {
        "tarjetas": tarjetas, "tipo": tipo, "q": q, "solo": solo, "tipos": Instalacion.TIPOS,
        "n_alertas": sum(1 for t in tarjetas if t["estado"] == "alerta"),
        "n_atrasados": sum(1 for t in tarjetas if t["estado"] in ("aviso", "sin")), "horas": HORAS_SIN_CONTROL})


def _rango(request):
    hoy = timezone.localdate()
    dias = request.GET.get("dias") or "30"
    dias = int(dias) if dias.isdigit() and 1 <= int(dias) <= 1825 else 30
    return hoy - dt.timedelta(days=dias - 1), hoy, dias


def _exportar_controles(request, formato, instalaciones):
    """Informe de controles (para inspecciones): valores de cada control en el periodo, y
    en PDF una gráfica por parámetro numérico de cada instalación."""
    desde, hasta, dias = _rango(request)
    valores = (ValorControl.objects.filter(control__instalacion__in=instalaciones,
                                           control__fecha_hora__date__range=(desde, hasta))
               .select_related("control__instalacion", "control__usuario", "parametro")
               .order_by("control__instalacion__nombre", "control__fecha_hora", "parametro__orden"))
    rangos = {(c.instalacion_id, c.parametro_id): c for inst in instalaciones for c in inst.parametros.all()}
    cab = [_("Fecha y hora"), _("Instalación"), _("Parámetro"), _("Valor"), _("Unidad"), _("Mínimo"), _("Máximo"),
           _("Fuera de rango"), _("Usuario")]

    def fila(v):
        conf = rangos.get((v.control.instalacion_id, v.parametro_id))
        valor = v.valor_numero if v.valor_numero is not None else (
            v.valor_si_no if v.valor_si_no is not None else v.valor_texto)
        return [timezone.localtime(v.control.fecha_hora), v.control.instalacion.nombre, v.parametro.nombre, valor,
                v.parametro.unidad, conf.minimo if conf else None, conf.maximo if conf else None, v.fuera_de_rango,
                v.control.usuario.nombre_mostrar if v.control.usuario else ""]

    titulo = _("Controles de instalaciones")
    filtros = [(_("Desde"), desde.strftime("%d/%m/%Y")), (_("Hasta"), hasta.strftime("%d/%m/%Y"))]
    if formato == "csv":
        return csv_respuesta(titulo, cab, (fila(v) for v in valores.iterator()))
    bloques = []
    total = Control.objects.filter(instalacion__in=instalaciones, fecha_hora__date__range=(desde, hasta))
    bloques.append(Kpis([(_("Instalaciones"), len(instalaciones)), (_("Controles"), total.count()),
                         (_("Con valores fuera de rango"), total.filter(incidencias__gt=0).count())]))
    series = {}
    for v in valores:
        if v.valor_numero is not None:
            series.setdefault((v.control.instalacion, v.parametro), []).append(
                (timezone.localtime(v.control.fecha_hora), float(v.valor_numero)))
    for (inst, param), puntos in list(series.items())[:40]:
        conf = rangos.get((inst.pk, param.pk))
        lineas = [Serie(param.nombre, [p[1] for p in puntos], "#0d8078")]
        if conf and conf.minimo is not None:
            lineas.append(Serie(_("Mínimo"), [float(conf.minimo)] * len(puntos), "#f59f00", True))
        if conf and conf.maximo is not None:
            lineas.append(Serie(_("Máximo"), [float(conf.maximo)] * len(puntos), "#e03131", True))
        bloques.append(Grafico(f"{inst.nombre} · {param.nombre}{' (' + param.unidad + ')' if param.unidad else ''}",
                               [p[0].strftime("%d/%m %H:%M") for p in puntos], lineas, alto=140,
                               clave=f"control-{inst.pk}-{param.pk}"))
    bloques.append(Tabla(cab, [fila(v) for v in valores[:5001]], anchos=[1.5, 2, 1.8, 1, 0.8, 0.8, 0.8, 0.9, 1.5]))
    return pdf_respuesta(titulo, titulo, bloques, request=request, filtros=filtros, horizontal=True)


@login_required
def informe(request, pk):
    """Informe PDF/CSV de una sola instalación."""
    from .views import obtener

    inst = obtener(request, pk, "controles")
    return _exportar_controles(request, formato_pedido(request) or "pdf", [inst])


@login_required
def lista(request):
    """Instalaciones en tarjetas (la tabla sigue en ?vista=tabla)."""
    if not request.user.puede("ubicaciones", "ver"):
        raise PermissionDenied
    qs = _visibles(request).select_related("sede", "equipo", "superior").annotate(
        n_individuos=Count("individuos", filter=Q(individuos__estado="activo"), distinct=True),
        ultimo=Max("controles__fecha_hora"))
    tipo = request.GET.get("tipo") or ""
    if tipo in dict(Instalacion.TIPOS):
        qs = qs.filter(tipo=tipo)
    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(codigo__icontains=q) | Q(descripcion__icontains=q))
    instalaciones = list(qs.order_by("tipo", "nombre"))
    incidencias = set(Control.objects.filter(instalacion__in=instalaciones,
                                             fecha_hora__gte=timezone.now() - dt.timedelta(hours=HORAS_SIN_CONTROL),
                                             incidencias__gt=0).values_list("instalacion_id", flat=True))
    stock = {}
    if request.user.puede("almacenes", "ver"):
        from almacenes.models import stock as calcular

        for inst in instalaciones:
            if inst.es_almacen:
                stock[inst.pk] = sum(kg for kg in calcular(inst).values() if kg > 0)
    from individuos.models import Individuo

    animales = {}
    for ind in Individuo.objects.filter(instalacion__in=instalaciones, estado="activo").select_related("especie"):
        animales.setdefault(ind.instalacion_id, []).append(ind)
    grupos = {}
    for inst in instalaciones:
        grupos.setdefault(inst.get_tipo_display(), []).append({
            "inst": inst, "icono": ICONOS.get(inst.subtipo, "ti-building"), "tono": TONOS.get(inst.tipo, ""),
            "alerta": inst.pk in incidencias, "stock": stock.get(inst.pk), "animales": animales.get(inst.pk, [])})
    formato = formato_pedido(request)
    if formato:
        cab = [_("Instalación"), _("Código"), _("Tipo"), _("Subtipo"), _("Sede"), _("Equipo"), _("Individuos"),
               _("Último control")]
        filas = [[i.nombre, i.codigo, i.get_tipo_display(), i.get_subtipo_display(), i.sede, i.equipo,
                  i.n_individuos, timezone.localtime(i.ultimo) if i.ultimo else None] for i in instalaciones]
        if formato == "csv":
            return csv_respuesta(_("Instalaciones"), cab, filas)
        return pdf_respuesta(_("Instalaciones"), _("Instalaciones"), [Tabla(cab, filas)], request=request,
                             horizontal=True)
    from .views import Lista

    return render(request, "instalaciones/lista.html", {
        "grupos": grupos.items(), "tipo": tipo, "q": q, "tipos": Instalacion.TIPOS,
        "url_nuevo": Lista().resolver_nuevo(request)})
