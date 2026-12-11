"""
Diario de entrenos y actividades.

- dia: el día de un equipo, una tarjeta por individuo con sus sesiones y «+ Sesión».
- sesion_nueva / sesion_editar: formulario (bloqueo + versión al editar), con «guardar
  y siguiente individuo» como en el PHP.
- configuracion: herencia departamento → equipo → individuo (permiso diario_config).
"""
import datetime as dt

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Avg, Count, Prefetch, Q
from django.db.models.functions import TruncWeek
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from core.models import ConflictoVersion
from core.tablas import Columna, TablaRemota
from core.vistas import CrearRegistro
from cuentas import ambito
from edicion import bloqueos
from edicion.vistas import MENSAJE_BLOQUEADO, MENSAJE_CONFLICTO
from individuos.models import Individuo
from organizacion.models import Departamento, Equipo

from . import servicios
from .configuracion import resolver
from .forms import ComportamientoForm, ConfigForm, RolEntrenadorForm, SesionForm
from .models import (BLOQUE_INFO, BLOQUES, DECIMALES, Comportamiento, ConfiguracionDiario, ParticipanteSesion,
                     ReglaComportamiento, RolEntrenador, SesionDiario, ValorComportamiento, redondear)


def _exigir(usuario, accion, modulo="diario"):
    if not usuario.puede(modulo, accion):
        raise PermissionDenied


def _individuos(request):
    return ambito.filtrar(Individuo.objects.all(), request.user, compartidos="equipos_compartidos",
                          empresa=request.empresa)


def _sesiones(request):
    return ambito.filtrar(SesionDiario.objects.all(), request.user, compartidos="individuo__equipos_compartidos",
                          empresa=request.empresa)


# --- Día de un equipo -------------------------------------------------------------------
@login_required
def dia(request):
    _exigir(request.user, "ver")
    equipos = ambito.nodos_permitidos(request.user, Equipo, request.empresa).select_related(
        "sede", "division", "departamento")
    fecha = parse_date(request.GET.get("fecha") or "") or timezone.localdate()
    equipo = equipos.filter(pk=request.GET.get("equipo") or 0).first() or equipos.first()
    tarjetas = []
    if equipo is not None:
        individuos = (Individuo.objects.filter(Q(equipo=equipo) | Q(equipos_compartidos=equipo), estado="activo")
                      .select_related("especie").distinct().order_by("nombre"))
        sesiones = (SesionDiario.objects.filter(fecha=fecha, individuo__in=individuos)
                    .prefetch_related(Prefetch("participantes", ParticipanteSesion.objects.select_related("personal")))
                    .annotate(n_valores=Count("valores")).order_by("hora_inicio"))
        por_individuo = {}
        for s in sesiones:
            por_individuo.setdefault(s.individuo_id, []).append(s)
        for ind in individuos:
            lista = por_individuo.get(ind.pk, [])
            tarjetas.append({"individuo": ind, "sesiones": lista,
                             "minutos": sum(s.duracion_min for s in lista)})
    hechos = sum(1 for t in tarjetas if t["sesiones"])
    return render(request, "diario/dia.html", {
        "fecha": fecha, "equipo": equipo, "equipos": equipos, "tarjetas": tarjetas,
        "hechos": hechos, "total": len(tarjetas), "pct": round(100 * hechos / len(tarjetas)) if tarjetas else 0,
        "anterior": fecha - dt.timedelta(days=1), "siguiente": fecha + dt.timedelta(days=1),
        "hoy": timezone.localdate(), "puede_crear": request.user.puede("diario", "crear")})


# --- Formulario de sesión ------------------------------------------------------------------
def _txt_input(valor, decimales, crudo=False):
    """Valor para un <input type=number>: con punto y con los decimales configurados (4, no 4.00)."""
    if valor is None or valor == "":
        return ""
    if crudo:   # lo que tecleó el usuario si no era válido, para que lo corrija
        return str(valor)
    return str(redondear(valor, decimales))


