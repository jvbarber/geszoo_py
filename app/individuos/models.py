"""Individuos (animales): ficha, identificaciones, equipo principal y compartidos."""
import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.catalogos import Catalogo
from core.models import AsignadoOrganizacion, ModeloVersionado


class Especie(Catalogo):
    GRUPOS = [
        ("mamifero", _("Mamífero")), ("ave", _("Ave")), ("reptil", _("Reptil")),
        ("anfibio", _("Anfibio")), ("pez", _("Pez")), ("invertebrado", _("Invertebrado")),
    ]
    nombre_cientifico = models.CharField(_("nombre científico"), max_length=150, blank=True)
    grupo = models.CharField(_("grupo"), max_length=15, choices=GRUPOS, default="mamifero")

    class Meta(Catalogo.Meta):
        verbose_name = _("especie")
        verbose_name_plural = _("especies")


class TipoIdentificacion(Catalogo):
    class Meta(Catalogo.Meta):
        verbose_name = _("tipo de identificación")
        verbose_name_plural = _("tipos de identificación")


def ruta_foto(instancia, nombre):
    # Nombre aleatorio: no revela el del fichero subido ni permite adivinar rutas.
    extension = Path(nombre).suffix.lower()[:5] or ".jpg"
    return f"empresas/{instancia.empresa_id}/individuos/{uuid.uuid4().hex}{extension}"


class Individuo(AsignadoOrganizacion, ModeloVersionado):
    SEXOS = [("M", _("Macho")), ("H", _("Hembra")), ("I", _("Indeterminado"))]
    ORIGENES = [
        ("centro", _("Nacido en el centro")), ("cesion", _("Cesión / préstamo")),
        ("rescate", _("Rescate")), ("adquisicion", _("Adquisición")), ("otro", _("Otro")),
    ]
    ESTADOS = [("activo", _("Activo")), ("trasladado", _("Trasladado")), ("baja", _("Baja")),
               ("fallecido", _("Fallecido"))]

    nombre = models.CharField(_("nombre"), max_length=100)
    especie = models.ForeignKey(Especie, on_delete=models.PROTECT, related_name="individuos",
                                verbose_name=_("especie"))
    sexo = models.CharField(_("sexo"), max_length=1, choices=SEXOS, default="I")
    fecha_nacimiento = models.DateField(_("fecha de nacimiento"), null=True, blank=True)
    nacimiento_aproximado = models.BooleanField(_("fecha aproximada"), default=False)
    lugar_nacimiento = models.CharField(_("lugar de nacimiento"), max_length=150, blank=True)
    origen = models.CharField(_("origen"), max_length=15, choices=ORIGENES, default="centro")
    foto = models.ImageField(_("foto"), upload_to=ruta_foto, null=True, blank=True)
    instalacion = models.ForeignKey("instalaciones.Instalacion", on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="individuos", verbose_name=_("instalación"),
                                    limit_choices_to={"tipo": "animales"})
    equipos_compartidos = models.ManyToManyField(
        "organizacion.Equipo", blank=True, related_name="individuos_compartidos",
        verbose_name=_("equipos con acceso"),
        help_text=_("Otros equipos que también trabajan con este individuo."),
    )
    estado = models.CharField(_("estado"), max_length=12, choices=ESTADOS, default="activo")
    fecha_baja = models.DateField(_("fecha de baja"), null=True, blank=True)
    notas = models.TextField(_("notas"), blank=True)

    class Meta:
        verbose_name = _("individuo")
        verbose_name_plural = _("individuos")
        ordering = ["nombre"]
        indexes = [models.Index(fields=["empresa", "estado"]), models.Index(fields=["equipo", "estado"])]

    def __str__(self):
        return f"{self.nombre} ({self.especie})"

    def get_absolute_url(self):
        return reverse("individuos:ficha", args=[self.pk])

    def antes_de_validar(self):
        if self.equipo_id:
            self.asignar_nodo(self.equipo)

    def clean(self):
        if not self.equipo_id:
            raise ValidationError({"equipo": _("El individuo debe pertenecer a un equipo.")})
        super().clean()
        if self.fecha_nacimiento and self.fecha_nacimiento > timezone.localdate():
            raise ValidationError({"fecha_nacimiento": _("La fecha no puede ser futura.")})
        if self.instalacion_id and self.empresa_id and self.instalacion.empresa_id != self.empresa_id:
            raise ValidationError({"instalacion": _("La instalación es de otra empresa.")})

    @property
    def edad(self):
        if not self.fecha_nacimiento:
            return None
        hoy = self.fecha_baja or timezone.localdate()
        anios = hoy.year - self.fecha_nacimiento.year - (
            (hoy.month, hoy.day) < (self.fecha_nacimiento.month, self.fecha_nacimiento.day))
        return max(anios, 0)


