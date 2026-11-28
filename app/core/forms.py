from django import forms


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
