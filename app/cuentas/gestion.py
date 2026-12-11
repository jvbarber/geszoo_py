"""
Gestión de usuarios y roles (pantallas de la aplicación, no del admin técnico).

Reglas:
  - El superadministrador gestiona todo. Solo él activa/desactiva el segundo factor de
    un usuario y crea roles globales (plantilla).
  - Con «usuarios.*» / «roles.*» se gestionan los de la propia empresa, sin poder dar a
    nadie (ni a un rol) permisos que el propio gestor no tenga.
  - Todo cambio de roles, ámbitos, excepciones y segundo factor queda en CambioPermiso.
"""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from core.forms import EstiloTabler
from core.tablas import Columna, TablaRemota
from organizacion.models import NIVELES, Empresa

from . import ambito
from .catalogo import ACCIONES, MODULOS
from .models import AmbitoUsuario, AsignacionRol, CambioPermiso, ExcepcionPermiso, Permiso, Rol, Usuario


def _empresa_gestion(request):
    if request.user.es_admin_global:
        return request.empresa
    return request.user.empresa


def _roles_asignables(request, empresa):
    qs = Rol.objects.filter(activo=True).filter(Q(empresa__isnull=True) | Q(empresa=empresa)).prefetch_related(
        "permisos")
    if request.user.es_admin_global or request.user.es_admin_empresa:
        return qs
    mios = request.user.permisos_efectivos()
    return [r for r in qs if {p.codigo for p in r.permisos.all()} <= mios]


def _opciones_nodo(usuario, empresa):
    opciones = [("empresa:0", _("Toda la empresa"))] if (usuario.es_admin_global or
                                                            ambito.ve_toda_la_empresa(usuario)) else []
    for nivel in ("sede", "division", "departamento", "equipo"):
        modelo = NIVELES[nivel]
        for n in ambito.nodos_permitidos(usuario, modelo, empresa):
            texto = n.ruta if nivel == "equipo" else str(n)
            opciones.append((f"{nivel}:{n.pk}", f"{modelo._meta.verbose_name.capitalize()}: {texto}"))
    return opciones


class UsuarioForm(EstiloTabler, forms.ModelForm):
    roles_elegidos = forms.MultipleChoiceField(label=gettext_lazy("Roles"), required=False,
                                               widget=forms.CheckboxSelectMultiple)
    ambitos_elegidos = forms.MultipleChoiceField(label=gettext_lazy("Ámbito de acceso"), required=False,
                                                 widget=forms.SelectMultiple(attrs={"size": 8}),
                                                 help_text=gettext_lazy("Qué datos ve: puede tener varios."))

    class Meta:
        model = Usuario
        fields = ["email", "nombre", "apellidos", "idioma", "empresa", "is_active", "es_admin_empresa",
                  "mfa_obligatorio"]

    def __init__(self, *args, request=None, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request, self.empresa_gestion = request, empresa
        gestor = request.user
        # La empresa la fija la sesión del gestor (no el formulario), salvo que el
        # superadministrador esté en la vista global: entonces la elige en el campo.
        if empresa is not None and not self.instance.es_admin_global:
            self.instance.empresa = empresa
        if not gestor.es_admin_global:
            del self.fields["mfa_obligatorio"]
        if not (gestor.es_admin_global or gestor.es_admin_empresa):
            del self.fields["es_admin_empresa"]
        if gestor.es_admin_global and empresa is None:
            self.fields["empresa"].queryset = Empresa.objects.filter(activa=True)
            self.fields["empresa"].required = True
        else:
            del self.fields["empresa"]
        self.roles = _roles_asignables(request, empresa or self.instance.empresa)
        self.fields["roles_elegidos"].choices = [(r.pk, str(r)) for r in self.roles]
        self.fields["ambitos_elegidos"].choices = _opciones_nodo(gestor, empresa or self.instance.empresa)
        self.fields["ambitos_elegidos"].widget.attrs["class"] = "form-select"
        if self.instance.pk:
            self.initial["roles_elegidos"] = [str(pk) for pk in self.instance.roles.values_list("pk", flat=True)]
            self.initial["ambitos_elegidos"] = [f"{a.nivel}:{a.nodo_id if a.nivel != 'empresa' else 0}"
                                                for a in self.instance.ambitos.all()]

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if Usuario.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("Ya existe un usuario con ese correo."))
        return email


