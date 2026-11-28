"""Alimentos, dietas pautadas (versionadas, con varias tomas) y diario de alimentación."""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from core.catalogos import Catalogo
from core.models import ModeloVersionado

UNIDADES = [("g", "g"), ("kg", "kg")]


class GrupoAlimento(Catalogo):
    class Meta(Catalogo.Meta):
        verbose_name = _("grupo de alimentos")
        verbose_name_plural = _("grupos de alimentos")


class Alimento(Catalogo):
    CONSERVACION = [("congelado", _("Congelado")), ("refrigerado", _("Refrigerado")), ("ambiente", _("Ambiente"))]
    grupo = models.ForeignKey(GrupoAlimento, on_delete=models.PROTECT, related_name="alimentos",
                              verbose_name=_("grupo"))
    kcal_kg = models.DecimalField(_("kcal por kg"), max_digits=8, decimal_places=1)
    conservacion = models.CharField(_("conservación"), max_length=12, choices=CONSERVACION, default="congelado")

    class Meta(Catalogo.Meta):
        verbose_name = _("alimento")
        verbose_name_plural = _("alimentos")

    def kcal(self, gramos):
        return (Decimal(gramos) * self.kcal_kg / 1000).quantize(Decimal("0.1")) if gramos is not None else None


class Dieta(ModeloVersionado):
    """Dieta pautada a un individuo. Al pautar una nueva, la anterior se cierra (fecha_fin),
    así queda el histórico completo de dietas."""

    individuo = models.ForeignKey("individuos.Individuo", on_delete=models.CASCADE, related_name="dietas")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+", editable=False)
    fecha_inicio = models.DateField(_("desde"))
    fecha_fin = models.DateField(_("hasta"), null=True, blank=True)
    motivo = models.CharField(_("motivo del cambio"), max_length=200, blank=True)
    notas = models.TextField(_("notas"), blank=True)

    class Meta:
        verbose_name = _("dieta")
        verbose_name_plural = _("dietas")
        ordering = ["-fecha_inicio"]
        indexes = [models.Index(fields=["individuo", "-fecha_inicio"])]

    def __str__(self):
        return f"{self.individuo.nombre} · {self.fecha_inicio:%d/%m/%Y}"

    def antes_de_validar(self):
        self.empresa_id = self.individuo.empresa_id

    def clean(self):
        if self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ValidationError({"fecha_fin": _("La fecha final es anterior a la inicial.")})

    def save(self, *args, **kwargs):
        self.empresa_id = self.individuo.empresa_id
        super().save(*args, **kwargs)

    @classmethod
    def vigente(cls, individuo, fecha):
        return (cls.objects.filter(individuo=individuo, fecha_inicio__lte=fecha)
                .filter(models.Q(fecha_fin__isnull=True) | models.Q(fecha_fin__gte=fecha))
                .order_by("-fecha_inicio").first())

    def lineas(self):
        return LineaDieta.objects.filter(toma__dieta=self).select_related("alimento", "toma")

    @property
    def total_gramos(self):
        return sum((l.gramos for l in self.lineas()), Decimal(0))

    @property
    def total_kcal(self):
        return sum((l.kcal for l in self.lineas()), Decimal(0))


class TomaDieta(models.Model):
    dieta = models.ForeignKey(Dieta, on_delete=models.CASCADE, related_name="tomas")
    orden = models.PositiveSmallIntegerField(_("orden"), default=1)
    nombre = models.CharField(_("toma"), max_length=40)
    hora = models.TimeField(_("hora"), null=True, blank=True)

    class Meta:
        verbose_name = _("toma")
        verbose_name_plural = _("tomas")
        ordering = ["orden"]

    def __str__(self):
        return self.nombre


class LineaDieta(models.Model):
    toma = models.ForeignKey(TomaDieta, on_delete=models.CASCADE, related_name="lineas")
    alimento = models.ForeignKey(Alimento, on_delete=models.PROTECT, verbose_name=_("alimento"))
    cantidad = models.DecimalField(_("cantidad"), max_digits=9, decimal_places=3)
    unidad = models.CharField(_("unidad"), max_length=2, choices=UNIDADES, default="g")

    class Meta:
        verbose_name = _("alimento de la toma")
        verbose_name_plural = _("alimentos de la toma")

    @property
    def gramos(self):
        return self.cantidad * 1000 if self.unidad == "kg" else self.cantidad

    @property
    def kcal(self):
        return self.alimento.kcal(self.gramos)


class RegistroAlimentacion(models.Model):
    """Diario de alimentación: lo pautado (copiado de la dieta al generar la hoja diaria)
    y lo que realmente ha consumido el individuo."""

    individuo = models.ForeignKey("individuos.Individuo", on_delete=models.CASCADE, related_name="alimentacion")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+", editable=False)
    fecha = models.DateField(_("fecha"))
    toma = models.CharField(_("toma"), max_length=40)
    orden_toma = models.PositiveSmallIntegerField(default=1)
    hora = models.TimeField(_("hora"), null=True, blank=True)
    alimento = models.ForeignKey(Alimento, on_delete=models.PROTECT, verbose_name=_("alimento"))
    pautado_g = models.DecimalField(_("pautado (g)"), max_digits=9, decimal_places=1, default=0)
    consumido_g = models.DecimalField(_("consumido (g)"), max_digits=9, decimal_places=1, null=True, blank=True)
    kcal = models.DecimalField(_("kcal consumidas"), max_digits=9, decimal_places=1, null=True, blank=True)
    observaciones = models.CharField(_("observaciones"), max_length=250, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("registro de alimentación")
        verbose_name_plural = _("diario de alimentación")
        ordering = ["fecha", "orden_toma", "alimento__nombre"]
        constraints = [models.UniqueConstraint(fields=["individuo", "fecha", "toma", "alimento"],
                                               name="registro_alimentacion_unico")]
        indexes = [models.Index(fields=["individuo", "fecha"]), models.Index(fields=["empresa", "fecha"])]

    def save(self, *args, **kwargs):
        self.empresa_id = self.individuo.empresa_id
        self.kcal = self.alimento.kcal(self.consumido_g) if self.consumido_g is not None else None
        super().save(*args, **kwargs)
