"""
Aplicación de las operaciones que envía una tableta.

Cada operación lleva: uuid (único), tipo («peso.crear», «alimentacion.anotar»...),
usuario (quien se identificó con su PIN en la tableta), momento (cuándo se anotó) y
datos. Reglas:

  - Sin conexión solo se AÑADEN datos. Los datos maestros (individuos, dietas, pautas,
    instalaciones, catálogos...) no tienen operaciones: no se pueden tocar.
  - Los registros sí se pueden CORREGIR (editar/borrar) durante MOVIL_DIAS_CORRECCION
    días, con el permiso correspondiente y enviando `base` (su `modificado` tal como lo
    vio la tableta). Si otro lo cambió entretanto, la operación queda en CONFLICTO y no
    se aplica.
  - Todo se limita al equipo de la tableta (individuos del equipo o compartidos con él,
    instalaciones y planes del equipo o de sus niveles superiores).
  - Idempotencia: una operación ya aplicada (mismo uuid) devuelve su resultado guardado.
    Una rechazada o en conflicto se puede reenviar con el mismo uuid.
  - Un registro creado sin conexión se referencia con `ref` (uuid de la operación que
    lo creó) hasta que la tableta conoce su id.
"""
import datetime as dt
import io
import logging
import uuid as uuidlib
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import connection, transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime, parse_time
from django.utils.translation import gettext as _

from . import datos as alcance
from . import serializar as ser
from .models import OperacionSync

log = logging.getLogger("geszoo.movil")
MAX_OPERACIONES = 500


class ErrorOperacion(Exception):
    def __init__(self, mensaje, campos=None):
        super().__init__(mensaje)
        self.mensaje = str(mensaje)
        self.campos = campos or {}


class Conflicto(Exception):
    def __init__(self, actual):
        super().__init__("conflicto")
        self.actual = actual


class Contexto:
    def __init__(self, dispositivo, usuario, momento, archivo=None):
        self.dispositivo = dispositivo
        self.usuario = usuario
        self.momento = momento
        self.archivo = archivo
        self.ahora = timezone.now()
        self.hoy = timezone.localdate()
        self.corregir_desde = alcance.desde_correccion(self.hoy)
        self.al_confirmar = []

    # --- permisos y alcance -------------------------------------------------------
    def exigir(self, codigo):
        if not self.usuario.tiene(codigo):
            raise ErrorOperacion(_("No tienes permiso para esta acción (%(p)s).") % {"p": codigo})

    def individuo(self, valor):
        try:
            return alcance.individuos(self.dispositivo).get(pk=int(valor))
        except (TypeError, ValueError, Exception):
            raise ErrorOperacion(_("El individuo no es de este equipo o no está activo."))

    def instalacion(self, valor):
        try:
            return alcance.instalaciones(self.dispositivo).get(pk=int(valor))
        except (TypeError, ValueError, Exception):
            raise ErrorOperacion(_("La instalación no es de este equipo."))

    def resolver(self, modelo, datos, campo="id", campo_ref="ref"):
        """Id de un registro: el del servidor o el creado por otra operación (ref)."""
        if datos.get(campo) not in (None, ""):
            try:
                return int(datos[campo])
            except (TypeError, ValueError):
                raise ErrorOperacion(_("Referencia no válida."))
        ref = datos.get(campo_ref)
        if ref:
            op = OperacionSync.objects.filter(
                uuid=_uuid(ref), estado=OperacionSync.APLICADA, empresa_id=self.dispositivo.empresa_id,
                content_type=ContentType.objects.get_for_model(modelo)).first()
            if op and op.objeto_id:
                return op.objeto_id
            raise ErrorOperacion(_("Depende de otro registro que aún no se ha guardado o fue rechazado."))
        raise ErrorOperacion(_("Falta indicar el registro."))

    def corregible(self, obj, fecha, base):
        """Comprueba la ventana de corrección y la versión que vio la tableta."""
        if fecha < self.corregir_desde:
            raise ErrorOperacion(_("Solo se pueden corregir registros de los últimos %(n)s días.")
                                 % {"n": settings.MOVIL_DIAS_CORRECCION})
        vista = _seguro(parse_datetime, base)
        if vista is None or timezone.is_naive(vista):
            raise ErrorOperacion(_("Falta la versión del registro."))
        if vista != obj.modificado:
            raise Conflicto(None)


# --- conversión de valores --------------------------------------------------------
def _uuid(valor):
    try:
        return uuidlib.UUID(str(valor))
    except (TypeError, ValueError, AttributeError):
        raise ErrorOperacion(_("Identificador de operación no válido."))


