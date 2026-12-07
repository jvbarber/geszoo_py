"""Salud: peso, umbrales, ficha médica, revisiones, lesiones y pautas de medicación."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from core.models import ConflictoVersion
from core.tablas import Columna, TablaRemota
from core.vistas_individuo import CrearDeIndividuo
from cuentas import ambito
from edicion.vistas import VistaEdicionBloqueada

from .forms import (CancelarForm, FichaMedicaForm, LesionForm, PautaForm, PesoForm, ProlongarForm,
                    RegistroSaludForm, SeguimientoForm, UmbralForm)
from .models import CambioPauta, FichaMedica, Lesion, Pauta, Peso


class NuevoPeso(CrearDeIndividuo):
    form_class = PesoForm
    modulo = "peso"
    pestana = "peso"
    titulo = gettext_lazy("Registrar peso")

    def despues(self, request, obj):
        fuera = obj.fuera_de_umbral()
        if fuera:
            messages.warning(request, _("Atención: el peso está por debajo del umbral.") if fuera == "bajo"
                             else _("Atención: el peso está por encima del umbral."))


class NuevoUmbral(CrearDeIndividuo):
    form_class = UmbralForm
    modulo = "peso"
    pestana = "peso"
    titulo = gettext_lazy("Umbral de peso")


class NuevoRegistro(CrearDeIndividuo):
    form_class = RegistroSaludForm
    modulo = "fichas_medicas"
    pestana = "salud"
    titulo = gettext_lazy("Revisión, prueba o control")


class NuevaLesion(CrearDeIndividuo):
    form_class = LesionForm
    modulo = "fichas_medicas"
    pestana = "salud"
    titulo = gettext_lazy("Nueva lesión")

    def url_exito(self, obj):
        return reverse("salud:lesion", args=[obj.pk]) if obj else super().url_exito(obj)


class NuevaPauta(CrearDeIndividuo):
    form_class = PautaForm
    modulo = "medicacion"
    pestana = "medicacion"

    def preparar(self, request, pk, tipo):
        if tipo not in (Pauta.MEDICACION, Pauta.SUPLEMENTACION):
            raise PermissionDenied
        self.tipo = tipo
        self.titulo = _("Nueva medicación") if tipo == Pauta.MEDICACION else _("Nueva suplementación")
        super().preparar(request, pk)

    def get_form(self, request, data=None, files=None):
        return self.form_class(data, files, usuario=request.user, empresa=self.individuo.empresa, tipo=self.tipo,
                               initial={"fecha_inicio": timezone.localdate()})

    def guardar(self, request, form):
        form.instance.individuo = self.individuo
        obj = super().guardar(request, form)
        CambioPauta.objects.create(pauta=obj, accion="crear", usuario=request.user,
                                   detalle={"pauta": obj.pauta_texto, "fin": str(obj.fecha_fin or "")})
        # Que aparezca ya en la hoja diaria de hoy y de los próximos días.
        from alimentacion.hoja import generar_proximos

        generar_proximos(empresa=obj.empresa)
        return obj


def _pauta(request, pk, accion="editar"):
    if not request.user.puede("medicacion", accion):
        raise PermissionDenied
    qs = ambito.filtrar(Pauta.objects.select_related("individuo", "producto"), request.user, "individuo__",
                        "equipos_compartidos", request.empresa)
    return get_object_or_404(qs, pk=pk)


class EditarPauta(VistaEdicionBloqueada):
    recurso = "pauta"
    form_class = PautaForm

    def get_objeto(self, request, pk):
        return _pauta(request, pk)

    def get_form_kwargs(self, request, objeto):
        return {"usuario": request.user, "empresa": objeto.empresa}

    def despues_de_guardar(self, request, objeto, form):
        CambioPauta.objects.create(pauta=objeto, accion="modificar", usuario=request.user,
                                   detalle={c: str(form.cleaned_data.get(c)) for c in form.changed_data})

    def url_detalle(self, objeto):
        return reverse("individuos:ficha", args=[objeto.individuo_id]) + "#medicacion"


@login_required
def accion_pauta(request, pk, accion):
    """Prolongar o cancelar una pauta (con histórico)."""
    pauta = _pauta(request, pk)
    clase = {"prolongar": ProlongarForm, "cancelar": CancelarForm}.get(accion)
    if clase is None:
        raise PermissionDenied
    form = clase(request.POST or None, initial={"fecha_fin": pauta.fecha_fin})
    if request.method == "POST" and form.is_valid():
        try:
            if accion == "prolongar":
                if form.cleaned_data["fecha_fin"] < pauta.fecha_inicio:
                    form.add_error("fecha_fin", _("La fecha es anterior al inicio de la pauta."))
                    raise ValueError
                pauta.prolongar(form.cleaned_data["fecha_fin"], request.user, form.cleaned_data["motivo"])
                from alimentacion.hoja import generar_proximos

                generar_proximos(empresa=pauta.empresa)
                messages.success(request, _("Pauta prolongada."))
            else:
                pauta.cancelar(request.user, form.cleaned_data["motivo"])
                pauta.administraciones.filter(fecha__gt=timezone.localdate(), administrada__isnull=True).delete()
                messages.success(request, _("Pauta cancelada."))
            return redirect(reverse("individuos:ficha", args=[pauta.individuo_id]) + "#medicacion")
        except ConflictoVersion:
            form.add_error(None, _("Otro usuario ha cambiado la pauta. Vuelve a intentarlo."))
        except ValueError:
            pass
    return render(request, "salud/accion_pauta.html", {
        "pauta": pauta, "form": form, "accion": accion, "cambios": pauta.cambios.select_related("usuario")})


class EditarFichaMedica(VistaEdicionBloqueada):
    recurso = "fichamedica"
    form_class = FichaMedicaForm

    def get(self, request, pk):
        # La ficha médica se crea vacía la primera vez que se abre.
        from individuos.views import obtener

        ind = obtener(request, pk, "editar", "fichas_medicas")
        ficha, _creada = FichaMedica.objects.get_or_create(individuo=ind, defaults={"empresa_id": ind.empresa_id})
        return super().get(request, ficha.pk)

    def post(self, request, pk):
        from individuos.views import obtener

        ind = obtener(request, pk, "editar", "fichas_medicas")
        return super().post(request, get_object_or_404(FichaMedica, individuo=ind).pk)

    def get_objeto(self, request, pk):
        if not request.user.puede("fichas_medicas", "editar"):
            raise PermissionDenied
        qs = ambito.filtrar(FichaMedica.objects.select_related("individuo"), request.user, "individuo__",
                            "equipos_compartidos", request.empresa)
        return get_object_or_404(qs, pk=pk)

    def get_form_kwargs(self, request, objeto):
        return {"usuario": request.user, "empresa": objeto.empresa}

    def url_detalle(self, objeto):
        return reverse("individuos:ficha", args=[objeto.individuo_id]) + "#salud"


@login_required
def lesion(request, pk):
    if not request.user.puede("fichas_medicas", "ver"):
        raise PermissionDenied
    qs = ambito.filtrar(Lesion.objects.select_related("individuo"), request.user, "individuo__",
                        "equipos_compartidos", request.empresa)
    obj = get_object_or_404(qs, pk=pk)
    form = None
    if request.user.puede("fichas_medicas", "editar"):
        form = SeguimientoForm(request.POST or None, usuario=request.user, empresa=obj.empresa,
                               initial={"fecha": timezone.localdate()})
        if request.method == "POST" and form.is_valid():
            seg = form.save(commit=False)
            seg.lesion = obj
            seg.save()
            if form.cleaned_data["alta"]:
                Lesion.objects.filter(pk=obj.pk).update(fecha_fin=seg.fecha)
            messages.success(request, _("Seguimiento añadido."))
            return redirect("salud:lesion", pk=obj.pk)
    return render(request, "salud/lesion.html", {"lesion": obj, "form": form,
                                                 "seguimientos": obj.seguimientos.all()})


class PautasActivas(TablaRemota):
    modelo = Pauta
    modulo = "medicacion"
    titulo = gettext_lazy("Medicación y suplementación activas")
    prefijo = "individuo__"
    compartidos = "equipos_compartidos"
    relacionados = ("individuo", "producto")
    orden_defecto = ("individuo__nombre",)
    columnas = [
        Columna("individuo__nombre", gettext_lazy("Individuo"), prioridad=0,
                enlace=lambda o: reverse("individuos:ficha", args=[o.individuo_id]) + "#medicacion"),
        Columna("tipo", gettext_lazy("Tipo"), "opcion", opciones=Pauta.TIPOS),
        Columna("producto__nombre", gettext_lazy("Producto"), prioridad=0),
        Columna("dosis", gettext_lazy("Pauta"), valor=lambda o: o.pauta_texto, filtro=False, orden=False),
        Columna("toma", gettext_lazy("Con la toma")),
        Columna("fecha_inicio", gettext_lazy("Inicio"), "fecha"),
        Columna("fecha_fin", gettext_lazy("Fin"), "fecha"),
    ]

    def filtrar(self, request, qs):
        return qs.filter(estado="activa")

    def contexto(self, request):
        return {"miga": _("Salud"), "subnav": "salud/_nav.html"}


class ListaPesos(TablaRemota):
    modelo = Peso
    modulo = "peso"
    titulo = gettext_lazy("Pesos")
    prefijo = "individuo__"
    compartidos = "equipos_compartidos"
    relacionados = ("individuo__especie",)
    orden_defecto = ("-fecha",)
    columnas = [
        Columna("fecha", gettext_lazy("Fecha"), "fecha", prioridad=0),
        Columna("individuo__nombre", gettext_lazy("Individuo"), prioridad=0,
                enlace=lambda o: reverse("individuos:ficha", args=[o.individuo_id]) + "#peso"),
        Columna("individuo__especie__nombre", gettext_lazy("Especie")),
        Columna("peso_kg", gettext_lazy("Peso (kg)"), "numero", prioridad=0),
        Columna("notas", gettext_lazy("Notas")),
    ]

    def contexto(self, request):
        return {"miga": _("Salud"), "subnav": "salud/_nav.html"}


@login_required
@require_POST
def borrar_pauta(request, pk):
    pauta = _pauta(request, pk, "borrar")
    individuo = pauta.individuo_id
    if pauta.administraciones.filter(administrada__isnull=False).exists():
        messages.error(request, _("No se puede borrar: ya tiene administraciones registradas. Cancélala."))
    else:
        pauta.delete()
        messages.success(request, _("Pauta borrada."))
    return redirect(reverse("individuos:ficha", args=[individuo]) + "#medicacion")
