"""
Tablas con paginación, orden y filtro en el servidor (Tabulator en modo remoto).

Una misma vista sirve la página (GET normal) y los datos (GET ?json=1, formato que
espera Tabulator: {"last_page": n, "data": [...]}). Cada columna declara el campo del
ORM por el que se ordena y filtra, así el filtrado funciona sobre millones de filas.

    class ListaPesos(TablaRemota):
        modelo = Peso
        modulo = "peso"
        prefijo = "individuo__"
        compartidos = "equipos_compartidos"
        columnas = [Columna("fecha", _("Fecha"), "fecha"), Columna("peso_kg", _("Peso (kg)"), "numero")]
"""
import datetime as dt
import json
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Callable

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import formats
from django.utils.html import escape, format_html
from django.utils.translation import gettext as _
from django.views import View

from cuentas import ambito

from .exportar import formato_pedido

SI = {"si", "sí", "s", "yes", "y", "1", "true", "x"}
NO = {"no", "n", "0", "false"}


@dataclass
class Columna:
    campo: str                      # ruta del ORM (orden y filtro)
    titulo: str
    tipo: str = "texto"             # texto | numero | fecha | fechahora | bool | opcion
    valor: Callable | None = None   # obj -> valor a mostrar (por defecto, el campo)
    enlace: Callable | None = None  # obj -> url
    filtro: bool = True
    orden: bool = True
    prioridad: int = 1              # 0 = siempre visible en móvil
    opciones: list = field(default_factory=list)  # [(clave, etiqueta)] para tipo «opcion»

    def obtener(self, obj):
        if self.valor is not None:
            return self.valor(obj)
        valor = obj
        for parte in self.campo.split("__"):
            if valor is None:
                return None
            display = getattr(valor, f"get_{parte}_display", None)
            valor = display() if display and parte == self.campo.split("__")[-1] else getattr(valor, parte)
        return valor

    def formatear(self, obj):
        valor = self.obtener(obj)
        if valor is None or valor == "":
            texto = ""
        elif isinstance(valor, bool):
            texto = _("Sí") if valor else _("No")
        elif isinstance(valor, (dt.datetime, dt.date, Decimal, float, int)):
            if isinstance(valor, Decimal):
                valor = int(valor) if valor == valor.to_integral_value() else valor.normalize()
            texto = formats.localize(valor, use_l10n=True)
        else:
            texto = str(valor)
        if self.enlace is not None and texto:
            url = self.enlace(obj)
            if url:
                return format_html('<a href="{}">{}</a>', url, texto)
        return escape(texto)

    def definicion(self, i):
        d = {"title": str(self.titulo), "field": f"c{i}", "formatter": "html", "headerSort": self.orden,
             "responsive": self.prioridad, "minWidth": 90}
        if self.filtro:
            d["headerFilter"] = "input"
            d["headerFilterPlaceholder"] = {"fecha": "aaaa-mm", "fechahora": "aaaa-mm-dd", "numero": "=",
                                            "bool": _("sí / no")}.get(self.tipo, "…")
        if self.tipo in ("numero",):
            d["hozAlign"] = "right"
        return d

    def q_filtro(self, valor):
        valor = (valor or "").strip()
        if not valor:
            return Q()
        if self.tipo == "numero":
            try:
                return Q(**{self.campo: Decimal(valor.replace(",", "."))})
            except InvalidOperation:
                return Q(pk__in=[])
        if self.tipo in ("fecha", "fechahora"):
            sufijo = "__date" if self.tipo == "fechahora" else ""
            partes = valor.replace("/", "-").split("-")
            try:
                if len(partes) == 3 and len(partes[0]) <= 2:      # dd-mm-aaaa
                    partes = partes[::-1]
                numeros = [int(p) for p in partes]
            except ValueError:
                return Q(pk__in=[])
            if len(numeros) == 1:
                return Q(**{f"{self.campo}__year": numeros[0]})
            if len(numeros) == 2:
                return Q(**{f"{self.campo}__year": numeros[0], f"{self.campo}__month": numeros[1]})
            try:
                return Q(**{f"{self.campo}{sufijo}": dt.date(*numeros[:3])})
            except ValueError:
                return Q(pk__in=[])
        if self.tipo == "bool":
            v = valor.lower()
            return Q(**{self.campo: True}) if v in SI else Q(**{self.campo: False}) if v in NO else Q()
        if self.tipo == "opcion" and self.opciones:
            claves = [k for k, etiqueta in self.opciones if valor.lower() in str(etiqueta).lower()]
            return Q(**{f"{self.campo}__in": claves})
        return Q(**{f"{self.campo}__icontains": valor})


