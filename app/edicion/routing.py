from django.urls import re_path

from alimentacion.consumers import HojaConsumer

from .consumers import BloqueoConsumer

websocket_urlpatterns = [
    re_path(r"^ws/hoja/(?P<equipo>\d+)/(?P<fecha>\d{8})/$", HojaConsumer.as_asgi()),
    re_path(r"^ws/bloqueo/(?P<recurso>[a-z_]+)/(?P<pk>\d+)/$", BloqueoConsumer.as_asgi()),
]
