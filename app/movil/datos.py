"""Lo que una tableta descarga al sincronizar: todo lo que su equipo necesita para
trabajar sin conexión y los registros recientes que aún se pueden corregir.

Es una foto completa (no un diferencial): el volumen de un equipo es pequeño y así no
hacen falta marcas de borrado ni cursores. Los mismos filtros (`individuos`,
`instalaciones`, `planes`) son los que usan las operaciones para comprobar que lo que
envía la tableta es de su equipo.
"""
import base64
import datetime as dt
import io

from django.conf import settings
from django.db.models import Prefetch, Q
from django.utils import timezone

from . import serializar as ser

# Permisos que interesan a la tableta (el resto no se envían).
MODULOS_MOVIL = ("individuos", "alimentacion", "medicacion", "peso", "actividades", "entrenamientos",
                 "enriquecimiento", "controles", "fichas_medicas", "observaciones")


def individuos(dispositivo):
    from individuos.models import Individuo

    eq = dispositivo.equipo
    return (Individuo.objects.filter(Q(equipo=eq) | Q(equipos_compartidos=eq), empresa_id=dispositivo.empresa_id,
                                     estado="activo").distinct())


def _nodos_superiores(eq):
    """Registros colgados del equipo o de cualquiera de sus niveles superiores."""
    return (Q(equipo_id=eq.pk) | Q(equipo__isnull=True, departamento_id=eq.departamento_id)
            | Q(departamento__isnull=True, division_id=eq.division_id)
            | Q(division__isnull=True, sede_id=eq.sede_id))


def instalaciones(dispositivo):
    from instalaciones.models import Instalacion

    return Instalacion.objects.filter(_nodos_superiores(dispositivo.equipo), empresa_id=dispositivo.empresa_id,
                                      activo=True)


def planes(dispositivo):
    from enriquecimiento.models import PlanEnriquecimiento

    return PlanEnriquecimiento.objects.filter(_nodos_superiores(dispositivo.equipo),
                                              empresa_id=dispositivo.empresa_id)


def ventana_hoja(hoy=None):
    hoy = hoy or timezone.localdate()
    return hoy - dt.timedelta(days=settings.MOVIL_DIAS_ATRAS), hoy + dt.timedelta(days=settings.MOVIL_DIAS_ADELANTE)


def desde_correccion(hoy=None):
    return (hoy or timezone.localdate()) - dt.timedelta(days=settings.MOVIL_DIAS_CORRECCION)


def miniatura(imagen, lado=160):
    """Miniatura JPEG en base64 para reconocer al individuo sin conexión."""
    if not imagen:
        return None
    try:
        from PIL import Image, ImageOps

        with imagen.open("rb") as f, Image.open(f) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((lado, lado))
            salida = io.BytesIO()
            img.save(salida, "JPEG", quality=70)
        return "data:image/jpeg;base64," + base64.b64encode(salida.getvalue()).decode()
    except Exception:  # una foto dañada no debe impedir sincronizar
        return None


def usuarios(dispositivo):
    resultado = []
    for u in dispositivo.usuarios():
        permisos = sorted(c for c in u.permisos_efectivos() if c.split(".")[0] in MODULOS_MOVIL)
        if not permisos:
            continue
        pin = u.pin_tableta
        resultado.append({"id": u.pk, "nombre": u.nombre_mostrar, "idioma": u.idioma, "permisos": permisos,
                          "pin": {"sal": pin.sal, "iteraciones": pin.iteraciones, "verificador": pin.verificador}})
    return resultado


