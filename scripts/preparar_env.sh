#!/usr/bin/env bash
# Crea .env a partir de .env.example con secretos aleatorios (no sobrescribe uno existente).
#   DOMAIN=geszoo.polsatecles.com bash scripts/preparar_env.sh
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] && { echo ".env ya existe: no se toca." >&2; exit 1; }
aleatorio() { python3 -c "import secrets;print(secrets.token_urlsafe($1))"; }
sed -e "s|^DOMAIN=.*|DOMAIN=${DOMAIN:-geszoo.polsatecles.com}|" \
    -e "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$(aleatorio 50)|" \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(aleatorio 32)|" \
    -e "s|^DB_APP_PASSWORD=.*|DB_APP_PASSWORD=$(aleatorio 32)|" \
    -e "s|^DB_MIGRADOR_PASSWORD=.*|DB_MIGRADOR_PASSWORD=$(aleatorio 32)|" \
    -e "s|^REDIS_PASSWORD=.*|REDIS_PASSWORD=$(aleatorio 32)|" \
    .env.example > .env
chmod 600 .env
echo "Creado .env (permisos 600). Completa EMAIL_HOST_PASSWORD y GESZOO_ADMIN_* antes del primer arranque."
