"""Cliente mínimo de la API de Bazarr (URL y clave desde variables de entorno de usuario)."""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any

_FORMATO_FECHA = "%m/%d/%y %H:%M:%S"
_TAREAS = ("wanted_search_missing_subtitles_movies", "wanted_search_missing_subtitles_series")


def _variable(nombre: str) -> str | None:
    """Proceso primero; si no, el entorno de usuario del registro (el vigía arranca sin él)."""
    valor = os.environ.get(nombre)
    if valor:
        return valor
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as clave:
            valor, _ = winreg.QueryValueEx(clave, nombre)
        return str(valor) or None
    except (ImportError, OSError):
        return None


def api(metodo: str, ruta: str, params: dict | None = None, datos: dict | None = None) -> Any:
    """datos: cuerpo application/x-www-form-urlencoded (como -Body @{...} de Invoke-RestMethod)."""
    base = _variable("BAZARR_URL")
    if not base:
        raise RuntimeError("Falta la variable de entorno de usuario BAZARR_URL")
    clave = _variable("BAZARR_API_KEY")
    if not clave:
        raise RuntimeError("Falta la variable de entorno de usuario BAZARR_API_KEY")
    url = base.rstrip("/") + "/" + ruta.lstrip("/")
    if params:
        url += "?" + urllib.parse.urlencode(params)
    cabeceras = {"X-API-KEY": clave}
    cuerpo_req = None
    if datos is not None:
        cuerpo_req = urllib.parse.urlencode(datos).encode()
        cabeceras["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=cuerpo_req, method=metodo.upper(), headers=cabeceras)
    with urllib.request.urlopen(req, timeout=60) as resp:
        cuerpo = resp.read()
    if not cuerpo.strip():
        return None
    try:
        return json.loads(cuerpo.decode("utf-8", errors="replace"))
    except ValueError:
        return None


def lanzar_busquedas() -> None:
    """Búsqueda de subtítulos que faltan: películas y luego series."""
    for tarea in _TAREAS:
        api("POST", "system/tasks", {"taskid": tarea})


def reiniciar_pausas() -> None:
    """Quita las pausas de proveedores (whisperai queda 24 h en pausa si Whisper no respondía)."""
    api("POST", "providers", datos={"action": "reset"})


def _fecha(texto: str) -> datetime | None:
    try:
        return datetime.strptime(texto, _FORMATO_FECHA)
    except (TypeError, ValueError):
        return None


def historial_whisper(desde: datetime, pagina: int = 100) -> dict[str, int]:
    """Entradas del historial con provider whisperai posteriores a `desde` (hora local)."""
    hechos = 0
    for ruta in ("movies/history", "episodes/history"):
        inicio = 0
        while True:
            datos = api("GET", ruta, {"start": inicio, "length": pagina}) or {}
            filas = datos.get("data", []) if isinstance(datos, dict) else []
            if not filas:
                break
            terminado = False
            for fila in filas:
                f = _fecha(fila.get("parsed_timestamp"))
                if f is not None and f < desde:
                    terminado = True  # el historial viene del más reciente al más antiguo
                    break
                if f is not None and fila.get("provider") == "whisperai":
                    hechos += 1
            if terminado or len(filas) < pagina:
                break
            inicio += pagina
    return {"hechos": hechos}
