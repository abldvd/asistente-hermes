#!/usr/bin/env bash
# Prepara HERMES_HOME y aplica la configuración del repositorio; luego cede el proceso al comando del contenedor.
set -euo pipefail

HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
SEMILLA=/opt/hermes/seed

# Por qué: Hermes localiza sus intérpretes y entornos (tools, installs) bajo HERMES_HOME con rutas absolutas y escribe
# locks y leases ahí; enlazarlos desde la imagen falla porque resuelve los enlaces. Se siembran una vez en el volumen.
mkdir -p "$HERMES_HOME"
for carpeta in tools installs; do
    if [[ ! -d "$HERMES_HOME/$carpeta" ]]; then
        rm -rf "$HERMES_HOME/.$carpeta.tmp"
        cp -a "$SEMILLA/$carpeta" "$HERMES_HOME/.$carpeta.tmp"
        mv "$HERMES_HOME/.$carpeta.tmp" "$HERMES_HOME/$carpeta"
    fi
done

"${ASISTENTE_DIR}/scripts/aplicar.sh"
exec "$@"
