"""
Catálogo de permisos de GesZoo: «módulo.acción».

Las acciones genéricas (ver / editar / borrar / crear) cubren «sólo lectura», «escritura»
y «borrado»; las de creación por módulo cubren «creación de individuos, ubicaciones,
dietas, fichas médicas», y el resto de módulos siguen el mismo patrón. Un módulo nuevo
solo tiene que añadirse aquí: `inicializar` sincroniza la tabla en cada arranque.
"""
from django.utils.translation import gettext_lazy as _

ACCIONES = {
    "ver": _("Consultar"),
    "crear": _("Crear"),
    "editar": _("Modificar"),
    "borrar": _("Borrar"),
}

# módulo -> (nombre, acciones que admite)
MODULOS = {
    "individuos": (_("Individuos"), ("ver", "crear", "editar", "borrar")),
    "fichas_medicas": (_("Fichas médicas y salud"), ("ver", "crear", "editar", "borrar")),
    "medicacion": (_("Medicación y suplementación"), ("ver", "crear", "editar", "borrar")),
    "dietas": (_("Dietas"), ("ver", "crear", "editar", "borrar")),
    "alimentacion": (_("Diario de alimentación"), ("ver", "crear", "editar", "borrar")),
    "peso": (_("Control de peso"), ("ver", "crear", "editar", "borrar")),
    "diario": (_("Diario de entrenos y actividades"), ("ver", "crear", "editar", "borrar")),
    "diario_config": (_("Configuración del diario (supervisores)"), ("ver", "editar")),
    "personal": (_("Personal de los equipos"), ("ver", "crear", "editar", "borrar")),
    "enriquecimiento": (_("Enriquecimiento ambiental"), ("ver", "crear", "editar", "borrar")),
    "ubicaciones": (_("Instalaciones y ubicaciones"), ("ver", "crear", "editar", "borrar")),
    "controles": (_("Controles de instalaciones"), ("ver", "crear", "editar", "borrar")),
    "almacenes": (_("Almacenes y movimientos de alimento"), ("ver", "crear", "editar", "borrar")),
    "catalogos": (_("Catálogos (especies, alimentos, medicamentos...)"), ("ver", "crear", "editar", "borrar")),
    "organizacion": (_("Organigrama de la empresa"), ("ver", "crear", "editar", "borrar")),
    "usuarios": (_("Usuarios"), ("ver", "crear", "editar", "borrar")),
    "roles": (_("Roles y permisos"), ("ver", "crear", "editar", "borrar")),
    "seguridad": (_("Seguridad: accesos, sesiones, auditoría y avisos"), ("ver", "editar")),
}


def codigos():
    return [f"{m}.{a}" for m, (_n, acciones) in MODULOS.items() for a in acciones]


def sincronizar_permisos():
    """Crea o actualiza los permisos del catálogo y desactiva los que ya no existen."""
    from .models import Permiso

    vigentes = set()
    for orden_m, (modulo, (nombre, acciones)) in enumerate(MODULOS.items()):
        for orden_a, accion in enumerate(acciones):
            codigo = f"{modulo}.{accion}"
            vigentes.add(codigo)
            Permiso.objects.update_or_create(
                codigo=codigo,
                defaults={
                    "modulo": modulo,
                    "accion": accion,
                    "descripcion": f"{nombre} · {ACCIONES[accion]}",
                    "orden": orden_m * 10 + orden_a,
                    "activo": True,
                },
            )
    Permiso.objects.exclude(codigo__in=vigentes).update(activo=False)
    return len(vigentes)
