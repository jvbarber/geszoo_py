"""Alta de registros que cuelgan de un individuo (peso, revisiones, pautas...)."""
from django.urls import reverse

from .vistas import CrearRegistro


class CrearDeIndividuo(CrearRegistro):
    pestana = ""            # pestaña de la ficha a la que volver
    accion = "crear"

    def comprobar(self, request):
        """El permiso se comprueba en preparar(), al cargar el individuo."""

    def preparar(self, request, pk, *args, **kwargs):
        from individuos.views import obtener

        self.individuo = obtener(request, pk, self.accion, self.modulo)

    def get_form(self, request, data=None, files=None):
        return self.form_class(data, files, initial=self.get_initial(request), usuario=request.user,
                               empresa=self.individuo.empresa)

    def guardar(self, request, form):
        obj = form.save(commit=False)
        obj.individuo = self.individuo
        obj.empresa_id = self.individuo.empresa_id
        if hasattr(obj, "creado_por_id") and not obj.creado_por_id:
            obj.creado_por = request.user
        if hasattr(obj, "usuario_id") and not obj.usuario_id:
            obj.usuario = request.user
        if hasattr(obj, "guardar_versionado"):
            obj.guardar_versionado(usuario=request.user)
        else:
            obj.full_clean()
            obj.save()
        form.save_m2m()
        self.despues(request, obj)
        return obj

    def despues(self, request, obj):
        pass

    def url_exito(self, obj):
        return reverse("individuos:ficha", args=[self.individuo.pk]) + (f"#{self.pestana}" if self.pestana else "")

    def contexto(self, request):
        return {"miga": self.individuo, "url_cancelar": self.url_exito(None)}
