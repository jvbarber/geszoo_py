"""WebSocket de la hoja diaria: /ws/hoja/<equipo>/<aaaammdd>/

Todos los que tienen abierta la hoja de un equipo y un día ven al momento lo que anotan
los demás (consumos y administraciones). Solo lectura: se anota por POST (alimentacion:anotar)."""
import datetime as dt

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from cuentas import ambito
from edicion.consumers import _sesion_verificada


class HojaConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.grupo = None
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            await self.close(code=4401)
            return
        if not await database_sync_to_async(_sesion_verificada)(user, self.scope.get("session")):
            await self.close(code=4401)
            return
        kw = self.scope["url_route"]["kwargs"]
        try:
            fecha = dt.datetime.strptime(kw["fecha"], "%Y%m%d").date()
        except ValueError:
            await self.close(code=4400)
            return
        if not await database_sync_to_async(self._puede)(user, int(kw["equipo"])):
            await self.close(code=4403)
            return
        from .views import grupo_hoja

        self.grupo = grupo_hoja(int(kw["equipo"]), fecha)
        await self.channel_layer.group_add(self.grupo, self.channel_name)
        await self.accept()

    @staticmethod
    def _puede(user, equipo_id):
        from organizacion.models import Equipo

        return user.puede("alimentacion", "ver") and ambito.nodos_permitidos(user, Equipo).filter(pk=equipo_id).exists()

    async def disconnect(self, code):
        if self.grupo:
            await self.channel_layer.group_discard(self.grupo, self.channel_name)

    async def hoja_cambio(self, evento):
        await self.send_json(evento["datos"])