def _decimal(valor, campo, minimo=None, maximo=None, nulo=False):
    texto = str(valor if valor is not None else "").replace(",", ".").strip()
    if texto == "":
        if nulo:
            return None
        raise ErrorOperacion(_("Falta un valor."), {campo: _("Obligatorio.")})
    try:
        numero = Decimal(texto)
    except InvalidOperation:
        raise ErrorOperacion(_("Número no válido."), {campo: _("Número no válido.")})
    if not numero.is_finite() or (minimo is not None and numero < minimo) or (maximo is not None and numero > maximo):
        raise ErrorOperacion(_("Valor fuera de los límites."), {campo: _("Valor fuera de los límites.")})
    return numero


def _seguro(funcion, valor):
    """parse_date/parse_datetime/parse_time devuelven None si no encaja el formato, pero
    lanzan ValueError con valores imposibles (30 de febrero): ambos casos son «no válido»."""
    try:
        return funcion(str(valor or ""))
    except ValueError:
        return None


def _fecha(ctx, valor, campo="fecha", futuro=0):
    fecha = _seguro(parse_date, valor)
    if fecha is None:
        raise ErrorOperacion(_("Fecha no válida."), {campo: _("Fecha no válida.")})
    if fecha > ctx.hoy + dt.timedelta(days=futuro):
        raise ErrorOperacion(_("La fecha no puede ser futura."), {campo: _("La fecha no puede ser futura.")})
    if fecha < ctx.hoy - dt.timedelta(days=366):
        raise ErrorOperacion(_("La fecha es demasiado antigua."), {campo: _("La fecha es demasiado antigua.")})
    return fecha


def _fecha_hora(ctx, valor, campo="fecha_hora"):
    momento = _seguro(parse_datetime, valor)
    if momento is None:
        raise ErrorOperacion(_("Fecha y hora no válidas."), {campo: _("Fecha y hora no válidas.")})
    if timezone.is_naive(momento):
        momento = timezone.make_aware(momento)
    if momento > ctx.ahora + dt.timedelta(minutes=10):
        raise ErrorOperacion(_("La fecha no puede ser futura."), {campo: _("La fecha no puede ser futura.")})
    if momento.date() < ctx.hoy - dt.timedelta(days=366):
        raise ErrorOperacion(_("La fecha es demasiado antigua."), {campo: _("La fecha es demasiado antigua.")})
    return momento


def _hora(valor):
    if valor in (None, ""):
        return None
    hora = _seguro(parse_time, valor)
    if hora is None:
        raise ErrorOperacion(_("Hora no válida."))
    return hora


def _texto(valor, largo):
    return str(valor or "").strip()[:largo]


def _valoracion(valor):
    if valor in (None, ""):
        return None
    try:
        v = int(valor)
    except (TypeError, ValueError):
        raise ErrorOperacion(_("Valoración no válida."))
    if not 1 <= v <= 5:
        raise ErrorOperacion(_("Valoración no válida."))
    return v


def _si_no(valor):
    return {True: True, False: False, "si": True, "no": False, None: None, "": None}.get(valor, None)


def _validar(obj):
    try:
        obj.full_clean()
    except ValidationError as e:
        campos = {k: " ".join(str(m) for m in v) for k, v in getattr(e, "message_dict", {}).items()}
        mensaje = " ".join(campos.values()) or " ".join(str(m) for m in e.messages)
        raise ErrorOperacion(mensaje, campos)


# --- registro de manejadores -------------------------------------------------------
MANEJADORES = {}


def operacion(tipo):
    def registrar(funcion):
        MANEJADORES[tipo] = funcion
        return funcion
    return registrar


# --- peso ---------------------------------------------------------------------------
def _peso(ctx, datos, accion):
    from salud.models import Peso

    ctx.exigir(f"peso.{accion}")
    pk = ctx.resolver(Peso, datos)
    obj = Peso.objects.select_related("individuo").filter(pk=pk, individuo__in=alcance.individuos(ctx.dispositivo)).first()
    if obj is None:
        raise ErrorOperacion(_("El registro no existe o no es de este equipo."))
    ctx.corregible(obj, obj.fecha, datos.get("base"))
    return obj


def _rellenar_peso(ctx, obj, datos):
    obj.fecha = _fecha(ctx, datos.get("fecha"))
    obj.peso_kg = _decimal(datos.get("peso_kg"), "peso_kg", Decimal("0.001"), Decimal("99999"))
    obj.notas = _texto(datos.get("notas"), 200)
    _validar(obj)
    obj.save()
    return obj, {"fuera_de_umbral": obj.fuera_de_umbral()}


