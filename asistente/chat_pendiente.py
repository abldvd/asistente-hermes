"""Cron chat_pendiente en modo --no-agent: responde el chat que el usuario dejó en "espera".

Su salida se entrega tal cual por Telegram; vacía = silencio. Con un chat pendiente con elección "espera" y
la cola LIBRE, lo responde con el modelo local de config/hermes/ajustes.txt y borra el pendiente; en
cualquier otro caso no hace nada y el pendiente se conserva. Ver asistente/hook_disponibilidad.py.
"""
from __future__ import annotations

import sys

from asistente import cola
from asistente.cola import Disponibilidad, Http
from asistente.estado import RAIZ, borrar_json, leer_json
from asistente.hook_disponibilidad import ESPERA, ESTADO

_AJUSTES = RAIZ / "config" / "hermes" / "ajustes.txt"
_TIMEOUT_S = 600
_CONTEXTO_MAX = 80


def modelo_local() -> str:
    for linea in _AJUSTES.read_text(encoding="utf-8").splitlines():
        clave, _, valor = linea.partition(" ")
        if clave == "model.default":
            return valor.strip()
    raise ValueError("falta model.default en ajustes.txt")


def ciclo(http: Http = cola._http) -> str:
    pendiente = leer_json(ESTADO, None)
    if not isinstance(pendiente, dict) or pendiente.get("eleccion") != ESPERA or not pendiente.get("mensaje"):
        return ""
    if cola.disponibilidad(http) is not Disponibilidad.LIBRE:
        return ""
    mensaje = pendiente["mensaje"]
    try:
        r = cola.peticion("/api/chat", {"model": modelo_local(), "stream": False,
                                        "messages": [{"role": "user", "content": mensaje}]},
                          _TIMEOUT_S, http)
        texto = r["message"]["content"]
    except (OSError, KeyError, TypeError, ValueError):
        return ""  # la cola volvió a no estar disponible: se reintenta en el siguiente ciclo
    borrar_json(ESTADO)
    resumen = mensaje if len(mensaje) <= _CONTEXTO_MAX else mensaje[:_CONTEXTO_MAX] + "…"
    return f"Sobre «{resumen}»:\n{texto}"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    print(ciclo())
    return 0


if __name__ == "__main__":
    sys.exit(main())
