from django.urls import re_path

from .consumers import BloqueoConsumer

websocket_urlpatterns = [
    re_path(r"^ws/bloqueo/(?P<recurso>[a-z_]+)/(?P<pk>\d+)/$", BloqueoConsumer.as_asgi()),
]
