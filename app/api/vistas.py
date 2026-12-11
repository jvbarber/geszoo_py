"""
API v1 de solo lectura (contrato: api/openapi.json). APAGADA mientras no se activen las
dos llaves (ver api.models). Todas las respuestas son JSON:

    éxito:  {"datos": [...], "pagina": 1, "paginas": 3, "total": 250}
    error:  {"error": {"codigo": "token_no_valido", "mensaje": "…"}}   (+ estado HTTP)

Códigos de error estables (las integraciones los interpretan; los mensajes son orientativos):
    api_desactivada 503 · token_ausente 401 · token_no_valido 401 · ip_no_permitida 403 ·
    recurso_no_permitido 403 · metodo_no_permitido 405 · demasiadas_llamadas 429 ·
    parametro_no_valido 400 · no_encontrado 404 · error_interno 500
"""
import datetime as dt
import functools
import logging
import time

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.core.cache import caches
from django.db.models import Count, F, Q, Sum
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.csrf import csrf_exempt

from .models import ConfiguracionAPI, LlamadaAPI, TokenAPI

log = logging.getLogger("geszoo.api")
VERSION = "1.0"
TAM_PAGINA, TAM_MAX = 100, 500

MENSAJES = {
    "api_desactivada": (503, "La API de GesZoo está desactivada."),
    "token_ausente": (401, "Falta la cabecera Authorization: Bearer <token>."),
    "token_no_valido": (401, "Token no válido, caducado o revocado."),
    "ip_no_permitida": (403, "Este token no se puede usar desde esta IP."),
    "recurso_no_permitido": (403, "El token no tiene acceso a este recurso."),
    "metodo_no_permitido": (405, "La API es de solo lectura: usa GET."),
    "demasiadas_llamadas": (429, "Demasiadas llamadas: espera un minuto."),
    "parametro_no_valido": (400, "Parámetro no válido."),
    "no_encontrado": (404, "No existe o no pertenece a tu empresa."),
    "error_interno": (500, "Error interno."),
}


class ErrorAPI(Exception):
    def __init__(self, codigo, detalle=""):
        super().__init__(codigo)
        self.codigo, self.detalle = codigo, detalle


def _respuesta(datos, estado=200):
    r = JsonResponse(datos, status=estado, json_dumps_params={"ensure_ascii": False})
    r["Cache-Control"] = "no-store"
    r["X-GesZoo-API"] = VERSION
    return r


def _error(codigo, detalle=""):
    estado, mensaje = MENSAJES[codigo]
    cuerpo = {"error": {"codigo": codigo, "mensaje": mensaje}}
    if detalle:
        cuerpo["error"]["detalle"] = detalle
    r = _respuesta(cuerpo, estado)
    if codigo == "demasiadas_llamadas":
        r["Retry-After"] = "60"
    return r


def _anotar(request, token, estado, resultado, n, inicio):
    from cuentas.auditoria import ip_cliente

    try:
        LlamadaAPI.objects.create(
            token=token, token_nombre=getattr(token, "nombre", "")[:100], empresa=getattr(token, "empresa", None),
            metodo=request.method[:8], ruta=request.path[:300], consulta=request.GET.urlencode()[:300], estado=estado,
            resultado=resultado[:30], n_resultados=n, duracion_ms=int((time.monotonic() - inicio) * 1000),
            ip=ip_cliente(request), user_agent=request.headers.get("User-Agent", "")[:300],
            request_id=getattr(request, "request_id", "")[:32])
    except Exception:
        log.exception("No se pudo anotar la llamada a la API")


