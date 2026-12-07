"""
Tabletas sin conexión.

- /movil/                 Aplicación (PWA). Solo es la «carcasa»: sin token no hay datos.
- /movil/sw.js, manifest   Service worker (guarda la aplicación para abrirla sin conexión) y manifiesto.
- /movil/api/...          API de la tableta. Se autentica con el token del dispositivo
                          (cabecera «Authorization: Dispositivo <token>»), sin cookies ni CSRF.
- /movil/tabletas/        Gestión web de las tabletas (alta, código de vinculación, revocar).
- /movil/pin/             Cada persona configura su PIN de tableta.
"""
import functools
import hashlib
import json

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.staticfiles.storage import staticfiles_storage
from django.core.cache import caches
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from cuentas import ambito
from cuentas.auditoria import ip_cliente
from organizacion.models import Equipo

from . import datos, operaciones
from .models import Dispositivo, OperacionSync, PinUsuario, normalizar_codigo, resumen
from .textos import TEXTOS

VERSION_APP = "1"
# Ficheros que el service worker guarda para abrir la aplicación sin conexión.
ESTATICOS_APP = [
    "vendor/tabler/css/tabler.min.css",
    "vendor/tabler-icons/tabler-icons.min.css",
    "vendor/tabler-icons/fonts/tabler-icons.woff2",
    "movil/movil.css",
    "movil/almacen.js",
    "movil/sync.js",
    "movil/app.js",
    "movil/icono-192.png",
    "movil/icono-512.png",
    "movil/icono-maskable-512.png",
]
MAX_FALLOS_VINCULAR = 10


# --- autenticación del dispositivo ---------------------------------------------------------
def con_dispositivo(vista):
    @functools.wraps(vista)
    def envoltura(request, *args, **kwargs):
        cabecera = request.headers.get("Authorization", "")
        esquema, _sep, token = cabecera.partition(" ")
        disp = None
        if esquema == "Dispositivo" and token.strip():
            disp = (Dispositivo.objects.select_related("equipo", "empresa")
                    .filter(token_hash=resumen(token.strip()), activo=True).first())
        if disp is None or not disp.empresa.activa or not disp.equipo.activo:
            return JsonResponse({"error": "no_autorizado",
                                 "mensaje": _("Esta tableta no está vinculada o se ha revocado.")}, status=401)
        ahora = timezone.now()
        if disp.ultimo_contacto is None or (ahora - disp.ultimo_contacto).total_seconds() > 60:
            Dispositivo.objects.filter(pk=disp.pk).update(
                ultimo_contacto=ahora, ultima_ip=ip_cliente(request),
                agente=request.headers.get("User-Agent", "")[:250])
        request.dispositivo = disp
        return vista(request, *args, **kwargs)
    return csrf_exempt(envoltura)


def _cuerpo_json(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return None


# --- API de la tableta ------------------------------------------------------------------------
@csrf_exempt
@require_POST
def api_vincular(request):
    """Canjea un código de vinculación por el token de la tableta."""
    cache = caches["seguridad"]
    clave = f"movil-vincular-{ip_cliente(request)}"
    fallos = cache.get(clave, 0)
    if fallos >= MAX_FALLOS_VINCULAR:
        return JsonResponse({"error": "bloqueado", "mensaje": _("Demasiados intentos. Espera unos minutos.")},
                            status=429)
    cuerpo = _cuerpo_json(request) or {}
    codigo = normalizar_codigo(cuerpo.get("codigo"))
    disp = None
    if len(codigo) == 10:
        disp = (Dispositivo.objects.select_related("equipo", "empresa")
                .filter(codigo_hash=resumen(codigo), activo=True, codigo_caduca__gt=timezone.now()).first())
    if disp is None:
        cache.set(clave, fallos + 1, 15 * 60)
        return JsonResponse({"error": "codigo", "mensaje": _("El código no es válido o ha caducado.")}, status=400)
    token = disp.vincular()
    Dispositivo.objects.filter(pk=disp.pk).update(ultimo_contacto=timezone.now(), ultima_ip=ip_cliente(request),
                                                  agente=request.headers.get("User-Agent", "")[:250])
    return JsonResponse({"token": token, "dispositivo": {"id": disp.pk, "nombre": disp.nombre,
                                                         "equipo": disp.equipo.nombre}})


@require_GET
@con_dispositivo
def api_estado(request):
    return JsonResponse({"ok": True, "ahora": timezone.now().isoformat(), "version": VERSION_APP})


@require_GET
@con_dispositivo
def api_datos(request):
    respuesta = JsonResponse(datos.construir(request.dispositivo))
    respuesta["Cache-Control"] = "no-store"
    return respuesta


@require_POST
@con_dispositivo
def api_enviar(request):
    cuerpo = _cuerpo_json(request)
    if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get("operaciones"), list):
        return JsonResponse({"error": "formato"}, status=400)
    resultados = operaciones.aplicar_lote(request.dispositivo, cuerpo["operaciones"])
    return JsonResponse({"resultados": resultados, "ahora": timezone.now().isoformat()})


