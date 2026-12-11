"""
GesZoo · configuración de Django.

Los valores sensibles llegan por variables de entorno (.env). Estructura y decisiones
alineadas con federacio_py (TLS en todos los tramos internos, roles de BD con el mínimo
privilegio, Redis TLS, sesiones en Redis, CSP estricta sin CDNs).
"""
import importlib.util
import os
import ssl
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

from django.utils.translation import gettext_lazy as _

BASE_DIR = Path(__file__).resolve().parent.parent


def env(nombre, defecto=None):
    return os.environ.get(nombre, defecto)


def env_bool(nombre, defecto=False):
    valor = os.environ.get(nombre)
    if valor is None:
        return defecto
    return valor.strip().lower() in ("1", "true", "yes", "si", "sí", "on")


def env_list(nombre, defecto=""):
    return [v.strip() for v in os.environ.get(nombre, defecto).split(",") if v.strip()]


def url_redis_con_clave(url, clave):
    """Añade la contraseña a una URL redis[s]:// que no la lleva."""
    partes = urlsplit(url)
    if not clave or partes.password:
        return url
    usuario = quote(partes.username or "", safe="")
    anfitrion = partes.hostname or "localhost"
    if partes.port:
        anfitrion = f"{anfitrion}:{partes.port}"
    return urlunsplit(partes._replace(netloc=f"{usuario}:{quote(clave, safe='')}@{anfitrion}"))


SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError("Falta DJANGO_SECRET_KEY en el .env")
SECRET_KEY_FALLBACKS = env_list("DJANGO_SECRET_KEY_FALLBACKS")

DEBUG = env_bool("DJANGO_DEBUG", False)
DOMAIN = env("DOMAIN", "localhost").strip()
HTTPS_PORT = env("HTTPS_PORT", "443").strip()
_ORIGEN = f"https://{DOMAIN}" + ("" if HTTPS_PORT == "443" else f":{HTTPS_PORT}")
SITE_URL = (env("SITE_URL") or _ORIGEN).rstrip("/")

ALLOWED_HOSTS = list(dict.fromkeys(env_list("DJANGO_ALLOWED_HOSTS") + [DOMAIN, "localhost", "127.0.0.1"]))
CSRF_TRUSTED_ORIGINS = list(dict.fromkeys(env_list("DJANGO_CSRF_TRUSTED_ORIGINS") + [_ORIGEN]))
WS_ORIGENES_PERMITIDOS = list(ALLOWED_HOSTS)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "channels",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "core",
    "organizacion",
    "cuentas",
    "edicion",
    "instalaciones",
    "individuos",
    "alimentacion",
    "salud",
    "actividades",
    "diario",
    "enriquecimiento",
    "almacenes",
    "seguridad",
    "api",
]

# Daphne (runserver ASGI) solo si está instalado: en la imagen siempre; en un entorno de
# pruebas mínimo puede faltar y no hace falta para los tests.
if importlib.util.find_spec("daphne"):
    INSTALLED_APPS.insert(0, "daphne")

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "seguridad.middleware.PeticionMiddleware",
    "cuentas.middleware.MFARequeridoMiddleware",
    "cuentas.middleware.EmpresaActivaMiddleware",
    "cuentas.middleware.IdiomaUsuarioMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "seguridad.middleware.AuditoriaRespuestasMiddleware",
    "seguridad.middleware.ErroresMiddleware",
]

ROOT_URLCONF = "geszoo.urls"
ASGI_APPLICATION = "geszoo.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.app",
            ],
        },
    },
]

