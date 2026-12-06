#!/usr/bin/env bash
# Actualiza los catálogos de traducción (valencià «ca» e inglés «en») con la imagen de la
# app, que trae gettext:  bash scripts/i18n.sh    → edita app/locale/*/LC_MESSAGES/django.po
# y vuelve a ejecutarlo con --compilar para generar los .mo antes de commitear.
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose build certs >/dev/null
ORDEN=(python manage.py makemessages -l ca -l en --no-obsolete -i "staticfiles/*" -i "media/*")
[ "${1:-}" = "--compilar" ] && ORDEN=(python manage.py compilemessages)
docker run --rm --network none -u "$(id -u):$(id -g)" -v "$PWD/app:/app" -w /app \
  -e DJANGO_SECRET_KEY=i18n -e GESZOO_TESTS=1 geszoo-app:latest "${ORDEN[@]}"