def _contexto_formulario(request, individuo, form, config, filas=None, valores=None, errores_valores=None,
                         errores=None, sesion=None, token=None, comida=None):
    posibles = list(servicios.entrenadores_posibles(individuo))
    roles = list(servicios.roles_posibles(individuo.empresa))
    if filas is None:
        if sesion is not None:
            filas = [(p.personal_id, p.rol_id) for p in sesion.participantes.all()]
        else:
            propio = servicios.personal_del_usuario(request.user)
            filas = [(propio.pk, None)] if propio and propio.pk in {p.pk for p in posibles} else []
    rol_defecto = next((r.pk for r in roles if r.por_defecto), None)
    n_filas = max(config.entrenadores_min, len(filas))
    filas_form = [{"n": i + 1, "personal": filas[i][0] if i < len(filas) else None,
                   "rol": (filas[i][1] if i < len(filas) else None) or rol_defecto,
                   "obligatorio": i < config.entrenadores_min} for i in range(n_filas)]
    if valores is None:
        valores = ({v.comportamiento_id: v.valor for v in sesion.valores.all()} if sesion is not None else {})
    bloques = []
    for info, comps in config.por_bloque():
        bloques.append({"info": info, "comportamientos": [
            {"obj": c, "valor": valores.get(c.pk), "error": (errores_valores or {}).get(c.pk),
             "valor_txt": _txt_input(valores.get(c.pk), c.decimales, crudo=(errores_valores or {}).get(c.pk)),
             "min_txt": _txt_input(c.minimo, c.decimales), "max_txt": _txt_input(c.maximo, c.decimales),
             "paso_txt": _txt_input(c.paso_efectivo, c.decimales)} for c in comps]})
    ctx = {"individuo": individuo, "form": form, "config": config, "entrenadores": posibles, "roles": roles,
           "filas": filas_form, "bloques": bloques, "errores": errores or [], "sesion": sesion,
           "bloqueo_token": token, "max_filas": config.entrenadores_max,
           "siguiente": _siguiente_individuo(individuo, form)}
    ctx.update(_contexto_comida(request, individuo, form, sesion, comida))
    return ctx


def _contexto_comida(request, individuo, form, sesion, comida=None):
    """Tomas del día del individuo para anotar la comida dada en la sesión."""
    from alimentacion.models import Alimento

    if not request.user.puede("alimentacion", "ver"):
        return {}
    fecha = sesion.fecha if sesion is not None else (parse_date(str(form["fecha"].value() or "")) or
                                                     timezone.localdate())
    registros = servicios.registros_del_dia(individuo, fecha)
    propios = {a.registro_id: a.gramos for a in sesion.alimentos.all()} if sesion is not None else {}
    dados, extras = comida if comida is not None else (propios, [])
    filas = []
    for r in registros:
        de_esta = propios.get(r.pk, 0)
        otros = (r.consumido_g or 0) - de_esta          # lo consumido sin contar esta sesión
        pendiente = max(0, r.pautado_g - otros)
        filas.append({"r": r, "valor": dados.get(r.pk, ""), "otros": otros, "pendiente": pendiente,
                      "pct": round(float(otros) / float(r.pautado_g) * 100) if r.pautado_g else None})
    return {"comida_fecha": fecha, "comida_filas": filas, "comida_extras": extras,
            "puede_comida": request.user.puede("alimentacion", "editar"),
            "alimentos": list(Alimento.objects.para(individuo.empresa).order_by("nombre"))}


def _siguiente_individuo(individuo, form):
    """Siguiente individuo activo del mismo equipo (orden alfabético), como en el PHP."""
    return (Individuo.objects.filter(equipo_id=individuo.equipo_id, estado="activo", nombre__gt=individuo.nombre)
            .order_by("nombre").first())


def _procesar(request, individuo, sesion, config, token=None):
    form = SesionForm(request.POST, instance=sesion, config=config)
    filas = servicios.leer_entrenadores(request.POST)
    valores, errores_valores = servicios.leer_valores(request.POST, config.comportamientos)
    errores = servicios.validar_entrenadores(filas, config, servicios.entrenadores_posibles(individuo),
                                             servicios.roles_posibles(individuo.empresa))
    comida = None
    if request.user.puede("alimentacion", "editar"):
        from alimentacion.models import Alimento

        fecha = sesion.fecha if sesion.pk else (parse_date(request.POST.get("fecha_comida") or "") or None)
        registros = servicios.registros_del_dia(individuo, fecha) if fecha else []
        dados, extras, errores_comida = servicios.leer_comida(request.POST, registros,
                                                               Alimento.objects.para(individuo.empresa))
        comida = (dados, extras)
        errores += errores_comida
    if form.is_valid() and not errores and not errores_valores:
        obj = form.save(commit=False)
        obj.individuo = individuo
        if comida and (comida[0] or comida[1]) and fecha and obj.fecha != fecha:
            errores.append(_("Has cambiado la fecha: la comida anotada era de otro día. Quítala o vuelve a "
                             "abrir la sesión con la fecha correcta."))
        else:
            try:
                with transaction.atomic():
                    servicios.guardar(obj, form.cleaned_data.get("version_leida"), request.user, filas, valores)
                    tocados = servicios.aplicar_comida(obj, dict(comida[0]), comida[1], request.user) \
                        if comida is not None else []
            except ConflictoVersion:
                errores.append(MENSAJE_CONFLICTO)
            else:
                servicios.avisar_hoja(tocados)
                return obj, None
    return None, _contexto_formulario(request, individuo, form, config, filas, valores, errores_valores, errores,
                                      sesion if sesion.pk else None, token, comida)


