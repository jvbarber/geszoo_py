from django import forms
from django.utils.translation import gettext_lazy as _

from core.forms import Fecha, FormAmbito
from edicion.vistas import FormularioVersionado

from .models import FichaMedica, Lesion, Pauta, Peso, Producto, RegistroSalud, SeguimientoLesion, UmbralPeso


class PesoForm(FormAmbito):
    class Meta:
        model = Peso
        fields = ["fecha", "peso_kg", "notas"]
        widgets = {"fecha": Fecha()}


class UmbralForm(FormAmbito):
    class Meta:
        model = UmbralPeso
        fields = ["desde", "minimo_kg", "maximo_kg"]
        widgets = {"desde": Fecha()}


class RegistroSaludForm(FormAmbito):
    class Meta:
        model = RegistroSalud
        fields = ["fecha", "tipo", "titulo", "veterinario", "descripcion", "resultado"]
        widgets = {"fecha": Fecha()}


class LesionForm(FormAmbito):
    class Meta:
        model = Lesion
        fields = ["fecha_inicio", "zona", "gravedad", "causa", "descripcion"]
        widgets = {"fecha_inicio": Fecha()}


class SeguimientoForm(FormAmbito):
    alta = forms.BooleanField(label=_("Dar de alta la lesión con esta fecha"), required=False)

    class Meta:
        model = SeguimientoLesion
        fields = ["fecha", "evolucion", "tratamiento"]
        widgets = {"fecha": Fecha()}


class FichaMedicaForm(FormAmbito, FormularioVersionado):
    class Meta:
        model = FichaMedica
        fields = ["veterinario", "alergias", "enfermedades_cronicas", "antecedentes", "vacunacion", "notas"]


class PautaForm(FormAmbito, FormularioVersionado):
    class Meta:
        model = Pauta
        fields = ["producto", "via", "forma", "dosis", "unidad", "veces_dia", "cada_dias", "toma", "fecha_inicio",
                  "fecha_fin", "motivo", "prescrito_por", "notas"]
        widgets = {"fecha_inicio": Fecha(), "fecha_fin": Fecha()}

    def __init__(self, *args, tipo=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tipo = tipo or self.instance.tipo
        producto = Producto.MEDICAMENTO if self.tipo == Pauta.MEDICACION else Producto.SUPLEMENTO
        self.fields["producto"].queryset = Producto.objects.para(self.empresa).filter(tipo=producto)
        self.instance.tipo = self.tipo


class ProlongarForm(forms.Form):
    fecha_fin = forms.DateField(label=_("Nueva fecha de fin"), widget=Fecha(attrs={"class": "form-control"}))
    motivo = forms.CharField(label=_("Motivo"), max_length=200, required=False,
                             widget=forms.TextInput(attrs={"class": "form-control"}))


class CancelarForm(forms.Form):
    motivo = forms.CharField(label=_("Motivo de la cancelación"), max_length=200,
                             widget=forms.TextInput(attrs={"class": "form-control"}))
