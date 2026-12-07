"""Salud de un vistazo: panel, lesiones, registros y medicación activa en tarjetas."""
import datetime as dt

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from core.exportar import Kpis, Tabla, csv_respuesta, formato_pedido, pdf_respuesta
from core.tablas import Columna, TablaRemota
from cuentas import ambito
from individuos.models import Individuo
from organizacion.models import Equipo

from .models import AdministracionPauta, Lesion, Pauta, RegistroSalud


def _filtrar(qs, request, prefijo="individuo__"):
    return ambito.filtrar(qs, request.user, prefijo, "equipos_compartidos", request.empresa)


def _puede_algo(u):
    return any(u.puede(m, "ver") for m in ("fichas_medicas", "medicacion", "peso"))


@login_required
def panel(request):
    u = request.user
    if not _puede_algo(u):
        raise PermissionDenied
    hoy = timezone.localdate()
    ctx = {"hoy": hoy}
    individuos = _filtrar(Individuo.objects.filter(estado="activo"), request, "").select_related("especie", "equipo")
    equipo = request.GET.get("equipo") or ""
    if equipo.isdigit():
        individuos = individuos.filter(Q(equipo_id=equipo) | Q(equipos_compartidos=equipo)).distinct()
    ctx["equipo"] = equipo
    ctx["equipos"] = ambito.nodos_permitidos(u, Equipo, request.empresa)
    ids = list(individuos.values_list("pk", flat=True))
    if u.puede("fichas_medicas", "ver"):
        ctx["lesiones"] = (Lesion.objects.filter(individuo_id__in=ids, fecha_fin__isnull=True)
                           .select_related("individuo__especie").order_by("-fecha_inicio"))
        ctx["registros"] = (RegistroSalud.objects.filter(individuo_id__in=ids)
                            .select_related("individuo__especie").order_by("-fecha", "-pk")[:8])
        ctx["revisiones_30"] = RegistroSalud.objects.filter(individuo_id__in=ids,
                                                            fecha__gte=hoy - dt.timedelta(days=30)).count()
    if u.puede("medicacion", "ver"):
        adm = (AdministracionPauta.objects.filter(fecha=hoy, pauta__individuo_id__in=ids)
               .select_related("pauta__individuo__especie", "pauta__producto").order_by("pauta__individuo__nombre",
                                                                                        "numero"))
        ctx["administraciones"] = adm
        ctx["adm_hechas"] = sum(1 for a in adm if a.administrada is not None)
        ctx["n_pautas"] = Pauta.objects.filter(individuo_id__in=ids, estado="activa").count()
    if u.puede("peso", "ver"):
        from .pesos import estado_pesos

        ctx["pesos_alerta"] = [e for e in estado_pesos(individuos) if e["alerta"]][:8]
    ctx["individuos"] = individuos.order_by("nombre")
    return render(request, "salud/panel.html", ctx)


class Lesiones(TablaRemota):
    modelo = Lesion
    modulo = "fichas_medicas"
    titulo = gettext_lazy("Lesiones")
    prefijo = "individuo__"
    compartidos = "equipos_compartidos"
    relacionados = ("individuo__especie",)
    orden_defecto = ("-fecha_inicio",)
    columnas = [
        Columna("fecha_inicio", gettext_lazy("Fecha"), "fecha", prioridad=0,
                enlace=lambda o: reverse("salud:lesion", args=[o.pk])),
        Columna("individuo__nombre", gettext_lazy("Individuo"), prioridad=0,
                enlace=lambda o: reverse("individuos:ficha", args=[o.individuo_id]) + "#salud"),
        Columna("individuo__especie__nombre", gettext_lazy("Especie")),
        Columna("zona", gettext_lazy("Zona")),
        Columna("gravedad", gettext_lazy("Gravedad"), "opcion", opciones=Lesion.GRAVEDAD),
        Columna("causa", gettext_lazy("Causa")),
        Columna("fecha_fin", gettext_lazy("Alta"), "fecha"),
    ]

    def contexto(self, request):
        return {"miga": _("Salud"), "subnav": "salud/_nav.html"}