class ListaUsuarios(TablaRemota):
    modelo = Usuario
    modulo = "usuarios"
    titulo = gettext_lazy("Usuarios")
    relacionados = ("empresa",)
    orden_defecto = ("nombre",)
    url_nuevo = "cuentas:nuevo_usuario"
    columnas = [
        Columna("email", gettext_lazy("Correo"), prioridad=0, enlace=lambda o: reverse("cuentas:usuario", args=[o.pk])),
        Columna("nombre", gettext_lazy("Nombre"), valor=lambda o: o.nombre_mostrar, prioridad=0),
        Columna("empresa__nombre", gettext_lazy("Empresa")),
        Columna("roles__nombre", gettext_lazy("Roles"), orden=False,
                valor=lambda o: ", ".join(r.nombre for r in o.roles.all()) or (_("Administrador") if
                                                                                 o.es_admin_empresa else "")),
        Columna("mfa_obligatorio", gettext_lazy("2FA"), "bool", valor=lambda o: o.requiere_mfa),
        Columna("is_active", gettext_lazy("Activo"), "bool"),
        Columna("last_login", gettext_lazy("Último acceso"), "fechahora"),
    ]

    def base(self, request):
        qs = Usuario.objects.select_related("empresa").prefetch_related("roles")
        empresa = _empresa_gestion(request)
        if request.user.es_admin_global:
            return qs.filter(empresa=empresa) if empresa else qs
        return qs.filter(empresa=empresa, es_admin_global=False)

    def contexto(self, request):
        if request.user.tiene("roles.ver"):
            return {"acciones_extra": [{"url": reverse("cuentas:roles"), "texto": _("Roles"), "icono": "ti-id-badge"}]}
        return {}


def _registrar(request, afectado, accion, **detalle):
    CambioPermiso.objects.create(afectado=afectado, empresa=afectado.empresa, accion=accion, detalle=detalle,
                                 autor=request.user)
    from seguridad.avisos import avisar

    avisar("cambio_permisos", _("Cambio de permisos de %(u)s") % {"u": afectado.email},
           _("%(autor)s ha hecho «%(accion)s» sobre %(u)s.\nDetalle: %(d)s") % {
               "autor": request.user.email, "accion": accion, "u": afectado.email, "d": detalle or "—"},
           empresa=afectado.empresa)


