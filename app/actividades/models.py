"""Diario de actividades y de entrenamientos: sesiones de un equipo con uno o varios
individuos. En los entrenamientos se evalúa cada conducta trabajada."""
from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.catalogos import Catalogo
from core.models import AsignadoOrganizacion


class TipoActividad(Catalogo):
    ACTIVIDAD, ENTRENAMIENTO = "actividad", "entrenamiento"
    CATEGORIAS = [(ACTIVIDAD, _("Actividad")), (ENTRENAMIENTO, _("Entrenamiento"))]
    categoria = models.CharField(_("categoría"), max_length=15, choices=CATEGORIAS, default=ACTIVIDAD)

    class Meta(Catalogo.Meta):
        verbose_name = _("tipo de actividad")
        verbose_name_plural = _("tipos de actividad")


class Conducta(Catalogo):
    descripcion = models.CharField(_("descripción"), max_length=250, blank=True)

    class Meta(Catalogo.Meta):
        verbose_name = _("conducta")
        verbose_name_plural = _("conductas")


class Sesion(AsignadoOrganizacion):
    tipo = models.ForeignKey(TipoActividad, on_delete=models.PROTECT, verbose_name=_("tipo"))
    fecha = models.DateField(_("fecha"), default=timezone.localdate)
    hora = models.TimeField(_("hora"), null=True, blank=True)
    duracion_min = models.PositiveSmallIntegerField(_("duración (min)"), null=True, blank=True)
    responsable = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+", verbose_name=_("responsable"))
    descripcion = models.TextField(_("descripción"), blank=True)
    individuos = models.ManyToManyField("individuos.Individuo", through="Participacion", related_name="sesiones")
    creado = models.DateTimeField(auto_now_add=True)
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("sesión")
        verbose_name_plural = _("sesiones")
        ordering = ["-fecha", "-hora"]
        indexes = [models.Index(fields=["equipo", "-fecha"])]

    def __str__(self):
        return f"{self.tipo} · {self.fecha:%d/%m/%Y}"

    @property
    def es_entrenamiento(self):
        return self.tipo.categoria == TipoActividad.ENTRENAMIENTO


class Participacion(models.Model):
    sesion = models.ForeignKey(Sesion, on_delete=models.CASCADE, related_name="participaciones")
    individuo = models.ForeignKey("individuos.Individuo", on_delete=models.CASCADE, related_name="participaciones")
    valoracion = models.PositiveSmallIntegerField(_("valoración (1-5)"), null=True, blank=True)
    notas = models.CharField(_("notas"), max_length=250, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["sesion", "individuo"], name="participacion_unica")]


class EvaluacionConducta(models.Model):
    NIVELES = [(1, _("1 · No responde")), (2, _("2 · Inicio")), (3, _("3 · En progreso")),
               (4, _("4 · Casi consolidada")), (5, _("5 · Consolidada"))]
    participacion = models.ForeignKey(Participacion, on_delete=models.CASCADE, related_name="evaluaciones")
    conducta = models.ForeignKey(Conducta, on_delete=models.PROTECT, verbose_name=_("conducta"))
    nivel = models.PositiveSmallIntegerField(_("nivel"), choices=NIVELES)
    notas = models.CharField(_("notas"), max_length=200, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["participacion", "conducta"], name="evaluacion_unica")]
