"""Pesos de un vistazo: tarjetas por individuo, toma por equipo y gráficos con exportación."""
import datetime as dt
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _

from core.exportar import Grafico, Kpis, Serie, Tabla, csv_respuesta, formato_pedido, pdf_respuesta
from cuentas import ambito
from individuos.models import Individuo
from organizacion.models import Equipo

from .models import Peso, UmbralPeso

RANGOS = {"90": 90, "180": 180, "365": 365, "730": 730, "1825": 1825}


def _individuos(request):
    qs = ambito.filtrar(Individuo.objects.all(), request.user, "", "equipos_compartidos", request.empresa)
    return qs.select_related("especie", "equipo")


def estado_pesos(individuos, historial=8):
    """Por individuo: último peso, variación con el anterior, umbral vigente, alerta y los
    últimos `historial` pesos (para la minigráfica)."""
    individuos = list(individuos)
    ids = [i.pk for i in individuos]
    pesos = {}
    for p in Peso.objects.filter(individuo_id__in=ids).order_by("individuo_id", "-fecha").values(
            "individuo_id", "fecha", "peso_kg"):
        lista = pesos.setdefault(p["individuo_id"], [])
        if len(lista) < historial:
            lista.append(p)
    umbrales = {}
    for u in UmbralPeso.objects.filter(individuo_id__in=ids).order_by("individuo_id", "-desde"):
        umbrales.setdefault(u.individuo_id, u)
    hoy = timezone.localdate()
    salida = []
    for ind in individuos:
        lista = pesos.get(ind.pk, [])
        ultimo = lista[0] if lista else None
        anterior = lista[1] if len(lista) > 1 else None
        umbral = umbrales.get(ind.pk)
        alerta = None
        if ultimo and umbral:
            alerta = "bajo" if ultimo["peso_kg"] < umbral.minimo_kg else (
                "alto" if ultimo["peso_kg"] > umbral.maximo_kg else None)
        variacion = None
        if ultimo and anterior and anterior["peso_kg"]:
            variacion = (ultimo["peso_kg"] - anterior["peso_kg"]) / anterior["peso_kg"] * 100
        posicion = None
        if ultimo and umbral and umbral.maximo_kg > umbral.minimo_kg:
            posicion = max(0, min(100, int((ultimo["peso_kg"] - umbral.minimo_kg)
                                           / (umbral.maximo_kg - umbral.minimo_kg) * 100)))
        salida.append({
            "individuo": ind, "ultimo": ultimo, "anterior": anterior, "umbral": umbral, "alerta": alerta,
            "variacion": variacion, "posicion": posicion,
            "dias": (hoy - ultimo["fecha"]).days if ultimo else None,
            "serie": ",".join(str(p["peso_kg"]) for p in reversed(lista)),
        })
    return salida


def _filtros(request, qs):
    equipo = request.GET.get("equipo") or ""
    q = (request.GET.get("q") or "").strip()
    estado = request.GET.get("estado", "activo")
    if equipo.isdigit():
        qs = qs.filter(Q(equipo_id=equipo) | Q(equipos_compartidos=equipo)).distinct()
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(especie__nombre__icontains=q))
    if estado:
        qs = qs.filter(estado=estado)
    return qs.order_by("nombre"), {"equipo": equipo, "q": q, "estado": estado}


