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
bajar "@tabler/icons-webfont@$TABLER_ICONS" dist/fonts/tabler-icons.woff2 tabler-icons/fonts/tabler-icons.woff2
bajar "tabulator-tables@$TABULATOR" dist/js/tabulator.min.js tabulator/js/tabulator.min.js
bajar "tabulator-tables@$TABULATOR" dist/css/tabulator_bootstrap5.min.css tabulator/css/tabulator_bootstrap5.min.css
bajar "chart.js@$CHARTJS" dist/chart.umd.min.js chartjs/chart.umd.min.js
# Los iconos traen un @font-face por categoría: se dejan en uno con la fuente completa.
python3 - "$V/tabler-icons/tabler-icons.min.css" <<'PY2'
import re, sys
p = sys.argv[1]; s = open(p).read()
cara = '@font-face{font-family:"tabler-icons";font-style:normal;font-weight:400;font-display:block;src:url("fonts/tabler-icons.woff2") format("woff2")}'
open(p, "w").write(cara + re.sub(r"@font-face\{[^}]*\}", "", s))
PY2
echo "Nota: tabler-icons.min.css modificado (un único @font-face con fonts/tabler-icons.woff2)." >> "$V/VERSIONES.txt"
# Sin .map: se quitan las referencias sourceMappingURL (ManifestStaticFilesStorage las exigiría).
find "$V" \( -name "*.css" -o -name "*.js" \) -exec sed -i -E 's@/\*# sourceMappingURL=[^*]*\*/@@; s@//# sourceMappingURL=[^ ]+@@' {} +
echo "Vendorizado. Revisa $V/VERSIONES.txt y commitea app/static/vendor/."
