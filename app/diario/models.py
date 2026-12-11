"""
Diario de entrenos y actividades (equivalente a anm_est_diario / anm_ent_* del PHP).

Cada individuo tiene, cada día, una o varias SESIONES numeradas. Toda sesión registra la
hora de inicio, la duración, un comentario con formato y los entrenadores (personal de
su equipo, entre un mínimo y un máximo). Además se valoran con un número los
COMPORTAMIENTOS configurados, agrupados en seis BLOQUES fijos.

Qué se pide en cada individuo lo decide la CONFIGURACIÓN, heredable:
departamento → equipo → individuo. Cada nivel puede cambiar los límites de entrenadores
y los campos opcionales, y añadir o quitar comportamientos respecto al nivel superior.
"""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.catalogos import Catalogo
from core.models import AsignadoOrganizacion, ModeloVersionado

# código, nombre, color, icono (Tabler Icons)
BLOQUES = [
    ("global", _("Global"), "#206bc4", "ti-world"),
    ("control", _("Control"), "#f59f00", "ti-hand-stop"),
    ("social", _("Social"), "#ae3ec9", "ti-users-group"),
    ("individual", _("Individual"), "#0ca678", "ti-user"),
    ("salud", _("Salud"), "#d63939", "ti-heartbeat"),
    ("alimentacion", _("Alimentación"), "#f76707", "ti-tools-kitchen-2"),
]
BLOQUE_CHOICES = [(c, n) for c, n, _c, _i in BLOQUES]
BLOQUE_INFO = {c: {"codigo": c, "nombre": n, "color": col, "icono": i} for c, n, col, i in BLOQUES}

MIN_ENTRENADORES, MAX_ENTRENADORES = 1, 3   # por defecto si nadie lo configura


# Las valoraciones son puntuaciones: enteras o, como mucho, con un decimal.
DECIMALES = [(0, _("Sin decimales")), (1, _("Un decimal"))]


def redondear(valor, decimales=0):
    from decimal import ROUND_HALF_UP

    if valor is None:
        return None
    return Decimal(str(valor)).quantize(Decimal(1).scaleb(-int(decimales or 0)), rounding=ROUND_HALF_UP)


def cabe_en_decimales(valor, decimales):
    return Decimal(str(valor)) == redondear(valor, decimales)


def formatear_valor(valor, decimales=0):
    from django.utils import formats

    if valor is None:
        return ""
    return formats.number_format(redondear(valor, decimales), decimal_pos=int(decimales or 0))


def numero(valor):
    """Decimal sin ceros sobrantes ni notación científica: 100.00 -> «100», 2.50 -> «2.5»."""
    return format(Decimal(valor).normalize(), "f")


class Comportamiento(Catalogo):
    bloque = models.CharField(_("bloque"), max_length=15, choices=BLOQUE_CHOICES)
    descripcion = models.CharField(_("descripción"), max_length=250, blank=True)
    minimo = models.DecimalField(_("valor mínimo"), max_digits=9, decimal_places=2, null=True, blank=True)
    maximo = models.DecimalField(_("valor máximo"), max_digits=9, decimal_places=2, null=True, blank=True)
    paso = models.DecimalField(_("incremento"), max_digits=6, decimal_places=2, default=Decimal(1))
    unidad = models.CharField(_("unidad"), max_length=20, blank=True, help_text=_("Por ejemplo: veces, %, puntos."))
    decimales = models.PositiveSmallIntegerField(
        _("decimales del resultado"), choices=DECIMALES, default=0,
        help_text=_("Las valoraciones se anotan y se muestran sin decimales o, como mucho, con uno."))
    orden = models.PositiveSmallIntegerField(_("orden"), default=0)

    class Meta(Catalogo.Meta):
        verbose_name = _("comportamiento")
        verbose_name_plural = _("comportamientos")
        ordering = ["bloque", "orden", "nombre"]

    def clean(self):
        if self.minimo is not None and self.maximo is not None and self.minimo >= self.maximo:
            raise ValidationError(_("El mínimo debe ser menor que el máximo."))
        if self.paso is not None and self.paso <= 0:
            raise ValidationError({"paso": _("El incremento debe ser mayor que cero.")})
        if self.decimales not in (0, 1):
            raise ValidationError({"decimales": _("Como mucho, un decimal.")})
        errores = {}
        for campo in ("minimo", "maximo", "paso"):
            valor = getattr(self, campo)
            if valor is not None and not cabe_en_decimales(valor, self.decimales):
                errores[campo] = (_("Sin decimales: usa un número entero.") if self.decimales == 0 else
                                  _("Como mucho, un decimal."))
        if errores:
            raise ValidationError(errores)

    @property
    def paso_efectivo(self):
        """Incremento del campo de valoración (nunca más fino que los decimales permitidos)."""
        minimo = Decimal(1).scaleb(-self.decimales)
        return max(self.paso or Decimal(1), minimo)

    def formatear(self, valor):
        """Valor redondeado a los decimales configurados, como texto («4», «3,5»)."""
        return formatear_valor(valor, self.decimales)

    @property
    def info_bloque(self):
        return BLOQUE_INFO[self.bloque]

    @property
    def rango(self):
        if self.minimo is None and self.maximo is None:
            return ""
        return f"{'' if self.minimo is None else numero(self.minimo)}–{'' if self.maximo is None else numero(self.maximo)}"


