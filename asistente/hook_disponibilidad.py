"""Hook `pre_llm_call` de Hermes: con la cola de IA del PC no disponible, corta el turno y pregunta.

El usuario elige entre encender el PC, esperar o responder ese solo mensaje con OpenRouter. Los chats
pendientes viven en estado/chat_pendiente.json, uno por sesión: {sesion: {"mensaje", "eleccion": None |
"espera", "creado"}}. Un pendiente de otra sesión no se responde ni se sobrescribe desde esta. Con "espera",
el cron chat_pendiente lo responde cuando la cola esté libre, y un pendiente en espera caduca a las 24 h.
OpenRouter nunca se ofrece para correo, calendario ni mensajes con secretos, y solo responde ese mensaje:
el siguiente vuelve al modelo local.

Entrada (Hermes v0.23.6, agent/shell_hooks.py:86-107 y 631-633; kwargs en agent/turn_context.py:925-938):
JSON por stdin con session_id en el nivel superior y, en "extra", user_message, model, platform ("cron" en
los crons con agente) y sender_id. parent_session_id no llega al hook: se descarta al construir "extra", así
que un subagente (que corre en otro modelo que el local) se reconoce por extra.model.
Salida: {"action": "block", "message": ...} corta el turno. Falla abierto: ante un error inesperado el
turno pasa (Hermes fallará contra la cola y lo dirá) y el error se registra en stderr.
"""
from __future__ import annotations

import json
import re
import sys
import traceback
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Callable, NamedTuple

from asistente import cola, openrouter, pc
from asistente.cola import Disponibilidad, Http
from asistente.compuerta import MOTIVOS
from asistente.estado import RAIZ, borrar_json, cerrojo, escribir_json, leer_json
from asistente.secretos import contiene_secreto

PASA, PREGUNTA, ENCIENDE, ESPERA, OPENROUTER, RECHAZA, ESPERANDO, CANCELA = (
    "pasa", "pregunta", "enciende", "espera", "openrouter", "rechaza", "esperando", "cancela")
ESTADO = "chat_pendiente"
TEXTO_ENCIENDE = "Encendiendo el PC; te contesto cuando esté listo"
TEXTO_ESPERA = "De acuerdo, te contesto cuando la cola del PC esté libre."
CADUCIDAD = timedelta(hours=24)
# Por qué: el timeout del hook en ajustes.txt (Task 18) debe ser este valor; en el peor caso el hook gasta
# la consulta a la cola (10 s) más un modelo de OpenRouter con 2 intentos de OPENROUTER_TIMEOUT_S y la
# espera de 20 s tras un 429, unos 70 s.
HOOK_TIMEOUT_S = 90
OPENROUTER_TIMEOUT_S = 20
_AJUSTES = RAIZ / "config" / "hermes" / "ajustes.txt"
_ENCENDIBLES = {Disponibilidad.APAGADO, Disponibilidad.ERROR}
# Por qué: las palabras de las descripciones de las skills correo-calendario y cluster; ese texto nunca sale de casa.
_ES_PRIVADO = re.compile(r"\b(correos?|e-?mails?|mails?|gmail|mensajes?|inbox|bandeja|calendar(io)?|agenda|"
                         r"eventos?|borradores|borrador|reuni[oó]n(es)?|citas?|"
                         r"cl[uú]ster|k3s|kubernetes|kubectl|pods?|deployments?|statefulsets?|namespaces?|nodos?|logs?|"
                         r"sincroniza(?:r)?|reinicia(?:r)?|argo ?cd)\b",
                         re.IGNORECASE)
_ELECCIONES = {"enciende": ENCIENDE, "enciendelo": ENCIENDE, "encender": ENCIENDE,
               "espera": ESPERA, "espero": ESPERA, "esperar": ESPERA, "openrouter": OPENROUTER,
               "cancela": CANCELA, "cancelar": CANCELA}
_MAX_PALABRAS_ELECCION = 2


class Respuesta(NamedTuple):
    accion: str
    texto: str  # lo que ve el usuario; con OPENROUTER, el mensaje que hay que enviar
    pendiente: dict | None  # lo que debe quedar para esta sesión (None = nada)