@operacion("peso.crear")
def peso_crear(ctx, datos):
    from salud.models import Peso

    ctx.exigir("peso.crear")
    obj = Peso(individuo=ctx.individuo(datos.get("individuo")), usuario=ctx.usuario)
    obj.empresa_id = obj.individuo.empresa_id
    return _rellenar_peso(ctx, obj, datos)


@operacion("peso.editar")
def peso_editar(ctx, datos):
    obj = _peso(ctx, datos, "editar")
    obj.usuario = ctx.usuario
    return _rellenar_peso(ctx, obj, datos)


@operacion("peso.borrar")
def peso_borrar(ctx, datos):
    obj = _peso(ctx, datos, "borrar")
    obj.delete()
    return None, {}


# --- hoja diaria: consumos y administraciones ---------------------------------------------
def _avisar_hoja(ctx, equipo_id, fecha, mensaje):
    from alimentacion.views import _avisar

    ctx.al_confirmar.append(lambda: _avisar(equipo_id, fecha, mensaje))


def _fecha_hoja(ctx, fecha):
    if fecha > ctx.hoy:
        raise ErrorOperacion(_("No se puede anotar un día futuro."))
    if fecha < ctx.corregir_desde:
        raise ErrorOperacion(_("Solo se pueden anotar los últimos %(n)s días.") % {"n": settings.MOVIL_DIAS_CORRECCION})


@operacion("alimentacion.anotar")
def alimentacion_anotar(ctx, datos):
    from alimentacion.models import RegistroAlimentacion

    ctx.exigir("alimentacion.editar")
    obj = (RegistroAlimentacion.objects.select_related("individuo", "alimento")
           .filter(pk=ctx.resolver(RegistroAlimentacion, datos), individuo__in=alcance.individuos(ctx.dispositivo))
           .first())
    if obj is None:
        raise ErrorOperacion(_("La línea de la hoja no existe o no es de este equipo."))
    _fecha_hoja(ctx, obj.fecha)
    ctx.corregible(obj, obj.fecha, datos.get("base"))
    obj.consumido_g = _decimal(datos.get("consumido_g"), "consumido_g", Decimal(0), Decimal(1_000_000), nulo=True)
    obj.observaciones = _texto(datos.get("observaciones"), 250)
    obj.usuario = ctx.usuario
    obj.save()
    _avisar_hoja(ctx, obj.individuo.equipo_id, obj.fecha, {
        "tipo": "consumo", "id": obj.pk, "valor": str(obj.consumido_g if obj.consumido_g is not None else ""),
        "kcal": str(obj.kcal or "")})
    return obj, {}


@operacion("administracion.anotar")
def administracion_anotar(ctx, datos):
    from salud.models import AdministracionPauta

    ctx.exigir("medicacion.editar")
    obj = (AdministracionPauta.objects.select_related("pauta__individuo", "pauta__producto")
           .filter(pk=ctx.resolver(AdministracionPauta, datos),
                   pauta__individuo__in=alcance.individuos(ctx.dispositivo)).first())
    if obj is None:
        raise ErrorOperacion(_("La administración no existe o no es de este equipo."))
    _fecha_hoja(ctx, obj.fecha)
    ctx.corregible(obj, obj.fecha, datos.get("base"))
    obj.administrada = _si_no(datos.get("administrada"))
    obj.hora_real = _hora(datos.get("hora_real")) if obj.administrada else None
    obj.notas = _texto(datos.get("notas"), 200)
    obj.usuario = ctx.usuario
    obj.save()
    valor = {True: "si", False: "no"}.get(obj.administrada, "")
    _avisar_hoja(ctx, obj.pauta.individuo.equipo_id, obj.fecha, {"tipo": "administracion", "id": obj.pk,
                                                                  "valor": valor})
    return obj, {}


# --- enriquecimiento -------------------------------------------------------------------
@operacion("enriquecimiento.anotar")
def enriquecimiento_anotar(ctx, datos):
    from enriquecimiento.models import SesionEnriquecimiento

    ctx.exigir("enriquecimiento.editar")
    obj = (SesionEnriquecimiento.objects.select_related("plan", "actividad")
           .filter(pk=ctx.resolver(SesionEnriquecimiento, datos), plan__in=alcance.planes(ctx.dispositivo)).first())
    if obj is None:
        raise ErrorOperacion(_("La actividad no existe o no es de este equipo."))
    _fecha_hoja(ctx, obj.fecha)
    ctx.corregible(obj, obj.fecha, datos.get("base"))
    obj.realizada = _si_no(datos.get("realizada"))
    obj.valoracion = _valoracion(datos.get("valoracion"))
    obj.notas = _texto(datos.get("notas"), 250)
    obj.usuario = ctx.usuario
    obj.save()
    return obj, {}


