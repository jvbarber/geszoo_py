"""Almacenes: stock por almacén y movimientos de alimento."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext_lazy

from core.tablas import Columna, TablaRemota
from core.vistas import CrearRegistro
from instalaciones.models import Instalacion
from instalaciones.views import visibles

from .forms import MovimientoForm
from .models import MovimientoAlimento, stock


@login_required
def resumen(request):
    if not request.user.puede("almacenes", "ver"):
        raise PermissionDenied
    from alimentacion.models import Alimento

    almacenes = visibles(request).filter(tipo=Instalacion.ALMACENAMIENTO, activo=True).select_related("sede",
                                                                                                    "superior")
    nombres = dict(Alimento.objects.values_list("pk", "nombre"))
    filas = []
    for a in almacenes:
        cantidades = sorted(((nombres.get(k, k), v) for k, v in stock(a).items() if v > 0), key=lambda x: x[0])
        filas.append({"almacen": a, "stock": cantidades, "total": sum(v for _n, v in cantidades)})
    return render(request, "almacenes/resumen.html", {"filas": filas})


class Movimientos(TablaRemota):
    modelo = MovimientoAlimento
    modulo = "almacenes"
    titulo = gettext_lazy("Movimientos de alimento")
    relacionados = ("alimento", "origen", "destino")
    orden_defecto = ("-fecha",)
    url_nuevo = "almacenes:nuevo"
    columnas = [
        Columna("fecha", gettext_lazy("Fecha"), "fechahora", prioridad=0),
        Columna("tipo", gettext_lazy("Tipo"), "opcion", opciones=MovimientoAlimento.TIPOS, prioridad=0),
        Columna("alimento__nombre", gettext_lazy("Alimento"), prioridad=0),
        Columna("cantidad_kg", gettext_lazy("Kg"), "numero", prioridad=0),
        Columna("origen__nombre", gettext_lazy("Origen")),
        Columna("destino__nombre", gettext_lazy("Destino")),
        Columna("lote", gettext_lazy("Lote")),
        Columna("caducidad", gettext_lazy("Caducidad"), "fecha"),
        Columna("proveedor", gettext_lazy("Proveedor")),
    ]

    def base(self, request):
        ids = visibles(request).filter(tipo=Instalacion.ALMACENAMIENTO).values("pk")
        return (MovimientoAlimento.objects.filter(Q(origen__in=ids) | Q(destino__in=ids))
                .select_related(*self.relacionados))

    def contexto(self, request):
        return {"acciones_extra": [{"url": reverse("almacenes:resumen"), "texto": gettext_lazy("Stock"),
                                    "icono": "ti-building-warehouse"}]}


class Nuevo(CrearRegistro):
    form_class = MovimientoForm
    modulo = "almacenes"
    titulo = gettext_lazy("Nuevo movimiento de alimento")

    def guardar(self, request, form):
        obj = form.save(commit=False)
        obj.usuario = request.user
        obj.save()
        return obj

    def url_exito(self, obj):
        return reverse("almacenes:movimientos")