def modelo_local(ruta=_AJUSTES) -> str:
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        clave, _, valor = linea.partition(" ")
        if clave == "model.default":
            return valor.strip()
    raise ValueError("falta model.default en ajustes.txt")


def leer_pendientes() -> dict:
    datos = leer_json(ESTADO, {})
    return {k: v for k, v in datos.items() if isinstance(v, dict)} if isinstance(datos, dict) else {}


def guardar_pendientes(pendientes: dict) -> None:
    if pendientes:
        escribir_json(ESTADO, pendientes)
    else:
        borrar_json(ESTADO)


def caducado(pendiente: dict, ahora: datetime) -> bool:
    try:
        return pendiente.get("eleccion") == ESPERA and ahora - datetime.fromisoformat(pendiente["creado"]) >= CADUCIDAD
    except (KeyError, TypeError, ValueError):
        return False


def aviso_caducado(pendiente: dict) -> str:
    return f"Descarté una pregunta que llevaba más de 24 h esperando: «{pendiente.get('mensaje', '')[:80]}»."


def _normal(texto: str) -> str:
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[¿?¡!.,;:]", " ", sin_tildes).split())


def _elige(texto: str) -> str | None:
    palabras = _normal(texto).split()
    if not palabras or len(palabras) > _MAX_PALABRAS_ELECCION:
        return None
    return _ELECCIONES.get(palabras[0])


def _pregunta(disp: Disponibilidad, mensaje: str) -> str:
    opciones = []
    if disp in _ENCENDIBLES:
        opciones.append("Enciendo el PC")
    opciones.append("espero" if opciones else "Espero")
    if not _ES_PRIVADO.search(mensaje):
        opciones.append("respondo con OpenRouter")
    lista = opciones[0] if len(opciones) == 1 else f"{', '.join(opciones[:-1])} o {opciones[-1]}"
    return f"La cola del PC no está disponible ({MOTIVOS[disp]}). ¿{lista}?"


def _texto_esperando(pendiente: dict, puede_encender: bool) -> str:
    opciones = ["«enciende el PC»"] if puede_encender else []
    if not _ES_PRIVADO.search(pendiente["mensaje"]):
        opciones.append("«openrouter» (responde solo esa pregunta)")
    opciones.append("«cancelar»")
    return (f"Ya tengo una pregunta esperando: «{pendiente['mensaje'][:80]}». Te contesto cuando la cola del PC "
            f"esté libre. Mientras, puedes decir {', '.join(opciones[:-1])} o {opciones[-1]}"
            if len(opciones) > 1 else
            f"Ya tengo una pregunta esperando: «{pendiente['mensaje'][:80]}». Te contesto cuando la cola del PC "
            f"esté libre. Mientras, puedes decir {opciones[0]}") + "."


def _solo_esperar(disp: Disponibilidad, mensaje: str) -> bool:
    return disp not in _ENCENDIBLES and bool(_ES_PRIVADO.search(mensaje))


def decidir_chat(mensaje: str, disp: Disponibilidad, pendiente: dict | None) -> Respuesta:
    """Pura: qué hacer con el mensaje de una sesión según la disponibilidad y su chat pendiente."""
    eligiendo = pendiente is not None and pendiente.get("eleccion") is None
    if disp is Disponibilidad.LIBRE:
        return Respuesta(PASA, "", None if eligiendo else pendiente)
    if not mensaje.strip():
        return Respuesta(PASA, "", pendiente)
    puede_encender = disp in _ENCENDIBLES
    eleccion = _elige(mensaje) if pendiente is not None else None
    if eleccion is None and puede_encender and _normal(mensaje).startswith("enciende el pc"):
        eleccion = ENCIENDE
    if eleccion == CANCELA:
        return Respuesta(CANCELA, f"Descarté tu pregunta pendiente: «{pendiente['mensaje'][:80]}».", None)
    if pendiente is not None and not eligiendo and eleccion in (None, ESPERA):
        return Respuesta(ESPERANDO, _texto_esperando(pendiente, puede_encender), pendiente)
    if eleccion is None:
        if _solo_esperar(disp, mensaje):
            return Respuesta(ESPERA, f"La cola del PC no está disponible ({MOTIVOS[disp]}). Con correo o calendario "
                                     "no uso OpenRouter: te contesto cuando la cola esté libre.",
                             {"mensaje": mensaje, "eleccion": ESPERA})
        return Respuesta(PREGUNTA, _pregunta(disp, mensaje), {"mensaje": mensaje, "eleccion": None})
    esperando = {**pendiente, "eleccion": ESPERA} if pendiente else None
    if eleccion == ENCIENDE:
        if not puede_encender:
            texto = _texto_esperando(pendiente, False) if pendiente["eleccion"] else _pregunta(disp, pendiente["mensaje"])
            return Respuesta(ESPERANDO if pendiente["eleccion"] else PREGUNTA, texto, pendiente)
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


