"""Individuos: listado, ficha con pestañas, alta, edición con bloqueo, foto y gráficos."""
import datetime as dt
import mimetypes

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from core.models import HistorialCambio
from core.tablas import Columna, TablaRemota
from core.vistas import CrearRegistro
from cuentas import ambito
from edicion.vistas import VistaEdicionBloqueada

from .forms import IdentificacionForm, IndividuoForm, individuos_visibles
from .models import Especie, Identificacion, Individuo, MovimientoIndividuo


def obtener(request, pk, accion="ver", modulo="individuos"):
    if not request.user.puede(modulo, accion):
        raise PermissionDenied
    return get_object_or_404(individuos_visibles(request.user, request.empresa).select_related(
        "especie", "equipo", "instalacion", "sede", "division", "departamento"), pk=pk)


class Lista(TablaRemota):
    modelo = Individuo
    modulo = "individuos"
    titulo = gettext_lazy("Individuos")
    compartidos = "equipos_compartidos"
    relacionados = ("especie", "equipo", "instalacion")
    orden_defecto = ("nombre",)
    url_nuevo = "individuos:nuevo"
    columnas = [
        Columna("nombre", gettext_lazy("Nombre"), enlace=lambda o: o.get_absolute_url(), prioridad=0),
        Columna("especie__nombre", gettext_lazy("Especie"), prioridad=0),
        Columna("sexo", gettext_lazy("Sexo"), "opcion", opciones=Individuo.SEXOS),
        Columna("fecha_nacimiento", gettext_lazy("Nacimiento"), "fecha"),
        Columna("equipo__nombre", gettext_lazy("Equipo")),
        Columna("instalacion__nombre", gettext_lazy("Instalación")),
        Columna("estado", gettext_lazy("Estado"), "opcion", opciones=Individuo.ESTADOS),
    ]

    def contexto(self, request):
        return {"miga": _("Animales"), "acciones_extra": [
            {"url": reverse("individuos:lista"), "texto": _("Ver como tarjetas"), "icono": "ti-layout-grid"}]}

    def get(self, request, *args, **kwargs):
        if request.GET.get("json") or request.GET.get("vista") == "tabla":
            return super().get(request, *args, **kwargs)
        return self.tarjetas(request)

    def tarjetas(self, request):
        """Vista por defecto: rejilla de tarjetas con foto, filtros sencillos y avisos."""
        from django.core.paginator import Paginator
        from django.db.models import Exists, OuterRef

        from organizacion.models import Equipo
        from salud.models import Lesion, Pauta

        self.comprobar(request)
        qs = self.base(request).select_related("especie", "equipo").distinct()
        q = (request.GET.get("q") or "").strip()
        grupo = request.GET.get("grupo") or ""
        equipo = request.GET.get("equipo") or ""
        estado = request.GET.get("estado", "activo")
        if q:
            qs = qs.filter(Q(nombre__icontains=q) | Q(especie__nombre__icontains=q) |
                           Q(especie__nombre_cientifico__icontains=q) | Q(identificaciones__valor__icontains=q))
        if grupo:
            qs = qs.filter(especie__grupo=grupo)
        if equipo.isdigit():
            qs = qs.filter(Q(equipo_id=equipo) | Q(equipos_compartidos=equipo))
        if estado:
            qs = qs.filter(estado=estado)
        qs = qs.annotate(
            con_pauta=Exists(Pauta.objects.filter(individuo=OuterRef("pk"), estado="activa")),
            con_lesion=Exists(Lesion.objects.filter(individuo=OuterRef("pk"), fecha_fin__isnull=True)),
        ).order_by("nombre")
        pagina = Paginator(qs, 48).get_page(request.GET.get("pagina"))
        parametros = request.GET.copy()
        parametros.pop("pagina", None)
        return render(request, "individuos/lista.html", {
            "pagina": pagina, "q": q, "grupo": grupo, "equipo": equipo, "estado": estado,
            "grupos": Especie.GRUPOS, "estados": Individuo.ESTADOS,
            "equipos": ambito.nodos_permitidos(request.user, Equipo, request.empresa),
            "url_nuevo": self.resolver_nuevo(request), "parametros": parametros.urlencode()})