# --- controles de instalaciones ------------------------------------------------------------
def _guardar_control(ctx, control, datos):
    from instalaciones.models import Parametro, ParametroInstalacion, ValorControl

    control.fecha_hora = _fecha_hora(ctx, datos.get("fecha_hora"))
    control.notas = _texto(datos.get("notas"), 2000)
    valores = datos.get("valores") or {}
    if not isinstance(valores, dict):
        raise ErrorOperacion(_("Valores no válidos."))
    configurados = list(ParametroInstalacion.objects.filter(instalacion=control.instalacion,
                                                            parametro__activo=True).select_related("parametro"))
    nuevos, errores = [], {}
    for conf in configurados:
        p = conf.parametro
        bruto = valores.get(str(p.pk))
        vacio = bruto is None or (isinstance(bruto, str) and bruto.strip() == "")
        if vacio:
            if conf.obligatorio:
                errores[str(p.pk)] = _("%(p)s es obligatorio.") % {"p": p.nombre}
            continue
        v = ValorControl(parametro=p)
        try:
            if p.tipo == Parametro.NUMERO:
                v.valor_numero = _decimal(bruto, str(p.pk), Decimal("-9999999"), Decimal("9999999"))
                v.fuera_de_rango = conf.fuera_de_rango(v.valor_numero)
            elif p.tipo == Parametro.SI_NO:
                v.valor_si_no = _si_no(bruto)
                if v.valor_si_no is None:
                    raise ErrorOperacion(_("Valor no válido."))
                v.fuera_de_rango = v.valor_si_no is False
            else:
                v.valor_texto = _texto(bruto, 250)
                if p.tipo == Parametro.OPCION and v.valor_texto not in p.lista_opciones():
                    raise ErrorOperacion(_("Opción no válida."))
        except ErrorOperacion as e:
            errores[str(p.pk)] = f"{p.nombre}: {e.mensaje}"
            continue
        nuevos.append(v)
    if errores:
        raise ErrorOperacion(" ".join(errores.values()), errores)
    if not nuevos:
        raise ErrorOperacion(_("El control no tiene ningún valor."))
    control.save()
    control.valores.all().delete()
    for v in nuevos:
        v.control = control
    ValorControl.objects.bulk_create(nuevos)
    control.incidencias = sum(v.fuera_de_rango for v in nuevos)
    type(control).objects.filter(pk=control.pk).update(incidencias=control.incidencias)
    control.refresh_from_db()
    return control, {"incidencias": control.incidencias}


def _control(ctx, datos, accion):
    from instalaciones.models import Control

    ctx.exigir(f"controles.{accion}")
    obj = (Control.objects.select_related("instalacion")
           .filter(pk=ctx.resolver(Control, datos), instalacion__in=alcance.instalaciones(ctx.dispositivo)).first())
    if obj is None:
        raise ErrorOperacion(_("El control no existe o no es de este equipo."))
    ctx.corregible(obj, timezone.localtime(obj.fecha_hora).date(), datos.get("base"))
    return obj


@operacion("control.crear")
def control_crear(ctx, datos):
    from instalaciones.models import Control

    ctx.exigir("controles.crear")
    return _guardar_control(ctx, Control(instalacion=ctx.instalacion(datos.get("instalacion")), usuario=ctx.usuario),
                            datos)


@operacion("control.editar")
def control_editar(ctx, datos):
    obj = _control(ctx, datos, "editar")
    obj.usuario = ctx.usuario
    return _guardar_control(ctx, obj, datos)


@operacion("control.borrar")
def control_borrar(ctx, datos):
    _control(ctx, datos, "borrar").delete()
    return None, {}


# --- actividades y entrenamientos ------------------------------------------------------------
def _modulo_sesion(tipo):
    from actividades.views import MODULO

    return MODULO[tipo.categoria]


