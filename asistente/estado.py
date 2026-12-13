"""Estado persistente del asistente: JSON por nombre, con escritura atómica."""
from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent


def estado_dir() -> Path:
    d = Path(os.environ.get("ASISTENTE_ESTADO") or RAIZ / "estado")
    d.mkdir(parents=True, exist_ok=True)
    return d


def leer_json(nombre: str, defecto: Any) -> Any:
    try:
        return json.loads((estado_dir() / f"{nombre}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


def escribir_json(nombre: str, datos: Any) -> None:
    destino = estado_dir() / f"{nombre}.json"
    tmp = destino.with_name(f"{destino.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, destino)


@contextmanager
def cerrojo(nombre: str):
    """Exclusión entre procesos para leer-modificar-escribir el estado `nombre` (flock sobre nombre.lock)."""
    with open(estado_dir() / f"{nombre}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def borrar_json(nombre: str) -> None:
    (estado_dir() / f"{nombre}.json").unlink(missing_ok=True)


def cargar_config() -> dict:
    return json.loads((RAIZ / "config" / "asistente.json").read_text(encoding="utf-8"))