# --- Base de datos: PostgreSQL 18, TLS verify-full, roles separados ------------
# BD_ROL=migrador (servicio «migrar») usa DB_MIGRADOR_USER; web/tareas usan DB_APP_USER.
# Sin DB_APP_USER (desarrollo inicial) se usa POSTGRES_USER.
_BD_ROL = env("BD_ROL", "app")
if env("DB_APP_USER"):
    if _BD_ROL == "migrador":
        _BD_USUARIO, _BD_CLAVE = env("DB_MIGRADOR_USER"), env("DB_MIGRADOR_PASSWORD", "")
    else:
        _BD_USUARIO, _BD_CLAVE = env("DB_APP_USER"), env("DB_APP_PASSWORD", "")
else:
    _BD_USUARIO, _BD_CLAVE = env("POSTGRES_USER", "geszoo"), env("POSTGRES_PASSWORD", "")

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "geszoo"),
        "USER": _BD_USUARIO,
        "PASSWORD": _BD_CLAVE,
        "HOST": env("DB_HOST", "db"),
        "PORT": env("DB_PORT", "5432"),
        "CONN_MAX_AGE": 0,
        "OPTIONS": {
            "sslmode": env("DB_SSLMODE", "verify-full"),
            "sslrootcert": env("DB_SSLROOTCERT", "/certs/ca.crt"),
            "application_name": "geszoo",
            "connect_timeout": int(env("DB_CONNECT_TIMEOUT", "10")),
            **({"pool": {
                "min_size": int(env("DB_POOL_MIN", "2")),
                "max_size": int(env("DB_POOL_MAX", "10")),
                "timeout": int(env("DB_POOL_TIMEOUT", "20")),
            }} if env("DB_POOL", "1") != "0" else {}),
        },
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "cuentas.Usuario"

# --- Redis: caché, sesiones, canales, bloqueos y Celery -----------------------
REDIS_URL = url_redis_con_clave(env("REDIS_URL", "redis://localhost:6379/0"), env("REDIS_PASSWORD", ""))
REDIS_SEGURIDAD_URL = url_redis_con_clave(env("REDIS_SEGURIDAD_URL", "") or REDIS_URL, env("REDIS_PASSWORD", ""))
_REDIS_TLS = REDIS_URL.startswith("rediss://")
REDIS_SSL_OPCIONES = (
    {"ssl_ca_certs": env("REDIS_SSL_CA", "/certs/ca.crt"), "ssl_cert_reqs": "required"} if _REDIS_TLS else {}
)
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
        "KEY_PREFIX": "gz",
        "OPTIONS": dict(REDIS_SSL_OPCIONES),
    },
    "seguridad": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_SEGURIDAD_URL,
        "KEY_PREFIX": "gz-seg",
        "OPTIONS": dict(REDIS_SSL_OPCIONES),
    },
}
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [{"address": REDIS_URL, **REDIS_SSL_OPCIONES} if _REDIS_TLS else REDIS_URL],
            "prefix": "gz-ch",
        },
    }
}

# --- Celery -----------------------------------------------------------------
CELERY_BROKER_URL = url_redis_con_clave(env("CELERY_BROKER_URL", "") or REDIS_URL, env("REDIS_PASSWORD", ""))
if CELERY_BROKER_URL.startswith("rediss://"):
    CELERY_BROKER_USE_SSL = {"ssl_cert_reqs": ssl.CERT_REQUIRED, "ssl_ca_certs": env("REDIS_SSL_CA", "/certs/ca.crt")}
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = 600
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TIMEZONE = "Europe/Madrid"
# Tareas periódicas (las tareas viven en <app>/tareas.py).
from celery.schedules import crontab  # noqa: E402

CELERY_BEAT_SCHEDULE = {
    # Hoja diaria con 4 días de antelación (dieta pautada + medicación/suplementación).
    "hoja-diaria": {"task": "alimentacion.generar_hoja_diaria", "schedule": crontab(hour=2, minute=17)},
    "finalizar-pautas": {"task": "salud.finalizar_pautas", "schedule": crontab(hour=0, minute=41)},
    # Índice de sesiones: quita las que Redis ya no tiene y cierra las abandonadas.
    "podar-sesiones": {"task": "seguridad.podar_sesiones", "schedule": crontab(minute=23)},
    "purgar-errores": {"task": "seguridad.purgar_errores", "schedule": crontab(hour=3, minute=37)},
}