def _guardar_sesion(ctx, sesion, datos):
    from actividades.models import Conducta, EvaluacionConducta, Participacion

    sesion.fecha = _fecha(ctx, datos.get("fecha"))
    sesion.hora = _hora(datos.get("hora"))
    duracion = datos.get("duracion_min")
    sesion.duracion_min = int(_decimal(duracion, "duracion_min", Decimal(0), Decimal(1440))) if duracion not in (None, "") else None
    sesion.descripcion = _texto(datos.get("descripcion"), 5000)
    participantes = datos.get("participantes") or []
    if not isinstance(participantes, list) or not participantes:
        raise ErrorOperacion(_("Indica al menos un individuo."), {"participantes": _("Obligatorio.")})
    conductas = {c.pk: c for c in Conducta.objects.para(ctx.dispositivo.empresa_id)}
    filas, vistos = [], set()
    for p in participantes:
        ind = ctx.individuo((p or {}).get("individuo"))
        if ind.pk in vistos:
            continue
        vistos.add(ind.pk)
        evaluaciones = []
        if sesion.tipo.categoria == "entrenamiento":
            for e in p.get("evaluaciones") or []:
                try:
                    conducta, nivel = conductas[int(e.get("conducta"))], int(e.get("nivel"))
                except (TypeError, ValueError, KeyError):
                    raise ErrorOperacion(_("Conducta no válida."))
                if not 1 <= nivel <= 5:
                    raise ErrorOperacion(_("Nivel de conducta no válido."))
                evaluaciones.append((conducta, nivel, _texto(e.get("notas"), 200)))
        filas.append((ind, _valoracion(p.get("valoracion")), _texto(p.get("notas"), 250), evaluaciones))
    _validar(sesion)
    sesion.save()
    sesion.participaciones.all().delete()
    for ind, valoracion, notas, evaluaciones in filas:
        part = Participacion.objects.create(sesion=sesion, individuo=ind, valoracion=valoracion, notas=notas)
        vistas = set()
        for conducta, nivel, nota in evaluaciones:
            if conducta.pk not in vistas:
                vistas.add(conducta.pk)
                EvaluacionConducta.objects.create(participacion=part, conducta=conducta, nivel=nivel, notas=nota)
    return sesion, {}


def _sesion(ctx, datos, accion):
    from actividades.models import Sesion

    obj = (Sesion.objects.select_related("tipo")
           .filter(pk=ctx.resolver(Sesion, datos), equipo=ctx.dispositivo.equipo).first())
    if obj is None:
        raise ErrorOperacion(_("La sesión no existe o no es de este equipo."))
    ctx.exigir(f"{_modulo_sesion(obj.tipo)}.{accion}")
    ctx.corregible(obj, obj.fecha, datos.get("base"))
    return obj


@operacion("sesion.crear")
def sesion_crear(ctx, datos):
    from actividades.models import Sesion, TipoActividad

    tipo = TipoActividad.objects.para(ctx.dispositivo.empresa_id).filter(pk=datos.get("tipo") or 0).first()
    if tipo is None:
        raise ErrorOperacion(_("Tipo de actividad no válido."), {"tipo": _("Obligatorio.")})
    ctx.exigir(f"{_modulo_sesion(tipo)}.crear")
    sesion = Sesion(tipo=tipo, responsable=ctx.usuario)
    sesion.asignar_nodo(ctx.dispositivo.equipo)
    return _guardar_sesion(ctx, sesion, datos)


@operacion("sesion.editar")
def sesion_editar(ctx, datos):
    return _guardar_sesion(ctx, _sesion(ctx, datos, "editar"), datos)


@operacion("sesion.borrar")
def sesion_borrar(ctx, datos):
    _sesion(ctx, datos, "borrar").delete()
    return None, {}


# --- lesiones y seguimiento -------------------------------------------------------------------
GRAVEDADES = ("leve", "moderada", "grave")


def _rellenar_lesion(ctx, obj, datos):
    obj.fecha_inicio = _fecha(ctx, datos.get("fecha_inicio"), "fecha_inicio")
    obj.zona = _texto(datos.get("zona"), 100)
    obj.descripcion = _texto(datos.get("descripcion"), 5000)
    obj.gravedad = datos.get("gravedad") if datos.get("gravedad") in GRAVEDADES else "leve"
    obj.causa = _texto(datos.get("causa"), 150)
    _validar(obj)
    obj.save()
    return obj, {}


def _lesion(ctx, datos, accion, campo="id", campo_ref="ref"):
    from salud.models import Lesion

    if accion:
        ctx.exigir(f"fichas_medicas.{accion}")
    obj = (Lesion.objects.select_related("individuo")
           .filter(pk=ctx.resolver(Lesion, datos, campo, campo_ref),
                   individuo__in=alcance.individuos(ctx.dispositivo)).first())
    if obj is None:
        raise ErrorOperacion(_("La lesión no existe o no es de este equipo."))
    return obj


@operacion("lesion.crear")
def lesion_crear(ctx, datos):
    from salud.models import Lesion

    ctx.exigir("fichas_medicas.crear")
    obj = Lesion(individuo=ctx.individuo(datos.get("individuo")), creado_por=ctx.usuario)
    obj.empresa_id = obj.individuo.empresa_id
    return _rellenar_lesion(ctx, obj, datos)