def _destino_tras_guardar(request, obj):
    if request.POST.get("accion") == "siguiente":
        sig = _siguiente_individuo(obj.individuo, None)
        if sig is not None:
            return reverse("diario:nueva", args=[sig.pk]) + f"?fecha={obj.fecha:%Y-%m-%d}"
        messages.info(request, _("Era el último individuo del equipo."))
    return reverse("diario:dia") + f"?equipo={obj.individuo.equipo_id}&fecha={obj.fecha:%Y-%m-%d}"


@login_required
def sesion_nueva(request, individuo):
    _exigir(request.user, "crear")
    ind = get_object_or_404(_individuos(request).select_related("especie", "equipo"), pk=individuo, estado="activo")
    config = resolver(individuo=ind)
    if request.method == "POST":
        obj, ctx = _procesar(request, ind, SesionDiario(individuo=ind), config)
        if obj is not None:
            messages.success(request, _("Sesión %(n)s de %(nombre)s guardada.") % {"n": obj.numero, "nombre": ind.nombre})
            return redirect(_destino_tras_guardar(request, obj))
    else:
        fecha = parse_date(request.GET.get("fecha") or "") or timezone.localdate()
        ahora = timezone.localtime().time().replace(second=0, microsecond=0)
        form = SesionForm(config=config, initial={"fecha": fecha, "hora_inicio": ahora,
                                                   "duracion_min": config.duracion_defecto})
        ctx = _contexto_formulario(request, ind, form, config)
    ctx["numero"] = (SesionDiario.objects.filter(individuo=ind, fecha=ctx["form"]["fecha"].value() or
                                                 timezone.localdate()).count() + 1)
    return render(request, "diario/sesion_form.html", ctx)


@login_required
def sesion_editar(request, pk):
    _exigir(request.user, "editar")
    sesion = get_object_or_404(_sesiones(request).select_related("individuo__especie"), pk=pk)
    ind = sesion.individuo
    config = resolver(individuo=ind)
    # Los comportamientos ya valorados se muestran aunque la configuración haya cambiado.
    extra = Comportamiento.objects.filter(valores__sesion=sesion).exclude(pk__in=[c.pk for c in config.comportamientos])
    config.comportamientos += list(extra)
    if request.method == "POST":
        token = request.POST.get("bloqueo_token", "")
        if "cancelar" in request.POST:
            bloqueos.liberar("sesiondiario", sesion.pk, token)
            return redirect(sesion.get_absolute_url())
        if not bloqueos.asegurar("sesiondiario", sesion.pk, token, request.user):
            messages.error(request, MENSAJE_BLOQUEADO)
            return redirect(sesion.get_absolute_url())
        obj, ctx = _procesar(request, ind, sesion, config, token)
        if obj is not None:
            bloqueos.liberar("sesiondiario", sesion.pk, token)
            messages.success(request, _("Cambios guardados."))
            return redirect(_destino_tras_guardar(request, obj))
    else:
        ok, info = bloqueos.adquirir("sesiondiario", sesion.pk, request.user)
        if not ok:
            messages.warning(request, MENSAJE_BLOQUEADO)
            return redirect(sesion.get_absolute_url())
        form = SesionForm(instance=sesion, config=config)
        ctx = _contexto_formulario(request, ind, form, config, sesion=sesion, token=info.token)
    ctx["numero"] = sesion.numero
    return render(request, "diario/sesion_form.html", ctx)


