"""
Concede al rol de la aplicación los privilegios mínimos sobre las tablas (auditoría A3).

Lo ejecuta el servicio «migrar» justo después de «migrate», con el rol migrador (que
actúa como propietario de las tablas). Es idempotente:

  - SELECT, INSERT, UPDATE y DELETE sobre todas las tablas, y USAGE/SELECT sobre las
    secuencias. Nunca TRUNCATE, REFERENCES, TRIGGER ni DDL.
  - En las tablas de solo inserción (auditoría, aceptaciones, textos versionados...)
    quita UPDATE y DELETE: la inmutabilidad deja de depender solo del ORM, porque
    QuerySet.update()/delete() o una inyección SQL ya no pueden alterarlas. Solo se
    permite actualizar las columnas que Django pone a NULL al borrar el objeto al que
    apuntan (on_delete=SET_NULL) y las que se anonimizan por RGPD, y borrar filas cuando
    el padre se borra en cascada (on_delete=CASCADE).

Sin DB_APP_USER (desarrollo, tests, o una instalación aún sin roles separados) no hace
nada.
"""
import os

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import connection, models

from core.privilegios_bd import SOLO_INSERCION


def reglas_solo_insercion():
    """[(tabla, columnas_actualizables, puede_borrar)] de las tablas de solo inserción."""
    reglas = []
    for etiqueta, extra in SOLO_INSERCION.items():
        modelo = apps.get_model(etiqueta)
        fks = [f for f in modelo._meta.fields if isinstance(f, models.ForeignKey)]
        columnas = sorted({f.column for f in fks if f.remote_field.on_delete is models.SET_NULL}
                          | {modelo._meta.get_field(c).column for c in extra})
        borrar = any(f.remote_field.on_delete is models.CASCADE for f in fks)
        reglas.append((modelo._meta.db_table, columnas, borrar))
    return reglas


class Command(BaseCommand):
    help = "Privilegios mínimos del rol de la aplicación sobre las tablas (tras migrate)."

    def handle(self, *args, **opciones):
        app = os.environ.get("DB_APP_USER", "").strip()
        if not app:
            self.stdout.write("DB_APP_USER no definido: sin roles separados, no se cambia nada.")
            return
        q = connection.ops.quote_name
        rol = q(app)
        with connection.cursor() as c:
            c.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {rol}")
            c.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {rol}")
            c.execute(f"REVOKE TRUNCATE, REFERENCES, TRIGGER ON ALL TABLES IN SCHEMA public FROM {rol}")
            for tabla, columnas, borrar in reglas_solo_insercion():
                t = q(tabla)
                c.execute(f"REVOKE UPDATE, DELETE ON {t} FROM {rol}")
                if columnas:
                    c.execute(f"GRANT UPDATE ({', '.join(q(col) for col in columnas)}) ON {t} TO {rol}")
                if borrar:
                    c.execute(f"GRANT DELETE ON {t} TO {rol}")
                self.stdout.write(f"  solo inserción: {tabla}"
                                  + (f" (UPDATE solo de {', '.join(columnas)})" if columnas else "")
                                  + (" (DELETE en cascada)" if borrar else ""))
        self.stdout.write(self.style.SUCCESS(f"Privilegios de {app} aplicados."))
