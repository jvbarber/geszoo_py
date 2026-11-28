#!/usr/bin/env bash
# =============================================================================
#  Descarga Tabler, Tabler Icons, Tabulator y Chart.js a app/static/vendor/ (sin CDNs
#  en producción: la CSP solo permite 'self'). Fija versión y SHA-256 en
#  app/static/vendor/VERSIONES.txt. Ejecutar en una máquina con internet y commitear:
#     bash scripts/vendorizar_frontend.sh
#  Por defecto toma la ÚLTIMA versión publicada de cada paquete y la deja fijada en
#  VERSIONES.txt; para repetir una concreta: TABLER=1.4.0 bash scripts/vendorizar_frontend.sh
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/.."
CDN=https://cdn.jsdelivr.net/npm
resolver() {  # paquete -> versión concreta de «latest»
  curl -fsSL "https://data.jsdelivr.com/v1/packages/npm/$1/resolved?specifier=latest" \
    | python3 -c "import json,sys;print(json.load(sys.stdin)['version'])"
}
: "${TABLER:=$(resolver @tabler/core)}" "${TABLER_ICONS:=$(resolver @tabler/icons-webfont)}"
: "${TABULATOR:=$(resolver tabulator-tables)}" "${CHARTJS:=$(resolver chart.js)}"
echo "Tabler $TABLER · Tabler Icons $TABLER_ICONS · Tabulator $TABULATOR · Chart.js $CHARTJS"
V=app/static/vendor
bajar() {  # paquete@versión ruta destino
  mkdir -p "$(dirname "$V/$3")"
  curl -fsSL "$CDN/$1/$2" -o "$V/$3"
  printf '%s  %s  (%s/%s)\n' "$(sha256sum "$V/$3" | cut -d' ' -f1)" "$3" "$1" "$2" >> "$V/VERSIONES.txt"
}
rm -f "$V/VERSIONES.txt"
bajar "@tabler/core@$TABLER" dist/css/tabler.min.css tabler/css/tabler.min.css
bajar "@tabler/core@$TABLER" dist/js/tabler.min.js tabler/js/tabler.min.js
bajar "@tabler/icons-webfont@$TABLER_ICONS" dist/tabler-icons.min.css tabler-icons/tabler-icons.min.css
for f in tabler-icons.woff2 tabler-icons.woff tabler-icons.ttf; do
  bajar "@tabler/icons-webfont@$TABLER_ICONS" "dist/fonts/$f" "tabler-icons/fonts/$f"
done
bajar "tabulator-tables@$TABULATOR" dist/js/tabulator.min.js tabulator/js/tabulator.min.js
bajar "tabulator-tables@$TABULATOR" dist/css/tabulator_bootstrap5.min.css tabulator/css/tabulator_bootstrap5.min.css
bajar "chart.js@$CHARTJS" dist/chart.umd.min.js chartjs/chart.umd.min.js
# El CSS de los iconos no debe pedir nada fuera de 'self'.
grep -q "url(" "$V/tabler-icons/tabler-icons.min.css" && sed -i 's#url("./fonts/#url("fonts/#g' "$V/tabler-icons/tabler-icons.min.css"
echo "Vendorizado. Revisa $V/VERSIONES.txt y commitea app/static/vendor/."