@operacion("lesion.editar")
def lesion_editar(ctx, datos):
    obj = _lesion(ctx, datos, "editar")
    ctx.corregible(obj, obj.fecha_inicio, datos.get("base"))
    return _rellenar_lesion(ctx, obj, datos)


def _rellenar_seguimiento(ctx, obj, datos):
    from salud.models import Lesion

    obj.fecha = _fecha(ctx, datos.get("fecha"))
    obj.evolucion = _texto(datos.get("evolucion"), 5000)
    obj.tratamiento = _texto(datos.get("tratamiento"), 200)
    _validar(obj)
    obj.save()
    if datos.get("alta") is True and obj.lesion.fecha_fin is None:
        Lesion.objects.filter(pk=obj.lesion_id).update(fecha_fin=obj.fecha, modificado=timezone.now())
    return obj, {"alta": bool(datos.get("alta"))}


@operacion("seguimiento.crear")
def seguimiento_crear(ctx, datos):
    from salud.models import SeguimientoLesion

    ctx.exigir("fichas_medicas.editar")
    lesion = _lesion(ctx, datos, None, "lesion", "lesion_ref")
    return _rellenar_seguimiento(ctx, SeguimientoLesion(lesion=lesion, creado_por=ctx.usuario), datos)


def _seguimiento(ctx, datos, accion):
    from salud.models import SeguimientoLesion

    ctx.exigir(f"fichas_medicas.{accion}")
    obj = (SeguimientoLesion.objects.select_related("lesion")
           .filter(pk=ctx.resolver(SeguimientoLesion, datos),
                   lesion__individuo__in=alcance.individuos(ctx.dispositivo)).first())
    if obj is None:
        raise ErrorOperacion(_("El seguimiento no existe o no es de este equipo."))
    ctx.corregible(obj, obj.fecha, datos.get("base"))
    return obj


@operacion("seguimiento.editar")
def seguimiento_editar(ctx, datos):
    return _rellenar_seguimiento(ctx, _seguimiento(ctx, datos, "editar"), datos)


@operacion("seguimiento.borrar")
def seguimiento_borrar(ctx, datos):
    _seguimiento(ctx, datos, "borrar").delete()
    return None, {}


# --- observaciones ------------------------------------------------------------------------------
CATEGORIAS = ("comportamiento", "salud", "alimentacion", "instalacion", "otra")


def _rellenar_observacion(ctx, obj, datos):
    obj.fecha_hora = _fecha_hora(ctx, datos.get("fecha_hora"))
    obj.categoria = datos.get("categoria") if datos.get("categoria") in CATEGORIAS else "otra"
    obj.texto = _texto(datos.get("texto"), 5000)
    _validar(obj)
    obj.save()
    return obj, {}


def _observacion(ctx, datos, accion):
    from individuos.models import Observacion

    ctx.exigir(f"observaciones.{accion}")
    obj = Observacion.objects.filter(pk=ctx.resolver(Observacion, datos),
                                     individuo__in=alcance.individuos(ctx.dispositivo)).first()
    if obj is None:
        raise ErrorOperacion(_("La observación no existe o no es de este equipo."))
    ctx.corregible(obj, timezone.localtime(obj.fecha_hora).date(), datos.get("base"))
    return obj


@operacion("observacion.crear")
def observacion_crear(ctx, datos):
    from individuos.models import Observacion

    ctx.exigir("observaciones.crear")
    obj = Observacion(individuo=ctx.individuo(datos.get("individuo")), usuario=ctx.usuario)
    obj.empresa_id = obj.individuo.empresa_id
    return _rellenar_observacion(ctx, obj, datos)


@operacion("observacion.editar")
def observacion_editar(ctx, datos):
    return _rellenar_observacion(ctx, _observacion(ctx, datos, "editar"), datos)


@operacion("observacion.borrar")
def observacion_borrar(ctx, datos):
    _observacion(ctx, datos, "borrar").delete()
    return None, {}


