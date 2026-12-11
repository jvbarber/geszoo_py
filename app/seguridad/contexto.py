"""Petición en curso, accesible desde señales y servicios que no la reciben (ASGI: un
contexto por petición)."""
import contextvars

peticion_actual = contextvars.ContextVar("peticion_actual", default=None)
# Desactiva la auditoría automática de modelos (p. ej. al generar datos ficticios).
auditoria_desactivada = contextvars.ContextVar("auditoria_desactivada", default=False)
