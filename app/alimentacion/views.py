"""Alimentación: hoja diaria (en vivo por WebSocket), diario, dietas y alimentos."""
import datetime as dt
import json
from decimal import Decimal, InvalidOperation

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from core.tablas import Columna, TablaRemota
from core.vistas import CrearRegistro
from cuentas import ambito
from organizacion.models import Equipo

from .forms import AlimentoForm, DietaForm, LineasFormSet
from .hoja import generar_dia
from .models import Alimento, Dieta, LineaDieta, RegistroAlimentacion, TomaDieta


def grupo_hoja(equipo_id, fecha):
    return f"hoja_{equipo_id}_{fecha:%Y%m%d}"


def _avisar(equipo_id, fecha, mensaje):
    capa = get_channel_layer()
    if capa is not None:
        async_to_sync(capa.group_send)(grupo_hoja(equipo_id, fecha), {"type": "hoja.cambio", "datos": mensaje})


@login_required
def hoja(request):
    """Hoja diaria de un equipo: lo pautado, lo consumido y la medicación/suplementación."""
    from salud.models import AdministracionPauta

    u = request.user
    if not u.puede("alimentacion", "ver"):
        raise PermissionDenied
    equipos = ambito.nodos_permitidos(u, Equipo, request.empresa)
    # Los equipos con individuos compartidos también ven la hoja de esos individuos.
    fecha = parse_date(request.GET.get("fecha") or "") or timezone.localdate()
    equipo = equipos.filter(pk=request.GET.get("equipo") or 0).first() or equipos.first()
    if equipo is None:
        return render(request, "alimentacion/hoja.html", {"fecha": fecha, "equipos": equipos})
    if fecha <= timezone.localdate() + dt.timedelta(days=7):
        generar_dia(fecha, empresa=equipo.empresa)
    registros = (RegistroAlimentacion.objects.filter(fecha=fecha, individuo__equipo=equipo,
                                                     individuo__estado="activo")
                 .select_related("individuo", "alimento").annotate(en_entreno=Sum("aportes_sesion__gramos"))
                 .order_by("individuo__nombre", "orden_toma", "alimento__nombre"))
    administraciones = (AdministracionPauta.objects.filter(fecha=fecha, pauta__individuo__equipo=equipo)
                        .select_related("pauta__producto", "pauta__individuo").order_by("pauta__individuo__nombre"))
    por_individuo = {}
    for r in registros:
        fila = por_individuo.setdefault(r.individuo_id, {"individuo": r.individuo, "tomas": {}, "pautas": [],
                                                         "kcal": Decimal(0), "pautado_kcal": Decimal(0)})
        fila["tomas"].setdefault(r.toma, {"hora": r.hora, "lineas": []})["lineas"].append(r)
        fila["kcal"] += r.kcal or 0
        fila["pautado_kcal"] += r.alimento.kcal(r.pautado_g) or 0
    for a in administraciones:
        fila = por_individuo.setdefault(a.pauta.individuo_id, {"individuo": a.pauta.individuo, "tomas": {},
                                                               "pautas": [], "kcal": 0, "pautado_kcal": 0})
        fila["pautas"].append(a)
    return render(request, "alimentacion/hoja.html", {
        "fecha": fecha, "equipo": equipo, "equipos": equipos, "filas": list(por_individuo.values()),
        "anterior": fecha - dt.timedelta(days=1), "siguiente": fecha + dt.timedelta(days=1),
        "puede_anotar": u.puede("alimentacion", "editar"),
        "puede_administrar": u.puede("medicacion", "editar"),
    })


