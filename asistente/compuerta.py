"""Compuerta de tareas programadas.

Cada cron de Hermes se ejecuta cada 30 min dentro de una ventana y consulta esta compuerta, que decide
según la disponibilidad de la cola de IA si la tarea corre ahora, espera o avisa (tras aviso_h horas de
espera, una sola vez; nunca se salta) o ya se hizo hoy. Solo las tareas autorizadas pueden encender
el PC en su primera franja diaria.

Códigos de salida: 0 EJECUTAR, 10 ESPERAR, 12 HECHO/EN_CURSO (silencio), 13 AVISAR.

Al EJECUTAR se guarda una marca "en curso" (PID y hora) para que una tarea larga no arranque dos
veces; marcar_hecho() o terminar() la borran. Una marca de un PID muerto, del propio proceso o con
más de en_curso_max_h horas no bloquea.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from asistente import cola, pc
from asistente.cola import Disponibilidad
from asistente.estado import cargar_config, cerrojo, escribir_json, leer_json

CODIGOS = {"EJECUTAR": 0, "ESPERAR": 10, "HECHO": 12, "EN_CURSO": 12, "AVISAR": 13}
EN_CURSO_MAX_H = 3
AVISO_H = 24
_ZONA = ZoneInfo("Atlantic/Canary")
_HORAS_ENCENDIDO = {"cerebro": (4, 15), "correo": (7, 0), "noticias": (8, 30)}
_VENTANA_ENCENDIDO = timedelta(minutes=10)
_ESTADO_ENCENDIDO = "encendidos_programados"
MOTIVOS = {
    Disponibilidad.LIBRE: "sin impedimentos",
    Disponibilidad.OCUPADA: "la cola de IA está ocupada",
    Disponibilidad.JUEGO: "hay un juego abierto",
    Disponibilidad.PARADA: "la cola está en pausa manual",
    Disponibilidad.APAGADO: "el PC está apagado",
    Disponibilidad.ERROR_TLS: "falla el certificado de la cola",
    Disponibilidad.ERROR: "la cola no responde",
}
MOTIVOS_PC = {"DESPERTANDO": "el PC se está encendiendo", "NO_RESPONDE": "el PC no responde tras encenderlo"}


def _estado_de_hoy(estado: dict, hoy: date) -> dict:
    if estado.get("fecha") == hoy.isoformat():
        return dict(estado)
    nuevo = {"fecha": hoy.isoformat(), "primer_intento": None, "hecho": False, "avisado": False}
    if not estado.get("hecho"):
        # Por qué: el aviso cuenta 24 h de espera seguidas, también a través de la medianoche.
        nuevo.update(primer_intento=estado.get("primer_intento"), avisado=bool(estado.get("avisado")))
    return nuevo


def decidir(tarea: str, ahora: datetime, disp: Disponibilidad, estado: dict,
            aviso_h: float = AVISO_H, en_curso_vivo: bool = False) -> tuple[str, dict]:
    est = _estado_de_hoy(estado, ahora.date())
    if est["hecho"]:
        return "HECHO", est
    if en_curso_vivo:
        return "EN_CURSO", est
    if disp is Disponibilidad.LIBRE:
        est.update(primer_intento=None, avisado=False)
        return "EJECUTAR", est
    if est["primer_intento"] is None:
        est["primer_intento"] = ahora.isoformat()
    # Por qué: las tareas privadas nunca se saltan; esperan y avisan una sola vez.
    if not est["avisado"] and ahora - datetime.fromisoformat(est["primer_intento"]) > timedelta(hours=aviso_h):
        est["avisado"] = True
        return "AVISAR", est
    return "ESPERAR", est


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


def _reservar_encendido(tarea: str, ahora: datetime) -> bool:
    horario = _HORAS_ENCENDIDO.get(tarea)
    if horario is None:
        return False
    inicio = ahora.replace(hour=horario[0], minute=horario[1], second=0, microsecond=0)
    if not inicio <= ahora < inicio + _VENTANA_ENCENDIDO:
        return False
    hoy = ahora.date().isoformat()
    with cerrojo(_ESTADO_ENCENDIDO):
        est = leer_json(_ESTADO_ENCENDIDO, {})
        if est.get(tarea, "") >= hoy:
            return False
        est[tarea] = hoy
        escribir_json(_ESTADO_ENCENDIDO, est)
    logging.warning("Solicitud programada de encendido del PC: %s (%s Canarias)", tarea, ahora.isoformat())
    return True


def _disponibilidad(tarea: str, ahora: datetime, puede_despertar: bool) -> tuple[Disponibilidad, str, bool]:
    """Estado de la cola, su motivo y si hay que avisar de que el PC no enciende.

    La reserva se consume antes de llamar al PC, también si el relé falla."""
    try:
        disp = cola.disponibilidad()
        if (disp is not Disponibilidad.APAGADO or not puede_despertar
                or not _reservar_encendido(tarea, ahora)):
            return disp, MOTIVOS[disp], False
        resultado, est = pc.asegurar_encendido(ahora.replace(tzinfo=_ZONA).astimezone(timezone.utc),
                                               leer_json("pc", {}), puede_despertar=True)
        escribir_json("pc", est)
        if resultado == "LISTO":
            disp = cola.disponibilidad()
            return disp, MOTIVOS[disp], False
    except ValueError as e:
        # Por qué: una variable de entorno ausente no debe tumbar el cron; se espera y queda en el log.
        logging.error("compuerta: configuración de la cola o del PC incompleta: %s", e)
        return Disponibilidad.ERROR, MOTIVOS[Disponibilidad.ERROR], False
    return (Disponibilidad.APAGADO, MOTIVOS_PC.get(resultado, MOTIVOS[Disponibilidad.APAGADO]),
            resultado == "NO_RESPONDE")


def consultar(tarea: str, usa_gpu: bool = True, puede_despertar: bool = False, *,
              ahora: datetime | None = None) -> tuple[str, str]:
    """Decide y guarda el estado. Devuelve (decisión, motivo legible; con AVISAR, el texto del aviso).

    usa_gpu=False: la tarea no carga modelos locales, así que la cola no la retrasa.
    puede_despertar: solicita el único encendido diario en la franja autorizada."""
    cfg = cargar_config()
    clave = f"compuerta_{tarea}"
    ahora = ahora or datetime.now(_ZONA)
    if ahora.tzinfo is not None:
        ahora = ahora.astimezone(_ZONA).replace(tzinfo=None)
    previo = leer_json(clave, {})
    est = _estado_de_hoy(previo if isinstance(previo, dict) else {}, ahora.date())
    vivo = _marca_viva(est, ahora, cfg.get("en_curso_max_h", EN_CURSO_MAX_H))
    if est["hecho"] or vivo:
        return ("HECHO" if est["hecho"] else "EN_CURSO"), MOTIVOS[Disponibilidad.LIBRE]
    if usa_gpu:
        disp, motivo, no_enciende = _disponibilidad(tarea, ahora, puede_despertar)
    else:
        disp, motivo, no_enciende = Disponibilidad.LIBRE, MOTIVOS[Disponibilidad.LIBRE], False
    aviso_h = cfg.get("aviso_h", AVISO_H)
    decision, est = decidir(tarea, ahora, disp, est, aviso_h, vivo)
    if decision == "EJECUTAR":
        est["en_curso"] = {"pid": os.getpid(), "desde": ahora.isoformat()}
    escribir_json(clave, est)
    if decision == "AVISAR":
        motivo = f"Llevo {aviso_h:g} h sin poder hacer {tarea}: {motivo}"
    elif no_enciende and decision == "ESPERAR":
        # Por qué: asegurar_encendido devuelve NO_RESPONDE una sola vez por espera, así que el aviso no se repite.
        decision, motivo = "AVISAR", pc.AVISO_NO_ENCIENDE
    return decision, motivo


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
