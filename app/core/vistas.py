"""Vistas genéricas de alta con permisos y ámbito."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views import View


class CrearRegistro(LoginRequiredMixin, View):
    form_class = None
    modulo = None
    accion = "crear"
    titulo = ""
    template_name = "comun/formulario.html"
    mensaje = _("Guardado correctamente.")

    def comprobar(self, request):
        if not request.user.puede(self.modulo, self.accion):
            raise PermissionDenied

    def preparar(self, request, *args, **kwargs):
        """Carga lo que haga falta (p. ej. el individuo de la URL)."""

    def get_initial(self, request):
        return {}

    def get_form(self, request, data=None, files=None):
        return self.form_class(data, files, initial=self.get_initial(request), usuario=request.user,
                               empresa=request.empresa)

    def guardar(self, request, form):
        obj = form.save(commit=False)
        if hasattr(obj, "guardar_versionado"):
            obj.guardar_versionado(usuario=request.user)
        else:
            obj.save()
        form.save_m2m()
        return obj

    def url_exito(self, obj):
        return obj.get_absolute_url()

    def contexto(self, request):
        return {}

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.comprobar(request)
        self.preparar(request, *args, **kwargs)
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        return self.render(request, self.get_form(request))

    def post(self, request, *args, **kwargs):
        form = self.get_form(request, request.POST, request.FILES)
        if form.is_valid():
            try:
                with transaction.atomic():
                    obj = self.guardar(request, form)
            except ValidationError as exc:
                # Reglas del modelo que el formulario no ve (p. ej. un peso por día).
                form.add_error(None, exc)
            else:
                messages.success(request, self.mensaje)
                return redirect(self.url_exito(obj))
        return self.render(request, form)

    def render(self, request, form):
        ctx = {"form": form, "titulo": self.titulo}
        ctx.update(self.contexto(request))
        return render(request, self.template_name, ctx)


def visual_o_tabla(vista_visual, clase_tabla):
    """Una URL con dos vistas: la visual (tarjetas) por defecto y la tabla remota con
    ?vista=tabla (y sus datos con ?json=1)."""
    tabla = clase_tabla.as_view()

    def vista(request, *args, **kwargs):
        if request.GET.get("vista") == "tabla" or request.GET.get("json"):
            return tabla(request, *args, **kwargs)
        return vista_visual(request, *args, **kwargs)

    vista.__name__ = getattr(vista_visual, "__name__", "vista")
    return vista
