#!/usr/bin/env bash
# Aplica la configuración del repositorio a Hermes (HERMES_HOME, por defecto ~/.hermes). Idempotente.
# Entorno: COLA_URL (obligatoria), COLA_CA y COLA_TOKEN (opcionales), ASISTENTE_DIR (por defecto, este repositorio).
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
ASISTENTE_DIR="${ASISTENTE_DIR:-$RAIZ}"
COLA_URL="${COLA_URL:-}"
COLA_URL="${COLA_URL%/}"
COLA_CA="${COLA_CA:-}"
COLA_TOKEN="${COLA_TOKEN:-}"
# Por qué: solo estos lanzadores son crons --no-agent; los copia aquí porque Hermes exige los scripts en HERMES_HOME/scripts
LANZADORES=(cron_pc chat_pendiente aviso_cola cron_correo cron_empleo cron_noticias cron_ciclo_cerebro)

if [[ -z "$COLA_URL" ]]; then
    echo "aplicar.sh: falta COLA_URL (https://host:puerto de la cola)" >&2
    exit 1
fi

copiar_si_cambia() {  # origen destino
    if ! cmp -s "$1" "$2" 2>/dev/null; then
        mkdir -p "$(dirname "$2")"
        cp "$1" "$2"
    fi
}

sustituir() {  # valor -> stdout; código 1 si usa una variable vacía
    local valor="$1" var
    for var in COLA_URL COLA_CA COLA_TOKEN ASISTENTE_DIR; do
        if [[ "$valor" == *"\${$var}"* ]]; then
            [[ -n "${!var}" ]] || return 1
            valor="${valor//"\${$var}"/${!var}}"
        fi
    done
    printf '%s' "$valor"
}

hooks=()
while IFS= read -r linea || [[ -n "$linea" ]]; do
    [[ -z "$linea" || "$linea" == \#* ]] && continue
    clave="${linea%% *}"
    if ! valor="$(sustituir "${linea#* }")"; then
        echo "aplicar.sh: se omite $clave (variable de entorno vacía)" >&2
        continue
    fi
    hermes config set "$clave" "$valor"
    [[ "$clave" == hooks.* ]] && hooks+=("$clave"$'\t'"$valor")
done < "$RAIZ/config/hermes/ajustes.txt"

mkdir -p "$HERMES_HOME/scripts"
copiar_si_cambia "$RAIZ/config/hermes/SOUL.md" "$HERMES_HOME/SOUL.md"
while IFS= read -r -d '' origen; do
    copiar_si_cambia "$origen" "$HERMES_HOME/skills/${origen#"$RAIZ/skills/"}"
done < <(find "$RAIZ/skills" -type f -print0)
for nombre in "${LANZADORES[@]}"; do
    copiar_si_cambia "$RAIZ/scripts/$nombre.py" "$HERMES_HOME/scripts/$nombre.py"
done

# Lista de hooks permitidos (formato de agent/shell_hooks.py de Hermes): sin ella el gateway no los ejecuta.
# Solo añade las que faltan y no toca las demás aprobaciones.
printf '%s\n' "${hooks[@]}" | python3 -c '
import datetime, json, os, sys

ruta = sys.argv[1]
try:
    with open(ruta, encoding="utf-8-sig") as f:
        datos = json.load(f)
except FileNotFoundError:
    datos = {}
if not isinstance(datos, dict):
    datos = {}
aprobaciones = datos.get("approvals")
if not isinstance(aprobaciones, list):
    aprobaciones = []
conocidas = {(a.get("event"), a.get("command")) for a in aprobaciones if isinstance(a, dict)}
cambio = False
for linea in sys.stdin:
    clave, _, valor = linea.rstrip("\n").partition("\t")
    if not valor:
        continue
    evento = clave.removeprefix("hooks.")
    for hook in json.loads(valor):
        if (evento, hook["command"]) in conocidas:
            continue
        script = next((t for t in hook["command"].split() if t.endswith(".py")), None)
        mtime = None
        if script and os.path.exists(script):
            mtime = datetime.datetime.fromtimestamp(os.path.getmtime(script), datetime.timezone.utc)
            mtime = mtime.isoformat().replace("+00:00", "Z")
        ahora = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        aprobaciones.append({"event": evento, "command": hook["command"], "approved_at": ahora,
                             "script_mtime_at_approval": mtime})
        cambio = True
if cambio:
    datos["approvals"] = aprobaciones
    tmp = ruta + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(datos, f, sort_keys=True, indent=2)
    os.replace(tmp, ruta)
' "$HERMES_HOME/shell-hooks-allowlist.json"
