from django import forms
from django.utils.translation import gettext_lazy as _

from core.forms import EstiloTabler, Fecha, FormAmbito, Hora
from edicion.vistas import FormularioVersionado

from .models import Comportamiento, RolEntrenador, SesionDiario


class SesionForm(EstiloTabler, FormularioVersionado):
    class Meta:
        model = SesionDiario
        fields = ["fecha", "hora_inicio", "duracion_min", "tipo_sesion", "interacciones", "comentario"]
        widgets = {"fecha": Fecha(), "hora_inicio": Hora(),
                   "duracion_min": forms.NumberInput(attrs={"min": 1, "max": 1440, "inputmode": "numeric"}),
                   "interacciones": forms.NumberInput(attrs={"min": 0, "inputmode": "numeric"}),
                   "comentario": forms.Textarea(attrs={"data-editor": "1", "rows": 5})}

    def __init__(self, *args, config=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.config = config
        if config is not None:
            if not config.pedir_tipo_sesion:
                del self.fields["tipo_sesion"]
            if not config.pedir_interacciones:
                del self.fields["interacciones"]
        self.fields["comentario"].required = False


class ComportamientoForm(FormAmbito):
    class Meta:
        model = Comportamiento
        fields = ["bloque", "nombre", "descripcion", "minimo", "maximo", "paso", "decimales", "unidad", "orden", "activo"]
        widgets = {"descripcion": forms.TextInput()}


class RolEntrenadorForm(FormAmbito):
    class Meta:
        model = RolEntrenador
        fields = ["nombre", "por_defecto", "orden", "activo"]


TRI = [("", _("Heredar")), ("1", _("Sí")), ("0", _("No"))]


class ConfigForm(EstiloTabler, forms.Form):
    """Campos vacíos = heredar del nivel superior."""

    entrenadores_min = forms.IntegerField(label=_("Mínimo de entrenadores"), min_value=1, max_value=10,
                                          required=False)
    entrenadores_max = forms.IntegerField(label=_("Máximo de entrenadores"), min_value=1, max_value=10,
                                          required=False)
    duracion_defecto = forms.IntegerField(label=_("Duración por defecto (min)"), min_value=1, max_value=600,
                                          required=False)
    pedir_tipo_sesion = forms.ChoiceField(label=_("Pedir tipo de sesión"), choices=TRI, required=False)
    pedir_interacciones = forms.ChoiceField(label=_("Pedir nº de interacciones"), choices=TRI, required=False)

    def clean(self):
        d = super().clean()
        mn, mx = d.get("entrenadores_min"), d.get("entrenadores_max")
        if mn and mx and mx < mn:
            self.add_error("entrenadores_max", _("El máximo no puede ser menor que el mínimo."))
        for campo in ("pedir_tipo_sesion", "pedir_interacciones"):
            d[campo] = {"": None, "1": True, "0": False}.get(d.get(campo) or "")
        return d
