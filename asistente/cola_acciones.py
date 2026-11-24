"""Acciones al pausar y reanudar la cola de GPU (best-effort: cada paso falla por separado)."""
from __future__ import annotations

import json
import subprocess
import time
import urllib.request
from datetime import datetime

from asistente import bazarr, cola_gpu, gpu_uso, juego
from asistente.estado import leer_json

_SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_WHISPER = "transcripción de Whisper"
_SUBS = "traducción de subtítulos"
_LINGARR = "traducción de Lingarr"


def _ejecutar_defecto(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, timeout=30, creationflags=_SIN_VENTANA, **kw)


def cortar_lingarr(cfg: dict, ejecutar=_ejecutar_defecto, ahora: datetime | None = None) -> bool:
    """True si el relevo de Ollama tiene clientes remotos (Lingarr) abiertos según su estado reciente (< 10 s).

    No corta nada aquí: el relevo cierra esas conexiones solo en cuanto se guarda el estado 'pausada'.
    """
    est = leer_json("relevo_ollama", None)
    if not isinstance(est, dict):
        return False
    try:
        edad = ((ahora or datetime.now()) - datetime.fromisoformat(est["t"])).total_seconds()
        return 0 <= edad < 10 and int(est.get("remotas_abiertas", 0)) > 0
    except (KeyError, TypeError, ValueError):
        return False


def restaurar_lingarr(cfg: dict, ejecutar=_ejecutar_defecto) -> None:
    """No-op: el relevo vuelve a admitir a Lingarr en cuanto la cola pasa a 'activa'."""
    return None


def _cmd(ejecutar, cmd: list[str]):
    """Ejecuta y lanza RuntimeError si el código de salida no es 0."""
    r = ejecutar(cmd)
    codigo = getattr(r, "returncode", 0)
    if codigo:
        raise RuntimeError(f"{cmd[0]} terminó con código {codigo}")
    return r


def _en_marcha(ejecutar, tarea: str) -> bool:
    """Estado de la tarea programada sin depender del idioma (nombre del enum)."""
    r = _cmd(ejecutar, ["powershell", "-NoProfile", "-Command",
                        f"(Get-ScheduledTask -TaskName '{tarea}').State"])
    return juego._texto(getattr(r, "stdout", "")).strip().lower() == "running"


def _descargar_modelos(modelos: list[str]) -> list[str]:
    """Descarga de Ollama los modelos de la lista que estén cargados (/api/ps); devuelve cuáles."""
    cargados = set(gpu_uso._modelos_ollama())
    hechos = []
    for m in modelos:
        if m in cargados:
            req = urllib.request.Request(
                "http://127.0.0.1:11434/api/generate", method="POST",
                data=json.dumps({"model": m, "keep_alive": 0}).encode(),
                headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=15).read()
            hechos.append(m)
    return hechos


def descargar_modelos_cola(cfg: dict) -> list[str]:
    """Descarga los modelos_cola que Ollama tenga cargados (comprobación barata en cada vuelta de pausa)."""
    return _descargar_modelos(cfg["cola_gpu"].get("modelos_cola", []))


def _error(paso: str, e: Exception) -> None:
    try:
        cola_gpu.registrar([{"evento": "error", "paso": paso, "detalle": str(e)[:200],
                             "t": datetime.now().isoformat()}])
    except Exception:  # el registro nunca debe romper la reanudación
        pass


def _matar_whisper(cfg: dict, ejecutar) -> bool:
    pids = gpu_uso.pids_cola(int(cfg["cola_gpu"]["puerto_whisper"]))
    if not pids:
        return False
    padres = [p for p, n in gpu_uso._nombres().items()
              if p in pids and n.lower() == "whisper-asr-webservice.exe"]
    for pid in (padres or sorted(pids)):
        _cmd(ejecutar, ["taskkill", "/F", "/T", "/PID", str(pid)])
    return True


def _parar_subs(cola: dict, ejecutar) -> bool:
    if not _en_marcha(ejecutar, cola["tarea_subs"]):
        return False
    _cmd(ejecutar, ["schtasks", "/end", "/tn", cola["tarea_subs"]])
    return True


def _esperar_whisper(cfg: dict, sleep, reloj, espera_s: float = 150, cada_s: float = 5) -> None:
    """Espera a que algo escuche en el puerto de Whisper; TimeoutError si no aparece."""
    puerto = int(cfg["cola_gpu"]["puerto_whisper"])
    limite = reloj() + espera_s
    while not gpu_uso.pids_cola(puerto):
        if reloj() >= limite:
            raise TimeoutError(f"Whisper no escucha en el puerto {puerto} tras {int(espera_s)} s")
        sleep(cada_s)


def pausar(cfg: dict, ejecutar=_ejecutar_defecto, lingarr: bool | None = None) -> list[str]:
    """Corta los trabajos de fondo y devuelve lo cortado. No escribe el estado de la cola.

    lingarr: foto de cortar_lingarr tomada ANTES de guardar 'pausada' (después el relevo ya ha cerrado
    las conexiones y no quedaría rastro). None = mirarlo ahora.
    """
    cola = cfg["cola_gpu"]
    cortado: list[str] = []
    pasos = [
        (_WHISPER, lambda: _matar_whisper(cfg, ejecutar)),
        (_SUBS, lambda: _parar_subs(cola, ejecutar)),
        (_LINGARR, lambda: cortar_lingarr(cfg, ejecutar) if lingarr is None else lingarr),
        (None, lambda: _descargar_modelos(cola.get("modelos_cola", []))),
    ]
    for etiqueta, paso in pasos:
        try:
            if paso() and etiqueta:
                cortado.append(etiqueta)
        except Exception as e:
            _error("pausar:" + (etiqueta or "modelos"), e)
    return cortado


CRITICOS = frozenset({"whisper", "esperar_whisper"})  # si fallan, Whisper sigue caído: hay que reintentar


def reanudar(cfg: dict, cortado: list[str], ejecutar=_ejecutar_defecto,
             sleep=time.sleep, reloj=time.monotonic) -> list[str]:
    """Relanza lo de fondo. Cada paso falla por separado; devuelve los nombres de los pasos fallidos."""
    cola = cfg["cola_gpu"]
    whisper_ok = escuchando = False

    def lanzar_whisper():
        nonlocal whisper_ok
        _cmd(ejecutar, ["schtasks", "/run", "/tn", cola["tarea_whisper"]])
        whisper_ok = True

    def esperar():
        nonlocal escuchando
        if whisper_ok:  # si no se pudo lanzar, no tiene sentido esperar
            _esperar_whisper(cfg, sleep, reloj)
            escuchando = True

    def reiniciar_pausas():
        if escuchando:  # con Whisper caído, Bazarr volvería a pausar whisperai
            bazarr.reiniciar_pausas()

    def subs():
        # Siempre (no solo si se cortó): una ronda saltada por la pausa tampoco se relanzaría.
        if not _en_marcha(ejecutar, cola["tarea_subs"]):
            _cmd(ejecutar, ["schtasks", "/run", "/tn", cola["tarea_subs"]])

    pasos = [
        ("lingarr", lambda: restaurar_lingarr(cfg, ejecutar)),
        ("whisper", lanzar_whisper),
        ("esperar_whisper", esperar),
        ("pausas_bazarr", reiniciar_pausas),
        ("busquedas", bazarr.lanzar_busquedas),
        ("subs", subs),
    ]
    fallos: list[str] = []
    for nombre, paso in pasos:
        try:
            paso()
        except Exception as e:
            _error(nombre, e)
            fallos.append(nombre)
    return fallos
