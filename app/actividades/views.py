"""Diario de actividades y de entrenamientos (sesiones con individuos)."""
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

from .forms import EvaluacionForm, SesionForm
from .models import Participacion, Sesion, TipoActividad

MODULO = {TipoActividad.ACTIVIDAD: "actividades", TipoActividad.ENTRENAMIENTO: "entrenamientos"}


def _puede_ver_alguno(usuario):
    return usuario.puede("actividades", "ver") or usuario.puede("entrenamientos", "ver")


def _categorias_visibles(usuario, accion="ver"):
    return [c for c, m in MODULO.items() if usuario.puede(m, accion)]


class Lista(TablaRemota):
    modelo = Sesion
    titulo = gettext_lazy("Actividades y entrenamientos")
    relacionados = ("tipo", "equipo", "responsable")
    orden_defecto = ("-fecha", "-hora")
    columnas = [
        Columna("fecha", gettext_lazy("Fecha"), "fecha", prioridad=0,
                enlace=lambda o: reverse("actividades:sesion", args=[o.pk])),
        Columna("hora", gettext_lazy("Hora"), filtro=False),
        Columna("tipo__categoria", gettext_lazy("Categoría"), "opcion", opciones=TipoActividad.CATEGORIAS,
                valor=lambda o: o.tipo.get_categoria_display()),
        Columna("tipo__nombre", gettext_lazy("Tipo"), prioridad=0),
        Columna("equipo__nombre", gettext_lazy("Equipo")),
        Columna("duracion_min", gettext_lazy("Min"), "numero"),
        Columna("participaciones__individuo__nombre", gettext_lazy("Individuos"), orden=False,
                valor=lambda o: ", ".join(p.individuo.nombre for p in o.participaciones.all())),
    ]

    def comprobar(self, request):
        if not _puede_ver_alguno(request.user):
            raise PermissionDenied

    def base(self, request):
        return super().base(request).filter(tipo__categoria__in=_categorias_visibles(request.user)) \
            .prefetch_related("participaciones__individuo").distinct()

    def filtrar(self, request, qs):
        individuo = request.GET.get("individuo")
        return qs.filter(participaciones__individuo_id=individuo) if individuo and individuo.isdigit() else qs

    def contexto(self, request):
        ctx = {"acciones_extra": []}
        for categoria, texto, icono in ((TipoActividad.ACTIVIDAD, _("Nueva actividad"), "ti-run"),
                                        (TipoActividad.ENTRENAMIENTO, _("Nuevo entrenamiento"), "ti-target")):
            if request.user.puede(MODULO[categoria], "crear"):
                ctx["acciones_extra"].append({"url": reverse("actividades:nueva", args=[categoria]), "texto": texto,
                                              "icono": icono})
        individuo = request.GET.get("individuo")
        if individuo and individuo.isdigit():
            ctx["url_datos"] = request.path + f"?json=1&individuo={individuo}"
        return ctx


class Nueva(CrearRegistro):
    form_class = SesionForm

    def comprobar(self, request):
        pass

    def preparar(self, request, categoria):
        if categoria not in MODULO or not request.user.puede(MODULO[categoria], "crear"):
            raise PermissionDenied
        self.categoria = categoria
        self.titulo = _("Nueva actividad") if categoria == TipoActividad.ACTIVIDAD else _("Nuevo entrenamiento")

    def get_form(self, request, data=None, files=None):
        return self.form_class(data, usuario=request.user, empresa=request.empresa, categoria=self.categoria,
                               initial={"fecha": timezone.localdate(),
                                        "hora": timezone.localtime().time().replace(second=0, microsecond=0)})

    def guardar(self, request, form):
        sesion = form.save(commit=False)
        sesion.asignar_nodo(form.cleaned_data["equipo"])
        sesion.responsable = request.user
        sesion.save()
        Participacion.objects.bulk_create([Participacion(sesion=sesion, individuo=i)
                                           for i in form.cleaned_data["participantes"]])
        return sesion

    def url_exito(self, obj):
        return reverse("actividades:sesion", args=[obj.pk])


def _sesion(request, pk):
    if not _puede_ver_alguno(request.user):
        raise PermissionDenied
    qs = ambito.filtrar(Sesion.objects.select_related("tipo", "equipo", "responsable"), request.user,
                        empresa=request.empresa).filter(tipo__categoria__in=_categorias_visibles(request.user))
    return get_object_or_404(qs, pk=pk)


@login_required
def sesion(request, pk):
    s = _sesion(request, pk)
    puede_editar = request.user.puede(MODULO[s.tipo.categoria], "editar")
    participaciones = s.participaciones.select_related("individuo").prefetch_related("evaluaciones__conducta")
    formularios = {}
    if puede_editar and s.es_entrenamiento:
        formularios = {p.pk: EvaluacionForm(prefix=f"p{p.pk}", empresa=s.empresa) for p in participaciones}
    return render(request, "actividades/sesion.html", {"sesion": s, "participaciones": participaciones,
                                                        "formularios": formularios, "puede_editar": puede_editar})


@login_required
@require_POST
def evaluar(request, pk, participacion):
    s = _sesion(request, pk)
    if not request.user.puede(MODULO[s.tipo.categoria], "editar"):
        raise PermissionDenied
    p = get_object_or_404(Participacion, pk=participacion, sesion=s)
    Sesion.objects.filter(pk=s.pk).update(modificado=timezone.now())
    if "valoracion" in request.POST:
        valor = request.POST.get("valoracion")
        p.valoracion = int(valor) if valor in {"1", "2", "3", "4", "5"} else None
        p.notas = request.POST.get("notas", "")[:250]
        p.save()
    else:
        form = EvaluacionForm(request.POST, prefix=f"p{p.pk}", empresa=s.empresa)
        if form.is_valid():
            ev = form.save(commit=False)
            ev.participacion = p
            p.evaluaciones.filter(conducta=ev.conducta).delete()
            ev.save()
        else:
            messages.error(request, form.errors.as_text())
    return redirect("actividades:sesion", pk=s.pk)
