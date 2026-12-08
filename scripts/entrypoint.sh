#!/usr/bin/env bash
# Aplica la configuración del repositorio y cede el proceso al comando del contenedor.
set -euo pipefail
"${ASISTENTE_DIR}/scripts/aplicar.sh"
exec "$@"
