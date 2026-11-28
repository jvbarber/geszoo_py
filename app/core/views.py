from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache


@never_cache
def salud(request):
    """Healthcheck de Docker: no toca la BD ni necesita sesión."""
    return HttpResponse("ok", content_type="text/plain")


@login_required
def inicio(request):
    return render(request, "core/inicio.html")


def error_403(request, exception=None):
    return render(request, "errores/403.html", status=403)


def error_404(request, exception=None):
    return render(request, "errores/404.html", status=404)