class TablaRemota(LoginRequiredMixin, View):
    modelo = None
    modulo = None
    accion = "ver"
    titulo = ""
    columnas: list = []
    prefijo = ""
    compartidos = None
    ascendente = False
    orden_defecto = ("-pk",)
    relacionados = ()
    template_name = "comun/lista.html"
    url_nuevo = None                 # nombre de URL o callable(request)
    permiso_nuevo = None             # «modulo.crear» por defecto
    tam_pagina = 25

    def get_columnas(self):
        return self.columnas

    def comprobar(self, request):
        if self.modulo and not request.user.puede(self.modulo, self.accion):
            raise PermissionDenied

    def base(self, request):
        qs = self.modelo.objects.all()
        if self.relacionados:
            qs = qs.select_related(*self.relacionados)
        return ambito.filtrar(qs, request.user, self.prefijo, self.compartidos, request.empresa,
                              ascendente=self.ascendente)

    def filtrar(self, request, qs):
        """Gancho para filtros fijos de la vista (p. ej. un individuo concreto)."""
        return qs

    def contexto(self, request):
        return {}

    def get(self, request, *args, **kwargs):
        self.comprobar(request)
        self.kwargs = kwargs
        columnas = self.get_columnas()
        if request.GET.get("json"):
            return self.datos(request, columnas)
        if formato_pedido(request):
            return self.exportar(request, columnas, formato_pedido(request))
        ctx = {
            "titulo": self.titulo, "columnas": [c.definicion(i) for i, c in enumerate(columnas)],
            "url_datos": request.path + "?json=1", "tam_pagina": self.tam_pagina,
            "url_nuevo": self.resolver_nuevo(request),
        }
        ctx.update(self.contexto(request))
        return render(request, self.template_name, ctx)

    def resolver_nuevo(self, request):
        from django.urls import reverse

        if not self.url_nuevo:
            return None
        permiso = self.permiso_nuevo or f"{self.modulo}.crear"
        if not request.user.tiene(permiso):
            return None
        return self.url_nuevo(request) if callable(self.url_nuevo) else reverse(self.url_nuevo)

    def parametros(self, request, prefijo):
        """Lee los arrays de Tabulator: sort[0][field]=..., filter[0][value]=..."""
        salida = {}
        for clave, valor in request.GET.items():
            if clave.startswith(prefijo + "["):
                indice, _sep, resto = clave[len(prefijo) + 1:].partition("][")
                salida.setdefault(indice, {})[resto.rstrip("]")] = valor
        return [salida[k] for k in sorted(salida, key=lambda x: int(x) if x.isdigit() else 0)]

    def consulta(self, request, columnas):
        """Queryset con los filtros y el orden que pide Tabulator (también para exportar)."""
        qs = self.filtrar(request, self.base(request))
        por_campo = {f"c{i}": c for i, c in enumerate(columnas)}
        for f in self.parametros(request, "filter"):
            col = por_campo.get(f.get("field"))
            if col and col.filtro:
                qs = qs.filter(col.q_filtro(f.get("value")))
        orden = []
        for s in self.parametros(request, "sort"):
            col = por_campo.get(s.get("field"))
            if col and col.orden:
                orden.append(("-" if s.get("dir") == "desc" else "") + col.campo)
        return qs.order_by(*(orden or self.orden_defecto), "-pk")

    def titulo_exportacion(self, request):
        return str(self.titulo or getattr(self.modelo._meta, "verbose_name_plural", "") or "GesZoo")

    def exportar(self, request, columnas, formato):
        from .exportar import MAX_FILAS_PDF, Tabla, csv_respuesta, pdf_respuesta

        qs = self.consulta(request, columnas)
        por_campo = {f"c{i}": c for i, c in enumerate(columnas)}
        filtros = [(str(por_campo[f["field"]].titulo), f.get("value")) for f in self.parametros(request, "filter")
                   if f.get("field") in por_campo]
        titulo = self.titulo_exportacion(request)
        cabeceras = [c.titulo for c in columnas]
        if formato == "csv":
            return csv_respuesta(titulo, cabeceras, ([c.obtener(o) for c in columnas] for o in qs.iterator()))
        filas = [[c.obtener(o) for c in columnas] for o in qs[:MAX_FILAS_PDF + 1]]
        return pdf_respuesta(titulo, titulo, [Tabla(cabeceras, filas)], request=request, filtros=filtros,
                             horizontal=len(columnas) > 6)

    def datos(self, request, columnas):
        qs = self.consulta(request, columnas)
        try:
            tam = min(max(int(request.GET.get("size", self.tam_pagina)), 5), 200)
            pagina = max(int(request.GET.get("page", 1)), 1)
        except ValueError:
            tam, pagina = self.tam_pagina, 1
        paginador = Paginator(qs, tam)
        objetos = paginador.get_page(pagina)
        filas = [{f"c{i}": c.formatear(o) for i, c in enumerate(columnas)} for o in objetos]
        return JsonResponse({"last_page": paginador.num_pages, "last_row": paginador.count, "data": filas})


def columnas_json(columnas):
    return json.dumps([c.definicion(i) for i, c in enumerate(columnas)])
