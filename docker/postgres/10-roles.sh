#!/bin/sh
# Solo la primera vez que se crea la base (docker-entrypoint-initdb.d): crea los roles con
# el mínimo privilegio (scripts/roles-bd.sql). En una base ya existente no se ejecuta: ahí
# se usa scripts/roles-bd.sh. Sin DB_APP_USER (instalación sin roles separados) no hace nada.
set -eu
if [ -z "${DB_APP_USER:-}" ]; then
  echo "[roles] DB_APP_USER no definido: sin roles separados."
  exit 0
fi
: "${DB_PROPIETARIO:?Falta DB_PROPIETARIO}" "${DB_MIGRADOR_USER:?Falta DB_MIGRADOR_USER}" "${DB_LECTURA_USER:?Falta DB_LECTURA_USER}"
ROLES_APP_CLAVE="${DB_APP_PASSWORD:-}" ROLES_MIGRADOR_CLAVE="${DB_MIGRADOR_PASSWORD:-}" \
psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  -v db="$POSTGRES_DB" -v propietario="$DB_PROPIETARIO" -v app="$DB_APP_USER" \
  -v migrador="$DB_MIGRADOR_USER" -v lectura="$DB_LECTURA_USER" \
  -v extensiones="${DB_EXTENSIONES:-}" -v openbao_admin="" \
  -f /roles/roles-bd.sql
echo "[roles] Roles creados: $DB_APP_USER (app), $DB_MIGRADOR_USER (migraciones), $DB_LECTURA_USER (lectura)."
