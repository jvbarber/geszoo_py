"""Enriquecimiento ambiental: catálogo de actividades por división/equipo, planes y su
calendario (generado automáticamente repartiendo las actividades de forma uniforme)."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from core.models import AsignadoOrganizacion, ModeloVersionado

TIPOS = [("motriz", _("Motriz")), ("sensorial", _("Sensorial")), ("alimentacion", _("Alimentación")),
         ("estructural", _("Estructural")), ("cognitivo", _("Cognitivo"))]


class ActividadEnriquecimiento(AsignadoOrganizacion, ModeloVersionado):
    nombre = models.CharField(_("nombre"), max_length=150)
    tipo = models.CharField(_("tipo"), max_length=15, choices=TIPOS)
    descripcion = models.TextField(_("descripción"), blank=True)
    materiales = models.CharField(_("materiales"), max_length=250, blank=True)
    duracion_min = models.PositiveSmallIntegerField(_("duración (min)"), null=True, blank=True)
    activa = models.BooleanField(_("activa"), default=True)

    class Meta:
        verbose_name = _("actividad de enriquecimiento")
        verbose_name_plural = _("actividades de enriquecimiento")
        ordering = ["tipo", "nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.get_tipo_display()})"


class PlanEnriquecimiento(AsignadoOrganizacion, ModeloVersionado):
    PROPORCIONAL, EQUITATIVO, PERSONALIZADO = "proporcional", "equitativo", "personalizado"
    MODOS = [
        (PROPORCIONAL, _("Proporcional: cada tipo según cuántas actividades tiene")),
        (EQUITATIVO, _("Equitativo: todos los tipos se repiten lo mismo")),
        (PERSONALIZADO, _("Personalizado: porcentaje por tipo")),
    ]
    nombre = models.CharField(_("nombre"), max_length=150)
    fecha_inicio = models.DateField(_("desde"))
    fecha_fin = models.DateField(_("hasta"))
    modo = models.CharField(_("reparto"), max_length=15, choices=MODOS, default=EQUITATIVO)
    por_dia = models.PositiveSmallIntegerField(_("actividades por día"), default=1)
    pesos = models.JSONField(_("porcentajes por tipo"), default=dict, blank=True,
                             help_text=_("Solo para el reparto personalizado, p. ej. {\"motriz\": 30}."))
    actividades = models.ManyToManyField(ActividadEnriquecimiento, related_name="planes",
                                         verbose_name=_("actividades"))
    individuos = models.ManyToManyField("individuos.Individuo", blank=True, related_name="planes_enriquecimiento",
                                        verbose_name=_("individuos"))
    notas = models.TextField(_("notas"), blank=True)

    class Meta:
        verbose_name = _("plan de enriquecimiento")
        verbose_name_plural = _("planes de enriquecimiento")
        ordering = ["-fecha_inicio"]

    def __str__(self):
        return self.nombre

    def get_absolute_url(self):
        return reverse("enriquecimiento:plan", args=[self.pk])

    def clean(self):
        super().clean()
        if self.fecha_inicio and self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ValidationError({"fecha_fin": _("La fecha final es anterior a la inicial.")})
        if self.fecha_inicio and self.fecha_fin and (self.fecha_fin - self.fecha_inicio).days > 731:
            raise ValidationError({"fecha_fin": _("Un plan puede durar como máximo dos años.")})


class SesionEnriquecimiento(models.Model):
    """Una actividad del calendario de un plan y su realización."""

    plan = models.ForeignKey(PlanEnriquecimiento, on_delete=models.CASCADE, related_name="sesiones")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+", editable=False)
    fecha = models.DateField(_("fecha"))
    orden = models.PositiveSmallIntegerField(default=1)
    actividad = models.ForeignKey(ActividadEnriquecimiento, on_delete=models.PROTECT, related_name="sesiones")
    realizada = models.BooleanField(_("realizada"), null=True, blank=True)
    valoracion = models.PositiveSmallIntegerField(_("respuesta (1-5)"), null=True, blank=True)
    notas = models.CharField(_("notas"), max_length=250, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("sesión de enriquecimiento")
        verbose_name_plural = _("calendario de enriquecimiento")
        ordering = ["fecha", "orden"]
        constraints = [models.UniqueConstraint(fields=["plan", "fecha", "orden"], name="sesion_enr_unica")]

    def save(self, *args, **kwargs):
        self.empresa_id = self.plan.empresa_id
        super().save(*args, **kwargs)
