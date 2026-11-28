import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "geszoo.settings")
django_asgi_app = get_asgi_application()

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import OriginValidator  # noqa: E402
from django.conf import settings  # noqa: E402

from edicion.routing import websocket_urlpatterns  # noqa: E402

# WebSocket solo desde los orígenes de la app y con la sesión de Django; el consumidor
# comprueba además el segundo factor y los permisos sobre el recurso.
application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        "websocket": OriginValidator(
            AuthMiddlewareStack(URLRouter(websocket_urlpatterns)),
            settings.WS_ORIGENES_PERMITIDOS,
        ),
    }
)
