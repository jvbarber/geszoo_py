"""
Organigrama multiempresa:  Empresa → Sede → División → Departamento → Equipo.

Cada empresa es un inquilino aislado: todo registro de negocio lleva su empresa y las
consultas se filtran siempre por ella (ver cuentas.ambito). Los niveles inferiores
copian los ids de sus superiores (empresa, sede, ...) para filtrar por ámbito sin JOINs.
"""
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from core.models import ModeloVersionado


class Empresa(ModeloVersionado):
    nombre = models.CharField(_("nombre"), max_length=150, unique=True)
    nombre_fiscal = models.CharField(_("razón social"), max_length=200, blank=True)
    nif = models.CharField(_("NIF/CIF"), max_length=20, blank=True)
    email = models.EmailField(_("correo de contacto"), blank=True)
    telefono = models.CharField(_("teléfono"), max_length=30, blank=True)
    activa = models.BooleanField(_("activa"), default=True)
    notas = models.TextField(_("notas"), blank=True)

    class Meta:
        verbose_name = _("empresa")
        verbose_name_plural = _("empresas")
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class NodoBase(ModeloVersionado):
    nombre = models.CharField(_("nombre"), max_length=150)
    codigo = models.CharField(_("código"), max_length=30, blank=True)
    activo = models.BooleanField(_("activo"), default=True)
    notas = models.TextField(_("notas"), blank=True)

    NIVEL = ""

    class Meta:
        abstract = True
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre

    @property
    def padre(self):
        raise NotImplementedError


class Sede(NodoBase):
    NIVEL = "sede"
    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="sedes", verbose_name=_("empresa"))
    direccion = models.CharField(_("dirección"), max_length=250, blank=True)
    localidad = models.CharField(_("localidad"), max_length=100, blank=True)
    pais = models.CharField(_("país"), max_length=60, blank=True)

    class Meta(NodoBase.Meta):
        verbose_name = _("sede")
        verbose_name_plural = _("sedes")
        constraints = [models.UniqueConstraint(fields=["empresa", "nombre"], name="sede_nombre_unico")]

    @property
    def padre(self):
        return self.empresa


class Division(NodoBase):
    NIVEL = "division"
    sede = models.ForeignKey(Sede, on_delete=models.PROTECT, related_name="divisiones", verbose_name=_("sede"))
    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="+", editable=False)

    class Meta(NodoBase.Meta):
        verbose_name = _("división")
        verbose_name_plural = _("divisiones")
        constraints = [models.UniqueConstraint(fields=["sede", "nombre"], name="division_nombre_unico")]

    def _copiar_superiores(self):
        self.empresa_id = self.sede.empresa_id

    def antes_de_validar(self):
        if self.sede_id:
            self._copiar_superiores()

    def save(self, *args, **kwargs):
        self._copiar_superiores()
        super().save(*args, **kwargs)

    @property
    def padre(self):
        return self.sede


class Departamento(NodoBase):
    NIVEL = "departamento"
    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="departamentos",
                                 verbose_name=_("división"))
    sede = models.ForeignKey(Sede, on_delete=models.PROTECT, related_name="+", editable=False)
    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="+", editable=False)

    class Meta(NodoBase.Meta):
        verbose_name = _("departamento")
        verbose_name_plural = _("departamentos")
        constraints = [models.UniqueConstraint(fields=["division", "nombre"], name="departamento_nombre_unico")]

    def _copiar_superiores(self):
        self.sede_id = self.division.sede_id
        self.empresa_id = self.division.empresa_id

    def antes_de_validar(self):
        if self.division_id:
            self._copiar_superiores()

    def save(self, *args, **kwargs):
        self._copiar_superiores()
        super().save(*args, **kwargs)

    @property
    def padre(self):
        return self.division


class Equipo(NodoBase):
    NIVEL = "equipo"
    departamento = models.ForeignKey(Departamento, on_delete=models.PROTECT, related_name="equipos",
                                     verbose_name=_("departamento"))
    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="+", editable=False)
    sede = models.ForeignKey(Sede, on_delete=models.PROTECT, related_name="+", editable=False)
    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="+", editable=False)

    class Meta(NodoBase.Meta):
        verbose_name = _("equipo")
        verbose_name_plural = _("equipos")
        constraints = [models.UniqueConstraint(fields=["departamento", "nombre"], name="equipo_nombre_unico")]

    def _copiar_superiores(self):
        d = self.departamento
        self.division_id, self.sede_id, self.empresa_id = d.division_id, d.sede_id, d.empresa_id

    def antes_de_validar(self):
        if self.departamento_id:
            self._copiar_superiores()

    def save(self, *args, **kwargs):
        self._copiar_superiores()
        super().save(*args, **kwargs)

    @property
    def padre(self):
        return self.departamento

    @property
    def ruta(self):
        return f"{self.sede} › {self.division} › {self.departamento} › {self.nombre}"


NIVELES = {"empresa": Empresa, "sede": Sede, "division": Division, "departamento": Departamento, "equipo": Equipo}


def validar_misma_empresa(empresa_id, *nodos):
    for nodo in nodos:
        if nodo is not None and getattr(nodo, "empresa_id", getattr(nodo, "pk", None)) != empresa_id:
            raise ValidationError(_("Todos los elementos deben pertenecer a la misma empresa."))


class Personal(ModeloVersionado):
    """Persona que trabaja con los animales (cuidador, entrenador, veterinario, becario...).
    Puede tener usuario de la aplicación o no. Pertenece a uno o varios equipos: de ahí
    salen los entrenadores que se pueden anotar en el diario de cada individuo."""

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="personal", verbose_name=_("empresa"))
    nombre = models.CharField(_("nombre"), max_length=100)
    apellidos = models.CharField(_("apellidos"), max_length=150, blank=True)
    puesto = models.CharField(_("puesto"), max_length=100, blank=True)
    email = models.EmailField(_("correo"), blank=True)
    telefono = models.CharField(_("teléfono"), max_length=30, blank=True)
    usuario = models.OneToOneField("cuentas.Usuario", on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="personal", verbose_name=_("usuario de la aplicación"))
    equipos = models.ManyToManyField(Equipo, related_name="personal", verbose_name=_("equipos"))
    activo = models.BooleanField(_("activo"), default=True)
    notas = models.TextField(_("notas"), blank=True)

    class Meta:
        verbose_name = _("persona")
        verbose_name_plural = _("personal")
        ordering = ["nombre", "apellidos"]

    def __str__(self):
        return self.nombre_completo

    @property
    def nombre_completo(self):
        return f"{self.nombre} {self.apellidos}".strip()

    @property
    def iniciales(self):
        partes = [p for p in (self.nombre + " " + self.apellidos).split() if p]
        return "".join(p[0] for p in partes[:2]).upper()
