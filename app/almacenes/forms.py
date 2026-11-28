from django.utils.translation import gettext_lazy as _

from core.forms import FechaHora, FormAmbito

from .models import MovimientoAlimento


class MovimientoForm(FormAmbito):
    class Meta:
        model = MovimientoAlimento
        fields = ["tipo", "fecha", "alimento", "cantidad_kg", "origen", "destino", "lote", "caducidad", "proveedor",
                  "documento", "notas"]
        widgets = {"fecha": FechaHora()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from core.forms import Fecha

        self.fields["caducidad"].widget = Fecha(attrs={"class": "form-control"})
        self.fields["origen"].help_text = _("Traspaso, salida, merma o ajuste a la baja.")
        self.fields["destino"].help_text = _("Entrada, traspaso o ajuste al alza.")
