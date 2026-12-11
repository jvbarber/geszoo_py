"""Pantallas de seguridad: resumen, sesiones, accesos, auditoría, errores y avisos.

Quién ve qué:
  - El superadministrador, todo (filtrado por la empresa elegida en el selector).
  - Con «seguridad.ver», lo de la propia empresa (accesos, sesiones, auditoría y avisos);
    con «seguridad.editar» además cierra sesiones, desbloquea cuentas y gestiona los avisos
    de su empresa.
  - Errores de la aplicación y la API: solo el superadministrador.
"""
import datetime as dt
import json

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required, login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.db.models.functions import TruncDate
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from core.forms import EstiloTabler
from core.tablas import Columna, TablaRemota
from cuentas.auditoria import registrar
from cuentas.models import EventoAuditoria, Usuario

from . import sesiones as gestor_sesiones
from .accesos import desbloquear
from .models import (BloqueoCuenta, NotificacionRegla, RegistroAcceso, RegistroError, SesionActiva,
                     describir_navegador, icono_dispositivo)

SUBNAV = "seguridad/_subnav.html"


def _volver(request, defecto):
    """Redirección a «next» solo si es una ruta de esta misma web."""
    from django.utils.http import url_has_allowed_host_and_scheme

    siguiente = request.POST.get("next") or ""
    if siguiente and url_has_allowed_host_and_scheme(siguiente, {request.get_host()}, require_https=request.is_secure()):
        return redirect(siguiente)
    return redirect(defecto)


# ------------------------------------------------------------------------------ permisos
def exigir(request, accion="ver"):
    u = request.user
    if not (u.es_admin_global or u.tiene(f"seguridad.{accion}")):
        raise PermissionDenied


def exigir_superadmin(request):
    if not request.user.es_admin_global:
        raise PermissionDenied


def empresa_filtro(request):
    """None = toda la plataforma (solo el superadministrador sin empresa elegida)."""
    return request.empresa if request.user.es_admin_global else request.user.empresa


def por_empresa(qs, request, campo="empresa"):
    empresa = empresa_filtro(request)
    if empresa is None:
        return qs if request.user.es_admin_global else qs.none()
    return qs.filter(**{campo: empresa})


def usuarios_visibles(request):
    qs = Usuario.objects.all()
    if request.user.es_admin_global:
        return qs.filter(empresa=request.empresa) if request.empresa else qs
    return qs.filter(empresa=request.user.empresa, es_admin_global=False)


# ------------------------------------------------------------------------------- resumen
@login_required
def resumen(request):
    exigir(request)
    ahora = timezone.now()
    desde = ahora - dt.timedelta(days=14)
    accesos = por_empresa(RegistroAcceso.objects.all(), request)
    diarios = {f["d"]: f for f in accesos.filter(fecha__gte=desde).annotate(d=TruncDate("fecha")).values("d").annotate(
        ok=Count("pk", filter=Q(tipo="login")), ko=Count("pk", filter=Q(tipo__in=["fallo", "bloqueado", "mfa_fallo"])))}
    dias = [timezone.localdate() - dt.timedelta(days=i) for i in range(13, -1, -1)]
    ultimas24 = accesos.filter(fecha__gte=ahora - dt.timedelta(hours=24))
    sesiones = gestor_sesiones.vivas(SesionActiva.objects.filter(usuario__in=usuarios_visibles(request))
                                     .select_related("usuario"))
    bloqueos = BloqueoCuenta.objects.activos().filter(usuario__in=usuarios_visibles(request)).select_related("usuario")
    ctx = {
        "subnav": SUBNAV, "pestana": "resumen",
        "n_sesiones": len(sesiones), "n_usuarios": len({s.usuario_id for s in sesiones}),
        "n_ok": ultimas24.filter(tipo="login").count(),
        "n_ko": ultimas24.filter(tipo__in=["fallo", "bloqueado", "mfa_fallo"]).count(),
        "bloqueos": bloqueos,
        "fallidos": accesos.filter(tipo__in=["fallo", "bloqueado", "mfa_fallo", "bloqueo_cuenta"])
        .select_related("usuario")[:8],
        "grafico": {"etiquetas": [d.strftime("%d/%m") for d in dias],
                    "ok": [diarios.get(d, {}).get("ok", 0) for d in dias],
                    "ko": [diarios.get(d, {}).get("ko", 0) for d in dias],
                    "txt": {"ok": _("Entradas correctas"), "ko": _("Intentos fallidos")}},
        "eventos": por_empresa(EventoAuditoria.objects.exclude(tipo__startswith="dato_"), request)
        .select_related("usuario")[:8],
        "puede_editar": request.user.es_admin_global or request.user.tiene("seguridad.editar"),
    }
    if request.user.es_admin_global:
        from api.models import ConfiguracionAPI

        errores = RegistroError.objects.all()
        if request.empresa:
            errores = errores.filter(empresa=request.empresa)
        ctx["errores_nuevos"] = errores.filter(estado="nuevo").count()
        ctx["errores_semana"] = errores.filter(fecha__gte=ahora - dt.timedelta(days=7)).count()
        ctx["errores_recientes"] = errores.filter(estado__in=["nuevo", "en_proceso"])[:6]
        ctx["api"] = ConfiguracionAPI.estado()
    return render(request, "seguridad/resumen.html", ctx)


