"""Hook `pre_llm_call` de Hermes: con la cola de IA del PC no disponible, corta el turno y pregunta.

El usuario elige entre encender el PC, esperar o responder ese solo mensaje con OpenRouter. El mensaje
queda en estado/chat_pendiente.json: {"mensaje": ..., "eleccion": None | "espera"}. Con "espera", el cron
chat_pendiente lo responde cuando la cola esté libre. OpenRouter nunca se ofrece para correo, calendario ni
mensajes con secretos, y solo responde ese mensaje: el siguiente vuelve al modelo local.

Protocolo de shell hooks: JSON por stdin; para cortar se imprime {"action": "block", "message": ...}.
Falla abierto: ante un error inesperado el turno pasa (Hermes fallará contra la cola y lo dirá) y el
error se registra en stderr.
"""
from __future__ import annotations

import json
import re
import sys
import traceback
from datetime import datetime, timezone
from typing import Callable, NamedTuple

from asistente import cola, openrouter, pc
from asistente.cola import Disponibilidad, Http
from asistente.compuerta import MOTIVOS
from asistente.estado import borrar_json, escribir_json, leer_json
from asistente.secretos import contiene_secreto

PASA, PREGUNTA, ENCIENDE, ESPERA, OPENROUTER, RECHAZA = (
    "pasa", "pregunta", "enciende", "espera", "openrouter", "rechaza")
ESTADO = "chat_pendiente"
TEXTO_ENCIENDE = "Encendiendo el PC; te contesto cuando esté listo"
TEXTO_ESPERA = "De acuerdo, te contesto cuando la cola del PC esté libre."
_ENCENDIBLES = {Disponibilidad.APAGADO, Disponibilidad.ERROR}  # el PC no responde: despertarlo tiene sentido
# Por qué: las palabras de la descripción de la skill correo-calendario; ese texto nunca sale de casa.
_ES_PRIVADO = re.compile(r"\b(correos?|e-?mails?|gmail|calendar(io)?|agenda|eventos?|borradores|borrador|"
                         r"bandeja|reuni[oó]n(es)?|citas?)\b", re.IGNORECASE)
_MAX_PALABRAS_ELECCION = 4

class Respuesta(NamedTuple):
    accion: str
    texto: str  # lo que ve el usuario; con OPENROUTER, el mensaje que hay que enviar
    pendiente: dict | None  # lo que debe quedar en estado/chat_pendiente.json (None = nada)


def _normal(texto: str) -> str:
    return " ".join(re.sub(r"[¿?¡!.,;:]", " ", texto.lower()).split())


def _elige(texto: str) -> str | None:
    normal = _normal(texto)
    if len(normal.split()) > _MAX_PALABRAS_ELECCION:
        return None
    for prefijo, accion in (("enciend", ENCIENDE), ("esper", ESPERA), ("openrouter", OPENROUTER),
                            ("open router", OPENROUTER)):
        if normal.startswith(prefijo):
            return accion
    return None


def _pregunta(disp: Disponibilidad, mensaje: str) -> str:
    opciones = []
    if disp in _ENCENDIBLES:
        opciones.append("Enciendo el PC")
    opciones.append("espero" if opciones else "Espero")
    if not _ES_PRIVADO.search(mensaje):
        opciones.append("respondo con OpenRouter")
    lista = opciones[0] if len(opciones) == 1 else f"{', '.join(opciones[:-1])} o {opciones[-1]}"
    return f"La cola del PC no está disponible ({MOTIVOS[disp]}). ¿{lista}?"


def decidir_chat(mensaje: str, disp: Disponibilidad, pendiente: dict | None) -> Respuesta:
    """Pura: qué hacer con el mensaje del usuario según la disponibilidad y el chat pendiente."""
    eligiendo = pendiente is not None and pendiente.get("eleccion") is None
    if disp is Disponibilidad.LIBRE:
        return Respuesta(PASA, "", None if eligiendo else pendiente)
    if not mensaje.strip():
        return Respuesta(PASA, "", pendiente)
    puede_encender = disp in _ENCENDIBLES
    eleccion = _elige(mensaje) if eligiendo else None
    if eleccion is None and puede_encender and _normal(mensaje).startswith("enciende el pc"):
        eleccion = ENCIENDE
    if eleccion is None:
        nuevo = {"mensaje": mensaje, "eleccion": None}
        return Respuesta(PREGUNTA, _pregunta(disp, mensaje), nuevo)
    esperando = {**pendiente, "eleccion": ESPERA} if pendiente else None
    if eleccion == ENCIENDE:
        if not puede_encender:
            return Respuesta(PREGUNTA, _pregunta(disp, pendiente["mensaje"]), pendiente)
        return Respuesta(ENCIENDE, TEXTO_ENCIENDE, esperando)
    if eleccion == ESPERA:
        return Respuesta(ESPERA, TEXTO_ESPERA, esperando)
    pend = pendiente["mensaje"]
    if _ES_PRIVADO.search(pend):
        return Respuesta(RECHAZA, "No envío a OpenRouter nada de correo ni de calendario. "
                                  "Puedo esperar a la cola del PC" + (" o encender el PC." if puede_encender else "."),
                         pendiente)
    if contiene_secreto(pend):
        return Respuesta(RECHAZA, "Ese mensaje contiene un secreto; no lo envío a OpenRouter.", pendiente)
    return Respuesta(OPENROUTER, pend, pendiente)


def _encender(ahora: datetime, http: Http) -> str:
    resultado, est = pc.asegurar_encendido(ahora, leer_json("pc", {}), http, puede_despertar=True)
    escribir_json("pc", est)
    return TEXTO_ENCIENDE if resultado == "DESPERTANDO" else pc.AVISO_NO_ENCIENDE


def turno(entrada: dict, http: Http, ahora: datetime,
          preguntar: Callable[..., tuple[int, str]] = openrouter.preguntar) -> str | None:
    """Mensaje con el que cortar el turno, o None si puede seguir."""
    extra = entrada.get("extra") or {}
    if extra.get("parent_session_id"):  # subagente: no usa la cola local
        return None
    mensaje = str(extra.get("user_message") or "")
    pendiente = leer_json(ESTADO, None)
    r = decidir_chat(mensaje, cola.disponibilidad(http), pendiente if isinstance(pendiente, dict) else None)
    texto, guardar = r.texto, r.pendiente
    if r.accion == ENCIENDE:
        texto = _encender(ahora, http)
        if texto != TEXTO_ENCIENDE:
            guardar = pendiente
    elif r.accion == OPENROUTER:
        codigo, respuesta = preguntar(r.texto)
        texto, guardar = (respuesta, None) if codigo == 0 else (f"OpenRouter no ha podido responder: {respuesta}",
                                                                 r.pendiente)
    if guardar is None:
        borrar_json(ESTADO)
    else:
        escribir_json(ESTADO, guardar)
    return texto if r.accion != PASA else None


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        entrada = json.loads(sys.stdin.read() or "{}")
        mensaje = turno(entrada, cola._http, datetime.now(timezone.utc))
    except Exception:
        print("hook_disponibilidad: error inesperado; el turno pasa\n" + traceback.format_exc(), file=sys.stderr)
        return 0
    if mensaje:
        print(json.dumps({"action": "block", "message": mensaje}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