def _encender(ahora: datetime, http: Http) -> tuple[bool, str]:
    """(el PC está en marcha o arrancando, texto para el usuario)."""
    resultado, est = pc.asegurar_encendido(ahora, leer_json("pc", {}), http, puede_despertar=True)
    escribir_json("pc", est)
    if resultado == "DESPERTANDO":
        return True, TEXTO_ENCIENDE
    if resultado == "LISTO":
        return True, "El PC ya responde; te contesto cuando la cola del PC esté libre."
    return False, pc.AVISO_NO_ENCIENDE


def _responder_openrouter(mensaje: str, preguntar: Callable[..., tuple[int, str]]) -> tuple[int, str]:
    modelos = openrouter.modelos_configurados()[:1]
    return preguntar(mensaje, modelos=modelos, timeout_s=OPENROUTER_TIMEOUT_S)


def turno(entrada: dict, http: Http, ahora: datetime,
          preguntar: Callable[..., tuple[int, str]] = openrouter.preguntar) -> str | None:
    """Mensaje con el que cortar el turno, o None si puede seguir."""
    extra = entrada.get("extra") or {}
    if extra.get("platform") == "cron" or not _modelo_local_en_uso(extra.get("model")):
        return None
    with cerrojo(ESTADO):
        return _turno_con_cerrojo(entrada, extra, http, ahora, preguntar)


def _modelo_local_en_uso(modelo: str | None) -> bool:
    if not modelo:
        return True
    local = modelo_local()
    # Por qué: Hermes puede nombrar el modelo del proveedor propio como custom:<modelo> o custom/<modelo>.
    limpio = re.sub(r"^custom[:/]", "", modelo)
    if limpio != local:
        print(f"hook_disponibilidad: el modelo {modelo!r} no es el local {local!r}; el turno pasa", file=sys.stderr)
    return limpio == local


def _turno_con_cerrojo(entrada: dict, extra: dict, http: Http, ahora: datetime,
                       preguntar: Callable[..., tuple[int, str]]) -> str | None:
    sesion = str(entrada.get("session_id") or "")
    pendientes = leer_pendientes()
    propio = pendientes.get(sesion)
    aviso = ""
    if propio is not None and caducado(propio, ahora):
        aviso, propio = aviso_caducado(propio) + "\n", None
    r = decidir_chat(str(extra.get("user_message") or ""), cola.disponibilidad(http), propio)
    texto, guardar = r.texto, r.pendiente
    if r.accion == ENCIENDE:
        en_marcha, texto = _encender(ahora, http)
        if not en_marcha:
            guardar = propio
    elif r.accion == OPENROUTER:
        codigo, respuesta = _responder_openrouter(r.texto, preguntar)
        texto, guardar = (respuesta, None) if codigo == 0 else (f"OpenRouter no ha podido responder: {respuesta}",
                                                                 r.pendiente)
    if guardar is not None:
        guardar = {**guardar, "creado": guardar.get("creado") or ahora.isoformat()}
        pendientes[sesion] = guardar
    else:
        pendientes.pop(sesion, None)
    guardar_pendientes(pendientes)
    return None if r.accion == PASA else aviso + texto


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
