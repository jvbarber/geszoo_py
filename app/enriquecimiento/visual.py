"""Enriquecimiento de un vistazo: calendario de todo lo planificado, registro del día y
vista por individuo, con exportación."""
import calendar
import datetime as dt

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import formats, timezone
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _

from core.exportar import Grafico, Kpis, Serie, Tabla, csv_respuesta, formato_pedido, pdf_respuesta
from cuentas import ambito
from individuos.models import Individuo
from organizacion.models import Equipo

from .models import TIPOS, SesionEnriquecimiento

COLOR_TIPO = {"motriz": "#1c7ed6", "sensorial": "#ae3ec9", "alimentacion": "#f76707", "estructural": "#0ca678",
              "cognitivo": "#d6336c"}
ICONO_TIPO = {"motriz": "ti-run", "sensorial": "ti-ear", "alimentacion": "ti-apple", "estructural": "ti-building-arch",
              "cognitivo": "ti-puzzle"}


def _exigir(u, accion="ver"):
    if not u.puede("enriquecimiento", accion):
        raise PermissionDenied


def _sesiones(request):
    return ambito.filtrar(SesionEnriquecimiento.objects.select_related("actividad", "plan__equipo", "plan__division"),
                          request.user, "plan__", empresa=request.empresa)


def _filtro_equipo(request, qs):
    equipo = request.GET.get("equipo") or ""
    if equipo.isdigit():
        e = Equipo.objects.filter(pk=equipo).select_related("departamento__division").first()
        if e is not None:
            qs = qs.filter(Q(plan__equipo=e) | Q(plan__equipo__isnull=True, plan__division=e.departamento.division))
    return qs, equipo


def _contexto_comun(request):
    return {"equipos": ambito.nodos_permitidos(request.user, Equipo, request.empresa), "tipos": TIPOS,
            "colores": COLOR_TIPO, "iconos": ICONO_TIPO}


@login_required
def calendario(request):
    """Calendario mensual con todas las actividades planificadas (de todos los planes)."""
    _exigir(request.user)
    hoy = timezone.localdate()
    try:
        primero = dt.date(int(request.GET.get("anio")), int(request.GET.get("mes")), 1)
    except (TypeError, ValueError):
        primero = hoy.replace(day=1)
    ultimo = primero.replace(day=calendar.monthrange(primero.year, primero.month)[1])
    qs, equipo = _filtro_equipo(request, _sesiones(request).filter(fecha__range=(primero, ultimo)))
    tipo = request.GET.get("tipo") or ""
    if tipo in dict(TIPOS):
        qs = qs.filter(actividad__tipo=tipo)
    qs = qs.order_by("fecha", "plan__nombre", "orden")
    formato = formato_pedido(request)
    if formato:
        cab = [_("Fecha"), _("Plan"), _("Equipo / división"), _("Actividad"), _("Tipo"), _("Realizada"),
               _("Respuesta (1-5)"), _("Notas")]
        filas = [[s.fecha, s.plan.nombre, s.plan.equipo or s.plan.division, s.actividad.nombre,
                  s.actividad.get_tipo_display(), s.realizada, s.valoracion, s.notas] for s in qs]
        titulo = _("Enriquecimiento de %(mes)s") % {"mes": formats.date_format(primero, "YEAR_MONTH_FORMAT")}
        if formato == "csv":
            return csv_respuesta(titulo, cab, filas)
        por_tipo = {}
        for s in qs:
            par = por_tipo.setdefault(s.actividad.tipo, [0, 0])
            par[0] += 1
            par[1] += 1 if s.realizada else 0
        etiquetas = [str(n) for c, n in TIPOS]
        return pdf_respuesta(titulo, titulo, [
            Kpis([(_("Planificadas"), len(filas)), (_("Realizadas"), sum(1 for f in filas if f[5])),
                  (_("Sin marcar"), sum(1 for s in qs if s.realizada is None and s.fecha <= hoy))]),
            Grafico(_("Por tipo"), etiquetas, [Serie(_("Planificadas"), [por_tipo.get(c, [0, 0])[0] for c, n in TIPOS],
                                                     "#c9dedb"),
                                               Serie(_("Realizadas"), [por_tipo.get(c, [0, 0])[1] for c, n in TIPOS],
                                                     "#0d8078")], tipo="barras", alto=150),
            Tabla(cab, filas, anchos=[1, 2, 1.6, 2.2, 1.2, 0.9, 0.9, 2])], request=request, horizontal=True)
    por_dia = {}
    for s in qs:
        por_dia.setdefault(s.fecha, []).append(s)
    semanas = [[{"fecha": d, "fuera": d.month != primero.month, "hoy": d == hoy, "pasado": d < hoy,
                 "sesiones": por_dia.get(d, [])} for d in semana]
               for semana in calendar.Calendar(firstweekday=0).monthdatescalendar(primero.year, primero.month)]
    total = qs.count()
    hechas = qs.filter(realizada=True).count()
    return render(request, "enriquecimiento/calendario.html", {
        **_contexto_comun(request), "semanas": semanas, "mes": primero, "equipo": equipo, "tipo": tipo,
        "anterior": (primero - dt.timedelta(days=1)).replace(day=1), "siguiente": ultimo + dt.timedelta(days=1),
        "dias_semana": [formats.date_format(dt.date(2024, 1, d), "D") for d in range(1, 8)],
        "total": total, "hechas": hechas, "pendientes": qs.filter(realizada__isnull=True, fecha__lt=hoy).count(),
        "hoy": hoy})


