"""Bloqueo de edición: motor en Redis y WebSocket (lector/editor).

Necesitan un Redis accesible en REDIS_URL (en Docker, el servicio redis; en local,
redis-server). Si no lo hay, se omiten."""
import json

import redis
from asgiref.sync import async_to_sync
from asgiref.testing import ApplicationCommunicator
from django.conf import settings
from django.test import TransactionTestCase

from cuentas.catalogo import sincronizar_permisos
from cuentas.models import AmbitoUsuario, AsignacionRol, Permiso, Rol, Usuario
from organizacion.models import Departamento, Division, Empresa, Equipo, Sede

from . import bloqueos
from .consumers import BloqueoConsumer


def redis_disponible():
    try:
        redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1).ping()
        return True
    except Exception:
        return False


class Comunicador(ApplicationCommunicator):
    """Versión mínima de channels.testing.WebsocketCommunicator (sin depender de Daphne)."""

    def __init__(self, user, recurso, pk, token=None):
        consulta = f"token={token}".encode() if token else b""
        scope = {"type": "websocket", "path": f"/ws/bloqueo/{recurso}/{pk}/", "query_string": consulta,
                 "headers": [], "subprotocols": [], "user": user, "session": {},
                 "url_route": {"args": (), "kwargs": {"recurso": recurso, "pk": str(pk)}}}
        super().__init__(BloqueoConsumer.as_asgi(), scope)

    async def conectar(self):
        await self.send_input({"type": "websocket.connect"})
        respuesta = await self.receive_output(2)
        return respuesta["type"] == "websocket.accept", respuesta

    async def recibir(self):
        mensaje = await self.receive_output(2)
        return json.loads(mensaje["text"])

    async def enviar(self, datos):
        await self.send_input({"type": "websocket.receive", "text": json.dumps(datos)})

    async def cerrar(self):
        await self.send_input({"type": "websocket.disconnect", "code": 1000})
        await self.wait(1)


class BloqueoTests(TransactionTestCase):
    def setUp(self):
        if not redis_disponible():
            self.skipTest("Redis no disponible")
        sincronizar_permisos()
        e = Empresa.objects.create(nombre="Zoo")
        s = Sede.objects.create(empresa=e, nombre="Sede")
        d = Division.objects.create(sede=s, nombre="Div")
        dep = Departamento.objects.create(division=d, nombre="Dep")
        self.equipo = Equipo.objects.create(departamento=dep, nombre="Eq")
        rol = Rol.objects.create(nombre="Editor org")
        rol.permisos.set(Permiso.objects.filter(modulo="organizacion"))
        self.a = Usuario.objects.create_user("a@zoo.test", "x", nombre="Ana", empresa=e)
        self.b = Usuario.objects.create_user("b@zoo.test", "x", nombre="Bea", empresa=e)
        for u in (self.a, self.b):
            AsignacionRol.objects.create(usuario=u, rol=rol)
            AmbitoUsuario.objects.create(usuario=u, nivel="empresa", empresa=e)
        bloqueos.forzar_liberacion("equipo", self.equipo.pk)

    def test_un_solo_editor(self):
        ok_a, info = bloqueos.adquirir("equipo", self.equipo.pk, self.a)
        ok_b, _ = bloqueos.adquirir("equipo", self.equipo.pk, self.b)
        self.assertTrue(ok_a)
        self.assertFalse(ok_b)
        self.assertTrue(bloqueos.liberar("equipo", self.equipo.pk, info.token))
        self.assertTrue(bloqueos.adquirir("equipo", self.equipo.pk, self.b)[0])

    def test_lector_ve_en_edicion_sin_saber_quien_y_luego_libre(self):
        _ok, info = bloqueos.adquirir("equipo", self.equipo.pk, self.a)

        async def escenario():
            lector = Comunicador(self.b, "equipo", self.equipo.pk)
            aceptado, _r = await lector.conectar()
            self.assertTrue(aceptado)
            estado = await lector.recibir()
            self.assertEqual(estado["evento"], "bloqueado")
            self.assertNotIn("nombre", estado)
            self.assertNotIn("username", estado)
            self.assertFalse(estado["propio"])
            editor = Comunicador(self.a, "equipo", self.equipo.pk, token=info.token)
            await editor.conectar()
            self.assertTrue((await editor.recibir())["propio"])
            await editor.enviar({"accion": "latido"})
            self.assertEqual((await editor.recibir())["evento"], "latido_ok")
            await editor.cerrar()
            return lector

        lector = async_to_sync(escenario)()
        # Al cerrar el editor la conexión, el bloqueo no desaparece al instante: le queda poco.
        ttl = redis.Redis.from_url(settings.REDIS_URL).ttl(f"bloqueo:equipo:{self.equipo.pk}")
        self.assertLessEqual(ttl, settings.BLOQUEO_TTL_DESCONEXION)
        self.assertTrue(bloqueos.liberar("equipo", self.equipo.pk, info.token))
        del lector

    def test_sin_sesion_se_rechaza(self):
        from django.contrib.auth.models import AnonymousUser

        async def escenario():
            c = Comunicador(AnonymousUser(), "equipo", self.equipo.pk)
            aceptado, respuesta = await c.conectar()
            return aceptado, respuesta

        aceptado, respuesta = async_to_sync(escenario)()
        self.assertFalse(aceptado)
        self.assertEqual(respuesta.get("code"), 4401)
