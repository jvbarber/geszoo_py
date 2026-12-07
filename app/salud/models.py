"""Salud: ficha médica, revisiones/pruebas/controles, lesiones, peso y umbrales, y pautas
de medicación y suplementación (con histórico de cambios y registro de administración)."""
import datetime as dt

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.catalogos import Catalogo
from core.models import ModeloVersionado


class DeIndividuo(models.Model):
    """Registro que cuelga de un individuo; copia su empresa para filtrar rápido."""

    individuo = models.ForeignKey("individuos.Individuo", on_delete=models.CASCADE, related_name="+")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+", editable=False)

    class Meta:
        abstract = True

    def antes_de_validar(self):
        self.empresa_id = self.individuo.empresa_id

    def save(self, *args, **kwargs):
        self.empresa_id = self.individuo.empresa_id
        super().save(*args, **kwargs)


class FichaMedica(DeIndividuo, ModeloVersionado):
    individuo = models.OneToOneField("individuos.Individuo", on_delete=models.CASCADE, related_name="ficha_medica")
    alergias = models.TextField(_("alergias e intolerancias"), blank=True)
    enfermedades_cronicas = models.TextField(_("enfermedades crónicas"), blank=True)
    antecedentes = models.TextField(_("antecedentes"), blank=True)
    vacunacion = models.TextField(_("plan de vacunación y desparasitación"), blank=True)
    veterinario = models.CharField(_("veterinario responsable"), max_length=120, blank=True)
    notas = models.TextField(_("notas"), blank=True)

    class Meta:
        verbose_name = _("ficha médica")
        verbose_name_plural = _("fichas médicas")