@login_required
def usuario(request, pk=None):
    gestor = request.user
    if not gestor.tiene("usuarios.editar" if pk else "usuarios.crear"):
        raise PermissionDenied
    empresa = _empresa_gestion(request)
    obj = None
    if pk:
        qs = Usuario.objects.all() if gestor.es_admin_global else Usuario.objects.filter(
            empresa=gestor.empresa, es_admin_global=False)
        obj = get_object_or_404(qs, pk=pk)
        if obj.es_admin_global and obj != gestor:
            raise PermissionDenied
        empresa = obj.empresa
    form = UsuarioForm(request.POST or None, instance=obj, request=request, empresa=empresa)
    excepciones = obj.excepciones.select_related("permiso") if obj else []
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            u = form.save(commit=False)
            nuevo = u.pk is None
            if not gestor.es_admin_global:
                u.empresa = gestor.empresa
            elif empresa is not None:
                u.empresa = empresa
            mfa_antes = bool(obj and Usuario.objects.get(pk=obj.pk).mfa_obligatorio)
            if nuevo:
                u.set_unusable_password()
            u.save()
            if gestor.es_admin_global and mfa_antes != u.mfa_obligatorio:
                _registrar(request, u, "mfa_activado" if u.mfa_obligatorio else "mfa_desactivado")
                if not u.mfa_obligatorio and not u.es_admin_global:
                    from django_otp.plugins.otp_static.models import StaticDevice
                    from django_otp.plugins.otp_totp.models import TOTPDevice

                    TOTPDevice.objects.filter(user=u).delete()
                    StaticDevice.objects.filter(user=u).delete()
            # Roles
            asignables = {str(r.pk): r for r in form.roles}
            elegidos = set(form.cleaned_data["roles_elegidos"])
            actuales = set(str(pk) for pk in AsignacionRol.objects.filter(usuario=u).values_list("rol_id", flat=True))
            for pk_rol in elegidos - actuales:
                if pk_rol in asignables:
                    AsignacionRol.objects.create(usuario=u, rol=asignables[pk_rol], asignado_por=gestor)
                    _registrar(request, u, "rol_asignado", rol=asignables[pk_rol].nombre)
            for pk_rol in (actuales - elegidos) & set(asignables):
                AsignacionRol.objects.filter(usuario=u, rol_id=pk_rol).delete()
                _registrar(request, u, "rol_retirado", rol=asignables[pk_rol].nombre)
            # Ámbitos
            validos = dict(form.fields["ambitos_elegidos"].choices)
            pedidos = {a for a in form.cleaned_data["ambitos_elegidos"] if a in validos}
            antes = set(form.initial.get("ambitos_elegidos", []))
            if pedidos != antes:
                u.ambitos.all().delete()
                for valor in pedidos:
                    nivel, nodo = valor.split(":")
                    a = AmbitoUsuario(usuario=u, nivel=nivel, empresa=u.empresa)
                    if nivel != "empresa":
                        setattr(a, f"{nivel}_id", int(nodo))
                    a.full_clean()
                    a.save()
                _registrar(request, u, "ambitos", antes=sorted(antes), ahora=sorted(pedidos))
            # Excepciones de permisos (granulares)
            if gestor.tiene("roles.editar"):
                mios = gestor.permisos_efectivos()
                for codigo in request.POST.getlist("excepcion_borrar"):
                    ExcepcionPermiso.objects.filter(usuario=u, permiso__codigo=codigo).delete()
                    _registrar(request, u, "excepcion_retirada", permiso=codigo)
                codigo, tipo = request.POST.get("excepcion_permiso"), request.POST.get("excepcion_tipo")
                if codigo and tipo in ("conceder", "denegar") and (codigo in mios or tipo == "denegar"):
                    permiso = Permiso.objects.filter(codigo=codigo, activo=True).first()
                    if permiso:
                        ExcepcionPermiso.objects.update_or_create(
                            usuario=u, permiso=permiso,
                            defaults={"tipo": tipo, "motivo": request.POST.get("excepcion_motivo", "")[:250],
                                      "creado_por": gestor})
                        _registrar(request, u, "excepcion", permiso=codigo, tipo=tipo)
        if nuevo:
            from seguridad.avisos import avisar

            avisar("nuevo_usuario", _("Nuevo usuario: %(u)s") % {"u": u.email},
                   _("%(autor)s ha dado de alta a %(u)s (%(n)s) en %(e)s.") % {
                       "autor": gestor.email, "u": u.email, "n": u.nombre_mostrar, "e": u.empresa or "—"},
                   empresa=u.empresa)
        if not u.is_active:
            from seguridad.sesiones import cerrar_sesiones_usuario

            cerrar_sesiones_usuario(u)   # una cuenta desactivada no conserva sesiones abiertas
        if (nuevo or request.POST.get("enviar_enlace")) and u.is_active:
            from .auditoria import enviar_enlace_contrasena

            enviar_enlace_contrasena(request, u)
            messages.info(request, _("Se ha enviado a %(email)s un enlace para crear la contraseña.") %
                          {"email": u.email})
        messages.success(request, _("Usuario guardado."))
        return redirect("cuentas:usuario", pk=u.pk)
    permisos = Permiso.objects.filter(activo=True)
    seguridad = None
    if obj and (gestor.es_admin_global or gestor.tiene("seguridad.ver")):
        from seguridad import sesiones as ses
        from seguridad.accesos import bloqueo_activo
        from seguridad.models import RegistroAcceso, SesionActiva, describir_navegador, icono_dispositivo

        abiertas = ses.vivas(SesionActiva.objects.filter(usuario=obj))
        for s in abiertas:
            s.icono = icono_dispositivo(s.user_agent)
        seguridad = {"bloqueo": bloqueo_activo(obj), "sesiones": abiertas,
                     "accesos": RegistroAcceso.objects.filter(usuario=obj)[:8],
                     "puede_editar": gestor.es_admin_global or gestor.tiene("seguridad.editar")}
    return render(request, "cuentas/usuario.html", {
        "seguridad": seguridad,
        "form": form, "obj": obj, "excepciones": excepciones, "permisos_catalogo": permisos,
        "efectivos": sorted(obj.permisos_efectivos()) if obj else [],
        "cambios": CambioPermiso.objects.filter(afectado=obj).select_related("autor")[:30] if obj else []})


