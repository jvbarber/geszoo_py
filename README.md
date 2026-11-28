# GesZoo

Gestión de parques e instalaciones zoológicas: individuos (animales), alimentación,
dietas, salud, medicación, entrenamientos, enriquecimiento ambiental, instalaciones y
almacenes. Multiempresa: cada empresa es un inquilino aislado con su organigrama
(Empresa → Sede → División → Departamento → Equipo).

Producción: **https://geszoo.polsatecles.com** (VPS de polsatecles, detrás del edge).

## Stack

| Pieza | Uso |
| --- | --- |
| Caddy 2.11 | edge público (certificado de `geszoo.polsatecles.com`) + Caddy propio de la app (certificado de la CA interna, estáticos, `/ws/`) |
| Django 6.1 · Python 3.14 | aplicación (ASGI con Daphne + Channels) |
| WebSocket (Channels) | bloqueo de edición en tiempo real y acciones dinámicas |
| Celery 5.7 (worker + beat) | hoja diaria, alertas, generación de calendarios |
| Redis 8 (TLS) | caché, sesiones, canales, bloqueos y broker de Celery |
| PostgreSQL 18 (TLS verify-full) | datos, con roles de mínimo privilegio |
| Tabler + Bootstrap 5 + JS sin frameworks | interfaz 100 % responsive; Tabulator (tablas con filtro y orden), Chart.js |

Todos los tramos internos van cifrados con una CA propia que genera el servicio `certs`.

```
navegador ─HTTPS─> edge Caddy ─HTTPS─> front (Caddy app) ─HTTPS─> web (Daphne)
                                                              ├─TLS─> db (PostgreSQL)
                                                              └─TLS─> redis / redis-seguridad
                                   tareas (Celery) · planificador (beat)
```

## Puesta en marcha

```bash
bash scripts/vendorizar_frontend.sh      # una vez, con internet: Tabler, Tabulator, Chart.js
bash scripts/preparar_env.sh             # .env con secretos aleatorios
bash scripts/migraciones.sh              # genera migraciones (commitearlas)
docker compose up -d --build             # desarrollo: https://localhost:8443 (CA interna)
```

VPS (usuario `geszoo`, repo en `/opt/geszoo`):

```bash
sudo -iu geszoo; cd /opt/geszoo; ./scripts/deploy.sh
sudo bash /opt/geszoo/scripts/edge_geszoo.sh     # una vez: publica el subdominio
```

Pruebas: `docker compose run --rm -e GESZOO_TESTS=1 web python manage.py test`

Más detalle técnico y decisiones: [docs/PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md).