@login_required
@require_POST
def anotar(request):
    """Guarda un valor de la hoja (consumido o administración) y lo difunde en vivo."""
    from salud.models import AdministracionPauta

    try:
        datos = json.loads(request.body)
    except ValueError:
        return HttpResponseBadRequest()
    u = request.user
    if datos.get("tipo") == "consumo":
        if not u.puede("alimentacion", "editar"):
            raise PermissionDenied
        qs = ambito.filtrar(RegistroAlimentacion.objects.select_related("individuo", "alimento"), u, "individuo__",
                            "equipos_compartidos", request.empresa)
        r = get_object_or_404(qs, pk=datos.get("id"))
        valor = str(datos.get("valor", "")).replace(",", ".").strip()
        try:
            r.consumido_g = Decimal(valor) if valor != "" else None
        except InvalidOperation:
            return JsonResponse({"error": _("Cantidad no válida.")}, status=400)
        if r.consumido_g is not None and (r.consumido_g < 0 or r.consumido_g > 1_000_000):
            return JsonResponse({"error": _("Cantidad no válida.")}, status=400)
        r.observaciones = str(datos.get("observaciones", r.observaciones))[:250]
        r.usuario = u
        r.save()
        mensaje = {"tipo": "consumo", "id": r.pk, "valor": str(r.consumido_g if r.consumido_g is not None else ""),
                   "kcal": str(r.kcal or "")}
        _avisar(r.individuo.equipo_id, r.fecha, mensaje)
        return JsonResponse(mensaje)
    if datos.get("tipo") == "administracion":
        if not u.puede("medicacion", "editar"):
            raise PermissionDenied
        qs = ambito.filtrar(AdministracionPauta.objects.select_related("pauta__individuo"), u, "pauta__individuo__",
                            "equipos_compartidos", request.empresa)
        a = get_object_or_404(qs, pk=datos.get("id"))
        a.administrada = {"si": True, "no": False}.get(datos.get("valor"))
        a.hora_real = timezone.localtime().time() if a.administrada else None
        a.usuario = u
        a.save()
        mensaje = {"tipo": "administracion", "id": a.pk, "valor": datos.get("valor")}
        _avisar(a.pauta.individuo.equipo_id, a.fecha, mensaje)
        return JsonResponse(mensaje)
    return HttpResponseBadRequest()


@login_required
@require_POST
def completar_toma(request):
    """Marca como consumido lo pautado en las líneas indicadas que aún estén vacías."""
    if not request.user.puede("alimentacion", "editar"):
        raise PermissionDenied
    ids = [int(i) for i in request.POST.getlist("id") if i.isdigit()]
    qs = ambito.filtrar(RegistroAlimentacion.objects.filter(pk__in=ids, consumido_g__isnull=True)
                        .select_related("individuo", "alimento"), request.user, "individuo__",
                        "equipos_compartidos", request.empresa)
    for r in qs:
        r.consumido_g = r.pautado_g
        r.usuario = request.user
        r.save()
        _avisar(r.individuo.equipo_id, r.fecha, {"tipo": "consumo", "id": r.pk, "valor": str(r.consumido_g),
                                                 "kcal": str(r.kcal or "")})
    return redirect(request.POST.get("next") or reverse("alimentacion:hoja"))


class Diario(TablaRemota):
    modelo = RegistroAlimentacion
    modulo = "alimentacion"
    titulo = gettext_lazy("Diario de alimentación")
    prefijo = "individuo__"
    compartidos = "equipos_compartidos"
    relacionados = ("individuo", "alimento")
    orden_defecto = ("-fecha", "individuo__nombre", "orden_toma")
    columnas = [
        Columna("fecha", gettext_lazy("Fecha"), "fecha", prioridad=0),
        Columna("individuo__nombre", gettext_lazy("Individuo"), prioridad=0,
                enlace=lambda o: reverse("individuos:ficha", args=[o.individuo_id]) + "#alimentacion"),
        Columna("toma", gettext_lazy("Toma")),
        Columna("alimento__nombre", gettext_lazy("Alimento"), prioridad=0),
        Columna("pautado_g", gettext_lazy("Pautado (g)"), "numero"),
        Columna("consumido_g", gettext_lazy("Consumido (g)"), "numero", prioridad=0),
        Columna("kcal", gettext_lazy("Kcal"), "numero"),
        Columna("observaciones", gettext_lazy("Observaciones")),
    ]

    def filtrar(self, request, qs):
        individuo = request.GET.get("individuo")
        return qs.filter(individuo_id=individuo) if individuo and individuo.isdigit() else qs

    def get(self, request, *args, **kwargs):
        if request.GET.get("individuo") and not request.GET.get("json"):
            # Mantener el filtro del individuo en las peticiones de datos.
            self.url_extra = f"&individuo={request.GET['individuo']}"
        return super().get(request, *args, **kwargs)

    def contexto(self, request):
        ctx = {"acciones_extra": [{"url": reverse("alimentacion:hoja"), "texto": _("Hoja diaria"),
                                   "icono": "ti-clipboard-list"}]}
        if getattr(self, "url_extra", ""):
            ctx["url_datos"] = request.path + "?json=1" + self.url_extra
        return ctx


