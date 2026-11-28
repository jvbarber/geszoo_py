#!/usr/bin/env bash
# =============================================================================
#  Publica GesZoo en https://geszoo.polsatecles.com a través del edge (Caddy público,
#  dueño de 80/443 y del certificado PÚBLICO del subdominio). Usa 'edge-site'.
#  Upstream: el Caddy propio de la app en la red 'proxy' (https://geszoo-front:8443),
#  verificado con la CA interna de GesZoo (volumen geszoo_certs_public) y SNI geszoo-front.
#     sudo bash /opt/geszoo/scripts/edge_geszoo.sh
#     DRY_RUN=1 sudo -E bash /opt/geszoo/scripts/edge_geszoo.sh   # solo muestra
# =============================================================================
set -euo pipefail
: "${HOST_PUBLICO:=geszoo.polsatecles.com}" "${CA_VOLUME:=geszoo_certs_public}"
: "${APP_IMAGE:=geszoo-app:latest}" "${DRY_RUN:=0}"
UPSTREAM=geszoo-front

[ "$(id -u)" -eq 0 ] || { echo "Ejecútalo como root." >&2; exit 1; }
EDGE_SITE="$(command -v edge-site || echo /usr/local/sbin/edge-site)"
[ -x "$EDGE_SITE" ] || { echo "No encuentro 'edge-site' (despliega antes el edge)." >&2; exit 1; }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
docker run --rm --network none -v "$CA_VOLUME":/p:ro --entrypoint cat "$APP_IMAGE" /p/ca.crt > "$TMP/ca.pem"
openssl x509 -in "$TMP/ca.pem" -noout || { echo "La CA leída no es válida." >&2; exit 1; }

cmd=("$EDGE_SITE" add "$HOST_PUBLICO" "https://${UPSTREAM}:8443" --profile app --max-body 25MB
     --upstream-ca "$TMP/ca.pem" --upstream-sni "$UPSTREAM")
if [ "$DRY_RUN" = "1" ]; then printf '%q ' "${cmd[@]}"; echo; exit 0; fi
"${cmd[@]}"

sleep 2
codigo="$(curl -4 -s -o /dev/null -w '%{http_code}' --max-time 20 \
          --resolve "${HOST_PUBLICO}:443:127.0.0.1" "https://${HOST_PUBLICO}/cuenta/login/" || true)"
case "${codigo:-000}" in
  200|302) echo "OK: https://${HOST_PUBLICO}/cuenta/login/ -> $codigo" ;;
  502|503|504) echo "AVISO: $codigo — el edge no alcanza a geszoo-front (¿app parada?)." ;;
  *) echo "AVISO: HTTP $codigo. La primera vez el edge puede tardar en obtener el certificado (DNS A de ${HOST_PUBLICO})." ;;
esac
