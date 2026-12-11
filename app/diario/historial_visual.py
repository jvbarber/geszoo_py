"""Historial del diario en formato visual: sesiones por individuo y día (mapa), con los
minutos de trabajo, quién ha quedado sin sesiones y el reparto entre entrenadores. La tabla
de sesiones sigue disponible en ?vista=tabla."""
import datetime as dt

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

from .models import ParticipanteSesion, SesionDiario

RANGOS = (7, 14, 30)
MAX_INDIVIDUOS = 60


def _nivel(minutos, maximo):
    if not minutos:
        return "n0"
    frac = minutos / (maximo or 1)
    return "n3" if frac > .66 else ("n2" if frac > .33 else "n1")


@login_required
def historial(request):
    u = request.user
    if not u.puede("diario", "ver"):
        raise PermissionDenied
    hoy = timezone.localdate()
    dias_rango = int(request.GET.get("dias")) if request.GET.get("dias") in {str(d) for d in RANGOS} else 14
    hasta = min(parse_date(request.GET.get("hasta") or "") or hoy, hoy)
    desde = hasta - dt.timedelta(days=dias_rango - 1)
    fechas = [desde + dt.timedelta(days=i) for i in range(dias_rango)]
    todos = (ambito.filtrar(Individuo.objects.filter(estado="activo"), u, "", "equipos_compartidos", request.empresa)
             .select_related("especie", "equipo").order_by("equipo__nombre", "nombre"))
    equipos = ambito.nodos_permitidos(u, Equipo, request.empresa)
    equipo = request.GET.get("equipo") or ""
    seleccion = todos
    if equipo.isdigit():
        seleccion = todos.filter(Q(equipo_id=equipo) | Q(equipos_compartidos=equipo)).distinct()
    elif todos.count() > MAX_INDIVIDUOS and equipos:
        equipo = str(equipos[0].pk)
        seleccion = todos.filter(Q(equipo_id=equipo) | Q(equipos_compartidos=equipo)).distinct()
    seleccion = list(seleccion[:MAX_INDIVIDUOS])
    ids = [i.pk for i in seleccion]
    sesiones = SesionDiario.objects.filter(individuo_id__in=ids, fecha__range=(desde, hasta))
    por_dia = {(r["individuo_id"], r["fecha"]): r for r in sesiones.values("individuo_id", "fecha")
               .annotate(n=Count("pk"), minutos=Sum("duracion_min"))}
    maximo = max((r["minutos"] or 0 for r in por_dia.values()), default=0)
    filas = []
    for ind in seleccion:
        celdas, total_min, total_n = [], 0, 0
        for f in fechas:
            r = por_dia.get((ind.pk, f))
            total_min += (r or {}).get("minutos") or 0
            total_n += (r or {}).get("n") or 0
            celdas.append({"fecha": f, "r": r, "nivel": _nivel((r or {}).get("minutos"), maximo),
                           "finde": f.weekday() >= 5})
        filas.append({"individuo": ind, "celdas": celdas, "minutos": total_min, "n": total_n,
                      "dias": sum(1 for c in celdas if c["r"])})
    totales_dia = [{"fecha": f, "n": sum((por_dia.get((i, f)) or {}).get("n") or 0 for i in ids),
                    "hoy": f == hoy} for f in fechas]
    entrenadores = list(ParticipanteSesion.objects.filter(sesion__in=sesiones).values(
        "personal__nombre", "personal__apellidos").annotate(n=Count("sesion", distinct=True),
                                                            minutos=Sum("sesion__duracion_min")).order_by("-n")[:12])
    max_ent = max((e["n"] for e in entrenadores), default=1)
    for e in entrenadores:
        e["nombre"] = f"{e['personal__nombre']} {e['personal__apellidos'] or ''}".strip()
        e["pct"] = round(e["n"] / max_ent * 100)
    tot = sesiones.aggregate(n=Count("pk"), minutos=Sum("duracion_min"))
    kpis = {"sesiones": tot["n"] or 0, "horas": (tot["minutos"] or 0) / 60,
            "media": round((tot["minutos"] or 0) / tot["n"]) if tot["n"] else 0,
            "sin_sesion": sum(1 for f in filas if not f["n"]), "entrenadores": len(entrenadores)}
    formato = formato_pedido(request)
    if formato == "csv":
        filas_csv = sesiones.select_related("individuo").order_by("fecha", "hora_inicio")
        return csv_respuesta(_("Historial del diario"), [_("Fecha"), _("Inicio"), _("Individuo"), _("Sesión"),
                                                         _("Duración (min)"), _("Tipo")],
                             ([s.fecha, s.hora_inicio, s.individuo.nombre, s.numero, s.duracion_min, s.tipo_sesion]
                              for s in filas_csv.iterator()))
    if formato == "pdf":
        bloques = [Kpis([(_("Sesiones"), kpis["sesiones"]), (_("Horas"), f"{kpis['horas']:.1f}"),
                         (_("Minutos por sesión"), kpis["media"]), (_("Sin sesiones"), kpis["sin_sesion"])]),
                   Tabla([_("Individuo")] + [f.strftime("%d/%m") for f in fechas] + [_("Total")],
                         [[x["individuo"].nombre] + [(c["r"]["n"] if c["r"] else "·") for c in x["celdas"]]
                          + [x["n"]] for x in filas], titulo=_("Sesiones por día"),
                         anchos=[3] + [1] * len(fechas) + [1]),
                   Tabla([_("Entrenador"), _("Sesiones"), _("Minutos")],
                         [[e["nombre"], e["n"], e["minutos"]] for e in entrenadores], titulo=_("Entrenadores"))]
        return pdf_respuesta(_("Historial del diario"), _("Historial del diario"), bloques, request=request,
                             filtros=[(_("Desde"), desde.strftime("%d/%m/%Y")), (_("Hasta"), hasta.strftime("%d/%m/%Y"))],
                             horizontal=True)
    return render(request, "diario/historial.html", {
        "filas": filas, "totales_dia": totales_dia, "kpis": kpis, "entrenadores": entrenadores, "fechas": fechas,
        "desde": desde, "hasta": hasta, "dias_rango": dias_rango, "rangos": RANGOS, "equipos": equipos,
        "equipo": equipo, "anterior": desde - dt.timedelta(days=1),
        "siguiente": min(hasta + dt.timedelta(days=dias_rango), hoy), "hay_siguiente": hasta < hoy})