# --- Sesiones -----------------------------------------------------------------
SESSION_ENGINE = "django.contrib.sessions.backends.cache"
SESSION_CACHE_ALIAS = "seguridad"
SESSION_COOKIE_NAME = "gz_sesion"
SESSION_COOKIE_AGE = int(env("SESSION_HORAS", "10")) * 3600
SESSION_INACTIVIDAD_MINUTOS = int(env("SESSION_INACTIVIDAD_MINUTOS", "30"))
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = env_bool("COOKIES_SEGURAS", True)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_COOKIE_HTTPONLY = True

# --- Autenticación ------------------------------------------------------------
AUTHENTICATION_BACKENDS = ["cuentas.backends.BackendEmail"]
LOGIN_URL = "cuentas:login"
LOGIN_REDIRECT_URL = "core:inicio"
LOGOUT_REDIRECT_URL = "cuentas:login"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_RESET_TIMEOUT = int(env("PASSWORD_RESET_HORAS", "2")) * 3600
# Intentos de login: tras LOGIN_MAX_FALLOS en LOGIN_BLOQUEO_MINUTOS se bloquea la cuenta/IP.
LOGIN_MAX_FALLOS = int(env("LOGIN_MAX_FALLOS", "5"))
LOGIN_BLOQUEO_MINUTOS = int(env("LOGIN_BLOQUEO_MINUTOS", "15"))
# Bloqueo de la CUENTA (persistente, en seguridad.BloqueoCuenta) tras LOGIN_MAX_FALLOS_CUENTA
# fallos seguidos; caduca a los LOGIN_BLOQUEO_CUENTA_MINUTOS (0 = hasta que la desbloquee
# la administración). Se avisa con la regla «accesos_denegados».
LOGIN_MAX_FALLOS_CUENTA = int(env("LOGIN_MAX_FALLOS_CUENTA", "10"))
LOGIN_BLOQUEO_CUENTA_MINUTOS = int(env("LOGIN_BLOQUEO_CUENTA_MINUTOS", "60"))
# MFA: obligatorio solo para el superadministrador (administrador global). Para el resto
# está desactivado por defecto y lo activa el superadministrador usuario a usuario
# (Usuario.mfa_obligatorio).
OTP_TOTP_ISSUER = "GesZoo"

# --- Bloqueo lógico de edición ------------------------------------------------
BLOQUEO_TTL_SEGUNDOS = int(env("BLOQUEO_TTL_SEGUNDOS", "60"))
BLOQUEO_TTL_DESCONEXION = int(env("BLOQUEO_TTL_DESCONEXION", "15"))

# --- Correo -------------------------------------------------------------------
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env("EMAIL_HOST", "mail.polsatecles.com")
EMAIL_PORT = int(env("EMAIL_PORT", "465"))
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", True)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_TIMEOUT = 20
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "GesZoo <no-reply@polsatecles.com>")
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# --- Errores y avisos ------------------------------------------------------------
# Sin reglas de aviso para «errores», los errores se avisan a ERRORES_EMAIL.
ERRORES_EMAIL = env_list("ERRORES_EMAIL")
ERRORES_AVISO_MINUTOS = int(env("ERRORES_AVISO_MINUTOS", "30"))   # sin repetir aviso del mismo error
ERRORES_DIAS_CONSERVAR = int(env("ERRORES_DIAS_CONSERVAR", "365"))
ERRORES_JS_POR_MINUTO = int(env("ERRORES_JS_POR_MINUTO", "30"))
AVISO_MASIVO_UMBRAL = int(env("AVISO_MASIVO_UMBRAL", "20"))
AVISO_MASIVO_VENTANA_MIN = int(env("AVISO_MASIVO_VENTANA_MIN", "10"))

