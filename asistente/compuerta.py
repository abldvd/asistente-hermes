"""Compuerta de tareas programadas.

Cada cron de Hermes se ejecuta cada 30 min dentro de una ventana y consulta esta compuerta,
que decide si la tarea corre ahora, espera (GPU no disponible), se salta
(pasado el retraso máximo) o ya se hizo hoy. Eso cubre también los días con el PC apagado
a la hora prevista.

Códigos de salida: 0 EJECUTAR, 10 ESPERAR, 11 SALTAR (avisar), 12 HECHO/YA_SALTADO/EN_CURSO (silencio).

Al EJECUTAR se guarda una marca "en curso" (PID y hora) para que una tarea larga no arranque dos
veces; marcar_hecho() o terminar() la borran. Una marca de un PID muerto, del propio proceso o con
más de en_curso_max_h horas no bloquea.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime, timedelta

from asistente.estado import cargar_config, escribir_json, leer_json

CODIGOS = {"EJECUTAR": 0, "ESPERAR": 10, "SALTAR": 11, "HECHO": 12, "YA_SALTADO": 12, "EN_CURSO": 12}
EN_CURSO_MAX_H = 3


def _estado_de_hoy(estado: dict, hoy: date) -> dict:
    if estado.get("fecha") == hoy.isoformat():
        return dict(estado)
    return {"fecha": hoy.isoformat(), "primer_intento": None, "hecho": False, "saltado": False}


def decidir(tarea: str, ahora: datetime, impedida: bool, estado: dict,
            retraso_max_h: float, en_curso_vivo: bool = False) -> tuple[str, dict]:
    est = _estado_de_hoy(estado, ahora.date())
    if est["hecho"]:
        return "HECHO", est
    if est["saltado"]:
        return "YA_SALTADO", est
    if en_curso_vivo:
        return "EN_CURSO", est
    if impedida:
        if est["primer_intento"] is None:
            est["primer_intento"] = ahora.isoformat()
        if ahora - datetime.fromisoformat(est["primer_intento"]) > timedelta(hours=retraso_max_h):
            est["saltado"] = True
            return "SALTAR", est
        return "ESPERAR", est
    return "EJECUTAR", est


def _pid_vivo(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _marca_viva(est: dict, ahora: datetime, max_h: float) -> bool:
    marca = est.get("en_curso")
    if not isinstance(marca, dict):
        return False
    try:
        pid, desde = int(marca["pid"]), datetime.fromisoformat(marca["desde"])
    except (KeyError, TypeError, ValueError):
        return False
    if pid == os.getpid() or ahora - desde > timedelta(hours=max_h):
        return False
    return _pid_vivo(pid)


def _dia_de_inicio(est: dict) -> date | None:
    """Día en que empezó la ejecución en curso (su marca); None si no hay marca."""
    marca = est.get("en_curso")
    try:
        return datetime.fromisoformat(marca["desde"]).date()
    except (TypeError, KeyError, ValueError):
        return None


def marcar_hecho(tarea: str, ahora: datetime | None = None) -> None:
    """Marca hecho el día en que empezó la tarea (aunque termine pasada la medianoche)."""
    ahora = ahora or datetime.now()
    clave = f"compuerta_{tarea}"
    previo = leer_json(clave, {})
    previo = previo if isinstance(previo, dict) else {}
    est = _estado_de_hoy(previo, _dia_de_inicio(previo) or ahora.date())
    est.pop("en_curso", None)
    est["hecho"] = True
    escribir_json(clave, est)


def terminar(tarea: str) -> None:
    """Borra la marca "en curso" sin marcar hecho (la tarea falló o se reintentará)."""
    clave = f"compuerta_{tarea}"
    est = leer_json(clave, {})
    if isinstance(est, dict) and "en_curso" in est:
        est.pop("en_curso")
        escribir_json(clave, est)


def gpu_impedida(cfg: dict) -> list[str]:
    """Motivos por los que la GPU no está disponible ahora (ninguno hasta conectar la cola externa)."""
    return []


def consultar(tarea: str, usa_gpu: bool = True) -> tuple[str, str]:
    """Decide y guarda el estado. Devuelve (decisión, motivos legibles).

    usa_gpu=False: la tarea no carga modelos locales, así que la GPU no la retrasa."""
    cfg = cargar_config()
    clave = f"compuerta_{tarea}"
    ahora = datetime.now()
    previo = leer_json(clave, {})
    est = _estado_de_hoy(previo if isinstance(previo, dict) else {}, ahora.date())
    motivos = gpu_impedida(cfg) if usa_gpu else []
    vivo = _marca_viva(est, ahora, cfg.get("en_curso_max_h", EN_CURSO_MAX_H))
    decision, est = decidir(tarea, ahora, bool(motivos), est, cfg["retraso_max_h"], vivo)
    if decision == "EJECUTAR":
        est["en_curso"] = {"pid": os.getpid(), "desde": ahora.isoformat()}
    escribir_json(clave, est)
    return decision, ", ".join(motivos) or "sin impedimentos"


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="asistente.compuerta", allow_abbrev=False)
    p.add_argument("--tarea", required=True)
    p.add_argument("--hecho", action="store_true", help="marca la tarea como hecha hoy")
    a = p.parse_args(argv)
    if a.hecho:
        marcar_hecho(a.tarea)
        print(f"DECISION: HECHO — {a.tarea} marcada como hecha hoy")
        return 0
    decision, motivos = consultar(a.tarea)
    print(f"DECISION: {decision} — {motivos}")
    return CODIGOS[decision]

if __name__ == "__main__":
    sys.exit(main())
