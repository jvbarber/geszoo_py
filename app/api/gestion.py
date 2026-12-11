"""Pantallas de gestión de la API (solo el superadministrador)."""
import datetime as dt
import json
from pathlib import Path

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.db.models.functions import TruncDate
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from core.forms import EstiloTabler
from core.tablas import Columna, TablaRemota
from cuentas.auditoria import registrar
from organizacion.models import Empresa

from .models import RECURSOS, ConfiguracionAPI, LlamadaAPI, TokenAPI

SUBNAV = "seguridad/_subnav.html"
CONTRATO = Path(__file__).with_name("openapi.json")


def _superadmin(request):
    if not request.user.es_admin_global:
        raise PermissionDenied


def _avisar(asunto, cuerpo):
    from seguridad.avisos import avisar

    avisar("api", asunto, cuerpo)


@login_required
def panel(request):
    _superadmin(request)
    tokens = TokenAPI.objects.select_related("empresa", "creado_por")
    llamadas = LlamadaAPI.objects.all()
    if request.empresa:
        tokens, llamadas = tokens.filter(empresa=request.empresa), llamadas.filter(empresa=request.empresa)
    dias = [timezone.localdate() - dt.timedelta(days=i) for i in range(29, -1, -1)]
    por_dia = {f["d"]: f for f in llamadas.filter(fecha__date__gte=dias[0]).annotate(d=TruncDate("fecha"))
               .values("d").annotate(ok=Count("pk", filter=Q(estado__lt=400)), ko=Count("pk", filter=Q(estado__gte=400)))}
    return render(request, "api/panel.html", {
        "subnav": SUBNAV, "pestana": "api", "estado": ConfiguracionAPI.estado(), "config": ConfiguracionAPI.actual(),
        "tokens": tokens, "n_vigentes": tokens.vigentes().count(), "recursos": RECURSOS,
        "n_llamadas": llamadas.filter(fecha__gte=timezone.now() - dt.timedelta(days=30)).count(),
        "serie_ok": [por_dia.get(d, {}).get("ok", 0) for d in dias],
        "serie_ko": [por_dia.get(d, {}).get("ko", 0) for d in dias],
        "token_nuevo": request.session.pop("api_token_nuevo", None)})


@login_required
@require_POST
def interruptor(request):
    _superadmin(request)
    config = ConfiguracionAPI.actual()
    activar = request.POST.get("habilitada") == "1"
    if activar and not settings.API_PERMITIDA:
        messages.error(request, _("El servidor no permite la API (API_PERMITIDA=false en la configuración)."))
        return redirect("api:panel")
    if activar and request.POST.get("confirmar") != "ACTIVAR":
        messages.error(request, _("Para activar la API escribe ACTIVAR en la casilla de confirmación."))
        return redirect("api:panel")
    config.habilitada = activar
    config.cambiada, config.cambiada_por = timezone.now(), request.user
    config.save()
    registrar("api_activada" if activar else "api_desactivada", request)
    _avisar(_("API activada") if activar else _("API desactivada"),
            _("%(u)s ha %(a)s la API de GesZoo.") % {"u": request.user.email,
                                                     "a": _("activado") if activar else _("desactivado")})
    messages.success(request, _("API activada.") if activar else _("API desactivada."))
    return redirect("api:panel")


class TokenForm(EstiloTabler, forms.Form):
    nombre = forms.CharField(label=gettext_lazy("Nombre"), max_length=100,
                             help_text=gettext_lazy("Para quién o para qué es (p. ej. «Inspección veterinaria»)."))
    empresa = forms.ModelChoiceField(label=gettext_lazy("Empresa"), queryset=Empresa.objects.filter(activa=True))
    recursos = forms.MultipleChoiceField(label=gettext_lazy("Recursos"), widget=forms.CheckboxSelectMultiple,
                                         choices=[(k, v[0]) for k, v in RECURSOS.items()])
    dias = forms.IntegerField(label=gettext_lazy("Caduca en (días)"), min_value=1, initial=90)
    ips_permitidas = forms.CharField(label=gettext_lazy("IPs permitidas"), required=False,
                                     widget=forms.Textarea(attrs={"rows": 2, "placeholder": "203.0.113.10"}),
                                     help_text=gettext_lazy("Opcional. Una IP o red por línea."))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.core.validators import MaxValueValidator

        self.fields["dias"].max_value = settings.API_TOKEN_DIAS_MAX
        self.fields["dias"].widget.attrs["max"] = settings.API_TOKEN_DIAS_MAX
        self.fields["dias"].validators.append(MaxValueValidator(settings.API_TOKEN_DIAS_MAX))