class RolEntrenador(Catalogo):
    por_defecto = models.BooleanField(_("por defecto"), default=False)
    orden = models.PositiveSmallIntegerField(_("orden"), default=0)

    class Meta(Catalogo.Meta):
        verbose_name = _("rol de entrenador")
        verbose_name_plural = _("roles de entrenador")
        ordering = ["orden", "nombre"]


class ConfiguracionDiario(ModeloVersionado):
    """Configuración de un nivel. Los campos vacíos (None) heredan del nivel superior."""

    NIVELES = [("departamento", _("Departamento")), ("equipo", _("Equipo")), ("individuo", _("Individuo"))]
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+", editable=False)
    nivel = models.CharField(_("nivel"), max_length=12, choices=NIVELES)
    departamento = models.OneToOneField("organizacion.Departamento", on_delete=models.CASCADE, null=True, blank=True,
                                        related_name="config_diario")
    equipo = models.OneToOneField("organizacion.Equipo", on_delete=models.CASCADE, null=True, blank=True,
                                  related_name="config_diario")
    individuo = models.OneToOneField("individuos.Individuo", on_delete=models.CASCADE, null=True, blank=True,
                                     related_name="config_diario")
    entrenadores_min = models.PositiveSmallIntegerField(_("mínimo de entrenadores"), null=True, blank=True)
    entrenadores_max = models.PositiveSmallIntegerField(_("máximo de entrenadores"), null=True, blank=True)
    duracion_defecto = models.PositiveSmallIntegerField(_("duración por defecto (min)"), null=True, blank=True)
    pedir_tipo_sesion = models.BooleanField(_("pedir tipo de sesión"), null=True, blank=True)
    pedir_interacciones = models.BooleanField(_("pedir nº de interacciones"), null=True, blank=True)

    class Meta:
        verbose_name = _("configuración del diario")
        verbose_name_plural = _("configuraciones del diario")
        constraints = [models.CheckConstraint(
            condition=(models.Q(nivel="departamento", departamento__isnull=False, equipo__isnull=True,
                                individuo__isnull=True)
                       | models.Q(nivel="equipo", equipo__isnull=False, departamento__isnull=True,
                                  individuo__isnull=True)
                       | models.Q(nivel="individuo", individuo__isnull=False, departamento__isnull=True,
                                  equipo__isnull=True)),
            name="config_diario_un_nivel")]

    @property
    def objetivo(self):
        return getattr(self, self.nivel)

    def __str__(self):
        return f"{self.get_nivel_display()}: {self.objetivo}"

    def clean(self):
        if self.entrenadores_min is not None and self.entrenadores_min < 1:
            raise ValidationError({"entrenadores_min": _("Como mínimo tiene que haber un entrenador.")})
        if (self.entrenadores_min is not None and self.entrenadores_max is not None
                and self.entrenadores_max < self.entrenadores_min):
            raise ValidationError({"entrenadores_max": _("El máximo no puede ser menor que el mínimo.")})

    def antes_de_validar(self):
        self.empresa_id = self.objetivo.empresa_id


class ReglaComportamiento(models.Model):
    """En un nivel: incluir (True) o quitar (False) un comportamiento heredado."""

    configuracion = models.ForeignKey(ConfiguracionDiario, on_delete=models.CASCADE, related_name="reglas")
    comportamiento = models.ForeignKey(Comportamiento, on_delete=models.CASCADE, related_name="+")
    incluir = models.BooleanField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["configuracion", "comportamiento"], name="regla_unica")]