@login_required
def sesion(request, pk):
    _exigir(request.user, "ver")
    s = get_object_or_404(_sesiones(request).select_related("individuo__especie", "equipo", "creado_por"), pk=pk)
    valores = {}
    for v in s.valores.select_related("comportamiento"):
        valores.setdefault(v.comportamiento.bloque, []).append(v)
    bloques = [(BLOQUE_INFO[c], valores[c]) for c, *_r in BLOQUES if c in valores]
    otras = SesionDiario.objects.filter(individuo=s.individuo, fecha=s.fecha).order_by("numero")
    return render(request, "diario/sesion.html", {
        "s": s, "bloques": bloques, "otras": otras,
        "comida": s.alimentos.select_related("registro__alimento") if request.user.puede("alimentacion", "ver")
        else None,
        "participantes": s.participantes.select_related("personal", "rol")})


@login_required
@require_POST
def sesion_borrar(request, pk):
    _exigir(request.user, "borrar")
    s = get_object_or_404(_sesiones(request), pk=pk)
    if bloqueos.estado("sesiondiario", s.pk) is not None:
        messages.error(request, MENSAJE_BLOQUEADO)
        return redirect(s.get_absolute_url())
    destino = reverse("diario:dia") + f"?equipo={s.equipo_id}&fecha={s.fecha:%Y-%m-%d}"
    with transaction.atomic():
        tocados = servicios.retirar_comida(s, request.user)
        s.delete()
    servicios.avisar_hoja([r for r in tocados if r.pk])
    messages.success(request, _("Sesión borrada."))
    return redirect(destino)


class Historial(TablaRemota):
    modelo = SesionDiario
    modulo = "diario"
    titulo = gettext_lazy("Historial del diario")
    compartidos = "individuo__equipos_compartidos"
    relacionados = ("individuo", "equipo")
    orden_defecto = ("-fecha", "-hora_inicio")
    columnas = [
        Columna("fecha", gettext_lazy("Fecha"), "fecha", prioridad=0, enlace=lambda o: o.get_absolute_url()),
        Columna("hora_inicio", gettext_lazy("Inicio"), filtro=False),
        Columna("individuo__nombre", gettext_lazy("Individuo"), prioridad=0),
        Columna("numero", gettext_lazy("Sesión"), "numero"),
        Columna("duracion_min", gettext_lazy("Min"), "numero"),
        Columna("equipo__nombre", gettext_lazy("Equipo")),
        Columna("participantes__personal__nombre", gettext_lazy("Entrenadores"), orden=False,
                valor=lambda o: ", ".join(p.personal.nombre_completo for p in o.participantes.all())),
    ]

    def base(self, request):
        return super().base(request).prefetch_related("participantes__personal").distinct()

    def filtrar(self, request, qs):
        i = request.GET.get("individuo")
        return qs.filter(individuo_id=i) if i and i.isdigit() else qs

    def contexto(self, request):
        i = request.GET.get("individuo")
        return {"url_datos": request.path + "?json=1" + (f"&individuo={i}" if i and i.isdigit() else ""),
                "acciones_extra": [{"url": reverse("diario:dia"), "texto": _("Diario del día"),
                                    "icono": "ti-calendar-event"}]}


@login_required
def graficos(request, individuo):
    """Evolución semanal (media) de cada comportamiento valorado del individuo."""
    _exigir(request.user, "ver")
    ind = get_object_or_404(_individuos(request), pk=individuo)
    try:
        dias = min(max(int(request.GET.get("dias", 365)), 30), 3650)
    except ValueError:
        dias = 365
    desde = timezone.localdate() - dt.timedelta(days=dias)
    filas = (ValorComportamiento.objects.filter(sesion__individuo=ind, sesion__fecha__gte=desde)
             .annotate(semana=TruncWeek("sesion__fecha")).values("comportamiento_id", "semana")
             .annotate(media=Avg("valor")).order_by("semana"))
    comps = {c.pk: c for c in Comportamiento.objects.filter(pk__in={f["comportamiento_id"] for f in filas})}
    series = {}
    for f in filas:
        # La media se redondea a los decimales del comportamiento (0 o 1).
        decimales = comps[f["comportamiento_id"]].decimales
        series.setdefault(f["comportamiento_id"], []).append([f["semana"].isoformat(),
                                                             round(float(f["media"]), decimales)])
    sesiones = (SesionDiario.objects.filter(individuo=ind, fecha__gte=desde).annotate(semana=TruncWeek("fecha"))
                .values("semana").annotate(n=Count("pk")).order_by("semana"))
    return JsonResponse({
        "comportamientos": [{"id": pk, "nombre": comps[pk].nombre, "bloque": comps[pk].bloque,
                             "decimales": comps[pk].decimales, "unidad": comps[pk].unidad,
                             "bloque_nombre": str(BLOQUE_INFO[comps[pk].bloque]["nombre"]),
                             "color": BLOQUE_INFO[comps[pk].bloque]["color"], "datos": datos}
                            for pk, datos in series.items()],
        "sesiones": [[s["semana"].isoformat(), s["n"]] for s in sesiones]})