class Registros(TablaRemota):
    modelo = RegistroSalud
    modulo = "fichas_medicas"
    titulo = gettext_lazy("Registros de salud")
    prefijo = "individuo__"
    compartidos = "equipos_compartidos"
    relacionados = ("individuo__especie",)
    orden_defecto = ("-fecha",)
    columnas = [
        Columna("fecha", gettext_lazy("Fecha"), "fecha", prioridad=0),
        Columna("individuo__nombre", gettext_lazy("Individuo"), prioridad=0,
                enlace=lambda o: reverse("individuos:ficha", args=[o.individuo_id]) + "#salud"),
        Columna("tipo", gettext_lazy("Tipo"), "opcion", opciones=RegistroSalud.TIPOS),
        Columna("titulo", gettext_lazy("Título")),
        Columna("resultado", gettext_lazy("Resultado")),
        Columna("veterinario", gettext_lazy("Veterinario")),
    ]

    def contexto(self, request):
        return {"miga": _("Salud"), "subnav": "salud/_nav.html"}


@login_required
def medicacion(request):
    """Medicación y suplementación activas en tarjetas por individuo, con lo de hoy."""
    u = request.user
    if not u.puede("medicacion", "ver"):
        raise PermissionDenied
    hoy = timezone.localdate()
    pautas = _filtrar(Pauta.objects.filter(estado="activa"), request).select_related(
        "individuo__especie", "individuo__equipo", "producto").order_by("individuo__nombre", "producto__nombre")
    tipo = request.GET.get("tipo") or ""
    if tipo in dict(Pauta.TIPOS):
        pautas = pautas.filter(tipo=tipo)
    q = (request.GET.get("q") or "").strip()
    if q:
        pautas = pautas.filter(Q(individuo__nombre__icontains=q) | Q(producto__nombre__icontains=q))
    formato = formato_pedido(request)
    if formato:
        cab = [_("Individuo"), _("Tipo"), _("Producto"), _("Vía"), _("Pauta"), _("Con la toma"), _("Inicio"),
               _("Fin"), _("Motivo"), _("Prescrito por")]
        filas = [[p.individuo.nombre, p.get_tipo_display(), p.producto.nombre, p.get_via_display(), p.pauta_texto,
                  p.toma, p.fecha_inicio, p.fecha_fin, p.motivo, p.prescrito_por] for p in pautas]
        titulo = _("Medicación y suplementación activas")
        if formato == "csv":
            return csv_respuesta(titulo, cab, filas)
        return pdf_respuesta(titulo, titulo, [Kpis([(_("Pautas activas"), len(filas)),
                                                     (_("Individuos"), len({f[0] for f in filas}))]),
                                              Tabla(cab, filas, anchos=[2, 1.4, 2, 1, 2.4, 1.2, 1.2, 1.2, 2, 1.6])],
                             request=request, horizontal=True,
                             filtros=[(_("Tipo"), dict(Pauta.TIPOS).get(tipo, "")), (_("Buscar"), q)])
    adm = {}
    for a in AdministracionPauta.objects.filter(fecha=hoy, pauta__in=pautas):
        adm.setdefault(a.pauta_id, []).append(a)
    grupos = {}
    for p in pautas:
        p.hoy = sorted(adm.get(p.pk, []), key=lambda a: a.numero)
        p.dias_restantes = (p.fecha_fin - hoy).days if p.fecha_fin else None
        grupos.setdefault(p.individuo, []).append(p)
    return render(request, "salud/medicacion.html", {
        "grupos": grupos.items(), "tipo": tipo, "q": q, "tipos": Pauta.TIPOS, "hoy": hoy,
        "n_pautas": sum(len(v) for v in grupos.values()),
        "pendientes": sum(1 for v in adm.values() for a in v if a.administrada is None)})