def endpoint(recurso=None):
    """Autenticación, interruptor, límites y registro comunes a todos los recursos."""

    def decorador(vista):
        @functools.wraps(vista)
        @csrf_exempt
        @login_not_required
        def envoltura(request, *args, **kwargs):
            from cuentas.auditoria import ip_cliente

            inicio = time.monotonic()
            token = None
            try:
                if not ConfiguracionAPI.estado()["activa"]:
                    raise ErrorAPI("api_desactivada")
                if request.method != "GET":
                    raise ErrorAPI("metodo_no_permitido")
                cabecera = request.headers.get("Authorization", "")
                if not cabecera.startswith("Bearer "):
                    raise ErrorAPI("token_ausente")
                token = TokenAPI.buscar(cabecera[7:].strip())
                if token is None or not token.vigente:
                    raise ErrorAPI("token_no_valido")
                if not token.ip_permitida(ip_cliente(request)):
                    raise ErrorAPI("ip_no_permitida")
                if recurso and recurso not in token.recursos:
                    raise ErrorAPI("recurso_no_permitido")
                c = caches["seguridad"]
                clave = f"api:{token.pk}:{timezone.now():%Y%m%d%H%M}"
                c.add(clave, 0, 120)
                if c.incr(clave) > settings.API_LIMITE_POR_MINUTO:
                    raise ErrorAPI("demasiadas_llamadas")
                cuerpo = vista(request, token, *args, **kwargs)
                TokenAPI.objects.filter(pk=token.pk).update(ultimo_uso=timezone.now(), usos=F("usos") + 1)
                cuerpo.setdefault("version", VERSION)
                _anotar(request, token, 200, "ok", cuerpo.get("total", len(cuerpo.get("datos", []) or [])), inicio)
                return _respuesta(cuerpo)
            except ErrorAPI as e:
                _anotar(request, token, MENSAJES[e.codigo][0], e.codigo, None, inicio)
                return _error(e.codigo, e.detalle)
            except Exception as exc:  # noqa: BLE001
                from seguridad.errores import registrar_error

                uid, _r = registrar_error(exc=exc, origen="api", request=request, notificar=True)
                _anotar(request, token, 500, "error_interno", None, inicio)
                return _error("error_interno", uid)

        return envoltura

    return decorador


# ------------------------------------------------------------------------------ utilidades
def _fecha(request, nombre, defecto):
    valor = request.GET.get(nombre)
    if not valor:
        return defecto
    f = parse_date(valor)
    if f is None:
        raise ErrorAPI("parametro_no_valido", f"{nombre}: usa AAAA-MM-DD")
    return f


def _rango(request, dias=30, maximo=366):
    hasta = _fecha(request, "hasta", timezone.localdate())
    desde = _fecha(request, "desde", hasta - dt.timedelta(days=dias - 1))
    if desde > hasta or (hasta - desde).days >= maximo:
        raise ErrorAPI("parametro_no_valido", f"rango de fechas de 1 a {maximo} días")
    return desde, hasta


def _entero(request, nombre):
    valor = request.GET.get(nombre)
    if valor in (None, ""):
        return None
    if not valor.isdigit():
        raise ErrorAPI("parametro_no_valido", f"{nombre}: número entero")
    return int(valor)