# --- Configuración (supervisores) ----------------------------------------------------------
@login_required
def configuracion(request):
    _exigir(request.user, "ver", "diario_config")
    u, empresa = request.user, request.empresa
    departamentos = ambito.nodos_permitidos(u, Departamento, empresa).select_related("division", "sede")
    equipos = ambito.nodos_permitidos(u, Equipo, empresa)
    configurados = {("departamento", c.departamento_id) for c in ConfiguracionDiario.objects.filter(
        departamento__in=departamentos)}
    configurados |= {("equipo", c.equipo_id) for c in ConfiguracionDiario.objects.filter(equipo__in=equipos)}
    configurados |= {("individuo", c.individuo_id) for c in ConfiguracionDiario.objects.filter(
        individuo__equipo__in=equipos)}
    arbol = []
    deps = {d.pk: {"obj": d, "equipos": []} for d in departamentos}
    for e in equipos.select_related("departamento"):
        nodo = deps.setdefault(e.departamento_id, {"obj": e.departamento, "equipos": []})
        nodo["equipos"].append({"obj": e, "individuos": list(Individuo.objects.filter(
            equipo=e, estado="activo").select_related("especie").order_by("nombre"))})
    arbol = list(deps.values())
    return render(request, "diario/configuracion.html", {
        "arbol": arbol, "configurados": configurados,
        "n_comportamientos": Comportamiento.objects.para(empresa).count(),
        "puede_editar": u.puede("diario_config", "editar")})


def _objetivo(request, nivel, pk):
    u, empresa = request.user, request.empresa
    if nivel == "departamento":
        return get_object_or_404(ambito.nodos_permitidos(u, Departamento, empresa), pk=pk)
    if nivel == "equipo":
        return get_object_or_404(ambito.nodos_permitidos(u, Equipo, empresa), pk=pk)
    if nivel == "individuo":
        return get_object_or_404(_individuos(request).filter(equipo__in=ambito.nodos_permitidos(u, Equipo, empresa)),
                                 pk=pk)
    raise Http404


@login_required
def configuracion_editar(request, nivel, pk):
    _exigir(request.user, "ver", "diario_config")
    objetivo = _objetivo(request, nivel, pk)
    destino = {nivel: objetivo}
    heredado = resolver(hasta=nivel, **{k: v for k, v in destino.items()}) if nivel != "departamento" else resolver(
        hasta="departamento", departamento=objetivo)
    cfg = ConfiguracionDiario.objects.filter(**destino).first()
    reglas = {r.comportamiento_id: r.incluir for r in cfg.reglas.all()} if cfg else {}
    heredados = {c.pk for c in heredado.comportamientos}
    empresa = objetivo.empresa if nivel != "departamento" else objetivo.empresa
    comportamientos = list(Comportamiento.objects.para(empresa))
    inicial = {c: getattr(cfg, c) if cfg else None for c in ("entrenadores_min", "entrenadores_max",
                                                              "duracion_defecto")}
    for c in ("pedir_tipo_sesion", "pedir_interacciones"):
        valor = getattr(cfg, c) if cfg else None
        inicial[c] = "" if valor is None else ("1" if valor else "0")
    form = ConfigForm(request.POST or None, initial=inicial)
    puede = request.user.puede("diario_config", "editar")
    if request.method == "POST":
        if not puede:
            raise PermissionDenied
        if form.is_valid():
            if cfg is None:
                cfg = ConfiguracionDiario(nivel=nivel, **destino)
            for campo in ("entrenadores_min", "entrenadores_max", "duracion_defecto", "pedir_tipo_sesion",
                          "pedir_interacciones"):
                setattr(cfg, campo, form.cleaned_data[campo])
            try:
                cfg.guardar_versionado(cfg.version if cfg.pk else None, usuario=request.user)
            except ConflictoVersion:
                messages.error(request, MENSAJE_CONFLICTO)
                return redirect(request.path)
            validos = {c.pk for c in comportamientos}
            nuevas = []
            for c_pk in validos:
                eleccion = request.POST.get(f"c_{c_pk}", "")
                if eleccion in ("1", "0"):
                    nuevas.append(ReglaComportamiento(configuracion=cfg, comportamiento_id=c_pk, incluir=eleccion == "1"))
            cfg.reglas.all().delete()
            ReglaComportamiento.objects.bulk_create(nuevas)
            messages.success(request, _("Configuración guardada."))
            return redirect("diario:configuracion")
    efectiva = resolver(**destino) if nivel != "departamento" else resolver(departamento=objetivo)
    activos = {c.pk for c in efectiva.comportamientos}
    grupos = []
    for codigo, *_r in BLOQUES:
        filas = [{"obj": c, "regla": {True: "1", False: "0"}.get(reglas.get(c.pk), ""),
                  "heredado": c.pk in heredados, "activo": c.pk in activos}
                 for c in comportamientos if c.bloque == codigo]
        grupos.append({"info": BLOQUE_INFO[codigo], "filas": filas})
    return render(request, "diario/configuracion_editar.html", {
        "objetivo": objetivo, "nivel": nivel, "form": form, "heredado": heredado, "efectiva": efectiva,
        "grupos": grupos, "puede_editar": puede, "cfg": cfg})


