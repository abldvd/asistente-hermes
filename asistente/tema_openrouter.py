"""Admisión del tema público en el chat directo de Telegram."""

from dataclasses import dataclass
import logging


def _mensaje(update: dict) -> dict:
    if boton := update.get("callback_query"):
        return boton.get("message") or {}
    return update.get("message") or update.get("edited_message") or {}


@dataclass(frozen=True)
class DestinoPublico:
    chat: int
    tema: int
    usuario: int

    def __post_init__(self):
        if min(self.chat, self.tema, self.usuario) <= 0:
            raise ValueError("El destino público requiere el chat directo, tema y usuario verificados.")

    def reserva(self, update: dict) -> bool:
        mensaje = _mensaje(update)
        chat = mensaje.get("chat") or {}
        return (
            chat.get("type") == "private"
            and chat.get("id") == self.chat
            and mensaje.get("message_thread_id") == self.tema
        )

    def autoriza(self, update: dict) -> bool:
        origen = update.get("callback_query") or _mensaje(update)
        return self.reserva(update) and (origen.get("from") or {}).get("id") == self.usuario


def registrar_tema(app, destino: DestinoPublico, atender) -> None:
    from telegram import Update
    from telegram.ext import ApplicationHandlerStop, TypeHandler

    class TemaOpenRouter(TypeHandler):
        def check_update(self, update):
            if super().check_update(update) and destino.reserva(update.to_dict()):
                return True
            return None

    async def consumir(update, contexto):
        try:
            if destino.autoriza(update.to_dict()):
                await atender(update, contexto)
        except Exception as error:
            logging.warning("Tema OpenRouter: %s", type(error).__name__)
        raise ApplicationHandlerStop

    app.add_handler(TemaOpenRouter(Update, consumir, block=True), group=-1)