class Nuevo(CrearRegistro):
    form_class = IndividuoForm
    modulo = "individuos"
    titulo = gettext_lazy("Nuevo individuo")

    def guardar(self, request, form):
        obj = super().guardar(request, form)
        MovimientoIndividuo.objects.create(individuo=obj, tipo="alta", hacia=str(obj.equipo), usuario=request.user)
        return obj


class Editar(VistaEdicionBloqueada):
    recurso = "individuo"
    form_class = IndividuoForm

    def get_objeto(self, request, pk):
        obj = obtener(request, pk, "editar")
        self._antes = (obj.equipo_id, str(obj.equipo), obj.instalacion_id, str(obj.instalacion or ""),
                       obj.estado, obj.get_estado_display())
        return obj

    def get_form_kwargs(self, request, objeto):
        return {"usuario": request.user, "empresa": objeto.empresa}

    def antes_de_guardar(self, request, objeto, form):
        equipo_id, equipo, inst_id, inst, estado, estado_txt = self._antes
        cambios = []
        if objeto.equipo_id != equipo_id:
            cambios.append(("equipo", equipo, str(objeto.equipo)))
        if objeto.instalacion_id != inst_id:
            cambios.append(("instalacion", inst, str(objeto.instalacion or "")))
        if objeto.estado != estado:
            cambios.append(("estado", estado_txt, objeto.get_estado_display()))
        self._cambios = cambios

    def despues_de_guardar(self, request, objeto, form):
        for tipo, desde, hacia in self._cambios:
            MovimientoIndividuo.objects.create(individuo=objeto, tipo=tipo, desde=desde, hacia=hacia,
                                               usuario=request.user)


@login_required
def ficha(request, pk):
    from alimentacion.models import Dieta
    from salud.models import Lesion, Pauta, Peso, UmbralPeso

    ind = obtener(request, pk)
    u = request.user
    hoy = timezone.localdate()
    ctx = {"ind": ind, "hoy": hoy, "identificaciones": ind.identificaciones.select_related("tipo"),
           "form_identificacion": IdentificacionForm(empresa=ind.empresa) if u.puede("individuos", "editar") else None}
    if u.puede("dietas", "ver"):
        ctx["dieta"] = Dieta.vigente(ind, hoy)
        ctx["dietas"] = ind.dietas.all()[:30]
    if u.puede("peso", "ver"):
        ctx["ultimo_peso"] = Peso.objects.filter(individuo=ind).first()
        ctx["umbral"] = UmbralPeso.objects.filter(individuo=ind, desde__lte=hoy).first()
        ctx["pesos"] = Peso.objects.filter(individuo=ind)[:15]
    if u.puede("fichas_medicas", "ver"):
        ctx["ficha_medica"] = getattr(ind, "ficha_medica", None)
        ctx["registros_salud"] = ind.registros_salud.all()[:20]
        ctx["lesiones"] = ind.lesiones.prefetch_related("seguimientos")[:20]
        ctx["lesiones_abiertas"] = Lesion.objects.filter(individuo=ind, fecha_fin__isnull=True).count()
    if u.puede("medicacion", "ver"):
        ctx["pautas_activas"] = Pauta.objects.filter(individuo=ind, estado="activa").select_related("producto")
        ctx["pautas_historial"] = (Pauta.objects.filter(individuo=ind).exclude(estado="activa")
                                   .select_related("producto")[:30])
    if u.puede("diario", "ver"):
        from diario.models import SesionDiario

        ctx["sesiones_diario"] = (SesionDiario.objects.filter(individuo=ind)
                                  .prefetch_related("participantes__personal", "valores__comportamiento")
                                  .order_by("-fecha", "-hora_inicio")[:15])
        ctx["sesiones_7d"] = SesionDiario.objects.filter(individuo=ind, fecha__gt=hoy - dt.timedelta(days=7)).count()
    ctx["movimientos"] = ind.movimientos.select_related("usuario")[:50]
    ctx["cambios"] = HistorialCambio.objects.filter(
        content_type__app_label="individuos", content_type__model="individuo", objeto_id=ind.pk
    ).select_related("usuario")[:30]
    alertas = []
    if ctx.get("ultimo_peso") and ctx["ultimo_peso"].fuera_de_umbral():
        alertas.append(_("El último peso está fuera del umbral establecido."))
    if ctx.get("lesiones_abiertas"):
        alertas.append(_("Tiene %(n)s lesión(es) en seguimiento.") % {"n": ctx["lesiones_abiertas"]})
    ctx["alertas"] = alertas
    return render(request, "individuos/ficha.html", ctx)


