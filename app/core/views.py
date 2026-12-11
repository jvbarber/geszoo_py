import datetime as dt

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from cuentas import ambito


@never_cache
def salud(request):
    """Healthcheck de Docker: no toca la BD ni necesita sesión."""
    return HttpResponse("ok", content_type="text/plain")


@login_required
def inicio(request):
    """Panel: indicadores del ámbito del usuario y avisos del día."""
    u, empresa = request.user, request.empresa
    hoy = timezone.localdate()
    ctx = {"hoy": hoy}
    if u.es_admin_global and empresa is None:
        from organizacion.models import Empresa

        ctx["empresas"] = Empresa.objects.annotate(n=Count("usuarios")).order_by("nombre")
        return render(request, "core/inicio.html", ctx)
    if u.puede("individuos", "ver"):
        from individuos.models import Individuo

        individuos = ambito.filtrar(Individuo.objects.filter(estado="activo"), u, compartidos="equipos_compartidos",
                                    empresa=empresa)
        ctx["n_individuos"] = individuos.count()
        ctx["por_especie"] = (individuos.values("especie__nombre").annotate(n=Count("pk", distinct=True))
                              .order_by("-n")[:8])
    if u.puede("diario", "ver"):
        from diario.models import SesionDiario
        from individuos.models import Individuo as Ind
        from organizacion.models import Equipo

        equipos = ambito.nodos_permitidos(u, Equipo, empresa).select_related("departamento")[:12]
        progreso = []
        for e in equipos:
            ids = set(Ind.objects.filter(equipo=e, estado="activo").values_list("pk", flat=True))
            if not ids:
                continue
            hechos = set(SesionDiario.objects.filter(fecha=hoy, individuo_id__in=ids)
                         .values_list("individuo_id", flat=True))
            progreso.append({"equipo": e, "total": len(ids), "hechos": len(hechos),
                             "pct": round(100 * len(hechos) / len(ids))})
        ctx["diario_equipos"] = progreso
        ctx["sesiones_hoy"] = ambito.filtrar(SesionDiario.objects.filter(fecha=hoy), u,
                                             compartidos="individuo__equipos_compartidos", empresa=empresa).count()
    if u.puede("alimentacion", "ver"):
        from alimentacion.models import RegistroAlimentacion

        q = ambito.filtrar(RegistroAlimentacion.objects.filter(fecha=hoy), u, "individuo__", "equipos_compartidos",
                           empresa)
        total = q.count()
        ctx["hoja_total"], ctx["hoja_hecho"] = total, q.filter(consumido_g__isnull=False).count()
        ctx["hoja_pct"] = round(100 * ctx["hoja_hecho"] / total) if total else 0
        from alimentacion.analisis import resumen_panel
        from individuos.models import Individuo as IndConsumo

        ctx["consumo"] = resumen_panel(request, ambito.filtrar(
            IndConsumo.objects.filter(estado="activo"), u, "", "equipos_compartidos", empresa)
            .select_related("especie", "equipo").order_by("nombre"))
    if u.puede("medicacion", "ver"):
        from salud.models import AdministracionPauta, Pauta

        ctx["n_pautas"] = ambito.filtrar(Pauta.objects.filter(estado="activa"), u, "individuo__",
                                         "equipos_compartidos", empresa).count()
        ctx["administraciones_pendientes"] = ambito.filtrar(
            AdministracionPauta.objects.filter(fecha=hoy, administrada__isnull=True), u, "pauta__individuo__",
            "equipos_compartidos", empresa).count()
    if u.puede("fichas_medicas", "ver"):
        from salud.models import Lesion

        ctx["lesiones"] = (ambito.filtrar(Lesion.objects.filter(fecha_fin__isnull=True), u, "individuo__",
                                          "equipos_compartidos", empresa).select_related("individuo")[:10])
    if u.puede("peso", "ver"):
        from salud.models import Peso

        recientes = (ambito.filtrar(Peso.objects.filter(fecha__gte=hoy - dt.timedelta(days=8)), u, "individuo__",
                                    "equipos_compartidos", empresa).select_related("individuo")
                     .order_by("individuo_id", "-fecha").distinct("individuo_id"))
        ctx["alertas_peso"] = [(p, p.fuera_de_umbral()) for p in recientes if p.fuera_de_umbral()][:10]
    if u.puede("controles", "ver"):
        from instalaciones.models import Control

        ctx["controles_alerta"] = (ambito.filtrar(Control.objects.filter(
            fecha_hora__date__gte=hoy - dt.timedelta(days=1), incidencias__gt=0), u, "instalacion__",
            empresa=empresa, ascendente=True).select_related("instalacion").order_by("-fecha_hora")[:10])
    if u.puede("enriquecimiento", "ver"):
        from enriquecimiento.models import SesionEnriquecimiento

        ctx["enriquecimiento_hoy"] = (ambito.filtrar(SesionEnriquecimiento.objects.filter(fecha=hoy), u, "plan__",
                                                     empresa=empresa).select_related("actividad", "plan")[:12])
    return render(request, "core/inicio.html", ctx)


def error_403(request, exception=None):
    return render(request, "errores/403.html", status=403)


def error_404(request, exception=None):
    return render(request, "errores/404.html", status=404)


def error_500(request):
    """Página de error con el código que identifica el registro (seguridad.RegistroError)."""
    from django.template import loader

    try:
        html = loader.render_to_string("errores/500.html", {"codigo": getattr(request, "error_uuid", "")},
                                       request=request)
    except Exception:   # si falla la plantilla, al menos el código
        html = f"<h1>Error</h1><p>{getattr(request, 'error_uuid', '')}</p>"
    from django.http import HttpResponseServerError

    return HttpResponseServerError(html)