# --- fotos ------------------------------------------------------------------------------------------
def preparar_foto(archivo):
    """Comprueba que es una imagen, la gira según su EXIF, la reduce y la vuelve a
    codificar en JPEG: así se descartan los metadatos (GPS incluido) y cualquier contenido
    que no sea la imagen."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    if archivo is None:
        raise ErrorOperacion(_("Falta la foto."))
    if archivo.size > settings.MOVIL_FOTO_MAX_BYTES:
        raise ErrorOperacion(_("La foto es demasiado grande."))
    try:
        with Image.open(archivo) as img:
            img.verify()
        archivo.seek(0)
        with Image.open(archivo) as img:
            if img.width * img.height > 60_000_000:
                raise ErrorOperacion(_("La foto es demasiado grande."))
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((2400, 2400))
            salida = io.BytesIO()
            img.save(salida, "JPEG", quality=85, optimize=True)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ErrorOperacion(_("El archivo no es una imagen válida."))
    return ContentFile(salida.getvalue(), name="foto.jpg")


@operacion("foto.subir")
def foto_subir(ctx, datos):
    from individuos.models import FotoRegistro, Observacion
    from salud.models import SeguimientoLesion

    destino = datos.get("destino")
    foto = FotoRegistro(usuario=ctx.usuario, nota=_texto(datos.get("nota"), 200))
    if destino == "lesion":
        if not (ctx.usuario.tiene("fichas_medicas.crear") or ctx.usuario.tiene("fichas_medicas.editar")):
            ctx.exigir("fichas_medicas.editar")
        foto.lesion = _lesion(ctx, datos, None, "id", "ref")
        foto.individuo = foto.lesion.individuo
    elif destino == "seguimiento":
        ctx.exigir("fichas_medicas.editar")
        seg = (SeguimientoLesion.objects.select_related("lesion__individuo")
               .filter(pk=ctx.resolver(SeguimientoLesion, datos),
                       lesion__individuo__in=alcance.individuos(ctx.dispositivo)).first())
        if seg is None:
            raise ErrorOperacion(_("El seguimiento no existe o no es de este equipo."))
        foto.seguimiento, foto.lesion, foto.individuo = seg, seg.lesion, seg.lesion.individuo
    elif destino == "observacion":
        ctx.exigir("observaciones.crear")
        obs = (Observacion.objects.select_related("individuo")
               .filter(pk=ctx.resolver(Observacion, datos), individuo__in=alcance.individuos(ctx.dispositivo)).first())
        if obs is None:
            raise ErrorOperacion(_("La observación no existe o no es de este equipo."))
        foto.observacion, foto.individuo = obs, obs.individuo
    else:
        raise ErrorOperacion(_("Destino de la foto no válido."))
    foto.fecha_hora = _fecha_hora(ctx, datos.get("fecha_hora") or ctx.ahora.isoformat())
    foto.empresa_id = foto.individuo.empresa_id
    foto.imagen.save("foto.jpg", preparar_foto(ctx.archivo), save=False)
    foto.save()
    return foto, {}


@operacion("foto.borrar")
def foto_borrar(ctx, datos):
    from individuos.models import FotoRegistro

    foto = (FotoRegistro.objects.filter(pk=ctx.resolver(FotoRegistro, datos),
                                        individuo__in=alcance.individuos(ctx.dispositivo)).first())
    if foto is None:
        raise ErrorOperacion(_("La foto no existe o no es de este equipo."))
    ctx.exigir(f"{foto.modulo}.borrar")
    if timezone.localtime(foto.fecha_hora).date() < ctx.corregir_desde:
        raise ErrorOperacion(_("Solo se pueden corregir registros de los últimos %(n)s días.")
                             % {"n": settings.MOVIL_DIAS_CORRECCION})
    foto.imagen.delete(save=False)
    foto.delete()
    return None, {}


# --- serialización del resultado ----------------------------------------------------------------
def _serializar(obj):
    if obj is None:
        return None
    nombre = type(obj).__name__
    if nombre == "Control":
        obj = type(obj).objects.select_related("usuario").prefetch_related("valores").get(pk=obj.pk)
    elif nombre == "Sesion":
        obj = (type(obj).objects.select_related("tipo", "responsable")
               .prefetch_related("participaciones__evaluaciones").get(pk=obj.pk))
    elif nombre == "Lesion":
        obj = type(obj).objects.prefetch_related("seguimientos__fotos", "fotos").get(pk=obj.pk)
    funciones = {
        "Peso": ser.peso, "RegistroAlimentacion": ser.alimentacion, "AdministracionPauta": ser.administracion,
        "SesionEnriquecimiento": ser.sesion_enriquecimiento, "Control": ser.control, "Sesion": ser.sesion,
        "Lesion": ser.lesion, "SeguimientoLesion": ser.seguimiento, "Observacion": ser.observacion,
        "FotoRegistro": ser.foto,
    }
    return funciones[nombre](obj)


def _actual(tipo, datos, ctx):
    """Valor actual del registro en conflicto, para mostrarlo en la tableta."""
    modelos = {"peso": "salud.Peso", "alimentacion": "alimentacion.RegistroAlimentacion",
               "administracion": "salud.AdministracionPauta", "enriquecimiento": "enriquecimiento.SesionEnriquecimiento",
               "control": "instalaciones.Control", "sesion": "actividades.Sesion", "lesion": "salud.Lesion",
               "seguimiento": "salud.SeguimientoLesion", "observacion": "individuos.Observacion"}
    from django.apps import apps

    etiqueta = modelos.get(tipo.split(".")[0])
    if not etiqueta:
        return None
    try:
        obj = apps.get_model(etiqueta).objects.get(pk=ctx.resolver(apps.get_model(etiqueta), datos))
        return _serializar(obj)
    except Exception:
        return None


# --- punto de entrada ----------------------------------------------------------------------------
def aplicar(dispositivo, op, archivo=None, usuarios=None):
    """Aplica una operación y devuelve su resultado (dict serializable)."""
    if not isinstance(op, dict):
        return {"estado": OperacionSync.ERROR, "error": _("Operación no válida.")}
    try:
        uid = _uuid(op.get("uuid"))
    except ErrorOperacion as e:
        return {"uuid": op.get("uuid"), "estado": OperacionSync.ERROR, "error": e.mensaje}
    tipo = str(op.get("tipo") or "")
    base = {"uuid": str(uid), "tipo": tipo}
    with transaction.atomic():
        # Bloqueo por uuid: si el mismo envío llega dos veces a la vez, el segundo espera
        # y encuentra la operación ya aplicada (no se duplica el registro).
        with connection.cursor() as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", [uid.int % (2**63)])
        previa = OperacionSync.objects.filter(uuid=uid).first()
        if previa is not None and previa.estado == OperacionSync.APLICADA:
            if previa.empresa_id != dispositivo.empresa_id:
                return {**base, "estado": OperacionSync.ERROR, "error": _("Identificador de operación repetido.")}
            return {**previa.resultado, "repetida": True}
        resultado, objeto, usuario, momento = _ejecutar(dispositivo, op, uid, tipo, base, archivo, usuarios)
        campos = {
            "dispositivo": dispositivo, "empresa_id": dispositivo.empresa_id, "usuario": usuario, "tipo": tipo[:40],
            "momento": momento if momento and timezone.is_aware(momento) else None, "estado": resultado["estado"],
            "content_type": ContentType.objects.get_for_model(objeto) if objeto is not None else None,
            "objeto_id": getattr(objeto, "pk", None), "resultado": resultado,
        }
        if previa is None:
            OperacionSync.objects.create(uuid=uid, **campos)
        else:
            for k, v in campos.items():
                setattr(previa, k, v)
            previa.intentos += 1
            previa.save()
    return resultado


def _ejecutar(dispositivo, op, uid, tipo, base, archivo, usuarios):
    usuarios = usuarios if usuarios is not None else {u.pk: u for u in dispositivo.usuarios()}
    try:
        usuario = usuarios.get(int(op.get("usuario")))
    except (TypeError, ValueError):
        usuario = None
    datos = op.get("datos") if isinstance(op.get("datos"), dict) else {}
    momento = _seguro(parse_datetime, op.get("momento"))
    resultado, objeto = dict(base), None
    if usuario is None:
        resultado.update(estado=OperacionSync.ERROR,
                         error=_("La persona que lo anotó ya no puede trabajar en esta tableta (sin PIN, de baja o "
                                 "sin acceso al equipo)."))
        return resultado, objeto, None, momento
    if tipo not in MANEJADORES:
        resultado.update(estado=OperacionSync.ERROR, error=_("Tipo de operación desconocido."))
        return resultado, objeto, usuario, momento
    ctx = Contexto(dispositivo, usuario, momento, archivo)
    try:
        with transaction.atomic():
            objeto, extra = MANEJADORES[tipo](ctx, datos)
        for funcion in ctx.al_confirmar:
            transaction.on_commit(funcion)
        resultado.update(estado=OperacionSync.APLICADA, id=getattr(objeto, "pk", None),
                         objeto=_serializar(objeto), **extra)
    except Conflicto:
        objeto = None
        resultado.update(estado=OperacionSync.CONFLICTO, error=_("Otra persona cambió este registro mientras tanto."),
                         actual=_actual(tipo, datos, ctx))
    except ErrorOperacion as e:
        objeto = None
        resultado.update(estado=OperacionSync.ERROR, error=e.mensaje, campos=e.campos)
    except Exception:  # un fallo inesperado no debe impedir el resto del envío
        objeto = None
        log.exception("Operación %s (%s) de la tableta %s", uid, tipo, dispositivo.pk)
        resultado.update(estado=OperacionSync.ERROR, error=_("Error inesperado al guardar."))
    return resultado, objeto, usuario, momento


def aplicar_lote(dispositivo, operaciones):
    usuarios = {u.pk: u for u in dispositivo.usuarios()}
    return [aplicar(dispositivo, op, usuarios=usuarios) for op in operaciones[:MAX_OPERACIONES]]
