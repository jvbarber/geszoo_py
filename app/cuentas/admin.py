"""Administración técnica (/admin-tecnico/): solo para el administrador global."""
from django.contrib import admin

from .models import AmbitoUsuario, CambioPermiso, EventoAuditoria, ExcepcionPermiso, Permiso, Rol, Usuario


class AmbitoInline(admin.TabularInline):
    model = AmbitoUsuario
    extra = 0
    fields = ("nivel", "empresa", "sede", "division", "departamento", "equipo")


class ExcepcionInline(admin.TabularInline):
    model = ExcepcionPermiso
    fk_name = "usuario"
    extra = 0
    fields = ("permiso", "tipo", "motivo")


@admin.register(Usuario)
class UsuarioAdmin(admin.ModelAdmin):
    list_display = ("email", "nombre", "apellidos", "empresa", "es_admin_global", "es_admin_empresa", "is_active")
    list_filter = ("empresa", "es_admin_global", "es_admin_empresa", "is_active")
    search_fields = ("email", "nombre", "apellidos")
    exclude = ("password", "user_permissions", "groups")
    inlines = [AmbitoInline, ExcepcionInline]


@admin.register(Rol)
class RolAdmin(admin.ModelAdmin):
    list_display = ("nombre", "empresa", "activo")
    list_filter = ("empresa", "activo")
    filter_horizontal = ("permisos",)


@admin.register(Permiso)
class PermisoAdmin(admin.ModelAdmin):
    list_display = ("codigo", "descripcion", "activo")
    list_filter = ("modulo", "activo")

    def has_add_permission(self, request):
        return False


@admin.register(EventoAuditoria, CambioPermiso)
class SoloLecturaAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
