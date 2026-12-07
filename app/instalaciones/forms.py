from decimal import Decimal

from django import forms
from django.utils.translation import gettext_lazy as _

from core.forms import FechaHora, FormAmbito
from cuentas import ambito
from edicion.vistas import FormularioVersionado

from .models import Instalacion, Parametro, ParametroInstalacion


class InstalacionForm(FormAmbito, FormularioVersionado):
    nodo = forms.ChoiceField(label=_("Pertenece a"))

    class Meta:
        model = Instalacion
        fields = ["nombre", "codigo", "tipo", "subtipo", "superior", "acuatica", "capacidad_kg", "descripcion",
                  "activo"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from organizacion.models import Departamento, Division, Equipo, Sede

        opciones = []
        for modelo in (Sede, Division, Departamento, Equipo):
            for n in ambito.nodos_permitidos(self.usuario, modelo, self.empresa):
                opciones.append((f"{modelo.NIVEL}:{n.pk}", f"{modelo._meta.verbose_name.capitalize()}: "
                                 + (n.ruta if modelo is Equipo else str(n))))
        self.fields["nodo"].choices = opciones
        self.fields["nodo"].widget.attrs["class"] = "form-select"
        if self.instance.pk:
            for nivel in ("equipo", "departamento", "division", "sede"):
                if getattr(self.instance, f"{nivel}_id"):
                    self.initial["nodo"] = f"{nivel}:{getattr(self.instance, f'{nivel}_id')}"
                    break
        self.fields["superior"].required = False

    def nodo_elegido(self):
        from organizacion.models import NIVELES

        nivel, pk = self.cleaned_data["nodo"].split(":")
        return NIVELES[nivel].objects.get(pk=pk)


class ParametroInstalacionForm(forms.ModelForm):
    class Meta:
        model = ParametroInstalacion
        fields = ["parametro", "minimo", "maximo", "obligatorio"]

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["parametro"].queryset = Parametro.objects.para(empresa)
        for c in self.fields.values():
            if not isinstance(c.widget, forms.CheckboxInput):
                c.widget.attrs["class"] = "form-select" if isinstance(c.widget, forms.Select) else "form-control"


ParametrosFormSet = forms.inlineformset_factory(Instalacion, ParametroInstalacion, form=ParametroInstalacionForm,
                                               extra=2, can_delete=True)


class ControlForm(forms.Form):
    """Formulario dinámico: un campo por parámetro configurado en la instalación."""

    def __init__(self, *args, instalacion, **kwargs):
        super().__init__(*args, **kwargs)
        self.instalacion = instalacion
        self.fields["fecha_hora"] = forms.DateTimeField(label=_("Fecha y hora"), widget=FechaHora(
            attrs={"class": "form-control"}))
        self.config = list(instalacion.parametros.select_related("parametro"))
        for c in self.config:
            p = c.parametro
            nombre = f"p_{p.pk}"
            ayuda = ""
            if c.minimo is not None or c.maximo is not None:
                ayuda = _("Rango: %(min)s – %(max)s") % {"min": c.minimo if c.minimo is not None else "…",
                                                        "max": c.maximo if c.maximo is not None else "…"}
            if p.tipo == Parametro.NUMERO:
                atributos = {"class": "form-control form-control-lg text-end fw-bold", "step": "any",
                             "inputmode": "decimal", "data-rango": "1"}
                if c.minimo is not None:
                    atributos["data-min"] = str(c.minimo)
                if c.maximo is not None:
                    atributos["data-max"] = str(c.maximo)
                campo = forms.DecimalField(label=str(p), max_digits=10, decimal_places=3, required=c.obligatorio,
                                           help_text=ayuda, widget=forms.NumberInput(attrs=atributos))
            elif p.tipo == Parametro.SI_NO:
                campo = forms.TypedChoiceField(label=str(p), choices=[("", "—"), ("1", _("Sí")), ("0", _("No"))],
                                               coerce=lambda v: v == "1", empty_value=None, required=c.obligatorio,
                                               widget=forms.Select(attrs={"class": "form-select"}))
            elif p.tipo == Parametro.OPCION:
                campo = forms.ChoiceField(label=str(p), choices=[("", "—")] + [(o, o) for o in p.lista_opciones()],
                                          required=c.obligatorio, widget=forms.Select(attrs={"class": "form-select"}))
            else:
                campo = forms.CharField(label=str(p), max_length=250, required=c.obligatorio,
                                        widget=forms.TextInput(attrs={"class": "form-control"}))
            self.fields[nombre] = campo
        self.fields["notas"] = forms.CharField(label=_("Notas"), required=False,
                                               widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}))

    def valores(self):
        for c in self.config:
            valor = self.cleaned_data.get(f"p_{c.parametro.pk}")
            if valor in (None, ""):
                continue
            yield c, valor if not isinstance(valor, float) else Decimal(str(valor))
