from django import forms
from django.utils.translation import gettext_lazy as _

from core.forms import Fecha, FormAmbito
from cuentas import ambito

from .models import TIPOS, ActividadEnriquecimiento, PlanEnriquecimiento


def _nodos(usuario, empresa):
    """Equipos y divisiones donde el usuario puede crear (cada división/equipo tiene los suyos)."""
    from organizacion.models import Division, Equipo

    opciones = [(f"division:{d.pk}", f"{d.sede} › {d}") for d in ambito.nodos_permitidos(usuario, Division, empresa)
                .select_related("sede")]
    opciones += [(f"equipo:{e.pk}", e.ruta) for e in ambito.nodos_permitidos(usuario, Equipo, empresa)
                 .select_related("sede", "division", "departamento")]
    return opciones


class ConNodo(FormAmbito):
    nodo = forms.ChoiceField(label=_("División o equipo"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["nodo"].choices = _nodos(self.usuario, self.empresa)
        self.fields["nodo"].widget.attrs["class"] = "form-select"
        if self.instance.pk:
            self.initial["nodo"] = (f"equipo:{self.instance.equipo_id}" if self.instance.equipo_id
                                    else f"division:{self.instance.division_id}")

    def nodo_elegido(self):
        from organizacion.models import Division, Equipo

        nivel, pk = self.cleaned_data["nodo"].split(":")
        return (Equipo if nivel == "equipo" else Division).objects.get(pk=pk)


class ActividadForm(ConNodo):
    class Meta:
        model = ActividadEnriquecimiento
        fields = ["nombre", "tipo", "duracion_min", "materiales", "descripcion", "activa"]


class PlanForm(ConNodo):
    class Meta:
        model = PlanEnriquecimiento
        fields = ["nombre", "fecha_inicio", "fecha_fin", "modo", "por_dia", "actividades", "individuos", "notas"]
        widgets = {"fecha_inicio": Fecha(), "fecha_fin": Fecha(),
                   "actividades": forms.SelectMultiple(attrs={"size": 10}),
                   "individuos": forms.SelectMultiple(attrs={"size": 6})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["actividades"].queryset = ambito.filtrar(
            ActividadEnriquecimiento.objects.filter(activa=True), self.usuario, empresa=self.empresa, ascendente=True)
        for tipo, etiqueta in TIPOS:
            self.fields[f"peso_{tipo}"] = forms.IntegerField(
                label=_("%% %(tipo)s") % {"tipo": etiqueta}, min_value=0, max_value=100, required=False,
                initial=(self.instance.pesos or {}).get(tipo),
                widget=forms.NumberInput(attrs={"class": "form-control"}),
                help_text=_("Solo para el reparto personalizado."))

    def clean(self):
        datos = super().clean()
        if datos.get("modo") == PlanEnriquecimiento.PERSONALIZADO:
            pesos = {t: datos.get(f"peso_{t}") or 0 for t, _e in TIPOS}
            if sum(pesos.values()) != 100:
                raise forms.ValidationError(_("En el reparto personalizado los porcentajes deben sumar 100."))
            self.instance.pesos = pesos
        else:
            self.instance.pesos = {}
        if datos.get("por_dia") and datos["por_dia"] > 5:
            self.add_error("por_dia", _("Como máximo 5 actividades al día."))
        return datos