class RegistroSalud(DeIndividuo):
    TIPOS = [("revision", _("Revisión veterinaria")), ("prueba", _("Prueba diagnóstica")),
             ("control", _("Control")), ("vacunacion", _("Vacunación")),
             ("desparasitacion", _("Desparasitación")), ("cirugia", _("Cirugía")), ("otro", _("Otro"))]
    individuo = models.ForeignKey("individuos.Individuo", on_delete=models.CASCADE, related_name="registros_salud")
    fecha = models.DateField(_("fecha"), default=timezone.localdate)
    tipo = models.CharField(_("tipo"), max_length=16, choices=TIPOS)
    titulo = models.CharField(_("título"), max_length=150)
    descripcion = models.TextField(_("descripción"), blank=True)
    resultado = models.TextField(_("resultado"), blank=True)
    veterinario = models.CharField(_("veterinario"), max_length=120, blank=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("registro de salud")
        verbose_name_plural = _("registros de salud")
        ordering = ["-fecha"]


class Lesion(DeIndividuo):
    GRAVEDAD = [("leve", _("Leve")), ("moderada", _("Moderada")), ("grave", _("Grave"))]
    individuo = models.ForeignKey("individuos.Individuo", on_delete=models.CASCADE, related_name="lesiones")
    fecha_inicio = models.DateField(_("fecha"), default=timezone.localdate)
    fecha_fin = models.DateField(_("fecha de alta"), null=True, blank=True)
    zona = models.CharField(_("zona"), max_length=100)
    descripcion = models.TextField(_("descripción"))
    gravedad = models.CharField(_("gravedad"), max_length=10, choices=GRAVEDAD, default="leve")
    causa = models.CharField(_("causa"), max_length=150, blank=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("lesión")
        verbose_name_plural = _("lesiones")
        ordering = ["-fecha_inicio"]

    @property
    def abierta(self):
        return self.fecha_fin is None


class SeguimientoLesion(models.Model):
    lesion = models.ForeignKey(Lesion, on_delete=models.CASCADE, related_name="seguimientos")
    fecha = models.DateField(_("fecha"), default=timezone.localdate)
    evolucion = models.TextField(_("evolución"))
    tratamiento = models.CharField(_("tratamiento"), max_length=200, blank=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["fecha"]


class Peso(DeIndividuo):
    individuo = models.ForeignKey("individuos.Individuo", on_delete=models.CASCADE, related_name="pesos")
    fecha = models.DateField(_("fecha"), default=timezone.localdate)
    peso_kg = models.DecimalField(_("peso (kg)"), max_digits=9, decimal_places=3)
    notas = models.CharField(_("notas"), max_length=200, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("peso")
        verbose_name_plural = _("pesos")
        ordering = ["-fecha"]
        constraints = [models.UniqueConstraint(fields=["individuo", "fecha"], name="peso_unico_dia")]

    def fuera_de_umbral(self):
        umbral = (UmbralPeso.objects.filter(individuo_id=self.individuo_id, desde__lte=self.fecha)
                  .order_by("-desde").first())
        if umbral is None:
            return None
        if self.peso_kg < umbral.minimo_kg:
            return "bajo"
        if self.peso_kg > umbral.maximo_kg:
            return "alto"
        return None


class UmbralPeso(DeIndividuo):
    individuo = models.ForeignKey("individuos.Individuo", on_delete=models.CASCADE, related_name="umbrales_peso")
    desde = models.DateField(_("desde"), default=timezone.localdate)
    minimo_kg = models.DecimalField(_("mínimo (kg)"), max_digits=9, decimal_places=3)
    maximo_kg = models.DecimalField(_("máximo (kg)"), max_digits=9, decimal_places=3)

    class Meta:
        verbose_name = _("umbral de peso")
        verbose_name_plural = _("umbrales de peso")
        ordering = ["-desde"]

    def clean(self):
        if self.minimo_kg is not None and self.maximo_kg is not None and self.minimo_kg >= self.maximo_kg:
            raise ValidationError(_("El mínimo debe ser menor que el máximo."))


class Producto(Catalogo):
    MEDICAMENTO, SUPLEMENTO = "medicamento", "suplemento"
    TIPOS = [(MEDICAMENTO, _("Medicamento")), (SUPLEMENTO, _("Suplemento"))]
    tipo = models.CharField(_("tipo"), max_length=12, choices=TIPOS)
    principio_activo = models.CharField(_("principio activo"), max_length=150, blank=True)
    presentacion = models.CharField(_("presentación"), max_length=150, blank=True)

    class Meta(Catalogo.Meta):
        verbose_name = _("medicamento o suplemento")
        verbose_name_plural = _("medicamentos y suplementos")


class Pauta(DeIndividuo, ModeloVersionado):
    """Medicación o suplementación pautada. Se puede prolongar, acortar, modificar o
    cancelar; cada cambio queda en CambioPauta. Mientras está vigente aparece en la hoja
    diaria (con la toma de la dieta indicada) para registrar su administración."""

    MEDICACION, SUPLEMENTACION = "medicacion", "suplementacion"
    TIPOS = [(MEDICACION, _("Medicación")), (SUPLEMENTACION, _("Suplementación"))]
    VIAS = [("oral", _("Oral")), ("en_alimento", _("En el alimento")), ("im", _("Intramuscular")),
            ("iv", _("Intravenosa")), ("sc", _("Subcutánea")), ("topica", _("Tópica")),
            ("oftalmica", _("Oftálmica")), ("otica", _("Ótica")), ("inhalada", _("Inhalada")),
            ("rectal", _("Rectal"))]
    FORMAS = [("comprimido", _("Comprimido / pastilla")), ("capsula", _("Cápsula")), ("jarabe", _("Jarabe")),
              ("suspension", _("Suspensión")), ("inyectable", _("Inyectable")), ("pomada", _("Pomada / crema")),
              ("gotas", _("Gotas")), ("polvo", _("Polvo")), ("pasta", _("Pasta"))]
    ESTADOS = [("activa", _("Activa")), ("finalizada", _("Finalizada")), ("cancelada", _("Cancelada"))]

    individuo = models.ForeignKey("individuos.Individuo", on_delete=models.CASCADE, related_name="pautas")
    tipo = models.CharField(_("tipo"), max_length=15, choices=TIPOS)
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT, verbose_name=_("producto"))
    via = models.CharField(_("vía"), max_length=12, choices=VIAS, default="oral")
    forma = models.CharField(_("forma"), max_length=12, choices=FORMAS, default="comprimido")
    dosis = models.DecimalField(_("dosis"), max_digits=9, decimal_places=3)
    unidad = models.CharField(_("unidad de dosis"), max_length=20, default="comprimido")
    veces_dia = models.PositiveSmallIntegerField(_("veces al día"), default=1)
    cada_dias = models.PositiveSmallIntegerField(_("cada cuántos días"), default=1)
    toma = models.CharField(_("con la toma"), max_length=40, blank=True,
                            help_text=_("Toma de la dieta con la que se administra (p. ej. Mañana)."))
    fecha_inicio = models.DateField(_("inicio"), default=timezone.localdate)
    fecha_fin = models.DateField(_("fin"), null=True, blank=True, help_text=_("Vacío: sin fecha de fin."))
    estado = models.CharField(_("estado"), max_length=10, choices=ESTADOS, default="activa")
    motivo = models.CharField(_("motivo"), max_length=200, blank=True)
    prescrito_por = models.CharField(_("prescrito por"), max_length=120, blank=True)
    notas = models.TextField(_("notas"), blank=True)

    class Meta:
        verbose_name = _("pauta")
        verbose_name_plural = _("pautas")
        ordering = ["-fecha_inicio"]

    def __str__(self):
        return f"{self.producto} · {self.pauta_texto}"

    def clean(self):
        if self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ValidationError({"fecha_fin": _("La fecha de fin es anterior al inicio.")})
        if self.producto_id and self.producto.tipo != (
                Producto.MEDICAMENTO if self.tipo == self.MEDICACION else Producto.SUPLEMENTO):
            raise ValidationError({"producto": _("El producto no corresponde al tipo de pauta.")})

    @property
    def pauta_texto(self):
        frecuencia = _("%(n)s/día") % {"n": self.veces_dia}
        if self.cada_dias > 1:
            frecuencia = _("%(n)s cada %(d)s días") % {"n": self.veces_dia, "d": self.cada_dias}
        return f"{self.dosis.normalize()} {self.unidad} · {self.get_via_display()} · {frecuencia}"

    @property
    def duracion_dias(self):
        return (self.fecha_fin - self.fecha_inicio).days + 1 if self.fecha_fin else None

    def toca(self, fecha):
        """¿Hay que administrarla ese día?"""
        if self.estado != "activa" or fecha < self.fecha_inicio or (self.fecha_fin and fecha > self.fecha_fin):
            return False
        return (fecha - self.fecha_inicio).days % max(self.cada_dias, 1) == 0

    # --- cambios con histórico -----------------------------------------------
    def _registrar(self, accion, usuario, **detalle):
        CambioPauta.objects.create(pauta=self, accion=accion, detalle=detalle, usuario=usuario)

    def prolongar(self, nueva_fecha_fin, usuario=None, motivo=""):
        anterior = self.fecha_fin
        self.fecha_fin = nueva_fecha_fin
        self.estado = "activa"
        self.guardar_versionado(self.version, usuario=usuario)
        self._registrar("prolongar", usuario, desde=str(anterior), hasta=str(nueva_fecha_fin), motivo=motivo)

    def cancelar(self, usuario=None, motivo="", fecha=None):
        fecha = fecha or timezone.localdate()
        self.estado = "cancelada"
        self.fecha_fin = max(min(self.fecha_fin or fecha, fecha), self.fecha_inicio)
        self.guardar_versionado(self.version, usuario=usuario)
        self._registrar("cancelar", usuario, fecha=str(fecha), motivo=motivo)


class CambioPauta(models.Model):
    """Histórico de cambios de una pauta (solo inserción)."""

    pauta = models.ForeignKey(Pauta, on_delete=models.CASCADE, related_name="cambios")
    accion = models.CharField(max_length=20)
    detalle = models.JSONField(default=dict)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("El histórico de pautas no se puede modificar.")
        super().save(*args, **kwargs)


class AdministracionPauta(models.Model):
    """Una administración prevista (aparece en la hoja diaria) y si se ha dado."""

    pauta = models.ForeignKey(Pauta, on_delete=models.CASCADE, related_name="administraciones")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+", editable=False)
    fecha = models.DateField()
    numero = models.PositiveSmallIntegerField(default=1, help_text="1..veces_dia")
    toma = models.CharField(max_length=40, blank=True)
    administrada = models.BooleanField(null=True, blank=True)
    hora_real = models.TimeField(null=True, blank=True)
    notas = models.CharField(max_length=200, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["fecha", "numero"]
        constraints = [models.UniqueConstraint(fields=["pauta", "fecha", "numero"], name="administracion_unica")]
        indexes = [models.Index(fields=["empresa", "fecha"])]

    def save(self, *args, **kwargs):
        self.empresa_id = self.pauta.empresa_id
        super().save(*args, **kwargs)


def dias_entre(inicio: dt.date, fin: dt.date):
    for i in range((fin - inicio).days + 1):
        yield inicio + dt.timedelta(days=i)