@login_required
def nueva_dieta(request, pk):
    """Nueva dieta para un individuo; parte de la vigente. Al guardar cierra la anterior."""
    from individuos.views import obtener

    ind = obtener(request, pk, "crear", "dietas")
    hoy = timezone.localdate()
    vigente = Dieta.vigente(ind, hoy)
    inicial = [{"toma": l.toma.nombre, "hora": l.toma.hora, "alimento": l.alimento_id, "cantidad": l.cantidad,
                "unidad": l.unidad} for l in (vigente.lineas().order_by("toma__orden", "pk") if vigente else [])]
    form = DietaForm(request.POST or None, usuario=request.user, empresa=ind.empresa,
                     initial={"fecha_inicio": hoy + dt.timedelta(days=1)})
    lineas = LineasFormSet(request.POST or None, initial=inicial, form_kwargs={"empresa": ind.empresa},
                           prefix="lineas")
    if request.method == "POST" and form.is_valid() and lineas.is_valid():
        inicio = form.cleaned_data["fecha_inicio"]
        with transaction.atomic():
            # Cierra las dietas que siguen abiertas en esa fecha y anula las futuras.
            abiertas = (Dieta.objects.select_for_update().filter(individuo=ind, fecha_inicio__lt=inicio)
                        .filter(Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=inicio)))
            for d in abiertas:
                d.fecha_fin = inicio - dt.timedelta(days=1)
                d.guardar_versionado(d.version, usuario=request.user, accion="cerrar")
            Dieta.objects.filter(individuo=ind, fecha_inicio__gte=inicio).delete()
            dieta = form.save(commit=False)
            dieta.individuo = ind
            dieta.guardar_versionado(usuario=request.user)
            tomas = {}
            for f in lineas.forms:
                c = f.cleaned_data
                if not c or c.get("DELETE"):
                    continue
                toma = tomas.get(c["toma"].strip())
                if toma is None:
                    toma = TomaDieta.objects.create(dieta=dieta, nombre=c["toma"].strip(), hora=c.get("hora"),
                                                    orden=len(tomas) + 1)
                    tomas[toma.nombre] = toma
                LineaDieta.objects.create(toma=toma, alimento=c["alimento"], cantidad=c["cantidad"],
                                          unidad=c["unidad"])
            # La hoja diaria futura se rehace con la dieta nueva (sin tocar lo ya anotado).
            RegistroAlimentacion.objects.filter(individuo=ind, fecha__gte=inicio, consumido_g__isnull=True).delete()
        messages.success(request, _("Dieta guardada. La anterior queda en el historial."))
        return redirect(reverse("individuos:ficha", args=[ind.pk]) + "#dieta")
    return render(request, "alimentacion/nueva_dieta.html", {"ind": ind, "form": form, "lineas": lineas,
                                                             "vigente": vigente})


class Alimentos(TablaRemota):
    modelo = Alimento
    modulo = "catalogos"
    titulo = gettext_lazy("Alimentos")
    relacionados = ("grupo",)
    orden_defecto = ("nombre",)
    url_nuevo = "alimentacion:nuevo_alimento"
    columnas = [
        Columna("nombre", gettext_lazy("Alimento"), prioridad=0),
        Columna("grupo__nombre", gettext_lazy("Grupo")),
        Columna("kcal_kg", gettext_lazy("Kcal/kg"), "numero"),
        Columna("conservacion", gettext_lazy("Conservación"), "opcion", opciones=Alimento.CONSERVACION),
        Columna("empresa__nombre", gettext_lazy("Propio de"), valor=lambda o: o.empresa or _("Común")),
    ]

    def base(self, request):
        return Alimento.objects.para(request.empresa).select_related("grupo", "empresa")


class NuevoAlimento(CrearRegistro):
    form_class = AlimentoForm
    modulo = "catalogos"
    titulo = gettext_lazy("Nuevo alimento")

    def guardar(self, request, form):
        obj = form.save(commit=False)
        obj.empresa = None if request.user.es_admin_global and request.empresa is None else request.empresa
        obj.save()
        return obj

    def url_exito(self, obj):
        return reverse("alimentacion:alimentos")
