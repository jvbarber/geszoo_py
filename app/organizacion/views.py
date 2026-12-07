"""Organigrama: árbol de la empresa, altas y ediciones (con bloqueo y versión)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from cuentas import ambito
from edicion.vistas import VistaEdicionBloqueada

from .forms import NIVELES, EmpresaForm
from .models import Departamento, Division, Empresa, Equipo, Sede


def _empresa_de_trabajo(request):
    """Empresa sobre la que trabaja: la suya o, para el admin global, la elegida."""
    if request.user.es_admin_global:
        empresa = request.empresa
        if empresa is None:
            raise PermissionDenied(_("Elige primero una empresa."))
        return empresa
    return request.user.empresa


@login_required
def arbol(request):
    if not request.user.puede("organizacion", "ver"):
        raise PermissionDenied
    if request.user.es_admin_global and request.empresa is None:
        return redirect("organizacion:empresas")
    empresa = _empresa_de_trabajo(request)
    u = request.user
    sedes = ambito.nodos_permitidos(u, Sede, empresa)
    divisiones = ambito.nodos_permitidos(u, Division, empresa)
    departamentos = ambito.nodos_permitidos(u, Departamento, empresa)
    equipos = ambito.nodos_permitidos(u, Equipo, empresa)
    # Un usuario con ámbito de equipo ve la ruta hasta su equipo aunque no gestione los niveles superiores.
    sedes = Sede.objects.filter(pk__in=sedes.values("pk")) | Sede.objects.filter(pk__in=equipos.values("sede_id"))
    sedes = sedes.distinct().prefetch_related(
        Prefetch("divisiones", queryset=Division.objects.filter(
            pk__in=divisiones.values("pk")) | Division.objects.filter(pk__in=equipos.values("division_id"))),
        Prefetch("divisiones__departamentos", queryset=Departamento.objects.filter(
            pk__in=departamentos.values("pk")) | Departamento.objects.filter(pk__in=equipos.values("departamento_id"))),
        Prefetch("divisiones__departamentos__equipos", queryset=equipos),
    )
    return render(request, "organizacion/arbol.html", {"empresa": empresa, "sedes": sedes})


@login_required
def crear_nodo(request, nivel, padre_id):
    if nivel not in NIVELES or not request.user.puede("organizacion", "crear"):
        raise PermissionDenied
    modelo, form_class, campo_padre, modelo_padre = NIVELES[nivel]
    empresa = _empresa_de_trabajo(request)
    if modelo_padre is Empresa:
        if padre_id != empresa.pk or not (request.user.es_admin_global or ambito.ve_toda_la_empresa(request.user)):
            raise PermissionDenied
        padre = empresa
    else:
        padre = get_object_or_404(ambito.nodos_permitidos(request.user, modelo_padre, empresa), pk=padre_id)
    objeto = modelo(**{campo_padre: padre})
    form = form_class(request.POST or None, instance=objeto)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        setattr(obj, campo_padre, padre)
        obj.guardar_versionado(usuario=request.user)
        messages.success(request, _("Creado correctamente."))
        return redirect("organizacion:arbol")
    return render(request, "organizacion/nodo_form.html", {
        "form": form, "nivel": modelo._meta.verbose_name, "padre": padre,
    })


class EditarNodo(VistaEdicionBloqueada):
    def dispatch(self, request, *args, nivel=None, **kwargs):
        if nivel not in NIVELES:
            raise Http404
        self.recurso = nivel
        self.form_class = NIVELES[nivel][1]
        return super().dispatch(request, *args, **kwargs)

    def get_objeto(self, request, pk):
        if not request.user.puede("organizacion", "editar"):
            raise PermissionDenied
        modelo = NIVELES[self.recurso][0]
        return get_object_or_404(ambito.nodos_permitidos(request.user, modelo, _empresa_de_trabajo(request)), pk=pk)

    def url_detalle(self, objeto):
        return reverse("organizacion:arbol")


# --- Empresas (solo administrador global) -------------------------------------
def _solo_admin_global(request):
    if not request.user.es_admin_global:
        raise PermissionDenied


@login_required
def empresas(request):
    _solo_admin_global(request)
    return render(request, "organizacion/empresas.html", {"empresas": Empresa.objects.all()})


@login_required
def crear_empresa(request):
    _solo_admin_global(request)
    form = EmpresaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        empresa = form.save(commit=False)
        empresa.guardar_versionado(usuario=request.user)
        request.session["empresa_activa"] = empresa.pk
        messages.success(request, _("Empresa creada. Ahora puedes darle sedes y usuarios."))
        return redirect("organizacion:arbol")
    return render(request, "organizacion/nodo_form.html", {"form": form, "nivel": _("empresa"), "padre": None})


class EditarEmpresa(VistaEdicionBloqueada):
    recurso = "empresa"
    form_class = EmpresaForm

    def get_objeto(self, request, pk):
        _solo_admin_global(request)
        return get_object_or_404(Empresa, pk=pk)

    def url_detalle(self, objeto):
        return reverse("organizacion:empresas")


@login_required
@require_POST
def elegir_empresa(request):
    _solo_admin_global(request)
    empresa_id = request.POST.get("empresa") or None
    if empresa_id:
        get_object_or_404(Empresa, pk=empresa_id)
    request.session["empresa_activa"] = int(empresa_id) if empresa_id else None
    return redirect(request.POST.get("next") or "organizacion:arbol")


# --- Personal de los equipos ----------------------------------------------------------
from core.tablas import Columna, TablaRemota  # noqa: E402
from django.utils.translation import gettext_lazy  # noqa: E402

from .forms import PersonalForm  # noqa: E402
from .models import Personal  # noqa: E402


class ListaPersonal(TablaRemota):
    modelo = Personal
    modulo = "personal"
    titulo = gettext_lazy("Personal")
    orden_defecto = ("nombre", "apellidos")
    url_nuevo = "organizacion:nuevo_personal"
    columnas = [
        Columna("nombre", gettext_lazy("Nombre"), prioridad=0, valor=lambda o: o.nombre_completo,
                enlace=lambda o: reverse("organizacion:personal", args=[o.pk])),
        Columna("puesto", gettext_lazy("Puesto")),
        Columna("equipos__nombre", gettext_lazy("Equipos"), orden=False, prioridad=0,
                valor=lambda o: ", ".join(e.nombre for e in o.equipos.all())),
        Columna("usuario__email", gettext_lazy("Usuario")),
        Columna("activo", gettext_lazy("Activo"), "bool"),
    ]

    def base(self, request):
        from diario.servicios import visibles_personal

        return visibles_personal(request.user, request.empresa).prefetch_related("equipos").select_related("usuario")


@login_required
def personal(request, pk=None):
    from diario.servicios import visibles_personal

    if not request.user.puede("personal", "editar" if pk else "crear"):
        raise PermissionDenied
    obj = get_object_or_404(visibles_personal(request.user, request.empresa), pk=pk) if pk else None
    empresa = obj.empresa if obj else _empresa_de_trabajo(request)
    form = PersonalForm(request.POST or None, instance=obj, usuario=request.user, empresa=empresa)
    if request.method == "POST" and form.is_valid():
        p = form.save(commit=False)
        p.empresa = empresa
        try:
            p.guardar_versionado(form.cleaned_data.get("version_leida") if obj else None, usuario=request.user)
        except Exception as exc:  # ConflictoVersion
            from core.models import ConflictoVersion

            if not isinstance(exc, ConflictoVersion):
                raise
            form.add_error(None, _("Otro usuario ha guardado cambios en este registro mientras lo editabas. "
                                   "Cancela y vuelve a abrirlo para ver los datos actuales."))
        else:
            form.save_m2m()
            messages.success(request, _("Guardado correctamente."))
            return redirect("organizacion:lista_personal")
    return render(request, "comun/formulario.html", {
        "form": form, "titulo": obj.nombre_completo if obj else _("Nueva persona"),
        "url_cancelar": reverse("organizacion:lista_personal")})
