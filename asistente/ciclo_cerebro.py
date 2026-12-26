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
_INICIO = time(*compuerta._HORAS_ENCENDIDO[_TAREA])
_MAX_DETALLE = 8
_INTENTOS_LOG = 3
# En orden de importancia: con muchas fuentes ausentes, el recorte se lleva las últimas
_DETALLE = ("error:", "fase generativa diferida:", "portadas:", "ingest:", "fuente ausente:")
_INGESTA = re.compile(r"cambios pendientes: (\d+); cola restante: \d+, fallidos: (\d+), cortados: (\d+)$")


def _con_prefijo(lineas: list[str], prefijo: str) -> list[str]:
    return [x for x in lineas if x.startswith(prefijo)]


def _es_memoria_o_guia(ausente: str) -> bool:
    # Por qué así: son los textos de recolector.ausentes() de second-brain; las guías viven en guias-k3s
    return "no hay ninguna memoria en " in ausente or (
        "no hay ningún documento en " in ausente and "/guias" in ausente)


def _faltan_memorias_o_guias(lineas: list[str]) -> bool:
    return any(map(_es_memoria_o_guia, _con_prefijo(lineas, "fuente ausente: ")))


def _ingesta(lineas: list[str]) -> tuple[int, int, int] | None:
    """(cambios pendientes, fallidos, cortados) del resumen de la ingesta."""
    for x in _con_prefijo(lineas, "ingest: "):
        if m := _INGESTA.search(x):
            return int(m[1]), int(m[2]), int(m[3])
    return None


def _solo_faltan_memorias_o_guias(lineas: list[str], fallos_previos: list[int]) -> bool:
    """La salida 2 no tiene otra causa que las memorias o guías ausentes."""
    ausentes = _con_prefijo(lineas, "fuente ausente: ")
    ingesta = _ingesta(lineas)
    # Por qué: second-brain solo sale con 2 por fallos nuevos, y el log da los totales acumulados
    return (bool(ausentes) and all(map(_es_memoria_o_guia, ausentes))
            and "portadas: 0 fallidas" in lineas
            and ingesta is not None and ingesta[0] == 0
            and ingesta[1] <= fallos_previos[0] and ingesta[2] <= fallos_previos[1]
            and not _con_prefijo(lineas, "fase generativa diferida:"))


def _jobs(ejecutar: Ejecutar) -> list[dict]:
    return _kubectl_json(ejecutar, "-n", _NS, "get", "jobs").get("items") or []


def _fin(job: dict) -> dict | None:
    """La condición Complete o Failed del Job; None mientras corre."""
    return next((c for c in job.get("status", {}).get("conditions") or []
                 if c.get("type") in ("Complete", "Failed") and c.get("status") == "True"), None)


def _del_cronjob(job: dict) -> bool:
    return any(o.get("kind") == "CronJob" and o.get("name") == _CRONJOB
               for o in job["metadata"].get("ownerReferences") or [])


def _terminado(pod: dict) -> dict | None:
    for c in pod.get("status", {}).get("containerStatuses") or []:
        if c.get("name") == "cerebro":
            return c.get("state", {}).get("terminated")
    return None


def _ultimo_intento(nombre: str, ejecutar: Ejecutar) -> tuple[int | None, str | None]:
    """Código de salida y pod del último intento terminado; (None, None) si ninguno llegó a terminar."""
    pods = _kubectl_json(ejecutar, "-n", _NS, "get", "pods", "-l", f"job-name={nombre}").get("items") or []
    terminados = [(t, pod["metadata"]["name"]) for pod in pods if (t := _terminado(pod))]
    if not terminados:
        return None, None
    fin, pod = max(terminados, key=lambda x: x[0].get("finishedAt") or "")
    return fin.get("exitCode"), pod


def _log(pod: str, ejecutar: Ejecutar) -> list[str]:
    return [x.strip() for x in _kubectl(ejecutar, "-n", _NS, "logs", pod, "-c", "cerebro").splitlines()]


