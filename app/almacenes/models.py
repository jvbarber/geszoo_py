"""Movimientos de alimento entre almacenes (grandes almacenes, cámaras, congeladores y
las neveras de las cocinas). El stock se calcula sumando entradas y restando salidas."""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q, Sum
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class MovimientoAlimento(models.Model):
    ENTRADA, TRASPASO, CONSUMO, MERMA, AJUSTE = "entrada", "traspaso", "consumo", "merma", "ajuste"
    TIPOS = [(ENTRADA, _("Entrada (proveedor)")), (TRASPASO, _("Traspaso entre almacenes")),
             (CONSUMO, _("Salida a alimentación")), (MERMA, _("Merma / caducado")), (AJUSTE, _("Ajuste de inventario"))]

    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+", editable=False)
    fecha = models.DateTimeField(_("fecha"), default=timezone.now)
    tipo = models.CharField(_("tipo"), max_length=10, choices=TIPOS)
    alimento = models.ForeignKey("alimentacion.Alimento", on_delete=models.PROTECT, verbose_name=_("alimento"))
    cantidad_kg = models.DecimalField(_("cantidad (kg)"), max_digits=10, decimal_places=3)
    origen = models.ForeignKey("instalaciones.Instalacion", on_delete=models.PROTECT, null=True, blank=True,
                               related_name="salidas", verbose_name=_("origen"),
                               limit_choices_to={"tipo": "almacenamiento"})
    destino = models.ForeignKey("instalaciones.Instalacion", on_delete=models.PROTECT, null=True, blank=True,
                                related_name="entradas", verbose_name=_("destino"),
                                limit_choices_to={"tipo": "almacenamiento"})
    lote = models.CharField(_("lote"), max_length=60, blank=True)
    caducidad = models.DateField(_("caducidad"), null=True, blank=True)
    proveedor = models.CharField(_("proveedor"), max_length=120, blank=True)
    documento = models.CharField(_("albarán / documento"), max_length=60, blank=True)
    notas = models.CharField(_("notas"), max_length=250, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")

    class Meta:
        verbose_name = _("movimiento de alimento")
        verbose_name_plural = _("movimientos de alimento")
        ordering = ["-fecha"]
        indexes = [models.Index(fields=["empresa", "-fecha"]), models.Index(fields=["origen", "alimento"]),
                   models.Index(fields=["destino", "alimento"])]
        constraints = [models.CheckConstraint(condition=Q(cantidad_kg__gt=0), name="movimiento_cantidad_positiva")]

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.alimento} · {self.cantidad_kg} kg"

    def clean(self):
        necesita = {self.ENTRADA: (False, True), self.TRASPASO: (True, True), self.CONSUMO: (True, False),
                    self.MERMA: (True, False)}
        if self.tipo in necesita:
            origen, destino = necesita[self.tipo]
            if origen and not self.origen_id:
                raise ValidationError({"origen": _("Indica el almacén de origen.")})
            if destino and not self.destino_id:
                raise ValidationError({"destino": _("Indica el almacén de destino.")})
            if not origen:
                self.origen = None
            if not destino:
                self.destino = None
        elif bool(self.origen_id) == bool(self.destino_id):
            raise ValidationError(_("Un ajuste suma (destino) o resta (origen) en un único almacén."))
        if self.origen_id and self.origen_id == self.destino_id:
            raise ValidationError(_("El origen y el destino no pueden ser el mismo."))
        for almacen in (self.origen, self.destino):
            if almacen is not None and almacen.tipo != "almacenamiento":
                raise ValidationError(_("Solo se mueve alimento entre instalaciones de almacenamiento."))
        if self.origen_id and self.cantidad_kg:
            disponible = stock(self.origen, self.alimento_id).get(self.alimento_id, Decimal(0))
            if self.cantidad_kg > disponible:
                raise ValidationError({"cantidad_kg": _("No hay bastante stock en el origen (%(kg)s kg).")
                                       % {"kg": disponible}})

    def save(self, *args, **kwargs):
        almacen = self.destino or self.origen
        self.empresa_id = almacen.empresa_id
        super().save(*args, **kwargs)


def stock(almacen, alimento_id=None):
    """{alimento_id: kg} disponible en un almacén."""
    filtro = {"alimento_id": alimento_id} if alimento_id else {}
    entradas = dict(MovimientoAlimento.objects.filter(destino=almacen, **filtro)
                    .values_list("alimento_id").annotate(t=Sum("cantidad_kg")))
    salidas = dict(MovimientoAlimento.objects.filter(origen=almacen, **filtro)
                   .values_list("alimento_id").annotate(t=Sum("cantidad_kg")))
    return {a: entradas.get(a, 0) - salidas.get(a, 0) for a in set(entradas) | set(salidas)}
