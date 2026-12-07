"""Enriquecimiento ambiental: actividades, planes y calendario automático."""
import calendar
import datetime as dt

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from core.tablas import Columna, TablaRemota
from core.vistas import CrearRegistro
from cuentas import ambito

from .forms import ActividadForm, PlanForm
from .generador import generar_para_plan
from .models import TIPOS, ActividadEnriquecimiento, PlanEnriquecimiento, SesionEnriquecimiento

COLORES = {"motriz": "blue", "sensorial": "purple", "alimentacion": "orange", "estructural": "teal",
           "cognitivo": "pink"}


class Actividades(TablaRemota):
    modelo = ActividadEnriquecimiento
    modulo = "enriquecimiento"
    titulo = gettext_lazy("Actividades de enriquecimiento")
    ascendente = True
    relacionados = ("division", "equipo")
    orden_defecto = ("tipo", "nombre")
    url_nuevo = "enriquecimiento:nueva_actividad"
    columnas = [
        Columna("nombre", gettext_lazy("Actividad"), prioridad=0),
        Columna("tipo", gettext_lazy("Tipo"), "opcion", opciones=TIPOS, prioridad=0),
        Columna("equipo__nombre", gettext_lazy("De"), valor=lambda o: o.equipo or o.division),
        Columna("duracion_min", gettext_lazy("Min"), "numero"),
        Columna("activa", gettext_lazy("Activa"), "bool"),
    ]

    def contexto(self, request):
        return {"miga": _("Enriquecimiento"), "subnav": "enriquecimiento/_nav.html"}


class NuevaActividad(CrearRegistro):
    form_class = ActividadForm
    modulo = "enriquecimiento"
    titulo = gettext_lazy("Nueva actividad de enriquecimiento")

    def guardar(self, request, form):
        obj = form.save(commit=False)
        obj.asignar_nodo(form.nodo_elegido())
        obj.guardar_versionado(usuario=request.user)
        return obj

    def url_exito(self, obj):
        return reverse("enriquecimiento:actividades")


class Planes(TablaRemota):
    modelo = PlanEnriquecimiento
    modulo = "enriquecimiento"
    titulo = gettext_lazy("Planes de enriquecimiento")
    relacionados = ("division", "equipo")
    orden_defecto = ("-fecha_inicio",)
    url_nuevo = "enriquecimiento:nuevo_plan"
    columnas = [
        Columna("nombre", gettext_lazy("Plan"), prioridad=0, enlace=lambda o: o.get_absolute_url()),
        Columna("equipo__nombre", gettext_lazy("De"), valor=lambda o: o.equipo or o.division),
        Columna("fecha_inicio", gettext_lazy("Desde"), "fecha"),
        Columna("fecha_fin", gettext_lazy("Hasta"), "fecha"),
        Columna("modo", gettext_lazy("Reparto"), "opcion", opciones=PlanEnriquecimiento.MODOS),
    ]

    def contexto(self, request):
        return {"miga": _("Enriquecimiento"), "subnav": "enriquecimiento/_nav.html"}


class NuevoPlan(CrearRegistro):
    form_class = PlanForm
    modulo = "enriquecimiento"
    titulo = gettext_lazy("Nuevo plan de enriquecimiento")

    def guardar(self, request, form):
        plan = form.save(commit=False)
        plan.asignar_nodo(form.nodo_elegido())
        plan.guardar_versionado(usuario=request.user)
        form.save_m2m()
        n = generar_para_plan(plan, usuario=request.user)
        messages.info(request, _("Calendario generado: %(n)s actividades.") % {"n": n})
        return plan


def _plan(request, pk, accion="ver"):
    if not request.user.puede("enriquecimiento", accion):
        raise PermissionDenied
    return get_object_or_404(ambito.filtrar(PlanEnriquecimiento.objects.select_related("equipo", "division"),
                                            request.user, empresa=request.empresa), pk=pk)


@login_required
def plan(request, pk):
    p = _plan(request, pk)
    hoy = timezone.localdate()
    try:
        anio, mes = int(request.GET.get("anio", 0)), int(request.GET.get("mes", 0))
        primero = dt.date(anio, mes, 1)
    except ValueError:
        primero = None
    if primero is None:
        base = min(max(hoy, p.fecha_inicio), p.fecha_fin)
        primero = base.replace(day=1)
    ultimo = primero.replace(day=calendar.monthrange(primero.year, primero.month)[1])
    sesiones = {}
    for s in (SesionEnriquecimiento.objects.filter(plan=p, fecha__range=(primero, ultimo))
              .select_related("actividad")):
        sesiones.setdefault(s.fecha, []).append(s)
    semanas = []
    for semana in calendar.Calendar(firstweekday=0).monthdatescalendar(primero.year, primero.month):
        semanas.append([{"fecha": d, "fuera": d.month != primero.month, "hoy": d == hoy,
                         "sesiones": sesiones.get(d, [])} for d in semana])
    resumen = {}
    for s in SesionEnriquecimiento.objects.filter(plan=p).select_related("actividad"):
        r = resumen.setdefault(s.actividad.get_tipo_display(), [0, 0])
        r[0] += 1
        r[1] += 1 if s.realizada else 0
    anterior = (primero - dt.timedelta(days=1)).replace(day=1)
    siguiente = ultimo + dt.timedelta(days=1)
    return render(request, "enriquecimiento/plan.html", {
        "plan": p, "semanas": semanas, "mes": primero, "anterior": anterior, "siguiente": siguiente,
        "resumen": sorted(resumen.items()), "colores": COLORES,
        "dias_semana": [dt.date(2024, 1, d).strftime("%a") for d in range(1, 8)],
        "puede_editar": request.user.puede("enriquecimiento", "editar")})


@login_required
@require_POST
def regenerar(request, pk):
    p = _plan(request, pk, "editar")
    n = generar_para_plan(p, desde=max(timezone.localdate(), p.fecha_inicio), usuario=request.user)
    messages.success(request, _("Calendario regenerado desde hoy: %(n)s actividades.") % {"n": n})
    return redirect(p.get_absolute_url())


@login_required
@require_POST
def marcar(request, pk):
    if not request.user.puede("enriquecimiento", "editar"):
        raise PermissionDenied
    s = get_object_or_404(ambito.filtrar(SesionEnriquecimiento.objects.select_related("plan"), request.user, "plan__",
                                         empresa=request.empresa), pk=pk)
    s.realizada = {"si": True, "no": False}.get(request.POST.get("realizada"))
    valor = request.POST.get("valoracion", "")
    s.valoracion = int(valor) if valor in {"1", "2", "3", "4", "5"} else s.valoracion
    s.usuario = request.user
    s.save()
    return redirect(f"{s.plan.get_absolute_url()}?anio={s.fecha.year}&mes={s.fecha.month}")
