from django import forms
from django.utils.translation import gettext_lazy as _

from core.forms import EstiloTabler, Fecha, FormAmbito, Hora

from .models import Conducta, EvaluacionConducta, Sesion


class SesionForm(FormAmbito):
    participantes = forms.ModelMultipleChoiceField(label=_("Individuos"), queryset=None,
                                                   widget=forms.SelectMultiple(attrs={"size": 8}))

    class Meta:
        model = Sesion
        fields = ["equipo", "tipo", "fecha", "hora", "duracion_min", "descripcion"]
        widgets = {"fecha": Fecha(), "hora": Hora()}

    def __init__(self, *args, categoria=None, **kwargs):
        super().__init__(*args, **kwargs)
        from individuos.models import Individuo
        from cuentas import ambito

        self.fields["equipo"].required = True
        if categoria:
            self.fields["tipo"].queryset = self.fields["tipo"].queryset.filter(categoria=categoria)
        self.fields["participantes"].queryset = ambito.filtrar(
            Individuo.objects.filter(estado="activo"), self.usuario, compartidos="equipos_compartidos",
            empresa=self.empresa).select_related("especie").order_by("nombre")
        self.fields["participantes"].widget.attrs["class"] = "form-select"


class EvaluacionForm(EstiloTabler, forms.ModelForm):
    class Meta:
        model = EvaluacionConducta
        fields = ["conducta", "nivel", "notas"]

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["conducta"].queryset = Conducta.objects.para(empresa)
