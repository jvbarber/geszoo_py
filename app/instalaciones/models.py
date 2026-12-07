"""Instalaciones: de animales, de preparación de alimentos y de almacenamiento.

Cada instalación tiene configurados los parámetros que se controlan en ella (temperatura,
humedad, tiempo, agua, cloro, cloro libre, cloro residual, salinidad, limpieza...) con
sus rangos; cada control guarda un valor por parámetro y marca los que salen de rango.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.catalogos import Catalogo
from core.models import AsignadoOrganizacion, ModeloVersionado


class Instalacion(AsignadoOrganizacion, ModeloVersionado):
    ANIMALES, PREPARACION, ALMACENAMIENTO = "animales", "preparacion", "almacenamiento"
    TIPOS = [(ANIMALES, _("Instalación de animales")), (PREPARACION, _("Preparación de alimentos")),
             (ALMACENAMIENTO, _("Almacenamiento"))]
    SUBTIPOS = [
        ("recinto", _("Recinto")), ("piscina", _("Piscina / instalación acuática")), ("terrario", _("Terrario")),
        ("aviario", _("Aviario")), ("cocina", _("Cocina")), ("camara_frio", _("Cámara frigorífica")),
        ("congelador", _("Congelador")), ("nevera", _("Nevera")), ("almacen_seco", _("Almacén seco")),
        ("otro", _("Otro")),
    ]
    nombre = models.CharField(_("nombre"), max_length=120)
    codigo = models.CharField(_("código"), max_length=30, blank=True)
    tipo = models.CharField(_("tipo"), max_length=15, choices=TIPOS)
    subtipo = models.CharField(_("subtipo"), max_length=15, choices=SUBTIPOS, default="otro")
    superior = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="interiores",
                                 verbose_name=_("dentro de"),
                                 help_text=_("Por ejemplo, la nevera de una cocina."))
    acuatica = models.BooleanField(_("tiene agua (piscina, estanque...)"), default=False)
    capacidad_kg = models.DecimalField(_("capacidad (kg)"), max_digits=10, decimal_places=1, null=True, blank=True)
    descripcion = models.TextField(_("descripción"), blank=True)
    activo = models.BooleanField(_("activa"), default=True)

    class Meta:
        verbose_name = _("instalación")
        verbose_name_plural = _("instalaciones")
        ordering = ["tipo", "nombre"]

    def __str__(self):
        return self.nombre

    def get_absolute_url(self):
        return reverse("instalaciones:ficha", args=[self.pk])

    @property
    def es_almacen(self):
        return self.tipo == self.ALMACENAMIENTO


class Parametro(Catalogo):
    NUMERO, SI_NO, OPCION, TEXTO = "numero", "si_no", "opcion", "texto"
    TIPOS = [(NUMERO, _("Número")), (SI_NO, _("Sí / No")), (OPCION, _("Opción")), (TEXTO, _("Texto"))]
    codigo = models.SlugField(_("código"), max_length=40)
    unidad = models.CharField(_("unidad"), max_length=20, blank=True)
    tipo = models.CharField(_("tipo"), max_length=8, choices=TIPOS, default=NUMERO)
    opciones = models.CharField(_("opciones"), max_length=250, blank=True, help_text=_("Separadas por comas."))
    orden = models.PositiveSmallIntegerField(_("orden"), default=0)

    class Meta(Catalogo.Meta):
        verbose_name = _("parámetro de control")
        verbose_name_plural = _("parámetros de control")
        ordering = ["orden", "nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.unidad})" if self.unidad else self.nombre

    def lista_opciones(self):
        return [o.strip() for o in self.opciones.split(",") if o.strip()]


class ParametroInstalacion(models.Model):
    """Qué se controla en cada instalación y en qué rango es correcto."""

    instalacion = models.ForeignKey(Instalacion, on_delete=models.CASCADE, related_name="parametros")
    parametro = models.ForeignKey(Parametro, on_delete=models.PROTECT, verbose_name=_("parámetro"))
    minimo = models.DecimalField(_("mínimo"), max_digits=10, decimal_places=3, null=True, blank=True)
    maximo = models.DecimalField(_("máximo"), max_digits=10, decimal_places=3, null=True, blank=True)
    obligatorio = models.BooleanField(_("obligatorio"), default=True)

    class Meta:
        verbose_name = _("parámetro de la instalación")
        verbose_name_plural = _("parámetros de la instalación")
        ordering = ["parametro__orden"]
        constraints = [models.UniqueConstraint(fields=["instalacion", "parametro"], name="parametro_instalacion_unico")]

    def fuera_de_rango(self, valor):
        if valor is None:
            return False
        return (self.minimo is not None and valor < self.minimo) or (self.maximo is not None and valor > self.maximo)


class Control(models.Model):
    instalacion = models.ForeignKey(Instalacion, on_delete=models.CASCADE, related_name="controles")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+", editable=False)
    fecha_hora = models.DateTimeField(_("fecha y hora"), default=timezone.now)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+", verbose_name=_("realizado por"))
    notas = models.TextField(_("notas"), blank=True)
    incidencias = models.PositiveSmallIntegerField(_("valores fuera de rango"), default=0, editable=False)
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("control")
        verbose_name_plural = _("controles")
        ordering = ["-fecha_hora"]
        indexes = [models.Index(fields=["instalacion", "-fecha_hora"])]

    def save(self, *args, **kwargs):
        self.empresa_id = self.instalacion.empresa_id
        super().save(*args, **kwargs)


class ValorControl(models.Model):
    control = models.ForeignKey(Control, on_delete=models.CASCADE, related_name="valores")
    parametro = models.ForeignKey(Parametro, on_delete=models.PROTECT)
    valor_numero = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    valor_texto = models.CharField(max_length=250, blank=True)
    valor_si_no = models.BooleanField(null=True, blank=True)
    fuera_de_rango = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["control", "parametro"], name="valor_control_unico")]

    @property
    def valor(self):
        if self.parametro.tipo == Parametro.NUMERO:
            return self.valor_numero
        if self.parametro.tipo == Parametro.SI_NO:
            return self.valor_si_no
        return self.valor_texto

    def clean(self):
        if self.parametro.tipo == Parametro.OPCION and self.valor_texto not in self.parametro.lista_opciones():
            raise ValidationError(_("Opción no válida."))
