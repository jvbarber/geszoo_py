"""
Piezas comunes a todos los módulos de GesZoo.

- Marcas: quién y cuándo creó/modificó un registro.
- ModeloVersionado: control de concurrencia optimista. Cada guardado comprueba, dentro
  de una transacción y con SELECT ... FOR UPDATE en PostgreSQL, que la versión leída
  por el usuario sigue siendo la vigente; si otro la cambió entretanto se lanza
  ConflictoVersion y no se sobrescribe nada. Complementa el bloqueo lógico (edicion).
- HistorialCambio: foto JSON de cada versión de los datos maestros (solo inserción).
- AsignadoOrganizacion: sitúa un registro en el organigrama (empresa → sede → división →
  departamento → equipo) para filtrar por empresa y por el ámbito del usuario.
"""
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models, transaction
from django.utils.translation import gettext_lazy as _


class ConflictoVersion(Exception):
    """Otro usuario guardó el registro después de que este lo abriera."""

    def __init__(self, version_actual=None):
        super().__init__(f"El registro cambió (versión actual: {version_actual})")
        self.version_actual = version_actual


class Marcas(models.Model):
    creado = models.DateTimeField(_("creado"), auto_now_add=True)
    modificado = models.DateTimeField(_("modificado"), auto_now=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+", verbose_name=_("creado por"),
    )
    modificado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+", verbose_name=_("modificado por"),
    )

    class Meta:
        abstract = True


class ModeloVersionado(Marcas):
    version = models.PositiveIntegerField(_("versión"), default=1, editable=False)

    # Campos que no se guardan en la foto del historial (p. ej. binarios).
    HISTORIAL_EXCLUIR = ()

    class Meta:
        abstract = True

    def antes_de_validar(self):
        """Completa campos derivados (p. ej. los niveles superiores del organigrama)
        antes de full_clean(). Lo sobrescriben los modelos que lo necesitan."""

    def guardar_versionado(self, version_leida=None, usuario=None, accion="editar"):
        """Guarda comprobando la versión. Para altas basta con llamar sin version_leida."""
        if usuario is not None:
            self.modificado_por = usuario
            if self.pk is None:
                self.creado_por = usuario
        with transaction.atomic():
            self.antes_de_validar()
            if self.pk is None or not type(self).objects.filter(pk=self.pk).exists():
                self.version = 1
                self.full_clean()
                self.save()
                accion = "crear"
            else:
                actual = (
                    type(self).objects.select_for_update()
                    .filter(pk=self.pk).values_list("version", flat=True).first()
                )
                if version_leida is None or actual != int(version_leida):
                    raise ConflictoVersion(actual)
                self.version = actual + 1
                self.full_clean()
                self.save()
            HistorialCambio.registrar(self, usuario, accion)
        return self


class HistorialCambio(models.Model):
    """Foto de cada versión de un dato maestro. Solo inserción (ver privilegios_bd)."""

    content_type = models.ForeignKey(ContentType, on_delete=models.PROTECT)
    objeto_id = models.PositiveBigIntegerField(db_index=True)
    empresa = models.ForeignKey(
        "organizacion.Empresa", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    version = models.PositiveIntegerField()
    accion = models.CharField(max_length=20)
    datos = models.JSONField(encoder=DjangoJSONEncoder)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("cambio")
        verbose_name_plural = _("historial de cambios")
        ordering = ["-fecha"]
        indexes = [models.Index(fields=["content_type", "objeto_id", "-fecha"])]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("El historial no se puede modificar.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("El historial no se puede borrar.")

    @classmethod
    def registrar(cls, obj, usuario, accion):
        excluir = set(getattr(obj, "HISTORIAL_EXCLUIR", ()))
        datos = {}
        for campo in obj._meta.concrete_fields:
            if campo.name in excluir:
                continue
            valor = campo.value_from_object(obj)
            if isinstance(campo, models.FileField):
                valor = valor.name or None
            datos[campo.attname] = valor
        return cls.objects.create(
            content_type=ContentType.objects.get_for_model(obj, for_concrete_model=True),
            objeto_id=obj.pk,
            empresa_id=getattr(obj, "empresa_id", None),
            version=getattr(obj, "version", 1),
            accion=accion,
            datos=datos,
            usuario=usuario if getattr(usuario, "pk", None) else None,
        )


class AsignadoOrganizacion(models.Model):
    """Posición de un registro en el organigrama.

    Se rellena desde el nivel más concreto (`asignar_nodo`): los niveles superiores se
    copian del padre, así el filtrado por ámbito es una simple comparación de columnas.
    """

    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.PROTECT, related_name="+",
                                verbose_name=_("empresa"))
    sede = models.ForeignKey("organizacion.Sede", on_delete=models.PROTECT, related_name="+",
                             verbose_name=_("sede"))
    division = models.ForeignKey("organizacion.Division", on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="+", verbose_name=_("división"))
    departamento = models.ForeignKey("organizacion.Departamento", on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+", verbose_name=_("departamento"))
    equipo = models.ForeignKey("organizacion.Equipo", on_delete=models.PROTECT, null=True, blank=True,
                               related_name="+", verbose_name=_("equipo"))

    class Meta:
        abstract = True

    def asignar_nodo(self, nodo):
        """Coloca el registro bajo `nodo` (Sede, Division, Departamento o Equipo)."""
        from organizacion.models import Departamento, Division, Equipo, Sede

        self.division = self.departamento = self.equipo = None
        if isinstance(nodo, Equipo):
            self.equipo = nodo
            nodo = nodo.departamento
        if isinstance(nodo, Departamento):
            self.departamento = nodo
            nodo = nodo.division
        if isinstance(nodo, Division):
            self.division = nodo
            nodo = nodo.sede
        if not isinstance(nodo, Sede):
            raise ValueError("El nodo debe ser una sede, división, departamento o equipo")
        self.sede = nodo
        self.empresa_id = nodo.empresa_id

    def clean(self):
        # En la validación de un formulario los niveles aún no se han copiado del nodo.
        if hasattr(self, "antes_de_validar"):
            self.antes_de_validar()
        super().clean()
        # Coherencia: cada nivel debe colgar del superior y de la misma empresa.
        cadena = [("sede", "empresa_id"), ("division", "sede_id"), ("departamento", "division_id"),
                  ("equipo", "departamento_id")]
        superior_id = self.empresa_id
        for campo, fk_padre in cadena:
            if not getattr(self, f"{campo}_id", None):
                break
            valor = getattr(self, campo)
            if getattr(valor, fk_padre) != superior_id:
                raise ValidationError({campo: _("No pertenece al nivel superior seleccionado.")})
            superior_id = valor.pk