@login_required
def panel(request):
    if not request.user.puede("peso", "ver"):
        raise PermissionDenied
    individuos, filtros = _filtros(request, _individuos(request))
    datos = estado_pesos(individuos)
    solo = request.GET.get("solo") or ""
    if solo == "alertas":
        datos = [d for d in datos if d["alerta"]]
    elif solo == "sin_pesar":
        datos = [d for d in datos if d["dias"] is None or d["dias"] > 30]
    formato = formato_pedido(request)
    if formato:
        cab = [_("Individuo"), _("Especie"), _("Equipo"), _("Último peso (kg)"), _("Fecha"), _("Variación (%)"),
               _("Mínimo (kg)"), _("Máximo (kg)"), _("Estado")]
        filas = [[d["individuo"].nombre, d["individuo"].especie, d["individuo"].equipo,
                  d["ultimo"]["peso_kg"] if d["ultimo"] else None, d["ultimo"]["fecha"] if d["ultimo"] else None,
                  round(d["variacion"], 1) if d["variacion"] is not None else None,
                  d["umbral"].minimo_kg if d["umbral"] else None, d["umbral"].maximo_kg if d["umbral"] else None,
                  {"bajo": _("Bajo umbral"), "alto": _("Sobre umbral")}.get(d["alerta"], "")] for d in datos]
        titulo = _("Estado de pesos")
        if formato == "csv":
            return csv_respuesta(titulo, cab, filas)
        return pdf_respuesta(titulo, titulo, [
            Kpis([(_("Individuos"), len(datos)), (_("Fuera de umbral"), sum(1 for d in datos if d["alerta"])),
                  (_("Sin pesar en 30 días"), sum(1 for d in datos if d["dias"] is None or d["dias"] > 30))]),
            Tabla(cab, filas, anchos=[2, 2, 1.6, 1.2, 1.2, 1, 1, 1, 1.3])], request=request, horizontal=True)
    return render(request, "salud/pesos.html", {
        "datos": datos, **filtros, "solo": solo,
        "equipos": ambito.nodos_permitidos(request.user, Equipo, request.empresa),
        "n_alertas": sum(1 for d in datos if d["alerta"]),
        "n_sin_pesar": sum(1 for d in datos if d["dias"] is None or d["dias"] > 30)})


@login_required
def toma(request):
    """Pesar a todo un equipo (o a varios individuos) de una vez."""
    if not request.user.puede("peso", "crear"):
        raise PermissionDenied
    equipos = ambito.nodos_permitidos(request.user, Equipo, request.empresa)
    equipo = request.GET.get("equipo") or request.POST.get("equipo") or ""
    if not equipo and equipos:
        equipo = str(equipos[0].pk)
    individuos = _individuos(request).filter(estado="activo")
    if equipo.isdigit():
        individuos = individuos.filter(Q(equipo_id=equipo) | Q(equipos_compartidos=equipo)).distinct()
    individuos = individuos.order_by("nombre")
    fecha = parse_date(request.POST.get("fecha") or request.GET.get("fecha") or "") or timezone.localdate()
    errores = {}
    if request.method == "POST":
        nuevos = []
        for ind in individuos:
            valor = (request.POST.get(f"peso_{ind.pk}") or "").replace(",", ".").strip()
            if not valor:
                continue
            try:
                peso = Decimal(valor)
                if peso <= 0 or peso > 100000:
                    raise InvalidOperation
            except InvalidOperation:
                errores[ind.pk] = _("Peso no válido.")
                continue
            nuevos.append((ind, peso, (request.POST.get(f"notas_{ind.pk}") or "")[:200]))
        if fecha > timezone.localdate():
            errores[0] = _("La fecha no puede ser futura.")
        if not errores and nuevos:
            avisos = []
            with transaction.atomic():
                for ind, peso, notas in nuevos:
                    obj, _creado = Peso.objects.update_or_create(
                        individuo=ind, fecha=fecha,
                        defaults={"peso_kg": peso, "notas": notas, "usuario": request.user,
                                  "empresa_id": ind.empresa_id})
                    if obj.fuera_de_umbral():
                        avisos.append(ind.nombre)
            messages.success(request, _("%(n)s pesos guardados.") % {"n": len(nuevos)})
            if avisos:
                messages.warning(request, _("Fuera de umbral: %(nombres)s") % {"nombres": ", ".join(avisos)})
            return redirect(f"{request.path}?equipo={equipo}&fecha={fecha:%Y-%m-%d}")
        if not nuevos and not errores:
            messages.info(request, _("No has escrito ningún peso."))
    datos = estado_pesos(individuos)
    del_dia = dict(Peso.objects.filter(individuo__in=individuos, fecha=fecha).values_list("individuo_id", "peso_kg"))
    for d in datos:
        d["valor"] = request.POST.get(f"peso_{d['individuo'].pk}") if request.method == "POST" else \
            del_dia.get(d["individuo"].pk, "")
        d["error"] = errores.get(d["individuo"].pk)
    return render(request, "salud/pesos_toma.html", {"datos": datos, "equipos": equipos, "equipo": equipo,
                                                     "fecha": fecha, "error_general": errores.get(0)})


