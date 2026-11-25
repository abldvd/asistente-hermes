"""Pausa manual de la cola de GPU: marca en estado/cola_gpu_manual.json ({"desde": iso}).

Va en un archivo propio y no en cola_gpu.json: el vigía reescribe ese durante vueltas de
minutos y pisaría la marca.
"""
from __future__ import annotations

from datetime import datetime

from asistente.estado import estado_dir, escribir_json, leer_json
from asistente.gpu_uso import Ocupante

NOMBRE = "cola_gpu_manual"


def _ruta():
    return estado_dir() / f"{NOMBRE}.json"


def desde() -> str | None:
    marca = leer_json(NOMBRE, None)
    if isinstance(marca, dict) and marca.get("desde"):
        return str(marca["desde"])
    return None


def activa() -> bool:
    return desde() is not None


def poner(ahora: datetime) -> None:
    escribir_json(NOMBRE, {"desde": ahora.isoformat()})


def quitar() -> None:
    _ruta().unlink(missing_ok=True)


def firma() -> float:
    """mtime de la marca, o 0.0 si no existe (para detectar cambios sin leerla)."""
    try:
        return _ruta().stat().st_mtime
    except OSError:
        return 0.0


def ocupantes() -> list[Ocupante]:
    return [Ocupante("manual", "pausa manual")] if activa() else []
