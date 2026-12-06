#!/bin/sh
# GesZoo · arranque de los servicios que usan la imagen de la aplicación.
set -e
cd /app

case "$1" in
  migrar)
    # Servicio «migrar» (BD_ROL=migrador): aplica las migraciones como propietario de las
    # tablas y deja al rol de la aplicación solo los privilegios que necesita.
    python manage.py migrate --noinput
    python manage.py privilegios_bd
    ;;
  web)
    python manage.py collectstatic --noinput --verbosity 0
    python manage.py inicializar
    # Todo el tráfico interno va cifrado: Daphne sirve HTTPS con el certificado de la CA
    # interna (el Caddy de la app valida contra ca.crt). DAPHNE_TLS=false solo en desarrollo.
    if [ "${DAPHNE_TLS:-true}" = "true" ]; then
      echo "[web] Daphne con TLS en :8000"
      exec daphne -e ssl:8000:privateKey=/certs/web.key:certKey=/certs/web.crt \
           --proxy-headers --access-log - geszoo.asgi:application
    else
      exec daphne -b 0.0.0.0 -p 8000 --proxy-headers --access-log - geszoo.asgi:application
    fi
    ;;
  tareas)
    # Worker de Celery (hoja diaria, alertas, generación de calendarios...).
    exec celery -A geszoo worker --loglevel "${CELERY_LOG:-info}" \
         --concurrency "${CELERY_CONCURRENCIA:-2}" --without-gossip --without-mingle
    ;;
  planificador)
    # Celery beat: tareas periódicas (CELERY_BEAT_SCHEDULE en settings). El fichero de
    # estado vive en /tmp: el calendario es estático, no hace falta persistirlo.
    exec celery -A geszoo beat --loglevel "${CELERY_LOG:-info}" --schedule /tmp/celerybeat-schedule
    ;;
  *)
    exec "$@"
    ;;
esac