@login_required
def foto(request, pk):
    """Entrega la foto tras comprobar que el usuario puede ver el individuo."""
    ind = obtener(request, pk)
    if not ind.foto:
        raise Http404
    tipo = mimetypes.guess_type(ind.foto.name)[0] or "application/octet-stream"
    respuesta = FileResponse(ind.foto.open("rb"), content_type=tipo)
    respuesta["Cache-Control"] = "private, max-age=3600"
    return respuesta


@login_required
@require_POST
def nueva_identificacion(request, pk):
    ind = obtener(request, pk, "editar")
    form = IdentificacionForm(request.POST, empresa=ind.empresa)
    if form.is_valid():
        obj = form.save(commit=False)
        obj.individuo = ind
        obj.save()
        messages.success(request, _("Identificación añadida."))
    else:
        messages.error(request, _("Revisa la identificación: %(e)s") % {"e": form.errors.as_text()})
    return redirect(ind.get_absolute_url())


@login_required
@require_POST
def borrar_identificacion(request, pk, id_pk):
    ind = obtener(request, pk, "editar")
    get_object_or_404(Identificacion, pk=id_pk, individuo=ind).delete()
    messages.success(request, _("Identificación eliminada."))
    return redirect(ind.get_absolute_url())


@login_required
def graficos(request, pk):
    """Datos de los gráficos de la ficha: peso, kcal diarias y composición de la dieta."""
    from alimentacion.models import Dieta, RegistroAlimentacion
    from salud.models import Peso, UmbralPeso

    ind = obtener(request, pk)
    try:
        dias = min(max(int(request.GET.get("dias", 365)), 7), 3650)
    except ValueError:
        dias = 365
    desde = timezone.localdate() - dt.timedelta(days=dias)
    datos = {}
    if request.user.puede("peso", "ver"):
        datos["peso"] = [[p.fecha.isoformat(), float(p.peso_kg)] for p in
                         Peso.objects.filter(individuo=ind, fecha__gte=desde).order_by("fecha")]
        umbral = UmbralPeso.objects.filter(individuo=ind).first()
        if umbral:
            datos["umbral"] = [float(umbral.minimo_kg), float(umbral.maximo_kg)]
    if request.user.puede("alimentacion", "ver"):
        pautado = ExpressionWrapper(F("pautado_g") * F("alimento__kcal_kg") / 1000,
                                    output_field=DecimalField(max_digits=12, decimal_places=2))
        filas = (RegistroAlimentacion.objects.filter(individuo=ind, fecha__gte=desde).values("fecha")
                 .annotate(consumidas=Sum("kcal"), pautadas=Sum(pautado)).order_by("fecha"))
        datos["kcal"] = [[f["fecha"].isoformat(), float(f["consumidas"] or 0), float(f["pautadas"] or 0)]
                         for f in filas]
    if request.user.puede("dietas", "ver"):
        dieta = Dieta.vigente(ind, timezone.localdate())
        if dieta:
            composicion = {}
            for linea in dieta.lineas():
                c = composicion.setdefault(linea.alimento.nombre, [0.0, 0.0])
                c[0] += float(linea.gramos)
                c[1] += float(linea.kcal or 0)
            datos["dieta"] = [[k, round(v[0]), round(v[1])] for k, v in sorted(composicion.items())]
        datos["historial_dietas"] = [[d.fecha_inicio.isoformat(), float(d.total_kcal), float(d.total_gramos)]
                                     for d in ind.dietas.filter(fecha_inicio__gte=desde - dt.timedelta(days=365))
                                     .order_by("fecha_inicio").prefetch_related("tomas__lineas__alimento")]
    return JsonResponse(datos)


def url_ficha(pestana):
    return lambda o: reverse("individuos:ficha", args=[o.pk]) + f"#{pestana}"