# --- API externa ----------------------------------------------------------------------
# Doble llave: el servidor la permite (API_PERMITIDA=true en el .env) Y el superadministrador
# la activa en Seguridad → API. Por ahora está APAGADA: toda llamada recibe 503.
API_PERMITIDA = env_bool("API_PERMITIDA", False)
API_LIMITE_POR_MINUTO = int(env("API_LIMITE_POR_MINUTO", "60"))
API_TOKEN_DIAS_MAX = int(env("API_TOKEN_DIAS_MAX", "365"))

# --- Internacionalización -----------------------------------------------------
# Castellano, valenciano e inglés. El valenciano usa el código «ca»: así los textos
# propios de Django (validaciones, fechas...) salen del catálogo catalán que trae Django
# y los de GesZoo de locale/ca, redactados en valenciano (igual que federacio).
LANGUAGE_CODE = "es"
LANGUAGES = [("es", "Castellano"), ("ca", "Valencià"), ("en", "English")]
LOCALE_PATHS = [BASE_DIR / "locale"]
LANGUAGE_COOKIE_NAME = "gz_idioma"
LANGUAGE_COOKIE_AGE = 365 * 24 * 3600
LANGUAGE_COOKIE_SECURE = env_bool("COOKIES_SEGURAS", True)
LANGUAGE_COOKIE_SAMESITE = "Lax"
# Formato europeo (dd/mm/aaaa, 24 h) también en inglés.
FORMAT_MODULE_PATH = ["geszoo.formats"]
TIME_ZONE = "Europe/Madrid"
USE_I18N = True
USE_TZ = True

# --- Estáticos y ficheros subidos ---------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"},
}
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FOTO_MAX_BYTES = int(env("FOTO_MAX_MB", "8")) * 1024 * 1024

# --- Seguridad HTTP -----------------------------------------------------------
# TLS termina en el edge y se re-cifra hasta Daphne; el Caddy de la app fija
# X-Forwarded-Proto=https. Las cabeceras de seguridad y la CSP las pone Caddy.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# El dominio público llega en X-Forwarded-Host (lo pone el edge y lo conserva el Caddy de
# la app, que confía en las redes privadas). Daphne solo es accesible desde ese Caddy, así
# que la cabecera es de fiar; ALLOWED_HOSTS sigue validando su valor.
USE_X_FORWARDED_HOST = True
SECURE_SSL_REDIRECT = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# --- Logs -----------------------------------------------------------------------
LOG_DIR = Path(env("LOG_DIR", str(BASE_DIR / "logs")))
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"consola": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "root": {"handlers": ["consola"], "level": env("LOG_NIVEL", "INFO")},
    "loggers": {
        "django.security": {"handlers": ["consola"], "level": "WARNING", "propagate": False},
        "geszoo.auditoria": {"handlers": ["consola"], "level": "INFO", "propagate": False},
        "geszoo.errores": {"handlers": ["consola"], "level": "WARNING", "propagate": False},
        "geszoo.seguridad": {"handlers": ["consola"], "level": "INFO", "propagate": False},
        "geszoo.api": {"handlers": ["consola"], "level": "INFO", "propagate": False},
    },
}

# --- Tests: sin Redis ni TLS (GESZOO_TESTS=1) -----------------------------------
if env_bool("GESZOO_TESTS", False):
    CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "gz"},
        "seguridad": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "gz-seg"},
    }
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    CELERY_TASK_ALWAYS_EAGER = True
    EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    STORAGES["staticfiles"]["BACKEND"] = "django.contrib.staticfiles.storage.StaticFilesStorage"
    for _nombre in ("geszoo.auditoria", "geszoo.seguridad", "geszoo.errores", "geszoo.api"):
        LOGGING["loggers"][_nombre]["level"] = env("LOG_NIVEL_TESTS", "CRITICAL")
