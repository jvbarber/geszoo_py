"""Instalaciones: listado, ficha con controles y gráficos, alta, configuración y controles."""
import datetime as dt

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from core.tablas import Columna, TablaRemota
from core.vistas import CrearRegistro
from cuentas import ambito
from edicion.vistas import VistaEdicionBloqueada

from .forms import ControlForm, InstalacionForm, ParametrosFormSet
from .models import Control, Instalacion, Parametro, ValorControl


def visibles(request):
    return ambito.filtrar(Instalacion.objects.all(), request.user, empresa=request.empresa, ascendente=True)


def obtener(request, pk, modulo="ubicaciones", accion="ver"):
    if not request.user.puede(modulo, accion):
        raise PermissionDenied
    return get_object_or_404(visibles(request).select_related("sede", "division", "departamento", "equipo"), pk=pk)


class Lista(TablaRemota):
    modelo = Instalacion
    modulo = "ubicaciones"
    titulo = gettext_lazy("Instalaciones")
    ascendente = True
    relacionados = ("sede", "equipo", "superior")
    orden_defecto = ("tipo", "nombre")
    url_nuevo = "instalaciones:nueva"
    columnas = [
        Columna("nombre", gettext_lazy("Instalación"), prioridad=0, enlace=lambda o: o.get_absolute_url()),
        Columna("tipo", gettext_lazy("Tipo"), "opcion", opciones=Instalacion.TIPOS, prioridad=0),
        Columna("subtipo", gettext_lazy("Subtipo"), "opcion", opciones=Instalacion.SUBTIPOS),
        Columna("sede__nombre", gettext_lazy("Sede")),
        Columna("equipo__nombre", gettext_lazy("Equipo")),
        Columna("superior__nombre", gettext_lazy("Dentro de")),
        Columna("activo", gettext_lazy("Activa"), "bool"),
    ]


class Nueva(CrearRegistro):
    form_class = InstalacionForm
    modulo = "ubicaciones"
    titulo = gettext_lazy("Nueva instalación")

    def guardar(self, request, form):
        obj = form.save(commit=False)
        obj.asignar_nodo(form.nodo_elegido())
        obj.guardar_versionado(usuario=request.user)
        return obj

    def url_exito(self, obj):
        return reverse("instalaciones:parametros", args=[obj.pk])


class Editar(VistaEdicionBloqueada):
    recurso = "instalacion"
    form_class = InstalacionForm

    def get_objeto(self, request, pk):
        return obtener(request, pk, accion="editar")

    def get_form_kwargs(self, request, objeto):
        return {"usuario": request.user, "empresa": objeto.empresa}

    def antes_de_guardar(self, request, objeto, form):
        objeto.asignar_nodo(form.nodo_elegido())


@login_required
def ficha(request, pk):
    inst = obtener(request, pk)
    controles = []
    if request.user.puede("controles", "ver"):
        controles = (inst.controles.select_related("usuario").prefetch_related("valores__parametro")[:30])
    stock = None
    if inst.es_almacen and request.user.puede("almacenes", "ver"):
        from almacenes.models import stock as calcular
        from alimentacion.models import Alimento

        cantidades = calcular(inst)
        nombres = dict(Alimento.objects.filter(pk__in=cantidades).values_list("pk", "nombre"))
        stock = sorted(((nombres[a], kg) for a, kg in cantidades.items() if kg > 0), key=lambda x: x[0])
    numericos = [c for c in inst.parametros.select_related("parametro") if c.parametro.tipo == Parametro.NUMERO]
    return render(request, "instalaciones/ficha.html", {
        "inst": inst, "controles": controles, "config": inst.parametros.select_related("parametro"),
        "numericos": numericos, "individuos": inst.individuos.filter(estado="activo").select_related("especie"),
        "interiores": inst.interiores.all(), "stock": stock})


