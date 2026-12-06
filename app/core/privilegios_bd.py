"""Tablas de solo inserción (ver core/management/commands/privilegios_bd.py).

«app.Modelo» -> columnas que sí se pueden actualizar además de las FK SET_NULL.
Un modelo inmutable nuevo (save()/delete() lo impiden) debe añadirse aquí.
"""
SOLO_INSERCION = {
    "core.HistorialCambio": [],
    "cuentas.EventoAuditoria": [],
    "cuentas.CambioPermiso": [],
}
