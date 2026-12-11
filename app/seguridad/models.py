"""
Control de accesos, sesiones, registro de errores y avisos (patrón de federacio_py).

  - RegistroAcceso: cada intento de entrada (correcto o fallido), 2FA, salidas y
    caducidades, con IP, navegador y el identificador de sesión. Solo inserción.
  - BloqueoCuenta: cuenta bloqueada tras demasiados intentos fallidos. Caduca sola
    (LOGIN_BLOQUEO_CUENTA_MINUTOS) y la administración puede levantarla antes.
  - SesionActiva: índice de las sesiones abiertas (el almacén real está en Redis) para
    ver quién está dentro, desde dónde, y cerrar sesiones a distancia.
  - RegistroError: errores del servidor, de las tareas en segundo plano y del navegador,
    con un UUID que ve el usuario en la página de error y que llega en el aviso.
  - NotificacionRegla: a quién se avisa por correo de cada tipo de evento.

El identificador de sesión que se muestra y se cruza en las trazas (`sesion_id`) es un
valor aleatorio propio, NO la clave de la cookie de sesión (que daría acceso a la cuenta).
"""
import re
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class SoloInsercion(models.Model):
    """Traza inmutable: no se modifica ni se borra (también en la BD, ver privilegios_bd)."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk is not None and not kwargs.get("force_insert"):
            raise ValidationError("Registro inmutable: no se puede modificar.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Registro inmutable: no se puede borrar.")


class RegistroAcceso(SoloInsercion):
    class Tipo(models.TextChoices):
        LOGIN = "login", _("Entrada correcta")
        FALLO = "fallo", _("Contraseña incorrecta")
        BLOQUEADO = "bloqueado", _("Intento con la entrada bloqueada")
        BLOQUEO_CUENTA = "bloqueo_cuenta", _("Cuenta bloqueada por intentos")
        DESBLOQUEO = "desbloqueo", _("Cuenta desbloqueada")
        MFA = "mfa", _("Segundo factor correcto")
        MFA_FALLO = "mfa_fallo", _("Segundo factor incorrecto")
        LOGOUT = "logout", _("Salida")
        EXPIRADA = "expirada", _("Sesión caducada por inactividad")
        CERRADA = "cerrada", _("Sesión cerrada por la administración")

    fecha = models.DateTimeField(_("fecha"), default=timezone.now, db_index=True)
    email = models.CharField(_("usuario"), max_length=254)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="accesos")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    tipo = models.CharField(_("tipo"), max_length=16, choices=Tipo.choices, db_index=True)
    exito = models.BooleanField(_("correcto"), default=False)
    ip = models.GenericIPAddressField(_("IP"), null=True, blank=True)
    user_agent = models.CharField(_("navegador"), max_length=300, blank=True)
    sesion_id = models.CharField(_("sesión"), max_length=32, blank=True, db_index=True)

    class Meta:
        ordering = ["-fecha"]
        verbose_name = _("registro de acceso")
        verbose_name_plural = _("registros de acceso")
        indexes = [models.Index(fields=["email", "-fecha"]), models.Index(fields=["empresa", "-fecha"])]

    def __str__(self):
        return f"{self.fecha:%Y-%m-%d %H:%M} {self.email} {self.tipo}"


class BloqueoCuentaQuerySet(models.QuerySet):
    def activos(self):
        qs = self.filter(desbloqueado_en__isnull=True)
        limite = BloqueoCuenta.limite_vigencia()
        return qs.filter(bloqueado_en__gt=limite) if limite else qs


class BloqueoCuenta(models.Model):
    """Un registro por cuenta: un bloqueo nuevo reactiva el anterior."""

    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="bloqueo")
    bloqueado_en = models.DateTimeField(_("bloqueada el"), default=timezone.now)
    motivo = models.CharField(_("motivo"), max_length=255, blank=True)
    ip = models.GenericIPAddressField(_("IP del último intento"), null=True, blank=True)
    desbloqueado_en = models.DateTimeField(_("desbloqueada el"), null=True, blank=True)
    desbloqueado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                         related_name="+")

    objects = BloqueoCuentaQuerySet.as_manager()

    class Meta:
        verbose_name = _("bloqueo de cuenta")
        verbose_name_plural = _("bloqueos de cuenta")

    @staticmethod
    def duracion():
        minutos = settings.LOGIN_BLOQUEO_CUENTA_MINUTOS
        return timedelta(minutes=minutos) if minutos > 0 else None

    @classmethod
    def limite_vigencia(cls):
        d = cls.duracion()
        return timezone.now() - d if d else None

    @property
    def hasta(self):
        d = self.duracion()
        return self.bloqueado_en + d if d else None

    @property
    def activo(self):
        if self.desbloqueado_en is not None:
            return False
        return self.hasta is None or timezone.now() < self.hasta


class SesionActiva(models.Model):
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sesiones")
    session_key = models.CharField(max_length=64, unique=True)
    sesion_id = models.CharField(_("sesión"), max_length=32, db_index=True)
    creada = models.DateTimeField(_("iniciada"), default=timezone.now)
    vista = models.DateTimeField(_("última actividad"), default=timezone.now, db_index=True)
    ip = models.GenericIPAddressField(_("IP"), null=True, blank=True)
    user_agent = models.CharField(_("navegador"), max_length=300, blank=True)
    mfa = models.BooleanField(_("con segundo factor"), default=False)

    class Meta:
        ordering = ["-vista"]
        verbose_name = _("sesión activa")
        verbose_name_plural = _("sesiones activas")

    def __str__(self):
        return f"{self.usuario_id}:{self.sesion_id}"

    @property
    def dispositivo(self):
        return describir_navegador(self.user_agent)


class RegistroError(models.Model):
    class Nivel(models.TextChoices):
        WARNING = "WARNING", "WARNING"
        ERROR = "ERROR", "ERROR"
        CRITICAL = "CRITICAL", "CRITICAL"

    class Origen(models.TextChoices):
        SERVIDOR = "servidor", _("Servidor")
        JS = "js", _("Navegador")
        TAREA = "tarea", _("Tarea en segundo plano")
        API = "api", _("API")

    class Estado(models.TextChoices):
        NUEVO = "nuevo", _("Nuevo")
        EN_PROCESO = "en_proceso", _("En proceso")
        RESUELTO = "resuelto", _("Resuelto")
        DESCARTADO = "descartado", _("Descartado")

    uuid = models.CharField(_("identificador"), max_length=32, unique=True)
    fecha = models.DateTimeField(_("fecha"), default=timezone.now, db_index=True)
    nivel = models.CharField(_("nivel"), max_length=10, choices=Nivel.choices, default=Nivel.ERROR)
    origen = models.CharField(_("origen"), max_length=10, choices=Origen.choices, default=Origen.SERVIDOR,
                              db_index=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    usuario_nombre = models.CharField(_("usuario"), max_length=150, blank=True)
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    url = models.CharField(_("dirección"), max_length=500, blank=True)
    metodo = models.CharField(_("método"), max_length=10, blank=True)
    codigo = models.CharField(_("tipo"), max_length=80, blank=True, db_index=True)
    excepcion = models.CharField(_("error"), max_length=255, blank=True)
    huella = models.CharField(max_length=40, blank=True, db_index=True)  # agrupa repeticiones del mismo error
    traceback = models.TextField(_("traza"), blank=True)
    request_id = models.CharField(_("petición"), max_length=32, blank=True, db_index=True)
    sesion_id = models.CharField(_("sesión"), max_length=32, blank=True, db_index=True)
    user_agent = models.CharField(_("navegador"), max_length=300, blank=True)
    estado = models.CharField(_("estado"), max_length=12, choices=Estado.choices, default=Estado.NUEVO)
    notas = models.TextField(_("notas"), blank=True)
    avisado = models.BooleanField(_("avisado por correo"), default=False)

    class Meta:
        ordering = ["-fecha"]
        verbose_name = _("registro de error")
        verbose_name_plural = _("registros de errores")
        indexes = [models.Index(fields=["estado", "-fecha"])]

    def __str__(self):
        return f"{self.uuid} {self.codigo}"

    @classmethod
    def purgar(cls, dias):
        if not dias or dias <= 0:
            return 0
        return cls.objects.filter(fecha__lt=timezone.now() - timedelta(days=dias)).delete()[0]


class NotificacionRegla(models.Model):
    """Qué se avisa por correo y a quién. Sin empresa: reglas de toda la plataforma (solo
    el superadministrador); con empresa: avisos de lo que ocurre en esa empresa."""

    class Evento(models.TextChoices):
        ERRORES = "errores", _("Errores de la aplicación")
        ACCESOS_DENEGADOS = "accesos_denegados", _("Cuentas bloqueadas por intentos fallidos")
        NUEVO_USUARIO = "nuevo_usuario", _("Altas de usuarios")
        CAMBIO_PERMISOS = "cambio_permisos", _("Cambios de roles, permisos y segundo factor")
        EXPORTACION_MASIVA = "exportacion_masiva", _("Exportaciones masivas de datos")
        BORRADO_MASIVO = "borrado_masivo", _("Borrados masivos de datos")
        PERMISO_DENEGADO = "permiso_denegado", _("Intentos repetidos de entrar donde no se tiene permiso")
        API = "api", _("Cambios en la API (activación y tokens)")

    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, null=True, blank=True,
                                related_name="+", verbose_name=_("empresa"))
    evento = models.CharField(_("evento"), max_length=30, choices=Evento.choices)
    destinatarios = models.TextField(_("destinatarios"), help_text=_("Correos separados por comas o en líneas."))
    activo = models.BooleanField(_("activa"), default=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["evento"]
        verbose_name = _("regla de aviso")
        verbose_name_plural = _("reglas de aviso")

    def __str__(self):
        return f"{self.get_evento_display()} → {self.destinatarios[:40]}"

    def lista_destinatarios(self):
        return [c.strip().lower() for c in re.split(r"[,;\n]+", self.destinatarios or "") if c.strip()]

    def clean(self):
        from django.core.validators import validate_email

        correos = self.lista_destinatarios()
        if not correos:
            raise ValidationError({"destinatarios": _("Indica al menos un correo.")})
        for c in correos:
            try:
                validate_email(c)
            except ValidationError:
                raise ValidationError({"destinatarios": _("«%(c)s» no es un correo válido.") % {"c": c}})


# ---------------------------------------------------------------------------- utilidades
_NAVEGADORES = [("Edg/", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"), ("Firefox/", "Firefox"),
                ("CriOS", "Chrome"), ("Chrome/", "Chrome"), ("Safari/", "Safari")]
_SISTEMAS = [("Android", "Android"), ("iPad", "iPad"), ("iPhone", "iPhone"), ("Windows", "Windows"),
             ("Mac OS X", "macOS"), ("CrOS", "ChromeOS"), ("Linux", "Linux")]


def describir_navegador(ua):
    """«Chrome · Android» a partir del User-Agent (sin librerías externas)."""
    ua = ua or ""
    nav = next((n for clave, n in _NAVEGADORES if clave in ua), "")
    so = next((s for clave, s in _SISTEMAS if clave in ua), "")
    if "GesZoo-Tableta" in ua:
        nav = "GesZoo"
    return " · ".join(x for x in (nav, so) if x) or (ua[:40] if ua else "—")


def icono_dispositivo(ua):
    ua = ua or ""
    if "iPad" in ua or ("Android" in ua and "Mobile" not in ua):
        return "ti-device-tablet"
    if "Mobile" in ua or "iPhone" in ua:
        return "ti-device-mobile"
    return "ti-device-desktop"
