"""
Trabajo sin conexión desde tabletas (PWA en /movil/).

- Dispositivo: tableta vinculada a un EQUIPO. Se vincula con un código de un solo uso que
  genera la web; a cambio recibe un token (solo se guarda su SHA-256) que se puede revocar.
- PinUsuario: PIN con el que cada integrante del equipo se identifica en la tableta. La
  tableta recibe un verificador PBKDF2 (nunca el PIN) para comprobarlo sin conexión.
- OperacionSync: cada operación que envía una tableta, por su UUID. Hace idempotente el
  envío (si se repite, se devuelve el resultado guardado), traduce las referencias a
  registros creados sin conexión y deja rastro de quién registró qué y desde dónde.
"""
import base64
import hashlib
import hmac
import datetime as dt
import secrets

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

ALFABETO_CODIGO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sin 0/O ni 1/I
PIN_ITERACIONES = 210_000


def resumen(valor):
    return hashlib.sha256(valor.encode()).hexdigest()


def normalizar_codigo(codigo):
    return "".join(c for c in (codigo or "").upper() if c in ALFABETO_CODIGO)


class Dispositivo(models.Model):
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+",
                                editable=False)
    equipo = models.ForeignKey("organizacion.Equipo", on_delete=models.PROTECT, related_name="dispositivos",
                               verbose_name=_("equipo"))
    nombre = models.CharField(_("nombre"), max_length=80, help_text=_("Por ejemplo: Tableta delfines 1."))
    activo = models.BooleanField(_("activo"), default=True)
    token_hash = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    codigo_hash = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    codigo_caduca = models.DateTimeField(null=True, blank=True, editable=False)
    vinculado = models.DateTimeField(_("vinculado"), null=True, blank=True, editable=False)
    ultimo_contacto = models.DateTimeField(_("último contacto"), null=True, blank=True, editable=False)
    ultima_ip = models.GenericIPAddressField(null=True, blank=True, editable=False)
    agente = models.CharField(max_length=250, blank=True, editable=False)
    creado = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    revocado = models.DateTimeField(_("revocado"), null=True, blank=True, editable=False)
    revocado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="+")

    class Meta:
        verbose_name = _("tableta")
        verbose_name_plural = _("tabletas")
        ordering = ["equipo__nombre", "nombre"]

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        self.empresa_id = self.equipo.empresa_id
        super().save(*args, **kwargs)

    @property
    def vinculable(self):
        return bool(self.activo and self.codigo_hash and self.codigo_caduca and self.codigo_caduca > timezone.now())

    def nuevo_codigo(self, minutos=None):
        """Genera un código de vinculación de un solo uso. Devuelve el código en claro
        (solo se muestra una vez); invalida el token anterior hasta que se use."""
        minutos = minutos or settings.MOVIL_CODIGO_MINUTOS
        codigo = "".join(secrets.choice(ALFABETO_CODIGO) for _ in range(10))
        self.codigo_hash = resumen(codigo)
        self.codigo_caduca = timezone.now() + dt.timedelta(minutes=minutos)
        self.activo = True
        self.revocado = None
        self.revocado_por = None
        self.save()
        return f"{codigo[:5]}-{codigo[5:]}"

    def vincular(self):
        """Consume el código y emite el token del dispositivo (en claro, una sola vez)."""
        token = secrets.token_urlsafe(32)
        self.token_hash = resumen(token)
        self.codigo_hash = ""
        self.codigo_caduca = None
        self.vinculado = timezone.now()
        self.save()
        return token

    def revocar(self, usuario=None):
        self.activo = False
        self.token_hash = ""
        self.codigo_hash = ""
        self.codigo_caduca = None
        self.revocado = timezone.now()
        self.revocado_por = usuario
        self.save()

    def usuarios(self):
        """Personas que pueden trabajar en la tableta: activas, de la empresa, con un ámbito
        que incluye el equipo de la tableta y con PIN configurado."""
        from cuentas.models import Usuario

        eq = self.equipo
        q = (models.Q(es_admin_empresa=True) | models.Q(ambitos__nivel="empresa")
             | models.Q(ambitos__nivel="sede", ambitos__sede_id=eq.sede_id)
             | models.Q(ambitos__nivel="division", ambitos__division_id=eq.division_id)
             | models.Q(ambitos__nivel="departamento", ambitos__departamento_id=eq.departamento_id)
             | models.Q(ambitos__nivel="equipo", ambitos__equipo_id=eq.pk))
        return (Usuario.objects.filter(q, is_active=True, empresa_id=self.empresa_id, pin_tableta__isnull=False)
                .select_related("pin_tableta").distinct().order_by("nombre", "apellidos"))


class PinUsuario(models.Model):
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="pin_tableta")
    sal = models.CharField(max_length=32)
    iteraciones = models.PositiveIntegerField(default=PIN_ITERACIONES)
    verificador = models.CharField(max_length=64)
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("PIN de tableta")
        verbose_name_plural = _("PIN de tableta")

    @staticmethod
    def derivar(pin, sal, iteraciones):
        clave = hashlib.pbkdf2_hmac("sha256", pin.encode(), base64.b64decode(sal), iteraciones)
        return base64.b64encode(clave).decode()

    @classmethod
    def establecer(cls, usuario, pin):
        sal = base64.b64encode(secrets.token_bytes(16)).decode()
        obj, _creado = cls.objects.update_or_create(
            usuario=usuario,
            defaults={"sal": sal, "iteraciones": PIN_ITERACIONES,
                      "verificador": cls.derivar(pin, sal, PIN_ITERACIONES)})
        return obj

    def comprobar(self, pin):
        return hmac.compare_digest(self.derivar(pin, self.sal, self.iteraciones), self.verificador)


class OperacionSync(models.Model):
    APLICADA, ERROR, CONFLICTO = "aplicada", "error", "conflicto"
    ESTADOS = [(APLICADA, _("Aplicada")), (ERROR, _("Rechazada")), (CONFLICTO, _("Conflicto"))]

    uuid = models.UUIDField(unique=True)
    dispositivo = models.ForeignKey(Dispositivo, on_delete=models.PROTECT, related_name="operaciones")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+")
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    tipo = models.CharField(max_length=40)
    momento = models.DateTimeField(null=True, blank=True, help_text="Cuándo se registró en la tableta.")
    recibida = models.DateTimeField(auto_now=True)
    estado = models.CharField(max_length=10, choices=ESTADOS)
    content_type = models.ForeignKey(ContentType, on_delete=models.SET_NULL, null=True, blank=True)
    objeto_id = models.PositiveBigIntegerField(null=True, blank=True)
    resultado = models.JSONField(default=dict)
    intentos = models.PositiveSmallIntegerField(default=1)

    class Meta:
        verbose_name = _("operación de tableta")
        verbose_name_plural = _("operaciones de tabletas")
        ordering = ["-recibida"]
        indexes = [models.Index(fields=["dispositivo", "-recibida"]), models.Index(fields=["empresa", "estado"])]
