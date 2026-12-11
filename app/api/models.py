"""
API externa de GesZoo (solo lectura), lista para usarse pero APAGADA.

Para que responda hacen falta DOS llaves:
  1. el servidor la permite: API_PERMITIDA=true en el .env (por defecto false);
  2. el superadministrador la activa en Seguridad → API (ConfiguracionAPI.habilitada).
Con cualquiera de las dos cerrada, toda llamada recibe 503 y queda en el registro.

Autenticación con token Bearer «gz_…». Del token solo se guarda el HASH SHA-256 (el
token en claro se muestra una única vez, al crearlo). Cada token pertenece a UNA empresa
(nunca ve datos de otra), tiene recursos concedidos, caducidad, IPs permitidas opcionales
y se puede revocar. Cada llamada queda en LlamadaAPI (inmutable, solo metadatos).
"""
import hashlib
import ipaddress
import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

PREFIJO = "gz_"

# recurso -> (nombre, descripción)
RECURSOS = {
    "individuos": (_("Individuos"), _("Ficha básica: nombre, especie, sexo, equipo, estado.")),
    "pesos": (_("Pesos"), _("Pesajes de cada individuo.")),
    "alimentacion": (_("Alimentación"), _("Consumo diario pautado y consumido.")),
    "diario": (_("Diario de entrenos"), _("Sesiones y comportamientos valorados.")),
    "controles": (_("Controles de instalaciones"), _("Mediciones (temperatura, cloro…) y sus rangos.")),
}


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


class ConfiguracionAPI(models.Model):
    """Interruptor global (una sola fila)."""

    habilitada = models.BooleanField(_("API habilitada"), default=False)
    cambiada = models.DateTimeField(_("último cambio"), null=True, blank=True)
    cambiada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="+")

    class Meta:
        verbose_name = _("configuración de la API")
        verbose_name_plural = _("configuración de la API")

    @classmethod
    def actual(cls):
        obj, _c = cls.objects.get_or_create(pk=1)
        return obj

    @classmethod
    def estado(cls):
        """{"permitida", "habilitada", "activa"}: activa solo con las dos llaves."""
        habilitada = cls.actual().habilitada
        return {"permitida": settings.API_PERMITIDA, "habilitada": habilitada,
                "activa": bool(settings.API_PERMITIDA and habilitada)}


class TokenAPIQuerySet(models.QuerySet):
    def vigentes(self):
        return self.filter(revocado_en__isnull=True, expira_en__gt=timezone.now())


class TokenAPI(models.Model):
    nombre = models.CharField(_("nombre"), max_length=100, help_text=_("Para quién o para qué es."))
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.PROTECT, related_name="tokens_api",
                                verbose_name=_("empresa"))
    prefijo = models.CharField(max_length=12, editable=False)
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    recursos = models.JSONField(_("recursos"), default=list)
    ips_permitidas = models.TextField(_("IPs permitidas"), blank=True,
                                      help_text=_("Opcional. Una IP o red por línea (p. ej. 203.0.113.0/24)."))
    expira_en = models.DateTimeField(_("caduca"))
    creado_en = models.DateTimeField(_("creado"), auto_now_add=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    revocado_en = models.DateTimeField(_("revocado"), null=True, blank=True)
    revocado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="+")
    ultimo_uso = models.DateTimeField(_("último uso"), null=True, blank=True)
    usos = models.PositiveIntegerField(_("llamadas"), default=0)

    objects = TokenAPIQuerySet.as_manager()

    class Meta:
        ordering = ["-creado_en"]
        verbose_name = _("token de la API")
        verbose_name_plural = _("tokens de la API")

    def __str__(self):
        return f"{self.nombre} ({self.prefijo}…)"

    @classmethod
    def emitir(cls, **campos):
        """Crea el token y devuelve (objeto, token_en_claro). El claro no se guarda."""
        token = PREFIJO + secrets.token_urlsafe(32)
        obj = cls(prefijo=token[:10], token_hash=hash_token(token), **campos)
        obj.full_clean()
        obj.save()
        return obj, token

    @classmethod
    def buscar(cls, token):
        if not token or not token.startswith(PREFIJO):
            return None
        return cls.objects.select_related("empresa").filter(token_hash=hash_token(token)).first()

    @property
    def vigente(self):
        return self.revocado_en is None and self.expira_en > timezone.now()

    @property
    def estado(self):
        if self.revocado_en:
            return "revocado"
        return "vigente" if self.expira_en > timezone.now() else "caducado"

    def redes(self):
        salida = []
        for linea in (self.ips_permitidas or "").split():
            try:
                salida.append(ipaddress.ip_network(linea.strip(), strict=False))
            except ValueError:
                continue
        return salida

    def ip_permitida(self, ip):
        redes = self.redes()
        if not redes:
            return True
        try:
            direccion = ipaddress.ip_address(ip)
        except (ValueError, TypeError):
            return False
        return any(direccion in r for r in redes)

    def clean(self):
        desconocidos = set(self.recursos or []) - set(RECURSOS)
        if desconocidos or not self.recursos:
            raise ValidationError({"recursos": _("Elige al menos un recurso válido.")})
        for linea in (self.ips_permitidas or "").split():
            try:
                ipaddress.ip_network(linea.strip(), strict=False)
            except ValueError:
                raise ValidationError({"ips_permitidas": _("«%(ip)s» no es una IP o red válida.") % {"ip": linea}})


class LlamadaAPI(models.Model):
    """Registro INMUTABLE de llamadas (solo metadatos, nunca la respuesta)."""

    fecha = models.DateTimeField(_("fecha"), default=timezone.now, db_index=True)
    token = models.ForeignKey(TokenAPI, on_delete=models.SET_NULL, null=True, blank=True, related_name="llamadas")
    token_nombre = models.CharField(_("token"), max_length=100, blank=True)
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    metodo = models.CharField(_("método"), max_length=8)
    ruta = models.CharField(_("ruta"), max_length=300)
    consulta = models.CharField(_("parámetros"), max_length=300, blank=True)
    estado = models.PositiveSmallIntegerField(_("código HTTP"))
    resultado = models.CharField(_("resultado"), max_length=30)
    n_resultados = models.PositiveIntegerField(_("resultados"), null=True, blank=True)
    duracion_ms = models.PositiveIntegerField(_("duración (ms)"), default=0)
    ip = models.GenericIPAddressField(_("IP"), null=True, blank=True)
    user_agent = models.CharField(_("cliente"), max_length=300, blank=True)
    request_id = models.CharField(max_length=32, blank=True)

    class Meta:
        ordering = ["-fecha"]
        verbose_name = _("llamada a la API")
        verbose_name_plural = _("llamadas a la API")
        indexes = [models.Index(fields=["token", "-fecha"])]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValidationError("El registro de llamadas es inmutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("El registro de llamadas es inmutable.")
