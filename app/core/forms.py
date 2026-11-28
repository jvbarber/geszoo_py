from django import forms

from cuentas import ambito


class EstiloTabler:
    """Añade las clases de Tabler/Bootstrap a los widgets del formulario."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            w = campo.widget
            if isinstance(w, (forms.CheckboxInput, forms.CheckboxSelectMultiple, forms.RadioSelect)):
                continue
            clase = "form-select" if isinstance(w, (forms.Select, forms.SelectMultiple)) else "form-control"
            w.attrs["class"] = f"{w.attrs.get('class', '')} {clase}".strip()
            if isinstance(w, forms.Textarea):
                w.attrs.setdefault("rows", 3)


class Fecha(forms.DateInput):
    input_type = "date"

    def __init__(self, attrs=None):
        super().__init__(attrs, format="%Y-%m-%d")


class Hora(forms.TimeInput):
    input_type = "time"

    def __init__(self, attrs=None):
        super().__init__(attrs, format="%H:%M")


class FechaHora(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, attrs=None):
        super().__init__(attrs, format="%Y-%m-%dT%H:%M")


class FormAmbito(EstiloTabler, forms.ModelForm):
    """ModelForm que recibe el usuario y la empresa activa y limita las opciones a su
    empresa y a su ámbito: individuos, equipos, instalaciones y catálogos."""

    def __init__(self, *args, usuario=None, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.usuario = usuario
        self.empresa = empresa or getattr(usuario, "empresa", None)
        for nombre, campo in self.fields.items():
            modelo = getattr(getattr(campo, "queryset", None), "model", None)
            if modelo is None:
                continue
            if nombre == "equipo" or modelo.__name__ == "Equipo":
                campo.queryset = ambito.nodos_permitidos(usuario, modelo, self.empresa).select_related(
                    "sede", "division", "departamento")
                campo.label_from_instance = lambda e: e.ruta
            elif modelo.__name__ == "Individuo":
                campo.queryset = ambito.filtrar(modelo.objects.filter(estado="activo"), usuario,
                                                compartidos="equipos_compartidos", empresa=self.empresa) \
                    .select_related("especie").order_by("nombre")
            elif modelo.__name__ == "Instalacion":
                # campo.queryset ya trae el limit_choices_to del modelo (p. ej. solo almacenes).
                campo.queryset = ambito.filtrar(campo.queryset.filter(activo=True), usuario, empresa=self.empresa,
                                                ascendente=True)
            elif hasattr(modelo.objects, "para"):
                campo.queryset = campo.queryset.model.objects.para(self.empresa)