@login_required
def dia(request):
    """Registro del día: marcar cada actividad como hecha o no, con la respuesta y notas."""
    _exigir(request.user)
    fecha = parse_date(request.GET.get("fecha") or request.POST.get("fecha") or "") or timezone.localdate()
    qs, equipo = _filtro_equipo(request, _sesiones(request).filter(fecha=fecha))
    if request.method == "POST":
        _exigir(request.user, "editar")
        cambios = 0
        with transaction.atomic():
            for s in qs.select_for_update(of=("self",)):
                hecha = request.POST.get(f"realizada_{s.pk}")
                if hecha is None:
                    continue
                valor = request.POST.get(f"valoracion_{s.pk}", "")
                nuevo = ({"si": True, "no": False}.get(hecha), int(valor) if valor in {"1", "2", "3", "4", "5"} else None,
                         (request.POST.get(f"notas_{s.pk}") or "")[:250])
                if nuevo != (s.realizada, s.valoracion, s.notas):
                    s.realizada, s.valoracion, s.notas = nuevo
                    s.usuario = request.user
                    s.save()
                    cambios += 1
        messages.success(request, _("Enriquecimiento del día guardado (%(n)s cambios).") % {"n": cambios})
        return redirect(f"{request.path}?fecha={fecha:%Y-%m-%d}&equipo={equipo}")
    grupos = {}
    for s in qs.order_by("plan__nombre", "orden"):
        grupos.setdefault(s.plan, []).append(s)
    total = sum(len(v) for v in grupos.values())
    hechas = sum(1 for v in grupos.values() for s in v if s.realizada is not None)
    return render(request, "enriquecimiento/dia.html", {
        **_contexto_comun(request), "fecha": fecha, "equipo": equipo, "grupos": grupos.items(),
        "anterior": fecha - dt.timedelta(days=1), "siguiente": fecha + dt.timedelta(days=1),
        "hoy": timezone.localdate(), "total": total, "hechas": hechas,
        "pct": round(hechas / total * 100) if total else 0,
        "puede_editar": request.user.puede("enriquecimiento", "editar")})