@require_POST
@con_dispositivo
def api_foto(request):
    try:
        op = json.loads(request.POST.get("operacion") or "")
    except ValueError:
        return JsonResponse({"error": "formato"}, status=400)
    resultado = operaciones.aplicar(request.dispositivo, op, archivo=request.FILES.get("foto"))
    return JsonResponse({"resultado": resultado, "ahora": timezone.now().isoformat()})


# --- aplicación (PWA) --------------------------------------------------------------------------
def _textos():
    textos = {}
    for codigo, _nombre in settings.LANGUAGES:
        with translation.override(codigo):
            textos[codigo] = {clave: str(valor) for clave, valor in TEXTOS.items()}
    return textos


def _version_estaticos():
    urls = [static(r) for r in ESTATICOS_APP]
    return hashlib.sha256((VERSION_APP + "|" + "|".join(urls)).encode()).hexdigest()[:16], urls


@never_cache
def app(request):
    version, _urls = _version_estaticos()
    config = {
        "version": version,
        "api": {"vincular": reverse("movil:api_vincular"), "estado": reverse("movil:api_estado"),
                "datos": reverse("movil:api_datos"), "enviar": reverse("movil:api_enviar"),
                "foto": reverse("movil:api_foto")},
        "sw": reverse("movil:sw"),
        "idiomas": [{"codigo": c, "nombre": n} for c, n in settings.LANGUAGES],
        "textos": _textos(),
    }
    return render(request, "movil/app.html", {"config": config})


@never_cache
def service_worker(request):
    version, urls = _version_estaticos()
    cuerpo = render(request, "movil/sw.js", {
        "version": version, "precarga": json.dumps([reverse("movil:app"), reverse("movil:manifest")] + urls),
        "inicio": json.dumps(reverse("movil:app")),
        "urls_api": json.dumps({"vincular": reverse("movil:api_vincular"), "estado": reverse("movil:api_estado"),
                                "datos": reverse("movil:api_datos"), "enviar": reverse("movil:api_enviar"),
                                "foto": reverse("movil:api_foto")}),
        "almacen": json.dumps(static("movil/almacen.js")), "sync": json.dumps(static("movil/sync.js")),
    }).content
    respuesta = HttpResponse(cuerpo, content_type="text/javascript; charset=utf-8")
    respuesta["Cache-Control"] = "no-cache"
    return respuesta