@login_required
def grafico(request, pk, parametro):
    inst = obtener(request, pk, "controles")
    dias = min(max(int(request.GET.get("dias", 90) or 90), 7), 1825)
    desde = timezone.now() - dt.timedelta(days=dias)
    filas = (ValorControl.objects.filter(control__instalacion=inst, parametro_id=parametro,
                                         control__fecha_hora__gte=desde, valor_numero__isnull=False)
             .order_by("control__fecha_hora").values_list("control__fecha_hora", "valor_numero"))
    conf = inst.parametros.filter(parametro_id=parametro).first()
    return JsonResponse({"datos": [[timezone.localtime(f).strftime("%Y-%m-%d"), float(v)] for f, v in filas],
                         "minimo": float(conf.minimo) if conf and conf.minimo is not None else None,
                         "maximo": float(conf.maximo) if conf and conf.maximo is not None else None})


@login_required
def parametros(request, pk):
    inst = obtener(request, pk, accion="editar")
    formset = ParametrosFormSet(request.POST or None, instance=inst, form_kwargs={"empresa": inst.empresa})
    if request.method == "POST" and formset.is_valid():
        formset.save()
        messages.success(request, _("Parámetros de control guardados."))
        return redirect(inst.get_absolute_url())
    return render(request, "instalaciones/parametros.html", {"inst": inst, "formset": formset})


@login_required
def nuevo_control(request, pk):
    inst = obtener(request, pk, "controles", "crear")
    form = ControlForm(request.POST or None, instalacion=inst,
                       initial={"fecha_hora": timezone.localtime().replace(second=0, microsecond=0)})
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            control = Control.objects.create(instalacion=inst, fecha_hora=form.cleaned_data["fecha_hora"],
                                             usuario=request.user, notas=form.cleaned_data["notas"])
            incidencias = 0
            for conf, valor in form.valores():
                v = ValorControl(control=control, parametro=conf.parametro)
                if conf.parametro.tipo == Parametro.NUMERO:
                    v.valor_numero = valor
                    v.fuera_de_rango = conf.fuera_de_rango(valor)
                elif conf.parametro.tipo == Parametro.SI_NO:
                    v.valor_si_no = valor
                    v.fuera_de_rango = valor is False
                else:
                    v.valor_texto = valor
                incidencias += v.fuera_de_rango
                v.save()
            Control.objects.filter(pk=control.pk).update(incidencias=incidencias)
        if incidencias:
            messages.warning(request, _("Control guardado con %(n)s valor(es) fuera de rango.") % {"n": incidencias})
        else:
            messages.success(request, _("Control guardado."))
        return redirect(inst.get_absolute_url())
    from .visual import ICONOS, TONOS, ultimos_valores

    return render(request, "instalaciones/control.html", {
        "form": form, "inst": inst, "icono": ICONOS.get(inst.subtipo, "ti-building"), "tono": TONOS.get(inst.tipo, ""),
        "ultimos": {v["conf"].parametro_id: v for v in ultimos_valores([inst]).get(inst.pk, [])},
        "volver": request.GET.get("volver") or inst.get_absolute_url()})


class Controles(TablaRemota):
    modelo = Control
    modulo = "controles"
    titulo = gettext_lazy("Controles de instalaciones")
    prefijo = "instalacion__"
    ascendente = True
    relacionados = ("instalacion", "usuario")
    orden_defecto = ("-fecha_hora",)
    columnas = [
        Columna("fecha_hora", gettext_lazy("Fecha"), "fechahora", prioridad=0),
        Columna("instalacion__nombre", gettext_lazy("Instalación"), prioridad=0,
                enlace=lambda o: o.instalacion.get_absolute_url()),
        Columna("instalacion__tipo", gettext_lazy("Tipo"), "opcion", opciones=Instalacion.TIPOS,
                valor=lambda o: o.instalacion.get_tipo_display()),
        Columna("incidencias", gettext_lazy("Fuera de rango"), "numero", prioridad=0),
        Columna("usuario__nombre", gettext_lazy("Usuario")),
        Columna("notas", gettext_lazy("Notas")),
    ]
