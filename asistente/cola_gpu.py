"""Cola de GPU: máquina de estados que pausa trabajos de fondo mientras el usuario juega o usa un proyecto.

Estado en estado/cola_gpu.json, eventos en estado/cola_gpu_eventos.jsonl.
Código de salida de `estado`: 0 ACTIVA, 10 PAUSADA.
`pausar` / `reanudar` ponen y quitan la pausa manual (asistente.pausa_manual).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta

from asistente import pausa_manual
from asistente.estado import estado_dir, escribir_json, leer_json
from asistente.gpu_uso import Ocupante

NOMBRE = "cola_gpu"
PRIORIDAD = ("manual", "juego", "proyecto", "ollama")


def _defecto() -> dict:
    return {"estado": "activa", "tipo": None, "motivo": None, "desde": None, "libre_desde": None}


def cargar() -> dict:
    est = leer_json(NOMBRE, None)
    if not isinstance(est, dict):
        return _defecto()
    return {**_defecto(), **est}


def guardar(est: dict) -> None:
    escribir_json(NOMBRE, est)


def _dominante(ocupantes: list[Ocupante]) -> tuple[str, str]:
    for tipo in PRIORIDAD:
        nombres = [o.nombre for o in ocupantes if o.tipo == tipo]
        if nombres:
            return tipo, ", ".join(nombres)
    tipo = ocupantes[0].tipo
    return tipo, ", ".join(o.nombre for o in ocupantes if o.tipo == tipo)


def decidir(est: dict, ocupantes: list[Ocupante], ahora: datetime,
            reanudar_min: float) -> tuple[dict, list[dict]]:
    """Función pura: devuelve (estado nuevo, eventos). Conserva claves desconocidas."""
    est = {**_defecto(), **est}
    t = ahora.isoformat()
    eventos: list[dict] = []
    if ocupantes:
        tipo, motivo = _dominante(ocupantes)
        if est["estado"] == "activa":
            est.update(estado="pausada", tipo=tipo, motivo=motivo, desde=t, libre_desde=None)
            eventos.append({"evento": "pausa", "tipo": tipo, "motivo": motivo, "t": t})
        else:
            cambio = tipo != est["tipo"]
            est.update(tipo=tipo, motivo=motivo, libre_desde=None)
            if cambio:
                eventos.append({"evento": "cambio", "tipo": tipo, "motivo": motivo, "t": t})
    elif est["estado"] == "pausada":
        if est["libre_desde"] is None:
            est["libre_desde"] = t
        libre = datetime.fromisoformat(est["libre_desde"])
        # quitar la pausa manual reanuda en la siguiente vuelta, sin esperar los minutos libres
        if est["tipo"] == "manual" or ahora - libre >= timedelta(minutes=reanudar_min):
            desde = datetime.fromisoformat(est["desde"]) if est.get("desde") else libre
            eventos.append({"evento": "reanuda", "tipo": est["tipo"], "motivo": est["motivo"],
                            "t": t, "duracion_min": int((ahora - desde).total_seconds() // 60)})
            est.update(estado="activa", tipo=None, motivo=None, desde=t, libre_desde=None)
    return est, eventos


def registrar(eventos: list[dict]) -> None:
    if not eventos:
        return
    with open(estado_dir() / f"{NOMBRE}_eventos.jsonl", "a", encoding="utf-8") as f:
        for e in eventos:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


def pausada() -> bool:
    return cargar()["estado"] == "pausada"


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="asistente.cola_gpu", allow_abbrev=False)
    p.add_argument("orden", choices=["estado", "pausar", "reanudar"])
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    if args.orden == "pausar":
        pausa_manual.poner(datetime.now())
        return 0
    if args.orden == "reanudar":
        pausa_manual.quitar()
        return 0
    est = cargar()
    codigo = 10 if est["estado"] == "pausada" else 0
    if args.json:
        print(json.dumps({"estado": est["estado"], "tipo": est["tipo"], "motivo": est["motivo"],
                          "desde": est["desde"], "manual": pausa_manual.desde(),
                          "cortado": est.get("cortado") or []}, ensure_ascii=False))
    elif codigo:
        print(f"PAUSADA — {est['tipo']}: {est['motivo']}")
    else:
        print("ACTIVA")
    return codigo


if __name__ == "__main__":
    sys.exit(main())
