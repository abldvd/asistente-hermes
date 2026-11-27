"""Quien usa la GPU: juegos, proyectos propios u otros modelos de Ollama (excluye la cola)."""
from __future__ import annotations

import csv
import io
import json
import re
import subprocess
import urllib.request
from dataclasses import dataclass
from datetime import datetime

from . import juego
from .estado import leer_json

_SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_PID_VRAM = re.compile(r"pid_(\d+)_", re.IGNORECASE)
_CONTADOR_VRAM = r"\GPU Process Memory(*)\Dedicated Usage"
_CONTADOR_3D = r"\GPU Engine(*engtype_3D)\Utilization Percentage"
_WHISPER_EXE = "whisper-asr-webservice.exe"


@dataclass(frozen=True)
class Ocupante:
    tipo: str  # "juego" | "proyecto" | "ollama"
    nombre: str


def vram_por_pid_de_csv(texto: str) -> dict[int, int]:
    """MB de VRAM dedicada por PID (suma luids) a partir del CSV de typeperf (valores en bytes)."""
    filas = list(csv.reader(io.StringIO(texto)))
    if len(filas) < 2 or len(filas[0]) != len(filas[1]):
        return {}
    bytes_por_pid: dict[int, float] = {}
    for cabecera, valor in zip(filas[0][1:], filas[1][1:]):
        m = _PID_VRAM.search(cabecera)
        if not m:
            continue
        try:
            v = float(valor)
        except ValueError:
            continue
        pid = int(m.group(1))
        bytes_por_pid[pid] = bytes_por_pid.get(pid, 0.0) + v
    return {pid: int(b // (1024 * 1024)) for pid, b in bytes_por_pid.items()}


def _ejecutar(cmd: list[str], timeout: int = 8) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=_SIN_VENTANA)
    except (OSError, subprocess.SubprocessError):
        return ""
    return juego._texto(r.stdout)


def _netstat() -> str:
    return _ejecutar(["netstat", "-ano", "-p", "TCP"])


def _padre_de(pid: int) -> int | None:
    salida = _ejecutar(["powershell", "-NoProfile", "-Command",
                        f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').ParentProcessId"],
                       timeout=15).strip()
    return int(salida) if salida.isdigit() else None


def padres_de_salida(texto: str) -> dict[int, int]:
    """Lineas 'pid ppid' -> {pid: ppid}; ignora lo que no encaje."""
    res: dict[int, int] = {}
    for linea in texto.splitlines():
        p = linea.split()
        if len(p) == 2 and p[0].isdigit() and p[1].isdigit():
            res[int(p[0])] = int(p[1])
    return res


def _padres_llama_server() -> dict[int, int]:
    # una sola consulta para todos (antes, una por PID con PowerShell: con el PC cargado fallaba)
    salida = _ejecutar(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process -Filter \"Name='llama-server.exe'\" | "
                        "ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId)\" }"], timeout=20)
    return padres_de_salida(salida)


def _nombres() -> dict[int, str]:
    return {int(f[1]): f[0] for f in juego._tasklist() if len(f) > 1 and f[1].isdigit()}


def pids_cola(puerto_whisper: int, netstat=_netstat, padre_de=_padre_de, nombres=_nombres) -> set[int]:
    """PID que escucha en el puerto de Whisper y su padre si es whisper-asr-webservice.exe."""
    pids: set[int] = set()
    for linea in netstat().splitlines():
        p = linea.split()
        if (len(p) >= 5 and p[0].upper() == "TCP" and p[2].rsplit(":", 1)[-1] == "0"
                and p[1].rsplit(":", 1)[-1] == str(puerto_whisper) and p[4].isdigit()):
            pids.add(int(p[4]))
    if not pids:
        return set()
    mapa = nombres()
    for pid in list(pids):
        padre = padre_de(pid)
        if padre is not None and mapa.get(padre, "").lower() == _WHISPER_EXE:
            pids.add(padre)
    return pids


def ocupantes(procesos: dict[int, str], gpu_3d: int | None, vram_mb: dict[int, int],
              modelos_ollama: list[str], cfg: dict, excluidos: set[int],
              padres: dict[int, int] | None = None, esperando: list[str] | None = None) -> list[Ocupante]:
    """`padres`: pid -> pid del padre; un llama-server.exe hijo de ollama.exe es el runner de
    Ollama (se juzga por /api/ps) y no cuenta como proyecto.
    `esperando`: modelos de peticiones locales que Ollama tiene en cola (según el relevo)."""
    cola = cfg.get("cola_gpu", {})
    res: list[Ocupante] = []
    padres = padres or {}
    ollama_vivo = any(n.lower() == "ollama.exe" for n in procesos.values())

    def _es_runner(pid: int) -> bool:
        if pid not in padres:
            # padre desconocido (la consulta falla con el PC cargado): si Ollama tiene un modelo
            # en memoria, este llama-server es casi seguro su runner; pausar por error corta Whisper.
            return ollama_vivo and bool(modelos_ollama)
        return procesos.get(padres[pid], "").lower() == "ollama.exe"

    runners = {pid for pid, n in procesos.items() if n.lower() == "llama-server.exe" and _es_runner(pid)}
    procesos = {pid: n for pid, n in procesos.items() if pid not in runners}
    nombres_l = {n.lower() for n in procesos.values()}
    # 1. juegos
    for j in cfg.get("juegos", []):
        if j.lower() in nombres_l:
            res.append(Ocupante("juego", j))
    if gpu_3d is not None and gpu_3d >= cfg.get("umbral_gpu", 70):
        res.append(Ocupante("juego", f"uso de GPU {gpu_3d} %"))
    # 2. proyectos
    vistos: set[str] = set()
    for p in cola.get("proyectos", []):
        if p.lower() in nombres_l:
            res.append(Ocupante("proyecto", p))
            vistos.add(p.lower())
    ignorar = {n.lower() for n in cola.get("ignorar_vram", [])}
    umbral = cola.get("vram_umbral_mb", 2048)
    for pid, mb in vram_mb.items():
        nombre = procesos.get(pid)
        if (nombre is None or mb < umbral or pid in excluidos
                or nombre.lower() in ignorar or nombre.lower() in vistos):
            continue
        vistos.add(nombre.lower())
        res.append(Ocupante("proyecto", nombre))
    # 3. otros modelos de Ollama
    propios = set(cola.get("modelos_cola", []))
    for m in modelos_ollama:
        if m not in propios:
            res.append(Ocupante("ollama", m))
    for m in esperando or []:
        o = Ocupante("ollama", f"petición local en espera ({m})")
        if o not in res:
            res.append(o)
    return res


def estado_relevo(ahora: datetime | None = None) -> dict | None:
    """Estado del relevo de Ollama si se escribió hace menos de 10 s; si no (o ilegible), None."""
    est = leer_json("relevo_ollama", None)
    if not isinstance(est, dict):
        return None
    try:
        edad = ((ahora or datetime.now()) - datetime.fromisoformat(est["t"])).total_seconds()
    except (KeyError, TypeError, ValueError):
        return None
    return est if 0 <= edad < 10 else None


def esperando_del_relevo(ahora: datetime | None = None) -> list[str]:
    est = estado_relevo(ahora)
    lista = est.get("locales_esperando") if est else None
    return [str(m) for m in lista] if isinstance(lista, list) else []


def _modelos_ollama() -> list[str]:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=3) as resp:
            return [m.get("name", "") for m in json.load(resp).get("models", []) if m.get("name")]
    except (OSError, ValueError):
        return []


def ocupantes_ahora(cfg: dict) -> list[Ocupante]:
    cola = cfg.get("cola_gpu", {})
    procesos = _nombres()
    padres = _padres_llama_server() if any(
        n.lower() == "llama-server.exe" for n in procesos.values()) else {}
    de_cola = pids_cola(cola.get("puerto_whisper", 9000))
    for puerto in cola.get("puertos_whisper_prueba", []):
        de_cola.update(pids_cola(puerto))
    csv_3d = _ejecutar(["typeperf", _CONTADOR_3D, "-sc", "1"]).strip()
    gpu_3d = juego.gpu_ajena_de_csv(csv_3d, de_cola | juego.pids_ollama())
    vram = vram_por_pid_de_csv(_ejecutar(["typeperf", _CONTADOR_VRAM, "-sc", "1"]).strip())
    return ocupantes(procesos, gpu_3d, vram, _modelos_ollama(), cfg, de_cola, padres,
                     esperando=esperando_del_relevo())
