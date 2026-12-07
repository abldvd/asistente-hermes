"""Avisos por Telegram de la cola de GPU, SIN agente ni LLM (cron --no-agent).

La salida se entrega tal cual por Telegram; vacía = silencio. Lee los eventos de la cola por HTTP desde el
último número visto (estado/aviso_cola.json) y avisa de las pausas por juego o por otro programa en la GPU y
de su reanudación. Parada y reanudación manuales, errores sueltos y esperas agotadas no se avisan.
"""
from __future__ import annotations

import sys
from datetime import datetime

from asistente import cola
from asistente.estado import escribir_json, leer_json

ESTADO = "aviso_cola"
_AVISABLES = {"juego": "juego abierto", "uso_externo": "proyecto usando la GPU"}
_PAGINA = 500
_FIN_PAUSA = ("reanudacion_auto", "reanudacion")


def texto_duracion(minutos: int) -> str:
    h, m = divmod(max(int(minutos), 0), 60)
    if h and m:
        return f"{h} h {m} min"
    return f"{h} h" if h else f"{m} min"


def _minutos(desde: str | None, hasta: object) -> int:
    try:
        return int((datetime.fromisoformat(str(hasta)) - datetime.fromisoformat(str(desde))).total_seconds() // 60)
    except ValueError:
        return 0


def _cortados(eventos: list[dict], i: int) -> list[str]:
    """Clientes cortados por la pausa que empieza en eventos[i], sin repetir."""
    clientes: list[str] = []
    for e in eventos[i + 1:]:
        if e.get("tipo") in ("pausa_auto", *_FIN_PAUSA):
            break
        cliente = e.get("cliente")
        if e.get("tipo") == "corte" and cliente and cliente not in clientes:
            clientes.append(str(cliente))
    return clientes


def _con_errores(eventos: list[dict], i: int) -> bool:
    """¿Hay errores tras la reanudación eventos[i] y antes de la siguiente pausa?"""
    for e in eventos[i + 1:]:
        if e.get("tipo") == "pausa_auto":
            return False
        if e.get("tipo") == "error":
            return True
    return False


def avisos(eventos: list[dict], pausa_desde: str | None = None) -> tuple[list[str], str | None]:
    """Pura: (líneas, marca t de la pausa avisada en curso). Esa marca viaja entre ejecuciones del cron."""
    lineas: list[str] = []
    for i, e in enumerate(eventos):
        tipo = e.get("tipo")
        if tipo == "pausa_auto":
            pausa_desde = None
            if e.get("codigo") in _AVISABLES:
                pausa_desde = str(e.get("t"))
                cortado = ", ".join(_cortados(eventos, i)) or "nada en curso"
                lineas.append(f"⏸️ Cola de GPU en pausa: {_AVISABLES[e['codigo']]}. Cortado: {cortado}.")
        elif tipo in _FIN_PAUSA:
            if pausa_desde is not None:
                extra = " (con errores)" if _con_errores(eventos, i) else ""
                lineas.append(f"▶️ Cola de GPU reanudada tras "
                              f"{texto_duracion(_minutos(pausa_desde, e.get('t')))}.{extra}")
            pausa_desde = None
    return lineas, pausa_desde


def _leer(desde: int, http: cola.Http) -> list[dict]:
    """Todos los eventos posteriores a `desde`, página a página."""
    todos: list[dict] = []
    while True:
        pagina = cola.eventos(desde, http)
        todos += pagina
        if len(pagina) < _PAGINA or pagina[-1]["n"] <= desde:
            return todos
        desde = pagina[-1]["n"]


def ejecutar(http: cola.Http = cola._http) -> list[str]:
    """Líneas a avisar. Un error de red o de la cola no avisa ni toca el estado."""
    estado = leer_json(ESTADO, None)
    primera = not isinstance(estado, dict) or type(estado.get("ultimo_n")) is not int
    ultimo = 0 if primera else estado["ultimo_n"]
    pausa_desde = None if primera else estado.get("pausa_desde")
    try:
        eventos = _leer(0 if primera else ultimo, http)
    except OSError:  # incluye ColaError y ColaNoDisponible
        return []
    if not eventos:
        if primera:
            escribir_json(ESTADO, {"ultimo_n": 0, "pausa_desde": None})
        return []
    nuevo = eventos[-1]["n"]
    lineas, pausa_desde = avisos(eventos, pausa_desde)
    if primera:
        lineas = []  # Por qué: la primera ejecución solo se pone al día; no se avisa de lo antiguo.
    elif nuevo < ultimo:  # el servidor reinició la numeración: se adopta sin avisar
        lineas, pausa_desde = [], None
    escribir_json(ESTADO, {"ultimo_n": nuevo, "pausa_desde": pausa_desde})
    return lineas


def _aviso_fallo(motivo: str, ahora: datetime) -> str:
    """Un fallo propio se avisa como mucho una vez al día."""
    est = leer_json("aviso_cola_fallo", {})
    if est.get("fecha") == ahora.date().isoformat():
        return ""
    escribir_json("aviso_cola_fallo", {"fecha": ahora.date().isoformat()})
    return f"Cola GPU: error al preparar avisos ({motivo})"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        lineas = ejecutar()
    except Exception as e:
        lineas = [m for m in [_aviso_fallo(type(e).__name__, datetime.now())] if m]
    if lineas:
        print("\n".join(lineas))
    return 0


if __name__ == "__main__":
    sys.exit(main())
