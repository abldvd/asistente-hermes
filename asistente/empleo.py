"""Cron `empleo` (--no-agent): lanza el Job Hunter detrás de la compuerta y resume el día.

Su salida se entrega tal cual por Telegram (tema Empleo); vacía = silencio. El Job Hunter sigue
usando `claude -p` por dentro, por eso la compuerta exige cuota de Claude.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, time
from pathlib import Path
from typing import Callable

from asistente.compuerta import consultar, marcar_hecho, terminar
from asistente.estado import cargar_config
from asistente.rutas import python_de_venv, ruta

TAREA = "empleo"


def _cfg() -> dict:
    return {"dir": "E:/job-hunter", "desde": "08:00", "max_lineas": 5, "timeout_s": 3300,
            **cargar_config().get("empleo", {})}


def _leer(p: Path) -> list:
    try:
        datos = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [d for d in datos if isinstance(d, dict)] if isinstance(datos, list) else []


def _linea(o: dict) -> str:
    lugar = f" ({o['ubicacion']})" if o.get("ubicacion") else ""
    return f"• {o.get('puntuacion')} · {o.get('titulo')} — {o.get('empresa')}{lugar} {o.get('url', '')}".rstrip()


def resumen(salida: Path, umbral: int, max_lineas: int) -> str:
    ofertas = sorted(_leer(salida / "puntuadas.json"), key=lambda o: o.get("puntuacion") or 0, reverse=True)
    buenas = [o for o in ofertas if (o.get("puntuacion") or 0) >= umbral]
    dia = datetime.strptime(salida.name, "%Y-%m-%d") if salida.name[:4].isdigit() else None
    cab = f"💼 Job Hunter {dia:%d-%m}" if dia else "💼 Job Hunter"
    partes = [f"{cab}: {len(ofertas)} ofertas puntuadas, {len(buenas)} ≥ {umbral}"]
    partes += [_linea(o) for o in buenas[:max_lineas]]
    plan_b = sorted(_leer(salida / "plan_b.json"), key=lambda o: o.get("puntuacion") or 0, reverse=True)
    if plan_b:
        m = plan_b[0]
        partes.append(f"Plan B: {len(plan_b)} (mejor: {m.get('puntuacion')} · {m.get('titulo')} — {m.get('empresa')})")
    partes.append(f"Página: {salida / 'index.html'}")
    return "\n".join(partes)


def lanzar_job_hunter(dir_jh: Path, log: Path, timeout_s: int) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    with open(log, "a", encoding="utf-8") as f:
        try:
            return subprocess.run([str(python_de_venv(dir_jh)), "-m", "jobhunter.run"], cwd=dir_jh, env=env,
                                  stdout=f, stderr=subprocess.STDOUT, timeout=timeout_s).returncode
        except subprocess.TimeoutExpired:
            return 124


def _umbral(dir_jh: Path) -> int:
    try:
        return int(json.loads((dir_jh / "config.json").read_text(encoding="utf-8")).get("umbral", 55))
    except (OSError, ValueError, TypeError):
        return 55


def ejecutar(ahora: datetime, lanzar: Callable[[Path, Path, int], int] = lanzar_job_hunter) -> str:
    cfg = _cfg()
    if ahora.time() < time.fromisoformat(cfg["desde"]):
        return ""
    decision, motivos = consultar(TAREA, requiere_claude=True)
    if decision == "SALTAR":
        return f"⏭️ Job Hunter de hoy saltado: {motivos}"
    if decision != "EJECUTAR":
        return ""
    dir_jh = ruta(cfg["dir"], "JOB_HUNTER_DIR")
    hoy = ahora.date().isoformat()
    log = dir_jh / "logs" / f"{hoy}.log"
    codigo = lanzar(dir_jh, log, int(cfg["timeout_s"]))
    marcar_hecho(TAREA, ahora)
    salida = dir_jh / "salidas" / hoy
    texto = resumen(salida, _umbral(dir_jh), int(cfg["max_lineas"])) if (salida / "puntuadas.json").exists() else ""
    if codigo != 0:
        return "\n".join(p for p in [f"⚠️ Job Hunter falló (código {codigo}). Log: {log}", texto] if p)
    return texto


def ejecutar_seguro(ahora: datetime, lanzar: Callable[[Path, Path, int], int] = lanzar_job_hunter) -> str:
    try:
        return ejecutar(ahora, lanzar)
    except Exception as e:
        terminar(TAREA)
        return f"⚠️ Job Hunter: {type(e).__name__}: {str(e)[:160]}"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    mensaje = ejecutar_seguro(datetime.now())
    if mensaje:
        print(mensaje)
    return 0


if __name__ == "__main__":
    sys.exit(main())
