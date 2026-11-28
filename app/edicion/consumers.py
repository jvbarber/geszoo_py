"""
WebSocket de bloqueos:  /ws/bloqueo/<recurso>/<pk>/[?token=...]

 - Lectores: reciben en tiempo real si el registro está en edición (sin saber quién).
 - Editor (con token): envía latidos que renuevan el bloqueo; si se desconecta (cierra
   el navegador, pierde la red) el bloqueo caduca en BLOQUEO_TTL_DESCONEXION segundos.
"""
from urllib.parse import parse_qs

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django_otp import DEVICE_ID_SESSION_KEY

from cuentas.middleware import tiene_dispositivo

from . import bloqueos
from .recursos import puede_editar, puede_ver


def _sesion_verificada(usuario, sesion):
    """Igual que por HTTP: si el usuario usa segundo factor, la sesión debe tenerlo."""
    if not (usuario.requiere_mfa or tiene_dispositivo(usuario)):
        return True
    return bool(sesion and sesion.get(DEVICE_ID_SESSION_KEY))


class BloqueoConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.user = self.scope.get("user")
        self.recurso = self.scope["url_route"]["kwargs"]["recurso"]
        self.pk = self.scope["url_route"]["kwargs"]["pk"]
        self.token = None
        self.grupo = None
        if not self.user or not self.user.is_authenticated:
            await self.close(code=4401)
            return
        if not await database_sync_to_async(_sesion_verificada)(self.user, self.scope.get("session")):
            await self.close(code=4401)
            return
        if not await database_sync_to_async(puede_ver)(self.recurso, self.user, self.pk):
            await self.close(code=4403)
            return
        self.grupo = bloqueos.grupo(self.recurso, self.pk)
        await self.channel_layer.group_add(self.grupo, self.channel_name)
        await self.accept()

        token = (parse_qs(self.scope.get("query_string", b"").decode()).get("token") or [None])[0]
        if token and not await database_sync_to_async(puede_editar)(self.recurso, self.user, self.pk):
            token = None
        if token:
            if await sync_to_async(bloqueos.asegurar)(self.recurso, self.pk, token, self.user):
                self.token = token
            else:
                await self.send_json({"evento": "perdido"})
        await self.enviar_estado()

    async def disconnect(self, code):
        if self.grupo:
            await self.channel_layer.group_discard(self.grupo, self.channel_name)
        if self.token:
            await sync_to_async(bloqueos.acortar)(self.recurso, self.pk, self.token)

    async def receive_json(self, contenido, **kwargs):
        accion = contenido.get("accion")
        if accion == "latido" and self.token:
            ok = await sync_to_async(bloqueos.renovar)(self.recurso, self.pk, self.token)
            if not ok:
                ok = await sync_to_async(bloqueos.asegurar)(self.recurso, self.pk, self.token, self.user)
            if not ok:
                self.token = None
                await self.send_json({"evento": "perdido"})
            else:
                await self.send_json({"evento": "latido_ok"})
        elif accion == "estado":
            await self.enviar_estado()

    async def enviar_estado(self):
        info = await sync_to_async(bloqueos.estado)(self.recurso, self.pk)
        if info is None:
            await self.send_json({"evento": "libre"})
        else:
            await self.send_json({"evento": "bloqueado", "propio": bool(self.token and info.token == self.token)})

    async def bloqueo_evento(self, evento):
        """Eventos de grupo enviados desde bloqueos._avisar. Nunca se reenvía la
        identidad de quien edita."""
        if evento["evento"] == "libre":
            await self.send_json({"evento": "libre"})
            return
        datos = evento.get("info") or {}
        if self.token and datos.get("token") != self.token:
            self.token = None
            await self.send_json({"evento": "perdido"})
        await self.send_json({"evento": "bloqueado", "propio": bool(self.token and datos.get("token") == self.token)})