@login_required
def token_nuevo(request):
    _superadmin(request)
    form = TokenForm(request.POST or None, initial={"empresa": request.empresa})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        from django.core.exceptions import ValidationError

        try:
            obj, claro = TokenAPI.emitir(nombre=d["nombre"], empresa=d["empresa"], recursos=list(d["recursos"]),
                                         ips_permitidas=d["ips_permitidas"], creado_por=request.user,
                                         expira_en=timezone.now() + dt.timedelta(days=d["dias"]))
        except ValidationError as e:
            for campo, errores in e.message_dict.items():
                form.add_error(campo if campo in form.fields else None, errores)
        else:
            registrar("api_token_creado", request, detalle={"token": obj.nombre, "prefijo": obj.prefijo,
                                                            "recursos": obj.recursos}, modelo="api.TokenAPI",
                      objeto_id=obj.pk, empresa=obj.empresa)
            _avisar(_("Token de la API creado"), _("%(u)s ha creado el token «%(t)s» (%(p)s…) para %(e)s.") % {
                "u": request.user.email, "t": obj.nombre, "p": obj.prefijo, "e": obj.empresa})
            # Se muestra UNA vez en el panel (de la sesión, no de la URL).
            request.session["api_token_nuevo"] = {"nombre": obj.nombre, "token": claro}
            return redirect("api:panel")
    return render(request, "api/token.html", {"subnav": SUBNAV, "pestana": "api", "form": form})


@login_required
@require_POST
def token_revocar(request, pk):
    _superadmin(request)
    obj = get_object_or_404(TokenAPI, pk=pk, revocado_en__isnull=True)
    obj.revocado_en, obj.revocado_por = timezone.now(), request.user
    obj.save(update_fields=["revocado_en", "revocado_por"])
    registrar("api_token_revocado", request, detalle={"token": obj.nombre, "prefijo": obj.prefijo},
              modelo="api.TokenAPI", objeto_id=obj.pk, empresa=obj.empresa)
    _avisar(_("Token de la API revocado"), _("%(u)s ha revocado el token «%(t)s» (%(p)s…).") % {
        "u": request.user.email, "t": obj.nombre, "p": obj.prefijo})
    messages.success(request, _("Token revocado."))
    return redirect("api:panel")


class Llamadas(TablaRemota):
    modelo = LlamadaAPI
    titulo = gettext_lazy("Llamadas a la API")
    orden_defecto = ("-fecha",)
    template_name = "seguridad/lista.html"
    columnas = [
        Columna("fecha", gettext_lazy("Fecha"), "fechahora", prioridad=0),
        Columna("token_nombre", gettext_lazy("Token"), prioridad=0),
        Columna("ruta", gettext_lazy("Ruta"), prioridad=0),
        Columna("consulta", gettext_lazy("Parámetros")),
        Columna("estado", gettext_lazy("HTTP"), "numero"),
        Columna("resultado", gettext_lazy("Resultado")),
        Columna("n_resultados", gettext_lazy("Resultados"), "numero"),
        Columna("duracion_ms", gettext_lazy("ms"), "numero"),
        Columna("ip", gettext_lazy("IP")),
    ]

    def comprobar(self, request):
        _superadmin(request)

    def base(self, request):
        qs = LlamadaAPI.objects.all()
        return qs.filter(empresa=request.empresa) if request.empresa else qs

    def contexto(self, request):
        return {"subnav": SUBNAV, "pestana": "api"}


@login_required
def documentacion(request):
    _superadmin(request)
    contrato = json.loads(CONTRATO.read_text(encoding="utf-8"))
    rutas = [{"ruta": ruta, "metodo": metodo, "resumen": op.get("summary", ""), "recurso": op.get("x-recurso", ""),
              "parametros": op.get("parameters", [])}
             for ruta, ops in contrato["paths"].items() for metodo, op in ops.items()]
    return render(request, "api/documentacion.html", {"subnav": SUBNAV, "pestana": "api", "contrato": contrato,
                                                      "rutas": rutas, "recursos": RECURSOS})


@login_required
def contrato_json(request):
    _superadmin(request)
    return JsonResponse(json.loads(CONTRATO.read_text(encoding="utf-8")), json_dumps_params={"ensure_ascii": False,
                                                                                               "indent": 2})
