from django import forms
from django.utils.translation import gettext_lazy as _

from core.forms import EstiloTabler, Fecha, FormAmbito, Hora

from .models import UNIDADES, Alimento, Dieta


class DietaForm(FormAmbito):
    class Meta:
        model = Dieta
        fields = ["fecha_inicio", "motivo", "notas"]
        widgets = {"fecha_inicio": Fecha()}


class LineaForm(EstiloTabler, forms.Form):
    toma = forms.CharField(label=_("Toma"), max_length=40)
    hora = forms.TimeField(label=_("Hora"), required=False, widget=Hora())
    alimento = forms.ModelChoiceField(label=_("Alimento"), queryset=Alimento.objects.none())
    cantidad = forms.DecimalField(label=_("Cantidad"), max_digits=9, decimal_places=3, min_value=0)
    unidad = forms.ChoiceField(label=_("Unidad"), choices=UNIDADES, initial="g")

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["alimento"].queryset = Alimento.objects.para(empresa).select_related("grupo")


class BaseLineas(forms.BaseFormSet):
    def clean(self):
        super().clean()
        if not any(f.cleaned_data and not f.cleaned_data.get("DELETE") for f in self.forms):
            raise forms.ValidationError(_("La dieta necesita al menos un alimento."))


LineasFormSet = forms.formset_factory(LineaForm, formset=BaseLineas, extra=3, can_delete=True)


class AlimentoForm(FormAmbito):
    class Meta:
        model = Alimento
        fields = ["nombre", "grupo", "kcal_kg", "conservacion"]
