#!/usr/bin/env bash
# Prepara HERMES_HOME y aplica la configuración del repositorio; luego cede el proceso al comando del contenedor.
set -euo pipefail

HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
SEMILLA=/opt/hermes/seed
SELLO="$HERMES_HOME/.semilla-version"

# Por qué: Hermes localiza sus intérpretes y entornos (tools, installs) bajo HERMES_HOME con rutas absolutas y escribe
# locks y leases ahí; enlazarlos desde la imagen falla porque resuelve los enlaces. Se siembran en el volumen y se
# resiembran cuando cambia la versión de Hermes; el sello se escribe el último para que un corte repita la siembra.
mkdir -p "$HERMES_HOME"
if [[ "$(cat "$SELLO" 2>/dev/null || true)" != "$(cat "$SEMILLA/VERSION")" ]]; then
    for carpeta in tools installs; do
        rm -rf "$HERMES_HOME/.$carpeta.tmp"
        cp -a "$SEMILLA/$carpeta" "$HERMES_HOME/.$carpeta.tmp"
    done
    for carpeta in tools installs; do
        rm -rf "$HERMES_HOME/$carpeta"
        mv "$HERMES_HOME/.$carpeta.tmp" "$HERMES_HOME/$carpeta"
    done
    cp "$SEMILLA/VERSION" "$SELLO"
fi

"${ASISTENTE_DIR}/scripts/aplicar.sh"
exec "$@"
