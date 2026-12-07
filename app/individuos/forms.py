from django import forms
from django.utils.translation import gettext_lazy as _

from core.forms import EstiloTabler, Fecha, FormAmbito
from cuentas import ambito
from edicion.vistas import FormularioVersionado

from .models import Identificacion, Individuo, Observacion

CAMPOS = ["nombre", "especie", "sexo", "fecha_nacimiento", "nacimiento_aproximado", "lugar_nacimiento", "origen",
          "equipo", "equipos_compartidos", "instalacion", "foto", "estado", "fecha_baja", "notas"]


class IndividuoForm(FormAmbito, FormularioVersionado):
    class Meta:
        model = Individuo
        fields = CAMPOS
        widgets = {"fecha_nacimiento": Fecha(), "fecha_baja": Fecha(),
                   "equipos_compartidos": forms.SelectMultiple(attrs={"size": 5})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["equipo"].required = True
        self.fields["equipo"].label = _("Equipo principal")
        self.fields["foto"].widget = forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp",
                                                                     "capture": "environment"})
        from organizacion.models import Equipo

        # Se puede compartir con cualquier equipo de la empresa (no solo los del ámbito).
        self.fields["equipos_compartidos"].queryset = Equipo.objects.filter(
            empresa=self.empresa, activo=True).select_related("sede", "division", "departamento")
        self.fields["equipos_compartidos"].label_from_instance = lambda e: e.ruta
        self.fields["equipos_compartidos"].widget.attrs["class"] = "form-select"

    def clean_foto(self):
        from django.conf import settings

        foto = self.cleaned_data.get("foto")
        if foto and getattr(foto, "size", 0) > settings.FOTO_MAX_BYTES:
            raise forms.ValidationError(_("La foto es demasiado grande."))
        return foto

    def clean(self):
        datos = super().clean()
        if datos.get("equipo") and datos["equipo"] in (datos.get("equipos_compartidos") or []):
            self.add_error("equipos_compartidos", _("El equipo principal no puede estar también como compartido."))
        return datos


class IdentificacionForm(EstiloTabler, forms.ModelForm):
    class Meta:
        model = Identificacion
        fields = ["tipo", "valor", "fecha", "notas"]
        widgets = {"fecha": Fecha()}

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tipo"].queryset = self.fields["tipo"].queryset.model.objects.para(empresa)


def individuos_visibles(usuario, empresa=None):
    return ambito.filtrar(Individuo.objects.all(), usuario, compartidos="equipos_compartidos", empresa=empresa)


class ObservacionForm(FormAmbito):
    foto = forms.ImageField(label=_("Foto"), required=False,
                            widget=forms.ClearableFileInput(attrs={"accept": "image/*", "capture": "environment"}))

    class Meta:
        model = Observacion
        fields = ["fecha_hora", "categoria", "texto"]
        widgets = {"fecha_hora": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                   "texto": forms.Textarea(attrs={"rows": 4})}