def _aviso(nombre: str, fin: dict, codigo: int | None, lineas: list[str], estado: dict) -> str:
    if fin["type"] == "Complete":
        diferida = _con_prefijo(lineas, "fase generativa diferida:")
        if diferida and _con_prefijo(lineas, "ingest: fuentes ingeridas: 0,"):
            return f"El ciclo de second-brain ({nombre}) terminó, pero no ha ingerido nada.\n{diferida[0][:200]}"
        return ""
    if (codigo == 2 and not estado.get("fuentes_vistas")
            and _solo_faltan_memorias_o_guias(lineas, estado.get("fallos", [0, 0]))):
        return ""
    causa = f"código {codigo}" if codigo is not None else fin.get("reason", "sin motivo")
    detalle = [x[:200] for prefijo in _DETALLE for x in _con_prefijo(lineas, prefijo)][:_MAX_DETALLE]
    return "\n".join([f"El ciclo de second-brain ha fallado ({nombre}, {causa}).", *detalle])


def _confirmar(estado: dict) -> None:
    """El Job existe: da por hecho el día en que se pidió crearlo."""
    compuerta.marcar_hecho(_TAREA, datetime.fromisoformat(estado.pop("creando")))


def _soltar(estado: dict) -> None:
    for clave in ("job", "creando", "intentos_log"):
        estado.pop(clave, None)


def _vigilar(estado: dict, ahora: datetime, ejecutar: Ejecutar) -> str:
    nombre = estado["job"]
    job = next((j for j in _jobs(ejecutar) if j["metadata"]["name"] == nombre), None)
    if job is None:
        sin_crear = "creando" in estado
        _soltar(estado)
        if sin_crear:
            return _lanzar(estado, ahora, ejecutar)
        return f"El Job {nombre} del ciclo de second-brain ya no existe; no sé cómo terminó."
    if "creando" in estado:
        _confirmar(estado)
    fin = _fin(job)
    if fin is None:
        return ""
    codigo, lineas, sin_log = None, [], ""
    try:
        codigo, pod = _ultimo_intento(nombre, ejecutar)
        if pod:
            lineas = _log(pod, ejecutar)
    except Fallo as e:
        estado["intentos_log"] = estado.get("intentos_log", 0) + 1
        if estado["intentos_log"] < _INTENTOS_LOG:
            raise
        sin_log = f"No pude leer su log: {e}"
    aviso = _aviso(nombre, fin, codigo, lineas, estado)
    if sin_log:
        aviso = f"{aviso or f'El ciclo de second-brain ({nombre}) terminó bien.'}\n{sin_log}"
    if ingesta := _ingesta(lineas):
        estado["fallos"] = list(ingesta[1:])
    # Por qué: la ausencia se calla solo hasta haber visto un ciclo con todas las memorias y guías
    if _con_prefijo(lineas, "recolectar:") and not _faltan_memorias_o_guias(lineas):
        estado["fuentes_vistas"] = True
    _soltar(estado)
    return aviso


def _lanzar(estado: dict, ahora: datetime, ejecutar: Ejecutar) -> str:
    if ahora.time() < _INICIO:
        return ""
    decision, motivo = compuerta.consultar(_TAREA, puede_despertar=True, ahora=ahora)
    if decision != "EJECUTAR":
        return motivo if decision == "AVISAR" else ""
    try:
        # Por qué nombre por día: un Job de hoy que ya exista se adopta en vez de crear otro
        nombre = f"cerebro-hermes-{ahora:%Y%m%d}"
        jobs = _jobs(ejecutar)
        if all(j["metadata"]["name"] != nombre for j in jobs):
            # Por qué: concurrencyPolicy no ve los Jobs creados a mano y dos ciclos chocan en el cerrojo de la bóveda
            if any(_del_cronjob(j) and _fin(j) is None for j in jobs):
                return ""
            # Por qué antes de create: si agota el tiempo pero crea el Job, se vigila sin esperar a la compuerta
            estado.update(job=nombre, creando=ahora.isoformat())
            _kubectl(ejecutar, "-n", _NS, "create", "job", f"--from=cronjob/{_CRONJOB}", nombre)
        estado.update(job=nombre, creando=ahora.isoformat())
        _confirmar(estado)
        return ""
    finally:
        compuerta.terminar(_TAREA)


def paso(ahora: datetime, ejecutar: Ejecutar = ejecutar_kubectl) -> str:
    """Un paso del cron; `ahora` es la hora de Canarias. Devuelve el aviso o vacío."""
    estado = leer_json(_ESTADO, {})
    try:
        aviso = _vigilar(estado, ahora, ejecutar) if estado.get("job") else _lanzar(estado, ahora, ejecutar)
    except Fallo as e:
        hoy = ahora.date().isoformat()
        accion = "vigilar" if estado.get("job") and "creando" not in estado else "lanzar"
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
