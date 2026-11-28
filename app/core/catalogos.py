"""Base de los catálogos (especies, alimentos, medicamentos...).

empresa = NULL: catálogo común a todas las empresas (lo mantiene el superadministrador).
empresa = X: entrada propia de esa empresa. Cada empresa ve las comunes y las suyas.
"""
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _


class CatalogoQuerySet(models.QuerySet):
    def para(self, empresa):
        empresa_id = getattr(empresa, "pk", empresa)
        return self.filter(Q(empresa__isnull=True) | Q(empresa_id=empresa_id), activo=True)


class Catalogo(models.Model):
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, null=True, blank=True,
                                related_name="+", verbose_name=_("empresa"))
    nombre = models.CharField(_("nombre"), max_length=150)
    activo = models.BooleanField(_("activo"), default=True)

    objects = CatalogoQuerySet.as_manager()

    class Meta:
        abstract = True
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre
