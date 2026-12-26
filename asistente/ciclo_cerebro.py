"""Ciclo de second-brain en el clúster (cron --no-agent, cada 5 min).

Cada paso: sin Job en vuelo, la compuerta enciende el PC en su franja y, con la cola libre, crea uno desde el CronJob
`cerebro`; con Job en vuelo, mira su resultado. Devuelve el aviso para Telegram (vacío = silencio).
El estado vive en estado/ciclo_cerebro.json.
"""
from __future__ import annotations

import re
import sys
from datetime import datetime, time
from zoneinfo import ZoneInfo

from asistente import compuerta
from asistente.cluster import Ejecutar, Fallo, _kubectl, _kubectl_json, ejecutar_kubectl
from asistente.estado import escribir_json, leer_json

_NS = "second-brain"
_CRONJOB = "cerebro"
_TAREA = "cerebro"
_ESTADO = "ciclo_cerebro"
_INICIO = time(4, 15)
_MAX_DETALLE = 8
# En orden de importancia: con muchas fuentes ausentes, el recorte se lleva las últimas
_DETALLE = ("error:", "fase generativa diferida:", "portadas:", "ingest:", "fuente ausente:")
_INGESTA_SIN_FALLOS = re.compile(r"cambios pendientes: 0; cola restante: \d+, fallidos: 0, cortados: 0$")


def _con(lineas: list[str], prefijo: str) -> list[str]:
    return [x for x in lineas if x.startswith(prefijo)]


def _es_memoria_o_guia(ausente: str) -> bool:
    # Por qué así: son los textos de recolector.ausentes() de second-brain; las guías viven en guias-k3s
    return "no hay ninguna memoria en " in ausente or (
        "no hay ningún documento en " in ausente and "/guias" in ausente)


def _faltan_memorias_o_guias(lineas: list[str]) -> bool:
    return any(map(_es_memoria_o_guia, _con(lineas, "fuente ausente: ")))


def _solo_faltan_memorias_o_guias(lineas: list[str]) -> bool:
    """La salida 2 no tiene otra causa que las memorias o guías ausentes."""
    ausentes = _con(lineas, "fuente ausente: ")
    return (bool(ausentes) and all(map(_es_memoria_o_guia, ausentes))
            and "portadas: 0 fallidas" in lineas
            and any(_INGESTA_SIN_FALLOS.search(x) for x in _con(lineas, "ingest: "))
            and not _con(lineas, "fase generativa diferida:"))


def _jobs(ejecutar: Ejecutar) -> list[dict]:
    return _kubectl_json(ejecutar, "-n", _NS, "get", "jobs").get("items") or []


def _fin(job: dict) -> dict | None:
    """La condición Complete o Failed del Job; None mientras corre."""
    return next((c for c in job.get("status", {}).get("conditions") or []
                 if c.get("type") in ("Complete", "Failed") and c.get("status") == "True"), None)


def _del_cronjob(job: dict) -> bool:
    return any(o.get("kind") == "CronJob" and o.get("name") == _CRONJOB
               for o in job["metadata"].get("ownerReferences") or [])


def _codigo(pod: dict) -> int | None:
    for c in pod.get("status", {}).get("containerStatuses") or []:
        if c.get("name") == "cerebro":
            return (c.get("state", {}).get("terminated") or {}).get("exitCode")
    return None


def _resultado(nombre: str, ejecutar: Ejecutar) -> tuple[int | None, list[str]]:
    """Código de salida del contenedor cerebro y las líneas de su log; (None, []) si no llegó a terminar."""
    pods = _kubectl_json(ejecutar, "-n", _NS, "get", "pods", "-l", f"job-name={nombre}").get("items") or []
    for pod in pods:
        codigo = _codigo(pod)
        if codigo is not None:
            log = _kubectl(ejecutar, "-n", _NS, "logs", pod["metadata"]["name"], "-c", "cerebro")
            return codigo, [x.strip() for x in log.splitlines()]
    return None, []


def _aviso(nombre: str, fin: dict, codigo: int | None, lineas: list[str], fuentes_vistas: bool) -> str:
    if fin["type"] == "Complete":
        diferida = _con(lineas, "fase generativa diferida:")
        if diferida and _con(lineas, "ingest: fuentes ingeridas: 0,"):
            return f"El ciclo de second-brain ({nombre}) terminó, pero no ha ingerido nada.\n{diferida[0][:200]}"
        return ""
    if codigo == 2 and not fuentes_vistas and _solo_faltan_memorias_o_guias(lineas):
        return ""
    causa = f"código {codigo}" if codigo is not None else fin.get("reason", "sin motivo")
    detalle = [x[:200] for prefijo in _DETALLE for x in _con(lineas, prefijo)][:_MAX_DETALLE]
    return "\n".join([f"El ciclo de second-brain ha fallado ({nombre}, {causa}).", *detalle])


def _vigilar(estado: dict, ejecutar: Ejecutar) -> str:
    nombre = estado["job"]
    job = next((j for j in _jobs(ejecutar) if j["metadata"]["name"] == nombre), None)
    if job is None:
        del estado["job"]
        return f"El Job {nombre} del ciclo de second-brain ya no existe; no sé cómo terminó."
    fin = _fin(job)
    if fin is None:
        return ""
    codigo, lineas = _resultado(nombre, ejecutar)
    aviso = _aviso(nombre, fin, codigo, lineas, estado.get("fuentes_vistas", False))
    # Por qué: la ausencia se calla solo hasta haber visto un ciclo con todas las memorias y guías
    if _con(lineas, "recolectar:") and not _faltan_memorias_o_guias(lineas):
        estado["fuentes_vistas"] = True
    del estado["job"]
    return aviso


def _lanzar(estado: dict, ahora: datetime, ejecutar: Ejecutar) -> str:
    if ahora.time() < _INICIO:
        return ""
    decision, motivo = compuerta.consultar(_TAREA, puede_despertar=True, ahora=ahora)
    if decision != "EJECUTAR":
        return motivo if decision == "AVISAR" else ""
    try:
        # Por qué: concurrencyPolicy no ve los Jobs creados a mano y dos ciclos chocan en el cerrojo de la bóveda
        if any(_del_cronjob(j) and _fin(j) is None for j in _jobs(ejecutar)):
            return ""
        nombre = f"cerebro-hermes-{ahora:%Y%m%d-%H%M}"
        _kubectl(ejecutar, "-n", _NS, "create", "job", f"--from=cronjob/{_CRONJOB}", nombre)
        estado["job"] = nombre
        compuerta.marcar_hecho(_TAREA, ahora)
        return ""
    finally:
        compuerta.terminar(_TAREA)


def paso(ahora: datetime, ejecutar: Ejecutar = ejecutar_kubectl) -> str:
    """Un paso del cron; `ahora` es la hora de Canarias. Devuelve el aviso o vacío."""
    estado = leer_json(_ESTADO, {})
    try:
        aviso = _vigilar(estado, ejecutar) if estado.get("job") else _lanzar(estado, ahora, ejecutar)
    except Fallo as e:
        hoy = ahora.date().isoformat()
        accion = "vigilar" if estado.get("job") else "lanzar"
        aviso = "" if estado.get("error_dia") == hoy else f"No puedo {accion} el ciclo de second-brain: {e}"
        estado["error_dia"] = hoy
    escribir_json(_ESTADO, estado)
    return aviso


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    aviso = paso(datetime.now(ZoneInfo("Atlantic/Canary")))
    if aviso:
        print(aviso)
    return 0