# ------------------------------------------------------------------------------ sesiones
@login_required
def sesiones(request):
    exigir(request)
    lista = gestor_sesiones.vivas(SesionActiva.objects.filter(usuario__in=usuarios_visibles(request))
                                  .select_related("usuario", "usuario__empresa").order_by("usuario__nombre", "-vista"))
    usuarios = {}
    ahora = timezone.now()
    for s in lista:
        s.icono = icono_dispositivo(s.user_agent)
        s.inactiva_min = int((ahora - s.vista).total_seconds() // 60)
        s.propia = s.session_key == request.session.session_key
        usuarios.setdefault(s.usuario, []).append(s)
    return render(request, "seguridad/sesiones.html", {
        "subnav": SUBNAV, "pestana": "sesiones", "usuarios": usuarios.items(), "total": len(lista),
        "puede_editar": request.user.es_admin_global or request.user.tiene("seguridad.editar")})


@login_required
@require_POST
def cerrar_sesion(request, pk):
    exigir(request, "editar")
    s = get_object_or_404(SesionActiva.objects.filter(usuario__in=usuarios_visibles(request)), pk=pk)
    if s.session_key == request.session.session_key:
        messages.warning(request, _("Para cerrar tu propia sesión usa «Salir»."))
        return redirect("seguridad:sesiones")
    from .accesos import anotar

    gestor_sesiones.cerrar(s)
    anotar(request, "cerrada", usuario=s.usuario, exito=True)
    registrar("sesion_cerrada", request, detalle={"usuario": s.usuario.email, "sesion": s.sesion_id},
              modelo="cuentas.Usuario", objeto_id=s.usuario_id)
    messages.success(request, _("Sesión cerrada."))
    return _volver(request, "seguridad:sesiones")


@login_required
@require_POST
def cerrar_sesiones_usuario(request, pk):
    exigir(request, "editar")
    u = get_object_or_404(usuarios_visibles(request), pk=pk)
    n = gestor_sesiones.cerrar_sesiones_usuario(u, excepto=request.session.session_key)
    if n:
        from .accesos import anotar

        anotar(request, "cerrada", usuario=u, exito=True)
    registrar("sesiones_cerradas", request, detalle={"usuario": u.email, "n": n}, modelo="cuentas.Usuario",
              objeto_id=u.pk)
    messages.success(request, _("Sesiones cerradas: %(n)s.") % {"n": n})
    return _volver(request, "seguridad:sesiones")


@login_required
def traza_sesion(request, sesion_id):
    """Todo lo ocurrido en una sesión: accesos, acciones y errores, en orden."""
    exigir(request)
    accesos = por_empresa(RegistroAcceso.objects.filter(sesion_id=sesion_id), request).select_related("usuario")
    eventos = por_empresa(EventoAuditoria.objects.filter(sesion_id=sesion_id), request).select_related("usuario")
    errores = RegistroError.objects.filter(sesion_id=sesion_id) if request.user.es_admin_global else []
    if not accesos and not eventos and not errores:
        raise Http404
    linea = ([{"fecha": a.fecha, "tipo": "acceso", "icono": "ti-login", "tono": "verde" if a.exito else "rojo",
               "titulo": a.get_tipo_display(), "texto": a.ip or "", "obj": a} for a in accesos]
             + [{"fecha": e.fecha, "tipo": "evento", "icono": _icono_evento(e.tipo),
                 "tono": "rojo" if e.resultado != "ok" else "azul", "titulo": etiqueta_evento(e.tipo),
                 "texto": texto_evento(e), "obj": e} for e in eventos]
             + [{"fecha": r.fecha, "tipo": "error", "icono": "ti-bug", "tono": "rojo", "titulo": _("Error"),
                 "texto": r.excepcion, "obj": r} for r in errores])
    linea.sort(key=lambda x: x["fecha"])
    primero = next((a for a in accesos if a.tipo == "login"), None) or (accesos[0] if accesos else None)
    usuario = (primero.usuario if primero else None) or next((e.usuario for e in eventos if e.usuario), None)
    return render(request, "seguridad/traza.html", {
        "subnav": SUBNAV, "pestana": "sesiones", "sesion_id": sesion_id, "linea": linea, "usuario": usuario,
        "inicio": linea[0]["fecha"] if linea else None, "fin": linea[-1]["fecha"] if linea else None,
        "acceso": primero, "dispositivo": describir_navegador(primero.user_agent) if primero else "",
        "viva": SesionActiva.objects.filter(sesion_id=sesion_id).first()})


# ------------------------------------------------------------------------------ accesos
class Accesos(TablaRemota):
    modelo = RegistroAcceso
    titulo = gettext_lazy("Registro de accesos")
    orden_defecto = ("-fecha",)
    template_name = "seguridad/accesos.html"
    columnas = [
        Columna("fecha", gettext_lazy("Fecha"), "fechahora", prioridad=0),
        Columna("email", gettext_lazy("Usuario"), prioridad=0),
        Columna("tipo", gettext_lazy("Qué"), "opcion", opciones=RegistroAcceso.Tipo.choices, prioridad=0),
        Columna("ip", gettext_lazy("IP")),
        Columna("user_agent", gettext_lazy("Dispositivo"), valor=lambda o: describir_navegador(o.user_agent)),
        Columna("sesion_id", gettext_lazy("Sesión"), orden=False,
                enlace=lambda o: reverse("seguridad:traza", args=[o.sesion_id]) if o.sesion_id else None),
    ]

    def comprobar(self, request):
        exigir(request)

    def base(self, request):
        return por_empresa(RegistroAcceso.objects.all(), request)

    def contexto(self, request):
        bloqueos = (BloqueoCuenta.objects.activos().filter(usuario__in=usuarios_visibles(request))
                    .select_related("usuario"))
        return {"subnav": SUBNAV, "pestana": "accesos", "bloqueos": bloqueos,
                "puede_editar": request.user.es_admin_global or request.user.tiene("seguridad.editar")}


@login_required
@require_POST
def desbloquear_cuenta(request, pk):
    exigir(request, "editar")
    bloqueo = get_object_or_404(BloqueoCuenta.objects.filter(usuario__in=usuarios_visibles(request)), usuario_id=pk)
    desbloquear(request, bloqueo)
    messages.success(request, _("Cuenta de %(u)s desbloqueada.") % {"u": bloqueo.usuario.email})
    return _volver(request, "seguridad:accesos")


# ----------------------------------------------------------------------------- auditoría
ETIQUETAS_EVENTO = {
    "dato_alta": gettext_lazy("Alta de un registro"), "dato_cambio": gettext_lazy("Cambio de un registro"),
    "dato_borrado": gettext_lazy("Borrado de un registro"), "exportacion": gettext_lazy("Exportación"),
    "permiso_denegado": gettext_lazy("Acceso sin permiso"), "sesion_cerrada": gettext_lazy("Sesión cerrada"),
    "sesiones_cerradas": gettext_lazy("Sesiones cerradas"), "cuenta_desbloqueada": gettext_lazy("Cuenta desbloqueada"),
    "mfa_configurado": gettext_lazy("Segundo factor configurado"),
    "restablecer_solicitado": gettext_lazy("Contraseña olvidada: enlace pedido"),
    "restablecer_hecho": gettext_lazy("Contraseña cambiada con el enlace"),
    "enlace_contrasena_enviado": gettext_lazy("Enlace de contraseña enviado"),
    "bloqueo_liberado_admin": gettext_lazy("Bloqueo de edición liberado"),
    "regla_aviso": gettext_lazy("Regla de aviso cambiada"), "error_estado": gettext_lazy("Estado de un error"),
    "api_activada": gettext_lazy("API activada"), "api_desactivada": gettext_lazy("API desactivada"),
    "api_token_creado": gettext_lazy("Token de la API creado"),
    "api_token_revocado": gettext_lazy("Token de la API revocado"),
}
ICONOS_EVENTO = {"dato_alta": "ti-circle-plus", "dato_cambio": "ti-pencil", "dato_borrado": "ti-trash",
                 "exportacion": "ti-download", "permiso_denegado": "ti-lock-x"}


def etiqueta_evento(tipo):
    return str(ETIQUETAS_EVENTO.get(tipo, tipo.replace("_", " ").capitalize()))


def _icono_evento(tipo):
    return ICONOS_EVENTO.get(tipo, "ti-point")


def nombre_modelo(etiqueta):
    from django.apps import apps

    try:
        return str(apps.get_model(etiqueta)._meta.verbose_name).capitalize()
    except (LookupError, ValueError):
        return etiqueta


def texto_evento(e):
    d = e.detalle or {}
    partes = []
    if e.modelo:
        partes.append(f"{nombre_modelo(e.modelo)} #{e.objeto_id}")
    if d.get("campos"):
        partes.append(", ".join(d["campos"]))
    for clave in ("texto", "ruta", "formato", "evento", "estado"):
        if d.get(clave):
            partes.append(str(d[clave]))
    if d.get("usuario") and not e.modelo:
        partes.append(str(d["usuario"]))
    return " · ".join(partes)[:300]


class Auditoria(TablaRemota):
    modelo = EventoAuditoria
    titulo = gettext_lazy("Auditoría")
    orden_defecto = ("-fecha",)
    template_name = "seguridad/lista.html"
    columnas = [
        Columna("fecha", gettext_lazy("Fecha"), "fechahora", prioridad=0),
        Columna("usuario_nombre", gettext_lazy("Usuario"), prioridad=0),
        Columna("tipo", gettext_lazy("Acción"), valor=lambda o: etiqueta_evento(o.tipo), prioridad=0),
        Columna("modelo", gettext_lazy("Registro"), valor=lambda o: (f"{nombre_modelo(o.modelo)} #{o.objeto_id}"
                                                                    if o.modelo else "")),
        Columna("detalle", gettext_lazy("Detalle"), orden=False, filtro=False, valor=texto_evento),
        Columna("resultado", gettext_lazy("Resultado")),
        Columna("ip", gettext_lazy("IP")),
        Columna("sesion_id", gettext_lazy("Sesión"), orden=False,
                enlace=lambda o: reverse("seguridad:traza", args=[o.sesion_id]) if o.sesion_id else None),
    ]

    def comprobar(self, request):
        exigir(request)

    def base(self, request):
        return por_empresa(EventoAuditoria.objects.all(), request)

    def filtrar(self, request, qs):
        tipo = request.GET.get("tipo")
        if tipo == "datos":
            qs = qs.filter(tipo__startswith="dato_")
        elif tipo == "seguridad":
            qs = qs.exclude(tipo__startswith="dato_")
        objeto = request.GET.get("modelo")
        if objeto:
            qs = qs.filter(modelo=objeto, objeto_id=request.GET.get("id", ""))
        return qs

    def contexto(self, request):
        extra = "&".join(f"{k}={v}" for k, v in request.GET.items() if k in ("tipo", "modelo", "id"))
        return {"subnav": SUBNAV, "pestana": "auditoria", "url_datos": request.path + "?json=1&" + extra,
                "filtros_rapidos": [("", _("Todo")), ("seguridad", _("Seguridad y gestión")),
                                    ("datos", _("Cambios de datos"))], "tipo": request.GET.get("tipo", "")}


# -------------------------------------------------------------------------------- errores
class Errores(TablaRemota):
    modelo = RegistroError
    titulo = gettext_lazy("Errores de la aplicación")
    orden_defecto = ("-fecha",)
    template_name = "seguridad/errores.html"
    columnas = [
        Columna("fecha", gettext_lazy("Fecha"), "fechahora", prioridad=0,
                enlace=lambda o: reverse("seguridad:error", args=[o.pk])),
        Columna("estado", gettext_lazy("Estado"), "opcion", opciones=RegistroError.Estado.choices, prioridad=0),
        Columna("origen", gettext_lazy("Origen"), "opcion", opciones=RegistroError.Origen.choices),
        Columna("excepcion", gettext_lazy("Error"), prioridad=0),
        Columna("url", gettext_lazy("Dirección")),
        Columna("usuario_nombre", gettext_lazy("Usuario")),
        Columna("uuid", gettext_lazy("Código"), valor=lambda o: o.uuid[:12]),
    ]

    def comprobar(self, request):
        exigir_superadmin(request)

    def base(self, request):
        qs = RegistroError.objects.all()
        return qs.filter(empresa=request.empresa) if request.empresa else qs

    def filtrar(self, request, qs):
        estado = request.GET.get("estado")
        if estado == "abiertos":
            return qs.filter(estado__in=["nuevo", "en_proceso"])
        return qs

    def contexto(self, request):
        base = self.base(request)
        hace7 = timezone.now() - dt.timedelta(days=7)
        grupos = (base.filter(estado__in=["nuevo", "en_proceso"]).values("huella", "codigo", "excepcion")
                  .annotate(n=Count("pk")).order_by("-n")[:6])
        for g in grupos:
            g["ultimo"] = base.filter(huella=g["huella"]).first()
        dias = [timezone.localdate() - dt.timedelta(days=i) for i in range(13, -1, -1)]
        por_dia = dict(base.filter(fecha__date__gte=dias[0]).annotate(d=TruncDate("fecha")).values_list("d")
                       .annotate(n=Count("pk")))
        estado = request.GET.get("estado", "")
        return {"subnav": SUBNAV, "pestana": "errores", "grupos": grupos,
                "n_nuevos": base.filter(estado="nuevo").count(), "n_semana": base.filter(fecha__gte=hace7).count(),
                "n_js": base.filter(fecha__gte=hace7, origen="js").count(),
                "n_tareas": base.filter(fecha__gte=hace7, origen="tarea").count(),
                "serie": [por_dia.get(d, 0) for d in dias], "estado": estado,
                "url_datos": request.path + "?json=1" + ("&estado=abiertos" if estado == "abiertos" else "")}


class EstadoErrorForm(EstiloTabler, forms.ModelForm):
    class Meta:
        model = RegistroError
        fields = ["estado", "notas"]
        widgets = {"notas": forms.Textarea(attrs={"rows": 3})}


@login_required
def error(request, pk):
    exigir_superadmin(request)
    obj = get_object_or_404(RegistroError, pk=pk)
    form = EstadoErrorForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        aplicar = request.POST.get("todos") == "1"
        if aplicar:
            RegistroError.objects.filter(huella=obj.huella, estado__in=["nuevo", "en_proceso"]).update(
                estado=obj.estado)
        registrar("error_estado", request, detalle={"uuid": obj.uuid, "estado": obj.estado, "todos": aplicar},
                  modelo="seguridad.RegistroError", objeto_id=obj.pk)
        messages.success(request, _("Error actualizado."))
        return redirect("seguridad:error", pk=obj.pk)
    repeticiones = RegistroError.objects.filter(huella=obj.huella)
    return render(request, "seguridad/error.html", {
        "subnav": SUBNAV, "pestana": "errores", "obj": obj, "form": form, "n_repeticiones": repeticiones.count(),
        "repeticiones": repeticiones.exclude(pk=obj.pk)[:10], "dispositivo": describir_navegador(obj.user_agent)})


@login_not_required
@require_POST
def error_js(request):
    """Errores del navegador (static/js/errores.js). Limitado por volumen."""
    from django.conf import settings
    from django.core.cache import caches

    from .errores import registrar_error

    c = caches["seguridad"]
    clave = f"errores-js:{timezone.now():%Y%m%d%H%M}"
    c.add(clave, 0, 120)
    if c.incr(clave) > settings.ERRORES_JS_POR_MINUTO:
        return JsonResponse({"ok": False}, status=429)
    try:
        datos = json.loads((request.body or b"{}").decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False}, status=400)
    if not isinstance(datos, dict):
        return JsonResponse({"ok": False}, status=400)
    detalle = f"{str(datos.get('fichero', ''))[:300]}:{str(datos.get('linea', ''))[:10]}".strip(":")
    registrar_error(origen="js", request=request, excepcion=str(datos.get("mensaje", ""))[:255] or "Error JS",
                    codigo="JavaScript", url=str(datos.get("pagina", ""))[:500],
                    traceback_txt=str(datos.get("stack", ""))[:6000] + (f"\n\n{detalle}" if detalle else ""),
                    notificar=True)
    return JsonResponse({"ok": True}, status=201)