def _paginar(request, qs, serializar):
    pagina = _entero(request, "pagina") or 1
    tam = min(_entero(request, "tam") or TAM_PAGINA, TAM_MAX)
    total = qs.count()
    paginas = max(1, -(-total // tam))
    filas = qs[(pagina - 1) * tam: pagina * tam]
    return {"datos": [serializar(o) for o in filas], "pagina": pagina, "paginas": paginas, "total": total}


def _num(valor):
    return None if valor is None else float(valor)


def _individuos(token):
    from individuos.models import Individuo

    return Individuo.objects.filter(empresa=token.empresa)


# ------------------------------------------------------------------------------- recursos
@endpoint()
def indice(request, token):
    from .models import RECURSOS

    return {"empresa": token.empresa.nombre, "recursos": [r for r in token.recursos if r in RECURSOS],
            "caduca": token.expira_en.isoformat()}


def _ficha(i):
    return {"id": i.pk, "nombre": i.nombre, "especie": i.especie.nombre,
            "nombre_cientifico": i.especie.nombre_cientifico, "sexo": i.sexo,
            "fecha_nacimiento": i.fecha_nacimiento.isoformat() if i.fecha_nacimiento else None,
            "estado": i.estado, "equipo": i.equipo.nombre if i.equipo_id else None,
            "instalacion": i.instalacion.nombre if i.instalacion_id else None}


@endpoint("individuos")
def individuos(request, token):
    qs = _individuos(token).select_related("especie", "equipo", "instalacion").order_by("nombre", "pk")
    estado = request.GET.get("estado")
    if estado:
        qs = qs.filter(estado=estado)
    equipo = _entero(request, "equipo")
    if equipo:
        qs = qs.filter(Q(equipo_id=equipo) | Q(equipos_compartidos=equipo)).distinct()
    return _paginar(request, qs, _ficha)


@endpoint("individuos")
def individuo(request, token, pk):
    i = _individuos(token).select_related("especie", "equipo", "instalacion").filter(pk=pk).first()
    if i is None:
        raise ErrorAPI("no_encontrado")
    datos = _ficha(i)
    datos["identificaciones"] = [{"tipo": x.tipo.nombre, "valor": x.valor}
                                 for x in i.identificaciones.select_related("tipo")]
    return {"datos": datos}


@endpoint("pesos")
def pesos(request, token, pk):
    from salud.models import Peso

    if not _individuos(token).filter(pk=pk).exists():
        raise ErrorAPI("no_encontrado")
    desde, hasta = _rango(request, dias=365, maximo=3660)
    qs = Peso.objects.filter(individuo_id=pk, fecha__range=(desde, hasta)).order_by("fecha", "pk")
    return _paginar(request, qs, lambda p: {"fecha": p.fecha.isoformat(), "peso_kg": _num(p.peso_kg)})


@endpoint("alimentacion")
def consumo(request, token):
    from alimentacion.models import RegistroAlimentacion

    desde, hasta = _rango(request)
    qs = RegistroAlimentacion.objects.filter(empresa=token.empresa, fecha__range=(desde, hasta))
    individuo_id = _entero(request, "individuo")
    if individuo_id:
        qs = qs.filter(individuo_id=individuo_id)
    qs = (qs.values("fecha", "individuo_id", "individuo__nombre")
          .annotate(pautado_g=Sum("pautado_g"), consumido_g=Sum("consumido_g"), tomas=Count("pk"))
          .order_by("fecha", "individuo__nombre"))

    def fila(r):
        p, c = _num(r["pautado_g"]), _num(r["consumido_g"])
        return {"fecha": r["fecha"].isoformat(), "individuo": r["individuo_id"], "nombre": r["individuo__nombre"],
                "pautado_g": p, "consumido_g": c, "tomas": r["tomas"],
                "porcentaje": round(c / p * 100) if p and c is not None else None}

    return _paginar(request, qs, fila)


@endpoint("diario")
def sesiones(request, token):
    from diario.models import SesionDiario

    desde, hasta = _rango(request)
    qs = (SesionDiario.objects.filter(empresa=token.empresa, fecha__range=(desde, hasta))
          .select_related("individuo").prefetch_related("valores__comportamiento").order_by("fecha", "hora_inicio"))
    individuo_id = _entero(request, "individuo")
    if individuo_id:
        qs = qs.filter(individuo_id=individuo_id)
    return _paginar(request, qs, lambda s: {
        "id": s.pk, "fecha": s.fecha.isoformat(), "hora": s.hora_inicio.strftime("%H:%M"),
        "duracion_min": s.duracion_min, "individuo": s.individuo_id, "nombre": s.individuo.nombre,
        "tipo": s.tipo_sesion or None,
        "valores": [{"comportamiento": v.comportamiento.nombre, "bloque": v.comportamiento.bloque,
                     "valor": _num(v.valor)} for v in s.valores.all()]})


@endpoint("controles")
def controles(request, token):
    from instalaciones.models import Control

    desde, hasta = _rango(request, dias=7, maximo=93)
    qs = (Control.objects.filter(empresa=token.empresa, fecha_hora__date__range=(desde, hasta))
          .select_related("instalacion").prefetch_related("valores__parametro").order_by("fecha_hora"))
    instalacion = _entero(request, "instalacion")
    if instalacion:
        qs = qs.filter(instalacion_id=instalacion)
    return _paginar(request, qs, lambda c: {
        "id": c.pk, "fecha_hora": timezone.localtime(c.fecha_hora).isoformat(), "instalacion": c.instalacion.nombre,
        "incidencias": c.incidencias,
        "valores": [{"parametro": v.parametro.nombre, "unidad": v.parametro.unidad,
                     "valor": _num(v.valor_numero) if v.valor_numero is not None else (
                         v.valor_si_no if v.valor_si_no is not None else v.valor_texto),
                     "fuera_de_rango": v.fuera_de_rango} for v in c.valores.all()]})


@csrf_exempt
@login_not_required
def raiz(request):
    """/api/: estado público (sin datos) para comprobar que responde."""
    estado = ConfiguracionAPI.estado()
    if not estado["activa"]:
        return _error("api_desactivada")
    return _respuesta({"version": VERSION})
