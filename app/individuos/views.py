"""Individuos: listado, ficha con pestañas, alta, edición con bloqueo, foto y gráficos."""
import datetime as dt
import mimetypes

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import DecimalField, ExpressionWrapper, F, Sum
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
from core.vistas_individuo import CrearDeIndividuo
from edicion.vistas import VistaEdicionBloqueada

from .forms import IdentificacionForm, IndividuoForm, individuos_visibles
from .models import FotoRegistro, Identificacion, Individuo, MovimientoIndividuo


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
        return {"miga": _("Animales")}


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
    if u.puede("observaciones", "ver"):
        ctx["observaciones"] = ind.observaciones.select_related("usuario").prefetch_related("fotos")[:30]
    if u.puede("actividades", "ver") or u.puede("entrenamientos", "ver"):
        ctx["participaciones"] = (ind.participaciones.select_related("sesion__tipo")
                                  .prefetch_related("evaluaciones__conducta").order_by("-sesion__fecha")[:20])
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
def foto_registro(request, pk):
    """Foto de una lesión, seguimiento u observación: se entrega tras comprobar que el
    usuario ve el individuo y tiene permiso de consulta del módulo correspondiente."""
    foto = get_object_or_404(FotoRegistro.objects.select_related("individuo"), pk=pk)
    obtener(request, foto.individuo_id, "ver", foto.modulo)
    respuesta = FileResponse(foto.imagen.open("rb"), content_type="image/jpeg")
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


class NuevaObservacion(CrearDeIndividuo):
    modulo = "observaciones"
    pestana = "observaciones"
    titulo = gettext_lazy("Nueva observación")

    @property
    def form_class(self):
        from .forms import ObservacionForm

        return ObservacionForm

    def get_initial(self, request):
        return {"fecha_hora": timezone.localtime().replace(second=0, microsecond=0)}

    def despues(self, request, obj):
        archivo = request.FILES.get("foto")
        if archivo:
            from movil.operaciones import ErrorOperacion, preparar_foto

            try:
                imagen = preparar_foto(archivo)
            except ErrorOperacion as e:
                messages.warning(request, e.mensaje)
                return
            foto = FotoRegistro(individuo=obj.individuo, observacion=obj, usuario=request.user,
                                fecha_hora=obj.fecha_hora)
            foto.imagen.save("foto.jpg", imagen, save=False)
            foto.save()