def construir(dispositivo):
    from actividades.models import Conducta, Participacion, Sesion, TipoActividad
    from alimentacion.hoja import generar_dia
    from alimentacion.models import RegistroAlimentacion
    from enriquecimiento.models import SesionEnriquecimiento
    from individuos.models import FotoRegistro, Observacion
    from instalaciones.models import Control, ParametroInstalacion
    from salud.models import AdministracionPauta, Lesion, Peso, SeguimientoLesion, UmbralPeso

    ahora = timezone.now()
    hoy = timezone.localdate()
    eq = dispositivo.equipo
    empresa_id = dispositivo.empresa_id
    desde, hasta = ventana_hoja(hoy)
    corregir = desde_correccion(hoy)

    inds = list(individuos(dispositivo).select_related("especie", "instalacion", "equipo"))
    ids = [i.pk for i in inds]

    # La hoja diaria se genera cada noche; por si acaso, se completan los días que faltan.
    dia = desde
    while dia <= hasta:
        generar_dia(dia, individuos=ids)
        dia += dt.timedelta(days=1)

    ultimos_pesos = {}
    for p in Peso.objects.filter(individuo_id__in=ids).order_by("individuo_id", "-fecha"):
        ultimos_pesos.setdefault(p.individuo_id, p)
    umbrales = {}
    for u in UmbralPeso.objects.filter(individuo_id__in=ids, desde__lte=hoy).order_by("individuo_id", "-desde"):
        umbrales.setdefault(u.individuo_id, u)

    lista_individuos = []
    for i in inds:
        p, u = ultimos_pesos.get(i.pk), umbrales.get(i.pk)
        lista_individuos.append({
            "id": i.pk, "nombre": i.nombre, "especie": i.especie.nombre,
            "cientifico": i.especie.nombre_cientifico, "sexo": i.sexo, "sexo_nombre": str(i.get_sexo_display()),
            "edad": i.edad, "instalacion": i.instalacion.nombre if i.instalacion else "",
            "compartido": i.equipo_id != eq.pk, "foto": miniatura(i.foto),
            "ultimo_peso": {"fecha": p.fecha.isoformat(), "kg": ser._d(p.peso_kg)} if p else None,
            "umbral": {"minimo": ser._d(u.minimo_kg), "maximo": ser._d(u.maximo_kg)} if u else None,
        })

    alimentacion = (RegistroAlimentacion.objects.filter(individuo_id__in=ids, fecha__range=(desde, hasta))
                    .select_related("alimento", "usuario").order_by("fecha", "individuo_id", "orden_toma", "alimento__nombre"))
    administraciones = (AdministracionPauta.objects.filter(pauta__individuo_id__in=ids, fecha__range=(desde, hasta))
                        .select_related("pauta__producto", "usuario").order_by("fecha", "pauta_id", "numero"))
    enriquecimiento = (SesionEnriquecimiento.objects.filter(plan__in=planes(dispositivo), fecha__range=(desde, hasta))
                       .select_related("plan", "actividad", "usuario").order_by("fecha", "orden"))

    lista_instalaciones = []
    for inst in instalaciones(dispositivo).order_by("tipo", "nombre"):
        params = (ParametroInstalacion.objects.filter(instalacion=inst).select_related("parametro")
                  .order_by("parametro__orden", "parametro__nombre"))
        lista_instalaciones.append({
            "id": inst.pk, "nombre": inst.nombre, "tipo": inst.tipo, "tipo_nombre": str(inst.get_tipo_display()),
            "subtipo": str(inst.get_subtipo_display()),
            "parametros": [{"id": c.parametro_id, "nombre": c.parametro.nombre, "unidad": c.parametro.unidad,
                            "tipo": c.parametro.tipo, "opciones": c.parametro.lista_opciones(),
                            "minimo": ser._d(c.minimo), "maximo": ser._d(c.maximo), "obligatorio": c.obligatorio}
                           for c in params if c.parametro.activo],
        })
    inst_ids = [i["id"] for i in lista_instalaciones]

    fotos = Prefetch("fotos", queryset=FotoRegistro.objects.only("pk", "seguimiento_id", "lesion_id", "observacion_id"))
    seguimientos = Prefetch("seguimientos", queryset=SeguimientoLesion.objects.select_related("creado_por")
                            .prefetch_related(fotos))
    lesiones = (Lesion.objects.filter(individuo_id__in=ids)
                .filter(Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=corregir))
                .select_related("creado_por").prefetch_related(seguimientos, fotos).order_by("-fecha_inicio"))
    participaciones = Prefetch("participaciones", queryset=Participacion.objects.prefetch_related("evaluaciones"))

    return {
        "servidor": {
            "ahora": ahora.isoformat(), "hoy": hoy.isoformat(), "desde": desde.isoformat(),
            "hasta": hasta.isoformat(), "corregir_desde": corregir.isoformat(),
            "bloqueo_minutos": settings.MOVIL_BLOQUEO_MINUTOS,
        },
        "dispositivo": {"id": dispositivo.pk, "nombre": dispositivo.nombre, "equipo": eq.nombre,
                        "ruta": eq.ruta, "empresa": dispositivo.empresa.nombre},
        "usuarios": usuarios(dispositivo),
        "individuos": lista_individuos,
        "alimentacion": [ser.alimentacion(r) for r in alimentacion],
        "administraciones": [ser.administracion(a) for a in administraciones],
        "enriquecimiento": [ser.sesion_enriquecimiento(s) for s in enriquecimiento],
        "instalaciones": lista_instalaciones,
        "tipos_actividad": [{"id": t.pk, "nombre": t.nombre, "categoria": t.categoria}
                            for t in TipoActividad.objects.para(empresa_id).order_by("nombre")],
        "conductas": [{"id": c.pk, "nombre": c.nombre, "descripcion": c.descripcion}
                      for c in Conducta.objects.para(empresa_id).order_by("nombre")],
        "lesiones": [ser.lesion(l) for l in lesiones],
        "pesos": [ser.peso(p) for p in Peso.objects.filter(individuo_id__in=ids, fecha__gte=corregir)
                  .select_related("usuario").order_by("-fecha")],
        "controles": [ser.control(c) for c in Control.objects.filter(instalacion_id__in=inst_ids,
                                                                      fecha_hora__date__gte=corregir)
                      .select_related("usuario").prefetch_related("valores").order_by("-fecha_hora")],
        "sesiones": [ser.sesion(s) for s in Sesion.objects.filter(equipo=eq, fecha__gte=corregir)
                     .select_related("tipo", "responsable").prefetch_related(participaciones)
                     .order_by("-fecha", "-hora")],
        "observaciones": [ser.observacion(o) for o in Observacion.objects.filter(individuo_id__in=ids,
                                                                                 fecha_hora__date__gte=corregir)
                          .select_related("usuario").prefetch_related(fotos).order_by("-fecha_hora")],
    }
