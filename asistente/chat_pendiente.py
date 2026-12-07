"""Cron chat_pendiente en modo --no-agent: responde los chats que el usuario dejó en "espera".

Su salida se entrega tal cual por el canal de entrega del cron (lo fija la Task 18), no por el chat de
origen de cada pendiente; vacía = silencio. Por cada chat pendiente con elección "espera", con la cola LIBRE,
lo responde con el modelo local de config/hermes/ajustes.txt y lo borra; si no, lo conserva. Un pendiente en
espera de más de 24 h se descarta con un aviso. Ver asistente/hook_disponibilidad.py.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Callable

from asistente import cola
from asistente.cola import Disponibilidad, Http
from asistente.estado import borrar_json, escribir_json, leer_json
from asistente.hook_disponibilidad import (ESPERA, aviso_caducado, caducado, guardar_pendientes, leer_pendientes,
                                           modelo_local)

_TIMEOUT_S = 600
_CONTEXTO_MAX = 80
_FALLO = "chat_pendiente_fallo"


def ciclo(http: Http = cola._http, ahora: datetime | None = None,
          modelo: Callable[[], str] = modelo_local) -> str:
    ahora = ahora or datetime.now(timezone.utc)
    pendientes = leer_pendientes()
    avisos = [aviso_caducado(p) for p in pendientes.values() if caducado(p, ahora)]
    pendientes = {s: p for s, p in pendientes.items() if not caducado(p, ahora)}
    salidas = list(avisos)
    en_espera = [s for s, p in pendientes.items() if p.get("eleccion") == ESPERA and p.get("mensaje")]
    if en_espera and cola.disponibilidad(http) is Disponibilidad.LIBRE:
        try:
            nombre = modelo()
        except (OSError, ValueError) as e:
            print(f"chat_pendiente: no se puede leer el modelo local: {e}", file=sys.stderr)
            if not leer_json(_FALLO, False):
                escribir_json(_FALLO, True)
                salidas.append("No puedo responder tu chat en espera: falta el modelo local en la configuración.")
            en_espera = []
        else:
            borrar_json(_FALLO)
        for sesion in en_espera:
            mensaje = pendientes[sesion]["mensaje"]
            try:
                r = cola.peticion("/api/chat", {"model": nombre, "stream": False,
                                                "messages": [{"role": "user", "content": mensaje}]},
                                  _TIMEOUT_S, http)
                texto = r["message"]["content"]
            except (OSError, KeyError, TypeError, ValueError):
                continue
            del pendientes[sesion]
            resumen = mensaje if len(mensaje) <= _CONTEXTO_MAX else mensaje[:_CONTEXTO_MAX] + "…"
            salidas.append(f"Sobre «{resumen}»:\n{texto}")
    guardar_pendientes(pendientes)
    return "\n\n".join(salidas)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    print(ciclo())
    return 0


if __name__ == "__main__":
    sys.exit(main())
