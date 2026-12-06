#!/usr/bin/env bash
# Genera las migraciones de Django con la imagen de la app (sin BD) para commitearlas.
#   bash scripts/migraciones.sh            # makemigrations
#   bash scripts/migraciones.sh --check    # falla si faltan migraciones (CI)
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose build certs >/dev/null
docker run --rm --network none -u "$(id -u):$(id -g)" -v "$PWD/app:/app" -w /app \
  -e DJANGO_SECRET_KEY=solo-migraciones -e GESZOO_TESTS=1 \
  geszoo-app:latest python manage.py makemigrations "$@"