class Identificacion(models.Model):
    individuo = models.ForeignKey(Individuo, on_delete=models.CASCADE, related_name="identificaciones")
    tipo = models.ForeignKey(TipoIdentificacion, on_delete=models.PROTECT, verbose_name=_("tipo"))
    valor = models.CharField(_("identificación"), max_length=100)
    fecha = models.DateField(_("fecha de asignación"), null=True, blank=True)
    notas = models.CharField(_("notas"), max_length=200, blank=True)

    class Meta:
        verbose_name = _("identificación")
        verbose_name_plural = _("identificaciones")
        constraints = [models.UniqueConstraint(fields=["individuo", "tipo", "valor"], name="identificacion_unica")]

    def __str__(self):
        return f"{self.tipo}: {self.valor}"


class MovimientoIndividuo(models.Model):
    """Histórico de cambios de equipo principal, instalación y estado (solo inserción)."""

    TIPOS = [("equipo", _("Equipo")), ("instalacion", _("Instalación")), ("estado", _("Estado")),
             ("alta", _("Alta"))]
    individuo = models.ForeignKey(Individuo, on_delete=models.CASCADE, related_name="movimientos")
    fecha = models.DateField(_("fecha"), default=timezone.localdate)
    tipo = models.CharField(_("tipo"), max_length=12, choices=TIPOS)
    desde = models.CharField(_("desde"), max_length=200, blank=True)
    hacia = models.CharField(_("hacia"), max_length=200, blank=True)
    notas = models.CharField(_("notas"), max_length=250, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("movimiento")
        verbose_name_plural = _("movimientos")
        ordering = ["-fecha", "-creado"]


class Observacion(models.Model):
    """Observación anotada sobre un individuo (en la web o desde una tableta), con fotos."""

    CATEGORIAS = [("comportamiento", _("Comportamiento")), ("salud", _("Salud")),
                  ("alimentacion", _("Alimentación")), ("instalacion", _("Instalación")), ("otra", _("Otra"))]
    individuo = models.ForeignKey(Individuo, on_delete=models.CASCADE, related_name="observaciones")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+", editable=False)
    fecha_hora = models.DateTimeField(_("fecha y hora"), default=timezone.now)
    categoria = models.CharField(_("categoría"), max_length=15, choices=CATEGORIAS, default="comportamiento")
    texto = models.TextField(_("observación"))
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+", verbose_name=_("anotada por"))
    creado = models.DateTimeField(auto_now_add=True)
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("observación")
        verbose_name_plural = _("observaciones")
        ordering = ["-fecha_hora"]
        indexes = [models.Index(fields=["individuo", "-fecha_hora"])]

    def save(self, *args, **kwargs):
        self.empresa_id = self.individuo.empresa_id
        super().save(*args, **kwargs)


def ruta_foto_registro(instancia, nombre):
    extension = Path(nombre).suffix.lower()[:5] or ".jpg"
    return f"empresas/{instancia.empresa_id}/registros/{uuid.uuid4().hex}{extension}"


class FotoRegistro(models.Model):
    """Foto de una lesión, de un seguimiento de lesión o de una observación. Las entrega
    Django tras comprobar el ámbito y el permiso del módulo al que pertenece."""

    individuo = models.ForeignKey(Individuo, on_delete=models.CASCADE, related_name="fotos_registros")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+", editable=False)
    lesion = models.ForeignKey("salud.Lesion", on_delete=models.CASCADE, null=True, blank=True, related_name="fotos")
    seguimiento = models.ForeignKey("salud.SeguimientoLesion", on_delete=models.CASCADE, null=True, blank=True,
                                    related_name="fotos")
    observacion = models.ForeignKey(Observacion, on_delete=models.CASCADE, null=True, blank=True,
                                    related_name="fotos")
    imagen = models.ImageField(_("foto"), upload_to=ruta_foto_registro)
    fecha_hora = models.DateTimeField(_("fecha y hora"), default=timezone.now)
    nota = models.CharField(_("nota"), max_length=200, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("foto")
        verbose_name_plural = _("fotos")
        ordering = ["fecha_hora"]
        constraints = [models.CheckConstraint(
            condition=(models.Q(lesion__isnull=False) | models.Q(seguimiento__isnull=False)
                       | models.Q(observacion__isnull=False)),
            name="foto_con_destino")]

    @property
    def modulo(self):
        """Permiso que hace falta para verla: salud para lesiones, observaciones para el resto."""
        return "observaciones" if self.observacion_id else "fichas_medicas"

    def save(self, *args, **kwargs):
        self.empresa_id = self.individuo.empresa_id
        super().save(*args, **kwargs)