# --- Roles -------------------------------------------------------------------------
class ListaRoles(TablaRemota):
    modelo = Rol
    modulo = "roles"
    titulo = gettext_lazy("Roles")
    relacionados = ("empresa",)
    orden_defecto = ("nombre",)
    url_nuevo = "cuentas:nuevo_rol"
    columnas = [
        Columna("nombre", gettext_lazy("Rol"), prioridad=0, enlace=lambda o: reverse("cuentas:rol", args=[o.pk])),
        Columna("empresa__nombre", gettext_lazy("Ámbito"), valor=lambda o: o.empresa or _("Global (plantilla)")),
        Columna("descripcion", gettext_lazy("Descripción")),
        Columna("activo", gettext_lazy("Activo"), "bool"),
    ]

    def base(self, request):
        empresa = _empresa_gestion(request)
        qs = Rol.objects.select_related("empresa")
        if request.user.es_admin_global and empresa is None:
            return qs
        return qs.filter(Q(empresa__isnull=True) | Q(empresa=empresa))


class RolForm(EstiloTabler, forms.ModelForm):
    class Meta:
        model = Rol
        fields = ["nombre", "descripcion", "activo"]


@login_required
def rol(request, pk=None):
    gestor = request.user
    if not gestor.tiene("roles.editar" if pk else "roles.crear"):
        raise PermissionDenied
    empresa = _empresa_gestion(request)
    obj = get_object_or_404(Rol, pk=pk) if pk else None
    if obj and (obj.es_global and not gestor.es_admin_global or
                obj.empresa_id and not gestor.es_admin_global and obj.empresa_id != gestor.empresa_id):
        raise PermissionDenied
    form = RolForm(request.POST or None, instance=obj)
    mios = gestor.permisos_efectivos()
    elegibles = set(mios) if not gestor.es_admin_global else {p.codigo for p in Permiso.objects.filter(activo=True)}
    if request.method == "POST" and form.is_valid():
        r = form.save(commit=False)
        if obj is None:
            r.empresa = None if (gestor.es_admin_global and empresa is None) else empresa or gestor.empresa
        r.save()
        pedidos = set(request.POST.getlist("permisos")) & elegibles
        # Los permisos que el gestor no tiene y el rol ya tenía se conservan (no puede tocarlos).
        conservados = {p.codigo for p in r.permisos.all()} - elegibles
        r.permisos.set(Permiso.objects.filter(codigo__in=pedidos | conservados))
        CambioPermiso.objects.create(rol=r, empresa=r.empresa, accion="rol_guardado",
                                     detalle={"permisos": sorted(pedidos | conservados)}, autor=gestor)
        for u in r.usuarios.all():
            u.olvidar_permisos()
        messages.success(request, _("Rol guardado."))
        return redirect("cuentas:rol", pk=r.pk)
    marcados = {p.codigo for p in obj.permisos.all()} if obj else set()
    matriz = [{"modulo": m, "nombre": nombre,
               "celdas": [{"codigo": f"{m}.{a}", "accion": a, "existe": a in acciones,
                           "marcado": f"{m}.{a}" in marcados, "editable": f"{m}.{a}" in elegibles}
                          for a in ACCIONES]} for m, (nombre, acciones) in MODULOS.items()]
    return render(request, "cuentas/rol.html", {"form": form, "obj": obj, "matriz": matriz,
                                                "acciones": list(ACCIONES.values())})