class SesionDiario(AsignadoOrganizacion, ModeloVersionado):
    """Una sesión de entreno/actividad de un individuo en un día. Guarda el equipo que
    tenía el individuo en ese momento (para el ámbito y para el histórico)."""

    individuo = models.ForeignKey("individuos.Individuo", on_delete=models.CASCADE, related_name="sesiones_diario")
    fecha = models.DateField(_("fecha"), default=timezone.localdate)
    numero = models.PositiveSmallIntegerField(_("sesión nº"), default=1)
    hora_inicio = models.TimeField(_("hora de inicio"))
    duracion_min = models.PositiveSmallIntegerField(_("duración (min)"))
    tipo_sesion = models.CharField(_("tipo de sesión"), max_length=100, blank=True)
    interacciones = models.PositiveSmallIntegerField(_("nº de interacciones"), null=True, blank=True)
    comentario = models.TextField(_("comentarios"), blank=True)

    class Meta:
        verbose_name = _("sesión del diario")
        verbose_name_plural = _("diario de entrenos y actividades")
        ordering = ["-fecha", "-hora_inicio"]
        constraints = [models.UniqueConstraint(fields=["individuo", "fecha", "numero"], name="sesion_diario_unica")]
        indexes = [models.Index(fields=["equipo", "fecha"]), models.Index(fields=["individuo", "-fecha"])]

    def __str__(self):
        return f"{self.individuo.nombre} · {self.fecha:%d/%m/%Y} · {self.numero}"

    def get_absolute_url(self):
        return reverse("diario:sesion", args=[self.pk])

    def antes_de_validar(self):
        if self.individuo_id and not self.pk:
            self.asignar_nodo(self.individuo.equipo)
        if not self.numero or (not self.pk and SesionDiario.objects.filter(
                individuo_id=self.individuo_id, fecha=self.fecha, numero=self.numero).exists()):
            ultimo = (SesionDiario.objects.filter(individuo_id=self.individuo_id, fecha=self.fecha)
                      .aggregate(m=models.Max("numero"))["m"] or 0)
            self.numero = ultimo + 1

    def clean(self):
        super().clean()
        if self.duracion_min is not None and self.duracion_min > 24 * 60:
            raise ValidationError({"duracion_min": _("La duración no puede pasar de un día.")})


class ParticipanteSesion(models.Model):
    sesion = models.ForeignKey(SesionDiario, on_delete=models.CASCADE, related_name="participantes")
    personal = models.ForeignKey("organizacion.Personal", on_delete=models.PROTECT, related_name="sesiones_diario",
                                 verbose_name=_("entrenador"))
    rol = models.ForeignKey(RolEntrenador, on_delete=models.PROTECT, null=True, blank=True, verbose_name=_("rol"))
    orden = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["orden"]
        constraints = [models.UniqueConstraint(fields=["sesion", "personal"], name="participante_unico")]


class ValorComportamiento(models.Model):
    sesion = models.ForeignKey(SesionDiario, on_delete=models.CASCADE, related_name="valores")
    comportamiento = models.ForeignKey(Comportamiento, on_delete=models.PROTECT, related_name="valores")
    valor = models.DecimalField(_("valor"), max_digits=9, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["sesion", "comportamiento"], name="valor_unico")]
        indexes = [models.Index(fields=["comportamiento", "sesion"])]


class AlimentoSesion(models.Model):
    """Comida dada durante una sesión del diario. Cada línea suma lo dado al registro de
    alimentación del día (la toma pautada o una toma «Entreno» si es un extra), de modo
    que la alimentación del día refleja lo que se da en los entrenos sin salir del diario."""

    sesion = models.ForeignKey(SesionDiario, on_delete=models.CASCADE, related_name="alimentos")
    registro = models.ForeignKey("alimentacion.RegistroAlimentacion", on_delete=models.CASCADE,
                                 related_name="aportes_sesion", verbose_name=_("toma"))
    gramos = models.DecimalField(_("gramos"), max_digits=9, decimal_places=1)

    class Meta:
        verbose_name = _("comida en la sesión")
        verbose_name_plural = _("comida en las sesiones")
        constraints = [models.UniqueConstraint(fields=["sesion", "registro"], name="alimento_sesion_unico")]

    def __str__(self):
        return f"{self.registro.alimento} · {self.gramos} g"
