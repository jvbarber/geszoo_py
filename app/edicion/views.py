"""Bloqueos activos y liberación forzada: solo para el administrador global (soporte)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from cuentas.auditoria import registrar

from . import bloqueos, recursos


def _solo_admin_global(request):
    if not request.user.es_admin_global:
        raise PermissionDenied


@login_required
def activos(request):
    _solo_admin_global(request)
    return render(request, "edicion/activos.html", {"bloqueos": bloqueos.activos()})


@login_required
@require_POST
def forzar_liberacion(request, recurso, pk):
    _solo_admin_global(request)
    if recursos.obtener(recurso) is None:
        raise Http404
    bloqueos.forzar_liberacion(recurso, pk)
    registrar("bloqueo_liberado_admin", request, detalle={"recurso": recurso, "pk": pk})
    messages.success(request, _("Bloqueo liberado."))
    return redirect("edicion:activos")
