"""Receptor de Telegram para el proceso público de Hermes."""

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen

from asistente.chat_publico import ChatPublico

_ANTIGUEDAD_MAXIMA = timedelta(minutes=5)


def responder(
    update: dict, chat: ChatPublico, usuarios: set[str], ahora: datetime, *,
    grupo: int, tema: int, bot: str,
) -> tuple[int, int, str] | None:
    mensaje = update.get("message") or update.get("edited_message")
    if not mensaje:
        return None
    origen = mensaje.get("chat") or {}
    autor = str((mensaje.get("from") or {}).get("id"))
    if (origen.get("type") != "supergroup" or origen.get("id") != grupo
            or mensaje.get("message_thread_id") != tema or autor not in usuarios):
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
    if destinatario and destinatario.casefold() != bot.casefold():
        return None
    if orden not in {"/publico", "/confirmar", "/cancelar"}:
        return None
    if any(campo in mensaje for campo in ("forward_origin", "reply_to_message", "external_reply", "quote")):
        chat.cancelar(autor)
        return grupo, tema, f"Escribe una pregunta nueva con /publico@{bot}."
    if orden == "/cancelar":
        chat.cancelar(autor)
        return grupo, tema, "Solicitud cancelada."
    if orden == "/confirmar":
        resultado = chat.confirmar(autor, argumento.strip(), ahora)
        if resultado is None:
            return grupo, tema, "La solicitud caducó o se canceló. Escribe la pregunta de nuevo."
        _, respuesta = resultado
        return grupo, tema, respuesta[:3900]
    propuesta = chat.proponer(autor, argumento, ahora)
    if propuesta is None:
        return grupo, tema, "Escribe una pregunta pública como texto, sin credenciales ni datos personales."
    return grupo, tema, (f"Texto que se enviará a OpenRouter si lo confirmas:\n\n{propuesta.texto}"
                         f"\n\n/confirmar@{bot} {propuesta.id}")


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

    bot = telegram("getMe", {})["username"]
    while True:
        try:
            actualizaciones = telegram("getUpdates", {
                "offset": offset, "timeout": 25, "allowed_updates": ["message", "edited_message"],
            })
            for update in actualizaciones:
                offset = update["update_id"] + 1
                salida = responder(update, chat, usuarios, datetime.now(timezone.utc),
                                   grupo=grupo, tema=tema, bot=bot)
                if salida:
                    destino, hilo, texto = salida
                    telegram("sendMessage", {"chat_id": destino, "message_thread_id": hilo, "text": texto, "link_preview_options": {
                        "is_disabled": True,
                    }})
        except (OSError, ValueError, KeyError) as error:
            logging.warning("Receptor público: %s", type(error).__name__)
            time.sleep(5)


if __name__ == "__main__":
    main()
