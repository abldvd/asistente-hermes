"""Vigía de juegos: cada 30 s, si hay un juego abierto, descarga de la GPU los modelos de Ollama.

Ollama sigue abierto (sin modelos ocupa muy poca VRAM) y vuelve a cargar el modelo cuando se le pida.
Se lanza al iniciar sesión con pythonw (sin ventana); una sola instancia gracias a un puerto local.
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import traceback
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from asistente import cola_acciones, cola_gpu, gpu_uso, juego, pausa_manual
from asistente.estado import RAIZ, cargar_config, estado_dir

OLLAMA = "http://127.0.0.1:11434"
INTERVALO_S = 30
_PUERTO_INSTANCIA = 47811
_RELANZAR_RELEVO_S = 60
_ultimo_lanzamiento: float | None = None


def modelos_cargados() -> list[str]:
    with urllib.request.urlopen(f"{OLLAMA}/api/ps", timeout=5) as r:
        return [m["name"] for m in json.load(r).get("models", [])]


def descargar(modelo: str) -> None:
    datos = json.dumps({"model": modelo, "keep_alive": 0}).encode()
    req = urllib.request.Request(f"{OLLAMA}/api/generate", data=datos,
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=30).read()


def paso(juego: bool, cargados: Callable[[], list[str]], descargar: Callable[[str], None]) -> int:
    """Una vuelta del bucle. Devuelve cuántos modelos se han descargado."""
    if not juego:
        return 0
    n = 0
    try:
        for m in cargados():
            descargar(m)
            n += 1
    except (OSError, ValueError):
        pass
    return n


def _juego_por_procesos_o_gpu(cfg: dict) -> bool:
    return juego.hay_juego(juego.procesos_activos(), cfg["juegos"], juego.gpu_para_juego(),
                           cfg["umbral_gpu"])


def _log(ahora: datetime, texto: str) -> None:
    try:
        with open(estado_dir() / "vigia.log", "a", encoding="utf-8") as f:
            f.write(f"{ahora:%Y-%m-%d %H:%M:%S} {texto}\n")
    except OSError:
        pass


def _fusionar(previo, nuevo) -> list[str]:
    return list(dict.fromkeys([*(previo or []), *(nuevo or [])]))


_REINTENTO_MIN = 5  # como mucho un reintento de reanudación cada 5 min


def _foto_lingarr(lingarr_abierto: Callable[[dict], bool], cfg: dict) -> bool:
    try:
        return bool(lingarr_abierto(cfg))
    except Exception:
        return False


def _reanudar_y_anotar(est: dict, cfg: dict, ahora: datetime, cortado: list[str], reanudar: Callable) -> None:
    """Marca el intento (se guarda antes, por si el proceso muere), reanuda y deja el reintento pendiente
    solo si fallaron pasos críticos (Whisper no ha vuelto)."""
    est["intento_reanudar"] = ahora.isoformat()
    cola_gpu.guardar(est)
    fallos = list(reanudar(cfg, cortado) or [])
    criticos = [f for f in fallos if f in cola_acciones.CRITICOS]
    if criticos:
        est["cortado"] = cortado
        _log(ahora, f"reanudación incompleta ({', '.join(criticos)}); reintento en {_REINTENTO_MIN} min")
    else:
        est["cortado"] = []
        est.pop("intento_reanudar", None)


def _toca_reintento(est: dict, ahora: datetime) -> bool:
    if not (est.get("cortado") or est.get("intento_reanudar")):
        return False
    try:
        ultimo = datetime.fromisoformat(est["intento_reanudar"]) if est.get("intento_reanudar") else None
    except (TypeError, ValueError):
        ultimo = None
    return ultimo is None or ahora - ultimo >= timedelta(minutes=_REINTENTO_MIN)


def paso_cola(cfg: dict, ahora: datetime,
              ocupantes: Callable[[dict], list] = gpu_uso.ocupantes_ahora,
              manual: Callable[[], list] = pausa_manual.ocupantes,
              pausar: Callable = cola_acciones.pausar,
              reanudar: Callable = cola_acciones.reanudar,
              whisper_vivo: Callable[[dict], bool] = lambda cfg: bool(
                  gpu_uso.pids_cola(cfg["cola_gpu"]["puerto_whisper"])),
              lingarr_abierto: Callable[[dict], bool] = cola_acciones.cortar_lingarr,
              descargar_cola: Callable[[dict], list[str]] = cola_acciones.descargar_modelos_cola) -> list[dict]:
    """Una vuelta de la cola de GPU. Devuelve los eventos emitidos ([] si algo falla)."""
    try:
        occ = [*manual(), *ocupantes(cfg)]
    except Exception:
        return []
    est, eventos = cola_gpu.decidir(cola_gpu.cargar(), occ, ahora, cfg["cola_gpu"]["reanudar_min"])
    reanuda = next((e for e in eventos if e["evento"] == "reanuda"), None)
    if any(e["evento"] == "pausa" for e in eventos):
        # Foto de Lingarr ANTES de guardar 'pausada': el relevo corta en ~1 s y luego ya no se ve.
        lingarr = _foto_lingarr(lingarr_abierto, cfg)
        est.pop("intento_reanudar", None)  # la próxima reanudación lo relanza todo
        cola_gpu.guardar(est)  # 'pausada' ya: el relevo corta antes de que Lingarr recargue modelos
        cortado = _fusionar(est.get("cortado"), pausar(cfg, lingarr=lingarr))
        est["cortado"] = cortado
        for e in eventos:
            if e["evento"] == "pausa":
                e["cortado"] = list(cortado)
        _log(ahora, f"cola pausada ({est['tipo']}: {est['motivo']}); cortado: {', '.join(cortado) or '-'}")
    elif reanuda:
        cortado = list(est.get("cortado") or [])
        cola_gpu.guardar(est)  # primero 'activa' (start-whisper.ps1 mira el estado), con cortado intacto
        cola_gpu.registrar(eventos)
        _log(ahora, f"cola reanudada tras {reanuda.get('duracion_min')} min; reanudando: {', '.join(cortado) or '-'}")
        _reanudar_y_anotar(est, cfg, ahora, cortado, reanudar)
        cola_gpu.guardar(est)
        return eventos
    elif est["estado"] == "activa" and not eventos and not occ and _toca_reintento(est, ahora):
        _reanudar_y_anotar(est, cfg, ahora, list(est.get("cortado") or []), reanudar)
    elif est["estado"] == "pausada" and not eventos:
        if whisper_vivo(cfg):
            est["cortado"] = _fusionar(est.get("cortado"), pausar(cfg))
        try:
            descargados = descargar_cola(cfg)  # Lingarr u otro cliente pudo recargarlos
        except Exception:
            descargados = []
        if descargados:
            _log(ahora, f"cola en pausa: descargado(s) de nuevo {', '.join(descargados)}")
    cola_gpu.guardar(est)
    cola_gpu.registrar(eventos)
    return eventos


def _conectar(host: str, puerto: int) -> None:
    socket.create_connection((host, puerto), timeout=2).close()


def _lanzar_relevo() -> None:
    exe = Path(sys.executable).with_name("pythonw.exe")
    flags = (getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
             | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    subprocess.Popen([str(exe) if exe.exists() else sys.executable, "-m", "asistente.relevo_ollama"],
                     cwd=str(RAIZ), creationflags=flags, close_fds=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def asegurar_relevo(cfg: dict, conectar: Callable[[str, int], None] = _conectar,
                    lanzar: Callable[[], None] = _lanzar_relevo,
                    ahora: Callable[[], float] = time.monotonic) -> bool:
    """Si nada escucha en el puerto del relevo, lo lanza (como mucho una vez por minuto). True si lo lanzó."""
    global _ultimo_lanzamiento
    relevo = cfg.get("cola_gpu", {}).get("relevo")
    if not relevo:
        return False
    puerto = int(relevo["escucha"].rpartition(":")[2])
    try:
        conectar("127.0.0.1", puerto)
        return False
    except OSError:
        pass
    t = ahora()
    if _ultimo_lanzamiento is not None and t - _ultimo_lanzamiento < _RELANZAR_RELEVO_S:
        return False
    _ultimo_lanzamiento = t
    lanzar()
    return True


_FALLO_CADA_S = 600
_ultimo_fallo: dict[str, float] = {}


def _anotar_fallo(nombre: str, e: BaseException, t: float) -> None:
    """Una línea en vigia.log con tipo, mensaje y último marco; como mucho una vez cada 10 min por paso."""
    previo = _ultimo_fallo.get(nombre)
    if previo is not None and t - previo < _FALLO_CADA_S:
        return
    _ultimo_fallo[nombre] = t
    marcos = traceback.extract_tb(e.__traceback__)
    donde = f" ({Path(marcos[-1].filename).name}:{marcos[-1].lineno} {marcos[-1].name})" if marcos else ""
    _log(datetime.now(), f"error en {nombre}: {type(e).__name__}: {e}{donde}")


def _paso_juego() -> None:
    juego_abierto = _juego_por_procesos_o_gpu(cargar_config())
    n = paso(juego_abierto or pausa_manual.activa(), modelos_cargados, descargar)
    if n:
        causa = "juego abierto" if juego_abierto else "pausa manual"
        _log(datetime.now(), f"{causa}: {n} modelo(s) descargado(s)")


def _pasos_vuelta() -> list[tuple[str, Callable[[], object]]]:
    # El relevo primero: con Ollama en 11435 todo pasa por él, y paso_cola puede tardar minutos.
    return [("relevo", lambda: asegurar_relevo(cargar_config())),
            ("juego", _paso_juego),
            ("cola", lambda: paso_cola(cargar_config(), datetime.now()))]


def vuelta(pasos: list[tuple[str, Callable[[], object]]] | None = None,
           reloj: Callable[[], float] = time.monotonic) -> None:
    for nombre, f in (pasos if pasos is not None else _pasos_vuelta()):
        try:
            f()
        except Exception as e:
            _anotar_fallo(nombre, e, reloj())


def esperar(segundos: float, firma: Callable[[], float] = pausa_manual.firma,
            sleep: Callable[[float], None] = time.sleep, paso: float = 1.0,
            inicial: float | None = None) -> None:
    """Duerme hasta `segundos`, pero vuelve en cuanto cambia la marca de pausa manual.
    `inicial`: marca tomada antes de la vuelta, para notar un cambio ocurrido durante ella."""
    if inicial is None:
        inicial = firma()
    transcurrido = 0.0
    while transcurrido < segundos:
        sleep(paso)
        transcurrido += paso
        if firma() != inicial:
            return


def ciclo(vuelta_fn: Callable[[], None] = None, esperar_fn: Callable[..., None] = None,
          firma: Callable[[], float] = pausa_manual.firma) -> None:
    """Una vuelta y su espera; la marca de pausa se toma ANTES de la vuelta (paso_cola puede tardar minutos)."""
    inicial = firma()
    (vuelta_fn or vuelta)()
    (esperar_fn or esperar)(INTERVALO_S, inicial=inicial)


def main() -> int:
    try:
        candado = socket.socket()
        candado.bind(("127.0.0.1", _PUERTO_INSTANCIA))
    except OSError:
        return 0  # ya hay un vigía en marcha
    try:
        asegurar_relevo(cargar_config())  # al arrancar, antes de nada
    except Exception as e:
        _anotar_fallo("relevo", e, time.monotonic())
    while True:
        ciclo()


if __name__ == "__main__":
    sys.exit(main())
