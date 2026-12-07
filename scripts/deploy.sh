#!/usr/bin/env bash
# =============================================================================
#  GesZoo · despliegue / actualización en el VPS desde GitHub.
#  Como el usuario 'geszoo', con el repositorio en /opt/geszoo:
#     sudo -iu geszoo; cd /opt/geszoo
#     ./scripts/deploy.sh                 # rama main
#     RAMA=<rama> ./scripts/deploy.sh     # probar una rama de trabajo
#  Pasos: git reset a origin/$RAMA · copia de la BD · build + up (certs → db/redis →
#  migrar → web → tareas/planificador/front) · espera a web sano · prueba de humo.
#  Después (una vez, como root): bash scripts/edge_geszoo.sh
# =============================================================================
set -euo pipefail
: "${RAMA:=main}" "${BASE:=/opt/geszoo}"
cd "$BASE"
[ -f .env ] || { echo "ERROR: falta $BASE/.env (bash scripts/preparar_env.sh)." >&2; exit 1; }
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.edge.yml)

if [ "${DEPLOY_FASE:-1}" = "1" ]; then
  antes="$(sha256sum scripts/deploy.sh | cut -d' ' -f1)"
  git fetch origin --prune
  git reset --hard "origin/$RAMA"
  if [ "$antes" != "$(sha256sum scripts/deploy.sh | cut -d' ' -f1)" ]; then
    exec env DEPLOY_FASE=2 RAMA="$RAMA" BASE="$BASE" bash "$BASE/scripts/deploy.sh"
  fi
fi

for red in "${PROXY_NETWORK:-proxy}" "${MAIL_NETWORK:-mail}"; do
  docker network inspect "$red" >/dev/null 2>&1 || { echo "ERROR: falta la red Docker '$red' (edge/mailstack)." >&2; exit 1; }
done

if [ "${BACKUP_PREVIO:-1}" = "1" ] && [ -n "$("${COMPOSE[@]}" ps -q db 2>/dev/null)" ]; then
  mkdir -p "$BASE/copias"
  copia="$BASE/copias/geszoo-$(date +%Y%m%d-%H%M%S)-predespliegue.dump"
  echo "==> Copia de la BD: $copia"
  # shellcheck disable=SC2016
  "${COMPOSE[@]}" exec -T -u postgres db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$copia"
  find "$BASE/copias" -name 'geszoo-*.dump' -mtime +"${BK_DIAS:-14}" -delete
fi

echo "==> Construyendo e iniciando ..."
"${COMPOSE[@]}" build --pull
"${COMPOSE[@]}" up -d --remove-orphans
# El Caddyfile va montado como fichero: si solo cambia él, «up» no recrea el contenedor.
"${COMPOSE[@]}" restart front >/dev/null

echo "==> Esperando a que web esté sano ..."
for _ in $(seq 1 60); do
  estado="$(docker inspect -f '{{.State.Health.Status}}' "$("${COMPOSE[@]}" ps -q web)" 2>/dev/null || echo desconocido)"
  [ "$estado" = "healthy" ] && break
  sleep 5
done
[ "$estado" = "healthy" ] || { echo "ERROR: web no está sano ($estado)."; "${COMPOSE[@]}" logs --tail 80 migrar web; exit 1; }

# Prueba de humo a través del Caddy de la app (TLS con la CA interna). Se reintenta:
# justo después de «restart front» Caddy puede tardar unos segundos en escuchar.
echo "==> Probando GesZoo a través de su Caddy ..."
for intento in $(seq 1 24); do
  if "${COMPOSE[@]}" exec -T front wget -q -O /dev/null --no-check-certificate \
       https://127.0.0.1:8443/cuenta/login/ 2>/dev/null; then
    echo "==> OK: GesZoo responde a través de su Caddy (intento $intento)."
    exit 0
  fi
  sleep 5
done
echo "ERROR: el Caddy de la app no responde tras 2 minutos."
"${COMPOSE[@]}" ps
"${COMPOSE[@]}" logs --tail 60 front web
exit 1
