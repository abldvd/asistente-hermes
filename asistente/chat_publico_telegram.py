"""Receptor de Telegram para el proceso público de Hermes."""

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen

from asistente.chat_publico import ChatPublico

_ANTIGUEDAD_MAXIMA = timedelta(minutes=5)


def responder(update: dict, chat: ChatPublico, usuarios: set[str], ahora: datetime) -> tuple[int, str] | None:
    mensaje = update.get("message") or update.get("edited_message")
    if not mensaje:
        return None
    origen = mensaje.get("chat") or {}
    autor = str((mensaje.get("from") or {}).get("id"))
    destino = origen.get("id")
    if origen.get("type") != "private" or str(destino) != autor or autor not in usuarios:
        return None
    if "edited_message" in update:
        chat.cancelar(autor)
        return None
    instante = datetime.fromtimestamp(mensaje["date"], timezone.utc)
    if not timedelta() <= ahora - instante <= _ANTIGUEDAD_MAXIMA:
        return None
    texto = mensaje.get("text")
    if not isinstance(texto, str) or any(
        campo in mensaje for campo in ("forward_origin", "reply_to_message", "external_reply", "quote")
    ):
        chat.cancelar(autor)
        return destino, "Escribe una pregunta nueva como texto."
    if texto == "/cancelar":
        chat.cancelar(autor)
        return destino, "Solicitud cancelada."
    if texto.startswith("/confirmar "):
        resultado = chat.confirmar(autor, texto.removeprefix("/confirmar ").strip(), ahora)
        if resultado is None:
            return destino, "La solicitud caducó o se canceló. Escribe la pregunta de nuevo."
        _, respuesta = resultado
        return destino, respuesta[:3900]
    if texto == "/start":
        return destino, "Escribe una pregunta pública. Te pediré confirmar el texto antes de enviarlo."
    propuesta = chat.proponer(autor, texto, ahora)
    if propuesta is None:
        return destino, "La pregunta contiene datos sensibles o supera el límite de texto."
    return destino, (f"Texto que se enviará a OpenRouter si lo confirmas:\n\n{propuesta.texto}"
                     f"\n\n/confirmar {propuesta.id}")


def main() -> None:
    token = os.environ["TELEGRAM_PUBLICO_TOKEN"]
    usuarios = set(os.environ["TELEGRAM_PUBLICO_USUARIOS"].split())
    if not usuarios or not all(identificador.isdecimal() for identificador in usuarios):
        raise ValueError("Configura la lista de usuarios del bot público.")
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

    while True:
        try:
            actualizaciones = telegram("getUpdates", {
                "offset": offset, "timeout": 25, "allowed_updates": ["message", "edited_message"],
            })
            for update in actualizaciones:
                offset = update["update_id"] + 1
                salida = responder(update, chat, usuarios, datetime.now(timezone.utc))
                if salida:
                    destino, texto = salida
                    telegram("sendMessage", {"chat_id": destino, "text": texto, "link_preview_options": {
                        "is_disabled": True,
                    }})
        except (OSError, ValueError, KeyError) as error:
            logging.warning("Receptor público: %s", type(error).__name__)
            time.sleep(5)


if __name__ == "__main__":
    main()
