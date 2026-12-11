"""
Auditoría automática de altas, cambios y borrados de datos.

Todo modelo de las aplicaciones de GesZoo queda auditado salvo los de EXCLUIDOS (con su
motivo): así un módulo nuevo se audita sin que nadie tenga que acordarse. Cada evento
dice quién (usuario de la petición en curso), qué modelo, qué fila y QUÉ CAMPOS cambiaron
(solo los nombres: los valores de cada versión de los datos maestros ya están en
core.HistorialCambio). Las cargas masivas con bulk_create no pasan por aquí.
"""
from django.db.models.signals import post_delete, post_save, pre_save

from .contexto import auditoria_desactivada

APPS_GESZOO = {"core", "organizacion", "cuentas", "edicion", "instalaciones", "individuos", "alimentacion", "salud",
               "diario", "enriquecimiento", "almacenes", "seguridad", "api"}

_TRAZA = "Ya es una traza inmutable o un índice técnico."
_HIJO = "Líneas de un registro que ya se audita (la sesión, la dieta, el control…)."
EXCLUIDOS = {
    "core.HistorialCambio": _TRAZA,
    "cuentas.EventoAuditoria": _TRAZA,
    "cuentas.CambioPermiso": _TRAZA,
    "cuentas.Permiso": "Catálogo generado por el código en cada arranque.",
    "seguridad.RegistroAcceso": _TRAZA,
    "seguridad.SesionActiva": _TRAZA,
    "seguridad.BloqueoCuenta": "Eventos propios de bloqueo y desbloqueo.",
    "seguridad.RegistroError": "Registro técnico; los cambios de estado se auditan aparte.",
    "api.LlamadaAPI": _TRAZA,
    "diario.ValorComportamiento": _HIJO,
    "diario.ParticipanteSesion": _HIJO,
    "diario.ReglaComportamiento": _HIJO,
    "alimentacion.TomaDieta": _HIJO,
    "alimentacion.LineaDieta": _HIJO,
    "instalaciones.ValorControl": _HIJO,
    "alimentacion.RegistroAlimentacion": "Hoja diaria generada en bloque; cada anotación guarda quién la hizo.",
    "salud.AdministracionPauta": "Hoja diaria generada en bloque; cada administración guarda quién la hizo.",
}
# Campos cuyo cambio no merece un evento (marcas automáticas).
CAMPOS_RUIDO = {"last_login", "version", "modificado", "modificado_por", "creado", "creado_por"}


def auditado(sender):
    if sender.__module__ == "__fake__":     # modelos históricos durante las migraciones
        return False
    meta = sender._meta
    return meta.app_label in APPS_GESZOO and meta.label not in EXCLUIDOS and not meta.abstract


def _antes(sender, instance, **kwargs):
    if kwargs.get("raw") or instance.pk is None or auditoria_desactivada.get() or not auditado(sender):
        return
    campos = [f.attname for f in sender._meta.concrete_fields]
    try:
        instance._auditoria_previo = sender._base_manager.filter(pk=instance.pk).values(*campos).first()
    except Exception:  # noqa: BLE001
        instance._auditoria_previo = None


def _despues(sender, instance, created=False, **kwargs):
    if kwargs.get("raw") or auditoria_desactivada.get() or not auditado(sender):
        return
    if created:
        _registrar("alta", sender, instance, {})
        return
    previo = getattr(instance, "_auditoria_previo", None)
    if previo is None:
        return
    cambiados = sorted(f.name for f in sender._meta.concrete_fields
                       if f.attname in previo and previo[f.attname] != getattr(instance, f.attname, None)
                       and f.name not in CAMPOS_RUIDO)
    if cambiados:
        _registrar("cambio", sender, instance, {"campos": cambiados})


def _borrado(sender, instance, **kwargs):
    if auditoria_desactivada.get() or not auditado(sender):
        return
    _registrar("borrado", sender, instance, {"texto": str(instance)[:120]})
    from .contexto import peticion_actual

    request = peticion_actual.get()
    if request is not None and getattr(request, "user", None) is not None and request.user.is_authenticated:
        from .avisos import contar_masivo

        contar_masivo("borrado_masivo", request.user, sender._meta.label)


def _registrar(accion, sender, instance, detalle):
    from cuentas.auditoria import registrar

    empresa = None
    empresa_id = getattr(instance, "empresa_id", None)
    if empresa_id:
        from organizacion.models import Empresa

        empresa = Empresa(pk=empresa_id)
    registrar(f"dato_{accion}", modelo=sender._meta.label, objeto_id=instance.pk or "", detalle=detalle,
              empresa=empresa)


def conectar():
    """Una conexión por modelo auditado (no global): así los modelos excluidos conservan el
    borrado rápido de Django (sin cargar cada fila para enviar señales)."""
    from django.apps import apps

    for modelo in apps.get_models():
        if auditado(modelo):
            uid = modelo._meta.label_lower
            pre_save.connect(_antes, sender=modelo, dispatch_uid=f"gz_auditoria_antes_{uid}")
            post_save.connect(_despues, sender=modelo, dispatch_uid=f"gz_auditoria_despues_{uid}")
            post_delete.connect(_borrado, sender=modelo, dispatch_uid=f"gz_auditoria_borrado_{uid}")
