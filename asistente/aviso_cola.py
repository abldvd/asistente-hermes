"""Avisos y resumen por Telegram de la cola de GPU, SIN agente ni LLM (cron --no-agent).

La salida se entrega tal cual por Telegram; vacía = silencio. Lee los eventos que escribe cola_gpu.registrar
desde un cursor (estado/cola_gpu_aviso.json) y avisa solo de pausas por juego o proyecto; las pausas por
Ollama solo cuentan en el resumen periódico.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from asistente import bazarr, cola_gpu
from asistente.estado import cargar_config, escribir_json, estado_dir, leer_json

CURSOR = "cola_gpu_aviso"
AVISABLES = {"juego": "juego abierto", "proyecto": "proyecto usando la GPU"}
_RANGO = {"juego": 0, "proyecto": 1, "ollama": 2}


def texto_duracion(minutos: int) -> str:
    h, m = divmod(max(int(minutos), 0), 60)
    if h and m:
        return f"{h} h {m} min"
    return f"{h} h" if h else f"{m} min"


def _avisos(eventos: list[dict], avisada: bool) -> tuple[list[str], bool]:
    """Devuelve (líneas, ¿la pausa en curso ya se avisó?). 'avisada' viaja entre ejecuciones del cron."""
    lineas: list[str] = []
    for i, e in enumerate(eventos):
        tipo, motivo = e.get("tipo"), e.get("motivo")
        kind = e.get("evento")
        if kind == "pausa":
            avisada = tipo in AVISABLES
            if avisada:
                cortado = ", ".join(e.get("cortado") or []) or "nada en curso"
                lineas.append(f"⏸️ Cola de GPU en pausa: {AVISABLES[tipo]} ({motivo}). Cortado: {cortado}.")
        elif kind == "cambio" and tipo in AVISABLES:
            avisada = True
            lineas.append(f"⏸️ Cola de GPU sigue en pausa, ahora por {AVISABLES[tipo]} ({motivo}).")
        elif kind == "reanuda":
            if avisada:
                extra = " (con errores)" if _errores_tras(eventos, i) else ""
                lineas.append(f"▶️ Cola de GPU reanudada tras {texto_duracion(e.get('duracion_min', 0))}. "
                              f"Relanzados Whisper y las búsquedas pendientes de Bazarr.{extra}")
            avisada = False
    return lineas, avisada


def _errores_tras(eventos: list[dict], i: int) -> bool:
    """¿Hay eventos de error con t >= el de la reanudación eventos[i] y antes de la siguiente pausa?"""
    try:
        desde = _naive(str(eventos[i]["t"]))
    except (KeyError, ValueError):
        return False
    for e in eventos[i + 1:]:
        if e.get("evento") == "pausa":
            return False
        if e.get("evento") == "error":
            try:
                if _naive(str(e["t"])) >= desde:
                    return True
            except (KeyError, ValueError):
                continue
    return False


def avisos(eventos: list[dict]) -> list[str]:
    """Pura: una línea por pausa/cambio de juego o proyecto y por reanudación de una pausa que lo tuvo."""
    return _avisos(eventos, False)[0]


def _pausas(eventos: list[dict], desde: datetime | None, ahora: datetime | None) -> tuple[list[dict], int]:
    """Pausas del historial y nº de errores. Con ventana (desde, ahora) las duraciones salen de las marcas t
    recortadas a la ventana; una pausa abierta cuenta hasta 'ahora'. Sin ventana, de duracion_min."""
    pausas: list[dict] = []
    errores = 0
    actual = None  # pausa abierta: {"tipo", "ini", "min"}
    for e in eventos:
        kind, tipo = e.get("evento"), e.get("tipo")
        try:
            t = _naive(str(e["t"])) if desde is not None else None
        except (KeyError, ValueError):
            continue
        if kind == "pausa":
            actual = {"tipo": tipo, "ini": t, "fin": None, "min": 0}
            pausas.append(actual)
        elif kind == "cambio" and actual is not None:
            if _RANGO.get(tipo, 9) < _RANGO.get(actual["tipo"], 9):
                actual["tipo"] = tipo
        elif kind == "reanuda" and actual is not None:
            actual["fin"], actual["min"] = t, int(e.get("duracion_min", 0))
            actual = None
        elif kind == "error" and (desde is None or t >= desde):
            errores += 1
    if desde is None:
        return pausas, errores
    visibles = []
    for p in pausas:
        fin = min(p["fin"] or ahora, ahora)
        if fin <= desde or p["ini"] > ahora:
            continue
        p["min"] = int((fin - max(p["ini"], desde)).total_seconds() // 60)
        visibles.append(p)
    return visibles, errores


def resumen(eventos: list[dict], subs: dict[str, int], whisper_hechos: int | None, horas: float,
            desde: datetime | None = None, ahora: datetime | None = None) -> str:
    """Pura: '' si no hubo nada. whisper_hechos None (Bazarr inaccesible) se muestra como '?'.
    Con desde/ahora, 'eventos' es el historial completo y cada pausa se recorta a la ventana."""
    pausas, errores = _pausas(eventos, desde, ahora)
    hechas, fallidas = int(subs.get("hechas", 0)), int(subs.get("fallidas", 0))
    if not pausas and not errores and not hechas and not fallidas and not whisper_hechos:
        return ""
    w = "?" if whisper_hechos is None else whisper_hechos
    if pausas:
        por_tipo: dict[str, list[int]] = {}
        for p in pausas:
            acum = por_tipo.setdefault(p["tipo"] or "?", [0, 0])
            acum[0] += 1
            acum[1] += p["min"]
        detalle = ", ".join(f"{t} {n}× {texto_duracion(m)}" for t, (n, m) in por_tipo.items())
        parte = f"{len(pausas)} pausas ({detalle})"
    else:
        parte = "sin pausas"
    extra = f"; {errores} errores" if errores else ""
    return (f"📋 Cola de GPU, últimas {round(horas)} h: {w} subtítulos de Whisper, {hechas} traducciones "
            f"hechas, {fallidas} fallidas; {parte}{extra}.")


def _naive(iso: str) -> datetime:
    d = datetime.fromisoformat(iso)
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d


def _parsear(datos: bytes) -> list[dict]:
    salida = []
    for linea in datos.decode("utf-8", errors="replace").splitlines():
        try:
            e = json.loads(linea)
        except ValueError:
            continue
        if isinstance(e, dict):
            salida.append(e)
    return salida


def contar_subs(whisper_dir: Path, desde: datetime, ahora: datetime) -> dict[str, int]:
    """Cuenta 'terminada en' / 'FALLO en' de subs-YYYYMM.log con marca >= desde (mes actual y el de desde)."""
    cuenta = {"hechas": 0, "fallidas": 0}
    for mes in sorted({f"{desde:%Y%m}", f"{ahora:%Y%m}"}):
        try:
            texto = (whisper_dir / "logs" / f"subs-{mes}.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for linea in texto.splitlines():
            try:
                if _naive(linea.split(" ", 1)[0]) < desde:
                    continue
            except ValueError:
                continue
            if "terminada en" in linea:
                cuenta["hechas"] += 1
            elif "FALLO en" in linea:
                cuenta["fallidas"] += 1
    return cuenta


def _aviso_fallo(motivo: str, ahora: datetime) -> str:
    """Un fallo propio se avisa como mucho una vez al día."""
    est = leer_json("cola_gpu_aviso_fallo", {})
    if est.get("fecha") == ahora.date().isoformat():
        return ""
    escribir_json("cola_gpu_aviso_fallo", {"fecha": ahora.date().isoformat()})
    return f"Cola GPU: error al preparar avisos ({motivo})"


def ejecutar(ahora: datetime) -> list[str]:
    cfg = cargar_config()["cola_gpu"]
    ruta = estado_dir() / f"{cola_gpu.NOMBRE}_eventos.jsonl"
    datos = ruta.read_bytes() if ruta.exists() else b""
    cur = leer_json(CURSOR, None)
    if not isinstance(cur, dict) or "offset" not in cur:
        # Primer uso: no se avisa del pasado; solo se recuerda si ahora mismo hay una pausa avisable.
        est = cola_gpu.cargar()
        escribir_json(CURSOR, {"offset": len(datos), "ultimo_resumen": ahora.isoformat(),
                               "pausa_avisada": est["estado"] == "pausada" and est["tipo"] in AVISABLES})
        return []
    offset = int(cur["offset"])
    if offset > len(datos):  # archivo recreado
        offset = 0
    fin = max(datos.rfind(b"\n") + 1, offset)  # solo líneas completas
    lineas, avisada = _avisos(_parsear(datos[offset:fin]), bool(cur.get("pausa_avisada")))
    ultimo = _naive(cur["ultimo_resumen"])
    horas = (ahora - ultimo).total_seconds() / 3600
    if horas >= float(cfg.get("resumen_h", 4)):
        try:
            hechos = bazarr.historial_whisper(ultimo)["hechos"]
        except Exception:  # BAZARR_URL ausente o Bazarr caído: el resumen sale con '?'
            hechos = None
        subs = contar_subs(Path(cfg["whisper_dir"]).expanduser(), ultimo, ahora)
        texto = resumen(_parsear(datos[:fin]), subs, hechos, horas, ultimo, ahora)
        if texto:
            lineas.append(texto)
        cur["ultimo_resumen"] = ahora.isoformat()
    escribir_json(CURSOR, {"offset": fin, "ultimo_resumen": cur["ultimo_resumen"], "pausa_avisada": avisada})
    return lineas


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ahora = datetime.now()
    try:
        lineas = ejecutar(ahora)
    except Exception as e:
        lineas = [m for m in [_aviso_fallo(type(e).__name__, ahora)] if m]
    if lineas:
        print("\n".join(lineas))
    return 0


if __name__ == "__main__":
    sys.exit(main())