@login_required
def graficos(request):
    """Evolución del peso de los individuos elegidos (o de un equipo) en un rango."""
    if not request.user.puede("peso", "ver"):
        raise PermissionDenied
    hoy = timezone.localdate()
    rango = request.GET.get("rango", "365")
    desde = parse_date(request.GET.get("desde") or "") or hoy - dt.timedelta(days=RANGOS.get(rango, 365))
    hasta = parse_date(request.GET.get("hasta") or "") or hoy
    todos = _individuos(request).filter(estado="activo").order_by("nombre")
    equipo = request.GET.get("equipo") or ""
    elegidos = [int(x) for x in request.GET.getlist("individuo") if x.isdigit()]
    if elegidos:
        seleccion = todos.filter(pk__in=elegidos)
    elif equipo.isdigit():
        seleccion = todos.filter(Q(equipo_id=equipo) | Q(equipos_compartidos=equipo)).distinct()
    else:
        seleccion = todos[:6]
    seleccion = list(seleccion[:20])
    pesos = list(Peso.objects.filter(individuo__in=seleccion, fecha__range=(desde, hasta))
                 .order_by("fecha").values("individuo_id", "fecha", "peso_kg"))
    series = []
    for ind in seleccion:
        mapa = {p["fecha"]: float(p["peso_kg"]) for p in pesos if p["individuo_id"] == ind.pk}
        if mapa:
            valores = list(mapa.values())
            series.append({"id": ind.pk, "nombre": ind.nombre, "datos": [[f.isoformat(), v] for f, v in mapa.items()],
                           "min": min(valores), "max": max(valores), "ultimo": valores[-1], "primero": valores[0],
                           "n": len(valores), "cambio": (valores[-1] - valores[0]) / valores[0] * 100
                           if valores[0] else 0, "mapa": mapa})
    formato = formato_pedido(request)
    filtros = [(_("Desde"), desde.strftime("%d/%m/%Y")), (_("Hasta"), hasta.strftime("%d/%m/%Y"))]
    if formato == "csv":
        return csv_respuesta(_("Pesos"), [_("Fecha"), _("Individuo"), _("Peso (kg)")],
                             [[p["fecha"], next(i.nombre for i in seleccion if i.pk == p["individuo_id"]),
                               p["peso_kg"]] for p in pesos])
    if formato == "pdf":
        bloques = []
        # Una gráfica por individuo con sus propias fechas: cada especie tiene su escala.
        for s in series:
            propias = sorted(s["mapa"])
            bloques.append(Grafico(f"{s['nombre']} (kg)", [f.strftime("%d/%m/%y") for f in propias],
                                   [Serie(s["nombre"], [s["mapa"][f] for f in propias])], alto=150,
                                   clave=f"peso-{s['id']}"))
        bloques.append(Tabla([_("Individuo"), _("Pesajes"), _("Inicial (kg)"), _("Final (kg)"), _("Mínimo"),
                              _("Máximo"), _("Cambio (%)")],
                             [[s["nombre"], s["n"], s["primero"], s["ultimo"], s["min"], s["max"],
                               round(s["cambio"], 1)] for s in series]))
        return pdf_respuesta(_("Pesos"), _("Evolución del peso"), bloques, request=request, filtros=filtros)
    if request.GET.get("json"):
        return JsonResponse({"series": [{k: v for k, v in s.items() if k != "mapa"} for s in series]})
    return render(request, "salud/pesos_graficos.html", {
        "todos": todos, "seleccion": seleccion, "elegidos": [i.pk for i in seleccion], "series": series,
        "series_json": [{k: v for k, v in s.items() if k != "mapa"} for s in series],
        "equipo": equipo, "equipos": ambito.nodos_permitidos(request.user, Equipo, request.empresa),
        "desde": desde, "hasta": hasta, "rango": rango, "rangos": RANGOS})