# --------------------------------------------------------------------------------- avisos
EVENTOS_EMPRESA = {"accesos_denegados", "nuevo_usuario", "cambio_permisos", "exportacion_masiva", "borrado_masivo",
                   "permiso_denegado"}


class ReglaForm(EstiloTabler, forms.ModelForm):
    class Meta:
        model = NotificacionRegla
        fields = ["evento", "destinatarios", "activo"]
        widgets = {"destinatarios": forms.Textarea(attrs={"rows": 3, "placeholder": "persona@empresa.es"})}

    def __init__(self, *args, global_=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not global_:
            self.fields["evento"].choices = [(k, v) for k, v in NotificacionRegla.Evento.choices
                                             if k in EVENTOS_EMPRESA]


@login_required
def avisos(request):
    exigir(request)
    empresa = empresa_filtro(request)
    reglas = NotificacionRegla.objects.select_related("empresa")
    if request.user.es_admin_global:
        reglas = reglas.filter(Q(empresa__isnull=True) | Q(empresa=empresa)) if empresa else reglas
    else:
        reglas = reglas.filter(empresa=empresa)
    por_evento = {k: {"clave": k, "nombre": v, "reglas": []} for k, v in NotificacionRegla.Evento.choices
                  if request.user.es_admin_global or k in EVENTOS_EMPRESA}
    for r in reglas:
        if r.evento in por_evento:
            por_evento[r.evento]["reglas"].append(r)
    return render(request, "seguridad/avisos.html", {
        "subnav": SUBNAV, "pestana": "avisos", "eventos": por_evento.values(),
        "puede_editar": request.user.es_admin_global or request.user.tiene("seguridad.editar"),
        "errores_email": request.user.es_admin_global and not reglas.filter(evento="errores").exists()})


@login_required
def regla(request, pk=None):
    exigir(request, "editar")
    global_ = request.user.es_admin_global
    obj = None
    if pk:
        qs = NotificacionRegla.objects.all() if global_ else NotificacionRegla.objects.filter(
            empresa=request.user.empresa)
        obj = get_object_or_404(qs, pk=pk)
    form = ReglaForm(request.POST or None, instance=obj, global_=global_,
                     initial={"evento": request.GET.get("evento", "")})
    if request.method == "POST" and request.POST.get("borrar") and obj is not None:
        registrar("regla_aviso", request, detalle={"evento": obj.evento, "accion": "borrar"})
        obj.delete()
        messages.success(request, _("Regla borrada."))
        return redirect("seguridad:avisos")
    if request.method == "POST" and form.is_valid():
        r = form.save(commit=False)
        if obj is None:
            r.empresa = request.empresa if global_ else request.user.empresa
            if global_ and request.POST.get("toda_plataforma"):
                r.empresa = None
        r.full_clean()
        r.save()
        registrar("regla_aviso", request, detalle={"evento": r.evento, "accion": "guardar"})
        if request.POST.get("probar"):
            from .avisos import avisar

            ok = avisar(r.evento, _("Prueba de aviso: %(e)s") % {"e": r.get_evento_display()},
                        _("Este es un correo de prueba de la regla de aviso «%(e)s».") % {"e": r.get_evento_display()},
                        empresa=r.empresa)
            (messages.success if ok else messages.error)(
                request, _("Correo de prueba enviado.") if ok else _("No se pudo enviar el correo de prueba."))
        messages.success(request, _("Regla guardada."))
        return redirect("seguridad:avisos")
    return render(request, "seguridad/regla.html", {"subnav": SUBNAV, "pestana": "avisos", "form": form, "obj": obj,
                                                    "global": global_})


# -------------------------------------------------------------------- mis sesiones (todos)
@login_required
def mis_sesiones(request):
    lista = gestor_sesiones.vivas(SesionActiva.objects.filter(usuario=request.user))
    for s in lista:
        s.icono = icono_dispositivo(s.user_agent)
        s.propia = s.session_key == request.session.session_key
    if request.method == "POST":
        if request.POST.get("todas"):
            n = gestor_sesiones.cerrar_sesiones_usuario(request.user, excepto=request.session.session_key)
            registrar("sesiones_cerradas", request, detalle={"usuario": request.user.email, "n": n, "propias": True})
            messages.success(request, _("Se han cerrado tus otras sesiones (%(n)s).") % {"n": n})
        else:
            s = SesionActiva.objects.filter(usuario=request.user, pk=request.POST.get("sesion")).exclude(
                session_key=request.session.session_key).first()
            if s:
                gestor_sesiones.cerrar(s)
                registrar("sesion_cerrada", request, detalle={"usuario": request.user.email, "sesion": s.sesion_id,
                                                              "propias": True})
                messages.success(request, _("Sesión cerrada."))
        return redirect("seguridad:mis_sesiones")
    accesos = RegistroAcceso.objects.filter(usuario=request.user)[:15]
    return render(request, "seguridad/mis_sesiones.html", {"sesiones": lista, "accesos": accesos})
