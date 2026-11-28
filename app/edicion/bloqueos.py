"""
Bloqueo lógico de edición en Redis.

  clave  : bloqueo:<recurso>:<pk>   (las pk son únicas por tabla: no hace falta la empresa)
  valor  : "<token>|<json con usuario, nombre y hora>"
  TTL    : BLOQUEO_TTL_SEGUNDOS, renovado por el latido del WebSocket del editor.

  - El editor obtiene un token único por pestaña al abrir el formulario.
  - Mientras la pestaña está abierta el WebSocket envía latidos y renueva el TTL.
  - Si cierra el navegador / pierde la conexión, el TTL baja a BLOQUEO_TTL_DESCONEXION
    y el bloqueo caduca solo.  Al guardar o cancelar se libera explícitamente.
  - Las operaciones de comprobar+modificar son atómicas (scripts Lua).
"""
import json
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache

import redis
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings

_LUA_RENOVAR = """
local v = redis.call('GET', KEYS[1])
if v and string.sub(v, 1, string.len(ARGV[1]) + 1) == ARGV[1] .. '|' then
  redis.call('EXPIRE', KEYS[1], ARGV[2])
  return 1
end
return 0
"""

_LUA_LIBERAR = """
local v = redis.call('GET', KEYS[1])
if v and string.sub(v, 1, string.len(ARGV[1]) + 1) == ARGV[1] .. '|' then
  return redis.call('DEL', KEYS[1])
end
return 0
"""

# Asegura el bloqueo para el token: lo renueva si es suyo, lo crea si está libre.
_LUA_ASEGURAR = """
local v = redis.call('GET', KEYS[1])
if not v then
  redis.call('SET', KEYS[1], ARGV[3], 'EX', ARGV[2])
  return 1
end
if string.sub(v, 1, string.len(ARGV[1]) + 1) == ARGV[1] .. '|' then
  redis.call('EXPIRE', KEYS[1], ARGV[2])
  return 1
end
return 0
"""


@dataclass
class InfoBloqueo:
    token: str
    usuario_id: int
    username: str
    nombre: str
    desde: float

    def como_dict(self, incluir_token=False):
        d = {"usuario_id": self.usuario_id, "username": self.username, "nombre": self.nombre, "desde": self.desde}
        if incluir_token:
            d["token"] = self.token
        return d


@lru_cache(maxsize=1)
def _redis():
    # Con rediss:// hay que pasar la CA interna (certificado privado) para que el
    # cliente valide el certificado del servidor; en redis:// el dict va vacío.
    opciones = getattr(settings, "REDIS_SSL_OPCIONES", {})
    return redis.Redis.from_url(settings.REDIS_URL, decode_responses=True, **opciones)


def _clave(recurso, pk):
    return f"bloqueo:{recurso}:{pk}"


def grupo(recurso, pk):
    return f"bloqueo_{recurso}_{pk}"


def _valor(token, usuario):
    datos = {
        "usuario_id": usuario.pk,
        "username": usuario.get_username(),
        "nombre": getattr(usuario, "nombre_mostrar", usuario.get_username()),
        "desde": time.time(),
    }
    return f"{token}|{json.dumps(datos)}"


def _parse(valor):
    if not valor or "|" not in valor:
        return None
    token, datos = valor.split("|", 1)
    d = json.loads(datos)
    return InfoBloqueo(token=token, usuario_id=d["usuario_id"], username=d["username"], nombre=d["nombre"], desde=d["desde"])


def estado(recurso, pk):
    return _parse(_redis().get(_clave(recurso, pk)))


def _avisar(recurso, pk, evento, info=None):
    capa = get_channel_layer()
    if capa is None:
        return
    async_to_sync(capa.group_send)(
        grupo(recurso, pk),
        {"type": "bloqueo.evento", "evento": evento, "info": info.como_dict(incluir_token=True) if info else None},
    )


def adquirir(recurso, pk, usuario):
    """Intenta obtener el bloqueo. Devuelve (True, info) o (False, info_del_que_lo_tiene).
    Si el bloqueo es del MISMO usuario (otra pestaña / sesión anterior) se le transfiere."""
    r = _redis()
    clave = _clave(recurso, pk)
    token = uuid.uuid4().hex
    valor = _valor(token, usuario)
    if r.set(clave, valor, nx=True, ex=settings.BLOQUEO_TTL_SEGUNDOS):
        info = _parse(valor)
        _avisar(recurso, pk, "bloqueado", info)
        return True, info
    actual = _parse(r.get(clave))
    if actual and actual.usuario_id == usuario.pk:
        # Mismo usuario: transferimos atómicamente si nadie lo ha cambiado entretanto
        with r.pipeline() as p:
            try:
                p.watch(clave)
                if p.get(clave) and _parse(p.get(clave)).token == actual.token:
                    p.multi()
                    p.set(clave, valor, ex=settings.BLOQUEO_TTL_SEGUNDOS)
                    p.execute()
                    info = _parse(valor)
                    _avisar(recurso, pk, "bloqueado", info)
                    return True, info
            except redis.WatchError:
                pass
        actual = _parse(r.get(clave))
    if actual is None:  # caducó justo ahora: reintento
        return adquirir(recurso, pk, usuario)
    return False, actual


def renovar(recurso, pk, token):
    return bool(_redis().eval(_LUA_RENOVAR, 1, _clave(recurso, pk), token, settings.BLOQUEO_TTL_SEGUNDOS))


def acortar(recurso, pk, token):
    """Tras desconexión del WebSocket: deja un margen corto antes de caducar."""
    return bool(_redis().eval(_LUA_RENOVAR, 1, _clave(recurso, pk), token, settings.BLOQUEO_TTL_DESCONEXION))


def asegurar(recurso, pk, token, usuario):
    if not token:
        return False
    ok = bool(_redis().eval(_LUA_ASEGURAR, 1, _clave(recurso, pk), token, settings.BLOQUEO_TTL_SEGUNDOS, _valor(token, usuario)))
    return ok


def liberar(recurso, pk, token):
    ok = bool(_redis().eval(_LUA_LIBERAR, 1, _clave(recurso, pk), token or ""))
    if ok:
        _avisar(recurso, pk, "libre")
    return ok


def forzar_liberacion(recurso, pk):
    _redis().delete(_clave(recurso, pk))
    _avisar(recurso, pk, "libre")


def activos():
    """Lista de bloqueos activos (para administración)."""
    r = _redis()
    resultado = []
    for clave in r.scan_iter("bloqueo:*", count=200):
        info = _parse(r.get(clave))
        if info:
            _, recurso, pk = clave.split(":", 2)
            resultado.append({"recurso": recurso, "pk": pk, "info": info, "ttl": r.ttl(clave)})
    return sorted(resultado, key=lambda x: x["info"].desde)
