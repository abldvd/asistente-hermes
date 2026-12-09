import asyncio
import os

from asistente.publico_socket import solicitar
from asistente.tema_openrouter import DestinoPublico, registrar_tema


def registrar(app):
    ruta = os.environ.get("HERMES_PUBLICO_SOCKET")
    if not ruta:
        return
    destino = DestinoPublico(
        chat=int(os.environ["HERMES_PUBLICO_CHAT"]),
        tema=int(os.environ["HERMES_PUBLICO_TEMA"]),
        usuario=int(os.environ["HERMES_PUBLICO_USUARIO"]),
    )

    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    async def atender(update, contexto):
        mensaje = update.effective_message
        peticion = {"autor": str(destino.usuario), "accion": "cancelar"}
        if boton := update.callback_query:
            if not mensaje.from_user or mensaje.from_user.id != contexto.bot.id:
                return
            await boton.answer()
            prefijo, _, dato = (boton.data or "").partition(":")
            accion, _, propuesta = dato.partition(":")
            if prefijo != "publico" or accion not in {"confirmar", "cancelar"} or not propuesta:
                return
            peticion.update(accion=accion, propuesta=propuesta)
        elif not update.edited_message:
            if mensaje.text == "/nueva":
                peticion["accion"] = "reiniciar"
            elif mensaje.text and not mensaje.text.startswith("/") and not (
                mensaje.forward_origin or mensaje.external_reply or mensaje.quote
            ):
                peticion.update(accion="proponer", texto=mensaje.text)
            else:
                await mensaje.reply_text("Escribe texto público nuevo o usa /nueva.", message_thread_id=destino.tema)
                return
        try:
            salida = await asyncio.to_thread(solicitar, ruta, peticion)
        except (OSError, ValueError):
            await mensaje.reply_text("OpenRouter no está disponible en este momento.", message_thread_id=destino.tema)
            return
        teclado = None
        if propuesta := salida.get("propuesta"):
            teclado = InlineKeyboardMarkup([[
                InlineKeyboardButton("Enviar a OpenRouter", callback_data=f"publico:confirmar:{propuesta}"),
                InlineKeyboardButton("Cancelar", callback_data=f"publico:cancelar:{propuesta}"),
            ]])
        await mensaje.reply_text(salida["texto"], reply_markup=teclado, message_thread_id=destino.tema)

    registrar_tema(app, destino, atender)
