"""
Vista base de edición con las dos capas de protección pedidas:

  1) Bloqueo lógico (Redis + WebSocket) mientras el formulario está abierto: el
     usuario A lo obtiene al abrir, se renueva con latidos, caduca si se va y se libera
     al guardar o cancelar. B puede consultar pero ve «en edición» sin saber quién.
  2) Control de versión al guardar (ModeloVersionado.guardar_versionado: SELECT ...
     FOR UPDATE + comparación de versión en una transacción de PostgreSQL), para que
     nunca se sobrescriban cambios por accidente aunque fallara el bloqueo.
"""
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views import View

from core.models import ConflictoVersion

from . import bloqueos, recursos

MENSAJE_BLOQUEADO = _("Este registro se está modificando en este momento. Puedes consultarlo, pero no editarlo "
                      "hasta que quede libre.")
MENSAJE_CONFLICTO = _("Otro usuario ha guardado cambios en este registro mientras lo editabas. Cancela y vuelve "
                      "a abrirlo para ver los datos actuales.")


class FormularioVersionado(forms.ModelForm):
    """Lleva la versión que el usuario cargó (campo oculto)."""

    version_leida = forms.IntegerField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and not self.is_bound:
            self.initial["version_leida"] = self.instance.version


class VistaEdicionBloqueada(View):
    recurso = None          # nombre registrado en edicion.recursos
    form_class = None
    template_name = "edicion/formulario.html"
    titulo = ""

    # --- a implementar / ajustar ------------------------------------------
    def url_detalle(self, objeto):
        return objeto.get_absolute_url()

    def get_form_kwargs(self, request, objeto):
        return {}

    def antes_de_guardar(self, request, objeto, form):
        """Último ajuste del objeto antes de guardar (p. ej. asignar_nodo)."""

    def despues_de_guardar(self, request, objeto, form):
        """Tras guardar con éxito (p. ej. registrar movimientos en el histórico)."""

    def contexto_extra(self, request, objeto):
        return {}

    # --- flujo -----------------------------------------------------------------
    def get_objeto(self, request, pk):
        recurso = recursos.obtener(self.recurso)
        if not request.user.puede(recurso.modulo, "editar"):
            raise PermissionDenied
        return get_object_or_404(recurso.queryset(request.user, request.empresa), pk=pk)

    def render_form(self, request, objeto, form, token):
        ctx = {"objeto": objeto, "form": form, "bloqueo_token": token, "recurso": self.recurso,
               "titulo": self.titulo or str(objeto), "url_cancelar": self.url_detalle(objeto)}
        ctx.update(self.contexto_extra(request, objeto))
        return render(request, self.template_name, ctx)

    def get(self, request, pk):
        objeto = self.get_objeto(request, pk)
        adquirido, _info = bloqueos.adquirir(self.recurso, objeto.pk, request.user)
        if not adquirido:
            messages.warning(request, MENSAJE_BLOQUEADO)
            return redirect(self.url_detalle(objeto))
        form = self.form_class(instance=objeto, **self.get_form_kwargs(request, objeto))
        return self.render_form(request, objeto, form, _info.token)

    def post(self, request, pk):
        objeto = self.get_objeto(request, pk)
        token = request.POST.get("bloqueo_token", "")
        if "cancelar" in request.POST:
            bloqueos.liberar(self.recurso, objeto.pk, token)
            messages.info(request, _("Edición cancelada."))
            return redirect(self.url_detalle(objeto))
        if not bloqueos.asegurar(self.recurso, objeto.pk, token, request.user):
            messages.error(request, _("Se ha perdido el bloqueo de edición y no se han guardado los cambios. ")
                           + MENSAJE_BLOQUEADO)
            return redirect(self.url_detalle(objeto))
        form = self.form_class(request.POST, request.FILES, instance=objeto, **self.get_form_kwargs(request, objeto))
        if form.is_valid():
            obj = form.save(commit=False)
            self.antes_de_guardar(request, obj, form)
            try:
                obj.guardar_versionado(form.cleaned_data.get("version_leida"), usuario=request.user)
                form.save_m2m()
            except ConflictoVersion:
                form.add_error(None, MENSAJE_CONFLICTO)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                self.despues_de_guardar(request, obj, form)
                bloqueos.liberar(self.recurso, objeto.pk, token)
                messages.success(request, _("Cambios guardados."))
                return redirect(self.url_detalle(obj))
        return self.render_form(request, objeto, form, token)