def manifest(request):
    inicio = reverse("movil:app")
    contenido = {
        "name": "GesZoo · " + _("Tableta"), "short_name": "GesZoo", "id": inicio, "start_url": inicio,
        "scope": inicio, "display": "standalone", "orientation": "any", "background_color": "#f6f8fb",
        "theme_color": "#2f7d4f", "lang": translation.get_language() or "es",
        "icons": [
            {"src": static("movil/icono-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": static("movil/icono-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": static("movil/icono-maskable-512.png"), "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"},
        ],
    }
    respuesta = JsonResponse(contenido, content_type="application/manifest+json")
    respuesta["Cache-Control"] = "no-cache"
    return respuesta


# --- gestión web de tabletas ------------------------------------------------------------------
def _equipos(request):
    return ambito.nodos_permitidos(request.user, Equipo, request.empresa)


def _visibles(request):
    return Dispositivo.objects.filter(equipo__in=_equipos(request)).select_related("equipo", "creado_por")


class DispositivoForm(forms.ModelForm):
    class Meta:
        model = Dispositivo
        fields = ["nombre", "equipo"]

    def __init__(self, *args, equipos=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["equipo"].queryset = equipos
        for campo in self.fields.values():
            campo.widget.attrs.setdefault("class", "form-select" if isinstance(campo.widget, forms.Select)
                                          else "form-control")


@login_required
def tabletas(request):
    ambito.exigir(request.user, "dispositivos.ver")
    lista = _visibles(request).order_by("-activo", "equipo__nombre", "nombre")
    return render(request, "movil/tabletas.html", {
        "tabletas": lista, "puede_crear": request.user.puede("dispositivos", "crear"),
        "url_app": request.build_absolute_uri(reverse("movil:app")),
    })


@login_required
def nueva_tableta(request):
    ambito.exigir(request.user, "dispositivos.crear")
    form = DispositivoForm(request.POST or None, equipos=_equipos(request))
    if request.method == "POST" and form.is_valid():
        disp = form.save(commit=False)
        disp.creado_por = request.user
        disp.save()
        codigo = disp.nuevo_codigo()
        request.session[f"codigo_tableta_{disp.pk}"] = codigo
        return redirect("movil:tableta", pk=disp.pk)
    return render(request, "comun/formulario.html", {"form": form, "titulo": _("Nueva tableta"),
                                                     "url_cancelar": reverse("movil:tabletas")})


@login_required
def tableta(request, pk):
    ambito.exigir(request.user, "dispositivos.ver")
    disp = get_object_or_404(_visibles(request), pk=pk)
    codigo = request.session.pop(f"codigo_tableta_{disp.pk}", None)
    ops = (OperacionSync.objects.filter(dispositivo=disp).select_related("usuario").order_by("-recibida")[:100])
    return render(request, "movil/tableta.html", {
        "disp": disp, "codigo": codigo if disp.vinculable else None, "operaciones": ops,
        "usuarios": disp.usuarios(), "url_app": request.build_absolute_uri(reverse("movil:app")),
        "puede_editar": request.user.puede("dispositivos", "editar"),
        "minutos": settings.MOVIL_CODIGO_MINUTOS,
        "resumen": {e: OperacionSync.objects.filter(dispositivo=disp, estado=e).count()
                    for e, _n in OperacionSync.ESTADOS},
    })


@login_required
@require_POST
def tableta_codigo(request, pk):
    ambito.exigir(request.user, "dispositivos.editar")
    disp = get_object_or_404(_visibles(request), pk=pk)
    request.session[f"codigo_tableta_{disp.pk}"] = disp.nuevo_codigo()
    messages.info(request, _("Código generado. El token anterior de la tableta deja de valer cuando se use."))
    return redirect("movil:tableta", pk=disp.pk)


@login_required
@require_POST
def tableta_revocar(request, pk):
    ambito.exigir(request.user, "dispositivos.editar")
    disp = get_object_or_404(_visibles(request), pk=pk)
    disp.revocar(request.user)
    messages.success(request, _("Tableta revocada: ya no puede enviar ni descargar datos."))
    return redirect("movil:tableta", pk=disp.pk)


# --- PIN de tableta ---------------------------------------------------------------------------------
TRIVIALES = {"0123", "1234", "12345", "123456", "1234567", "12345678", "4321", "654321", "87654321"}


class PinForm(forms.Form):
    pin = forms.CharField(label=gettext_lazy("PIN nuevo"), min_length=4, max_length=8,
                          widget=forms.PasswordInput(attrs={"inputmode": "numeric", "autocomplete": "new-password",
                                                            "class": "form-control", "pattern": "[0-9]*"}),
                          help_text=gettext_lazy("De 4 a 8 cifras. Mejor 6 o más."))
    repetir = forms.CharField(label=gettext_lazy("Repite el PIN"), min_length=4, max_length=8,
                              widget=forms.PasswordInput(attrs={"inputmode": "numeric", "class": "form-control",
                                                                "autocomplete": "new-password", "pattern": "[0-9]*"}))

    def clean_pin(self):
        pin = self.cleaned_data["pin"]
        if not pin.isdigit():
            raise forms.ValidationError(_("Solo cifras."))
        if len(set(pin)) == 1 or pin in TRIVIALES:
            raise forms.ValidationError(_("Ese PIN es demasiado fácil de adivinar."))
        return pin

    def clean(self):
        datos_form = super().clean()
        if datos_form.get("pin") and datos_form.get("pin") != datos_form.get("repetir"):
            self.add_error("repetir", _("Los dos PIN no coinciden."))
        return datos_form


@login_required
def pin(request):
    u = request.user
    if u.es_admin_global:
        raise PermissionDenied
    actual = PinUsuario.objects.filter(usuario=u).first()
    if request.method == "POST" and request.POST.get("accion") == "quitar":
        if actual:
            actual.delete()
        messages.success(request, _("PIN eliminado: ya no podrás trabajar en las tabletas hasta crear otro."))
        return redirect("movil:pin")
    form = PinForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        PinUsuario.establecer(u, form.cleaned_data["pin"])
        messages.success(request, _("PIN guardado. Las tabletas lo recibirán en su próxima sincronización."))
        return redirect("movil:pin")
    return render(request, "movil/pin.html", {"form": form, "actual": actual})
