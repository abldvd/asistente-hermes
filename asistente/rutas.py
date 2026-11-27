"""Rutas portables (Windows y Linux): intérprete de un venv y rutas configurables."""
from __future__ import annotations

import os
from pathlib import Path


def python_de_venv(raiz: Path) -> Path:
    """Intérprete del venv de `raiz`: Scripts/python.exe en Windows, bin/python en POSIX."""
    win = Path(raiz) / ".venv" / "Scripts" / "python.exe"
    return win if win.exists() else Path(raiz) / ".venv" / "bin" / "python"


def ruta(valor: str, env: str | None = None) -> Path:
    """La variable de entorno `env` (si está definida) gana al valor de la configuración."""
    if env and os.environ.get(env):
        valor = os.environ[env]
    return Path(valor).expanduser()
