"""Receptor de Telegram para el proceso público de Hermes."""

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from asistente.chat_publico import ChatPublico

_ANTIGUEDAD_MAXIMA = timedelta(minutes=5)


def responder(
    update: dict, chat: ChatPublico, usuarios: set[str], ahora: datetime, *,
    grupo: int, tema: int, bot: str, bot_id: int,
) -> dict | None:
    boton = update.get("callback_query")
    mensaje = (boton.get("message") if boton else update.get("message") or update.get("edited_message"))
    if not mensaje:
        return None
    origen = mensaje.get("chat") or {}
    autor = str(((boton or mensaje).get("from") or {}).get("id"))
    if (origen.get("type") != "supergroup" or origen.get("id") != grupo
            or mensaje.get("message_thread_id") != tema or autor not in usuarios):
        logging.info("Telegram: actualización descartada por grupo, tema o autor.")
        return None

    def salida(texto: str, **opciones) -> dict:
        return {"chat_id": grupo, "message_thread_id": tema, "text": texto, **opciones}

    if boton:
        if (mensaje.get("from") or {}).get("id") != bot_id:
            return None
        accion, _, identificador = (boton.get("data") or "").partition(":")
        if accion == "confirmar":
            resultado = chat.confirmar(autor, identificador, ahora)
            return salida(resultado[1][:3900] if resultado else "La solicitud caducó o se canceló.")
        if accion == "cancelar":
            return salida("Solicitud cancelada." if chat.cancelar(autor, identificador)
                          else "La solicitud caducó o se canceló.")
        return None
    if "edited_message" in update:
        chat.cancelar(autor)
        return None
    instante = datetime.fromtimestamp(mensaje["date"], timezone.utc)
    if not timedelta() <= ahora - instante <= _ANTIGUEDAD_MAXIMA:
        return None
    texto = mensaje.get("text")
    if not isinstance(texto, str):
        return None
    comando, _, argumento = texto.partition(" ")
    orden, _, destinatario = comando.partition("@")
    if destinatario and comando.startswith("/") and destinatario.casefold() != bot.casefold():
        return None
    respuesta_al_bot = ((mensaje.get("reply_to_message") or {}).get("from") or {}).get("id") == bot_id
    if orden not in {"/publico", "/confirmar", "/cancelar"} and not respuesta_al_bot:
        return None
    if any(campo in mensaje for campo in ("forward_origin", "external_reply", "quote")) or (
        "reply_to_message" in mensaje and not respuesta_al_bot
    ):
        chat.cancelar(autor)
        return salida("Responde a un mensaje del bot con una pregunta nueva, sin reenviar ni citar.")
    if orden == "/cancelar":
        chat.cancelar(autor)
        return salida("Solicitud cancelada.")
    if orden == "/confirmar":
        resultado = chat.confirmar(autor, argumento.strip(), ahora)
        return salida(resultado[1][:3900] if resultado else "La solicitud caducó o se canceló.")
    if orden == "/publico" and not argumento.strip():
        return salida("Responde a este mensaje con tu pregunta pública.",
                      reply_markup={"force_reply": True})
    propuesta = chat.proponer(autor, argumento if orden == "/publico" else texto, ahora)
    if propuesta is None:
        return salida("Escribe una pregunta pública como texto, sin credenciales ni datos personales.")
    return salida(
        f"Texto que se enviará a OpenRouter si lo confirmas:\n\n{propuesta.texto}",
        reply_markup={"inline_keyboard": [[
            {"text": "Enviar a OpenRouter", "callback_data": f"confirmar:{propuesta.id}"},
            {"text": "Cancelar", "callback_data": f"cancelar:{propuesta.id}"},
        ]]},
    )


def main() -> None:
    token = os.environ["TELEGRAM_PUBLICO_TOKEN"]
    usuarios = set(os.environ["TELEGRAM_PUBLICO_USUARIOS"].split())
    if not usuarios or not all(identificador.isdecimal() for identificador in usuarios):
        raise ValueError("Configura la lista de usuarios del bot público.")
    grupo = int(os.environ["TELEGRAM_PUBLICO_GRUPO"])
    tema = int(os.environ["TELEGRAM_PUBLICO_TEMA"])
    if grupo >= 0 or tema <= 1:
        raise ValueError("Configura el supergrupo y un tema dedicado para OpenRouter.")
    chat = ChatPublico()
    offset = 0

    def telegram(metodo: str, cuerpo: dict):
        peticion = Request(
            f"https://api.telegram.org/bot{token}/{metodo}",
            data=json.dumps(cuerpo).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(peticion, timeout=40) as respuesta:
            return json.load(respuesta)["result"]

    me = telegram("getMe", {})
    logging.basicConfig(level=logging.INFO)
    logging.info("Receptor público conectado a Telegram.")
    while True:
        try:
            actualizaciones = telegram("getUpdates", {
                "offset": offset, "timeout": 25, "allowed_updates": ["message", "edited_message", "callback_query"],
            })
            for update in actualizaciones:
                offset = update["update_id"] + 1
                if boton := update.get("callback_query"):
                    try:
                        telegram("answerCallbackQuery", {"callback_query_id": boton["id"]})
                    except HTTPError as error:
                        logging.info("Telegram: respuesta al botón HTTP %s.", error.code)
                salida = responder(update, chat, usuarios, datetime.now(timezone.utc),
                                   grupo=grupo, tema=tema, bot=me["username"], bot_id=me["id"])
                if salida:
                    telegram("sendMessage", {**salida, "link_preview_options": {"is_disabled": True}})
        except HTTPError as error:
            logging.warning("Receptor público: Telegram HTTP %s", error.code)
            time.sleep(5)
        except (OSError, ValueError, KeyError) as error:
            logging.warning("Receptor público: %s", type(error).__name__)
            time.sleep(5)


if __name__ == "__main__":
    main()
