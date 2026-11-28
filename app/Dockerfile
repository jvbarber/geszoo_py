# GesZoo · imagen de la aplicación (web, migrar, tareas, planificador y certs).
FROM python:3.14-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=geszoo.settings

# gettext: compilar traducciones; libpq no hace falta (psycopg[binary] la incluye).
RUN apt-get update \
 && apt-get install -y --no-install-recommends gettext ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system app && useradd --system --gid app --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=app:app . .
# Compila las traducciones (.po -> .mo) en la imagen: castellano, valencià e inglés.
RUN DJANGO_SECRET_KEY=compilar GESZOO_TESTS=1 python manage.py compilemessages --verbosity 0 \
 && chmod +x /app/docker/entrypoint.sh \
 && mkdir -p /app/staticfiles /app/media /app/logs \
 && chown -R app:app /app/staticfiles /app/media /app/logs

USER app
EXPOSE 8000
CMD ["/app/docker/entrypoint.sh", "web"]