class Comportamientos(TablaRemota):
    modelo = Comportamiento
    modulo = "diario_config"
    titulo = gettext_lazy("Comportamientos del diario")
    orden_defecto = ("bloque", "orden", "nombre")
    url_nuevo = "diario:nuevo_comportamiento"
    permiso_nuevo = "diario_config.editar"
    columnas = [
        Columna("nombre", gettext_lazy("Comportamiento"), prioridad=0,
                enlace=lambda o: reverse("diario:comportamiento", args=[o.pk])),
        Columna("bloque", gettext_lazy("Bloque"), "opcion", opciones=[(c, n) for c, n, *_r in BLOQUES], prioridad=0),
        Columna("descripcion", gettext_lazy("Descripción")),
        Columna("minimo", gettext_lazy("Mín."), "numero"),
        Columna("maximo", gettext_lazy("Máx."), "numero"),
        Columna("decimales", gettext_lazy("Decimales"), "opcion", opciones=DECIMALES),
        Columna("unidad", gettext_lazy("Unidad")),
        Columna("activo", gettext_lazy("Activo"), "bool"),
    ]

    def base(self, request):
        return Comportamiento.objects.filter(Q(empresa__isnull=True) | Q(empresa=request.empresa or
                                                                           request.user.empresa))

    def contexto(self, request):
        return {"acciones_extra": [{"url": reverse("diario:configuracion"), "texto": _("Configuración"),
                                    "icono": "ti-adjustments"},
                                   {"url": reverse("diario:roles"), "texto": _("Roles de entrenador"),
                                    "icono": "ti-id-badge-2"}]}


class NuevoComportamiento(CrearRegistro):
    form_class = ComportamientoForm
    modulo = "diario_config"
    accion = "editar"
    titulo = gettext_lazy("Nuevo comportamiento")

    def guardar(self, request, form):
        obj = form.save(commit=False)
        obj.empresa = request.empresa or request.user.empresa
        obj.full_clean()
        obj.save()
        return obj

    def url_exito(self, obj):
        return reverse("diario:comportamientos")


@login_required
def comportamiento(request, pk):
    _exigir(request.user, "editar", "diario_config")
    empresa = request.empresa or request.user.empresa
    obj = get_object_or_404(Comportamiento.objects.filter(Q(empresa=empresa) | Q(empresa__isnull=True)), pk=pk)
    if obj.empresa_id is None and not request.user.es_admin_global:
        raise PermissionDenied
    form = ComportamientoForm(request.POST or None, instance=obj, usuario=request.user, empresa=empresa)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Guardado correctamente."))
        return redirect("diario:comportamientos")
    return render(request, "comun/formulario.html", {"form": form, "titulo": obj.nombre,
                                                     "url_cancelar": reverse("diario:comportamientos")})


@login_required
def roles(request):
    _exigir(request.user, "ver", "diario_config")
    empresa = request.empresa or request.user.empresa
    form = RolEntrenadorForm(request.POST or None, usuario=request.user, empresa=empresa)
    if request.method == "POST":
        _exigir(request.user, "editar", "diario_config")
        if form.is_valid():
            r = form.save(commit=False)
            r.empresa = empresa
            r.save()
            if r.por_defecto:
                RolEntrenador.objects.filter(empresa=empresa).exclude(pk=r.pk).update(por_defecto=False)
            messages.success(request, _("Guardado correctamente."))
            return redirect("diario:roles")
    return render(request, "diario/roles.html", {"roles": RolEntrenador.objects.para(empresa), "form": form})