def sesiones_de_individuo(individuo):
    """Actividades que le tocan a un individuo: las de los planes que lo nombran y las de
    los planes de su equipo o de su división que no se limitan a individuos concretos."""
    division_id = individuo.division_id
    return (SesionEnriquecimiento.objects.filter(
        Q(plan__individuos=individuo) |
        Q(plan__individuos__isnull=True) & (Q(plan__equipo_id=individuo.equipo_id) |
                                             Q(plan__equipo__isnull=True, plan__division_id=division_id)))
            .select_related("actividad", "plan").distinct())


@login_required
def por_individuo(request, pk=None):
    _exigir(request.user)
    individuos = (ambito.filtrar(Individuo.objects.filter(estado="activo"), request.user, "", "equipos_compartidos",
                                 request.empresa).select_related("especie", "equipo").order_by("nombre"))
    if pk is None:
        return render(request, "enriquecimiento/individuos.html", {**_contexto_comun(request),
                                                                   "individuos": individuos})
    ind = get_object_or_404(individuos, pk=pk)
    hoy = timezone.localdate()
    dias = int(request.GET.get("dias") or 90) if (request.GET.get("dias") or "90").isdigit() else 90
    desde = hoy - dt.timedelta(days=dias)
    qs = sesiones_de_individuo(ind)
    pasadas = qs.filter(fecha__range=(desde, hoy)).order_by("-fecha", "orden")
    proximas = qs.filter(fecha__gt=hoy, fecha__lte=hoy + dt.timedelta(days=14)).order_by("fecha", "orden")
    por_tipo = {c: {"nombre": n, "total": 0, "hechas": 0, "media": None, "color": COLOR_TIPO[c],
                    "icono": ICONO_TIPO[c]} for c, n in TIPOS}
    for fila in pasadas.order_by().values("actividad__tipo").annotate(
            total=Count("pk", distinct=True), hechas=Count("pk", filter=Q(realizada=True), distinct=True),
            media=Avg("valoracion")):
        t = por_tipo[fila["actividad__tipo"]]
        t.update(total=fila["total"], hechas=fila["hechas"], media=fila["media"])
        t["pct"] = round(fila["hechas"] / fila["total"] * 100) if fila["total"] else 0
    top = list(pasadas.order_by().filter(valoracion__isnull=False).values("actividad__nombre", "actividad__tipo")
               .annotate(media=Avg("valoracion"), n=Count("pk", distinct=True)).filter(n__gte=2).order_by("-media")[:6])
    formato = formato_pedido(request)
    if formato:
        cab = [_("Fecha"), _("Plan"), _("Actividad"), _("Tipo"), _("Realizada"), _("Respuesta (1-5)"), _("Notas")]
        filas = [[s.fecha, s.plan.nombre, s.actividad.nombre, s.actividad.get_tipo_display(), s.realizada,
                  s.valoracion, s.notas] for s in pasadas]
        titulo = _("Enriquecimiento de %(nombre)s") % {"nombre": ind.nombre}
        if formato == "csv":
            return csv_respuesta(titulo, cab, filas)
        return pdf_respuesta(titulo, titulo, [
            Kpis([(_("Actividades"), sum(t["total"] for t in por_tipo.values())),
                  (_("Realizadas"), sum(t["hechas"] for t in por_tipo.values()))]),
            Grafico(_("Por tipo"), [t["nombre"] for t in por_tipo.values()],
                    [Serie(_("Planificadas"), [t["total"] for t in por_tipo.values()], "#c9dedb"),
                     Serie(_("Realizadas"), [t["hechas"] for t in por_tipo.values()], "#0d8078")],
                    tipo="barras", alto=150),
            Tabla(cab, filas, anchos=[1, 2, 2.2, 1.2, 0.9, 0.9, 2.4])], request=request,
            filtros=[(_("Últimos días"), dias), (_("Especie"), ind.especie)])
    return render(request, "enriquecimiento/individuo.html", {
        **_contexto_comun(request), "ind": ind, "pasadas": pasadas[:60], "proximas": proximas,
        "por_tipo": por_tipo.values(), "top": top, "dias": dias, "hoy": hoy})
